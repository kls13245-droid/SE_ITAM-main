"""후면 포트 API (2026-12-15 박동인) — 사이트 현황·사내 입고 공통

GET /api/rear/<scope>/<id>/   장비 후면(구성·포트·연결) + 같은 랙 장비 포트 + 부품 목록
PUT /api/rear/<scope>/<id>/   {layout?, links?} 구성·연결 저장 (같은 랙 상대 쪽도 같이)
scope = site (사이트 현황 랙 장비) | intake (사내 입고 장비)
"""
from django.http import JsonResponse

from . import rear
from .views import api, body


@api('GET', 'PUT')
def device_rear(request, scope, dev_id):
    dev = rear.load(scope, dev_id)
    if request.method == 'GET':
        return JsonResponse(rear.response(dev))
    return JsonResponse(rear.save(dev, body(request)))
