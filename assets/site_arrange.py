"""지금 있는 랙을 사이트 기준표(site_standard.py)에 맞춰 임시로 옮겨 놓는다 (2026-12-16 강민수).

랙마다 아래 글을 차례로 보고 기준 건물 낱말(16L, P1D, V1 …)을 찾는다.
  1) 건물 이름  2) 랙 위치  3) 랙 이름  4) 랙 안 장비의 서버 현황 현장(site_group)
낱말을 찾으면 그 사이트 캠퍼스(없으면 만듦)의 같은 이름 건물(없으면 만듦)로 랙을 옮긴다.
건물 낱말이 없으면 캠퍼스·건물 이름에 사이트 이름(평택, Taylor …)이 있는지 보고, 있으면 건물 이름 그대로 그 사이트로 옮긴다.
둘 다 없으면 그대로 둔다 (화면의 '미분류'·'기타'에 남음).

- 원래 건물 이름에 더 있던 글('P2 F동'의 F동)은 랙 위치 앞에 원래 건물 이름으로 남긴다.
- 서버 현황(FieldAsset)의 단지·현장 글자는 바꾸지 않는다 (임시 정리). 랙 장비에는 변경 이력을 남긴다.
- 옮길 건물에 같은 이름 랙이 있으면 '랙 이름 (원래 건물)'로 이름을 바꿔 옮긴다.
- 랙 안 장비와 같은 호스트명이 옮길 건물에 이미 있어도 옮긴다 (랙이 달라 구분됨, 보고에 '같은 호스트명'으로 남김).
- 옮기고 나서 비게 된 (기준표에 없는) 건물·캠퍼스는 지운다. 랙이 없던 빈 건물도 낱말이 맞으면 그 사이트로 옮긴다.
- 한 일은 모두 백업(JSON)에 남기고 undo() 로 되돌린다.
"""
from django.db import transaction

from .models import Building, Campus, Rack
from .services import hostname_taken
from .site_standard import guess_place, match_site, match_building, norm, site_from_text

REASON = "사이트 정리(임시)"


def _site_campus(site, created):
    """사이트에 해당하는 캠퍼스 (이름·코드가 맞는 것 중 id 가 작은 것). 없으면 사이트 이름으로 만든다."""
    for c in Campus.objects.order_by("id"):
        if match_site(c.name) is site:
            return c
    c = Campus.objects.create(name=site["name"])
    created["campuses"].append(c.name)
    return c


def _building(campus, name, created):
    for b in campus.buildings.all():
        if norm(b.name) == norm(name):
            return b
    b = Building.objects.create(campus=campus, name=name)
    created["buildings"].append({"campus": campus.name, "name": name})
    return b


def _placed_ok(building):
    """이미 기준대로 놓인 건물인가 (사이트 캠퍼스 안, 기준 건물 이름)."""
    site = match_site(building.campus.name)
    return bool(site and match_building(site, building.name))


def _target(rack=None, building=None):
    """(사이트, 건물 이름, 근거) 또는 None"""
    b = building or rack.building
    texts = [("건물 이름", b.name, True)]
    if rack is not None:
        groups = " ".join(sorted({s.field_asset.site_group for s in rack.servers.select_related("field_asset")
                                  if s.field_asset_id and s.field_asset.site_group}))
        texts += [("랙 위치", rack.location, False), ("랙 이름", rack.name.replace("-", " "), False),
                  ("서버 현황 현장", groups, True)]
    hit = guess_place(texts)
    if hit:
        return hit
    site = match_site(b.campus.name) or site_from_text(b.campus.name) or site_from_text(b.name)
    return (site, b.name, "캠퍼스·건물 이름") if site else None


def arrange(apply=False):
    """정리한다. apply=False 면 끝에 되돌려서 결과(보고)만 돌려준다.
    돌려주는 값: {'moved': [...], 'kept': [...], 'skipped': [...], 'backup': {...}}"""
    created = {"campuses": [], "buildings": []}
    report = {"moved": [], "kept": [], "skipped": [], "buildings_moved": [], "deleted": []}
    backup = {"version": 1, "racks": [], "buildings_moved": [], "buildings_deleted": [], "campuses_deleted": [],
              "created": created}
    with transaction.atomic():
        touched = set()
        for rack in Rack.objects.select_related("building__campus").order_by("id"):
            src = rack.building
            if _placed_ok(src):
                continue
            t = _target(rack=rack)
            where = f"{src.campus.name} › {src.name} › {rack.name}"
            if not t:
                report["kept"].append(f"{where} (맞는 낱말 없음)")
                continue
            site, bname, why = t
            campus = _site_campus(site, created)
            dest = _building(campus, bname, created)
            if dest.id == src.id:
                continue
            clash = [s.hostname for s in rack.servers.all()
                     if s.hostname and hostname_taken(s.hostname, exclude_id=s.id, building=dest)]
            if clash:   # 랙이 달라 구분되므로 옮긴다 (2026-12-16), 보고에만 남김
                report["skipped"].append(f"{where} → {campus.name} › {dest.name}: 같은 호스트명 있음 ({', '.join(clash[:3])}) — 그대로 옮김")
            new_name = rack.name
            if Rack.objects.filter(building=dest, name__iexact=new_name).exists():
                base, n = f"{rack.name} ({src.name})", 2
                new_name = base
                while Rack.objects.filter(building=dest, name__iexact=new_name).exists():
                    new_name, n = f"{base} {n}", n + 1
            # 원래 건물 이름에 더 있던 글(동·여러 라인)은 랙 위치 앞에 남긴다: 'P2 F동' → 위치 'P2 F동 · …'
            location = rack.location or ""
            if norm(src.name) != norm(dest.name) and norm(src.name) not in norm(location):
                location = f"{src.name} · {location}" if location else src.name
            backup["racks"].append({"id": rack.id, "from": {"campus": src.campus.name, "building": src.name},
                                    "to": {"campus": campus.name, "building": dest.name},
                                    "name_before": rack.name, "name_after": new_name,
                                    "location_before": rack.location, "location_after": location})
            before = where
            rack.building, rack.name, rack.location = dest, new_name, location[:Rack._meta.get_field("location").max_length]
            rack.save()
            after = f"{campus.name} › {dest.name} › {new_name}"
            for sv in rack.servers.all():
                sv._change_reason = f"{REASON}: {before} → {after}"
                sv.save()
            touched.add(src.id)
            report["moved"].append(f"{before} → {after}  [{why}]")

        # 랙이 없는 빈 건물: 낱말이 맞으면 그 사이트로 (같은 이름 건물이 이미 있으면 지움)
        for b in Building.objects.select_related("campus").order_by("id"):
            if b.id in touched or b.racks.exists() or _placed_ok(b):
                continue
            t = _target(building=b)
            if not t:
                continue
            site, bname, _ = t
            campus = _site_campus(site, created)
            if b.campus_id == campus.id and norm(b.name) == norm(bname):
                continue
            if any(norm(x.name) == norm(bname) for x in campus.buildings.exclude(id=b.id)):
                touched.add(b.id)   # 아래에서 빈 건물로 지움
                continue
            backup["buildings_moved"].append({"id": b.id, "from": {"campus": b.campus.name, "building": b.name},
                                              "to": {"campus": campus.name, "building": bname}})
            report["buildings_moved"].append(f"{b.campus.name} › {b.name} → {campus.name} › {bname} (빈 건물)")
            b.campus, b.name = campus, bname
            b.save()

        # 비게 된 건물·캠퍼스 지우기 (기준표 사이트 캠퍼스는 남김)
        emptied_campuses = {b["from"]["campus"] for b in backup["buildings_moved"]}
        for b in Building.objects.select_related("campus").filter(id__in=touched):
            emptied_campuses.add(b.campus.name)
            if not b.racks.exists():
                backup["buildings_deleted"].append({"campus": b.campus.name, "building": b.name})
                report["deleted"].append(f"빈 건물 {b.campus.name} › {b.name}")
                b.delete()
        for c in Campus.objects.order_by("id"):
            if c.name in emptied_campuses and not c.buildings.exists() and not match_site(c.name):
                backup["campuses_deleted"].append(c.name)
                report["deleted"].append(f"빈 캠퍼스 {c.name}")
                c.delete()
        if not apply:
            transaction.set_rollback(True)
    report["backup"] = backup
    return report


def undo(backup):
    """arrange() 백업으로 되돌린다. 돌려주는 값: 되돌린 랙 수"""
    def campus(name):
        return Campus.objects.get_or_create(name=name)[0]

    def building(c, b):
        return Building.objects.get_or_create(campus=campus(c), name=b)[0]

    n = 0
    with transaction.atomic():
        for c in backup.get("campuses_deleted", []):
            campus(c)
        for x in backup.get("buildings_deleted", []):
            building(x["campus"], x["building"])
        for x in reversed(backup.get("buildings_moved", [])):
            b = Building.objects.filter(id=x["id"]).first()
            if b:
                b.campus, b.name = campus(x["from"]["campus"]), x["from"]["building"]
                b.save()
        for x in reversed(backup.get("racks", [])):
            rack = Rack.objects.select_related("building__campus").filter(id=x["id"]).first()
            if not rack:
                continue
            dest = building(x["from"]["campus"], x["from"]["building"])
            before = f"{rack.building.campus.name} › {rack.building.name} › {rack.name}"
            rack.building, rack.name = dest, x["name_before"]
            if "location_before" in x:
                rack.location = x["location_before"]
            rack.save()
            for sv in rack.servers.all():
                sv._change_reason = f"{REASON} 되돌림: {before} → {x['from']['campus']} › {dest.name} › {rack.name}"
                sv.save()
            n += 1
        made = backup.get("created", {})
        for x in made.get("buildings", []):
            Building.objects.filter(campus__name=x["campus"], name=x["name"], racks__isnull=True).delete()
        for c in made.get("campuses", []):
            Campus.objects.filter(name=c, buildings__isnull=True).delete()
    return n

