"""그림 점검 (2026-12-23): 랙에 실장된 장비를 모델별로 묶어 앞면 그림(Visio 스텐실)이 있는지 보여 준다

어떤 스텐실을 더 구해야 하는지 보려는 것. 그림은 화면과 같은 규칙(rack_faces.match)으로 찾는다.
  상태: missing 그림 없음 / nofile 목록에는 있는데 파일이 없음 / nomodel 모델명이 비어 있음 /
        generic 같은 제조사 기본 베젤로 대신함 / similar 비슷한 모델 그림으로 대신함 / ok 모델에 맞는 그림
  대상: 유지보수(사이트 현황) · 사내 입고 · 사내 전산 랙 장비, 심의 랙 실장도 장비
  뺀 것: KVM(늘 KVM 그림), 심의 디스크 선반(그림 없이 무늬), 랙에 없는 장비
"""
from collections import Counter

from . import rack_faces

SOURCES = (('site', '유지보수'), ('intake', '사내 입고'), ('corp', '사내 전산'), ('review', '심의'))
STATUS_ORDER = ('missing', 'nofile', 'nomodel', 'generic', 'similar', 'ok')
TYPE_LABEL = {'server': '서버', 'storage': '스토리지', 'switch': '스위치', 'etc': '기타'}
MAX_PLACES = 30   # 모델·메뉴마다


def _site():
    from .models import ServerAsset
    qs = ServerAsset.objects.filter(rack__isnull=False, start_u__isnull=False).select_related('rack__building__campus')
    for s in qs:
        specs = s.specs if isinstance(s.specs, dict) else {}
        b = s.rack.building
        yield (s.model_name, specs.get('maker') or '', s.size_u, specs.get('asset_type') or 'server',
               f'{b.campus.name} › {b.name} › {s.rack.name}', s.hostname)


def _intake():
    from intake.models import IntakeServer
    for s in IntakeServer.objects.filter(rack__isnull=False).select_related('rack'):
        yield s.model_name, s.maker, s.size_u, s.asset_type or 'server', s.rack.name, s.hostname


def _corp():
    from corpit.models import CorpAsset
    for a in CorpAsset.objects.filter(rack__isnull=False, start_u__isnull=False).select_related('rack__location'):
        yield a.model_name, a.maker, a.size_u, 'server', f'{a.rack.location.name} › {a.rack.name}', a.hostname or a.mgmt_no


def _review(errors):
    from reviews import rack
    from reviews.models import ReviewCase
    from reviews.services import case_items, diagram_data
    for case in ReviewCase.objects.prefetch_related('spec_items'):
        try:
            lay = rack.layout(case_items(case), diagram_data(case, 'rack'))
        except Exception:   # 값이 덜 채워진 심의건 하나 때문에 점검 전체가 멈추지 않게
            errors.append(case.title)
            continue
        for d in lay['devices']:
            if d['u'] is None or d['kind'] == 'shelf':
                continue
            yield (d['model'], d['maker'], d['size'], rack_faces.RACK_KIND_TYPE.get(d['kind'], 'etc'),
                   f"{case.title} › 랙 {d['rack']}", d['host'])


def _face(model, maker, size_u, asset_type):
    """→ (상태, 그림 dict 또는 None)"""
    if not model:
        return 'nomodel', None
    e = None if asset_type == 'etc' else rack_faces.match(model, maker, size_u, asset_type)
    if not e:
        return 'missing', None
    if not rack_faces.image_path(e['file']):
        return 'nofile', rack_faces.public(e)
    return ('generic' if e.get('generic') else 'similar' if e.get('similar') else 'ok'), rack_faces.public(e)


def check():
    errors, rows, cache = [], {}, {}
    readers = {'site': _site, 'intake': _intake, 'corp': _corp, 'review': lambda: _review(errors)}
    for src, _ in SOURCES:
        for model, maker, size, typ, where, host in readers[src]():
            if typ == 'kvm':
                continue
            model, maker, size = ' '.join((model or '').split()), (maker or '').strip(), size or 1
            ask = (model.upper(), maker.upper(), size, typ)
            if ask not in cache:
                cache[ask] = _face(model, maker, size, typ)
            status, face = cache[ask]
            r = rows.setdefault((model.upper(), size, typ, status, (face or {}).get('file')), {
                'names': Counter(), 'makers': Counter(), 'size': size, 'type': typ, 'type_label': TYPE_LABEL.get(typ, typ),
                'status': status, 'face': face, 'count': 0, 'by': {k: 0 for k, _ in SOURCES}, 'places': []})
            r['names'][model] += 1
            if maker:
                r['makers'][maker] += 1
            r['count'] += 1
            r['by'][src] += 1
            if r['by'][src] <= MAX_PLACES:
                r['places'].append({'source': src, 'where': where, 'host': host or ''})
    out = []
    for r in rows.values():
        r['model'] = r.pop('names').most_common(1)[0][0]
        r['maker'] = ', '.join(m for m, _ in r.pop('makers').most_common(3))
        out.append(r)
    out.sort(key=lambda r: (STATUS_ORDER.index(r['status']), -r['count'], r['model'].upper()))
    return {'enabled': bool(rack_faces.faces()), 'rows': out, 'sources': [{'key': k, 'label': v} for k, v in SOURCES],
            'skipped_cases': errors}
