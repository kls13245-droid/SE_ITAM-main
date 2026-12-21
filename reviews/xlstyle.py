"""openpyxl 서식 넣기를 빠르게 (2026-12-21 강재규 요청, 코드 최적화)

원인: openpyxl은 칸에 font·fill·border 등을 넣을 때마다 통합 문서의 서식 목록에서 같은 값을 찾느라
      서식 객체 전체를 해시·비교한다 (IndexedList.add). 구매 사양·리소스 산정 시트와 바탕 엑셀 시트 복사가
      칸마다 이 일을 반복해 'PPT·엑셀 만들기'·엑셀 미리 보기 시간의 큰 몫을 차지했음.
방법: 같은 서식 객체(또는 원본 칸의 같은 서식 번호 묶음)에 대해 처음 찾은 번호를 통합 문서별로 기억해 두고
      다시 쓴다. 넣는 번호는 openpyxl이 찾았을 번호와 같으므로 만들어지는 파일은 바뀌지 않는다.
"""
from copy import copy

from openpyxl.styles.cell_style import StyleArray

# (칸 속성, 통합 문서의 서식 목록, StyleArray 칸)
_FIELDS = {
    'font': ('_fonts', 'fontId'),
    'fill': ('_fills', 'fillId'),
    'border': ('_borders', 'borderId'),
    'alignment': ('_alignments', 'alignmentId'),
    'protection': ('_protections', 'protectionId'),
}
_CACHE_ATTR = '_mism_style_idx'


def _cache(wb):
    c = getattr(wb, _CACHE_ATTR, None)
    if c is None:
        c = {}
        setattr(wb, _CACHE_ATTR, c)
    return c


def _style_of(cell):
    if not getattr(cell, '_style', None):
        cell._style = StyleArray()
    return cell._style


def set_style(cell, **styles):
    """cell.font = … 등과 같은 결과. styles: font·fill·border·alignment·protection (None이면 넣지 않음)
    서식 객체는 넣은 뒤 고치지 않는다고 본다 (모듈 상수 BORDER·FONT 등). 객체를 잡아 두어 id가 다시 쓰이지 않게 함"""
    wb = cell.parent.parent
    cache = _cache(wb)
    st = _style_of(cell)
    for name, value in styles.items():
        if value is None:
            continue
        coll, key = _FIELDS[name]
        hit = cache.get((coll, id(value)))
        if hit is None or hit[0] is not value:
            hit = (value, getattr(wb, coll).add(value))
            cache[(coll, id(value))] = hit
        setattr(st, key, hit[1])


def copy_cell_style(src, dst):
    """다른 통합 문서의 칸 서식을 복사 (font·fill·border·alignment·protection·number_format).
    revision.copy_sheet가 칸마다 하던 copy() + 설정과 같은 결과. 원본 칸의 서식 번호 묶음이 같으면 다시 쓴다"""
    cache = _cache(dst.parent.parent)
    key = ('copy', id(src.parent.parent), tuple(src._style))
    hit = cache.get(key)
    if hit is None or hit[0] is not src.parent.parent:
        dst.font, dst.fill, dst.border = copy(src.font), copy(src.fill), copy(src.border)
        dst.alignment, dst.protection = copy(src.alignment), copy(src.protection)
        dst.number_format = src.number_format
        d = dst._style
        hit = (src.parent.parent, (d.fontId, d.fillId, d.borderId, d.alignmentId, d.protectionId, d.numFmtId))
        cache[key] = hit
        return
    st = _style_of(dst)
    st.fontId, st.fillId, st.borderId, st.alignmentId, st.protectionId, st.numFmtId = hit[1]


# ---------------------------------------------------------------------------
# 병합 칸 서식 (openpyxl MergedCellRange.format) — 같은 결과, 해시 계산만 줄임
#   원래 함수: 병합 범위 가장자리 칸마다 `cell.border += Border(한 변)`, 모든 칸마다 `cell.protection = …`를 해서
#   칸마다 서식 목록 해시·비교를 함 (엑셀을 만들 때·읽을 때 모두). 바뀌기 전 번호와 넣는 변이 같으면 결과 번호도
#   같으므로 기억해 다시 씀. openpyxl 3.1에서만 바꿔 끼우고(그 밖의 판은 원래 함수 그대로), test_xlstyle가 원래 함수와 비교
# ---------------------------------------------------------------------------
def _fast_format(self):
    from openpyxl.cell.cell import MergedCell
    from openpyxl.styles.borders import Border
    ws = self.ws
    wb = ws.parent
    cache = _cache(wb)
    cells = ws._cells

    def get(coord):
        cell = cells.get(coord)
        if cell is None:
            cell = MergedCell(ws, row=coord[0], column=coord[1])
            cells[coord] = cell
        return cell

    start_border = self.start_cell.border
    for name in ('top', 'left', 'right', 'bottom'):
        side = getattr(start_border, name)
        if side and side.style is None:
            continue
        edge = Border(**{name: side})
        for coord in getattr(self, name):
            cell = get(coord)
            st = _style_of(cell)
            key = ('mborder', st.borderId, name, side)
            idx = cache.get(key)
            if idx is None:
                cell.border += edge
                cache[key] = st.borderId
            else:
                st.borderId = idx

    protection = copy(self.start_cell.protection) if self.start_cell.protection is not None else None
    if protection is not None:
        key = ('mprot', protection)
        idx = cache.get(key)
        if idx is None:
            idx = wb._protections.add(protection)
            cache[key] = idx
    for coord in self.cells:
        cell = get(coord)
        if protection is not None:
            _style_of(cell).protectionId = idx


_ORIGINAL_FORMAT = None


def install():
    """openpyxl 3.1이면 MergedCellRange.format을 빠른 판으로 바꿈 (한 번만). 바꿨으면 True"""
    global _ORIGINAL_FORMAT
    import openpyxl
    from openpyxl.worksheet.merge import MergedCellRange
    if _ORIGINAL_FORMAT is not None:
        return True
    if not openpyxl.__version__.startswith('3.1.'):
        return False
    _ORIGINAL_FORMAT = MergedCellRange.format
    MergedCellRange.format = _fast_format
    return True
