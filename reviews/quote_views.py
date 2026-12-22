"""견적 API (2026-12-11 강재규). 모두 로그인 필요. 원본 견적서는 이 API로만 내려받는다."""
import io
import re
from datetime import date

from django.db import transaction
from django.http import FileResponse, JsonResponse
from openpyxl import Workbook

from assets.services import ValidationError
from assets.views import api, body
from catalog.models import DirectPrice
from . import quote_service as qs
from . import spec
from .models import Quote, QuoteGroup, QuoteLine, QuoteRound, ReviewCase
from .quote_read import quote_sheets
from .services import check_upload
from .views import _file_response

DIRECT_KEYS = qs.DIRECT_KEYS


# ---------------------------------------------------------------------------
# 회차
# ---------------------------------------------------------------------------
@api('GET', 'POST')
def rounds(request, case_id):
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'POST':
        d = body(request)
        rnd = qs.create_round(case, request.user, stage=d.get('stage') or 'SPEC', note=str(d.get('note') or ''))
        return JsonResponse(qs.round_summary(rnd))
    return JsonResponse({'rounds': [qs.round_dict(r) for r in case.quote_rounds.order_by('no')],
                         'adopted_round': (qs.adopted_quote(case).round_id if qs.adopted_quote(case) else None)})


@api('GET', 'DELETE')
def round_detail(request, round_id):
    rnd = QuoteRound.objects.get(id=round_id)
    if request.method == 'DELETE':
        if rnd.quotes.filter(adopted=True).exists():
            raise ValidationError('채택한 견적이 있는 회차는 지울 수 없습니다.')
        with transaction.atomic():
            files = [q.file for q in rnd.quotes.all() if q.file]
            rnd.delete()
        for f in files:
            f.storage.delete(f.name)
        return JsonResponse({'success': True})
    return JsonResponse(qs.round_summary(rnd))


@api('POST')
def round_sheets(request, round_id):
    QuoteRound.objects.get(id=round_id)
    f = request.FILES.get('file')
    check_upload(f, ('.xlsx', '.xlsm'), '견적서 엑셀')
    return JsonResponse({'sheets': quote_sheets(f)})


@api('POST')
def round_quotes(request, round_id):
    rnd = QuoteRound.objects.get(id=round_id)
    f = request.FILES.get('file')
    check_upload(f, ('.xlsx', '.xlsm'), '견적서 엑셀')
    qs.add_quote(rnd, f, f.name, sheet=request.POST.get('sheet') or None, vendor=request.POST.get('vendor') or '',
                 user=request.user)
    return JsonResponse(qs.round_summary(rnd))


# ---------------------------------------------------------------------------
# 견적서·줄
# ---------------------------------------------------------------------------
@api('DELETE')
def quote_detail(request, quote_id):
    q = Quote.objects.select_related('round').get(id=quote_id)
    if q.merged_into_id:
        raise ValidationError('합쳐진 견적입니다. 먼저 합치기를 풀어 주세요.')
    rnd = q.round
    files = [p.file for p in qs.quote_parts(q) if p.file]   # 합친 원본 파일까지
    q.delete()
    for f in files:
        f.storage.delete(f.name)
    return JsonResponse(qs.round_summary(rnd))


@api('POST')
def quote_merge(request, quote_id):
    """견적 합치기: body {quotes: [합칠 견적 id…]} → 이 견적으로 합침"""
    q = Quote.objects.select_related('round').get(id=quote_id)
    qs.merge_quotes(q, body(request).get('quotes') or [])
    return JsonResponse(qs.round_summary(q.round))


@api('POST')
def quote_unmerge(request, quote_id):
    """합치기 풀기: 합쳐진 견적 id"""
    q = Quote.objects.select_related('round').get(id=quote_id)
    qs.unmerge_quote(q)
    return JsonResponse(qs.round_summary(q.round))


@api('GET')
def quote_file(request, quote_id):
    q = Quote.objects.get(id=quote_id)
    return _file_response(q.file, q.file_name or None)


@api('POST')
def quote_adopt(request, quote_id):
    q = Quote.objects.select_related('round').get(id=quote_id)
    (qs.adopt if body(request).get('adopted', True) else qs.unadopt)(q)
    return JsonResponse(qs.round_summary(q.round))


def line_dict(ln):
    return {'id': ln.id, 'row': ln.row, 'group': ln.group_id, 'label': ln.label, 'part_no': ln.part_no, 'desc': ln.desc,
            'qty': ln.qty, 'unit_supply': ln.unit_supply, 'amount_supply': ln.amount_supply, 'per_unit': ln.per_unit,
            'head': ln.head, 'category': ln.category, 'auto_category': ln.auto_category, 'spec_item': ln.spec_item_id,
            'target_group': ln.target_group_id, 'part_key': ln.part_key, 'warn': ln.warn, 'src_quote': ln.src_quote_id}


def group_dict(g):
    return {'id': g.id, 'label': g.label, 'desc': g.desc, 'qty': g.qty, 'kind': g.kind, 'src_quote': g.src_quote_id,
            'spec_items': [o.id for o in g.spec_items.all()]}


@api('GET')
def quote_lines(request, quote_id):
    q = Quote.objects.get(id=quote_id)
    items = [{'id': o.id, 'block': o.block, 'name': o.name, 'model': o.model, 'qty': spec.clean_num(o.qty)}
             for o in q.round.case.spec_items.order_by('order', 'id')]
    return JsonResponse({'quote': q.id, 'groups': [group_dict(g) for g in q.groups.prefetch_related('spec_items')],
                         'lines': [line_dict(ln) for ln in q.lines.all()], 'spec_items': items,
                         'categories': QuoteLine.CATEGORY_CHOICES})


@api('PUT')
def line_update(request, line_id):
    ln = QuoteLine.objects.select_related('quote__round').get(id=line_id)
    d = body(request)
    kw = {}
    if 'spec_item' in d:
        kw['spec_item_id'] = d['spec_item']
    if 'target_group' in d:
        kw['target_group_id'] = d['target_group']
    qs.set_line(ln, category=d.get('category'), **kw)
    return JsonResponse({'line': line_dict(ln)})


@api('PUT')
def group_update(request, group_id):
    g = QuoteGroup.objects.select_related('quote__round').get(id=group_id)
    qs.set_group(g, body(request).get('spec_items') or [])
    return JsonResponse({'group': group_dict(g)})


# ---------------------------------------------------------------------------
# 직접 구매 단가 (Windows·RHEL·Oracle·MS-SQL)
# ---------------------------------------------------------------------------
def _prices():
    have = {d.key: d for d in DirectPrice.objects.all()}
    out = []
    for k in DIRECT_KEYS:
        d = have.get(k)
        out.append({'key': k, 'name': spec.SW_BY_KEY[k]['name'], 'unit': spec.SW_BY_KEY[k]['unit'],
                    'unit_price': d.unit_price if d else None, 'unit_note': d.unit_note if d else '',
                    'base_date': d.base_date.isoformat() if d and d.base_date else '', 'note': d.note if d else ''})
    return out


@api('GET', 'PUT')
def direct_prices(request):
    if request.method == 'PUT':
        rows = body(request).get('prices') or []
        with transaction.atomic():
            for r in rows:
                k = r.get('key')
                if k not in DIRECT_KEYS:
                    raise ValidationError(f'알 수 없는 제품입니다: {k}')
                price = r.get('unit_price')
                if price not in (None, ''):
                    price = float(price)
                    if price < 0:
                        raise ValidationError('단가는 0 이상이어야 합니다.')
                d, _ = DirectPrice.objects.get_or_create(key=k)
                d.unit_price = None if price in (None, '') else price
                d.unit_note = str(r.get('unit_note') or '')[:50]
                d.base_date = date.fromisoformat(r['base_date']) if r.get('base_date') else None
                d.note = str(r.get('note') or '')[:255]
                d.save()
    return JsonResponse({'prices': _prices()})


# ---------------------------------------------------------------------------
# 부품별 단가 (가격 추이용)
# ---------------------------------------------------------------------------
def _filters(request):
    g = request.GET
    return dict(part_key=g.get('part_key', ''), vendor=g.get('vendor', ''),
                date_from=g.get('from') or None, date_to=g.get('to') or None)


@api('GET')
def price_rows(request):
    return JsonResponse({'rows': qs.price_rows(**_filters(request))})


PRICE_COLS = [('part_key', '부품'), ('category', '분류'), ('quote_date', '견적일'), ('vendor', '공급사'),
              ('maker', '제조사'), ('quote_no', '견적 번호'), ('case', '심의건'), ('round', '회차'), ('part_no', 'P/N'),
              ('desc', '내역'), ('qty', '수량'), ('unit_part_price', '단가 (공급가)'), ('adopted', '채택')]


@api('GET')
def price_rows_excel(request):
    wb = Workbook()
    ws = wb.active
    ws.title = '부품 단가'
    ws.append([label for _, label in PRICE_COLS])
    for r in qs.price_rows(**_filters(request)):
        ws.append([('O' if r[k] else '') if k == 'adopted' else r[k] for k, _ in PRICE_COLS])
    f = io.BytesIO()
    wb.save(f)
    f.seek(0)
    return FileResponse(f, as_attachment=True, filename='부품단가.xlsx',
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


# ---------------------------------------------------------------------------
# H/W SPEC 산정 › 견적서 메뉴 (2026-12-11): 견적 건 목록·신규 등록(PJT·제품)·IMPORT·EXPORT
# ---------------------------------------------------------------------------
def _quote_case_dict(c):
    rnd = max(c.quote_rounds.all(), key=lambda r: r.no, default=None)
    quotes = list(qs.visible_quotes(rnd)) if rnd else []
    adopted = qs.adopted_quote(c)
    adopted_d = None
    if adopted:
        s = qs.round_summary(adopted.round)
        adopted_d = {'vendor': adopted.vendor, 'total': next(q['total'] for q in s['quotes'] if q['id'] == adopted.id)}
    return {'id': c.id, 'title': c.title, 'line': c.line, 'product': c.product, 'year': c.year,
            'pjts': [p.code for p in c.pjts.all()],
            'round': {'no': rnd.no, 'stage_label': rnd.get_stage_display(), 'id': rnd.id} if rnd else None,
            'quotes': [q.vendor for q in quotes], 'adopted': adopted_d, 'item_count': c.spec_items.count(),
            'updated_at': c.updated_at.isoformat()}


@api('GET', 'POST')
def quote_cases(request):
    from django.db.models import Q
    from .views import case_dict, clean_case
    if request.method == 'POST':
        d = body(request)
        fields = clean_case({k: d.get(k) for k in ('title', 'line', 'product', 'year')}, partial=True)
        if not fields.get('title'):
            raise ValidationError('업무명을 입력해 주세요.')
        with transaction.atomic():
            case = ReviewCase.objects.create(created_by=request.user, **fields)
            codes = qs.set_pjts(case, d.get('pjts') or [])
        out = case_dict(case)
        out['pjts'] = codes
        return JsonResponse(out, status=201)
    q = (request.GET.get('q') or '').strip()
    cases = ReviewCase.objects.filter(Q(pjts__isnull=False) | Q(quote_rounds__isnull=False)).distinct()
    if q:
        cases = cases.filter(Q(title__icontains=q) | Q(product__icontains=q) | Q(line__icontains=q)
                             | Q(pjts__code__icontains=q)).distinct()
    cases = cases.prefetch_related('pjts', 'quote_rounds__quotes').order_by('-updated_at')[:300]
    return JsonResponse({'items': [_quote_case_dict(c) for c in cases]})


@api('PUT')
def case_pjts(request, case_id):
    case = ReviewCase.objects.get(id=case_id)
    return JsonResponse({'pjts': qs.set_pjts(case, body(request).get('pjts') or [])})


@api('POST')
def case_import(request, case_id):
    """IMPORT: 견적서 올리기. 회차를 고르지 않으면 마지막 회차(없으면 지금 사양으로 1차 자동)"""
    case = ReviewCase.objects.get(id=case_id)
    f = request.FILES.get('file')
    check_upload(f, ('.xlsx', '.xlsm'), '견적서 엑셀')
    rid = request.POST.get('round')
    rnd = QuoteRound.objects.get(id=rid, case=case) if rid else qs.ensure_round(case, request.user)
    qs.add_quote(rnd, f, f.name, sheet=request.POST.get('sheet') or None, vendor=request.POST.get('vendor') or '',
                 user=request.user)
    return JsonResponse(qs.round_summary(rnd))


@api('GET')
def round_export(request, round_id):
    rnd = QuoteRound.objects.select_related('case').get(id=round_id)
    wb = qs.export_round(rnd)
    f = io.BytesIO()
    wb.save(f)
    f.seek(0)
    name = re.sub(r'[\\/:*?"<>|]', ' ', f'견적비교_{rnd.case.title}_{rnd.no}차.xlsx')
    return FileResponse(f, as_attachment=True, filename=name,
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@api('POST')
def quote_sheets_any(request):
    """회차 없이 견적서 시트 목록 (첫 IMPORT 전에 시트를 고르게)"""
    f = request.FILES.get('file')
    check_upload(f, ('.xlsx', '.xlsm'), '견적서 엑셀')
    return JsonResponse({'sheets': quote_sheets(f)})
