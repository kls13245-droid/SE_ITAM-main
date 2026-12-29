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
GET/PUT        /api/presales/capa/                    랙·전력 확인 전체 / 저장 {site, building, free_u …}
GET/POST       /api/presales/equip-capa/              설비 capa 목록 / 만들기 {title, line_code, site, building, product, rows[], copy_from}
GET/PUT/DELETE /api/presales/equip-capa/<id>/         설비 capa 자세히 / 고치기 / 지우기(관리자 확인)
"""
from urllib.parse import quote

from django.http import HttpResponse, JsonResponse

from assets.services import ValidationError
from assets.views import api, body, require_admin_confirm

from . import capa as cp
from . import excel as xl
from . import pricing
from . import services as sv
from . import sizing as sz
from .models import EquipCapa, PreSpec, StandardSpec


@api('GET')
def calibration(request):
    return JsonResponse(sv.calibration())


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
    eq = p.equip_capa
    if 'equip_capa' in d:
        eq = EquipCapa.objects.get(id=int(d['equip_capa'])) if d['equip_capa'] else None
    margin = sv._num(d.get('margin'))
    est = pricing.estimate(lines, basis, p.contingency if cont is None else cont)
    return JsonResponse({'estimate': est, **sv.cal_block(est, p.id),
                         'capa': cp.check(lines, site, building),
                         'sizing': sz.suggest(lines, eq.rows if eq else [], p.margin if margin is None else margin)})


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


@api('GET', 'POST')
def equip_capas(request):
    if request.method == 'POST':
        e = sv.create_eq(body(request), user=request.user)
        return JsonResponse({'equip_capa': sv.eq_dict(e, full=True), 'items': sv.eq_list()}, status=201)
    return JsonResponse({'items': sv.eq_list()})


@api('GET', 'PUT', 'DELETE')
def equip_capa(request, eq_id):
    e = EquipCapa.objects.get(id=eq_id)
    if request.method == 'PUT':
        sv.save_eq(e, body(request), user=request.user)
    elif request.method == 'DELETE':
        require_admin_confirm(request)
        e.delete()
        return JsonResponse({'items': sv.eq_list()})
    return JsonResponse({'equip_capa': sv.eq_dict(e, full=True)})
