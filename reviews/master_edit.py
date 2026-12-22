"""기준정보를 화면에서 직접 고치는 기능 (CIS 코드 관리 탭, Part 등록 탭)

기준정보 원본은 ITAMS DB다. 여기서 고친 내용은 모두 변경 이력(simple_history)에 남고,
history_rows()로 '누가 언제 무엇을 바꿨는지'를 화면에 보여 준다.
"""
import re

from django.utils import timezone
from django.db import transaction

from assets.services import ValidationError
from catalog.models import CpuSpec, MasterList, ModelSpecLink, PartCode, ServerSlotSpec
from .spec import _code_key

MAX_LEN = 150


def _text(v, label, required=False, max_len=MAX_LEN):
    s = re.sub(r'\s+', ' ', str(v if v is not None else '')).strip()
    if required and not s:
        raise ValidationError(f'{label}을(를) 입력해 주세요.')
    if len(s) > max_len:
        raise ValidationError(f'{label}이(가) 너무 깁니다. ({max_len}자 이하)')
    return s


# ---------------------------------------------------------------------------
# Part 등록: 선택 목록을 부품 종류별로 묶는다
# ---------------------------------------------------------------------------
PART_CATEGORIES = [
    ('server', '서버'), ('storage', '스토리지'), ('cpu', 'CPU'), ('memdisk', '메모리·디스크'),
    ('card', 'HBA·NIC·GPU'), ('nw', '네트워크·랙·KVM'), ('sw', 'OS·SW'), ('etc', '기타'),
]


def part_category(name):
    """선택 목록 이름(엑셀 이름 관리자 규칙) → Part 등록 탭의 부품 종류"""
    n = name or ''
    low = n.lower()
    if n == '제조사_서버' or n.startswith('서버모델_'):
        return 'server'
    if n == '제조사_스토리지' or n.startswith('스토리지모델_'):
        return 'storage'
    if n.startswith('List_') or low == 'cpu':
        return 'cpu'
    if n in ('MEMORY', 'DiskType') or 'disk' in low or 'mem' in low:
        return 'memdisk'
    if n in ('HBA', 'NIC', 'GPU') or n.startswith('GPU_'):
        return 'card'
    if n.startswith(('모델_', 'Spec_', '제조사_')) or 'rack' in low or 'kvm' in low:
        return 'nw'
    if n == 'OS' or n.startswith('SW_') or n.endswith(('_ver', '_Edition')):
        return 'sw'
    return 'etc'


def clean_values(values):
    if not isinstance(values, list):
        raise ValidationError('값 목록 형식이 올바르지 않습니다.')
    out, seen = [], set()
    for v in values:
        s = _text(v, '값')
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def create_list(name, values=()):
    from .services import list_group
    name = _text(name, '목록 이름', required=True)
    if ' ' in name:
        raise ValidationError("목록 이름에는 띄어쓰기 대신 '_'를 써 주세요. (예: 서버모델_DELL)")
    if MasterList.objects.filter(name__iexact=name).exists():
        raise ValidationError(f"'{name}' 목록이 이미 있습니다.")
    return MasterList.objects.create(name=name, group=list_group(name), values=clean_values(list(values)),
                                     source='화면에서 추가')


def update_list(m, values):
    values = clean_values(values)
    if values != m.values:
        from .vendors import check_maker_values
        check_maker_values(m.name, m.values, values)
        m.values = values
        m.save()
    return m


# ---------------------------------------------------------------------------
# CPU 사양
# ---------------------------------------------------------------------------
def _number(v, label, integer=False):
    s = _text(v, label, required=True, max_len=30)
    try:
        n = float(s)
    except ValueError:
        raise ValidationError(f'{label}은(는) 숫자로 입력해 주세요.')
    if n <= 0 or (integer and n != int(n)):
        raise ValidationError(f'{label}이(가) 올바르지 않습니다.')
    return str(int(n)) if integer else s


def save_cpu(data, cpu=None):
    """CPU 사양을 만들거나 고친다. data['lists']가 있으면 그 CPU 호환 목록(List_*)에만 들어가게 맞춘다.
    이름을 바꾸면 CPU 호환 목록에 적힌 이름도 같이 바꾼다."""
    name = _text(data.get('name'), 'CPU 이름', required=True)
    clock = _number(data.get('clock'), '클럭(GHz)')
    cores = _number(data.get('cores'), '코어 수', integer=True)
    dup = CpuSpec.objects.filter(name__iexact=name)
    if cpu:
        dup = dup.exclude(id=cpu.id)
    if dup.exists():
        raise ValidationError(f"'{name}' CPU가 이미 있습니다.")
    wanted = None
    if 'lists' in data:
        wanted = {str(x) for x in (data.get('lists') or [])}
        bad = [x for x in wanted if not x.startswith('List_')]
        if bad:
            raise ValidationError(f"CPU 호환 목록이 아닙니다: {', '.join(bad)}")
    with transaction.atomic():
        old = cpu.name if cpu else None
        cpu = cpu or CpuSpec()
        if (cpu.name, cpu.clock, cpu.cores) != (name, clock, cores):
            cpu.name, cpu.clock, cpu.cores = name, clock, cores
            cpu.save()
        for lst in MasterList.objects.filter(name__startswith='List_'):
            vals = list(lst.values)
            if old and old != name:
                vals = [name if v == old else v for v in vals]
            if wanted is not None:
                has = name in vals
                if lst.name in wanted and not has:
                    vals.append(name)
                elif lst.name not in wanted and has:
                    vals = [v for v in vals if v != name]
            if vals != lst.values:
                lst.values = vals
                lst.save()
    return cpu


def delete_cpu(cpu):
    with transaction.atomic():
        for lst in MasterList.objects.filter(name__startswith='List_'):
            if cpu.name in lst.values:
                lst.values = [v for v in lst.values if v != cpu.name]
                lst.save()
        cpu.delete()


def cpu_dict(c, lists=None):
    if lists is None:
        lists = MasterList.objects.filter(name__startswith='List_')
    return {'id': c.id, 'name': c.name, 'clock': c.clock, 'cores': c.cores,
            'lists': [m.name for m in lists if c.name in m.values]}


# ---------------------------------------------------------------------------
# 품목 CIS 코드 (CIS 코드는 고객사가 주는 값. 화면에서 입력만 받고 추측해서 채우지 않는다)
# ---------------------------------------------------------------------------
CIS_PATTERN = re.compile(r'^Q4\w{2}-\w+$')


def auto_key(name, category=''):
    """품목 이름 → 엑셀·PPT가 CIS를 찾는 열쇠(code_*). 엔진(spec.py)이 분류마다 찾는 모양과 똑같이 만든다.
    DISK·메모리는 단위(GB·TB)를 떼고, DISK는 '-'를 그대로 둔다 ('NL-SAS 12TB' → code_NL-SAS_12)"""
    if category in ('disk', 'memory'):
        name = re.sub(r'(?<=\d)\s*(GB|TB)$', '', name, flags=re.I)
    return _code_key(name, {'disk': ' .', 'memory': ' .-', 'cpu': ' .-', 'gpu': ' .-'}.get(category, ' .-('))


def same_name(v):
    """중복 확인용 이름: 대소문자·공백·'-'·'_'·단위만 다르면 같은 품목 ('+'와 소수점은 구분: BATCH+ ≠ BATCH, 1.92 ≠ 192)"""
    s = re.sub(r'[\s\-_]', '', str(v or '').upper().replace('PLUS', '+'))
    return re.sub(r'(?<=\d)(GB|TB)$', '', s)


def code_dict(p, info=None):
    """info: cis_info.Info (Spec·ETC 구분을 여러 품목에 한 번에 붙일 때). 없으면 그 자리에서 읽는다"""
    from .cis_info import Info
    info = info or Info()
    sub = info.subtype(p.name, p.category, p.subtype)
    return {'id': p.id, 'name': p.name, 'key': p.key, 'cis_code': p.cis_code, 'vendor': p.vendor,
            'usage': p.usage, 'verify': p.verify, 'customer_name': p.customer_name,
            'unit_name': unit_name(p.name, p.category), 'spec': info.spec(p.name, p.category),
            'subtype': sub, 'subtype_auto': bool(sub) and not p.subtype,
            'category': p.category, 'category_label': p.get_category_display() if p.category else '',
            'source': p.source, 'source_label': p.get_source_display() if p.source else '',
            'source_note': p.source_note, 'source_date': p.source_date.isoformat() if p.source_date else None,
            'monday_status': p.monday_status,
            'updated_at': p.updated_at.isoformat() if p.updated_at else None}


def unit_name(name, category=''):
    """DISK·메모리 품목 이름에 단위를 붙여 보여 준다 (이름 관리자 규칙상 이름에는 단위가 없음).
    'NVMe 1.92' → 'NVMe 1.92TB', 'M.2 960' → 'M.2 960GB', 'DDR5 64' → 'DDR5 64GB'. 이미 단위가 있으면 그대로.
    DISK는 소수점이 있거나 100 미만이면 TB, 아니면 GB로 본다 (화면 표시용 추측)"""
    m = re.match(r'^(.*?)[ _]?(\d+(?:\.\d+)?)$', name or '')
    if not m or category not in ('disk', 'memory'):
        return ''
    size = m.group(2)
    if category == 'memory':
        return f'{name}GB'
    return f"{name}{'TB' if '.' in size or float(size) < 100 else 'GB'}"


def save_code(data, p=None, source='manual', reason=''):
    """source: CIS 코드가 바뀌면 남길 출처 (화면에서 고치면 '화면 입력')"""
    """품목 CIS 코드를 만들거나 고친다. 이름 관리자 이름(key)을 비우면 엑셀 규칙대로 code_품목 으로 만든다."""
    partial = p is not None
    name = _text(data.get('name', p.name if p else ''), '품목', required=True)
    cats = dict(PartCode.CATEGORY_CHOICES)
    cat = str(data.get('category', p.category if p else '') or '').strip()
    if cat and cat not in cats:
        raise ValidationError('분류가 올바르지 않습니다.')
    if not cat and not p:   # 분류를 비우고 추가하면 이름으로 추정 (분류마다 CIS를 찾는 열쇠 모양이 다름)
        from .cis_sync import guess_category, list_index
        cat = guess_category(name, str(data.get('key') or ''), list_index())
    subtype = str(data.get('subtype', p.subtype if p else '') or '').strip() if cat == 'etc' else ''
    if subtype and subtype not in dict(PartCode.SUBTYPE_CHOICES):
        raise ValidationError('ETC 구분이 올바르지 않습니다.')
    key = _text(data.get('key', p.key if p else ''), '이름 관리자 이름')
    given_key = bool(key)
    if not key:
        key = auto_key(name, cat)
        # DISK·메모리 이름은 단위 없이 둔다 (화면에는 단위를 붙여 보여 줌). 붙여 보여 줄 단위와 다르면 적은 그대로
        bare = re.sub(r'(?<=\d)\s*(GB|TB)$', '', name, flags=re.I)
        if bare != name and unit_name(bare, cat).upper() == re.sub(r'\s+(?=(GB|TB)$)', '', name, flags=re.I).upper():
            name = bare
    if not key.startswith('code_'):
        raise ValidationError("이름 관리자 이름은 'code_'로 시작해야 합니다. (예: code_R660)")
    if ' ' in key:
        raise ValidationError("이름 관리자 이름에는 띄어쓰기를 쓸 수 없습니다.")
    cis = _text(data.get('cis_code', p.cis_code if p else ''), 'CIS 코드', max_len=50).replace(' ', '')
    vendor = _text(data.get('vendor', p.vendor if p else ''), '벤더', max_len=50)
    if vendor and not (p and vendor == p.vendor):   # 등록된 벤더 표기로 맞춤 (퓨어·PURE → PURESTORAGE)
        from .vendors import canonical
        vendor = canonical(vendor, allow_new=source != 'manual' or data.get('vendor_new') is True)
    usage = str(data.get('usage', p.usage if p else '') or '').strip()
    if usage and usage not in dict(PartCode.USAGE_CHOICES):
        raise ValidationError('용도가 올바르지 않습니다.')
    customer_name = _text(data.get('customer_name', p.customer_name if p else ''), '고객사 등록명')
    verify = str(data.get('verify', p.verify if p else '') or '').strip()
    if verify and verify not in dict(PartCode.VERIFY_CHOICES):
        raise ValidationError('확인 상태가 올바르지 않습니다.')
    if verify and p and cis != p.cis_code and verify == p.verify:
        verify = ''   # 코드가 바뀌면 전 코드의 확인 상태는 쓰지 않는다
    if verify == 'ok' and not cis:
        raise ValidationError('CIS 코드가 없는 품목은 확정할 수 없습니다.')
    others = PartCode.objects.exclude(id=p.id) if partial else PartCode.objects.all()
    others = others.filter(usage=usage)   # 용도가 다르면 같은 품목을 따로 둘 수 있다 (서버용·스토리지용)
    # 같은 품목·이름 관리자 이름은 벤더가 다르면 여러 줄 (벤더별 CIS)
    from .spec import norm_vendor
    same_vendor = [o for o in others.filter(name__iexact=name) if norm_vendor(o.vendor) == norm_vendor(vendor)]
    if same_vendor:
        raise ValidationError(f"'{name}'{' ' + vendor if vendor else ''} 품목이 이미 있습니다.")
    if source == 'manual' and not given_key:   # 표기만 다른 중복 (DL20 Gen11 / DL20_Gen11, SSD 480 / SSD 480GB)
        twin = next((o for o in others if same_name(o.name) == same_name(name) and norm_vendor(o.vendor) == norm_vendor(vendor)), None)
        if twin:
            raise ValidationError(f"'{name}'은(는) 이미 있는 '{twin.name}'{'(' + twin.vendor + ')' if twin.vendor else ''} 품목과 표기만 다릅니다. "
                                  '그 품목을 고쳐 주세요.')
    if any(norm_vendor(o.vendor) == norm_vendor(vendor) for o in others.filter(key__iexact=key)):
        raise ValidationError(f"이름 관리자 이름 '{key}'{'(' + vendor + ')' if vendor else ''}을(를) 다른 품목이 쓰고 있습니다.")
    p = p or PartCode()
    if (p.name, p.key, p.cis_code, p.category, p.vendor, p.subtype, p.usage, p.verify, p.customer_name) != \
            (name, key, cis, cat, vendor, subtype, usage, verify, customer_name) or not p.pk:
        if cis != p.cis_code or not p.pk:
            p.source, p.source_note, p.source_date = (source, '', timezone.localdate()) if cis else ('', '', None)
        p.name, p.key, p.cis_code, p.category, p.vendor, p.subtype = name, key, cis, cat, vendor, subtype
        p.usage, p.verify, p.customer_name = usage, verify, customer_name
        if reason:
            p._change_reason = reason
        p.save()
    return p


# ---------------------------------------------------------------------------
# 변경 이력 (서버 장비 '상세 이력 조회'와 같은 모양으로 돌려준다)
# ---------------------------------------------------------------------------
HISTORY_MODELS = {'codes': PartCode, 'lists': MasterList, 'cpus': CpuSpec, 'slots': ServerSlotSpec, 'modelspecs': ModelSpecLink}
_SKIP = {'id', 'updated_at'}


def _fmt_item(x):
    """슬롯 정보(JSON)의 한 항목을 읽기 쉽게: 라이저 구성 '이름: x16 FH, x8 LP(CPU2)' / NIC 슬롯 'OCP 3.0(CPU2)'"""
    if not isinstance(x, dict):
        return str(x)
    if 'slots' in x:
        slots = ', '.join(' '.join(p for p in (s.get('lanes'), s.get('height')) if p) + ('(CPU2)' if s.get('cpu2') else '')
                          for s in x.get('slots') or [])
        return f"{x.get('name')}: {slots or '슬롯 없음'}"
    if 'kind' in x:
        return f"{x.get('kind')}{'(CPU2)' if x.get('cpu2') else ''}"
    return str(x)


def _fmt(v):
    if v is None:
        return ''
    if isinstance(v, list):
        return ' / '.join(_fmt_item(x) for x in v) if any(isinstance(x, dict) for x in v) else ', '.join(str(x) for x in v)
    return str(v)


def _label(model, field):
    try:
        return re.sub(r'\s*\(.*\)$', '', str(model._meta.get_field(field).verbose_name))
    except Exception:
        return field


def _changes(model, h, prev):
    fields = [f.attname for f in model._meta.concrete_fields if f.attname not in _SKIP]
    if h.history_type == '+' or prev is None:
        return [{'field': _label(model, f), 'old': '', 'new': _fmt(getattr(h, f))} for f in fields if _fmt(getattr(h, f))]
    if h.history_type == '-':
        return [{'field': _label(model, f), 'old': _fmt(getattr(h, f)), 'new': ''} for f in fields if _fmt(getattr(h, f))]
    out = []
    for f in fields:
        old, new = getattr(prev, f), getattr(h, f)
        if old == new:
            continue
        if isinstance(old, list) or isinstance(new, list):
            old, new = old or [], new or []
            added = [x for x in new if x not in old]
            removed = [x for x in old if x not in new]
            if added:
                out.append({'field': '값 추가', 'old': '', 'new': _fmt(added)})
            if removed:
                out.append({'field': '값 삭제', 'old': _fmt(removed), 'new': ''})
            if not added and not removed:
                out.append({'field': '순서 변경', 'old': _fmt(old), 'new': _fmt(new)})
            continue
        out.append({'field': _label(model, f), 'old': _fmt(old), 'new': _fmt(new)})
    return out


def _prev_records(model, page):
    """이력 줄마다 바로 앞 이력 (history_id → 이력). `h.prev_record`를 줄마다 부르면 줄 수만큼 쿼리가 나가므로
    화면에 나온 품목들의 이력을 한 번에 읽어 짝짓는다. 앞 이력 = 같은 품목에서 시각이 더 이른 것 중 가장 늦은 것."""
    if not page:
        return {}
    newest = max(h.history_date for h in page)
    by_obj = {}
    for h in (model.history.filter(id__in={h.id for h in page}, history_date__lt=newest)
              .order_by('history_date', 'history_id')):
        by_obj.setdefault(h.id, []).append(h)
    out = {}
    for h in page:
        earlier = [p for p in by_obj.get(h.id, ()) if p.history_date < h.history_date]
        out[h.history_id] = earlier[-1] if earlier else None
    return out


def history_rows(kind, obj_id=None, limit=200):
    model = HISTORY_MODELS.get(kind)
    if model is None:
        raise ValidationError('이력 종류는 codes, lists, cpus, slots, modelspecs 중 하나여야 합니다.')
    qs = model.history.select_related('history_user').order_by('-history_date', '-history_id')
    if obj_id:
        qs = qs.filter(id=obj_id)
    page = list(qs[:limit])
    prev_of = _prev_records(model, page)
    rows = []
    for h in page:
        changes = _changes(model, h, prev_of.get(h.history_id))
        if h.history_type == '~' and not changes:
            continue
        rows.append({
            'history_id': h.history_id, 'object_id': h.id, 'name': getattr(h, 'name', None) or getattr(h, 'model', ''),
            'date': timezone.localtime(h.history_date).isoformat(), 'user': h.history_user.username if h.history_user else 'System',
            'type': {'+': 'Created', '~': 'Updated', '-': 'Deleted'}[h.history_type],
            'reason': h.history_change_reason or '', 'changes': changes,
        })
    return rows
