"""사내 전산 API (2026-12-21 박정식) — 규칙은 services.py

GET  /api/corpit/                         요약: 위치·랙·팀·담당자 추천·상태별 개수
GET/POST /api/corpit/assets/              목록 (?status=STOCK,ASSIGNED &kind &team &manager &location &q) / 입고 등록
GET/PUT/DELETE /api/corpit/assets/<id>/   자세히(이력·PM) / 고치기 / 지우기(관리자 확인, 입고 한 줄뿐일 때)
POST /api/corpit/assets/<id>/events/      출고·회수·위치 이동·사용자 변경 {kind, date, location, rack, start_u, size_u, user_name, dept, purpose, party, note}
GET/POST /api/corpit/assets/<id>/pm/      PM 기록
GET  /api/corpit/pm/due/                  PM 대상 (예정일 순)
GET  /api/corpit/events/                  입출고 이력 (최근 500)
GET/POST, PUT/DELETE /api/corpit/locations/[<id>/]   위치
GET/POST, PUT/DELETE /api/corpit/racks/[<id>/]       랙 (?location= 이면 실장 장비 포함)
POST /api/corpit/import/  ·  GET /api/corpit/import/template/   엑셀 입고
GET  /api/corpit/home/                    현황: 상태별 수·PM 지남/임박·위치별 현황·H/W 경고(수집 준비 중, 빈 목록)·외주 연락처 (2026-12-29)
GET/POST, PUT/DELETE /api/corpit/vendors/[<id>/]  외주 항목별 대표 연락처 · POST vendors/<id>/move/ {dir: up|down}
POST /api/corpit/from-intake/<사내 입고 장비 id>/  납품 미진행 장비 → 재고 {location, team, manager_main, manager_sub, kind}
"""
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse

from assets.views import api, body, require_admin_confirm

from . import excel as xl
from . import services as sv
from .models import CorpAsset, CorpEvent, CorpLocation, CorpRack, CorpVendor

ASSET_REL = ('location', 'rack', 'rack__location')


def _asset(asset_id):
    return CorpAsset.objects.select_related(*ASSET_REL).get(id=asset_id)


def _asset_resp(a):
    return JsonResponse({'asset': sv.asset_dict(_asset(a.id), full=True)})


@api('GET')
def overview(request):
    counts = {k: 0 for k, _ in CorpAsset.STATUS_CHOICES}
    counts.update(dict(CorpAsset.objects.values_list('status').annotate(n=Count('id'))))
    return JsonResponse({
        'locations': [sv.location_dict(x) for x in CorpLocation.objects.all()],
        'racks': [sv.rack_dict(r) for r in CorpRack.objects.select_related('location')],
        'teams': sv.teams(), 'people': sv.people(), 'counts': counts,
        'kinds': CorpAsset.KIND_CHOICES, 'statuses': CorpAsset.STATUS_CHOICES,
        'location_kinds': CorpLocation.KIND_CHOICES, 'event_kinds': CorpEvent.KIND_CHOICES,
    })


@api('GET', 'POST')
def assets(request):
    if request.method == 'POST':
        return _asset_resp(sv.create_asset(body(request), request.user))
    qs = CorpAsset.objects.select_related(*ASSET_REL)
    g = request.GET
    if g.get('status'):
        qs = qs.filter(status__in=g['status'].split(','))
    for key, field in (('kind', 'kind'), ('team', 'team'), ('location', 'location_id')):
        if g.get(key):
            qs = qs.filter(**{field: g[key]})
    if g.get('manager'):
        qs = qs.filter(Q(manager_main=g['manager']) | Q(manager_sub=g['manager']))
    q = (g.get('q') or '').strip()
    if q:
        qs = qs.filter(Q(mgmt_no__icontains=q) | Q(serial_number__icontains=q) | Q(model_name__icontains=q)
                       | Q(hostname__icontains=q) | Q(user_name__icontains=q) | Q(manager_main__icontains=q)
                       | Q(manager_sub__icontains=q) | Q(dept__icontains=q) | Q(ip__icontains=q))
    return JsonResponse({'assets': [sv.asset_dict(a) for a in qs[:2000]]})


@api('GET', 'PUT', 'DELETE')
def asset_detail(request, asset_id):
    a = _asset(asset_id)
    if request.method == 'PUT':
        sv.update_asset(a, body(request), request.user)
    elif request.method == 'DELETE':
        require_admin_confirm(request)
        sv.delete_asset(a)
        return JsonResponse({'success': True})
    return _asset_resp(a)


@api('POST')
def events(request, asset_id):
    a = _asset(asset_id)
    sv.add_event(a, body(request), request.user)
    return _asset_resp(a)


@api('GET', 'POST')
def pms(request, asset_id):
    a = _asset(asset_id)
    if request.method == 'POST':
        sv.add_pm(a, body(request), request.user)
    return _asset_resp(a)


@api('GET')
def pm_due(request):
    qs = (CorpAsset.objects.select_related(*ASSET_REL)
          .filter(status__in=(CorpAsset.ASSIGNED, CorpAsset.INSERVICE)).exclude(pm_cycle_months=None))
    rows = [sv.asset_dict(a) for a in qs]
    rows.sort(key=lambda r: r['next_pm'] or '9999')
    return JsonResponse({'assets': rows})


@api('GET')
def event_log(request):
    qs = CorpEvent.objects.select_related('asset', 'by')[:500]
    return JsonResponse({'events': [{
        'id': e.id, 'asset': e.asset_id, 'mgmt_no': e.asset.mgmt_no, 'model_name': e.asset.model_name,
        'kind': e.kind, 'kind_label': sv.EVENT_LABEL[e.kind], 'date': e.date.isoformat(), 'from_where': e.from_where,
        'to_where': e.to_where, 'party': e.party, 'note': e.note, 'by': sv._name(e.by) if e.by else ''} for e in qs]})


@api('GET', 'POST')
def locations(request):
    if request.method == 'POST':
        sv.save_location(None, body(request))
    return JsonResponse({'locations': [sv.location_dict(x) for x in CorpLocation.objects.all()]})


@api('PUT', 'DELETE')
def location_detail(request, loc_id):
    loc = CorpLocation.objects.get(id=loc_id)
    if request.method == 'PUT':
        sv.save_location(loc, body(request))
    else:
        sv.delete_location(loc)
    return JsonResponse({'locations': [sv.location_dict(x) for x in CorpLocation.objects.all()]})


def _racks(request):
    qs = CorpRack.objects.select_related('location').prefetch_related('assets__location', 'assets__rack')
    loc = request.GET.get('location')
    if loc:
        qs = qs.filter(location_id=loc)
    return JsonResponse({'racks': [sv.rack_dict(r, with_assets=bool(loc)) for r in qs]})


@api('GET', 'POST')
def racks(request):
    if request.method == 'POST':
        sv.save_rack(None, body(request))
    return _racks(request)


@api('PUT', 'DELETE')
def rack_detail(request, rack_id):
    rack = CorpRack.objects.select_related('location').get(id=rack_id)
    if request.method == 'PUT':
        sv.save_rack(rack, body(request))
    else:
        sv.delete_rack(rack)
    return _racks(request)


@api('POST')
def import_excel(request):
    f = request.FILES.get('file')
    if not f:
        return JsonResponse({'error': '엑셀 파일을 골라 주세요.'}, status=400)
    return JsonResponse(xl.import_assets(f, request.user))


@api('GET')
def import_template(request):
    resp = HttpResponse(xl.template_bytes(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = "attachment; filename*=UTF-8''corpit_import.xlsx"
    return resp


@api('POST')
def from_intake(request, server_id):
    from intake.models import IntakeServer
    a = sv.from_intake(IntakeServer.objects.get(id=server_id), body(request), request.user)
    return _asset_resp(a)


@api('GET')
def home(request):
    return JsonResponse(sv.home_summary())


@api('GET', 'POST')
def vendors(request):
    if request.method == 'POST':
        sv.save_vendor(None, body(request), request.user)
    return JsonResponse({'vendors': sv.vendors()})


@api('PUT', 'DELETE')
def vendor_detail(request, vendor_id):
    v = CorpVendor.objects.get(id=vendor_id)
    if request.method == 'PUT':
        sv.save_vendor(v, body(request), request.user)
    else:
        v.delete()
    return JsonResponse({'vendors': sv.vendors()})


@api('POST')
def vendor_move(request, vendor_id):
    sv.move_vendor(CorpVendor.objects.get(id=vendor_id), (body(request).get('dir') or 'down'))
    return JsonResponse({'vendors': sv.vendors()})
