"""가SPEC · 표준사양서 · 사이트 capa 업무 규칙 (models.py 머리말 참고)"""
import re

from django.db import transaction
from django.utils import timezone

from assets.services import ValidationError
from assets.site_standard import SITE_STANDARD

from . import capa as cp
from . import pricing
from . import sizing as sz
from .models import EquipCapa, PreSpec, SiteCapa, StandardSpec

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
        if it['block'] == 'server' and isinstance(raw, dict):   # 설비 capa → 서버 대수 (설비 N대당 1대)
            per = _num(raw.get('per_equip'))
            if per is not None and per < 0:
                raise ValidationError("'설비 N대당 1대'는 0보다 커야 합니다.")
            if per:
                it['per_equip'] = per
                base = _num(raw.get('base_qty'))
                it['base_qty'] = int(base) if base else int(it.get('qty') or 1)
                if raw.get('per_equip_even') is True:
                    it['per_equip_even'] = True
        out.append(it)
    return out


SCALE_KEYS = ('unit_price', 'per_equip', 'base_qty', 'per_equip_even')   # 가SPEC에만 쓰는 칸 (넘길 때 뺌)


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
        'equip_capa': p.equip_capa_id, 'equip_capa_title': p.equip_capa.title if p.equip_capa_id else '', 'margin': p.margin,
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
    qs = PreSpec.objects.select_related('standard', 'case', 'created_by', 'equip_capa')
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
            'capa': cp.check(p.lines or [], p.site, p.building),
            'sizing': sz.suggest(p.lines or [], p.equip_capa.rows if p.equip_capa_id else [], p.margin),
            'actual': actual_quotes(p), **cal_block(est, p.id)}


def cal_block(est, exclude=None):
    cal = calibration(exclude)
    return {'calibration': cal, 'calibrated': calibrated(est, cal)}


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
    if 'equip_capa' in data:
        p.equip_capa = EquipCapa.objects.get(id=int(data['equip_capa'])) if data['equip_capa'] else None
    if 'margin' in data:
        v = _num(data['margin'])
        if v is None or v < 0 or v >= 90:
            raise ValidationError('여유율은 0~90(%) 사이로 넣어 주세요.')
        p.margin = v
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
    if 'contingency' not in data:   # 실적 보정: 채택 견적이 2건 이상 모이면 추천 예비율을 새 가SPEC 기본값으로
        sug = calibration().get('suggest_contingency')
        if sug is not None:
            p.contingency = sug
    _apply_fields(p, {'title': data.get('title'), **{k: data[k] for k in data if k != 'title'}})
    if data.get('equip_capa'):
        p.equip_capa = EquipCapa.objects.get(id=int(data['equip_capa']))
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
    rows_for_case = [{k: v for k, v in it.items() if k not in SCALE_KEYS} for it in p.lines]
    save_items(case, rows_for_case)
    if not p.estimate:
        p.estimate = pricing.estimate(p.lines, p.price_basis, p.contingency)
    p.case, p.status, p.handed_at = case, 'HANDED', timezone.now()
    if codes:
        p.pjt_code = rows[0].code if rows else p.pjt_code
    p.save()
    return p


# ---------------------------------------------------------------------------
# 가SPEC ↔ 넘긴 심의건 견적 (2026-12-29): 가견적과 실제 견적을 서로 보여 줌
#   비교 기준 = 가견적 공급가 합계(예비비 전, VAT 별도) ↔ 견적 비교 합계(VAT 별도, 구매 사양과 짝지은 줄)
#   예비비까지 더한 가견적(total) 안에 들어오는지도 같이
# ---------------------------------------------------------------------------
def prespec_brief(case):
    """심의건 상세용: 이 심의건을 만든 가SPEC과 넘길 때 남긴 가견적"""
    p = case.prespecs.order_by('-handed_at').first()
    if not p:
        return None
    t = (p.estimate or {}).get('totals') or {}
    return {'id': p.id, 'no': p.no, 'title': p.title, 'supply': t.get('supply'), 'total': t.get('total'),
            'subtotals': (p.estimate or {}).get('subtotals') or {},
            'contingency': p.contingency, 'basis': p.get_price_basis_display(),
            'made_at': str((p.estimate or {}).get('made_at') or '')[:10],
            'coverage': ((p.estimate or {}).get('coverage') or {}).get('rate')}


def diff(est_supply, est_total, actual):
    if not est_supply or actual is None:
        return None
    pct = round((actual - est_supply) / est_supply * 100, 1)
    return {'amount': round(actual - est_supply), 'pct': pct, 'within': bool(est_total and actual <= est_total)}


BLOCK_NAMES = {'server': '서버', 'storage': '스토리지', 'etc': 'ETC', 'nw': 'NW', 'license': 'License'}


def block_split(summary):
    """견적 회차 비교표 → {견적 id: {구역: 금액}} (구매 사양과 짝지은 줄만, 짝 없는 줄은 'unmapped')"""
    out = {q['id']: {} for q in summary['quotes']}
    for r in summary['rows']:
        b = r.get('block') or ('unmapped' if r.get('category') == 'unmapped' else '')
        if not b:
            continue
        for qid, amt in (r.get('amounts') or {}).items():
            if amt:
                qid = int(qid)
                out.setdefault(qid, {})[b] = out.setdefault(qid, {}).get(b, 0) + amt
    return out


def block_rows(est_sub, act):
    """구역별 가견적 ↔ 견적 [{block, label, est, actual, pct}]"""
    rows = []
    for b, label in BLOCK_NAMES.items():
        e, a = (est_sub or {}).get(b) or 0, (act or {}).get(b) or 0
        if not e and not a:
            continue
        rows.append({'block': b, 'label': label, 'est': round(e), 'actual': round(a),
                     'pct': round((a - e) / e * 100, 1) if e else None})
    if (act or {}).get('unmapped'):
        rows.append({'block': 'unmapped', 'label': '짝 없는 줄', 'est': 0, 'actual': round(act['unmapped']), 'pct': None})
    return rows


# ---------------------------------------------------------------------------
# 실적 보정 (2026-12-29): 채택 견적 ÷ 가견적 비율을 모아 다음 가견적에 반영
#   구역 비율 = 채택 견적 구역 금액 ÷ 가견적 구역 소계 (둘 다 있는 구역만), 가SPEC마다 하나씩 → 중앙값
#   보정 가견적 = Σ 구역 소계 × 구역 중앙값 (구역 표본이 없으면 전체 중앙값, 그것도 없으면 1)
#   추천 예비율 = (전체 비율 − 1)의 80% 지점을 올림, 5~30% 사이 (표본 2건 이상일 때)
#   믿기 어려운 견적은 표본에서 뺌: 짝 없는 줄이 견적의 20% 넘음, 전체 비율이 0.5~2 밖, 구역 비율이 0.3~3 밖(그 구역만)
# ---------------------------------------------------------------------------
CAL_MIN = 2
CAL_UNMAPPED = 0.2
CAL_RANGE = (0.5, 2.0)
CAL_BLOCK_RANGE = (0.3, 3.0)


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2) if n else None


def _pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def calibration(exclude=None):
    """2분 캐시 (가SPEC 화면은 고칠 때마다 다시 계산하므로). 채택을 바꾸면 2분 안에 반영"""
    from django.core.cache import cache
    key = f'presales_cal_{exclude or 0}'
    hit = cache.get(key)
    if hit is None:
        hit = _calibration(exclude)
        cache.set(key, hit, 120)
    return hit


def _calibration(exclude=None):
    from reviews.models import Quote
    from reviews.quote_service import round_summary
    samples, per_block, skipped = [], {}, []
    qs_ = PreSpec.objects.filter(case__isnull=False).exclude(estimate={}).select_related('case')
    if exclude:
        qs_ = qs_.exclude(id=exclude)
    for p in qs_:
        q = Quote.objects.filter(round__case=p.case, adopted=True, merged_into__isnull=True).select_related('round').first()
        if not q:
            continue
        summ = round_summary(q.round)
        act = block_split(summ).get(q.id, {})
        sub = (p.estimate or {}).get('subtotals') or {}
        est_sum = sum(sub.get(b) or 0 for b in act if b in sub and (sub.get(b) or 0) > 0)
        act_sum = sum(v for b, v in act.items() if b in sub and (sub.get(b) or 0) > 0)
        if not est_sum:
            continue
        ratio = act_sum / est_sum
        um = act.get('unmapped') or 0
        if um > CAL_UNMAPPED * (act_sum + um):
            skipped.append({'no': p.no, 'vendor': q.vendor, 'reason': f'짝 없는 줄 {um / (act_sum + um):.0%}'})
            continue
        if not CAL_RANGE[0] <= ratio <= CAL_RANGE[1]:
            skipped.append({'no': p.no, 'vendor': q.vendor, 'reason': f'차이가 너무 큼 (×{ratio:.2f})'})
            continue
        samples.append({'no': p.no, 'id': p.id, 'vendor': q.vendor, 'ratio': round(ratio, 3), 'est': round(est_sum), 'actual': round(act_sum)})
        for b, e in sub.items():
            if e and act.get(b) and CAL_BLOCK_RANGE[0] <= act[b] / e <= CAL_BLOCK_RANGE[1]:
                per_block.setdefault(b, []).append(act[b] / e)
    ratios = [x['ratio'] for x in samples]
    overall = _median(ratios)
    suggest = None
    if len(ratios) >= CAL_MIN:
        import math
        dev = (_pct(ratios, 0.8) - 1) * 100
        suggest = int(min(30, max(5, math.ceil(dev))))
    return {'n': len(samples), 'overall': round(overall, 3) if overall else None,
            'blocks': {b: {'ratio': round(_median(v), 3), 'n': len(v), 'label': BLOCK_NAMES.get(b, b)} for b, v in per_block.items()},
            'suggest_contingency': suggest, 'samples': samples[:20], 'skipped': skipped[:20], 'min_samples': CAL_MIN}


def calibrated(est, cal):
    """가견적 소계 × 구역 보정 비율 → {supply, total(예비비 포함), by_block}"""
    if not cal or not cal.get('n'):
        return None
    sub = est.get('subtotals') or {}
    by, supply = {}, 0
    for b, v in sub.items():
        if not v:
            continue
        r = (cal['blocks'].get(b) or {}).get('ratio') or cal.get('overall') or 1
        by[b] = {'ratio': r, 'amount': round(v * r)}
        supply += v * r
    cont = est.get('contingency') or 0
    return {'supply': round(supply), 'total': round(supply * (1 + cont / 100)), 'by_block': by, 'n': cal['n']}


def actual_quotes(p):
    """가SPEC 상세용: 넘긴 심의건의 마지막 회차 견적 (공급사·비교 합계·채택) + 가견적 대비"""
    if not p.case_id:
        return None
    from reviews.quote_service import round_summary
    rnd = p.case.quote_rounds.order_by('-no').first()
    t = (p.estimate or {}).get('totals') or {}
    out = {'case': p.case_id, 'round': None, 'quotes': [], 'supply': t.get('supply'), 'total': t.get('total')}
    if not rnd:
        return out
    s = round_summary(rnd)
    split = block_split(s)
    sub = (p.estimate or {}).get('subtotals') or {}
    out['round'] = {'no': rnd.no, 'stage': rnd.get_stage_display() if hasattr(rnd, 'get_stage_display') else ''}
    for q in s['quotes']:
        out['quotes'].append({'vendor': q['vendor'], 'maker': q['maker'], 'total': q['total'], 'adopted': q['adopted'],
                              'quote_date': q['quote_date'], 'diff': diff(t.get('supply'), t.get('total'), q['total']),
                              'blocks': block_rows(sub, split.get(q['id']))})
    return out


# ---------------------------------------------------------------------------
# 설비 capa
# ---------------------------------------------------------------------------
MAX_EQUIP_ROWS = 300


def clean_equip_rows(rows):
    if not isinstance(rows, list) or len(rows) > MAX_EQUIP_ROWS:
        raise ValidationError(f'설비 줄은 {MAX_EQUIP_ROWS}개까지입니다.')
    out = []
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            raise ValidationError(f'{i}번째 설비 줄 형식이 잘못되었습니다.')
        row = {'name': _t(r.get('name'), 150), 'note': _t(r.get('note'), 200)}
        for k in ('count', 'gb', 'daily', 'days'):
            raw = r.get(k)
            if raw in (None, ''):
                continue
            v = _num(raw)
            if v is None or v < 0:
                raise ValidationError(f"{i}번째 설비 줄({row['name'] or '이름 없음'})의 숫자가 올바르지 않습니다.")
            row[k] = int(v) if k in ('count', 'days') else round(v, 3)
        if not row['name'] and not row.get('count'):
            continue   # 빈 줄
        if not row['name']:
            raise ValidationError(f'{i}번째 설비 줄에 설비 이름을 넣어 주세요.')
        out.append(row)
    return out


MAX_STATS = 5000


def clean_stats(stats):
    """설비 × STEP 실적 [{equip, step, lots, wafers, defects}] — 같은 설비·STEP이 또 나오면 더함"""
    if not isinstance(stats, list) or len(stats) > MAX_STATS:
        raise ValidationError(f'실적은 {MAX_STATS}줄까지입니다.')
    merged = {}
    for i, r in enumerate(stats, 1):
        if isinstance(r, (list, tuple)):
            r = dict(zip(('equip', 'step', 'lots', 'wafers', 'defects'), r))
        if not isinstance(r, dict):
            raise ValidationError(f'실적 {i}번째 줄 형식이 잘못되었습니다.')
        eq, st = _t(r.get('equip'), 50), _t(r.get('step'), 50)
        if not eq:
            raise ValidationError(f'실적 {i}번째 줄에 EQUIP ID가 없습니다.')
        nums = []
        for k in ('lots', 'wafers', 'defects'):
            v = _num(str(r.get(k) if r.get(k) is not None else 0).replace(',', ''))
            if v is None or v < 0:
                raise ValidationError(f'실적 {i}번째 줄({eq} {st})의 {k.upper()} 수가 올바르지 않습니다.')
            nums.append(int(v))
        m = merged.setdefault((eq, st), {'equip': eq, 'step': st, 'lots': 0, 'wafers': 0, 'defects': 0})
        m['lots'] += nums[0]
        m['wafers'] += nums[1]
        m['defects'] += nums[2]
    return list(merged.values())


def clean_basis(basis):
    if not isinstance(basis, dict):
        raise ValidationError('용량 기준 형식이 잘못되었습니다.')
    out = {}
    for k, lo in (('period_days', 0.0001), ('days', 0)):
        if k in basis and basis[k] not in (None, ''):
            v = _num(basis[k])
            if v is None or v < lo:
                raise ValidationError('집계 기간·보관일은 0보다 큰 숫자로 넣어 주세요.')
            out[k] = v if k == 'period_days' else int(v)
    types = {}
    for t, p in (basis.get('types') or {}).items():
        if not isinstance(p, dict):
            continue
        types[_t(t, 50)] = {}
        for k in ('mb_wafer', 'kb_defect', 'mb_lot'):
            if p.get(k) not in (None, ''):
                v = _num(p[k])
                if v is None or v < 0:
                    raise ValidationError(f'{t} 단위 용량이 올바르지 않습니다.')
                types[_t(t, 50)][k] = v
    out['types'] = types
    return out


def eq_dict(e, full=False):
    site = SITE_CODES.get(e.site)
    d = {'id': e.id, 'title': e.title, 'line_code': e.line_code, 'line_name': e.line_name, 'site': e.site,
         'site_name': site['name'] if site else '', 'building': e.building, 'product': e.product, 'note': e.note,
         'totals': sz.totals(e.rows), 'updated_at': e.updated_at.isoformat() if e.updated_at else None,
         'updated_by': e.updated_by.username if e.updated_by_id else ''}
    if full:
        d['rows'] = [{**r, 'gb_each': round(sz.row_gb(r), 3)} for r in e.rows or []]
        d['prespecs'] = [{'id': p.id, 'no': p.no, 'title': p.title} for p in e.prespecs.all()]
        d['stats'] = e.stats or []
        d['stat_summary'] = sz.derive(e.stats, e.basis)[1] if e.stats else None
        d['basis'] = sz.full_basis(e.basis, e.stats or [])
    return d


def eq_list():
    return [eq_dict(e) for e in EquipCapa.objects.select_related('updated_by')]


def save_eq(e, data, user=None):
    if 'title' in data:
        e.title = _t(data['title'], 200)
    if not e.title:
        raise ValidationError('이름을 넣어 주세요.')
    if 'line_code' in data:
        e.line_code, e.line_name = _line_name(data['line_code'])
    if 'site' in data or 'building' in data:
        e.site, e.building = _site(data.get('site', e.site), data.get('building', e.building))
    for f, n in (('product', 50),):
        if f in data:
            setattr(e, f, _t(data[f], n))
    if 'note' in data:
        e.note = _t(data['note'])
    if 'stats' in data:
        e.stats = clean_stats(data['stats'] or [])
    if 'basis' in data:
        e.basis = clean_basis(data['basis'] or {})
    manual = [r for r in (data['rows'] if 'rows' in data else (e.rows or [])) if not (isinstance(r, dict) and r.get('src') == 'data')]
    if 'rows' in data or 'stats' in data or 'basis' in data:
        derived = sz.derive(e.stats, e.basis)[0] if e.stats else []
        e.rows = derived + clean_equip_rows(manual)   # 실적에서 만든 줄은 저장할 때마다 다시 계산, 직접 넣은 줄은 그대로
    e.updated_by = user if user and user.is_authenticated else None
    e.save()
    return e


def create_eq(data, user=None):
    from .sample_equip import SAMPLE_STATS, SAMPLE_TITLE
    e = EquipCapa()
    if data.get('sample'):   # 설비 × STEP 집계 샘플 (임시값)
        data = {'title': SAMPLE_TITLE, 'stats': SAMPLE_STATS, 'basis': {}, **{k: v for k, v in data.items() if k != 'sample'}}
    if data.get('copy_from'):
        src = EquipCapa.objects.get(id=int(data['copy_from']))
        e.rows, e.product, e.line_code, e.line_name = list(src.rows or []), src.product, src.line_code, src.line_name
        e.stats, e.basis = list(src.stats or []), dict(src.basis or {})
    return save_eq(e, {'rows': e.rows, **data}, user)


# ---------------------------------------------------------------------------
# 랙·전력 확인 (사이트 capa)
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
# 이미 했던 기록 → 칸 자동완성·'기록에서 추가' (12/29)
# 심의 구매 사양(전체 심의건) + 표준사양서 + 가SPEC 줄에서 같은 장비(구역·유형·제조사·모델·Spec)를 묶어 최근 것부터
# ---------------------------------------------------------------------------
HISTORY_PER_BLOCK = 300
_DROP = ('id', 'project', 'from_source', 'unit_price', 'per_equip', 'base_qty', 'per_equip_even')


def _sig(it):
    d = it.get('data') or {}
    b = it.get('block')
    extra = ''
    if b in ('etc', 'nw'):
        extra = str(d.get('spec') or '')
    elif b == 'license':
        extra = f"{d.get('version') or ''}|{d.get('edition') or ''}"
    elif b == 'storage':
        extra = '|'.join(f"{x.get('type')}{x.get('size')}{x.get('unit')}" for x in d.get('disks') or [])
    elif b == 'server':
        extra = f"{d.get('cpu') or ''}|{d.get('mem') or ''}"
    return (b, str(it.get('kind') or '').strip().upper(), str(it.get('maker') or '').strip().upper(),
            str(it.get('model') or '').strip().upper(), extra.strip().upper())


def history():
    from reviews.models import SpecItem
    out, seen = {}, {}

    def add(it, src):
        if not it.get('block') or not (it.get('model') or it.get('maker')):
            return
        k = _sig(it)
        if k in seen:
            seen[k]['count'] += 1
            return
        lst = out.setdefault(it['block'], [])
        if len(lst) >= HISTORY_PER_BLOCK:
            return
        t = {'kind': it.get('kind') or '', 'maker': it.get('maker') or '', 'model': it.get('model') or '',
             'data': {k2: v for k2, v in (it.get('data') or {}).items() if k2 not in ('vm_win', 'vm_linux')},
             'src': src, 'count': 1}
        seen[k] = t
        lst.append(t)
    for p in PreSpec.objects.order_by('-updated_at')[:200]:
        for it in p.lines or []:
            add(it, f'가SPEC {p.no}')
    for s in StandardSpec.objects.order_by('-updated_at')[:200]:
        for it in s.lines or []:
            add(it, f'표준사양서 {s.product} {s.name}')
    items = SpecItem.objects.select_related('case').order_by('-case__updated_at', 'order')[:5000]
    for x in items:
        add({'block': x.block, 'kind': x.kind, 'maker': x.maker, 'model': x.model, 'data': x.data or {}}, f'심의 {x.case.title}'[:120])
    return out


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
        'standards': std_list(), 'cases': list(cases), 'equip_capas': eq_list(), 'history': history(),
        'bases': [{'key': k, 'label': v} for k, v in PreSpec.BASIS_CHOICES],
        'old_days': pricing.OLD_DAYS,
    }
