"""셋업 문서 API (설계 › 3 셋업 문서, 2026-12-16)

GET  /api/setup-docs/                      목록 (+ 템플릿 제품 목록)
POST /api/setup-docs/                      만들기 {source: review|none, case, review_project, pjt_code, product, title, site, kind, counts{}, copy_from}
GET  /api/setup-docs/sources/              새 문서에서 고를 심의건
GET/PUT/DELETE /api/setup-docs/<id>/       자세히 / 고치기(title·pjt_code·product·site·kind·note) / 지우기(작성 중만, 관리자 확인)
POST /api/setup-docs/<id>/units/           장비 줄 더하기 {kind, hostname, admin_username, admin_password} — 추가 구매와 같아 관리자 확인
POST /api/setup-docs/<id>/hand-over/       넘기기 (hostname 잠금 → 유지보수 › 5 사내 입고, 12/16 수정)
GET  /api/setup-docs/<id>/excel/           템플릿 양식 엑셀 내려받기 (+ 'Rack 실장도' 시트, 심의 기반만)
GET  /api/setup-docs/<id>/rack/            랙 실장도 (심의 '[별첨] Rack 실장도' 배치 + 셋업 hostname·S/N, 2026-12-21)
PUT/DELETE /api/setup-docs/units/<id>/     장비 줄 고치기(칸·guests·reason — VM 줄 더하기·빼기는 자유) / 지우기(관리자 확인)
POST /api/setup-docs/<id>/refill-vms/      심의에서 VM 다시 가져오기 (VM 줄 없는 VM 호스트만)
POST /api/setup-docs/guests/<id>/move/     VM 줄을 다른 서버로 옮기기 {unit} (관리자 확인 없음)
POST /api/setup-docs/units/<id>/sn/        입고: S/N 채우기 {serial_number} → 키 교체
"""
from django.http import HttpResponse, JsonResponse

from assets.services import ValidationError
from assets.views import api, body, require_admin_confirm

from . import excel as xl
from . import services as sv
from .models import SetupDoc, SetupGuest, SetupUnit


def _detail(doc, **extra):
    return JsonResponse({'doc': sv.doc_detail(doc), **extra})


@api('GET', 'POST')
def docs(request):
    if request.method == 'POST':
        doc = sv.create_doc(body(request), user=request.user)
        return _detail(doc, docs=sv.doc_list())
    return JsonResponse({'docs': sv.doc_list(), 'products': sv.PRODUCTS})


@api('GET')
def sources(request):
    docs = [{'id': d.id, 'title': d.title, 'site': d.site} for d in SetupDoc.objects.all()[:200]]
    return JsonResponse({'cases': sv.sources(), 'docs': docs, 'products': sv.PRODUCTS})


@api('GET', 'PUT', 'DELETE')
def doc_detail(request, doc_id):
    doc = SetupDoc.objects.get(id=doc_id)
    if request.method == 'GET':
        return _detail(doc)
    if request.method == 'PUT':
        return _detail(sv.save_doc(doc, body(request)), docs=sv.doc_list())
    if doc.status != 'DRAFT':
        raise ValidationError('넘긴 문서는 지울 수 없습니다.')
    require_admin_confirm(request)
    doc.delete()
    return JsonResponse({'docs': sv.doc_list()})


@api('POST')
def add_unit(request, doc_id):
    doc = SetupDoc.objects.get(id=doc_id)
    data = body(request)
    if doc.status != 'DRAFT':
        raise ValidationError('작성 중인 문서에만 장비 줄을 더할 수 있습니다.')
    require_admin_confirm(request)
    u = sv.add_unit(doc, data)
    return _detail(doc, selected=u.id)


@api('POST')
def hand_over(request, doc_id):
    doc = sv.hand_over(SetupDoc.objects.get(id=doc_id), user=request.user)
    return _detail(doc, docs=sv.doc_list())


@api('GET')
def excel(request, doc_id):
    doc = SetupDoc.objects.get(id=doc_id)
    from urllib.parse import quote
    resp = HttpResponse(xl.build(doc), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f"attachment; filename*=UTF-8''{quote(xl.filename(doc))}"
    return resp


@api('GET')
def rack(request, doc_id):
    return JsonResponse({'rack': sv.rack_view(SetupDoc.objects.get(id=doc_id))})


@api('PUT', 'DELETE')
def unit_detail(request, unit_id):
    unit = SetupUnit.objects.select_related('doc').get(id=unit_id)
    doc = unit.doc
    if request.method == 'PUT':
        sv.save_unit(unit, body(request), user=request.user)
    else:
        if doc.status != 'DRAFT':
            raise ValidationError('작성 중인 문서에서만 장비 줄을 지울 수 있습니다.')
        require_admin_confirm(request)
        sv.delete_unit(unit)
    doc.refresh_from_db()
    return _detail(doc)


@api('POST')
def unit_sn(request, unit_id):
    unit = SetupUnit.objects.select_related('doc').get(id=unit_id)
    sv.fill_sn(unit, body(request).get('serial_number'))
    unit.doc.refresh_from_db()
    return _detail(unit.doc, docs=sv.doc_list())


@api('POST')
def move_guest(request, guest_id):
    g = SetupGuest.objects.select_related('unit__doc').get(id=guest_id)
    sv.move_guest(g, body(request)['unit'])
    return _detail(g.unit.doc)


@api('POST')
def refill_vms(request, doc_id):
    doc = SetupDoc.objects.get(id=doc_id)
    n = sv.refill_vms(doc)
    doc.refresh_from_db()
    return _detail(doc, added=n)
