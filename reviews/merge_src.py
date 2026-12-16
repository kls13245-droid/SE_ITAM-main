"""PPT + 엑셀 함께 올리기 (2026-12-16 강재규 요청)

같은 심의 문서의 PPT와 엑셀은 빈 곳이 서로 다르다.
  PPT : 기준정보 형식의 CPU·메모리 표기, 비용 표의 License(DAMS 등), NW·ETC 유형 — 대신 NIC·HBA·코어·VM 수가 없음
  엑셀: NIC·HBA·GPU·코어·VM 수, 스토리지 가용률·Usable, License 수량 기준 — 대신 예전 양식 표기
하나만 올리면 다른 쪽 값을 손으로 다시 넣어야 했다. 둘을 함께 올리면 장비명(없으면 모델)으로 줄을 맞춰
PPT 줄을 바탕으로 비어 있는 칸을 엑셀 값으로 채운다. 엑셀에만 있는 줄은 뒤에 붙이고 경고로 알린다.

칸별 규칙
  서버     : PPT 값, 비어 있는 칸(NIC·HBA·GPU·코어·VM 수·SW 등)만 엑셀
  스토리지 : 디스크(가용률·Usable)는 엑셀, 나머지는 PPT
  ETC·NW   : PPT (블록·유형 포함), 빈 칸만 엑셀
  License  : PPT 줄 + PPT에 없는 엑셀 줄. 같은 제품이면 수량 기준(basis)만 엑셀에서
  기존/신규: PPT. 엑셀과 다르면 경고
"""
import copy
import re

from . import spec


def _loose(s):
    return re.sub(r'[^0-9A-Z가-힣]', '', str(s or '').upper().replace('_', ''))


def _empty(v):
    return v is None or v == '' or v == [] or v == {}


def _family(it):
    return 'netc' if it['block'] in ('etc', 'nw') else it['block']


def _lic_key(it):
    d = it.get('data') or {}
    return _loose(it.get('model')), _loose(d.get('version'))


def merge(ppt_items, xl_items):
    """→ (items, warnings)"""
    warnings = []
    xl_hw = [x for x in xl_items if x['block'] != 'license']
    used = set()

    def find(p):
        name = _loose(p.get('name'))
        fam = _family(p)
        if name:
            for i, x in enumerate(xl_hw):
                if i not in used and _family(x) == fam and _loose(x.get('name')) == name:
                    return i
        # 이름이 없거나 다르면(예: Rack 줄) 같은 종류 · 같은 모델 (서버는 이름으로만)
        if fam != 'server' and _loose(p.get('model')):
            for i, x in enumerate(xl_hw):
                if i not in used and _family(x) == fam and _loose(x.get('model')) == _loose(p.get('model')):
                    return i
        return None

    out = []
    for p in ppt_items:
        if p['block'] == 'license':
            continue
        m = copy.deepcopy(p)
        i = find(p)
        if i is None:
            out.append(m)
            continue
        used.add(i)
        x = xl_hw[i]
        pd, xd = m.setdefault('data', {}), x.get('data') or {}
        if p['block'] == 'storage' and xd.get('disks'):
            pd['disks'] = copy.deepcopy(xd['disks'])
        for k, v in xd.items():
            if _empty(pd.get(k)) and not _empty(v):
                pd[k] = copy.deepcopy(v)
        for k in ('usage', 'note', 'maker', 'model', 'name'):
            if _empty(m.get(k)) and not _empty(x.get(k)):
                m[k] = x[k]
        if spec.origin_of(p) != spec.origin_of(x):
            warnings.append(f"{p.get('name') or p.get('model')}: 기존/신규가 PPT({spec.ORIGIN_LABEL.get(spec.origin_of(p), '신규')})와 "
                            f"엑셀({spec.ORIGIN_LABEL.get(spec.origin_of(x), '신규')})이 달라 PPT 값을 썼습니다.")
        out.append(m)
    only_xl = [x for i, x in enumerate(xl_hw) if i not in used]
    if only_xl:
        warnings.append(f"엑셀에만 있는 장비 {len(only_xl)}줄을 붙였습니다: "
                        + ', '.join(x.get('name') or x.get('model') or x.get('kind') for x in only_xl[:8]))
        out += [copy.deepcopy(x) for x in only_xl]

    # License
    xl_lic = [x for x in xl_items if x['block'] == 'license']
    xl_by = {}
    for x in xl_lic:
        xl_by.setdefault(_lic_key(x), x)
        xl_by.setdefault((_lic_key(x)[0], ''), x)
    lic, seen = [], set()
    for p in ppt_items:
        if p['block'] != 'license':
            continue
        m = copy.deepcopy(p)
        x = xl_by.get(_lic_key(p)) or xl_by.get((_lic_key(p)[0], ''))
        if x is not None:
            seen.add(id(x))
            basis = (x.get('data') or {}).get('basis')
            if basis and not (m.get('data') or {}).get('basis'):
                m.setdefault('data', {})['basis'] = basis
        lic.append(m)
    extra = [x for x in xl_lic if id(x) not in seen]
    if extra:
        warnings.append('PPT에 없는 License를 엑셀에서 더했습니다: '
                        + ', '.join(' '.join(t for t in (x.get('model'), (x.get('data') or {}).get('version')) if t) for x in extra))
        lic += [copy.deepcopy(x) for x in extra]
    return out + lic, warnings
