"""올린 원본 PPT에 ITAMS가 만드는 부분만 바꿔 끼우기.

PPT로 만든 심의건은 다른 파트가 고친 쪽(과제 상세·추진 일정·DBMS·상면·실장도 등. DBMS는 구성도 편집 DBMS 탭을 저장한 심의건만 바꿈)을 지키기 위해
템플릿 대신 '올린 원본 PPT'를 바탕으로 내려받는다.

  1) 지금처럼 템플릿으로 새 PPT를 만든다 (make_ppt.run)
  2) 원본 PPT를 열어 ITAMS가 만드는 부분만 새 PPT의 것으로 바꾼다
       - 표 5종(추진 내용·변경 내용·HW 자원 현황·SW 자원 현황·비용 내역): 표만 바꾼다.
         같은 쪽의 제목·설명 글·다른 표는 원본 그대로.
         여러 쪽으로 나뉘는 표(HW·SW·비용)는 쪽 수를 새 PPT에 맞춘다 (모자라면 원본 마지막 쪽을 복사, 남으면 삭제).
         한 쪽짜리 표(추진 내용·변경 내용)는 원본의 첫 번째 표만 바꾸고 다른 쪽은 지우지 않는다.
       - 구성도(SW·HW): ITAMS가 실제로 다시 그린 쪽만 쪽 전체를 바꾼다.
       - 랙 실장도(2026-12-08): '실장도' 글이 있는 쪽을 바꾸고, 없으면 맨 뒤에 넣는다 (구성도 편집 기능).
       - LAN/IP 필요 사항(2026-12-08): 'LAN/IP 필요' 제목 쪽을 바꾸고, 없으면 맨 뒤에 넣는다.
       - DBMS 구성(2026-12-15): n번째 DBMS 쪽을 바꾸고, 없으면 '과제 개요' 쪽 뒤에 넣는다 (구성도 편집 DBMS 탭).
       - 수량 산정 근거(2026-12-08): 그 글이 있는 쪽을 바꾸고, 없으면 마지막 '자원 현황' 쪽 뒤에 넣는다.
  3) 원본에서 찾지 못한 부분은 넣지 않고 경고만 남긴다 (원본 그대로).
  4) (2026-12-09) 미리 보기에서 뺀 쪽(원본 슬라이드 id)은 맨 먼저 지우고, 원본에 남는 쪽 제목의 업무명도
     새 업무명으로 바꾼다 (다른 심의 PPT를 바탕으로 쓰면 이전 업무명·제품 쪽이 남던 것)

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
    """SW 구성도 쪽: 'Private Network' 그룹이 있거나, 제목에 'SW Configuration'이 있는 쪽 (템플릿마다 그림 구성이 달라서, 2026-12-08)"""
    return any((sh.shape_type == 6 and ('Private Network' in make_ppt._el_text(sh._element)
                                        or sh.name in (make_ppt.SW_GROUP_ASIS, make_ppt.SW_GROUP_TOBE)))
               or (sh.has_text_frame and 'SW Configuration' in sh.text_frame.text) for sh in slide.shapes)


def is_hw_arch(slide):
    return any(sh.has_table and make_ppt._hdr(sh.table) == ['구분', '구성'] for sh in slide.shapes)


ARCH_KINDS = {'SW구성도': is_sw_arch, 'HW구성도': is_hw_arch}
ARCH_DONE = {'SW구성도': re.compile(r'^\[완료\] SW 구성도: .*슬라이드 (\d+(?:, \d+)*)'),
             'HW구성도': re.compile(r'^\[완료\] HW 구성도: TO-BE .*슬라이드 (\d+(?:, \d+)*)')}


def drawn_arch_slides(log):
    """엔진 실행 기록에서 실제로 다시 그린 구성도 슬라이드 번호(1부터) {kind: {번호}}"""
    out = {k: set() for k in ARCH_DONE}
    for line in log:
        for k, pat in ARCH_DONE.items():
            m = pat.match(line)
            if m:   # 'AS-IS·TO-BE 쪽 나눔'이면 쪽 번호가 둘 (2026-12-09)
                out[k].update(int(x) for x in m.group(1).split(', '))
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


def swap_table(dst_shape, src_shape, keep_x=True):
    """원본 표 도형(dst)을 새 표(src)로 바꾼다. 위치·도형 번호·이름은 원본, 크기·내용은 새 표

    keep_x=False: 가로 위치는 새 표 것 (슬라이드 가운데에 놓은 표, make_ppt.TABLE_CENTER)
    """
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
            if keep_x:
                n_off.set('x', o_off.get('x'))
            n_off.set('y', o_off.get('y'))
    old.getparent().replace(old, new)
    return new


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
    if kind in make_ppt.ONE_PAGE_ONLY and len(g_pages) > 1:
        # 과제 여러 개를 묶은 심의의 추진 내용: 과제마다 한 쪽. 원본의 같은 표 쪽에 앞에서부터 차례로 바꿔 끼우고
        #   원본 쪽이 모자라면 마지막 쪽을 복사해 바로 뒤에 넣는다 (과제 상세 글은 복사한 쪽에서 고쳐 쓰면 됨)
        n_o = len(o_pages)
        while len(o_pages) < len(g_pages):
            last_slide, last_shape = o_pages[-1]
            new = make_ppt.duplicate_slide(orig, last_slide, _index(orig, last_slide))
            o_pages.append((new, next(x for x in new.shapes if x.name == last_shape.name and x.has_table)))
        for (_, o_shp), (_, g_shp) in zip(o_pages, g_pages):
            swap_table(o_shp, g_shp)
        nos = [_index(orig, s) + 1 for s, _ in o_pages[:len(g_pages)]]
        note = f' (원본 {n_o}쪽 → 과제 {len(g_pages)}쪽, 늘어난 쪽은 마지막 쪽을 복사함)' if n_o < len(g_pages) else ''
        log.append(f'[바꿈] {label}: 과제별 슬라이드 {nos} 표{note}')
        return
    if kind in make_ppt.ONE_PAGE_ONLY:
        swap_table(o_pages[0][1], g_pages[0][1])
        note = f' (같은 표가 {len(o_pages)}쪽에 있어 첫 번째만 바꿈)' if len(o_pages) > 1 else ''
        log.append(f'[바꿈] {label}: 슬라이드 {_index(orig, o_pages[0][0]) + 1} 표{note}')
        return
    # 여러 쪽 표: 쪽 수를 새 PPT에 맞춤
    keep = cost_values(o_pages) if kind == '비용' else None   # 쪽을 늘리거나 지우기 전에 원본 값을 읽어 둠
    n_o, n_g = len(o_pages), len(g_pages)
    while len(o_pages) < n_g:
        last_slide, last_shape = o_pages[-1]
        new = make_ppt.duplicate_slide(orig, last_slide, _index(orig, last_slide))
        o_pages.append((new, next(x for x in new.shapes if x.name == last_shape.name and x.has_table)))
    for slide, _ in o_pages[n_g:]:
        make_ppt.delete_slide(orig, slide)
    o_pages = o_pages[:n_g]
    new_frames = []
    for (_, o_shp), (_, g_shp) in zip(o_pages, g_pages):
        new_frames.append((swap_table(o_shp, g_shp, keep_x=kind not in make_ppt.TABLE_CENTER),
                           make_ppt.header_row_count(g_shp.table)))
    nos = [_index(orig, s) + 1 for s, _ in o_pages]
    note = f' (원본 {n_o}쪽 → {n_g}쪽)' if n_o != n_g else ''
    log.append(f'[바꿈] {label}: 슬라이드 {nos} 표{note}')
    if keep is not None:
        log.extend(restore_cost_values(keep, new_frames))


# ---------------------------------------------------------------------------
# 비용 표: ITAMS가 채우지 않는 칸(단가·금액·CIS CODE·장비 표준 여부·예가확인 방식·내역)은 원본 값을 살린다
#   줄 찾기: (구분, 항목, 제품명)이 같은 줄 → 없으면 같은 항목 안에서 같은 순서의 줄
#   수량이 바뀐 줄은 금액 = 단가 × 수량으로 다시 계산하고, 원본에 금액이 있던 소계·합계도 다시 더한다
#   채택 견적이 바뀌어 새 금액이 원본과 다른 줄이 있어도 소계·합계를 다시 더한다 (2026-12-22, 품목만 바뀌고 소계는 옛 금액이던 것)
# ---------------------------------------------------------------------------
COL_PRICE, COL_AMOUNT = 6, 7
KEEP_COLS = (6, 7, 8, 9, 10, 11)        # 항목 줄: 새 표에서 비어 있으면 원본 값
KEEP_COLS_LABEL = (7, 8, 9, 10, 11)     # 소계·합계 줄 (0~6칸은 제목으로 합쳐져 있음)


def _key(s):
    return re.sub(r'[\s_\-]', '', s or '').upper()


def _prod_key(s):
    """제품명 비교용: 괄호 설명은 빼고 (RedHatLinux_구독 (5년) = RedHatLinux 구독)"""
    return _key(re.sub(r'\([^)]*\)', '', s or ''))


EMPTY_MARKS = {'', '확인필요'}   # ITAMS가 값을 모를 때 쓰는 글자는 비어 있는 것으로 봄


TAIL_LABELS = {_key(t) for t in make_ppt.COST_TAIL_ROWS}


def _tc_text(tc):
    return '\n'.join(''.join(t.text or '' for t in p.iter(qn('a:t'))) for p in tc.iter(qn('a:p'))).strip()


def _rows(frame_el, header_rows):
    tbl = frame_el.find('.//' + qn('a:tbl'))
    return [tr.findall(qn('a:tc')) for tr in tbl.findall(qn('a:tr'))[header_rows:]]


def _label(cells):
    """소계·합계 등 제목 줄이면 정규화한 제목, 아니면 None"""
    first = _key(cells[0]) if cells else ''
    if first and ('소계' in first or first in TAIL_LABELS or first == '합계'):
        return first
    return None


def _index_rows(texts):
    """[칸 글자 목록] → [(정확한 키, 순서 키, 제목 or None, 칸)] (세로 병합으로 빈 구분·항목 칸은 위 값을 이어 씀)"""
    out, cat, eq, pos, seen = [], '', '', 0, {}
    for cells in texts:
        cells = list(cells) + [''] * (12 - len(cells))
        label = _label(cells)
        if label:
            out.append((('ROW', label), None, label, cells))
            continue
        if cells[0]:
            cat = _key(cells[0])
        if cells[1]:
            if _key(cells[1]) != eq:
                pos = 0
            eq = _key(cells[1])
        prod = _prod_key(cells[3])
        k, k2 = (cat, eq, prod), ('P', cat, prod)
        seen[k] = seen.get(k, 0) + 1
        seen[k2] = seen.get(k2, 0) + 1
        out.append((k + (seen[k],), [k2 + (seen[k2],), (cat, eq, pos)], None, cells))
        pos += 1
    return out


def cost_values(o_pages):
    texts = []
    for _, shp in o_pages:
        for tcs in _rows(shp._element, make_ppt.header_row_count(shp.table)):
            texts.append([_tc_text(tc) for tc in tcs])
    return _index_rows(texts)


def _money(s):
    t = re.sub(r'[\s,₩\\원]', '', s or '')
    try:
        return float(t) if t else None
    except ValueError:
        return None


def _fmt_money(v, like):
    prefix = '₩' if '₩' in like else ('\\' if like.strip().startswith('\\') else '')
    return f'{prefix}{v:,.0f}'


def _set(tc, text):
    make_ppt._set_tc_text(tc, text, make_ppt._style_of(tc))


def restore_cost_values(old_rows, new_frames):
    exact = {k: cells for k, _, _, cells in old_rows}
    # 장비명(항목)이 바뀐 줄은 (구분, 제품명), 그래도 없으면 같은 항목 안 순서로 찾음
    alt = [{alts[i]: cells for _, alts, _, cells in old_rows if alts} for i in range(2)]
    new_tcs = [tcs for frame, hr in new_frames for tcs in _rows(frame, hr)]
    new_rows = _index_rows([[_tc_text(tc) for tc in tcs] for tcs in new_tcs])
    kept = fresh = recalced = 0
    missing = set()      # 원본에 없는 새 줄이 있는 구분 (소계를 다시 더하지 않음)
    # 소계는 그 구분의 줄 수·수량·금액이 바뀌었을 때만 다시 더함 (손으로 맞춰 둔 원본 소계는 건드리지 않음)
    count = lambda rows: {c: sum(1 for k, _, lb, _ in rows if lb is None and k[0] == c) for c in {k[0] for k, *_ in rows}}
    old_n, new_n = count(old_rows), count(new_rows)
    changed = {c for c in set(old_n) | set(new_n) if old_n.get(c) != new_n.get(c)}
    amounts = {}         # 구분별 금액 합 (소계용)
    for (k, pos, label, cells), tcs in zip(new_rows, new_tcs):
        old = exact.get(k)
        for i in range(2):
            if old is None and pos:
                old = alt[i].get(pos[i])
        if old is None:
            if label is None:
                fresh += 1
                missing.add(k[0])
            continue
        cols = KEEP_COLS_LABEL if label else KEEP_COLS
        fresh_amt = _money(cells[COL_AMOUNT]) if label is None else None   # 새 표가 채운 금액 (채택 견적)
        if fresh_amt is not None and fresh_amt != _money(old[COL_AMOUNT]):
            changed.add(k[0])
        for c in cols:
            if c < len(tcs) and cells[c].replace(' ', '') in EMPTY_MARKS and old[c]:
                _set(tcs[c], old[c])
                cells[c] = old[c]
        if label is None:
            kept += 1
            price, qty = _money(cells[COL_PRICE]), _money(cells[5])
            if price is not None and qty is not None and _money(old[5]) != qty:
                cells[COL_AMOUNT] = _fmt_money(price * qty, old[COL_AMOUNT] or old[COL_PRICE])
                _set(tcs[COL_AMOUNT], cells[COL_AMOUNT])
                recalced += 1
                changed.add(k[0])
            amt = _money(cells[COL_AMOUNT])
            if amt is not None:
                amounts[k[0]] = amounts.get(k[0], 0) + amt
            else:
                missing.add(k[0])
    # 소계·합계 다시 더하기: 원본에 금액이 적혀 있고, 그 구분의 모든 줄에 금액이 있을 때만
    log, total, total_ok, skipped, redone = [], 0.0, True, [], []
    for (k, pos, label, cells), tcs in zip(new_rows, new_tcs):
        if not label or COL_AMOUNT >= len(tcs):
            continue
        cur = _money(cells[COL_AMOUNT])
        if label.endswith('소계'):
            cat = label[:-2]
            if cat in missing:
                total_ok = False
                if cur is not None:
                    skipped.append(f'{cat} 소계')
                continue
            v = amounts.get(cat, 0.0) if cat in changed else (cur or 0.0)
            total += v
            if cur is not None and cur != v:
                _set(tcs[COL_AMOUNT], _fmt_money(v, cells[COL_AMOUNT]))
                redone.append(f'{cat} 소계')
        elif label != '합계':
            total += cur or 0.0
        elif cur is not None:
            if total_ok:
                if changed and cur != total:
                    _set(tcs[COL_AMOUNT], _fmt_money(total, cells[COL_AMOUNT]))
                    redone.append('합계')
            else:
                skipped.append('합계')
    log.append(f'[원본 값 유지] 비용 내역: {kept}줄의 단가·금액·CIS CODE·표준 여부·예가확인 방식·내역을 원본에서 가져옴'
               + (f', 수량이 바뀐 {recalced}줄은 금액 다시 계산' if recalced else ''))
    if redone:
        log.append(f'[다시 계산] 비용 내역: {", ".join(redone)}')
    if fresh:
        log.append(f'[확인 필요] 비용 내역: 원본에서 못 찾은 줄 {fresh}개는 단가·금액이 비어 있음')
    if skipped:
        log.append(f'[확인 필요] 비용 내역: 금액이 빈 줄이 있어 {", ".join(skipped)}는 원본 값 그대로 둠')
    return log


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
    last = None
    for o, g in zip(o_slides, g_slides):
        new = copy_slide_into(orig, g, o.slide_layout, _index(orig, o))
        if new is None:
            log.append(f'[원본 유지] {label}: 옮길 수 없는 내용(차트 등)이 있어 슬라이드 {_index(orig, o) + 1}은 원본 그대로 둠')
            continue
        make_ppt.delete_slide(orig, o)
        done.append(_index(orig, new) + 1)
        last = new
    extra = [o for o in o_slides[len(g_slides):] if o in list(orig.slides)]
    if extra and done:   # 원본에 같은 구성도 쪽이 더 있으면 이전 문서의 것 (예: 'AEGIS - DM' 견본 SW 구성 쪽) → 지움 (2026-12-09)
        nos = [_index(orig, o) + 1 for o in extra]
        for o in extra:
            make_ppt.delete_slide(orig, o)
        log.append(f'[뺌] {label}: 원본에 남은 다른 구성도 쪽 {len(extra)}개 (원본 슬라이드 {nos}). 필요하면 바탕 PPT를 고쳐 주세요')
    for g in g_slides[len(o_slides):]:   # 새로 그린 쪽이 더 많으면 (AS-IS·TO-BE 쪽 나눔) 바로 뒤에 넣음
        if last is None:
            break
        new = copy_slide_into(orig, g, last.slide_layout, _index(orig, last))
        if new is not None:
            done.append(_index(orig, new) + 1)
            last = new
    if done:
        log.append(f'[바꿈] {label}: 슬라이드 {done} 쪽 전체')


RACK_DONE = re.compile(r'^\[완료\] 랙 실장도: 랙 (\d+) .*슬라이드 (\d+)')


def merge_rack(orig, gen, engine_log, log):
    """랙 실장도 (2026-12-08): 새로 그린 쪽으로 원본의 '실장도' 쪽을 바꾸고, 원본에 없으면 맨 뒤에 넣는다"""
    drawn = [int(m.group(2)) for m in map(RACK_DONE.match, engine_log) if m]
    if not drawn:
        return
    g_slides = [gen.slides[i - 1] for i in drawn if i <= len(gen.slides)]
    o_slides = [sl for sl in orig.slides
                if any(sh.has_text_frame and make_ppt.RACK_TITLE.search(sh.text_frame.text) for sh in sl.shapes)]
    done, added = [], []
    for i, g in enumerate(g_slides):
        if i < len(o_slides):
            o = o_slides[i]
            new = copy_slide_into(orig, g, o.slide_layout, _index(orig, o))
            if new is None:
                log.append(f'[원본 유지] 랙 실장도: 옮길 수 없는 내용이 있어 슬라이드 {_index(orig, o) + 1}은 원본 그대로 둠')
                continue
            make_ppt.delete_slide(orig, o)
            done.append(_index(orig, new) + 1)
        else:
            layout = orig.slides[-1].slide_layout if len(orig.slides) else orig.slide_layouts[0]
            new = copy_slide_into(orig, g, layout, len(orig.slides) - 1)
            if new is not None:
                added.append(_index(orig, new) + 1)
    if done:
        log.append(f'[바꿈] 랙 실장도: 슬라이드 {done} 쪽 전체')
    if added:
        log.append(f'[추가] 랙 실장도: 올린 PPT에 실장도 쪽이 없어 맨 뒤에 넣음 (슬라이드 {added})')


QTY_DONE = re.compile(r'^\[완료\] 수량 산정 근거: .*슬라이드 (\d+)')


def merge_qty(orig, gen, engine_log, log):
    """수량 산정 근거 (2026-12-08): 원본의 '수량 산정 근거' 쪽을 바꾸고, 없으면 마지막 '자원 현황' 쪽 뒤에 넣는다"""
    drawn = [int(m.group(1)) for m in map(QTY_DONE.match, engine_log) if m]
    if not drawn or drawn[0] > len(gen.slides):
        return
    g = gen.slides[drawn[0] - 1]
    o = next((sl for sl in orig.slides if any(sh.has_text_frame and make_ppt.QTY_TITLE.search(sh.text_frame.text)
                                              for sh in sl.shapes)), None)
    if o is not None:
        new = copy_slide_into(orig, g, o.slide_layout, _index(orig, o))
        if new is None:
            log.append(f'[원본 유지] 수량 산정 근거: 옮길 수 없는 내용이 있어 슬라이드 {_index(orig, o) + 1}은 원본 그대로 둠')
            return
        make_ppt.delete_slide(orig, o)
        log.append(f'[바꿈] 수량 산정 근거: 슬라이드 {_index(orig, new) + 1} 쪽 전체')
        return
    anchor = None
    for sl in orig.slides:
        t = sl.shapes.title.text_frame.text if sl.shapes.title is not None else ''
        if '자원 현황' in t or '자원현황' in t:
            anchor = sl
    if anchor is None:
        return
    new = copy_slide_into(orig, g, anchor.slide_layout, _index(orig, anchor))
    if new is not None:
        log.append(f'[추가] 수량 산정 근거: 슬라이드 {_index(orig, new) + 1}에 넣음')


LANIP_DONE = re.compile(r'^\[완료\] LAN/IP 필요 사항: .*슬라이드 (\d+)')


def merge_lanip(orig, gen, engine_log, log):
    """[별첨] LAN/IP 필요 사항 (2026-12-08): 원본의 'LAN/IP 필요' 쪽을 새로 그린 쪽으로 바꾸고, 없으면 맨 뒤에 넣는다
    (바탕 PPT를 쓰는 심의건에서 원본 견본 표가 그대로 남던 것)"""
    drawn = [int(m.group(1)) for m in map(LANIP_DONE.match, engine_log) if m]
    if not drawn or drawn[0] > len(gen.slides):
        return
    g = gen.slides[drawn[0] - 1]
    H = orig.slide_height
    o = next((sl for sl in orig.slides if any(sh.has_text_frame and make_ppt.LANIP_TITLE.search(sh.text_frame.text)
                                              and (sh.top or 0) < H * 0.2 for sh in sl.shapes)), None)
    if o is not None:
        new = copy_slide_into(orig, g, o.slide_layout, _index(orig, o))
        if new is None:
            log.append(f'[원본 유지] LAN/IP 필요 사항: 옮길 수 없는 내용이 있어 슬라이드 {_index(orig, o) + 1}은 원본 그대로 둠')
            return
        make_ppt.delete_slide(orig, o)
        log.append(f'[바꿈] LAN/IP 필요 사항: 슬라이드 {_index(orig, new) + 1} 쪽 전체')
    else:
        layout = orig.slides[-1].slide_layout if len(orig.slides) else orig.slide_layouts[0]
        new = copy_slide_into(orig, g, layout, len(orig.slides) - 1)
        if new is not None:
            log.append(f'[추가] LAN/IP 필요 사항: 올린 PPT에 그 쪽이 없어 맨 뒤에 넣음 (슬라이드 {_index(orig, new) + 1})')


def merge_dbms(orig, gen, engine_log, log):
    """DBMS 구성 쪽 (2026-12-15, 구성도 편집 'DBMS 구성' 탭): 원본의 n번째 DBMS 쪽을 새로 그린 쪽으로 바꾸고,
    없으면 원본 '과제 개요' 쪽 뒤에 넣는다"""
    drawn = [int(m.group(1)) for m in map(make_ppt.DBMS_DONE.match, engine_log) if m]
    H = orig.slide_height
    for k, no in enumerate(drawn):
        if no > len(gen.slides):
            continue
        g = gen.slides[no - 1]
        found = make_ppt._dbms_slides(orig)
        if k < len(found):
            o = found[k]
            new = copy_slide_into(orig, g, o.slide_layout, _index(orig, o))
            if new is None:
                log.append(f'[원본 유지] DBMS 구성: 옮길 수 없는 내용이 있어 슬라이드 {_index(orig, o) + 1}은 원본 그대로 둠')
                continue
            make_ppt.delete_slide(orig, o)
            log.append(f'[바꿈] DBMS 구성: 슬라이드 {_index(orig, new) + 1} 쪽 전체')
        else:
            heads = [i for i, sl in enumerate(orig.slides) if any(
                sh.has_text_frame and re.search(r'과제\s*개요', sh.text_frame.text) and (sh.top or 0) < H * 0.2 for sh in sl.shapes)]
            after = heads[-1] if heads else min(0, len(orig.slides) - 1)
            layout = orig.slides[after].slide_layout if len(orig.slides) else orig.slide_layouts[0]
            new = copy_slide_into(orig, g, layout, after)
            if new is not None:
                log.append(f'[추가] DBMS 구성: 올린 PPT에 그 쪽이 없어 넣음 (슬라이드 {_index(orig, new) + 1})')


TITLE_DONE = re.compile(r"^\[완료\] 제목 업무명 → '(.*)' \(\d+곳\)$")


SRC_TAG = 'itam-src-'


def slide_id(slide):
    return int(slide.slide_id)


def tag_source(orig):
    """원본 쪽마다 원래 슬라이드 id를 쪽 이름(p:cSld name)에 적어 둠. 지우고 새로 넣은 쪽이 같은 id를 다시 받아도
    미리 보기 '쪽 빼기'가 원본 쪽을 틀리지 않게 (2026-12-09)"""
    for sl in orig.slides:
        sl._element.find(qn('p:cSld')).set('name', f'{SRC_TAG}{slide_id(sl)}')


def source_id_of(slide):
    """만든 PPT의 쪽이 원본의 어느 쪽인지 (원본 슬라이드 id) 또는 None"""
    name = slide._element.find(qn('p:cSld')).get('name') or ''
    return int(name[len(SRC_TAG):]) if name.startswith(SRC_TAG) and name[len(SRC_TAG):].isdigit() else None


def source_pages(path):
    """올린 원본 PPT의 쪽 목록 [{id, no, title}] (미리 보기 '쪽 빼기'용)"""
    out = []
    for no, sl in enumerate(Presentation(str(path)).slides, 1):
        out.append({'id': slide_id(sl), 'no': no, 'title': slide_title(sl)})
    return out


def slide_title(sl):
    t = sl.shapes.title.text_frame.text.strip() if sl.shapes.title is not None and sl.shapes.title.has_text_frame else ''
    texts = [sh.text_frame.text.strip() for sh in sl.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
    heads = [x for x in texts if x.startswith(('■', '▣', '[별첨]'))]
    parts = [x.splitlines()[0] for x in ([t] if t else texts[:1]) + heads[:1] if x]
    return ' · '.join(dict.fromkeys(parts))[:120] or f'슬라이드 {sl.slide_id}'


def skip_slides(orig, skip, log):
    """미리 보기에서 뺀 쪽을 지운다"""
    skip = {int(x) for x in skip or [] if str(x).isdigit()}
    gone = [i for i, sl in enumerate(orig.slides, 1) if slide_id(sl) in skip]
    for sl in [sl for sl in orig.slides if slide_id(sl) in skip]:
        make_ppt.delete_slide(orig, sl)
    if gone:
        log.append(f'[뺌] 미리 보기에서 뺀 원본 쪽 {len(gone)}개 (원본 슬라이드 {gone})')


def retitle(orig, engine_log, log):
    """원본에 남는 쪽 제목의 업무명을 새 업무명으로 (예: '■AEGIS HW 자원 현황' → '■ <업무명> HW 자원 현황')"""
    name = next((m.group(1) for m in map(TITLE_DONE.match, engine_log) if m), '')
    if not name:
        return
    projects = any(line.startswith('[과제]') for line in engine_log)
    # 과제가 여럿이면 '▣ 과제' 쪽 제목은 과제명이므로 건드리지 않음
    rules = make_ppt.TITLE_RULES[1:] if projects else make_ppt.TITLE_RULES
    sub = []
    make_ppt.replace_titles(orig, name, sub, rules=rules)
    if sub:
        log.append(sub[-1].replace('[완료] 제목 업무명', '[바꿈] 원본 쪽 제목 업무명'))
    head = next((m for m in map(make_ppt.HEAD_DONE.match, engine_log) if m), None)
    if head and not projects:   # 과제 상세 소제목 '▣ 제품 – 업무명기능'
        sub = []
        make_ppt.retitle_head(orig, head.group(1), head.group(2), sub)
        if sub:
            log.append(sub[-1].replace('[완료]', '[바꿈] 원본 쪽'))
    summ = next((m for m in map(make_ppt.SUMMARY_DONE.match, engine_log) if m), None)
    if summ and not projects:   # 과제 상세 추진 배경·추진 내용 노란 칸
        sub = []
        make_ppt.fill_summary(orig, summ.group(1), summ.group(2), sub)
        log.append(sub[-1].replace('[완료]', '[바꿈] 원본 쪽'))


def merge(original_path, generated_path, out_path, engine_log, skip=()):
    """원본 PPT + 새로 만든 PPT → out_path. 실행 기록 줄 목록을 돌려준다. skip: 뺄 원본 슬라이드 id"""
    orig = Presentation(str(original_path))
    gen = Presentation(str(generated_path))
    log = []
    tag_source(orig)
    skip_slides(orig, skip, log)
    try:
        retitle(orig, engine_log, log)
    except Exception as e:
        log.append(f'[오류] 원본 쪽 업무명 바꾸기: {e!r}')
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
    try:
        merge_rack(orig, gen, engine_log, log)
    except Exception as e:
        log.append(f'[오류] 랙 실장도 바꿔 끼우기: {e!r} (원본 그대로)')
    try:
        merge_qty(orig, gen, engine_log, log)
    except Exception as e:
        log.append(f'[오류] 수량 산정 근거 바꿔 끼우기: {e!r} (원본 그대로)')
    try:
        merge_lanip(orig, gen, engine_log, log)
    except Exception as e:
        log.append(f'[오류] LAN/IP 필요 사항 바꿔 끼우기: {e!r} (원본 그대로)')
    try:
        merge_dbms(orig, gen, engine_log, log)
    except Exception as e:
        log.append(f'[오류] DBMS 구성 바꿔 끼우기: {e!r} (원본 그대로)')
    try:   # 원본에 남은 쪽의 소제목 굵기도 맞춤 (2026-12-10)
        sub = []
        make_ppt.bold_subheads(orig, sub)
        log += [s.replace('[완료]', '[바꿈] 원본 쪽') for s in sub]
    except Exception as e:
        log.append(f'[오류] 소제목 굵게: {e!r}')
    try:   # 바꿔 끼운 뒤(원본 단가·금액을 살린 뒤) 아직 빈 칸만 노란색
        make_ppt.mark_todo(orig, log, sigs=ORIG_SIGNATURES)
    except Exception as e:
        log.append(f'[오류] 노란색 표시: {e!r}')
    try:   # 원본 쪽 '서버 : 5ea = DB 2ea + …' 합계가 더한 값과 다르면 고침 (2026-12-17)
        sub = []
        make_ppt.fix_qty_totals(orig, sub)
        log += [s.replace('[수정]', '[바꿈] 원본 쪽') for s in sub]
    except Exception as e:
        log.append(f'[오류] 수량 합계 확인: {e!r}')
    orig.part.rename_slide_parts([sid.rId for sid in orig.slides._sldIdLst])
    make_ppt.fix_row_ids(orig)
    orig.save(str(out_path))
    return log
