"""후면 포트 API (2026-12-15 박동인) — 사이트 현황·사내 입고 공통

GET /api/rear/<scope>/<id>/   장비 후면(구성·포트·연결) + 같은 랙 장비 포트 + 부품 목록
PUT /api/rear/<scope>/<id>/   {layout?, links?} 구성·연결 저장 (같은 랙 상대 쪽도 같이)
scope = site (사이트 현황 랙 장비) | intake (사내 입고 장비)
"""
from django.http import FileResponse, JsonResponse

from . import rear
from .views import api, body, error


@api('GET', 'PUT')
def device_rear(request, scope, dev_id):
    dev = rear.load(scope, dev_id)
    if request.method == 'GET':
        return JsonResponse(rear.response(dev))
    return JsonResponse(rear.save(dev, body(request)))


@api('GET', 'POST')
def rear_face(request):
    """GET: 서버 후면 사진 정보(있는지·슬롯 위치) / POST: 사진 올리기 (파일 칸 이름 photo)"""
    from . import rear_face as rf
    if request.method == 'POST':
        f = request.FILES.get('photo')
        if not f:
            return error('사진 파일을 골라 주세요.', 400)
        return JsonResponse(rf.save_photo(f))
    return JsonResponse(rf.meta())


@api('GET')
def rear_face_image(request):
    from . import rear_face as rf
    p = rf.photo_path()
    if not p:
        return error('후면 사진이 아직 없습니다.', 404)
    types = {'.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp'}
    resp = FileResponse(open(p, 'rb'), content_type=types[p.suffix])
    resp['Cache-Control'] = 'private, max-age=86400'
    return resp
