"""발주·납품 비교 API (2026-12-08). 화면은 시안(디자인) 확인 뒤 붙인다."""
from django.http import JsonResponse
from django.db import IntegrityError

from assets.services import ValidationError, _parse_date
from assets.views import api, body, require_admin_confirm
from reviews.models import ReviewCase

from . import delivery_forms, delivery_pdf, services
from .models import CheckLine, CheckRound, Project, ReceivingUnit, SourceDoc
from .spec_keys import disk_upgrade


def project_dict(p, detail=False):
    out = {'project_code': p.project_code, 'name': p.name, 'customer': p.customer, 'line': p.line,
           'status': p.status, 'case_id': p.case_id, 'case_title': p.case.title if p.case_id else '',
           'review_project_id': p.review_project_id, 'updated_at': p.updated_at.isoformat()}
    if detail:
        docs = list(p.docs.all())
        out['docs'] = [doc_dict(d) for d in docs]
        out['rounds'] = [round_dict(r) for r in p.rounds.all()]
        out['units'] = [unit_dict(u, place=True) for u in p.units.select_related(
            'server_asset__rack__building__campus', 'intake_server__rack')]
    return out


def doc_dict(d):
    out = {'id': d.id, 'kind': d.kind, 'kind_label': d.get_kind_display(), 'doc_no': d.doc_no, 'vendor': d.vendor,
           'received_on': d.received_on.isoformat() if d.received_on else None,
           'review_snapshot_at': d.review_snapshot_at.isoformat() if d.review_snapshot_at else None,
           'file_name': d.file_name, 'has_file': bool(d.file), 'note': d.note,
           'items': [{'id': i.id, 'block': i.block, 'name': i.name, 'maker': i.maker, 'model': i.model,
                      'part_no': i.part_no, 'qty': i.qty, 'specs': i.specs, 'summary': i.summary, 'parts': i.parts,
                      'serial_number': i.serial_number, 'spec_item_id': i.spec_item_id}
                     for i in d.items.all()]}
    if d.kind == 'PO':
        out['review_changes'] = services.po_changes(d)
        out['stale'] = bool(out['review_changes'])
    return out


def line_dict(ln):
    b, t = ln.base_item, ln.target_item
    return {'id': ln.id, 'parent_id': ln.parent_id, 'level': ln.level, 'field': ln.field,
            'name': (b.name if b and b.name else (t.name if t else '')), 'block': (b or t).block if (b or t) else '',
            'base_model': b.model if b else '', 'target_model': t.model if t else '',
            'base_value': ln.base_value, 'target_value': ln.target_value, 'result': ln.result,
            'result_label': ln.get_result_display(), 'reason': ln.reason, 'needs_reason': ln.needs_reason,
            # 심의보다 상위 규격의 디스크 (2026-12-22): 사유 '상위 대체'를 권하고 CIS 코드 확인을 알린다
            'upgrade': ln.field == '디스크' and ln.result == 'changed' and disk_upgrade(ln.base_value, ln.target_value)}


def round_dict(r, lines=False):
    out = {'id': r.id, 'base_doc_id': r.base_doc_id, 'target_doc_id': r.target_doc_id, 'status': r.status,
           'confirmed_by': r.confirmed_by.username if r.confirmed_by_id else '',
           'confirmed_at': r.confirmed_at.isoformat() if r.confirmed_at else None,
           'missing_reasons': len(services.missing_reasons(r))}
    if lines:
        out['lines'] = [line_dict(ln) for ln in r.lines.select_related('base_item', 'target_item')]
    return out


def unit_dict(u, place=False):
    out = {'id': u.id, 'block': u.block, 'maker': u.maker, 'model': u.model, 'seq': u.seq,
            'serial_number': u.serial_number or '', 'hostname': u.hostname,
            'ipmi_ip': u.ipmi_ip, 'service_ip': u.service_ip, 'switch_port': u.switch_port, 'stage': u.stage,
            'spec_item_id': u.spec_item_id, 'server_asset_id': u.server_asset_id, 'field_asset_id': u.field_asset_id}
    if place:      # 랙 배치 정보 (2026-12-28)
        from .place import unit_place_info
        out.update(unit_place_info(u))
    return out


# 발주로 넘어갈 수 있는 심의건 = 심의가 끝난 건 (2026-12-18 강민수): 완료 + 예전 상태값 승인·구매중·입고완료
# 작성중·심의중·반려는 고를 수 없음
ORDERABLE_CASE = ('DONE', 'APPROVED', 'PURCHASE', 'RECEIVED')


@api('GET')
def pjt_choices(request):
    """새 프로젝트에서 고를 PJT: 심의가 완료된 심의건에 정해 둔 PJT 코드 (2026-12-18 강민수)
    이미 프로젝트로 만든 코드는 used=프로젝트 코드로 표시 (화면에서 고르지 못하게)"""
    from core.views import site_map
    from reviews.models import ReviewCasePjt
    sites = site_map()
    used = {c.lower() for c in Project.objects.values_list('project_code', flat=True)}
    rows = (ReviewCasePjt.objects.filter(case__status__in=ORDERABLE_CASE, case__kind='REVIEW')
            .select_related('case', 'pjt').order_by('-case__updated_at', 'case_id', 'order', 'id'))
    projects_of = {}
    items = []
    for r in rows:
        c, p = r.case, r.pjt
        if c.id not in projects_of:
            projects_of[c.id] = [{'id': x.id, 'name': x.name} for x in c.projects.all()]
        items.append({
            'code': r.code, 'case_id': c.id, 'case_title': c.title, 'case_status': c.status,
            'case_status_label': c.get_status_display(), 'case_year': c.year, 'case_line': c.line, 'case_product': c.product,
            'customer': (p.customer if p else '') or '', 'site': ', '.join(sites.get(p.customer_line.upper(), [])) if p and p.customer else '', 'line': (p.line if p else '') or c.line,
            'product': (p.product if p else '') or c.product, 'sales_year': (p.sales_year if p else '') or '',
            'review_projects': projects_of[c.id], 'used': r.code.lower() in used,
        })
    return JsonResponse({'items': items})


@api('GET', 'POST')
def projects(request):
    if request.method == 'GET':
        return JsonResponse({'projects': [project_dict(p) for p in Project.objects.select_related('case')]})
    data = body(request)
    code = str(data.get('project_code') or '').strip()
    # 프로젝트 코드는 심의가 완료된 심의건에 정해 둔 PJT 코드에서 고른다 (2026-12-18 강민수:
    # 심의에서 PJT 를 정하고 그 최종 심의 자료가 발주로 넘어감 → 검색 대신 심의건 PJT 목록에서 선택)
    if not code or not data.get('case_id'):
        raise ValidationError('심의가 완료된 심의건의 PJT 코드를 골라 주세요.')
    try:
        case = ReviewCase.objects.reviews().get(id=int(data['case_id']))
    except (ReviewCase.DoesNotExist, TypeError, ValueError):
        raise ValidationError('심의건을 찾을 수 없습니다. 화면을 새로 고쳐 주세요.')
    if case.status not in ORDERABLE_CASE:
        raise ValidationError(f"심의건 '{case.title}'은(는) 아직 {case.get_status_display()} 상태입니다. 심의가 완료된 심의건만 고를 수 있습니다.")
    cp = case.pjts.filter(code__iexact=code).first()
    if not cp:
        raise ValidationError(f"심의건 '{case.title}'에 PJT 코드 {code}가 없습니다. "
                              f"ADB 심의 › H/W SPEC 산정 › 견적서에서 PJT 코드를 먼저 넣어 주세요.")
    code = cp.code
    if len(code) > Project._meta.get_field('project_code').max_length:
        raise ValidationError(f'PJT 코드 {code}가 너무 깁니다.')
    if Project.objects.filter(project_code__iexact=code).exists():
        raise ValidationError(f'프로젝트 코드 {code}가 이미 있습니다.')
    rp = case.projects.get(id=data['review_project_id']) if data.get('review_project_id') else None
    p = Project.objects.create(project_code=code, case=case, review_project=rp, created_by=request.user,
                               **{k: str(data.get(k) or '').strip() for k in ('name', 'customer', 'line')})
    return JsonResponse(project_dict(p, detail=True))


@api('GET', 'DELETE')
def project_detail(request, code):
    p = Project.objects.get(project_code=code)
    if request.method == 'DELETE':
        return _delete(request, p)
    return JsonResponse(project_dict(p, detail=True))


def _delete(request, target):
    plan = services.delete_plan(target)
    if plan['blockers']:
        raise ValidationError(' '.join(plan['blockers']))
    admin = require_admin_confirm(request)
    services.delete_target(target)
    return JsonResponse({'message': f"{plan['target']}을(를) 지웠습니다.", 'approved_by': admin.username, **plan})


DELETE_KINDS = {'project': (Project, 'project_code'), 'doc': (SourceDoc, 'id'), 'round': (CheckRound, 'id')}


@api('GET')
def delete_check(request, kind, key):
    """지우기 전 확인: 막는 이유와 함께 지워질 것 (지우지 않는다)"""
    if kind not in DELETE_KINDS:
        raise ValidationError('알 수 없는 대상입니다.')
    model, field = DELETE_KINDS[kind]
    return JsonResponse(services.delete_plan(model.objects.get(**{field: key})))


@api('DELETE')
def delete_doc(request, doc_id):
    return _delete(request, SourceDoc.objects.get(id=doc_id))


@api('POST')
def make_po(request, code):
    p = Project.objects.get(project_code=code)
    data = body(request)
    doc = services.make_po(p, request.user, doc_no=str(data.get('doc_no') or ''), vendor=str(data.get('vendor') or ''))
    return JsonResponse(doc_dict(doc))


@api('POST')
def add_doc(request, code):
    p = Project.objects.get(project_code=code)
    data = body(request)
    doc = services.add_doc(p, data.get('kind'), data.get('items') or [], request.user,
                           doc_no=str(data.get('doc_no') or ''), vendor=str(data.get('vendor') or ''),
                           received_on=_parse_date(str(data.get('received_on') or ''), '받은 날'), note=str(data.get('note') or ''))
    return JsonResponse(doc_dict(doc))


@api('POST')
def compare(request, code):
    p = Project.objects.get(project_code=code)
    data = body(request)
    base = SourceDoc.objects.get(id=data['base_doc_id'])
    target = SourceDoc.objects.get(id=data['target_doc_id'])
    return JsonResponse(round_dict(services.compare(p, base, target, request.user), lines=True))


@api('GET', 'DELETE')
def round_detail(request, round_id):
    r = CheckRound.objects.get(id=round_id)
    if request.method == 'DELETE':
        return _delete(request, r)
    return JsonResponse(round_dict(r, lines=True))


@api('PUT')
def line_reason(request, line_id):
    ln = services.set_reason(CheckLine.objects.get(id=line_id), body(request).get('reason'), request.user)
    return JsonResponse(line_dict(ln))


@api('POST')
def confirm_round(request, round_id):
    r = CheckRound.objects.get(id=round_id)
    units = services.confirm(r, request.user)
    reg = getattr(r, 'intake_registered', None) or {}
    return JsonResponse({**round_dict(r), 'units_created': len(units),
                         'intake_registered': len(reg.get('placed') or []), 'intake_waiting': reg.get('waiting', 0)})


@api('POST')
def reopen_round(request, round_id):
    return JsonResponse(round_dict(services.reopen(CheckRound.objects.get(id=round_id))))


@api('PUT')
def update_unit(request, unit_id):
    u = ReceivingUnit.objects.get(id=unit_id)
    try:
        warnings = services.save_unit(u, body(request))
    except IntegrityError:
        raise ValidationError('S/N이 다른 장비와 겹칩니다.')
    return JsonResponse({**unit_dict(u), 'warnings': warnings})


MAX_UPLOAD = 10 * 1024 * 1024


def _upload(request):
    f = request.FILES.get('file')
    if f is not None and f.size > MAX_UPLOAD:
        raise ValidationError('파일이 너무 큽니다. (최대 10MB)')
    return f


@api('POST')
def parse_delivery(request, code):
    """납품확인서 PDF·엑셀(file) 또는 붙여넣은 글자(text)를 읽어 돌려준다. 저장하지 않는다. format = 알아본 양식"""
    Project.objects.get(project_code=code)
    f = _upload(request)
    text = request.POST.get('text', '')
    if f is not None:
        name = (f.name or '').lower()
        if name.endswith(('.xlsx', '.xlsm', '.xls')):
            parsed = delivery_forms.read_xlsx(f)
        else:
            parsed = delivery_forms.read_pdf(f)
    elif text.strip():
        parsed = delivery_pdf.parse_lines(text.splitlines())
        parsed['format'] = '붙여넣은 글자 (투비던아이티형)'
    else:
        raise ValidationError('납품확인서 PDF·엑셀을 고르거나 내용을 붙여넣어 주세요.')
    return JsonResponse({'meta': parsed['meta'], 'items': delivery_forms.to_items(parsed), 'format': parsed.get('format', ''),
                         'warnings': parsed.get('warnings', [])})


@api('POST')
def attach_doc_file(request, doc_id):
    """비교 자료에 원본 파일(PDF·스캔·엑셀)을 붙인다."""
    doc = SourceDoc.objects.get(id=doc_id)
    f = _upload(request)
    if f is None:
        raise ValidationError('파일을 골라 주세요.')
    doc.file_name = f.name[:255]
    doc.file.save(f.name, f, save=False)
    doc.save()
    return JsonResponse(doc_dict(doc))


# ---------------------------------------------------------------------------
# 납품 › 확정된 입고 장비를 사이트 현황 랙에 배치 (2026-12-28 강민수)
# ---------------------------------------------------------------------------
@api('POST')
def place_units(request, code):
    """body: {items: [{id(입고 장비), rack_id, start_u, size_u}], dry_run} — H/W 현황 직접 배치와 같은 모양"""
    from .place import place_units as run
    data = body(request)
    r = run(Project.objects.get(project_code=code), data.get('items') or [], request.user, dry_run=bool(data.get('dry_run')))
    if r['problems'] and not data.get('dry_run'):
        raise ValidationError(r['problems'][0] + (f" 외 {len(r['problems']) - 1}건" if len(r['problems']) > 1 else ''))
    return JsonResponse(r)


# ---------------------------------------------------------------------------
# 랙 화면 납품확인서 보기·첨부 (2026-12-28 강민수, 시안 1)
# ---------------------------------------------------------------------------
@api('GET', 'POST')
def rack_delivery_docs(request, rack_id):
    from assets.models import Rack
    from . import rack_docs
    rack = Rack.objects.get(id=rack_id)
    if request.method == 'POST':
        a = rack_docs.attach(rack, request.FILES.get('file'), (request.POST.get('project_code') or '').strip(),
                             request.POST.get('note', ''), request.user)
        return JsonResponse({**rack_docs.rack_docs(rack), 'added': f'att-{a.id}'})
    return JsonResponse(rack_docs.rack_docs(rack))


@api('GET')
def delivery_file(request, kind, obj_id):
    """창에서 보기(엑셀은 PDF 로 바꿔서) · ?download=1 이면 원본 내려받기"""
    from urllib.parse import quote
    from django.http import HttpResponse
    from . import rack_docs
    if request.GET.get('download') == '1':
        f, name = rack_docs.file_of(kind, obj_id)
        with f.open('rb') as fh:
            data = fh.read()
        res = HttpResponse(data, content_type='application/octet-stream')
        res['Content-Disposition'] = f"attachment; filename*=UTF-8''{quote(name)}"
        return res
    data, ctype, name = rack_docs.view_bytes(kind, obj_id)
    res = HttpResponse(data, content_type=ctype)
    res['Content-Disposition'] = f"inline; filename*=UTF-8''{quote(name)}"
    res['X-Content-Type-Options'] = 'nosniff'
    return res


@api('DELETE')
def delete_attachment(request, att_id):
    from . import rack_docs
    from .models import DeliveryAttachment
    a = DeliveryAttachment.objects.get(id=att_id)
    admin = require_admin_confirm(request)
    name = a.file_name
    rack_docs.delete_attachment(a)
    return JsonResponse({'message': f"첨부한 납품확인서 {name}을(를) 지웠습니다.", 'approved_by': admin.username})
