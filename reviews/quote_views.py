"""견적 API (2026-12-11 강재규). 모두 로그인 필요. 원본 견적서는 이 API로만 내려받는다."""
import io
import re
import time
from datetime import date

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.http import FileResponse, JsonResponse
from django.utils import timezone
from openpyxl import Workbook

from assets.services import ValidationError
from assets.views import AdminConfirmError, api, body, require_admin_confirm
from catalog.models import DirectPrice
from . import quote_service as qs
from . import quote_add_storage
from . import spec
from .models import Quote, QuoteGroup, QuoteLine, QuoteRound, ReviewCase
from .quote_read import quote_sheets
from .services import check_upload
from .views import _file_response

DIRECT_KEYS = qs.DIRECT_KEYS


# ---------------------------------------------------------------------------
# 심의가 끝난 건의 견적 변경 = 관리자 확인 (2026-12-22 강재규)
#   심의를 통과한 견적은 발주로 넘어가므로, 바꾸는 API는 모두 _guard를 거친다. 관리자가 확인하면 그 로그인에서
#   그 심의건만 UNLOCK_SECONDS 동안 풀린다 (줄을 고칠 때마다 비밀번호를 다시 묻지 않게). 확인 기록은 관리 화면 로그에 남김
# ---------------------------------------------------------------------------
UNLOCK_SECONDS = 600


def _unlocked_until(request, case):
    return float((request.session.get('quote_unlock') or {}).get(str(case.id)) or 0)


def _guard(request, case):
    if case.passed and _unlocked_until(request, case) < time.time():
        raise AdminConfirmError(f"심의가 '{case.get_status_display()}' 상태입니다. 견적을 바꾸려면 관리자 확인이 필요합니다.")


def _case_of(quote):
    if not quote.round:
        raise ValidationError('단가용 견적서입니다. 파츠 단가 화면에서만 다룰 수 있습니다.')
    return quote.round.case


@api('POST')
def quote_unlock(request, case_id):
    """관리자 확인 {admin_username, admin_password} → 이 심의건의 견적 변경을 10분 동안 허용"""
    case = ReviewCase.objects.get(id=case_id)
    admin = require_admin_confirm(request, action='변경')
    now = time.time()
    unlocks = {k: v for k, v in (request.session.get('quote_unlock') or {}).items() if v > now}
    unlocks[str(case.id)] = now + UNLOCK_SECONDS
    request.session['quote_unlock'] = unlocks
    LogEntry.objects.create(user=admin, content_type=ContentType.objects.get_for_model(ReviewCase), object_id=str(case.id),
                            object_repr=str(case)[:200], action_flag=CHANGE,
                            change_message=f'심의 {case.get_status_display()} 건 견적 변경 허용 (요청: {request.user.username})')
    return JsonResponse({'success': True, 'seconds': UNLOCK_SECONDS})


def _touch(case_id):
    """견적이 바뀌면 심의건 수정일도 갱신 → 심의·견적 목록 위로 (2026-12-22)"""
    ReviewCase.objects.filter(pk=case_id).update(updated_at=timezone.now())


def _changed(rnd):
    _touch(rnd.case_id)
    return JsonResponse(qs.round_summary(rnd))


# ---------------------------------------------------------------------------
# 회차
# ---------------------------------------------------------------------------
@api('GET', 'POST')
def rounds(request, case_id):
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'POST':
        _guard(request, case)
        d = body(request)
        qs.need_spec(case)
        rnd = qs.create_round(case, request.user, stage=d.get('stage') or 'SPEC', note=str(d.get('note') or ''))
        return _changed(rnd)
    return JsonResponse({'rounds': [qs.round_dict(r) for r in case.quote_rounds.order_by('no')],
                         'adopted_round': (qs.adopted_quote(case).round_id if qs.adopted_quote(case) else None)})


@api('GET', 'DELETE')
def round_detail(request, round_id):
    rnd = QuoteRound.objects.get(id=round_id)
    if request.method == 'DELETE':
        _guard(request, rnd.case)
        if rnd.quotes.filter(adopted=True).exists():
            raise ValidationError('채택한 견적이 있는 회차는 지울 수 없습니다.')
        with transaction.atomic():
            files = [q.file for q in rnd.quotes.all() if q.file]
            rnd.delete()
        for f in files:
            f.storage.delete(f.name)
        _touch(rnd.case_id)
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
    _guard(request, rnd.case)
    f = request.FILES.get('file')
    check_upload(f, ('.xlsx', '.xlsm'), '견적서 엑셀')
    qs.add_quote(rnd, f, f.name, sheet=request.POST.get('sheet') or None, vendor=request.POST.get('vendor') or '',
                 user=request.user)
    return _changed(rnd)


# ---------------------------------------------------------------------------
# 견적서·줄
# ---------------------------------------------------------------------------
@api('DELETE')
def quote_detail(request, quote_id):
    q = Quote.objects.select_related('round').get(id=quote_id)
    if q.merged_into_id:
        raise ValidationError('합쳐진 견적입니다. 먼저 합치기를 풀어 주세요.')
    rnd = q.round
    if rnd:
        _guard(request, rnd.case)
    files = [p.file for p in qs.quote_parts(q) if p.file]   # 합친 원본 파일까지
    q.delete()
    for f in files:
        f.storage.delete(f.name)
    return _changed(rnd) if rnd else JsonResponse({'success': True})


@api('POST')
def quote_merge(request, quote_id):
    """견적 합치기: body {quotes: [합칠 견적 id…]} → 이 견적으로 합침"""
    q = Quote.objects.select_related('round').get(id=quote_id)
    _guard(request, _case_of(q))
    qs.merge_quotes(q, body(request).get('quotes') or [])
    return _changed(q.round)


@api('POST')
def quote_unmerge(request, quote_id):
    """합치기 풀기: 합쳐진 견적 id"""
    q = Quote.objects.select_related('round').get(id=quote_id)
    _guard(request, _case_of(q))
    qs.unmerge_quote(q)
    return _changed(q.round)


@api('GET')
def quote_file(request, quote_id):
    q = Quote.objects.get(id=quote_id)
    return _file_response(q.file, q.file_name or None)


@api('POST')
def quote_adopt(request, quote_id):
    q = Quote.objects.select_related('round').get(id=quote_id)
    _guard(request, _case_of(q))
    (qs.adopt if body(request).get('adopted', True) else qs.unadopt)(q)
    return _changed(q.round)


def line_dict(ln):
    return {'id': ln.id, 'row': ln.row, 'group': ln.group_id, 'label': ln.label, 'part_no': ln.part_no, 'desc': ln.desc,
            'qty': ln.qty, 'unit_supply': ln.unit_supply, 'amount_supply': ln.amount_supply, 'per_unit': ln.per_unit,
            'head': ln.head, 'category': ln.category, 'auto_category': ln.auto_category, 'spec_item': ln.spec_item_id,
            'target_group': ln.target_group_id, 'part_key': ln.part_key, 'warn': ln.warn, 'src_quote': ln.src_quote_id,
            'mem': qs.line_mem(ln) if ln.category == 'memory' and not ln.head else None, 'mem_edited': bool(ln.mem)}


def group_dict(g):
    return {'id': g.id, 'label': g.label, 'desc': g.desc, 'qty': g.qty, 'kind': g.kind, 'src_quote': g.src_quote_id,
            'spec_items': [o.id for o in g.spec_items.all()]}


@api('GET')
def quote_lines(request, quote_id):
    q = Quote.objects.get(id=quote_id)
    items = [{'id': o.id, 'block': o.block, 'name': o.name, 'model': o.model, 'qty': spec.clean_num(o.qty)}
             for o in _case_of(q).spec_items.order_by('order', 'id')]
    return JsonResponse({'quote': q.id, 'groups': [group_dict(g) for g in q.groups.prefetch_related('spec_items')],
                         'lines': [line_dict(ln) for ln in q.lines.all()], 'spec_items': items,
                         'categories': QuoteLine.CATEGORY_CHOICES})


@api('POST')
def quote_refill(request, quote_id):
    """빈 짝 다시 찾기"""
    q = Quote.objects.select_related('round').get(id=quote_id)
    _guard(request, _case_of(q))
    n = qs.refill(q)
    _touch(q.round.case_id)
    return JsonResponse({'filled': n, 'summary': qs.round_summary(q.round)})


@api('GET', 'POST')
def line_add_spec(request, line_id):
    """견적서의 스토리지 줄 → 구매 사양에 추가. GET: 견적에서 읽은 초안, POST: 확인한 값으로 추가하고 이 회차에서 짝지음"""
    ln = QuoteLine.objects.select_related('quote__round__case').get(id=line_id)
    case = _case_of(ln.quote)
    if request.method == 'GET':
        return JsonResponse(quote_add_storage.draft(ln))
    _guard(request, case)
    quote_add_storage.add(ln, body(request), request.user)
    return _changed(QuoteRound.objects.get(pk=ln.quote.round_id))


@api('PUT')
def line_maker(request, line_id):
    """삼성 제조 확인 결과 {status, note}"""
    ln = QuoteLine.objects.select_related('quote__round').get(id=line_id)
    _guard(request, _case_of(ln.quote))
    d = body(request)
    qs.set_maker_check(ln, d.get('status'), d.get('note'), request.user)
    return _changed(ln.quote.round)


@api('PUT')
def line_update(request, line_id):
    ln = QuoteLine.objects.select_related('quote__round').get(id=line_id)
    _guard(request, _case_of(ln.quote))
    d = body(request)
    kw = {}
    if 'spec_item' in d:
        kw['spec_item_id'] = d['spec_item']
    if 'target_group' in d:
        kw['target_group_id'] = d['target_group']
    if 'mem' in d:
        kw['mem'] = d['mem']
    qs.set_line(ln, category=d.get('category'), **kw)
    _touch(ln.quote.round.case_id)
    return JsonResponse({'line': line_dict(ln)})


@api('PUT')
def group_update(request, group_id):
    g = QuoteGroup.objects.select_related('quote__round').get(id=group_id)
    _guard(request, _case_of(g.quote))
    qs.set_group(g, body(request).get('spec_items') or [])
    _touch(g.quote.round.case_id)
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


PRICE_COLS = [('part_key', '부품'), ('category', '분류'), ('price_date', '단가 기준일'), ('quote_date', '견적서 견적일'), ('vendor', '공급사'),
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
    top = wb.create_sheet('파츠별 최신 단가')
    top.append(['분류', '파츠', 'P/N', '최신 단가 (공급가)', '단가 기준일', '기준일 출처', '공급사', '견적서 견적일', '이전 단가', '이전 기준일', '증감',
                '심의건', '견적서 파일'])
    g = request.GET
    for p in qs.part_prices(g.get('q', ''), g.get('category', '')):
        h, prev = p['latest'], p['prev'] or {}
        top.append([p['category_label'], h['desc'], h['part_no'], h['price'], h['date'], h['date_src'], h['vendor'], h['quote_date'],
                    prev.get('price'), prev.get('date'), p['diff'], h['case'], h['file_name']])
    for col, w in zip('ABCDEFGHIJKLM', (12, 60, 18, 18, 13, 14, 16, 14, 14, 13, 12, 26, 40)):
        top.column_dimensions[col].width = w
    for row in top.iter_rows(min_row=2):
        for i in (3, 8, 10):
            row[i].number_format = '#,##0'
    top.freeze_panes = 'A2'
    if g.get('view') == 'latest':   # '파츠 단가' 화면에서 내려받으면 최신 단가 시트를 먼저
        wb.move_sheet(top, -1)
        wb.active = 0
        ws.sheet_view.tabSelected = False
    f = io.BytesIO()
    wb.save(f)
    f.seek(0)
    return FileResponse(f, as_attachment=True, filename='부품단가.xlsx',
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@api('GET')
def part_prices(request):
    """파츠별 최신 단가 (설계 › H/W Spec 산정 › 파츠 단가, 2026-12-22)"""
    g = request.GET
    return JsonResponse({'items': qs.part_prices(g.get('q', ''), g.get('category', '')),
                         'categories': [c for c in QuoteLine.CATEGORY_CHOICES if c[0] != 'note'],
                         'quote_count': Quote.objects.count()})


@api('GET', 'POST')
def price_quotes(request):
    """단가용 견적서 목록 · 올리기 (심의·유지보수 건 없음, 2026-12-22 강재규). 삭제는 quote_detail DELETE"""
    if request.method == 'POST':
        f = request.FILES.get('file')
        check_upload(f, ('.xlsx', '.xlsm'), '견적서 엑셀')
        return JsonResponse({'added': [qs.price_quote_dict(q) for q in qs.add_price_quotes(f, f.name, request.user)]}, status=201)
    rows = Quote.objects.filter(round=None).select_related('uploaded_by').order_by('-id')
    return JsonResponse({'items': [qs.price_quote_dict(q) for q in rows]})


@api('PUT')
def quote_price_date(request, quote_id):
    """단가 기준일 고치기 {date: 'YYYY-MM-DD' | ''}. 비우면 파일 이름·파일 날짜로 다시 정함. 견적 금액은 바뀌지 않으므로 관리자 확인 없음"""
    q = qs.set_price_date(Quote.objects.get(id=quote_id), body(request).get('date'))
    return JsonResponse({'date': q.price_date.isoformat() if q.price_date else '', 'date_src': q.get_price_date_src_display()})


# ---------------------------------------------------------------------------
# H/W SPEC 산정 › 견적서 메뉴 (2026-12-11): 견적 건 목록·신규 등록(PJT·제품)·IMPORT·EXPORT
#   (2026-12-22 강재규) 목록은 모든 심의건 (PJT 코드·견적이 없는 건도. 화면에 'PJT 코드 없음' 경고), 심의 상태도 보임
# ---------------------------------------------------------------------------
def site_names():
    """사업장 약어 → 이름 {'SEC': '삼성'} (core.CodeName 3자리)"""
    from core.models import CodeName
    return {c: n for c, n in CodeName.objects.values_list('code', 'name') if len(c) == 3}


@api('GET')
def line_choices(request):
    """라인 고르기 목록 (2026-12-22): PJT 코드 둘째 구간 = 사업장 3자리 + 라인 3자리 (H26-SECC3W-… → SECC3W), 이름은 core.CodeName.
    라인 3자리가 같아도 사업장이 다르면 다른 라인이다"""
    from core.models import CodeName, PjtCode
    names = dict(CodeName.objects.values_list('code', 'name'))
    rows = PjtCode.objects.filter(is_active=True).exclude(customer='').exclude(line='').order_by('customer', 'line') \
        .values_list('customer', 'line').distinct()
    return JsonResponse({'lines': [{'code': c + ln, 'name': names.get(c + ln, '') or ln} for c, ln in rows]})


def _case_date(c):
    """목록의 월·분기 기준일: 받은 견적서의 가장 늦은 견적일, 없으면 등록일"""
    dates = [q.quote_date for r in c.quote_rounds.all() for q in r.quotes.all() if q.quote_date]
    return (max(dates), 'quote') if dates else (timezone.localdate(c.created_at), 'created')


def _quote_case_dict(c):
    day, src = _case_date(c)
    return {'date': day.isoformat(), 'date_src': src, 'line_code': c.line_code, 'id': c.id, 'title': c.title, 'line': c.line, 'product': c.product, 'year': c.year,
            'pjts': [p.code for p in c.pjts.all()], **qs.quote_brief(c),
            'kind': c.kind, 'parts_state': qs.parts_state(c) if c.is_parts else None,
            'incident': qs.incident_brief(c.incident) if c.is_parts else None,
            'status': c.status, 'status_label': c.get_status_display(), 'passed': c.passed,
            'item_count': c.n_items, 'updated_at': c.updated_at.isoformat()}


@api('GET', 'POST')
def quote_cases(request):
    from django.db.models import Count, Q
    from .views import case_dict, clean_case
    if request.method == 'POST':
        d = body(request)
        fields = clean_case({k: d.get(k) for k in ('title', 'line', 'product', 'year')}, partial=True)
        if not fields.get('title'):
            raise ValidationError('업무명을 입력해 주세요.')
        kind = d.get('kind') or 'REVIEW'
        if kind not in dict(ReviewCase.KIND_CHOICES):
            raise ValidationError('건 구분은 심의 또는 유지보수 파츠여야 합니다.')
        with transaction.atomic():
            case = ReviewCase.objects.create(created_by=request.user, kind=kind, **fields)
            if case.is_parts:
                qs.set_parts(case, {'incident': d.get('incident')})
            codes = qs.set_pjts(case, d.get('pjts') or [])
            qs.apply_line(case, d.get('line_code'))
        out = case_dict(case)
        out['pjts'] = codes
        return JsonResponse(out, status=201)
    q = (request.GET.get('q') or '').strip()
    cases = ReviewCase.objects.all()
    if q:
        cases = cases.filter(Q(title__icontains=q) | Q(product__icontains=q) | Q(line__icontains=q)
                             | Q(pjts__code__icontains=q) | Q(line_code__icontains=q)
                             | Q(incident__title__icontains=q)).distinct()
    if request.GET.get('kind') in dict(ReviewCase.KIND_CHOICES):
        cases = cases.filter(kind=request.GET['kind'])
    ids = list(cases.order_by().values_list('id', flat=True))   # 검색 조인과 줄 수 세기가 섞이지 않게 id로 다시 읽음
    cases = ReviewCase.objects.filter(id__in=ids).annotate(n_items=Count('spec_items')) \
        .select_related('incident__field_asset').prefetch_related('pjts', 'quote_rounds__quotes').order_by('-updated_at')
    return JsonResponse({'items': [_quote_case_dict(c) for c in cases], 'sites': site_names()})


@api('PUT')
def case_parts(request, case_id):
    """유지보수 파츠 건: 연결한 장애·유지보수 건, 완료 {incident?, done?} (2026-12-22)"""
    from .views import case_dict
    case = ReviewCase.objects.get(id=case_id)
    return JsonResponse(case_dict(qs.set_parts(case, body(request)), outputs=True))


@api('PUT')
def case_pjts(request, case_id):
    case = ReviewCase.objects.get(id=case_id)
    codes = qs.set_pjts(case, body(request).get('pjts') or [])
    qs.apply_line(case)
    return JsonResponse({'pjts': codes, 'line': case.line, 'line_code': case.line_code})


@api('POST')
def case_import(request, case_id):
    """IMPORT: 견적서 올리기. 회차를 고르지 않으면 마지막 회차(없으면 지금 사양으로 1차 자동)"""
    case = ReviewCase.objects.get(id=case_id)
    _guard(request, case)
    f = request.FILES.get('file')
    check_upload(f, ('.xlsx', '.xlsm'), '견적서 엑셀')
    rid = request.POST.get('round')
    rnd = QuoteRound.objects.get(id=rid, case=case) if rid else qs.ensure_round(case, request.user)
    qs.add_quote(rnd, f, f.name, sheet=request.POST.get('sheet') or None, vendor=request.POST.get('vendor') or '',
                 user=request.user)
    return _changed(rnd)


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
