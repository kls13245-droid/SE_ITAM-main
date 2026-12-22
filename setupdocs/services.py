"""셋업 문서 업무 규칙 (models.py 머리말 참고)"""
import re

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from assets.services import ValidationError

from .models import HostnameChange, SetupDoc, SetupGuest, SetupUnit

# ---------------------------------------------------------------------------
# 템플릿 제품(시트)과 IP 대역
#   대역표는 아직 정리 전(12/16 강재규: 추후 정리) → 테일러 Setup 문서 값으로 임시 기본값.
#   한 데이터센터에 제품이 많으면 대역이 다를 수 있어 대역 밖은 경고만 한다 (저장은 됨).
# ---------------------------------------------------------------------------
PRODUCTS = ['DM', 'MiDEWS', 'ADC', 'SSAT', 'BLUECATS', 'DAQ', 'MIOS', 'IRIS']
BANDS = {   # 제품: (MGMT 대역 앞부분, Private 대역 앞부분 목록)
    'DM': ('100.100.110.', ('100.100.100.',)),
    'SSAT': ('100.100.110.', ('100.100.100.',)),
    'BLUECATS': ('100.100.110.', ('100.100.100.',)),
    'MiDEWS': ('100.100.171.', ('100.100.150.', '100.100.170.')),
    'ADC': ('100.100.161.', ('100.100.160.',)),
    'DAQ': ('100.100.161.', ('100.100.160.',)),
    'MIOS': ('100.100.251.', ('100.100.250.',)),
    'IRIS': ('100.100.131.', ('100.100.130.',)),
}
IP_RE = re.compile(r'\b(\d{1,3}(?:\.\d{1,3}){3})\b')

UNIT_FIELDS = {   # 칸: 최대 길이
    'hostname': 150, 'mgmt_ip': 200, 'storage_group': 100, 'volume': 300, 'hypervisor_ip': 100, 'guest_name': 150,
    'core': 20, 'mem': 20, 'os': 60, 'local_volume': 200, 'storage_volume': 300, 'ha_volume': 20,
    'public_ip': 200, 'private_ip': 300, 'usable': 60, 'used_by': 200, 'note': 300, 'model_name': 150,
}
GUEST_FIELDS = {'hostname': 150, 'core': 20, 'mem': 20, 'os': 60, 'local_volume': 200, 'storage_volume': 300,
                'public_ip': 200, 'private_ip': 300, 'note': 300}
KINDS = dict(SetupUnit.KIND_CHOICES)
# 같은 스토리지 볼륨 색 (화면·엑셀 같은 순서). 스토리지 장비 줄 순서대로 0, 1, 2 … (6개 넘으면 다시 처음 색)
STORAGE_COLORS = ['DBEAFE', 'DCFCE7', 'FEF3C7', 'FCE7F3', 'EDE9FE', 'CFFAFE']


def storage_colors(units):
    """스토리지 장비 hostname(대문자) → 색 번호. 서버의 Storage Group이 이 hostname이면 같은 색"""
    out = {}
    for u in units:
        if u.kind == 'storage' and u.hostname and u.hostname.upper() not in out:
            out[u.hostname.upper()] = len(out) % len(STORAGE_COLORS)
    return out
MAX_UNITS = 300
MAX_GUESTS = 64


def _t(v, n=None):
    s = '' if v is None else str(v).strip()
    if isinstance(v, float) and v.is_integer():
        s = str(int(v))
    return s[:n] if n else s


def guess_product(*texts):
    """심의 제품·업무명에서 템플릿 제품(시트) 추측. 못 찾으면 ''"""
    joined = ' '.join(_t(x) for x in texts).upper()
    for p in sorted(PRODUCTS, key=len, reverse=True):
        if re.search(rf'(?<![A-Z]){p.upper()}', joined):
            return p
    if re.search(r'MDW|MIDEWS', joined):
        return 'MiDEWS'
    return ''


def ip_warnings(product, field, value):
    """제품 대역 밖이면 경고 문구 목록"""
    band = BANDS.get(product)
    if not band or not value:
        return []
    prefixes = (band[0],) if field == 'mgmt_ip' else band[1]
    out = []
    for ip in IP_RE.findall(value):
        if not ip.startswith(prefixes):
            out.append(f"{ip} — {product} {'MGMT' if field == 'mgmt_ip' else 'Private'} 대역({' / '.join(p + 'x' for p in prefixes)}) 밖")
    return out


# ---------------------------------------------------------------------------
# PJT 코드: 회사 발급 코드만 (core.PjtCode). 없으면 빈 값 + 경고
# ---------------------------------------------------------------------------
def _pick_pjt(code):
    from core.models import PjtCode
    code = _t(code)
    if not code:
        return '', None
    p = PjtCode.objects.filter(code__iexact=code).order_by('-is_active', '-id').first()
    if not p:
        raise ValidationError(f"PJT 코드 '{code}'는 기준정보(monday)에 없습니다. 회사에서 발급한 전사 코드만 넣을 수 있습니다.")
    return p.code, p


def _hostname_clash(doc, hostname, exclude_id=None):
    """같은 PJT코드 안(코드가 없으면 같은 문서 안)에서 같은 hostname이 있는 장비 줄"""
    if not hostname:
        return None
    qs = SetupUnit.objects.filter(hostname__iexact=hostname)
    qs = qs.filter(doc__pjt_code__iexact=doc.pjt_code) if doc.pjt_code else qs.filter(doc=doc)
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    return qs.select_related('doc').first()


# ---------------------------------------------------------------------------
# 화면용 데이터
# ---------------------------------------------------------------------------
def guest_dict(g):
    return {'id': g.id, **{f: getattr(g, f) for f in GUEST_FIELDS}, 'review': g.review_values or {}}


def unit_dict(u, product=''):
    d = {'id': u.id, 'order': u.order, 'kind': u.kind, 'kind_label': KINDS.get(u.kind, u.kind),
         'review_name': u.review_name, 'serial_number': u.serial_number or '', 'locked': u.locked,
         'key': u.key_label, 'key_is_sn': bool(u.serial_number),
         'sn_filled_at': u.sn_filled_at.isoformat() if u.sn_filled_at else None,
         'review': u.review_values or {}, 'spec_item': u.spec_item_id,
         **{f: getattr(u, f) for f in UNIT_FIELDS}}
    d['guests'] = [guest_dict(g) for g in u.guests.all()]
    d['vm_host'] = bool(re.search(r'vsphere|esxi|hyper-?v|proxmox', u.os or '', re.I))   # VM 호스트인데 VM 줄이 없으면 화면에서 안내
    warns = ip_warnings(product, 'mgmt_ip', u.mgmt_ip) + ip_warnings(product, 'private_ip', u.private_ip)
    for g in u.guests.all():
        warns += [f'{g.hostname}: {w}' for w in ip_warnings(product, 'private_ip', g.private_ip)]
    d['ip_warnings'] = warns
    return d


HOSTNAME_MAX = 14   # 15자리 미만 (Windows 컴퓨터 이름 제한). 규칙: 라인-제품-용도. 넘어도 저장은 되고 경고만 (2026-12-22 강재규)


def long_hostnames(units):
    names = [n for u in units for n in [u.hostname, *(g.hostname for g in u.guests.all())] if n]
    return [n for n in names if len(n) > HOSTNAME_MAX]


def _diffs(units):
    """심의와 다르게 고친 칸 [{unit, guest, field, review, now}]"""
    out = []
    for u in units:
        for f, v in (u.review_values or {}).items():
            if f in UNIT_FIELDS and _t(v) != _t(getattr(u, f)):
                out.append({'unit': u.id, 'name': u.hostname, 'field': f, 'review': _t(v), 'now': _t(getattr(u, f))})
        for g in u.guests.all():
            for f, v in (g.review_values or {}).items():
                if f in GUEST_FIELDS and _t(v) != _t(getattr(g, f)):
                    out.append({'unit': u.id, 'guest': g.id, 'name': g.hostname, 'field': f, 'review': _t(v),
                                'now': _t(getattr(g, f))})
    return out


def checks(doc, units=None):
    """넘기기 전 확인 [{level: ok|warn|error, text}] — error가 있으면 넘길 수 없음. PJT 코드 없음은 warn(넘김 허용)"""
    units = list(units if units is not None else doc.units.all())
    out = []
    if not doc.pjt_code:
        out.append({'level': 'warn', 'text': 'PJT 코드 없음 — 넘길 수 있음 (코드 넣을 때까지 계속 경고)'})
    if not units:
        out.append({'level': 'error', 'text': '장비 줄이 없습니다.'})
    empty = [u for u in units if not u.hostname]
    if empty:
        out.append({'level': 'error', 'text': f'hostname 빈 장비 줄 {len(empty)}개'})
    seen, dup = {}, set()
    for u in units:
        k = u.hostname.upper()
        if k and k in seen:
            dup.add(u.hostname)
        seen[k] = True
    if dup:
        out.append({'level': 'error', 'text': f"문서 안 hostname 중복: {', '.join(sorted(dup))}"})
    if units and not empty and not dup:
        out.append({'level': 'ok', 'text': f'대별 hostname {len(units)}대 모두 있음 · 중복 0'})
    long = long_hostnames(units)
    if long:
        out.append({'level': 'warn', 'text': f"hostname {HOSTNAME_MAX}자 초과 {len(long)}개 (경고만): "
                                             + ', '.join(f'{n}({len(n)}자)' for n in long[:5]) + (' …' if len(long) > 5 else '')})
    n_ip = sum(len(ip_warnings(doc.product, 'mgmt_ip', u.mgmt_ip) + ip_warnings(doc.product, 'private_ip', u.private_ip))
               for u in units)
    if n_ip:
        out.append({'level': 'warn', 'text': f'제품 대역 밖 IP {n_ip}개 (경고만)'})
    return out


def doc_summary(doc, n_units=None, n_sn=None):
    return {
        'id': doc.id, 'title': doc.title, 'source': doc.source, 'source_label': doc.get_source_display(),
        'case': doc.case_id, 'case_title': doc.case.title if doc.case_id else '',
        'review_project': doc.review_project_id,
        'pjt_code': doc.pjt_code, 'pjt_missing': not doc.pjt_code, 'product': doc.product, 'site': doc.site,
        'kind': doc.kind, 'status': doc.status, 'status_label': doc.get_status_display(), 'version': doc.version,
        'next_step': doc.next_step, 'note': doc.note,
        'handed_at': doc.handed_at.isoformat() if doc.handed_at else None,
        'updated_at': doc.updated_at.isoformat() if doc.updated_at else None,
        'created_by': doc.created_by.username if doc.created_by_id else '',
        'units': n_units, 'sn_filled': n_sn,
    }


def doc_list():
    qs = (SetupDoc.objects.select_related('case', 'created_by')
          .annotate(n_units=Count('units', distinct=True),
                    n_sn=Count('units', filter=Q(units__serial_number__isnull=False), distinct=True)))
    return [doc_summary(d, d.n_units, d.n_sn) for d in qs]


def doc_detail(doc):
    units = list(doc.units.prefetch_related('guests'))
    changes = HostnameChange.objects.filter(unit__doc=doc).select_related('unit', 'changed_by')[:100]
    return {
        **doc_summary(doc, len(units), sum(1 for u in units if u.serial_number)),
        'unit_rows': [unit_dict(u, doc.product) for u in units],
        'diffs': _diffs(units),
        'changes': [{'id': c.id, 'unit': c.unit_id, 'old': c.old, 'new': c.new, 'reason': c.reason,
                     'version': c.doc_version, 'by': c.changed_by.username if c.changed_by_id else '',
                     'at': c.changed_at.isoformat()} for c in changes],
        'checks': checks(doc, units),
        'storage_colors': storage_colors(units),
        'products': PRODUCTS,
        'bands': {'mgmt': BANDS[doc.product][0] + 'x', 'private': ' / '.join(p + 'x' for p in BANDS[doc.product][1])}
        if doc.product in BANDS else None,
    }


def sources():
    """새 문서에서 고를 수 있는 심의건: 완료(DONE·RECEIVED)·승인 이후 상태"""
    from reviews.models import ReviewCase
    qs = (ReviewCase.objects.reviews().filter(status__in=['DONE', 'RECEIVED', 'APPROVED', 'PURCHASE'])
          .prefetch_related('projects', 'pjts').order_by('-id')[:200])
    out = []
    for c in qs:
        out.append({'id': c.id, 'title': c.title, 'line': c.line, 'product': c.product, 'status': c.get_status_display(),
                    'projects': [{'id': p.id, 'name': p.name, 'product': p.product} for p in c.projects.all()],
                    'pjt_codes': [p.code for p in c.pjts.all()],
                    'template': guess_product(c.product, c.title)})
    return out


# ---------------------------------------------------------------------------
# 만들기
# ---------------------------------------------------------------------------
def _guest_os_list(calc, win_ver=''):
    """SW 수량 산정의 VM 수(Windows·Linux·무상 Linux) → VM 순서대로 OS 이름 목록 (2026-12-16 강민수 수정 요청)
    예: Windows 2 · Linux 2 → ['Windows Server 2022', 'Windows Server 2022', 'RHEL', 'RHEL']"""
    from reviews.spec import num
    used = (calc or {}).get('sw_used') or {}
    win = 'Windows Server' + (f' {win_ver}' if win_ver else '')
    out = []
    for key, name in (('vm_win', win), ('vm_linux', 'RHEL'), ('vm_free', 'Linux (무상)')):
        out += [name] * int(num(used.get(key)) or 0)
    return out


def _storage_usable(calc, item_data):
    """스토리지 구매 사양의 usable 합 (예: '40.4TB'). 디스크 단위가 섞이면 TB로 맞춤. 없으면 ''"""
    from reviews.spec import clean_num, num
    raw = (item_data or {}).get('disks') or []
    total, unit_seen = 0.0, set()
    for i, dk in enumerate((calc or {}).get('disks') or []):
        u = num(dk.get('usable'))
        if u is None or i >= len(raw):
            continue
        unit = _t(raw[i].get('unit')).upper() or 'TB'
        unit_seen.add(unit)
        total += u / 1000 if unit == 'GB' else u
    if not unit_seen or not total:
        return ''
    if unit_seen == {'GB'}:
        return f'{clean_num(round(total * 1000, 1))}GB'
    return f'{clean_num(round(total, 2))}TB'


def _review_items(case):
    """심의 구매 사양 줄(item_dict). 2024 양식처럼 숫자로 온 칸(메모리 32 등)은 글로 — 계산의 CIS 코드 조회가 글만 받음"""
    from reviews.services import item_dict
    items = [item_dict(o) for o in case.spec_items.all().order_by('order', 'id')]
    for d in items:
        if d['block'] == 'server':
            d['data'] = {k: (_t(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and k in ('mem', 'cpu') else v)
                         for k, v in d['data'].items()}
    return items


def _units_from_review(case, project=None):
    """심의 구매 사양 → 장비 줄 계획 [{kind, spec_item, review_name, hostname, model_name, core, mem, os, usable, guests[]}]
    서버(기존 장비 제외)·스토리지·NW(스위치)·ETC(KVM·SAN, Rack은 넣지 않음). 수량 n줄은 대별로 펼침(A/S·01~03).
    (2026-12-16 수정) 값은 심의 화면과 같은 계산(reviews.spec.compute)에서 가져온다:
      서버 Core = 물리 코어(CPU 코어 × CPU 수), MEM = 메모리 합(GB) — 'DDR5 32GB'처럼 글로 된 메모리도 읽음
      VM 호스트의 VM 줄 = 리소스 산정 VM 줄(이름·vCore·메모리). 리소스 산정을 안 채웠으면 SW 수량 산정 VM 수만큼 빈 줄.
        VM OS는 SW 수량 산정 Windows·Linux 수 순서로 채움 (Windows 버전은 License 줄에서 고른 것)
      스토리지 Usable 용량 = 구매 사양 디스크 usable 합, 사용 제품 = 심의 제품"""
    from reviews import spec
    from reviews.models import ReviewDiagram
    from reviews.rack import unit_names
    from reviews.services import item_dict
    master = spec.Master.from_db()
    res = ReviewDiagram.objects.filter(case=case, kind='res').first()
    res_rows = ((res.data if res else {}) or {}).get('rows') or {}
    all_items = _review_items(case)
    calc = {d['id']: c for d, c in zip(all_items, spec.compute(all_items, master)['rows'])}
    win_ver = next(iter(v for v in spec.win_choice(all_items).values() if v), '')
    items = case.spec_items.all().order_by('order', 'id')
    if project:
        items = items.filter(project=project)
    used_by = _t(project.product if project else '') or _t(case.product)
    plan = []
    pending = {}   # 리소스 산정 VM 줄이 없는 VM 호스트 구매 사양 줄 id → VM OS 목록
    for it in items:
        if it.origin == 'existing':
            continue
        if it.block == 'server':
            kind = 'server'
        elif it.block == 'storage':
            kind = 'storage'
        elif it.block == 'nw':
            kind = 'switch'
        elif it.block == 'etc':
            k = _t(it.kind).upper()
            if k == 'KVM':
                kind = 'kvm'
            elif k == 'SAN':
                kind = 'san'
            else:
                continue   # Rack 등은 장비 줄이 아님
        else:
            continue
        qty = max(1, int(round(it.qty or 1)))
        names = unit_names(it.name, qty)
        d = spec.normalize_server(it.data) if kind == 'server' else (it.data or {})
        c = calc.get(it.id) or {}
        core = mem = os_name = usable = ''
        guests = []
        if kind == 'server':
            per = spec.num(c.get('cores'))
            cq = spec.num(d.get('cpu_qty'))
            core = _t(spec.clean_num(per * cq)) if per and cq else _t(d.get('core'))
            mem = _t(c.get('mem_total'))
            os_name = _t(d.get('os'))
            if c.get('vm'):
                os_list = _guest_os_list(c, win_ver)
                saved = (res_rows.get(str(it.id)) or {}).get('guests')
                if isinstance(saved, list) and saved:
                    rows = [g if isinstance(g, dict) else {} for g in saved]
                    for gi, g in enumerate(rows):
                        guests.append({'hostname': _t(g.get('E'), 150), 'core': _t(g.get('S'), 20), 'mem': _t(g.get('AA'), 20),
                                       'os': os_list[gi] if gi < len(os_list) else ''})
                else:   # 리소스 산정 VM 줄 없음 → 아래에서 SW 아키텍처 VM, 그것도 없으면 SW 수량 산정 VM 수
                    pending[it.id] = os_list
        elif kind == 'storage':
            usable = _storage_usable(c, d)
        per_unit = [[] for _ in names]
        for g in guests:   # 이름 끝 번호(-01·-02)가 대 번호면 그 대에, 아니면 첫 대에
            m = re.search(r'-(\d+)$', g['hostname'])
            i = int(m.group(1)) - 1 if m and 0 < int(m.group(1)) <= len(names) else 0
            per_unit[i].append(g)
        model_name = ' '.join(x for x in (_t(it.maker), _t(it.model)) if x)
        for i, n in enumerate(names):
            plan.append({'kind': kind, 'spec_item': it, 'review_name': _t(it.name, 100), 'hostname': _t(n, 150),
                         'model_name': model_name[:150], 'core': core, 'mem': mem, 'os': os_name[:60],
                         'usable': usable[:60], 'used_by': used_by[:200] if kind == 'storage' else '',
                         'guests': per_unit[i], '_item': it.id})
    if pending:
        _fill_pending_vms(case, all_items, plan, pending)
    for p in plan:
        p.pop('_item', None)
    return plan


def _place(guests, units):
    """VM 줄을 대에 나눔: 이름 끝 번호(-01·-02)가 대 번호면 그 대, 아니면 첫 대"""
    for g in guests:
        m = re.search(r'-(\d+)$', g['hostname'])
        i = int(m.group(1)) - 1 if m and 0 < int(m.group(1)) <= len(units) else 0
        units[i]['guests'].append(g)


def _fill_pending_vms(case, all_items, plan, pending):
    """리소스 산정에 VM 줄이 없는 VM 호스트 (12/16: VM이 미리 안 만들어지던 것)
      1) SW 아키텍처 탭에서 그 서버 박스에 적은 VM 이름 (박스 = 같은 역할 서버 묶음, 예: SVR-01~03)
      2) 그것도 없으면 SW 수량 산정 VM 수(Windows·Linux·무상 Linux)만큼 빈 VM 줄 (첫 대)"""
    from reviews import spec, swarch
    from reviews.services import diagram_data
    try:
        boxes = swarch.layout(all_items, diagram_data(case, 'sw'), diagram_data(case, 'res'))['boxes']
    except Exception:   # SW 아키텍처를 못 읽어도 셋업 문서는 만든다 (VM 수로 채움)
        boxes = []
    host_ids = {}
    for d in all_items:
        if d['block'] == 'server':
            host_ids.setdefault(spec._host_name(d), []).append(d['id'])
    done = set()
    for b in boxes:
        ids = [i for m in b.get('members') or [] for i in host_ids.get(m, []) if i in pending]
        # SW 아키텍처 화면에서 직접 적은 VM만 (자동 VM 박스는 리소스 산정 이름을 다시 보여 주는 것이라 겹침)
        names = [_t(v.get('name'), 150) for v in b.get('vms') or [] if _t(v.get('name'))] if 'vms' in (b.get('edited') or []) else []
        if not ids or not names:
            continue
        os_list = [o for i in ids for o in pending[i]]
        units = [p for p in plan if p['_item'] in ids and p['kind'] == 'server']
        _place([{'hostname': n, 'core': '', 'mem': '', 'os': os_list[gi] if gi < len(os_list) else _t(b.get('vm_os'), 60)}
                for gi, n in enumerate(names)], units)
        done.update(ids)
    for item_id, os_list in pending.items():
        if item_id in done or not os_list:
            continue
        units = [p for p in plan if p['_item'] == item_id]
        units[0]['guests'] += [{'hostname': '', 'core': '', 'mem': '', 'os': o} for o in os_list]


@transaction.atomic
def refill_vms(doc):
    """심의에서 VM 다시 가져오기: VM 줄이 하나도 없는 VM 호스트 서버에만 심의의 VM 줄을 넣음 (있는 VM 줄은 그대로).
    문서를 만든 뒤 심의(리소스 산정·SW 아키텍처·SW 수량 산정)를 채웠거나, 예전 방식으로 만든 문서용. 넣은 VM 수"""
    if doc.source != 'review' or not doc.case_id:
        raise ValidationError('심의 기반 문서에서만 가져올 수 있습니다.')
    if doc.status == 'DONE':
        raise ValidationError('입고가 끝난 문서는 고칠 수 없습니다.')
    plan = _units_from_review(doc.case, doc.review_project)
    by_key = {}
    for p in plan:
        if p['kind'] == 'server':
            by_key.setdefault((p['spec_item'].id, p['review_name']), []).append(p)
    seen, n = {}, 0
    for u in doc.units.filter(kind='server').order_by('order', 'id'):
        k = (u.spec_item_id, u.review_name)
        i = seen.get(k, 0)
        seen[k] = i + 1
        cand = by_key.get(k) or []
        if i >= len(cand) or u.guests.exists():
            continue
        for j, g in enumerate(cand[i]['guests'][:MAX_GUESTS]):
            SetupGuest.objects.create(unit=u, order=j, review_values=dict(g),
                                      **{f: _t(v, GUEST_FIELDS[f]) for f, v in g.items() if f in GUEST_FIELDS})
            n += 1
    doc.save(update_fields=['updated_at'])
    return n


@transaction.atomic
def create_doc(data, user=None):
    from reviews.models import ReviewCase, ReviewProject
    source = data.get('source') or 'review'
    if source not in ('review', 'none'):
        raise ValidationError('출처는 심의 기반 또는 심의 없음이어야 합니다.')
    pjt_code, pjt = _pick_pjt(data.get('pjt_code'))
    doc = SetupDoc(source=source, pjt_code=pjt_code, pjt=pjt, created_by=user if user and user.is_authenticated else None,
                   site=_t(data.get('site'), 100), kind=_t(data.get('kind'), 30), note=_t(data.get('note')))
    plan = []
    if source == 'review':
        if not data.get('case'):
            raise ValidationError('심의건을 골라 주세요.')
        case = ReviewCase.objects.reviews().get(id=int(data['case']))
        project = None
        if data.get('review_project'):
            project = ReviewProject.objects.get(id=int(data['review_project']), case=case)
        doc.case, doc.review_project = case, project
        doc.product = _t(data.get('product'), 30) or guess_product(project.product if project else '', case.product, case.title)
        doc.site = doc.site or _t(case.line, 100)
        doc.title = _t(data.get('title'), 200) or f"{project.name if project else case.title} — 셋업 문서"
        plan = _units_from_review(case, project)
        if not plan:
            raise ValidationError('심의 구매 사양에 장비 줄로 만들 줄(신규 서버·스토리지·스위치·KVM·SAN)이 없습니다.')
    else:
        doc.product = _t(data.get('product'), 30)
        doc.title = _t(data.get('title'), 200)
        if not doc.title:
            raise ValidationError('문서 이름을 넣어 주세요.')
        copy = data.get('copy_from')
        if copy:
            src = SetupDoc.objects.get(id=int(copy))
            for u in src.units.prefetch_related('guests'):
                plan.append({'kind': u.kind, 'review_name': '', 'model_name': u.model_name,
                             **{f: getattr(u, f) for f in UNIT_FIELDS if f != 'hostname'}, 'hostname': u.hostname,
                             'guests': [{f: getattr(g, f) for f in GUEST_FIELDS} for g in u.guests.all()], 'copied': True})
        else:
            counts = data.get('counts') or {}
            for kind in ('server', 'storage', 'san', 'switch', 'kvm'):
                n = int(counts.get(kind) or 0)
                if n < 0 or n > MAX_UNITS:
                    raise ValidationError('대수가 올바르지 않습니다.')
                plan += [{'kind': kind, 'hostname': '', 'guests': []} for _ in range(n)]
    if len(plan) > MAX_UNITS:
        raise ValidationError(f'장비 줄은 {MAX_UNITS}개까지입니다.')
    doc.save()
    for i, p in enumerate(plan):
        guests = p.pop('guests', [])
        copied = p.pop('copied', False)
        review = {} if copied or source == 'none' else {k: p.get(k, '') for k in ('hostname', 'core', 'mem', 'os', 'usable', 'used_by')
                                                         if k in ('hostname', 'core', 'mem', 'os') or p.get(k)}
        u = SetupUnit(doc=doc, order=i, review_values=review, **{k: v for k, v in p.items()
                                                                 if k in UNIT_FIELDS or k in ('kind', 'spec_item', 'review_name')})
        if _hostname_clash(doc, u.hostname):
            other = _hostname_clash(doc, u.hostname)
            raise ValidationError(f"hostname '{u.hostname}'이(가) 같은 PJT 코드의 다른 셋업 문서('{other.doc.title}')에 이미 있습니다.")
        u.save()
        for j, g in enumerate(guests[:MAX_GUESTS]):
            SetupGuest.objects.create(unit=u, order=j, review_values={} if copied or source == 'none' else dict(g),
                                      **{k: _t(v, GUEST_FIELDS[k]) for k, v in g.items() if k in GUEST_FIELDS})
    return doc


def save_doc(doc, data):
    for f, n in (('title', 200), ('site', 100), ('kind', 30)):
        if f in data:
            setattr(doc, f, _t(data[f], n))
    if 'note' in data:
        doc.note = _t(data['note'])
    if 'product' in data:
        doc.product = _t(data['product'], 30)
    if not doc.title:
        raise ValidationError('문서 이름을 넣어 주세요.')
    if 'pjt_code' in data:
        code, pjt = _pick_pjt(data['pjt_code'])
        if code.upper() != (doc.pjt_code or '').upper():
            # 새 PJT 코드 안에서 hostname이 겹치면 막음 (키 = PJT코드 + HOSTNAME)
            for u in doc.units.all():
                clash = SetupUnit.objects.filter(hostname__iexact=u.hostname, doc__pjt_code__iexact=code).exclude(doc=doc).first() \
                    if code and u.hostname else None
                if clash:
                    raise ValidationError(f"PJT 코드 {code} 안에 hostname '{u.hostname}'이(가) 이미 있습니다 ('{clash.doc.title}').")
        doc.pjt_code, doc.pjt = code, pjt
    doc.save()
    return doc


@transaction.atomic
def save_unit(unit, data, user=None):
    doc = unit.doc
    if doc.status == 'DONE':
        raise ValidationError('입고가 끝난 문서는 고칠 수 없습니다.')
    if 'kind' in data:
        if data['kind'] not in KINDS:
            raise ValidationError('장비 종류가 올바르지 않습니다.')
        unit.kind = data['kind']
    old = unit.hostname
    for f, n in UNIT_FIELDS.items():
        if f in data:
            setattr(unit, f, _t(data[f], n))
    if unit.hostname != old:
        if unit.locked:
            raise ValidationError('hostname이 잠겨 있습니다 (넘긴 뒤). 바꾸려면 예외 절차가 필요합니다.')
        clash = _hostname_clash(doc, unit.hostname, exclude_id=unit.id)
        if clash:
            where = '이 문서' if clash.doc_id == doc.id else f"'{clash.doc.title}'"
            raise ValidationError(f"hostname '{unit.hostname}'이(가) 같은 PJT 코드 안({where})에 이미 있습니다.")
        if old:   # 처음 채우는 것은 이력으로 남기지 않음
            HostnameChange.objects.create(unit=unit, old=old, new=unit.hostname, reason=_t(data.get('reason'), 300),
                                          doc_version=doc.version, changed_by=user if user and user.is_authenticated else None)
    unit.save()
    if 'guests' in data:
        save_guests(unit, data['guests'])
    doc.save(update_fields=['updated_at'])
    return unit


def save_guests(unit, rows):
    if not isinstance(rows, list) or len(rows) > MAX_GUESTS:
        raise ValidationError(f'VM은 {MAX_GUESTS}개까지입니다.')
    keep = []
    old = {g.id: g for g in unit.guests.all()}
    for i, r in enumerate(rows):
        g = old.get(r.get('id')) or SetupGuest(unit=unit)
        g.order = i
        for f, n in GUEST_FIELDS.items():
            if f in r:
                setattr(g, f, _t(r[f], n))
        g.save()
        keep.append(g.id)
    unit.guests.exclude(id__in=keep).delete()


@transaction.atomic
def move_guest(guest, to_unit_id):
    """VM 줄을 같은 문서의 다른 서버로 옮김 (12/16: 심의엔 VM이 묶음 서버 줄(A/S·01~03)에 같이 적혀 있어
    어느 대에 둘지 정해지지 않음 → 기본은 이름 끝 번호, 없으면 첫 대. 화면 '호스트' 칸에서 옮김). 서버를 늘리는 것이 아니라 관리자 확인 없음"""
    unit = guest.unit
    doc = unit.doc
    if doc.status == 'DONE':
        raise ValidationError('입고가 끝난 문서는 고칠 수 없습니다.')
    to = SetupUnit.objects.get(id=int(to_unit_id), doc=doc)
    if to.kind != 'server':
        raise ValidationError('VM은 서버 줄로만 옮길 수 있습니다.')
    if to.id == unit.id:
        return guest
    if to.guests.count() >= MAX_GUESTS:
        raise ValidationError(f'VM은 서버 한 대에 {MAX_GUESTS}개까지입니다.')
    last = to.guests.order_by('-order').first()
    guest.unit, guest.order = to, (last.order + 1) if last else 0
    guest.save()
    doc.save(update_fields=['updated_at'])
    return guest


def add_unit(doc, data):
    """장비 줄 더하기 = 추가 구매와 같아 관리자 확인 뒤에만 (views에서 require_admin_confirm). VM 줄은 save_guests로 자유롭게"""
    if doc.status != 'DRAFT':
        raise ValidationError('작성 중인 문서에만 장비 줄을 더할 수 있습니다.')
    if doc.units.count() >= MAX_UNITS:
        raise ValidationError(f'장비 줄은 {MAX_UNITS}개까지입니다.')
    kind = data.get('kind') or 'server'
    if kind not in KINDS:
        raise ValidationError('장비 종류가 올바르지 않습니다.')
    hostname = _t(data.get('hostname'), 150)
    if _hostname_clash(doc, hostname):
        raise ValidationError(f"hostname '{hostname}'이(가) 같은 PJT 코드 안에 이미 있습니다.")
    last = doc.units.order_by('-order').first()
    return SetupUnit.objects.create(doc=doc, kind=kind, hostname=hostname, order=(last.order + 1) if last else 0)


def delete_unit(unit):
    """장비 줄 지우기도 관리자 확인 뒤에만 (views)"""
    if unit.doc.status != 'DRAFT':
        raise ValidationError('작성 중인 문서에서만 장비 줄을 지울 수 있습니다.')
    unit.delete()


@transaction.atomic
def hand_over(doc, user=None):
    """넘기기: hostname 잠금 → 유지보수 › 5 사내 입고 (심의 기반도 입고로, 12/16 수정). PJT 코드가 없어도 넘김(경고)"""
    if doc.status != 'DRAFT':
        raise ValidationError('이미 넘긴 문서입니다.')
    errs = [c['text'] for c in checks(doc) if c['level'] == 'error']
    if errs:
        raise ValidationError('넘길 수 없습니다: ' + ' · '.join(errs))
    doc.units.update(locked=True)
    doc.status, doc.handed_at = 'HANDED', timezone.now()
    doc.handed_by = user if user and user.is_authenticated else None
    doc.save()
    return doc


@transaction.atomic
def fill_sn(unit, sn):
    """입고: 잠근 hostname 줄에 S/N을 채움 → 이 줄의 키는 S/N. 모두 채우면 입고 완료"""
    doc = unit.doc
    if doc.status not in ('HANDED', 'RECEIVING', 'DONE'):
        raise ValidationError('넘긴(hostname 잠금) 문서에서만 S/N을 채웁니다.')
    sn = _t(sn, 100)
    if sn:
        other = SetupUnit.objects.filter(serial_number__iexact=sn).exclude(id=unit.id).select_related('doc').first()
        if other:
            raise ValidationError(f"S/N {sn}은(는) 이미 다른 장비 줄('{other.doc.title}' · {other.hostname})에 있습니다.")
    unit.serial_number = sn or None
    unit.sn_filled_at = timezone.now() if sn else None
    unit.save()
    units = doc.units.all()
    filled = units.filter(serial_number__isnull=False).count()
    doc.status = 'DONE' if filled == units.count() else ('RECEIVING' if filled else 'HANDED')
    doc.save()
    return unit


# ---------------------------------------------------------------------------
# 랙 실장도 (2026-12-21 요청): 심의 PPT '[별첨] Rack 실장도'와 같은 배치를 셋업 문서에 붙인다
#   - 배치(랙 번호·U 위치·크기)는 심의 '구성도 편집 › 랙 실장도'에 저장한 값 그대로 (reviews.services.rack_layout)
#   - 랙 그림 + 실장 표(No·Product·HOST·전기·LAN·P.IP·V.IP·Private·합계)까지 넣고, 그 오른쪽 요약표·SPEC 표는 넣지 않음
#     (12/21 수정: 처음엔 실장 표도 뺐으나 그림과 실장 표가 필요한 부분)
#   - 장비 앞면: 유지보수 랙 실장도와 같은 Visio 스텐실 그림(assets.rack_faces)이 있으면 그 그림,
#     없으면 벤더 모양 (PPT 엔진 VENDORS: 몸체 색·벤더 색 귀·벤더 이름) — 심의 PPT도 같은 순서 (12/21)
#   - 장비 이름은 셋업 문서 hostname(바꿨으면 바뀐 이름)과 S/N으로 보여 주고, 이 문서 밖 장비(기존·다른 과제)는 회색
# ---------------------------------------------------------------------------
RACK_KIND_LABEL = {'server': '서버', 'gpu': 'GPU 서버', 'ctr': '엔트리급 서버', 'switch': '스위치', 'kvm': 'KVM',
                   'storage': '스토리지', 'shelf': '디스크 선반', 'etc': '기타'}


def _unit_by_rack_key(doc):
    """셋업 장비 줄 → 심의 랙 키 '<구매 사양 줄 id>#<대 순번>'. 대 순번은 심의 hostname(묶음 이름 펼침)으로 찾고,
    못 찾으면 같은 구매 사양 줄 안 순서"""
    from reviews.rack import unit_names
    out, pos = {}, {}
    for u in doc.units.select_related('spec_item').order_by('order', 'id'):
        it = u.spec_item
        if not it:
            continue
        i = pos.get(it.id, 0)
        pos[it.id] = i + 1
        names = [n.upper() for n in unit_names(it.name or it.model or '', max(1, int(round(it.qty or 1))))]
        rv = _t((u.review_values or {}).get('hostname')).upper()
        if rv and rv in names:
            i = names.index(rv)
        key = f'{it.id}#{i}'
        out.setdefault(key, u)
    return out


def rack_view(doc):
    """{'available', 'reason', 'racks': [{no, u, size_text, devs: [...]}], 'rows': [...], 'unplaced': [...], 'warnings'}"""
    empty = {'available': False, 'racks': [], 'rows': [], 'unplaced': [], 'warnings': []}
    if doc.source != 'review' or not doc.case_id:
        return {**empty, 'reason': '심의 없는 문서는 심의 랙 실장도가 없습니다.'}
    from assets import rack_faces
    from reviews import rack as rk
    from reviews.engine.make_ppt import VENDORS, vendor_of
    from reviews.services import diagram_data, ppt_projects, rack_product
    case = doc.case
    try:
        lay = rk.layout(_review_items(case), diagram_data(case, 'rack'), rack_product(case))
        names = {p['id']: p['name'] for p in ppt_projects(case)}
    except Exception as e:   # 심의 값이 덜 채워져 계산을 못 해도 셋업 문서는 열려야 함
        return {**empty, 'reason': f'심의 랙 실장도를 계산하지 못했습니다: {e}'}
    if not lay['racks']:
        return {**empty, 'reason': '심의 구매 사양에 랙(ETC 유형 Rack) 줄이 없습니다.'}
    by_key = _unit_by_rack_key(doc)
    used = set()
    racks = [{'no': r['no'], 'u': r['u'], 'size_text': r.get('size_text') or f"{r['u']}U", 'devs': []} for r in lay['racks']]
    rows = []
    for d in lay['devices']:
        if d.get('u') is None:
            continue
        parent = by_key.get(d.get('parent')) if d['kind'] == 'shelf' else None
        u = by_key.get(d['key'])
        if u:
            used.add(u.id)
        host = (u.hostname or d['host']) if u else d['host']
        if parent and parent.hostname:
            host = f"{parent.hostname} Disk Shelf #{d['key'].rsplit('s', 1)[-1]}"
        top = d['u'] + d['size'] - 1
        v = d['val']
        vk = vendor_of(d.get('maker'), d.get('model'))
        dev = {'key': d['key'], 'rack': d['rack'], 'u': d['u'], 'top': top, 'size': d['size'], 'kind': d['kind'],
               'kind_label': RACK_KIND_LABEL.get(d['kind'], d['kind']), 'host': host, 'review_host': d['host'],
               'model': ' '.join(x for x in (d.get('maker'), d.get('model')) if x),
               'face_model': d.get('model') or d.get('maker') or '',   # 앞면 글: 벤더 이름은 따로 표시하므로 모델만
               'unit': u.id if u else (parent.id if parent else None), 'sn': (u.serial_number or '') if u else '',
               'mine': bool(u or parent), 'existing': bool(d.get('existing')),
               'position': f"U{d['u']}" if d['size'] == 1 else f"U{d['u']}~U{top}",
               # 실장 표 칸 (심의 PPT 실장도와 같은 값 · Product는 서버만)
               'product': (names.get(d.get('project')) or rack_product(case)) if d['kind'] in ('server', 'gpu') else '',
               'w': v['w'], 'lan': v['lan'], 'pip': v['pip'], 'vip': v['ha'] + v['vm'], 'priv': v['priv'],
               'vendor': vk, 'vendor_label': VENDORS[vk][0], 'vendor_color': VENDORS[vk][1],
               'vendor_body': VENDORS[vk][2], 'vendor_tint': VENDORS[vk][3],
               'face': rack_faces.public(rack_faces.for_rack_device(d.get('model'), d.get('maker'), d['size'], d['kind']))}
        racks[d['rack'] - 1]['devs'].append(dev)
        rows.append(dev)
    for r in racks:
        r['devs'].sort(key=lambda x: -x['top'])
        r['total'] = {k: sum(int(x[k] or 0) for x in r['devs']) for k in ('w', 'lan', 'pip', 'vip', 'priv')}
    rows.sort(key=lambda x: (x['rack'], -x['top']))
    unplaced = [{'unit': u.id, 'host': u.hostname, 'kind': u.get_kind_display()}
                for u in doc.units.order_by('order', 'id') if u.id not in used and u.kind != 'etc']
    warnings = list(lay.get('warnings') or [])
    return {'available': True, 'reason': '', 'racks': racks, 'rows': rows, 'unplaced': unplaced, 'warnings': warnings,
            'case': case.id, 'case_title': case.title}
