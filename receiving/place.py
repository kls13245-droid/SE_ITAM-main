"""납품 › 확정된 입고 장비를 사이트 현황 랙에 직접 배치 (2026-12-28 강민수)

발주·납품 비교를 확정해 생긴 입고 장비(ReceivingUnit)를 고른 랙·U 에 넣는다. 화면은 H/W 현황 「랙에 배치」 창(PlaceModal)을 같이 쓴다.
  - 서버·스토리지: H/W 현황 장비를 만들고(같은 S/N 의 미배치 장비가 있으면 그 장비를 씀) 랙 장비와 연결
  - 스위치(nw 구역): 랙에만 넣는다 (H/W 현황에 안 넣음, 사내 입고 넘기기와 같은 규칙)
  - 호스트명이 아직 없으면 '모델 #순번' 으로 넣고 메모에 남김 (나중에 H/W 현황·사이트 현황에서 고치면 됨)
  - 입고 장비: 랙 장비·H/W 현황 장비 연결, 단계 '셋업 대기·사내 셋업' → '고객사 셋업'
  - 사내 입고 랙에 올라가 있던 장비는 사내 입고에서 '넘긴 장비'로 남김 (MAC·Parts 기록 그대로)
전부 되거나 전부 취소 (dry_run 이면 검사만). 돌려주는 값은 H/W 현황 직접 배치와 같은 모양.
"""
from types import SimpleNamespace

from django.db import transaction
from django.utils import timezone

from assets.services import ValidationError, guess_size_u, placement_error, rack_server_from_field

HW_BY_BLOCK = {'server': 'server', 'storage': 'storage'}
PLACEABLE = ('server', 'storage', 'nw')


def unit_name(u):
    return (u.hostname or '').strip() or f"{u.model or '장비'} #{u.seq}"


def unit_kind(u):
    return 'switch' if u.block == 'nw' else HW_BY_BLOCK.get(u.block, 'server')


def place_units(project, items, user=None, dry_run=False):
    from assets.models import FieldAsset, Rack, ServerAsset
    from intake.models import IntakeServer
    if not items:
        raise ValidationError('배치할 장비를 하나 이상 골라 주세요.')
    if len(items) > 200:
        raise ValidationError('한 번에 200대까지 배치할 수 있습니다.')
    ids = [int(x.get('id') or 0) for x in items]
    units = {u.id: u for u in project.units.select_related('server_asset__rack__building').filter(id__in=ids)}
    racks = {r.id: r for r in Rack.objects.select_related('building__campus').filter(id__in={int(x.get('rack_id') or 0) for x in items})}
    problems, out, pending, seen, placed_serials = [], [], {}, set(), set()
    how = f"납품 {project.project_code}에서 배치"
    now = timezone.now()
    with transaction.atomic():
        for x in items:
            u = units.get(int(x.get('id') or 0))
            rack = racks.get(int(x.get('rack_id') or 0))
            if not u:
                problems.append(f"입고 장비 id {x.get('id')} 를 이 프로젝트에서 찾을 수 없습니다. 새로고침 후 다시 해 주세요.")
                continue
            name = unit_name(u)
            if not rack:
                problems.append(f"{name}: 랙을 찾을 수 없습니다.")
                continue
            if u.id in seen:
                problems.append(f"{name}: 같은 장비를 두 번 넣었습니다.")
                continue
            seen.add(u.id)
            if u.block not in PLACEABLE:
                problems.append(f"{name}: 이 구역 장비는 랙에 넣지 않습니다.")
                continue
            if u.server_asset_id and u.server_asset.rack_id:
                s = u.server_asset
                problems.append(f"{name}: 이미 {s.rack.building.name} › {s.rack.name} U{s.start_u} 에 배치돼 있습니다.")
                continue
            try:
                start = int(x.get('start_u'))
                size = int(x.get('size_u') or guess_size_u(u.model))
            except (TypeError, ValueError):
                problems.append(f"{name}: U 위치가 올바르지 않습니다.")
                continue
            err = placement_error(rack, start, size, extra=pending.get(rack.id, []))
            if err:
                problems.append(f"{name} → {rack.name} U{start}: {err}")
                continue
            pending.setdefault(rack.id, []).append((name, start, size))

            sn = (u.serial_number or '').strip()
            first_ip = (u.service_ip or '').replace(';', ',').split(',')[0].strip()
            notes_pre = [] if (u.hostname or '').strip() else [f"호스트명이 아직 없어 '{name}' 으로 넣음"]
            kind = unit_kind(u)
            fa = None
            if kind in ('server', 'storage'):
                fa = u.field_asset
                if fa is None and sn:
                    fa = FieldAsset.objects.filter(serial_number__iexact=sn).first()
                if fa and ServerAsset.objects.filter(field_asset=fa, rack__isnull=False).exists():
                    problems.append(f"{name}: 같은 S/N 의 H/W 현황 장비({fa.hostname})가 이미 랙에 있습니다.")
                    continue
                fa = fa or FieldAsset(serial_number=sn, status='Setup 전')
                fa.hostname = fa.hostname or name
                fa.hw_type, fa.model_name = kind, u.model or fa.model_name
                fa.ipmi_ip = fa.ipmi_ip or (u.ipmi_ip or '').strip()
                fa.public_ip = fa.public_ip or first_ip
                memo = f"[{how} {timezone.localdate():%Y-%m-%d}] {project.name or ''}".strip()
                fa.note = f"{fa.note}\n{memo}".strip() if fa.note else memo
                fa.locally_modified = True
                fa._change_reason = how
                fa.save()
                sv, notes = rack_server_from_field(fa, rack, start, size, placed_serials, how=how)
                if (sv.specs or {}).get('asset_type') != kind:     # 이름으로 못 알아보는 스토리지(예: ME5024)도 납품 구역대로
                    sv.specs = {**sv.specs, 'asset_type': kind}
                    sv.save(update_fields=['specs'])
            else:
                tmp = SimpleNamespace(id=None, hostname=name, serial_number=sn, ipmi_ip=u.ipmi_ip or '', public_ip=first_ip,
                                      private_ip='', site_group=project.name or project.project_code, note='',
                                      monday_item_id='', status='Setup 전', model_name=u.model or '-')
                sv, notes = rack_server_from_field(tmp, rack, start, size, placed_serials, how=how, save=False)
                sv.specs = {**sv.specs, 'asset_type': 'switch', 'field_asset_id': None}
                sv.save()
            notes = notes_pre + [n.replace('monday 원래 이름', '원래 이름') for n in notes]
            u.server_asset, u.field_asset = sv, fa
            if u.stage in ('WAIT', 'INHOUSE'):
                u.stage = 'ONSITE'
            u.save()
            for s in IntakeServer.objects.filter(receiving_unit=u, rack__isnull=False).select_related('rack'):
                s.origin_rack, s.rack, s.transferred_to, s.transferred_at = s.rack, None, sv, now
                s.transferred_where = f"{rack.building.campus.name} › {rack.building.name} › {rack.name} U{start}"
                s.save()
                notes.append(f"사내 입고 랙 {s.origin_rack.name} 에 있던 장비 → 사내 입고에서 '넘긴 장비'로 남김")
            out.append({'id': u.id, 'hostname': sv.hostname, 'rack_id': rack.id,
                        'rack': f"{rack.building.campus.name} › {rack.building.name} › {rack.name}",
                        'start_u': start, 'size_u': size, 'end_u': start + size - 1, 'notes': notes})
        if dry_run or problems:
            transaction.set_rollback(True)
    return {'problems': problems, 'items': out, 'placed': 0 if (dry_run or problems) else len(out)}


def unit_place_info(u):
    """입고 장비 목록에 붙이는 배치 정보"""
    s = u.server_asset
    where = ''
    if s and s.rack_id:
        b = s.rack.building
        where = f"{b.campus.name} › {b.name} › {s.rack.name} U{s.start_u}"
    try:
        x = u.intake_server
        intake = x.rack.name if x.rack_id else ''
    except Exception:          # 사내 입고에 올라가지 않은 장비
        intake = ''
    return {'placed_at': where, 'rack_id': s.rack_id if s and s.rack_id else None, 'in_intake_rack': intake,
            'name': unit_name(u), 'kind': unit_kind(u), 'size_u_guess': guess_size_u(u.model),
            'placeable': u.block in PLACEABLE}
