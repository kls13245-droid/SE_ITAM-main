"""PPT 문구·도형 편집 (구성도 편집 'PPT 문구·도형' 탭, 2026-12-15)

PPT·엑셀 만들기로 나온 PPT에서 사람이 고치던 문구·도형 위치를 ITAM에서 고친다.
  - 엔진이 PPT를 만든 뒤(바탕 PPT 합치기까지 끝난 뒤) 저장한 편집값을 덮어쓴다. 자동값은 저장하지 않는다.
  - 저장 형식(ReviewDiagram kind='ppt'):
      {'slides': {'<쪽 키>': {'<도형 키>': {'text': 글, 'x': cm, 'y': cm, 'w': cm, 'h': cm}}}}
    쪽 키 = 쪽 제목 + '#같은 제목 순번', 도형 키 = 도형 이름 + '#같은 이름 순번' (쪽 안, 묶음 안 도형 포함)
    구매 사양·구성도가 바뀌어 키가 사라지면 그 편집값은 쓰지 않고 화면에 '사라짐'으로 보인다.
  - 위치·크기는 쪽에 바로 놓인 도형만 (묶음 안 도형은 글만). 표 안 글은 구매 사양에서 오므로 고치지 않는다.
  - 글을 바꾸면 줄마다 첫 글자 서식을 그대로 쓴다 (굵게·색 등 줄 안의 부분 서식은 첫 서식으로 통일).
"""
import copy

EMU_CM = 360000
MAX_TEXT = 2000
POS = ('x', 'y', 'w', 'h')
_A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'


def _slide_title(sl):
    from .ppt_merge import slide_title
    return slide_title(sl)


def _walk(shapes, top=True):
    """(도형, 쪽에 바로 놓였는지) — 묶음 안까지"""
    for sh in shapes:
        yield sh, top
        if _is_group(sh):
            yield from _walk(sh.shapes, False)


def _is_group(sh):
    from pptx.shapes.group import GroupShape
    return isinstance(sh, GroupShape)


def shape_text(sh):
    if not getattr(sh, 'has_text_frame', False) or not sh.has_text_frame:
        return None
    return '\n'.join(p.text.replace('\v', '\n') for p in sh.text_frame.paragraphs)


def _keyed(items, name_of):
    seen, out = {}, []
    for x in items:
        n = name_of(x)
        i = seen.get(n, 0)
        seen[n] = i + 1
        out.append((f'{n}#{i}', x))
    return out


def slides_of(prs):
    """[(쪽 키, 쪽 번호, 쪽)]"""
    rows = list(enumerate(prs.slides, 1))
    return [(k, no, sl) for k, (no, sl) in _keyed(rows, lambda r: _slide_title(r[1]))]


def shapes_of(slide):
    """[(도형 키, 도형, 쪽에 바로 놓였는지)]"""
    return [(k, sh, top) for k, (sh, top) in _keyed(list(_walk(slide.shapes)), lambda r: r[0].name or 'shape')]


def _cm(emu):
    return None if emu is None else round(emu / EMU_CM, 2)


def _kind(sh):
    if getattr(sh, 'has_table', False) and sh.has_table:
        return 'table'
    if _is_group(sh):
        return 'group'
    if sh.__class__.__name__ == 'Picture':
        return 'picture'
    if sh.__class__.__name__ == 'Connector':
        return 'line'
    return 'shape'


def listing(ppt_path, data=None):
    """화면용 쪽·도형 목록 (자동값 = 편집값을 얹기 전 PPT). 편집값과 사라진 키도 같이"""
    from pptx import Presentation
    prs = Presentation(str(ppt_path))
    saved = (data or {}).get('slides') or {}
    out, seen = [], set()
    for skey, no, sl in slides_of(prs):
        ed = saved.get(skey) or {}
        shapes = []
        for key, sh, top in shapes_of(sl):
            kind = _kind(sh)
            txt = shape_text(sh) if kind not in ('table', 'group') else None
            if not top and not (txt and txt.strip()):
                continue   # 묶음 안 도형은 글이 있을 때만 (위치는 묶음째로)
            if kind == 'group' and not top:
                continue
            seen.add((skey, key))
            shapes.append({'key': key, 'name': sh.name, 'kind': kind, 'top': top,
                           'text': txt, 'x': _cm(sh.left), 'y': _cm(sh.top), 'w': _cm(sh.width), 'h': _cm(sh.height),
                           'edit': ed.get(key) or {}})
        out.append({'key': skey, 'no': no, 'title': skey.rsplit('#', 1)[0], 'shapes': shapes})
    stale = [f'{s} · {k}' for s, v in saved.items() for k in v if (s, k) not in seen]
    return {'slides': out, 'w': _cm(prs.slide_width), 'h': _cm(prs.slide_height), 'stale': stale}


def _num(v):
    try:
        n = round(float(str(v).strip()), 2)
    except (TypeError, ValueError):
        return None
    return n if -200 <= n <= 200 else None


def clean_data(raw):
    """저장값 검사: 글 2000자, 위치·크기는 cm 숫자 (-200~200)"""
    if not isinstance(raw, dict):
        raise ValueError('PPT 문구·도형 편집값 형식이 잘못되었습니다.')
    out = {}
    slides = raw.get('slides') or {}
    if not isinstance(slides, dict):
        raise ValueError('PPT 문구·도형 편집값 형식이 잘못되었습니다.')
    for skey, shapes in list(slides.items())[:300]:
        if not isinstance(shapes, dict):
            continue
        row = {}
        for key, e in list(shapes.items())[:500]:
            if not isinstance(e, dict):
                continue
            v = {}
            if isinstance(e.get('text'), str):
                v['text'] = e['text'].replace('\r\n', '\n')[:MAX_TEXT]
            for f in POS:
                n = _num(e.get(f)) if e.get(f) not in (None, '') else None
                if n is not None:
                    v[f] = n
            if 'w' in v and v['w'] <= 0:
                del v['w']
            if 'h' in v and v['h'] <= 0:
                del v['h']
            if v:
                row[str(key)[:200]] = v
        if row:
            out[str(skey)[:300]] = row
    return {'slides': out} if out else {}


def edited_count(data):
    return sum(len(v) for v in ((data or {}).get('slides') or {}).values())


def set_text(tf, value):
    """글 바꾸기: 줄마다 문단 하나, 문단의 첫 글자 서식을 씀. 문단이 모자라면 마지막 문단을 본떠 더함"""
    lines = value.split('\n')
    paras = list(tf.paragraphs)
    txbody = tf._txBody
    for i, line in enumerate(lines):
        if i < len(paras):
            p = paras[i]
        else:
            el = copy.deepcopy(paras[-1]._p)
            txbody.append(el)
            p = type(paras[-1])(el, paras[-1]._parent)
        runs = list(p.runs)
        for extra in p._p.findall(_A + 'br'):   # 줄 안 줄바꿈은 문단으로 바꿈
            p._p.remove(extra)
        if runs:
            runs[0].text = line
            for r in runs[1:]:
                p._p.remove(r._r)
        elif line:
            r = p.add_run()
            r.text = line
            end = p._p.find(_A + 'endParaRPr')
            if end is not None:   # 빈 문단 끝 서식을 글 서식으로
                rpr = copy.deepcopy(end)
                rpr.tag = _A + 'rPr'
                old = r._r.find(_A + 'rPr')
                if old is not None:
                    r._r.remove(old)
                r._r.insert(0, rpr)
                p._p.remove(end)
                p._p.append(end)
        for f in p._p.findall(_A + 'fld'):   # 쪽 번호 등 필드 글도 지움 (글을 통째로 바꿨으므로)
            p._p.remove(f)
    for p in list(tf.paragraphs)[len(lines):]:
        txbody.remove(p._p)


def apply(ppt_path, data, log=None):
    """편집값을 PPT에 덮어쓰고 저장. (바꾼 도형 수, 찾지 못한 키 수)"""
    saved = (data or {}).get('slides') or {}
    if not saved:
        return 0, 0
    from pptx import Presentation
    prs = Presentation(str(ppt_path))
    done = miss = 0
    slides = {k: sl for k, _, sl in slides_of(prs)}
    for skey, eds in saved.items():
        sl = slides.get(skey)
        if sl is None:
            miss += len(eds)
            continue
        shapes = {k: (sh, top) for k, sh, top in shapes_of(sl)}
        for key, e in eds.items():
            hit = shapes.get(key)
            if hit is None:
                miss += 1
                continue
            sh, top = hit
            changed = False
            if 'text' in e and getattr(sh, 'has_text_frame', False) and sh.has_text_frame and shape_text(sh) != e['text']:
                set_text(sh.text_frame, e['text'])
                changed = True
            if top:
                for f, attr in (('x', 'left'), ('y', 'top'), ('w', 'width'), ('h', 'height')):
                    if f in e:
                        setattr(sh, attr, int(round(e[f] * EMU_CM)))
                        changed = True
            done += changed
    prs.save(str(ppt_path))
    if log is not None:
        log.append(f'[편집] PPT 문구·도형 편집값 {done}개 반영' + (f' · 쪽·도형이 바뀌어 찾지 못한 편집값 {miss}개는 쓰지 않음' if miss else ''))
    return done, miss

