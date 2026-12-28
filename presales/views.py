"""가SPEC API (설계 › 가SPEC, 2026-12-28)

GET            /api/presales/meta/                    고르기 목록 (사이트·라인·제품·CPU·서버 모델·표준사양서·심의건)
GET/POST       /api/presales/                         가SPEC 목록 / 만들기 {title, line_code, site, building, product, kind, standard|copy_from|from_case}
GET/PUT/DELETE /api/presales/<id>/                    자세히(가견적·capa 포함) / 고치기 / 지우기(넘기기 전만)
POST           /api/presales/<id>/estimate/           저장 없이 다시 계산 {lines, price_basis, contingency, site, building}
POST           /api/presales/<id>/confirm/            가견적 확정 (사본 저장) · DELETE = 확정 풀기
POST           /api/presales/<id>/hand-over/          H/W Spec 산정으로 넘기기 {pjts[], title}
GET            /api/presales/<id>/excel/              가견적 산출서 엑셀
GET/POST       /api/presales/standards/               표준사양서 목록 / 만들기 {product, name, from_case|from_prespec|from_std|lines}
GET/PUT/DELETE /api/presales/standards/<id>/
GET/PUT        /api/presales/capa/                    사이트 capa 전체 / 저장 {site, building, free_u …}
"""
from urllib.parse import quote

from django.http import HttpResponse, JsonResponse

from assets.services import ValidationError
from assets.views import api, body, require_admin_confirm

from . import capa as cp
from . import excel as xl
from . import pricing
from . import services as sv
from .models import PreSpec, StandardSpec


@api('GET')
def meta(request):
    return JsonResponse(sv.meta())


@api('GET', 'POST')
def prespecs(request):
    if request.method == 'POST':
        p = sv.create_ps(body(request), user=request.user)
        return JsonResponse({'prespec': sv.ps_detail(p), 'items': sv.ps_list()}, status=201)
    return JsonResponse({'items': sv.ps_list()})


@api('GET', 'PUT', 'DELETE')
def prespec(request, ps_id):
    p = PreSpec.objects.select_related('standard', 'case').get(id=ps_id)
    if request.method == 'PUT':
        sv.save_ps(p, body(request))
    elif request.method == 'DELETE':
        if p.status == 'HANDED':
            raise ValidationError('H/W Spec 산정으로 넘긴 가SPEC은 지울 수 없습니다.')
        require_admin_confirm(request)
        p.delete()
        return JsonResponse({'items': sv.ps_list()})
    return JsonResponse({'prespec': sv.ps_detail(p)})


@api('POST')
def recalc(request, ps_id):
    p = PreSpec.objects.get(id=ps_id)
    d = body(request)
    lines = sv.clean_lines(d['lines']) if 'lines' in d else (p.lines or [])
    site, building = sv._site(d.get('site', p.site), d.get('building', p.building))
    basis = d.get('price_basis') or p.price_basis
    if basis not in dict(PreSpec.BASIS_CHOICES):
        raise ValidationError('단가 기준이 올바르지 않습니다.')
    cont = sv._num(d.get('contingency'))
    return JsonResponse({'estimate': pricing.estimate(lines, basis, p.contingency if cont is None else cont),
                         'capa': cp.check(lines, site, building)})


@api('POST', 'DELETE')
def confirm(request, ps_id):
    p = PreSpec.objects.get(id=ps_id)
    sv.confirm(p) if request.method == 'POST' else sv.unconfirm(p)
    return JsonResponse({'prespec': sv.ps_detail(p), 'items': sv.ps_list()})


@api('POST')
def hand_over(request, ps_id):
    p = sv.hand_over(PreSpec.objects.get(id=ps_id), body(request), user=request.user)
    return JsonResponse({'prespec': sv.ps_detail(p), 'items': sv.ps_list()})


@api('GET')
def excel(request, ps_id):
    p = PreSpec.objects.select_related('standard').get(id=ps_id)
    resp = HttpResponse(xl.build(p, sv.ps_detail(p)),
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f"attachment; filename*=UTF-8''{quote(xl.filename(p))}"
    return resp


@api('GET', 'POST')
def standards(request):
    if request.method == 'POST':
        s = sv.create_std(body(request), user=request.user)
        return JsonResponse({'standard': sv.std_dict(s, full=True), 'items': sv.std_list()}, status=201)
    return JsonResponse({'items': sv.std_list()})


@api('GET', 'PUT', 'DELETE')
def standard(request, std_id):
    s = StandardSpec.objects.get(id=std_id)
    if request.method == 'PUT':
        sv.save_std(s, body(request))
    elif request.method == 'DELETE':
        require_admin_confirm(request)
        s.delete()
        return JsonResponse({'items': sv.std_list()})
    return JsonResponse({'standard': sv.std_dict(s, full=True)})


@api('GET', 'PUT')
def capa(request):
    if request.method == 'PUT':
        row = sv.save_capa(body(request), user=request.user)
        return JsonResponse({'row': row, 'sites': cp.all_capa()})
    return JsonResponse({'sites': cp.all_capa()})
