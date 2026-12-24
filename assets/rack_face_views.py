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


@api('GET')
def check(request):
    """GET /api/rack-faces/check/ — 랙 장비 모델별 그림 유무 (그림 점검 창, 2026-12-23)"""
    from . import rack_face_check
    return JsonResponse(rack_face_check.check())


@api('GET')
def model_choices(request):
    """GET /api/models/?type=server|storage|switch|kvm — 등록된 모델명 목록 (많이 쓴 순). 모델 고르기 창에서 씀 (2026-12-18)

    대소문자·띄어쓰기만 다른 표기는 한 줄로 묶고, 가장 많이 쓴 표기를 보여 준다. face: 랙 그림이 있으면 그림 이름.
    more (2026-12-24): 아직 장비에 안 쓰인 모델 (기준정보 모델 + 랙 앞면 그림의 모델). 화면은 검색할 때만 보여 준다.
    """
    import re
    from collections import Counter, defaultdict

    from intake.models import IntakeServer
    from .models import FieldAsset, ServerAsset

    kind = (request.GET.get('type') or '').strip()
    names = Counter()
    fa = FieldAsset.objects.exclude(model_name='')
    sa = ServerAsset.objects.exclude(model_name='')
    it = IntakeServer.objects.exclude(model_name='')
    if kind in ('server', 'storage'):
        fa = fa.filter(hw_type=kind)
    elif kind:
        fa = fa.none()  # H/W 현황에는 서버·스토리지만 있음
    if kind:
        it = it.filter(asset_type=kind)
    names.update(m.strip() for m in fa.values_list('model_name', flat=True))
    names.update(m.strip() for m in it.values_list('model_name', flat=True))
    for m, specs in sa.values_list('model_name', 'specs'):
        t = (specs or {}).get('asset_type') or 'server'
        if not kind or t == kind:
            names[m.strip()] += 1
    groups = defaultdict(Counter)
    for n, c in names.items():
        if n:
            groups[re.sub(r'\s+', ' ', n).upper()][n] += c
    use_faces = bool(rack_faces.faces())
    out = []
    for spellings in groups.values():
        name, _ = spellings.most_common(1)[0]
        face = rack_faces.match(name, '', None, kind) if use_faces else None
        out.append({'name': name, 'count': sum(spellings.values()), 'face': face['name'] if face else ''})
    out.sort(key=lambda x: (-x['count'], x['name'].upper()))

    # (2026-12-24 강민수) 아직 안 쓰는 모델은 검색할 때만: 기준정보 서버 모델·스위치 모델 + 랙 앞면 그림(스텐실)의 모델
    key = lambda n: re.sub(r'\s+', ' ', rack_faces.std_gen((n or '').upper())).strip()
    used = {key(m['name']) for m in out}
    more, seen = [], set(used)

    def add(name, vendor, face, src):
        k = key(name)
        if name and k not in seen:
            seen.add(k)
            more.append({'name': name.strip(), 'vendor': vendor or '', 'face': face or '', 'source': src})

    from catalog.models import ModelSpecLink, ServerSlotSpec
    if kind in ('', 'server'):
        for m, maker in ServerSlotSpec.objects.values_list('model', 'maker'):
            f = rack_faces.match(m, maker, None, 'server') if use_faces else None
            add(m, maker, f['name'] if f and not f.get('generic') else '', '기준정보')
    if kind in ('', 'switch', 'kvm'):
        grp = {'switch': '스위치', 'kvm': 'KVM'}.get(kind)
        qs = ModelSpecLink.objects.all() if not grp else ModelSpecLink.objects.filter(group__icontains=grp)
        for m, maker in qs.values_list('model', 'maker').distinct():
            add(m, maker, '', '기준정보')
    if use_faces and kind != 'kvm':
        for c in rack_faces.catalog_models(kind):
            add(c['name'], c['vendor'], c['face'], '그림')
    more.sort(key=lambda x: x['name'].upper())
    return JsonResponse({'models': out, 'more': more})


@api('GET')
def model_size(request):
    """GET /api/model-size/?model= — 모델명으로 정해지는 높이(U). 모르면 size_u: null (2026-12-24 강민수)"""
    from .services import known_size_u
    return JsonResponse({'size_u': known_size_u(request.GET.get('model'))})
