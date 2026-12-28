"""후면 포트 API (2026-12-15 박동인) — 사이트 현황·사내 입고 공통

GET /api/rear/<scope>/<id>/   장비 후면(구성·포트·연결) + 같은 랙 장비 포트 + 부품 목록
PUT /api/rear/<scope>/<id>/   {layout?, links?} 구성·연결 저장 (같은 랙 상대 쪽도 같이)
scope = site (사이트 현황 랙 장비) | intake (사내 입고 장비)
"""
from django.http import FileResponse, JsonResponse

from . import rear
from .views import api, body, error


def _parts_hint(dev, data):
    """사내 입고 서버: Parts 부품 중 후면 카드로 바꿀 수 있는 NIC·HBA (2026-12-21)"""
    if dev.scope == 'intake' and dev.type == 'server':
        from . import rear_parts
        parts = [{'category': p.category, 'model': p.model, 'part_no': p.part_no, 'qty': p.qty} for p in dev.obj.parts.all()]
        data['parts_cards'] = [{'key': k, 'label': rear.CARDS[k]['label'], 'model': m, 'onboard': ob}
                               for k, ob, m in rear_parts.cards_from_parts(parts)]
    return data


@api('GET', 'PUT')
def device_rear(request, scope, dev_id):
    dev = rear.load(scope, dev_id)
    if request.method == 'GET':
        return JsonResponse(_parts_hint(dev, rear.response(dev)))
    return JsonResponse(_parts_hint(dev, rear.save(dev, body(request))))


@api('POST')
def rear_from_parts(request, dev_id):
    """사내 입고 서버 후면을 Parts의 NIC·HBA로 다시 채움 (지금 구성은 바꿈 — 화면에서 확인 후 부름)"""
    from . import rear_parts
    dev = rear.load('intake', dev_id)
    parts = [{'category': p.category, 'model': p.model, 'part_no': p.part_no, 'qty': p.qty} for p in dev.obj.parts.all()]
    cards = rear_parts.cards_from_parts(parts)
    if not cards:
        return error('이 장비의 Parts 정보에 NIC·HBA 부품이 없습니다.', 400)
    layout, left = rear_parts.plan_layout(cards)
    data = _parts_hint(dev, rear.save(dev, {'layout': layout}))
    data['result'] = {'made': len(cards) - len(left), 'left': left}
    return JsonResponse(data)


@api('GET', 'POST')
def rear_face(request):
    """GET: 서버 후면 사진 정보(있는지·슬롯 위치) / POST: 사진 올리기 (파일 칸 이름 photo)"""
    from . import rear_face as rf
    if request.method == 'POST':
        f = request.FILES.get('photo')
        if not f:
            return error('사진 파일을 골라 주세요.', 400)
        return JsonResponse(rf.save_photo(f))
    return JsonResponse(rf.meta(request.GET.get('model', '')))


@api('GET')
def rear_face_cards(request):
    """보드 카드(FlexLOM·OCP3·NDC) 실물 그림 목록 + PCIe 카드 포트 그림 (2026-12-28 강민수)"""
    from . import rear_face as rf
    return JsonResponse(rf.cards_meta())


@api('GET')
def rear_face_image(request):
    from . import rear_face as rf
    if request.GET.get('card'):      # 카드 실물 그림 (2026-12-28)
        p = rf.card_image_path(request.GET['card'])
    else:
        p = rf.model_image_path(request.GET['file']) if request.GET.get('file') else rf.photo_path()
    if not p:
        return error('후면 사진이 아직 없습니다.', 404)
    types = {'.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp'}
    resp = FileResponse(open(p, 'rb'), content_type=types[p.suffix])
    resp['Cache-Control'] = 'private, max-age=86400'
    return resp
