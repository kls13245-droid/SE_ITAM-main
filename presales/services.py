"""가SPEC · 표준사양서 · 사이트 capa 업무 규칙 (models.py 머리말 참고)"""
import re

from django.db import transaction
from django.utils import timezone

from assets.services import ValidationError
from assets.site_standard import SITE_STANDARD

from . import capa as cp
from . import pricing
from .models import PreSpec, SiteCapa, StandardSpec

SITE_CODES = {s['code']: s for s in SITE_STANDARD}
KINDS = ['신규', '증설', '업그레이드', '교체']


def _t(v, n=None):
    s = '' if v is None else str(v).strip()
    return s[:n] if n else s


def _num(v):
    from reviews.spec import num
    return num(v)


# ---------------------------------------------------------------------------
# 줄: 구매 사양 줄과 같은 검사(reviews.services.clean_items) + 직접 넣은 대당 단가
# ---------------------------------------------------------------------------
def clean_lines(rows):
    from reviews.services import clean_items
    items = clean_items(rows or [])
    out = []
    for raw, it in zip(rows or [], items):
        it.pop('id', None)
        it.pop('project', None)
        it.pop('from_source', None)
        price = _num(raw.get('unit_price')) if isinstance(raw, dict) else None
        if price is not None and price < 0:
            raise ValidationError('단가는 0 이상이어야 합니다.')
        if price:
            it['unit_price'] = round(price)
        out.append(it)
    return out


def lines_from_case(case):
    """심의건 구매 사양 → 줄 (id·과제는 뺌)"""
    from reviews.services import case_items
    return clean_lines(case_items(case))


def _site(site, building):
    site = _t(site, 5).upper()
    building = _t(building, 20).upper()
    if site and site not in SITE_CODES:
        raise ValidationError('사이트 기준표에 없는 사이트입니다.')
    if building and (not site or building not in SITE_CODES[site]['buildings']):
        raise ValidationError('그 사이트의 기준 건물이 아닙니다.')
    return site, building


def _line_name(code):
    from core.models import CodeName
    code = _t(code, 6).upper()
    if not code:
        return '', ''
    name = CodeName.objects.filter(code=code).values_list('name', flat=True).first() or code[3:]
    return code, name


# ---------------------------------------------------------------------------
# 표준사양서
# ---------------------------------------------------------------------------
def std_dict(s, full=False):
    d = {'id': s.id, 'product': s.product, 'name': s.name, 'version': s.version, 'status': s.status,
         'status_label': s.get_status_display(), 'lines_count': len(s.lines or []), 'source_label': s.source_label,
         'source_case': s.source_case_id, 'note': s.note, 'updated_at': s.updated_at.isoformat() if s.updated_at else None,
         'created_by': s.created_by.username if s.created_by_id else '',
         'summary': summary_text(s.lines)}
    if full:
        d['lines'] = s.lines or []
        d['need'] = cp.need(s.lines or [])
    return d


def summary_text(lines):
    """'서버 7 · 스토리지 1 · NW 2' (대수 합)"""
    from reviews.spec import BLOCK_LABEL
    cnt = {}
    for it in lines or []:
        if it.get('block') == 'license':
            continue
        cnt[it.get('block')] = cnt.get(it.get('block'), 0) + int(_num(it.get('qty')) or 1)
    return ' · '.join(f'{BLOCK_LABEL.get(b, b)} {n}' for b, n in cnt.items())


def std_list():
    return [std_dict(s) for s in StandardSpec.objects.select_related('created_by')]


@transaction.atomic
def create_std(data, user=None):
    from reviews.models import ReviewCase
    product = _t(data.get('product'), 50)
    name = _t(data.get('name'), 150)
    if not product or not name:
        raise ValidationError('제품과 이름을 넣어 주세요.')
    s = StandardSpec(product=product, name=name, note=_t(data.get('note')),
                     created_by=user if user and user.is_authenticated else None)
    if data.get('from_case'):
        case = ReviewCase.objects.get(id=int(data['from_case']))
        s.lines, s.source_case, s.source_label = lines_from_case(case), case, f'심의건 「{case.title}」에서 복사'
        if not s.lines:
            raise ValidationError('그 심의건에는 구매 사양 줄이 없습니다.')
    elif data.get('from_prespec'):
        ps = PreSpec.objects.get(id=int(data['from_prespec']))
        s.lines, s.source_label = list(ps.lines or []), f'가SPEC {ps.no}에서 복사'
    elif data.get('from_std'):
        src = StandardSpec.objects.get(id=int(data['from_std']))
        s.lines, s.source_label = list(src.lines or []), f'표준사양서 {src} 에서 복사'
        s.version = src.version + 1 if (src.product, src.name) == (product, name) else 1
    else:
        s.lines = clean_lines(data.get('lines') or [])
    same = StandardSpec.objects.filter(product=product, name=name).order_by('-version').first()
    if same and s.version <= same.version:
        s.version = same.version + 1
    s.save()
    return s


def save_std(s, data):
    for f, n in (('product', 50), ('name', 150)):
        if f in data:
            setattr(s, f, _t(data[f], n))
    if not s.product or not s.name:
        raise ValidationError('제품과 이름을 넣어 주세요.')
    if 'note' in data:
        s.note = _t(data['note'])
    if 'status' in data:
        if data['status'] not in dict(StandardSpec.STATUS_CHOICES):
            raise ValidationError('상태가 올바르지 않습니다.')
        s.status = data['status']
    if 'lines' in data:
        s.lines = clean_lines(data['lines'])
    s.save()
    return s


# ---------------------------------------------------------------------------
# 가SPEC
# ---------------------------------------------------------------------------
def next_no(today=None):
    yy = (today or timezone.localdate()).strftime('%y')
    last = PreSpec.objects.filter(no__startswith=f'PS-{yy}-').order_by('-no').values_list('no', flat=True).first()
    n = int(last.rsplit('-', 1)[1]) + 1 if last else 1
    return f'PS-{yy}-{n:03d}'


def ps_summary(p, est_total=None):
    site = SITE_CODES.get(p.site)
    return {
        'id': p.id, 'no': p.no, 'title': p.title, 'line_code': p.line_code, 'line_name': p.line_name,
        'site': p.site, 'site_name': site['name'] if site else '', 'building': p.building, 'product': p.product,
        'kind': p.kind, 'pjt_code': p.pjt_code, 'status': p.status, 'status_label': p.get_status_display(),
        'price_basis': p.price_basis, 'price_basis_label': p.get_price_basis_display(), 'contingency': p.contingency,
        'standard': p.standard_id, 'standard_label': str(p.standard) if p.standard_id else '',
        'case': p.case_id, 'case_title': p.case.title if p.case_id else '', 'note': p.note,
        'handed_at': p.handed_at.isoformat() if p.handed_at else None,
        'updated_at': p.updated_at.isoformat() if p.updated_at else None,
        'created_by': p.created_by.username if p.created_by_id else '',
        'summary': summary_text(p.lines),
        'total': est_total if est_total is not None else ((p.estimate or {}).get('totals') or {}).get('total'),
        'estimate_fixed': bool(p.estimate),
    }


def ps_list():
    """목록: 확정한 건은 확정 금액, 작성 중인 건은 지금 단가로 계산한 금액 (단가 표는 기준마다 한 번만 읽음)"""
    qs = PreSpec.objects.select_related('standard', 'case', 'created_by')
    books, out = {}, []
    for p in qs:
        total = None
        if not p.estimate and p.lines:
            total = pricing.estimate(p.lines, p.price_basis, p.contingency, books=books)['totals']['total']
        out.append(ps_summary(p, total))
    return out


def ps_detail(p):
    est = p.estimate if p.status != 'DRAFT' and p.estimate else pricing.estimate(p.lines or [], p.price_basis, p.contingency)
    return {**ps_summary(p, (est.get('totals') or {}).get('total')), 'lines': p.lines or [], 'estimate': est,
            'estimate_live': not (p.status != 'DRAFT' and p.estimate),
            'capa': cp.check(p.lines or [], p.site, p.building)}


def _apply_fields(p, data):
    if 'title' in data:
        p.title = _t(data['title'], 200)
    if 'line_code' in data:
        p.line_code, p.line_name = _line_name(data['line_code'])
    if 'site' in data or 'building' in data:
        p.site, p.building = _site(data.get('site', p.site), data.get('building', p.building))
    for f, n in (('product', 50), ('pjt_code', 60)):
        if f in data:
            setattr(p, f, _t(data[f], n))
    if 'kind' in data:
        p.kind = _t(data['kind'], 20)
    if 'note' in data:
        p.note = _t(data['note'])
    if 'price_basis' in data:
        if data['price_basis'] not in dict(PreSpec.BASIS_CHOICES):
            raise ValidationError('단가 기준이 올바르지 않습니다.')
        p.price_basis = data['price_basis']
    if 'contingency' in data:
        v = _num(data['contingency'])
        if v is None or v < 0 or v > 100:
            raise ValidationError('예비율은 0~100(%) 사이로 넣어 주세요.')
        p.contingency = v
    if not p.title:
        raise ValidationError('업무명을 넣어 주세요.')


@transaction.atomic
def create_ps(data, user=None):
    from reviews.models import ReviewCase
    p = PreSpec(no=next_no(), created_by=user if user and user.is_authenticated else None)
    _apply_fields(p, {'title': data.get('title'), **{k: data[k] for k in data if k != 'title'}})
    if data.get('standard'):
        s = StandardSpec.objects.get(id=int(data['standard']))
        p.standard, p.lines = s, list(s.lines or [])
        p.product = p.product or s.product
    elif data.get('copy_from'):
        src = PreSpec.objects.get(id=int(data['copy_from']))
        p.lines, p.standard = list(src.lines or []), src.standard
    elif data.get('from_case'):
        p.lines = lines_from_case(ReviewCase.objects.get(id=int(data['from_case'])))
    else:
        p.lines = clean_lines(data.get('lines') or [])
    p.save()
    return p


def save_ps(p, data):
    if p.status == 'HANDED':
        allowed = {k: data[k] for k in ('note',) if k in data}
        if set(data) - {'note'}:
            raise ValidationError('H/W Spec 산정으로 넘긴 가SPEC은 메모만 고칠 수 있습니다. 사양은 넘긴 심의건에서 고쳐 주세요.')
        data = allowed
    _apply_fields(p, data)
    if 'lines' in data:
        p.lines = clean_lines(data['lines'])
    if p.status == 'DONE' and set(data) & {'lines', 'price_basis', 'contingency'}:
        p.status, p.estimate = 'DRAFT', {}   # 사양·기준이 바뀌면 확정을 풀고 다시 계산
    p.save()
    return p


def confirm(p):
    """가견적 확정: 지금 단가로 계산한 결과를 사본으로 남김 (나중에 단가가 바뀌어도 이 금액 그대로)"""
    if p.status == 'HANDED':
        raise ValidationError('이미 넘긴 가SPEC입니다.')
    if not p.lines:
        raise ValidationError('사양 줄이 없습니다.')
    p.estimate = pricing.estimate(p.lines, p.price_basis, p.contingency)
    p.status = 'DONE'
    p.save()
    return p


def unconfirm(p):
    if p.status != 'DONE':
        raise ValidationError('확정한 가견적만 풀 수 있습니다.')
    p.status, p.estimate = 'DRAFT', {}
    p.save()
    return p


@transaction.atomic
def hand_over(p, data, user=None):
    """H/W Spec 산정으로 넘기기: 심의건(작성중) + 구매 사양 줄을 만들고 이 가SPEC과 잇는다.
    PJT 코드는 있으면 넣고(회사 발급 코드만), 없으면 비워 둔 채 넘긴다 (견적서 목록 'PJT 코드 없음'으로 계속 확인)"""
    from reviews import quote_service as qs
    from reviews.models import ReviewCase
    from reviews.services import save_items
    if p.status == 'HANDED' and p.case_id:
        raise ValidationError('이미 H/W Spec 산정으로 넘겼습니다.')
    if not p.lines:
        raise ValidationError('사양 줄이 없습니다.')
    codes = [c for c in (data.get('pjts') or ([p.pjt_code] if p.pjt_code else [])) if _t(c)]
    rows = qs.resolve_pjts(codes)   # 없는 코드면 여기서 멈춤 (아무것도 만들지 않음)
    title = _t(data.get('title'), 200) or p.title
    case = ReviewCase.objects.create(
        title=title, product=p.product[:100], year=str(timezone.localdate().year),
        note=f'가SPEC {p.no}에서 넘김' + (f'\n{p.note}' if p.note else ''), created_by=user if user and user.is_authenticated else None)
    qs.set_pjts(case, codes, rows)
    try:
        qs.apply_line(case, p.line_code)
    except ValidationError:
        if p.line_name:
            case.line = p.line_name[:100]
            case.save()
    rows_for_case = [{k: v for k, v in it.items() if k != 'unit_price'} for it in p.lines]
    save_items(case, rows_for_case)
    if not p.estimate:
        p.estimate = pricing.estimate(p.lines, p.price_basis, p.contingency)
    p.case, p.status, p.handed_at = case, 'HANDED', timezone.now()
    if codes:
        p.pjt_code = rows[0].code if rows else p.pjt_code
    p.save()
    return p


# ---------------------------------------------------------------------------
# 사이트 capa
# ---------------------------------------------------------------------------
def save_capa(data, user=None):
    from datetime import date
    site, building = _site(data.get('site'), data.get('building'))
    if not site:
        raise ValidationError('사이트를 골라 주세요.')
    row, _ = SiteCapa.objects.get_or_create(site=site, building=building)
    for f in ('free_u', 'new_racks', 'free_power_w', 'free_ports', 'free_ips'):
        if f in data:
            v = data[f]
            if v in (None, ''):
                setattr(row, f, None)
            else:
                n = _num(v)
                if n is None or n < 0:
                    raise ValidationError('capa 값은 0 이상의 숫자로 넣어 주세요.')
                setattr(row, f, int(n))
    if 'note' in data:
        row.note = _t(data['note'])
    if 'checked_on' in data:
        v = _t(data['checked_on'])
        try:
            row.checked_on = date.fromisoformat(v) if v else None
        except ValueError:
            raise ValidationError('확인일 형식이 올바르지 않습니다. (예: 2026-12-28)')
    row.updated_by = user if user and user.is_authenticated else None
    row.save()
    return cp.capa_dict(site, building)


# ---------------------------------------------------------------------------
# 화면용 목록
# ---------------------------------------------------------------------------
def meta():
    from catalog.models import CpuSpec, ServerSlotSpec
    from core.models import CodeName, PjtCode, ProductVersion
    from reviews.models import ReviewCase
    names = dict(CodeName.objects.values_list('code', 'name'))
    lines = PjtCode.objects.filter(is_active=True).exclude(customer='').exclude(line='').order_by('customer', 'line') \
        .values_list('customer', 'line').distinct()
    products = sorted({p for p in ProductVersion.objects.exclude(product='').values_list('product', flat=True)}
                      | {'DM', 'MiDEWS', 'ADC', 'SSAT', 'BLUECATS', 'DAQ', 'MIOS', 'IRIS'}, key=str.upper)
    cases = (ReviewCase.objects.filter(kind='REVIEW', spec_items__isnull=False).distinct()
             .order_by('-updated_at').values('id', 'title', 'product', 'line')[:300])
    return {
        'sites': [{'code': s['code'], 'name': s['name'], 'region': s['region'], 'buildings': s['buildings']} for s in SITE_STANDARD],
        'lines': [{'code': c + ln, 'name': names.get(c + ln, '') or ln} for c, ln in lines],
        'products': products, 'kinds': KINDS,
        'cpus': list(CpuSpec.objects.order_by('name').values_list('name', flat=True)),
        'server_models': sorted({re.sub(r'\s+', ' ', m).strip() for m in ServerSlotSpec.objects.values_list('model', flat=True) if m}),
        'standards': std_list(), 'cases': list(cases),
        'bases': [{'key': k, 'label': v} for k, v in PreSpec.BASIS_CHOICES],
        'old_days': pricing.OLD_DAYS,
    }
