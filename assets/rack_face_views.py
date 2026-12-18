"""랙 장비 앞면 그림 API (2026-12-18 강민수) — 설명은 rack_faces.py

GET /api/rack-faces/resolve/?m=<모델>&u=<U>&t=<종류>&k=<maker> (여러 번)  → 모델별 그림
GET /api/rack-faces/img/<제조사>/<파일>                               → 그림 (로그인 필요)
"""
from django.http import FileResponse, JsonResponse

from . import rack_faces
from .views import api, error


@api('GET')
def resolve(request):
    models = request.GET.getlist('m')[:300]
    us = request.GET.getlist('u')
    types = request.GET.getlist('t')
    makers = request.GET.getlist('k')
    enabled = bool(rack_faces.faces())
    out = {}
    for i, m in enumerate(models):
        try:
            u = int(us[i]) if i < len(us) and us[i] else None
        except ValueError:
            u = None
        t = types[i] if i < len(types) else ''
        k = makers[i] if i < len(makers) else ''
        key = f'{m}|{u or ""}|{t}|{k}'
        out[key] = rack_faces.public(rack_faces.match(m, k, u, t)) if enabled else None
    return JsonResponse({'enabled': enabled, 'faces': out})


@api('GET')
def image(request, path):
    p = rack_faces.image_path(path)
    if not p:
        return error('그림을 찾을 수 없습니다.', 404)
    resp = FileResponse(open(p, 'rb'), content_type='image/webp' if p.suffix == '.webp' else None)
    resp['Cache-Control'] = 'private, max-age=86400'
    return resp
