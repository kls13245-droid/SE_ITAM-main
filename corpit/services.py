"""사내 전산 규칙 (2026-12-21 박정식) — 설계: docs/superpowers/specs/2026-12-21-corpit-design.md

상태 흐름
  재고(창고) ─개인 지급(사무실)→ 개인 지급 ─회수(창고)→ 재고
            ─사내 서버 투입(전산실·IDC, 랙 선택)→ 사내 서버 운영 ─회수(창고)→ 재고
            ─고객사 공급→ 끝 / ─폐기→ 끝
  위치 이동(MOVE)은 상태를 바꾸지 않고 같은 종류의 위치·랙 자리만 바꾼다.
  사용자 변경(REASSIGN)은 회수 + 지급 두 줄로 남긴다.
"""
import calendar
import datetime as dt
import re

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from assets.services import ValidationError

from .models import CorpAsset, CorpEvent, CorpLocation, CorpPM, CorpRack

L = CorpLocation
A = CorpAsset
KIND_LABEL = dict(A.KIND_CHOICES)
STATUS_LABEL = dict(A.STATUS_CHOICES)
EVENT_LABEL = dict(CorpEvent.KIND_CHOICES)
LOC_LABEL = dict(L.KIND_CHOICES)

# 상태 ↔ 있을 수 있는 위치 종류
STATUS_LOC = {A.STOCK: (L.WAREHOUSE,), A.ASSIGNED: (L.OFFICE,), A.INSERVICE: (L.ROOM, L.IDC)}
# 이벤트: (허용 출발 상태, 도착 상태)
FLOW = {
    'OUT_ASSIGN': ((A.STOCK,), A.ASSIGNED),
    'OUT_SERVER': ((A.STOCK,), A.INSERVICE),
    'OUT_SUPPLY': ((A.STOCK,), A.SUPPLIED),
    'OUT_DISPOSE': ((A.STOCK,), A.DISPOSED),
    'IN_RETURN': ((A.ASSIGNED, A.INSERVICE), A.STOCK),
    'MOVE': ((A.STOCK, A.ASSIGNED, A.INSERVICE), None),     # None = 그대로
}
PM_DUE_DAYS = 30
EDITABLE = ('kind', 'maker', 'model_name', 'cpu', 'memory', 'disk', 'os', 'hostname', 'ip', 'vendor',
            'team', 'manager_main', 'manager_sub', 'purpose', 'note')


# ---------------------------------------------------------------------------
# 값 변환
# ---------------------------------------------------------------------------
def _s(v):
    return str(v if v is not None else '').strip()


def to_date(v, label, required=False):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    t = _s(v)
    if not t:
        if required:
            raise ValidationError(f'{label}을(를) 넣어 주세요.')
        return None
    try:
        return dt.date.fromisoformat(t[:10].replace('.', '-').replace('/', '-'))
    except ValueError:
        raise ValidationError(f'{label} 형식이 올바르지 않습니다 (예: 2026-12-21): {t}')


def to_pos_int(v, label, required=False):
    t = _s(v)
    if not t:
        if required:
            raise ValidationError(f'{label}을(를) 넣어 주세요.')
        return None
    try:
        n = int(float(t))
    except ValueError:
        raise ValidationError(f'{label}은(는) 숫자여야 합니다: {t}')
    if n < 1:
        raise ValidationError(f'{label}은(는) 1 이상이어야 합니다.')
    return n


def _get(model, v, label):
    if v in (None, ''):
        return None
    if isinstance(v, model):
        return v
    try:
        return model.objects.get(id=int(v))
    except (model.DoesNotExist, ValueError, TypeError):
        raise ValidationError(f'{label}을(를) 찾을 수 없습니다.')


def add_months(d, n):
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def today():
    return timezone.localdate()


# ---------------------------------------------------------------------------
# 관리코드 · S/N
# ---------------------------------------------------------------------------
def next_mgmt_no(kind, on):
    prefix = f"MR-{A.MGMT_PREFIX.get(kind, 'ET')}-{on:%y%m}-"
    last = 0
    for no in A.objects.filter(mgmt_no__startswith=prefix).values_list('mgmt_no', flat=True):
        m = re.fullmatch(re.escape(prefix) + r'(\d+)', no)
        if m:
            last = max(last, int(m.group(1)))
    return f'{prefix}{last + 1:04d}'


def _check_keys(asset, mgmt_no, sn):
    if not sn:
        raise ValidationError('H/W S/N을 넣어 주세요. 사내 전산 장비는 관리코드 + S/N으로 관리합니다.')
    others = A.objects.exclude(id=asset.id) if asset and asset.id else A.objects.all()
    hit = others.filter(serial_number__iexact=sn).first()
    if hit:
        raise ValidationError(f'S/N {sn}은(는) 이미 {hit.mgmt_no}에 등록돼 있습니다.')
    if mgmt_no and others.filter(mgmt_no__iexact=mgmt_no).exists():
        raise ValidationError(f'관리코드 {mgmt_no}은(는) 이미 있습니다.')


def _check_people(team, main):
    if not team:
        raise ValidationError('운영 팀을 넣어 주세요.')
    if not main:
        raise ValidationError('관리 담당(정)을 넣어 주세요.')


def _check_loc(status, loc):
    allowed = STATUS_LOC.get(status)
    if not allowed:
        return
    if loc is None:
        raise ValidationError(f"{STATUS_LABEL[status]} 장비는 위치({'·'.join(LOC_LABEL[k] for k in allowed)})를 골라야 합니다.")
    if loc.kind not in allowed:
        raise ValidationError(f"{STATUS_LABEL[status]} 장비는 {'·'.join(LOC_LABEL[k] for k in allowed)}에만 둘 수 있습니다 "
                              f"({loc.name}은(는) {LOC_LABEL[loc.kind]}).")
    if not loc.is_active:
        raise ValidationError(f'{loc.name}은(는) 사용 안 함 위치입니다.')


def _check_rack(asset, loc, rack, start_u, size_u):
    if rack is None:
        return
    if rack.location_id != (loc.id if loc else None):
        raise ValidationError(f'랙 {rack.name}은(는) {rack.location.name}에 있습니다. 위치를 맞춰 주세요.')
    if start_u is None:
        raise ValidationError('랙에 넣으려면 시작 U를 넣어 주세요.')
    end = start_u + size_u - 1
    if end > rack.total_u:
        raise ValidationError(f'U{start_u}~U{end}는 랙 높이({rack.total_u}U)를 넘습니다.')
    for o in rack.assets.exclude(id=asset.id).exclude(start_u=None):
        if start_u <= o.start_u + o.size_u - 1 and o.start_u <= end:
            raise ValidationError(f'U{start_u}~U{end}가 {o.mgmt_no}(U{o.start_u}~U{o.start_u + o.size_u - 1})와 겹칩니다.')


def where_text(asset):
    if not asset.location:
        return ''
    t = asset.location.name
    if asset.rack:
        t += f' › {asset.rack.name} U{asset.start_u}'
    return t


# ---------------------------------------------------------------------------
# 장비
# ---------------------------------------------------------------------------
def _fill(asset, data):
    for f in EDITABLE:
        if f in data:
            setattr(asset, f, _s(data[f]))
    if asset.kind not in KIND_LABEL:
        raise ValidationError('구분(서버·데스크톱·노트북·기타)을 골라 주세요.')
    if 'purchased_on' in data:
        asset.purchased_on = to_date(data['purchased_on'], '구매일')
    if 'warranty_until' in data:
        asset.warranty_until = to_date(data['warranty_until'], '워런티 만료일')
    if 'pm_cycle_months' in data:
        asset.pm_cycle_months = to_pos_int(data['pm_cycle_months'], 'PM 주기')
    if 'serial_number' in data:
        asset.serial_number = _s(data['serial_number'])
    if 'mgmt_no' in data and _s(data['mgmt_no']):
        asset.mgmt_no = _s(data['mgmt_no'])
    _check_people(asset.team, asset.manager_main)


@transaction.atomic
def create_asset(data, user, *, source='purchase', intake_server=None, event_kind='IN_PURCHASE', event_note=''):
    a = A(kind=_s(data.get('kind')), source=source, intake_server=intake_server, status=A.STOCK)
    _fill(a, data)
    on = to_date(data.get('date'), '입고일') or today()
    loc = _get(L, data.get('location'), '창고')
    _check_loc(A.STOCK, loc)
    a.location = loc
    _check_keys(a, a.mgmt_no, a.serial_number)
    if not a.mgmt_no:
        a.mgmt_no = next_mgmt_no(a.kind, on)
    a.save()
    note = '\n'.join(x for x in (event_note, _s(data.get('event_note'))) if x)
    CorpEvent.objects.create(asset=a, kind=event_kind, date=on, to_where=loc.name, note=note, by=_user(user))
    return a


def update_asset(asset, data, user):
    data = {k: v for k, v in data.items() if k not in ('status', 'location', 'rack', 'start_u')}
    _fill(asset, data)
    _check_keys(asset, asset.mgmt_no, asset.serial_number)
    if 'size_u' in data and asset.rack is None:
        asset.size_u = to_pos_int(data['size_u'], '크기(U)') or 1
    # 고치기는 기본·사양·담당 칸만 저장한다 — 오래된 객체로 불러도 상태·위치·랙을 되돌리지 않게 (2026-12-29)
    asset.save(update_fields=[*EDITABLE, 'purchased_on', 'warranty_until', 'pm_cycle_months', 'serial_number',
                              'mgmt_no', 'size_u', 'updated_at'])
    return asset


def _user(user):
    return user if user is not None and getattr(user, 'is_authenticated', False) else None


@transaction.atomic
def add_event(asset, data, user):
    asset = A.objects.select_for_update().get(id=asset.id)
    kind = _s(data.get('kind'))
    if kind == 'REASSIGN':
        return _reassign(asset, data, user)
    if kind not in FLOW:
        raise ValidationError('처리 종류가 올바르지 않습니다.')
    allowed, to_status = FLOW[kind]
    if asset.status not in allowed:
        hint = ' 먼저 회수해 재고로 돌려 주세요.' if asset.status in (A.ASSIGNED, A.INSERVICE) else ''
        raise ValidationError(f'{STATUS_LABEL[asset.status]} 상태에서는 {EVENT_LABEL[kind]}을(를) 할 수 없습니다.{hint}')
    on = to_date(data.get('date'), '일자') or today()
    before = where_text(asset)
    status = to_status or asset.status
    loc = _get(L, data.get('location'), '위치') if status in STATUS_LOC else None
    _check_loc(status, loc)
    rack = _get(CorpRack, data.get('rack'), '랙') if status == A.INSERVICE else None
    start_u = to_pos_int(data.get('start_u'), '시작 U') if rack else None
    size_u = (to_pos_int(data.get('size_u'), '크기(U)') or asset.size_u or 1) if rack else asset.size_u
    _check_rack(asset, loc, rack, start_u, size_u)
    party = _s(data.get('party'))
    if kind == 'OUT_ASSIGN':
        asset.user_name, asset.dept = _s(data.get('user_name')), _s(data.get('dept'))
        if not asset.user_name:
            raise ValidationError('지급받는 사용자 이름을 넣어 주세요.')
        party = ' · '.join(x for x in (asset.user_name, asset.dept) if x)
    elif kind == 'OUT_SERVER':
        asset.purpose = _s(data.get('purpose'))
        party = asset.purpose
    elif kind == 'IN_RETURN':
        party = ' · '.join(x for x in (asset.user_name, asset.dept) if x) or asset.purpose
        asset.user_name = asset.dept = asset.purpose = ''
    elif kind == 'MOVE' and status == A.INSERVICE and 'purpose' in data:
        asset.purpose = _s(data.get('purpose'))
    elif kind == 'OUT_SUPPLY' and not party:
        raise ValidationError('공급하는 고객사·사이트를 넣어 주세요.')
    asset.status, asset.location, asset.rack, asset.start_u = status, loc, rack, start_u
    asset.size_u = size_u
    asset.save()
    return CorpEvent.objects.create(asset=asset, kind=kind, date=on, from_where=before, to_where=where_text(asset),
                                    party=party, note=_s(data.get('note')), by=_user(user))


def _reassign(asset, data, user):
    """개인 지급 PC 사용자 변경 = 회수 + 지급 두 줄 (위치는 새로 고른 사무실, 없으면 그대로)"""
    if asset.status != A.ASSIGNED:
        raise ValidationError('사용자 변경은 개인 지급 장비만 할 수 있습니다.')
    name = _s(data.get('user_name'))
    if not name:
        raise ValidationError('새 사용자 이름을 넣어 주세요.')
    on = to_date(data.get('date'), '일자') or today()
    loc = _get(L, data.get('location'), '사무실') or asset.location
    _check_loc(A.ASSIGNED, loc)
    old = ' · '.join(x for x in (asset.user_name, asset.dept) if x)
    before = where_text(asset)
    note = _s(data.get('note'))
    CorpEvent.objects.create(asset=asset, kind='IN_RETURN', date=on, from_where=before, to_where=before, party=old,
                             note='사용자 변경' + (f' — {note}' if note else ''), by=_user(user))
    asset.user_name, asset.dept, asset.location = name, _s(data.get('dept')), loc
    asset.save()
    return CorpEvent.objects.create(asset=asset, kind='OUT_ASSIGN', date=on, from_where=before, to_where=where_text(asset),
                                    party=' · '.join(x for x in (asset.user_name, asset.dept) if x),
                                    note='사용자 변경' + (f' — {note}' if note else ''), by=_user(user))


def delete_asset(asset):
    kinds = list(asset.events.values_list('kind', flat=True))
    if len(kinds) > 1 or (kinds and not kinds[0].startswith('IN_')) or asset.pms.exists():
        raise ValidationError('입고 뒤 처리 이력이 있는 장비는 지울 수 없습니다. 폐기로 처리해 주세요.')
    if asset.intake_server_id:
        raise ValidationError('사내 입고에서 돌린 장비는 지울 수 없습니다. 폐기로 처리해 주세요.')
    asset.delete()


INTAKE_KIND = {'server': 'server'}


@transaction.atomic
def from_intake(isrv, data, user):
    """사내 입고(납품 미진행) 장비 → 사내 전산 재고. 사내 입고 장비는 지우지 않고 랙에서 빼 기록으로 남긴다."""
    from intake.models import IntakeServer
    isrv = IntakeServer.objects.select_for_update().select_related('rack').get(id=isrv.id)
    if A.objects.filter(intake_server=isrv).exists():
        raise ValidationError('이미 사내 전산 재고로 돌린 장비입니다.')
    if isrv.rack is None:
        raise ValidationError('사내 입고 랙에 없는 장비입니다(이미 넘긴 장비).')
    sn = _s(isrv.serial_number)
    if not sn:
        raise ValidationError('S/N이 없는 장비는 재고로 돌릴 수 없습니다. 사내 입고에서 S/N을 먼저 넣어 주세요.')
    rack = isrv.rack
    note = f'사내 입고 {rack.name} U{isrv.start_u}에서 전환'
    if rack.pjt_code:
        note += f' · 원래 PJT {rack.pjt_code}'
    payload = dict(data, kind=_s(data.get('kind')) or INTAKE_KIND.get(isrv.asset_type, 'etc'), serial_number=sn,
                   maker=isrv.maker, model_name=isrv.model_name, hostname=isrv.hostname,
                   ip=_s((isrv.setup or {}).get('ip')))
    payload.setdefault('size_u', isrv.size_u)
    a = create_asset(payload, user, source='undelivered', intake_server=isrv, event_kind='IN_UNDELIVERED', event_note=note)
    a.size_u = isrv.size_u or 1
    a.save(update_fields=['size_u'])
    isrv.origin_rack, isrv.rack = rack, None
    isrv.transferred_where = f'사내 전산 재고 › {a.location.name} ({a.mgmt_no})'
    isrv.transferred_at = timezone.now()
    isrv.save()
    return a


# ---------------------------------------------------------------------------
# PM
# ---------------------------------------------------------------------------
def next_pm_date(asset):
    if not asset.pm_cycle_months or asset.status not in (A.ASSIGNED, A.INSERVICE):
        return None
    last = asset.pms.aggregate(d=Max('date'))['d']
    if last is None:
        ev = asset.events.filter(kind__in=('OUT_ASSIGN', 'OUT_SERVER')).order_by('-date', '-id').first()
        if ev is None:
            return None
        last = ev.date
    return add_months(last, asset.pm_cycle_months)


def pm_state(asset, on=None):
    nxt = next_pm_date(asset)
    if nxt is None:
        return None
    on = on or today()
    if nxt < on:
        return 'over'
    if nxt <= on + dt.timedelta(days=PM_DUE_DAYS):
        return 'due'
    return 'ok'


def add_pm(asset, data, user=None):
    if asset.status in (A.SUPPLIED, A.DISPOSED):
        raise ValidationError('고객사 공급·폐기된 장비는 PM을 기록할 수 없습니다.')
    result = _s(data.get('result')) or 'ok'
    if result not in dict(CorpPM.RESULT_CHOICES):
        raise ValidationError('결과(정상·조치·이상)를 골라 주세요.')
    items = data.get('items') or []
    if isinstance(items, str):
        items = [x.strip() for x in items.split(',')]
    return CorpPM.objects.create(asset=asset, date=to_date(data.get('date'), '점검일', required=True),
                                 items=[_s(x) for x in items if _s(x)], result=result,
                                 worker=_s(data.get('worker')), note=_s(data.get('note')))


# ---------------------------------------------------------------------------
# 위치 · 랙
# ---------------------------------------------------------------------------
def save_location(loc, data):
    loc = loc or L()
    if 'name' in data or not loc.id:
        loc.name = _s(data.get('name'))
    if not loc.name:
        raise ValidationError('위치 이름을 넣어 주세요.')
    if L.objects.exclude(id=loc.id).filter(name__iexact=loc.name).exists():
        raise ValidationError(f'{loc.name} 위치가 이미 있습니다.')
    if 'kind' in data or not loc.id:
        kind = _s(data.get('kind'))
        if kind not in LOC_LABEL:
            raise ValidationError('위치 종류(사무실·창고·사내 전산실·외부 IDC)를 골라 주세요.')
        if loc.id and kind != loc.kind and (loc.assets.exists() or loc.racks.exists()):
            raise ValidationError('장비나 랙이 있는 위치는 종류를 바꿀 수 없습니다.')
        loc.kind = kind
    for f in ('address', 'note'):
        if f in data:
            setattr(loc, f, _s(data[f]))
    if 'is_active' in data:
        loc.is_active = bool(data['is_active'])
    loc.save()
    return loc


def delete_location(loc):
    if loc.assets.exists():
        raise ValidationError(f'{loc.name}에 장비가 있어 지울 수 없습니다. 사용 안 함으로 바꿔 주세요.')
    if A.objects.filter(rack__location=loc).exists():
        raise ValidationError(f'{loc.name}의 랙에 장비가 있어 지울 수 없습니다.')
    if CorpEvent.objects.filter(to_where__startswith=loc.name).exists():
        loc.is_active = False          # 이력에 남은 위치는 지우지 않고 숨김
        loc.save()
        return
    loc.racks.all().delete()
    loc.delete()


def save_rack(rack, data):
    rack = rack or CorpRack()
    if 'location' in data or not rack.id:
        loc = _get(L, data.get('location'), '위치')
        if loc is None or loc.kind not in (L.ROOM, L.IDC):
            raise ValidationError('랙은 사내 전산실·외부 IDC 위치에만 둘 수 있습니다.')
        if rack.id and loc.id != rack.location_id and rack.assets.exists():
            raise ValidationError('장비가 있는 랙은 다른 위치로 옮길 수 없습니다.')
        rack.location = loc
    if 'name' in data or not rack.id:
        rack.name = _s(data.get('name'))
    if not rack.name:
        raise ValidationError('랙 이름을 넣어 주세요.')
    if CorpRack.objects.exclude(id=rack.id).filter(location=rack.location, name__iexact=rack.name).exists():
        raise ValidationError(f'{rack.location.name}에 {rack.name} 랙이 이미 있습니다.')
    if 'total_u' in data:
        total = to_pos_int(data['total_u'], '총 U') or 42
        if rack.id:
            top = max((a.start_u + a.size_u - 1 for a in rack.assets.exclude(start_u=None)), default=0)
            if total < top:
                raise ValidationError(f'U{top}까지 장비가 있어 {total}U로 줄일 수 없습니다.')
        rack.total_u = total
    for f in ('floor', 'room', 'note'):
        if f in data:
            setattr(rack, f, _s(data[f]))
    rack.save()
    return rack


def delete_rack(rack):
    if rack.assets.exists():
        raise ValidationError(f'{rack.name}에 장비가 있어 지울 수 없습니다.')
    rack.delete()


# ---------------------------------------------------------------------------
# 응답 모양
# ---------------------------------------------------------------------------
def location_dict(loc):
    return {'id': loc.id, 'name': loc.name, 'kind': loc.kind, 'kind_label': LOC_LABEL[loc.kind],
            'address': loc.address, 'note': loc.note, 'is_active': loc.is_active}


def asset_dict(a, on=None, full=False):
    nxt = next_pm_date(a)
    d = {f: getattr(a, f) for f in ('id', 'mgmt_no', 'serial_number', 'kind', 'maker', 'model_name', 'cpu', 'memory',
                                     'disk', 'os', 'hostname', 'ip', 'vendor', 'team', 'manager_main', 'manager_sub',
                                     'source', 'status', 'user_name', 'dept', 'purpose', 'pm_cycle_months', 'note',
                                     'start_u', 'size_u')}
    d.update(kind_label=KIND_LABEL.get(a.kind, a.kind), status_label=STATUS_LABEL[a.status],
             source_label=dict(A.SOURCE_CHOICES)[a.source],
             purchased_on=a.purchased_on and a.purchased_on.isoformat(),
             warranty_until=a.warranty_until and a.warranty_until.isoformat(),
             location=a.location_id, location_name=a.location.name if a.location else '',
             location_kind=a.location.kind if a.location else '',
             rack=a.rack_id, rack_name=a.rack.name if a.rack else '', where=where_text(a),
             next_pm=nxt and nxt.isoformat(), pm_state=pm_state(a, on),
             intake_server=a.intake_server_id)
    if full:
        d['events'] = [{'id': e.id, 'kind': e.kind, 'kind_label': EVENT_LABEL[e.kind], 'date': e.date.isoformat(),
                        'from_where': e.from_where, 'to_where': e.to_where, 'party': e.party, 'note': e.note,
                        'by': _name(e.by) if e.by else ''} for e in a.events.all()]
        d['pms'] = [pm_dict(p) for p in a.pms.all()]
    return d


def pm_dict(p):
    return {'id': p.id, 'date': p.date.isoformat(), 'items': p.items, 'result': p.result,
            'result_label': dict(CorpPM.RESULT_CHOICES)[p.result], 'worker': p.worker, 'note': p.note}


def rack_dict(r, with_assets=False):
    d = {'id': r.id, 'location': r.location_id, 'location_name': r.location.name, 'name': r.name, 'total_u': r.total_u,
         'floor': r.floor, 'room': r.room, 'note': r.note, 'used_u': 0}
    assets = list(r.assets.exclude(start_u=None))
    d['used_u'] = sum(a.size_u for a in assets)
    if with_assets:
        d['assets'] = [asset_dict(a) for a in assets]
    return d


def _name(u):
    full = f'{u.last_name}{u.first_name}'.strip()
    return full or u.username


def people():
    names = {_name(u) for u in get_user_model().objects.filter(is_active=True)}
    names |= set(A.objects.values_list('manager_main', flat=True)) | set(A.objects.values_list('manager_sub', flat=True))
    return sorted(n for n in names if n)


def teams():
    return sorted(t for t in set(A.objects.values_list('team', flat=True)) if t)


# ---------------------------------------------------------------------------
# 현황 · 외주 연락처 (2026-12-29 박정식)
# ---------------------------------------------------------------------------
VENDOR_FIELDS = ('company', 'sales_name', 'sales_phone', 'maint_name', 'maint_phone', 'note')


def vendor_dict(v):
    d = {f: getattr(v, f) for f in ('id', 'category', *VENDOR_FIELDS, 'order')}
    d['updated_on'] = timezone.localtime(v.updated_at).date().isoformat() if v.updated_at else ''   # 한국 시각 날짜
    d['updated_by'] = _name(v.updated_by) if v.updated_by else ''
    return d


def vendors():
    from .models import CorpVendor
    return [vendor_dict(v) for v in CorpVendor.objects.select_related('updated_by')]


def save_vendor(v, data, user):
    from .models import CorpVendor
    v = v or CorpVendor(order=(CorpVendor.objects.aggregate(m=Max('order'))['m'] or 0) + 10)
    if 'category' in data or not v.id:
        v.category = _s(data.get('category'))
    if not v.category:
        raise ValidationError('항목 이름(예: 서버, NETWORK, GW)을 넣어 주세요.')
    if CorpVendor.objects.exclude(id=v.id).filter(category__iexact=v.category).exists():
        raise ValidationError(f'{v.category} 항목이 이미 있습니다.')
    for f in VENDOR_FIELDS:
        if f in data:
            setattr(v, f, _s(data[f]))
    v.updated_by = _user(user)
    v.save()
    return v


@transaction.atomic
def move_vendor(v, direction):
    from .models import CorpVendor
    rows = list(CorpVendor.objects.select_for_update())
    i = next(k for k, x in enumerate(rows) if x.id == v.id)
    j = i - 1 if direction == 'up' else i + 1
    if 0 <= j < len(rows):
        rows[i], rows[j] = rows[j], rows[i]
    for k, x in enumerate(rows, start=1):
        if x.order != k * 10:
            x.order = k * 10
            x.save(update_fields=['order'])


def home_summary(on=None):
    """현황 숫자 · 위치별 현황. H/W 경고(alerts)는 수집 방식(제조사 관리 도구 API·SNMP)이 정해지면 채운다 — 지금은 빈 목록."""
    on = on or today()
    counts = {k: 0 for k, _ in A.STATUS_CHOICES}
    pm = {'over': 0, 'due': 0}
    places = {loc.id: {**location_dict(loc), 'servers': 0, 'racked': 0, 'pcs': 0, 'stock': 0}
              for loc in L.objects.all()}
    for a in A.objects.select_related('location').prefetch_related('pms', 'events'):
        counts[a.status] += 1
        st = pm_state(a, on)
        if st in pm:
            pm[st] += 1
        p = places.get(a.location_id)
        if p is None:
            continue
        if a.status == A.INSERVICE:
            p['servers'] += 1
            p['racked'] += 1 if a.rack_id else 0
        elif a.status == A.ASSIGNED:
            p['pcs'] += 1
        elif a.status == A.STOCK:
            p['stock'] += 1
    return {'counts': counts, 'pm': pm, 'places': [p for p in places.values() if p['is_active'] or
                                                    p['servers'] or p['pcs'] or p['stock']],
            'alerts': [], 'alerts_ready': False, 'vendors': vendors()}
