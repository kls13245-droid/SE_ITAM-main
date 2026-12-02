"""올린 원본 PPT에 ITAMS가 만드는 부분만 바꿔 끼우기.

PPT로 만든 심의건은 다른 파트가 고친 쪽(과제 상세·추진 일정·DBMS·상면·실장도 등)을 지키기 위해
템플릿 대신 '올린 원본 PPT'를 바탕으로 내려받는다.

  1) 지금처럼 템플릿으로 새 PPT를 만든다 (make_ppt.run)
  2) 원본 PPT를 열어 ITAMS가 만드는 부분만 새 PPT의 것으로 바꾼다
       - 표 5종(추진 내용·변경 내용·HW 자원 현황·SW 자원 현황·비용 내역): 표만 바꾼다.
         같은 쪽의 제목·설명 글·다른 표는 원본 그대로.
         여러 쪽으로 나뉘는 표(HW·SW·비용)는 쪽 수를 새 PPT에 맞춘다 (모자라면 원본 마지막 쪽을 복사, 남으면 삭제).
         한 쪽짜리 표(추진 내용·변경 내용)는 원본의 첫 번째 표만 바꾸고 다른 쪽은 지우지 않는다.
       - 구성도(SW·HW): ITAMS가 실제로 다시 그린 쪽만 쪽 전체를 바꾼다.
  3) 원본에서 찾지 못한 부분은 넣지 않고 경고만 남긴다 (원본 그대로).

표는 첫 행(헤더) 모양으로 찾는다 (make_ppt.SIGNATURES). 다른 파트가 헤더 문구를 바꾸면 찾지 못할 수 있다.
"""
import io
import re
from copy import deepcopy

from pptx import Presentation
from pptx.oxml.ns import qn

from .engine import make_ppt

TABLE_KINDS = ['추진내용', '변경내용', 'HW', 'SW', '비용']
LABELS = {'추진내용': '추진 내용', '변경내용': '변경 내용', 'HW': 'HW 자원 현황', 'SW': 'SW 자원 현황',
          '비용': '비용 내역', 'SW구성도': 'SW 구성도', 'HW구성도': 'HW 구성도'}
R_NS = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
IMAGE_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/image'


# ---------------------------------------------------------------------------
# 찾기
# ---------------------------------------------------------------------------
# 원본에서 표를 찾는 기준. 엔진 기준(make_ppt.SIGNATURES)과 같되 칸 수는 '이상'으로 본다
#   (완성본 HW 자원 현황 표는 AS-IS/TO-BE 칸이 나뉘어 12칸인 경우가 있음)
ORIG_SIGNATURES = {
    '추진내용': make_ppt.SIGNATURES['추진내용'],
    '변경내용': make_ppt.SIGNATURES['변경내용'],
    'HW': lambda h: len(h) >= 10 and h[0] == '구분' and h[3].startswith('Host'),
    'SW': lambda h: len(h) >= 12 and h[0] == '구분' and h[3] == '버전',
    '비용': lambda h: len(h) >= 12 and h[1] == '항목' and h[2] == '제조사명',
}


def table_pages(prs, kind, loose=False):
    """kind 표가 있는 (슬라이드, 표 도형) 목록. 슬라이드 순서대로"""
    sig = (ORIG_SIGNATURES if loose else make_ppt.SIGNATURES)[kind]
    found = []
    for slide in prs.slides:
        shp = next((x for x in slide.shapes if x.has_table and sig(make_ppt._hdr(x.table))), None)
        if shp is not None:
            found.append((slide, shp))
    return found


def is_sw_arch(slide):
    return any(sh.shape_type == 6 and 'Private Network' in make_ppt._el_text(sh._element) for sh in slide.shapes)


def is_hw_arch(slide):
    return any(sh.has_table and make_ppt._hdr(sh.table) == ['구분', '구성'] for sh in slide.shapes)


ARCH_KINDS = {'SW구성도': is_sw_arch, 'HW구성도': is_hw_arch}
ARCH_DONE = {'SW구성도': re.compile(r'^\[완료\] SW 구성도: .*슬라이드 (\d+)'),
             'HW구성도': re.compile(r'^\[완료\] HW 구성도: TO-BE .*슬라이드 (\d+)')}


def drawn_arch_slides(log):
    """엔진 실행 기록에서 실제로 다시 그린 구성도 슬라이드 번호(1부터) {kind: {번호}}"""
    out = {k: set() for k in ARCH_DONE}
    for line in log:
        for k, pat in ARCH_DONE.items():
            m = pat.match(line)
            if m:
                out[k].add(int(m.group(1)))
    return out


# ---------------------------------------------------------------------------
# 바꾸기
# ---------------------------------------------------------------------------
def _strip_rids(el):
    """다른 파일에서 가져온 도형의 관계 참조(하이퍼링크 등)는 이 파일에서 뜻이 없으므로 뺀다"""
    for node in list(el.iter()):
        if node.tag in (qn('a:hlinkClick'), qn('a:hlinkMouseOver')):
            node.getparent().remove(node)
            continue
        for att in list(node.attrib):
            if att.startswith(R_NS):
                del node.attrib[att]


def swap_table(dst_shape, src_shape):
    """원본 표 도형(dst)을 새 표(src)로 바꾼다. 위치·도형 번호·이름은 원본, 크기·내용은 새 표"""
    old = dst_shape._element
    new = deepcopy(src_shape._element)
    _strip_rids(new)
    old_nv, new_nv = old.find(qn('p:nvGraphicFramePr')), new.find(qn('p:nvGraphicFramePr'))
    if old_nv is not None and new_nv is not None:
        new.replace(new_nv, deepcopy(old_nv))
    old_x, new_x = old.find(qn('p:xfrm')), new.find(qn('p:xfrm'))
    if old_x is not None and new_x is not None:
        o_off, n_off = old_x.find(qn('a:off')), new_x.find(qn('a:off'))
        if o_off is not None and n_off is not None:
            n_off.set('x', o_off.get('x'))
            n_off.set('y', o_off.get('y'))
    old.getparent().replace(old, new)


def copy_slide_into(dst_prs, src_slide, layout, after_index):
    """다른 파일의 슬라이드를 dst_prs의 after_index 뒤에 복사. 그림은 옮겨 담고, 옮길 수 없는 내용이 있으면 None"""
    rid_map, images = {}, []
    for rid, rel in src_slide.part.rels.items():
        if rel.reltype.endswith(('/slideLayout', '/notesSlide')):
            continue
        if rel.is_external:
            rid_map[rid] = ('ext', rel.target_ref, rel.reltype)
        elif rel.reltype == IMAGE_REL:
            images.append(rid)
            rid_map[rid] = ('img', rel.target_part.blob, None)
        else:
            return None   # 차트·OLE 등은 옮기지 않음 (원본 쪽 유지)
    new = dst_prs.slides.add_slide(layout)
    for shp in list(new.shapes):
        shp._element.getparent().remove(shp._element)
    new_rid = {}
    for rid, (kind, target, reltype) in rid_map.items():
        if kind == 'ext':
            new_rid[rid] = new.part.relate_to(target, reltype, is_external=True)
        else:
            _, new_rid[rid] = new.part.get_or_add_image_part(io.BytesIO(target))
    tree = new.shapes._spTree
    for el in src_slide.shapes._spTree:
        if el.tag.endswith(('}nvGrpSpPr', '}grpSpPr')):
            continue
        el2 = deepcopy(el)
        for node in el2.iter():
            for att in list(node.attrib):
                if att.startswith(R_NS):
                    if node.attrib[att] in new_rid:
                        node.attrib[att] = new_rid[node.attrib[att]]
                    else:
                        del node.attrib[att]
        tree.append(el2)
    # 배경을 쪽에서 따로 지정했으면 같이 복사 (그림 배경은 관계가 달라 제외)
    src_bg = src_slide._element.find(qn('p:cSld')).find(qn('p:bg'))
    if src_bg is not None and not any(a.startswith(R_NS) for n in src_bg.iter() for a in n.attrib):
        csld = new._element.find(qn('p:cSld'))
        csld.insert(0, deepcopy(src_bg))
    lst = dst_prs.slides._sldIdLst
    el = lst[-1]
    lst.remove(el)
    lst.insert(after_index + 1, el)
    return new


def _index(prs, slide):
    return list(prs.slides).index(slide)


def merge_tables(orig, gen, kind, log):
    o_pages, g_pages = table_pages(orig, kind, loose=True), table_pages(gen, kind)
    label = LABELS[kind]
    if not g_pages:
        return
    if not o_pages:
        log.append(f'[원본 유지] {label}: 올린 PPT에서 표를 찾지 못해 새로 만든 표를 넣지 않았습니다 '
                   f'(표 첫 줄 문구가 바뀌었는지 확인해 주세요)')
        return
    if kind in make_ppt.ONE_PAGE_ONLY:
        swap_table(o_pages[0][1], g_pages[0][1])
        note = f' (같은 표가 {len(o_pages)}쪽에 있어 첫 번째만 바꿈)' if len(o_pages) > 1 else ''
        log.append(f'[바꿈] {label}: 슬라이드 {_index(orig, o_pages[0][0]) + 1} 표{note}')
        return
    # 여러 쪽 표: 쪽 수를 새 PPT에 맞춤
    n_o, n_g = len(o_pages), len(g_pages)
    while len(o_pages) < n_g:
        last_slide, last_shape = o_pages[-1]
        new = make_ppt.duplicate_slide(orig, last_slide, _index(orig, last_slide))
        o_pages.append((new, next(x for x in new.shapes if x.name == last_shape.name and x.has_table)))
    for slide, _ in o_pages[n_g:]:
        make_ppt.delete_slide(orig, slide)
    o_pages = o_pages[:n_g]
    for (_, o_shp), (_, g_shp) in zip(o_pages, g_pages):
        swap_table(o_shp, g_shp)
    nos = [_index(orig, s) + 1 for s, _ in o_pages]
    note = f' (원본 {n_o}쪽 → {n_g}쪽)' if n_o != n_g else ''
    log.append(f'[바꿈] {label}: 슬라이드 {nos} 표{note}')


def merge_arch(orig, gen, kind, drawn, log):
    label, test = LABELS[kind], ARCH_KINDS[kind]
    g_slides = [s for i, s in enumerate(gen.slides, 1) if i in drawn and test(s)]
    if not g_slides:
        return
    o_slides = [s for s in orig.slides if test(s)]
    if not o_slides:
        log.append(f'[원본 유지] {label}: 올린 PPT에서 구성도 쪽을 찾지 못해 새로 그린 구성도를 넣지 않았습니다')
        return
    done = []
    for o, g in zip(o_slides, g_slides):
        new = copy_slide_into(orig, g, o.slide_layout, _index(orig, o))
        if new is None:
            log.append(f'[원본 유지] {label}: 옮길 수 없는 내용(차트 등)이 있어 슬라이드 {_index(orig, o) + 1}은 원본 그대로 둠')
            continue
        make_ppt.delete_slide(orig, o)
        done.append(_index(orig, new) + 1)
    if done:
        log.append(f'[바꿈] {label}: 슬라이드 {done} 쪽 전체')


def merge(original_path, generated_path, out_path, engine_log):
    """원본 PPT + 새로 만든 PPT → out_path. 실행 기록 줄 목록을 돌려준다"""
    orig = Presentation(str(original_path))
    gen = Presentation(str(generated_path))
    log = []
    drawn = drawn_arch_slides(engine_log)
    for kind in TABLE_KINDS:
        try:
            merge_tables(orig, gen, kind, log)
        except Exception as e:
            log.append(f'[오류] {LABELS[kind]} 바꿔 끼우기: {e!r} (원본 그대로)')
    for kind in ARCH_KINDS:   # 새 PPT 쪽 번호는 엔진 기록 그대로, 원본 쪽은 표를 바꾼 뒤 다시 찾음
        try:
            merge_arch(orig, gen, kind, drawn[kind], log)
        except Exception as e:
            log.append(f'[오류] {LABELS[kind]} 바꿔 끼우기: {e!r} (원본 그대로)')
    orig.part.rename_slide_parts([sid.rId for sid in orig.slides._sldIdLst])
    orig.save(str(out_path))
    return log
