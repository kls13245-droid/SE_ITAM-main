"""사내 입고 흐름 (2026-12-18 강민수)

1) 발주·납품 비교 → 사내 입고 (register_receiving)
   납품확인서 비교를 확정하면 생기는 입고 장비(ReceivingUnit, 셋업 대기)를 같은 PJT 코드의 사내 입고 랙 빈 자리에
   자동으로 올린다. 랙이 여러 개면 만든 순서대로 채우고, 자리가 없거나 그 PJT 랙이 없으면 '대기'로 남겼다가
   랙을 만들거나(PJT 지정) 「남은 장비 다시 올리기」를 누르면 다시 올린다.
   자리: 스위치·KVM 맨 위, 스토리지 맨 아래, 서버는 그 위 (셋업 자료로 채울 때와 같은 규칙, setup_read.place)
   부르는 곳: receiving.services.confirm (확정할 때), intake.services.save_rack (PJT 가 있는 랙 저장), API

2) 사내 입고 → 사이트 현황·H/W 현황 (transfer)
   셋업이 끝난 장비를 고른 캠퍼스·건물의 랙(새로 만들거나 있는 랙)에 같은 U 로 옮긴다.
   - 사이트 현황: 랙 장비(ServerAsset) — 종류 서버·스토리지·스위치 (KVM 은 스위치로)
   - H/W 현황: 서버 → 서버 H/W, 스토리지 → 스토리지 H/W (FieldAsset.hw_type). 스위치·KVM 은 H/W 현황에 안 넣음
     같은 S/N 의 H/W 현황 장비가 이미 있고 랙에 안 놓였으면 새로 만들지 않고 그 장비에 연결해 갱신
   - 단지 = 캠퍼스 이름, 현장 = 건물 이름 + PJT 제품
   - 사내 입고 장비는 지우지 않고 랙에서 빼 '넘긴 장비' 기록으로 남김 (MAC·Parts·셋업 정보 그대로)
   - 입고 장비(ReceivingUnit)가 연결돼 있으면 단계 '고객사 셋업' + 랙 장비·H/W 현황 장비 연결
   전부 되거나 전부 취소. 문제(막음): 호스트명 없음(서버·스토리지) / 옮길 건물에 같은 호스트명 /
   S/N 이 사이트 현황에 이미 있음 / U 겹침·랙 높이 초과 / 새 랙 이름 비었거나 그 건물에 같은 이름
"""
from django.db import transaction
from django.utils import timezone

from assets.services import ValidationError

from catalog import mem_spec
from .models import IntakeRack, IntakeServer

TYPE_BY_BLOCK = {'server': 'server', 'storage': 'storage', 'nw': 'switch'}
RACK_TYPE = {'server': 'server', 'storage': 'storage', 'switch': 'switch', 'kvm': 'switch'}
HW_TYPE = {'server': 'server', 'storage': 'storage'}          # H/W 현황에 넣는 종류
FIELD_STATUS = {'SETUP': 'Setup 전', 'OPER': '가동'}
RACK_STATUS = {'SETUP': '셋업 진행', 'OPER': '납품/운영'}
TYPE_LABEL = {'server': '서버', 'storage': '스토리지', 'switch': '스위치', 'kvm': 'KVM'}


# ---------------------------------------------------------------------------
# 1) 발주·납품 비교 확정 장비 → 사내 입고 랙 자동 등록
# ---------------------------------------------------------------------------
def unit_type(u):
    """입고 장비 종류: NW 구역 중 모델에 KVM 이 있으면 KVM"""
    t = TYPE_BY_BLOCK[u.block]
    return 'kvm' if t == 'switch' and 'kvm' in (u.model or '').lower() else t


def _waiting_units(code):
    from receiving.models import ReceivingUnit
    return list(ReceivingUnit.objects.filter(project__project_code__iexact=code, stage='WAIT',
                                             intake_server__isnull=True, block__in=TYPE_BY_BLOCK)
                .order_by('block', 'model', 'seq', 'id'))


def register_receiving(code):
    """PJT 코드의 셋업 대기 입고 장비를 그 PJT 사내 입고 랙에 자동으로 올림.
    돌려주는 값: {'placed': [{unit, server, rack}], 'waiting': 남은 대수, 'no_rack': PJT 랙 없음, 'warnings': [...]}"""
    from assets.services import guess_size_u
    from .setup_read import place
    out = {'placed': [], 'waiting': 0, 'no_rack': False, 'warnings': []}
    if not code:
        return out
    units = _waiting_units(code)
    if not units:
        return out
    racks = list(IntakeRack.objects.filter(pjt_code__iexact=code).order_by('id'))
    if not racks:
        out['waiting'], out['no_rack'] = len(units), True
        return out
    left = units
    with transaction.atomic():
        for rack in racks:
            if not left:
                break
            occupied = set()
            for s in rack.servers.all():
                occupied.update(range(s.start_u, s.start_u + s.size_u))
            devices = [{'asset_type': unit_type(u),
                        'size_u': max(1, min(guess_size_u(u.model) or 1, rack.total_u))} for u in left]
            spots = place(devices, rack.total_u, occupied)
            rest = []
            for i, u in enumerate(left):
                start = spots.get(i)
                if not start:
                    rest.append(u)
                    continue
                sn = (u.serial_number or '').strip() or None
                if sn and IntakeServer.objects.filter(serial_number__iexact=sn).exists():
                    out['warnings'].append(f"S/N {sn}은(는) 이미 사내 입고에 있어 {u.model} #{u.seq}에는 비워 두었습니다.")
                    sn = None
                s = IntakeServer.objects.create(
                    rack=rack, start_u=start, size_u=devices[i]['size_u'], asset_type=devices[i]['asset_type'],
                    hostname=u.hostname or '', maker=u.maker or '', model_name=u.model or '', serial_number=sn,
                    receiving_unit=u, note=f"발주·납품 비교 확정에서 자동 등록 ({u.project_id} · {u.model} #{u.seq})")
                u.stage = 'INHOUSE'
                u.save(update_fields=['stage', 'updated_at'])
                out['placed'].append({'unit': u.id, 'server': s.id, 'rack': rack.name, 'start_u': start})
            left = rest
    out['waiting'] = len(left)
    return out


def receiving_status(rack):
    """사내 입고 랙 화면의 「발주·납품 확정 장비」 칸: 같은 PJT 입고 장비가 어디 있는지"""
    if not rack.pjt_code:
        return None
    from receiving.models import ReceivingUnit
    units = list(ReceivingUnit.objects.filter(project__project_code__iexact=rack.pjt_code, block__in=TYPE_BY_BLOCK)
                 .select_related('intake_server__rack').order_by('block', 'model', 'seq'))
    if not units:
        return {'total': 0, 'here': 0, 'other': 0, 'waiting': [], 'moved': 0}
    here = other = moved = 0
    waiting = []
    for u in units:
        s = getattr(u, 'intake_server', None)
        if s and s.rack_id == rack.id:
            here += 1
        elif s and s.rack_id:
            other += 1
        elif s or u.stage in ('ONSITE', 'OPER'):
            moved += 1
        elif u.stage == 'WAIT':
            waiting.append({'id': u.id, 'type': unit_type(u), 'model': u.model, 'seq': u.seq,
                            'serial_number': u.serial_number or ''})
    return {'total': len(units), 'here': here, 'other': other, 'moved': moved, 'waiting': waiting}


# ---------------------------------------------------------------------------
# 2) 사내 입고 → 사이트 현황 랙 + H/W 현황
# ---------------------------------------------------------------------------
def _clean_ip(v):
    from assets.services import _clean_ip_for_rack
    v = (v or '').strip()
    return (_clean_ip_for_rack(v) or '') if v else ''


def _pjt_product(code):
    if not code:
        return ''
    from core.models import PjtCode
    p = PjtCode.objects.filter(code__iexact=code).order_by('-is_active', '-sales_year').first()
    return (p.product or '').strip() if p else ''


def transfer(rack, data, user=None, dry_run=False):
    """data: {server_ids:[..], building_id, status:'SETUP'|'OPER',
              target:{mode:'new', name, total_u, floor, room, x, y, location} | {mode:'existing', rack_id}}
    돌려주는 값: {problems, rows:[{id, hostname, type, type_label, hw_type, start_u, size_u, field:'new'|'link'|'',
                  problems}], target:{...}, counts, done}"""
    from assets.models import Building, FieldAsset, Rack, ServerAsset
    from assets.services import hostname_taken, placement_error, serial_owner

    ids = [int(x) for x in (data.get('server_ids') or []) if str(x).isdigit()]
    if not ids:
        raise ValidationError('넘길 장비를 하나 이상 골라 주세요.')
    servers = list(rack.servers.filter(id__in=ids).order_by('-start_u'))
    if len(servers) != len(set(ids)):
        raise ValidationError('이 랙에 없는 장비가 섞여 있습니다. 화면을 새로 고쳐 주세요.')
    try:
        building = Building.objects.select_related('campus').get(id=int(data.get('building_id') or 0))
    except (Building.DoesNotExist, ValueError, TypeError):
        raise ValidationError('캠퍼스와 건물을 골라 주세요.')
    status = data.get('status') or 'SETUP'
    if status not in FIELD_STATUS:
        raise ValidationError('넘긴 뒤 상태가 올바르지 않습니다.')

    t = data.get('target') or {}
    problems = []
    if t.get('mode') == 'existing':
        try:
            target = Rack.objects.get(id=int(t.get('rack_id') or 0), building=building)
        except (Rack.DoesNotExist, ValueError, TypeError):
            raise ValidationError('넣을 랙을 골라 주세요.')
        new_rack = None
        total = target.total_u_space or 42
        target_info = {'mode': 'existing', 'id': target.id, 'name': target.name, 'total_u': total}
    else:
        name = str(t.get('name') or '').strip()
        try:
            total = int(t.get('total_u') or rack.total_u)
        except (TypeError, ValueError):
            total = 0
        if not name:
            problems.append('새 랙 이름을 입력해 주세요.')
        elif len(name) > 50:
            problems.append('랙 이름은 50자까지입니다.')
        elif Rack.objects.filter(building=building, name__iexact=name).exists():
            problems.append(f"{building.name}에 같은 이름의 랙({name})이 이미 있습니다. 다른 이름을 넣거나 '있는 랙에 넣기'를 고르세요.")
        if not 1 <= total <= 60:
            problems.append('랙 높이는 1~60U 로 입력해 주세요.')
            total = 42
        from assets.views import clean_coord
        place = {k: str(t.get(k) or '').strip()[:n] for k, n in (('floor', 20), ('room', 50), ('location', 100))}
        for k in ('x', 'y'):
            try:
                place[k] = clean_coord(t.get(k), k.upper())
            except ValidationError as e:
                problems.append(str(e))
                place[k] = ''
        new_rack = Rack(building=building, name=name[:50], total_u_space=total, **place)
        target = None
        target_info = {'mode': 'new', 'name': name, 'total_u': total, **place}

    product = _pjt_product(rack.pjt_code)
    site_group = f"{building.name} {product}".strip()
    rows, extra = [], []
    for s in servers:
        p = []
        hw = HW_TYPE.get(s.asset_type)
        host = (s.hostname or '').strip()
        if hw and not host:
            p.append('호스트명이 없습니다 (사내 입고에서 먼저 넣어 주세요)')
        if host and hostname_taken(host, building=building):
            p.append(f"{building.name}에 같은 호스트명이 이미 있습니다")
        sn = (s.serial_number or '').strip()
        owner = serial_owner(sn) if sn else None
        if owner:
            p.append(f"S/N {sn}이(가) 사이트 현황에 이미 있습니다 ({owner.rack.name if owner.rack_id else '랙 없음'} · {owner.hostname})")
        field = ''
        if hw:
            fa = FieldAsset.objects.filter(serial_number__iexact=sn).first() if sn else None
            if fa and fa.rack_servers.filter(rack__isnull=False).exists():
                p.append(f"S/N {sn}의 H/W 현황 장비({fa.hostname})가 이미 다른 랙에 놓여 있습니다")
            field = 'link' if fa else 'new'
        if s.start_u + s.size_u - 1 > total:
            p.append(f"U{s.start_u}~U{s.start_u + s.size_u - 1} 이(가) 랙 높이({total}U)를 넘습니다")
        elif target:
            err = placement_error(target, s.start_u, s.size_u, extra=extra)
            if err:
                p.append(err)
        extra.append((host or s.model_name, s.start_u, s.size_u))
        rows.append({'id': s.id, 'hostname': host, 'model_name': s.model_name, 'serial_number': sn,
                     'type': s.asset_type, 'type_label': TYPE_LABEL.get(s.asset_type, s.asset_type),
                     'hw_type': hw or '', 'start_u': s.start_u, 'size_u': s.size_u, 'field': field, 'problems': p})
    counts = {'server': sum(r['hw_type'] == 'server' for r in rows), 'storage': sum(r['hw_type'] == 'storage' for r in rows),
              'rack_only': sum(not r['hw_type'] for r in rows), 'link': sum(r['field'] == 'link' for r in rows)}
    result = {'problems': problems, 'rows': rows, 'target': target_info, 'counts': counts,
              'where': f"{building.campus.name} › {building.name}", 'site_group': site_group,
              'status_label': RACK_STATUS[status], 'done': False}
    blocked = problems or any(r['problems'] for r in rows)
    if dry_run or blocked:
        return result

    with transaction.atomic():
        if new_rack:
            new_rack.save()
            target = new_rack
        now = timezone.now()
        for s in servers:
            setup = s.setup or {}
            hw = HW_TYPE.get(s.asset_type)
            sn = (s.serial_number or '').strip()
            fa = None
            if hw:
                fa = FieldAsset.objects.filter(serial_number__iexact=sn).first() if sn else None
                fa = fa or FieldAsset(serial_number=sn)
                fa.hostname, fa.hw_type, fa.model_name = s.hostname.strip(), hw, s.model_name or fa.model_name
                fa.complex, fa.site_group = building.campus.name, site_group
                fa.product = product or fa.product
                fa.status = FIELD_STATUS[status]
                fa.ipmi_ip = setup.get('bmc') or fa.ipmi_ip
                fa.public_ip = setup.get('ip') or fa.public_ip
                note = f"[사내 입고에서 넘김 {timezone.localdate():%Y-%m-%d}] {rack.name} U{s.start_u} · PJT {rack.pjt_code or '-'}"
                fa.note = f"{fa.note}\n{note}".strip() if fa.note else note
                fa.locally_modified = True
                fa._change_reason = f"사내 입고 {rack.name}에서 넘김"
                fa.save()
            specs = {'asset_type': RACK_TYPE.get(s.asset_type, 'server'), 'serial_number': sn,
                     'mgmt_ip': _clean_ip(setup.get('bmc')), 'public_ip': _clean_ip(setup.get('ip')),
                     'private_ip': '', 'virtual_ip': '', 'os_version': '', 'power_w': '', 'public_lan': '', 'private_lan': ''}
            mems = [m.spec() for m in s.memories.all()]
            if mems:      # 확정한 메모리 → 사이트 현황 장비 '메모리' 칸 (유지보수 때 조회)
                specs['ram'] = mem_spec.rows_label(mems)
            if fa:
                specs['field_asset_id'] = fa.id
            macs = [f"{m.port} {m.mac}".strip() for m in s.macs.all()]
            desc = '\n'.join([f"[사내 입고에서 넘김] {rack.name} U{s.start_u} · PJT {rack.pjt_code or '-'}"]
                             + ([f"MAC: {', '.join(macs)}"] if macs else []) + ([s.note] if s.note else []))
            sv = ServerAsset.objects.create(rack=target, hostname=s.hostname.strip() or s.model_name, model_name=s.model_name or '-',
                                            start_u=s.start_u, size_u=s.size_u, status=status, description=desc,
                                            specs=specs, field_asset=fa)
            u = s.receiving_unit
            if u:
                u.stage, u.server_asset, u.field_asset = 'ONSITE', sv, fa
                u.save()
            s.origin_rack, s.rack, s.transferred_to, s.transferred_at = rack, None, sv, now
            s.transferred_where = f"{building.campus.name} › {building.name} › {target.name} U{s.start_u}"
            s.save()
    result['done'] = True
    result['target']['id'] = target.id
    return result
