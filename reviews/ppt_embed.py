"""PPT 안에 ITAM 구매 사양을 숨겨 넣고 다시 읽기 (2026-12-09)

PPT 표에는 일부러 빼는 값이 있다 (HW 자원 현황 사양의 NIC, 비용 표의 NIC·HBA 줄).
그 PPT를 다음 심의 때 다시 올리면 NIC·HBA가 모두 빠졌다 (랙 실장도 LAN 수·HW 구성도 망 선·PCIe 슬롯 검사가 틀어짐).

  - 쓰기: PPT를 만들 때 구매 사양 줄 전체를 JSON으로 PPT 파일 안 'Custom XML' 부분에 넣는다
          (/customXml/itemN.xml, 루트 <itam:spec xmlns:itam="urn:mirero:itam:spec" v="1">). 슬라이드에는 보이지 않는다.
          Custom XML 부분은 PowerPoint에서 열어 고치고 저장해도 그대로 남는 표준 자리다.
  - 읽기: PPT를 올리면 표로 읽은 서버 줄에 비어 있는 NIC·HBA를 같은 장비명의 숨긴 값으로 채운다 (ppt_read).
          표가 기준이고, 숨긴 값은 표에 없는 칸만 채운다 (PPT에서 장비를 고쳤으면 표 쪽이 맞음).
"""
import io
import json
import re
import zipfile
from xml.sax.saxutils import escape

NS = 'urn:mirero:itam:spec'
VERSION = 1
CUSTOM_XML_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml'
ITEM_FIELDS = ('block', 'kind', 'name', 'usage', 'maker', 'model', 'qty', 'origin', 'note', 'data')


def payload(case_title, items, product='', line='', **extra):
    """넣을 값: 심의건 정보 + 구매 사양 줄

    extra (2026-12-11, 수정본 올리기): case_id·version(어느 심의건의 몇 버전인지), res(리소스 산정 편집값).
    줄마다 DB id도 넣는다 → 수정본을 올리면 만든 뒤 ITAM에서 바뀐 값(충돌)을 줄 단위로 찾는다"""
    out = {'v': VERSION, 'title': case_title or '', 'product': product or '', 'line': line or '',
           'items': [{k: it.get(k) for k in ITEM_FIELDS} | ({'id': it['id']} if it.get('id') else {}) for it in items]}
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


def _is_ours(blob):
    head = blob[:400].decode('utf-8', 'ignore')
    return NS in head and 'itam:spec' in head


def write(path, data):
    """path의 PPT에 data를 넣어 다시 저장 (이미 넣은 것이 있으면 바꿈)"""
    from pptx import Presentation
    from pptx.opc.package import Part
    from pptx.opc.packuri import PackURI
    prs = Presentation(str(path))
    pp = prs.part
    for rid, rel in list(pp.rels.items()):
        if rel.reltype == CUSTOM_XML_REL and not rel.is_external and _is_ours(rel.target_part.blob):
            pp.drop_rel(rid)
            if rid in pp.rels:   # 다른 곳에서도 참조하면 drop_rel이 남겨 둠 → 직접 뗌
                pp.rels.pop(rid)
    used = {str(p.partname) for p in prs.part.package.iter_parts()}
    n = 1
    while f'/customXml/item{n}.xml' in used:
        n += 1
    body = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           f'<itam:spec xmlns:itam="{NS}" v="{VERSION}">{escape(body)}</itam:spec>').encode('utf-8')
    part = Part(PackURI(f'/customXml/item{n}.xml'), 'application/xml', pp.package, xml)
    pp.relate_to(part, CUSTOM_XML_REL)
    prs.save(str(path))


def read(data):
    """PPT 바이트에서 숨긴 값 dict 또는 None"""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return None
    for name in z.namelist():
        if not re.fullmatch(r'customXml/[^/]+\.xml', name):
            continue
        blob = z.read(name)
        if not _is_ours(blob):
            continue
        m = re.search(rb'<itam:spec[^>]*>(.*)</itam:spec>', blob, re.S)
        if not m:
            continue
        from xml.sax.saxutils import unescape
        try:
            out = json.loads(unescape(m.group(1).decode('utf-8')))
        except ValueError:
            return None
        return out if isinstance(out, dict) and isinstance(out.get('items'), list) else None
    return None


def _key(s):
    return re.sub(r'[\s_\-]', '', str(s or '')).upper()


def fill_parts(items, data):
    """표로 읽은 서버 줄의 빈 NIC·HBA를 숨긴 값으로 채움. 채운 서버 줄 수를 돌려줌
    장비명이 같은 줄을 찾고, 숨긴 줄이 여러 대(qty 2 이상, 이름 'DB-A/S' 등)면 '/'로 나눈 이름으로도 찾음"""
    by = {}
    for it in (data or {}).get('items') or []:
        if not isinstance(it, dict) or it.get('block') != 'server':
            continue
        d = it.get('data') if isinstance(it.get('data'), dict) else {}
        names = [it.get('name')] + str(it.get('name') or '').split('/')
        for n in names:
            if _key(n):
                by.setdefault(_key(n), d)
    n = 0
    for it in items:
        if it.get('block') != 'server':
            continue
        src = by.get(_key(it.get('name')))
        if not src:
            continue
        d = it.setdefault('data', {})
        done = False
        for k in ('nics', 'hbas'):
            parts = [p for p in src.get(k) or [] if isinstance(p, dict) and p.get('model')]
            if parts and not d.get(k):
                d[k] = [{'model': p.get('model'), 'qty': p.get('qty') or ''} for p in parts]
                done = True
        n += done
    return n


def add_existing(items, data, hw_hosts):
    """기존 장비(구매 안 함, 비용 표에 없음)를 숨긴 값으로 살림: 표에서 읽은 기존 줄은 숨긴 줄로 바꾸고,
    표에서 못 읽은 것은 HW 자원 현황 표에 그 장비명이 아직 있을 때만 더함 (표에서 지운 장비는 되살리지 않음). 고친 줄 수"""
    hidden = [it for it in (data or {}).get('items') or []
              if isinstance(it, dict) and it.get('origin') == 'existing' and it.get('block') in ('server', 'storage', 'etc', 'nw')]
    from .spec import default_name

    def name_of(it):   # 이름을 비워 둔 스위치·Rack 등은 PPT에 자동 이름('1G L2 스위치')으로 적힌다 (2026-12-28)
        return it.get('name') or (default_name(it)[0].strip('_') if it.get('block') in ('etc', 'nw') else '')
    by = {_key(name_of(it)): it for it in hidden if _key(name_of(it))}
    n = 0
    # 표(HW 자원 현황)에서 읽은 기존 장비 줄은 사양이 거의 없음(서버도 스토리지로 읽힘) → 같은 장비명의 숨긴 줄로 바꿈
    for i, it in enumerate(items):
        h = by.get(_key(it.get('name')))
        if h is not None and it.get('origin') == 'existing':
            items[i] = {f: h.get(f) for f in ITEM_FIELDS} | {'data': dict(h.get('data') or {}), 'origin': 'existing'}
            n += 1
    have = {_key(it.get('name')) for it in items}
    for it in hidden:
        names = [name_of(it)] + str(it.get('name') or '').split('/')
        k = _key(name_of(it))
        if not k or k in have or not any(_key(x) in hw_hosts for x in names if _key(x)):
            continue
        items.append({f: it.get(f) for f in ITEM_FIELDS} | {'data': dict(it.get('data') or {})})
        have.add(k)
        n += 1
    return n
