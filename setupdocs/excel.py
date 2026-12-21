"""셋업 문서 → 엑셀 (테일러 Setup 문서 양식, 제품별 방화벽 포트 제외)

머리글 2~4행: Physical(PJT·Hostname·S/N·MGMT IP) | Storage(Group·volume) |
  OS INFO(Hypervisor IP·Guest OS Hostname·Core·MEM.·OS·volume Size[Local Volume 2칸 · Storage Volume 4칸]) |
  NETWORK(Public IP·Private IP) | 비고
장비 1대 = 1줄 + VM 호스트는 Guest 줄이 아래로 붙고, 장비 칸(B~H)은 병합.
Storage Volume 4번째 칸 = HA 할당 용량(GB). 스토리지·SAN·스위치 줄은 아래에 (F~T 병합: 용량·사용 제품).
사내 입고 '셋업 자료 엑셀 읽기'(intake/setup_read.py)가 이 파일을 다시 읽을 수 있게 'Hostname'·'S/N' 머리글을 둔다.
"""
import io
import re

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter  # noqa: F401
from openpyxl.worksheet.page import PageMargins

from .services import STORAGE_COLORS, storage_colors

THIN = Side(style='thin', color='808080')
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill('solid', fgColor='D9E1F2')
GROUP = PatternFill('solid', fgColor='B4C6E7')
CENTER = Alignment(horizontal='center', vertical='center', wrap_text=True)
LEFT = Alignment(horizontal='left', vertical='center', wrap_text=True)
WIDTHS = {'A': 2, 'B': 10, 'C': 20, 'D': 14, 'E': 16, 'F': 12, 'G': 14, 'H': 15, 'I': 20, 'J': 6, 'K': 7, 'L': 17,
          'M': 15, 'N': 15, 'O': 17, 'P': 15, 'Q': 15, 'R': 8, 'S': 16, 'T': 20, 'U': 14}


def _parts(text):
    """볼륨 글 → 한 줄에 볼륨 하나 (화면은 줄바꿈으로 저장, 예전 '·'·',' 구분도 읽음)"""
    return [p.strip() for p in re.split(r'\s*[·,]\s*|\n', text or '') if p.strip()]


def _split2(text):
    """'/ : 50GB\n/home : 나머지' → ('/ : 50GB', '/home : 나머지') (Local Volume 2칸, 3개부터는 둘째 칸에 줄바꿈)"""
    parts = _parts(text)
    return (parts[0] if parts else '', '\n'.join(parts[1:]))


def _split3(text):
    parts = _parts(text)
    return (parts + ['', '', ''])[:3] if len(parts) <= 3 else [parts[0], parts[1], '\n'.join(parts[2:])]


def _lines(*vals):
    return max([1] + [len(str(v).split('\n')) for v in vals if v])


def build(doc):
    wb = Workbook()
    ws = wb.active
    ws.title = (doc.product or 'Setup')[:31]
    # 인쇄용 (셋업 인원에게 종이로 전달, 12/16): A3 가로, 너비 한 장, 머리글 2~4행 반복
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = '2:4'
    ws.page_margins = PageMargins(left=0.3, right=0.3, top=0.5, bottom=0.5)
    ws.print_options.horizontalCentered = True
    for c, w in WIDTHS.items():
        ws.column_dimensions[c].width = w

    def put(r, c, v, fill=None, align=CENTER, bold=False):
        cell = ws.cell(r, c, v if v not in (None, '') else None)
        cell.border = BOX
        cell.alignment = align
        if fill:
            cell.fill = fill
        if bold:
            cell.font = Font(bold=True)
        return cell

    ws['B1'] = f'{doc.title}  ·  PJT {doc.pjt_code or "(PJT 코드 없음)"}  ·  v{doc.version}  ·  {doc.get_status_display()}'
    ws['B1'].font = Font(bold=True, size=12)
    groups = [('B', 'E', 'Physical'), ('F', 'G', 'Storage'), ('H', 'R', 'OS INFO'), ('S', 'T', 'NETWORK'), ('U', 'U', '비고')]
    for a, b, t in groups:
        ws.merge_cells(f'{a}2:{b}2') if a != b else None
        put(2, ws[f'{a}2'].column, t, GROUP, bold=True)
        for col in range(ws[f'{a}2'].column, ws[f'{b}2'].column + 1):
            ws.cell(2, col).border = BOX
    heads = {'B': 'PJT', 'C': 'Hostname', 'D': 'S/N', 'E': 'MGMT IP', 'F': 'Group', 'G': 'volume', 'H': 'Hypervisor IP',
             'I': 'Guest OS Hostname', 'J': 'Core', 'K': 'MEM.', 'L': 'OS', 'S': 'Public IP', 'T': 'Private IP'}
    for c, t in heads.items():
        ws.merge_cells(f'{c}3:{c}4')
        put(3, ws[f'{c}3'].column, t, HEAD, bold=True)
        ws[f'{c}4'].border = BOX
    ws.merge_cells('M3:R3')
    put(3, 13, 'volume Size', HEAD, bold=True)
    ws.merge_cells('M4:N4')
    put(4, 13, 'Local Volume', HEAD, bold=True)
    ws.merge_cells('O4:Q4')
    put(4, 15, 'Storage Volume', HEAD, bold=True)
    put(4, 18, 'HA(GB)', HEAD, bold=True)
    for col in range(13, 19):
        ws.cell(3, col).border = BOX
        ws.cell(4, col).border = BOX
    ws.merge_cells('U2:U4')

    r = 5
    units = list(doc.units.prefetch_related('guests'))
    colors = storage_colors(units)

    def fill_of(group):
        i = colors.get((group or '').upper())
        return PatternFill('solid', fgColor=STORAGE_COLORS[i]) if i is not None else None
    heights = {}
    servers = [u for u in units if u.kind == 'server']
    others = [u for u in units if u.kind != 'server']
    first = r
    for u in servers:
        guests = list(u.guests.all())
        top = r
        lv = _split2(u.local_volume)
        sv = _split3(u.storage_volume)
        vals = {'C': u.hostname, 'D': u.serial_number or '', 'E': u.mgmt_ip, 'F': u.storage_group, 'G': u.volume,
                'H': u.hypervisor_ip or ('N/A' if not guests else ''), 'I': u.guest_name or ('N/A' if not guests else ''),
                'J': u.core, 'K': u.mem, 'L': u.os, 'M': lv[0], 'N': lv[1], 'O': sv[0], 'P': sv[1], 'Q': sv[2],
                'R': u.ha_volume, 'S': u.public_ip, 'T': u.private_ip or ('N/A' if guests else ''), 'U': u.note}
        sfill = fill_of(u.storage_group)
        for c, v in vals.items():
            put(r, ws[f'{c}1'].column, v, sfill if c in 'FGOPQR' else None,
                align=LEFT if c in ('M', 'N', 'O', 'P', 'Q', 'U') else CENTER)
        heights[r] = _lines(*lv, *sv)
        for g in guests:
            r += 1
            glv = _split2(g.local_volume)
            gsv = _split3(g.storage_volume)
            gv = {'I': g.hostname, 'J': g.core, 'K': g.mem, 'L': g.os, 'M': glv[0], 'N': glv[1], 'O': gsv[0], 'P': gsv[1],
                  'Q': gsv[2], 'S': g.public_ip, 'T': g.private_ip, 'U': g.note}
            for col in range(2, 22):
                ws.cell(r, col).border = BOX
            for c, v in gv.items():
                put(r, ws[f'{c}1'].column, v, sfill if c in 'OPQ' else None,
                    align=LEFT if c in ('M', 'N', 'O', 'P', 'Q', 'U') else CENTER)
            heights[r] = _lines(*glv, *gsv)
        if r > top:
            for c in 'CDEH':
                ws.merge_cells(f'{c}{top}:{c}{r}')
        r += 1
    for u in others:
        put(r, 3, u.hostname, fill_of(u.hostname) if u.kind == 'storage' else None)
        put(r, 4, u.serial_number or '')
        put(r, 5, u.mgmt_ip)
        info = ' · '.join(x for x in (u.get_kind_display(), u.model_name, f'Usable 용량 : {u.usable}' if u.usable else '',
                                      f'사용 : {u.used_by}' if u.used_by else '') if x)
        ws.merge_cells(start_row=r, start_column=6, end_row=r, end_column=18)
        put(r, 6, info or 'N/A', align=LEFT)
        for col in range(6, 19):
            ws.cell(r, col).border = BOX
        put(r, 19, u.public_ip)
        put(r, 20, u.private_ip)
        put(r, 21, u.note)
        r += 1
    last = max(r - 1, first)
    if last >= first:
        if last > first:
            ws.merge_cells(f'B{first}:B{last}')
        put(first, 2, doc.product or doc.pjt_code or '')
        for row in range(first, last + 1):
            ws.cell(row, 2).border = BOX
    for row in range(5, r):
        ws.row_dimensions[row].height = max(18, 15 * heights.get(row, 1) + 3)
    ws.freeze_panes = 'D5'
    ws.cell(r + 1, 2, f'PJT 코드: {doc.pjt_code or "없음 — 회사 발급 전사 코드를 넣어 주세요"}').font = Font(
        color='C00000' if not doc.pjt_code else '000000')
    if colors:
        ws.cell(r + 2, 2, '같은 바탕색 = 같은 스토리지의 볼륨 (Storage Group · volume · Storage Volume 칸)').font = Font(color='555555')
    rack_sheet(wb, doc)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# 랙 실장도 시트 (2026-12-21): 심의 PPT '[별첨] Rack 실장도'의 랙 그림 + 실장 표 (No·Product·HOST·전기·LAN·P.IP·V.IP·Private·합계).
#   그 오른쪽 요약표·SPEC 표는 넣지 않음. 랙 그림 칸은 벤더 모양 (몸체 색 바탕, 벤더 색 양쪽 굵은 선 = 귀, 벤더 이름 + 모델)
RACK_HEAD = ('No', '랙', 'Product', 'HOST', '전기', 'LAN', 'P.IP', 'V.IP', 'Private')
RACK_WIDTHS = (5, 30, 12, 26, 8, 6, 6, 6, 8)
TABLE_HEAD_FILL = PatternFill('solid', fgColor='DDEBF7')
PRODUCT_FILL = PatternFill('solid', fgColor='EEF2FF')
FRAME = Side(style='medium', color='3B3F4A')


FACE_PX_W = 212   # 랙 칸 폭 30자 ≈ 215px
ROW_PX = 20       # 줄 높이 15pt = 20px


def _face_png(d):
    from assets import rack_faces
    return rack_faces.png_bytes(d['face']['file'], max_w=600) if d.get('face') else None


def _face_text(d):
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    parts = []
    if d['vendor_label']:
        parts.append(TextBlock(InlineFont(b=True, sz=9, color=d['vendor_color'] if not d['existing'] else 'D0D4DA'),
                               d['vendor_label'] + '  '))
    model = (d['face_model'] if d['vendor_label'] else d['model']) or d['kind_label']
    parts.append(TextBlock(InlineFont(sz=8, color='FFFFFF'), model + ('  (기존)' if d['existing'] else '')))
    return CellRichText(*parts)


def rack_sheet(wb, doc):
    from .services import rack_view
    view = rack_view(doc)
    ws = wb.create_sheet('Rack 실장도')
    ws.page_setup.orientation = 'portrait'
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins = PageMargins(left=0.3, right=0.3, top=0.4, bottom=0.4)
    ws.print_options.horizontalCentered = True
    ws.column_dimensions['A'].width = 2
    for i, w in enumerate(RACK_WIDTHS):
        ws.column_dimensions[get_column_letter(2 + i)].width = w
    ws['B1'] = f'{doc.title}  ·  Rack 실장도'
    ws['B1'].font = Font(bold=True, size=12)
    if not view['available']:
        ws['B3'] = view['reason']
        ws['B3'].font = Font(color='C00000')
        return ws
    ws['B2'] = (f"심의 '{view['case_title']}' 구성도 편집 › 랙 실장도 배치 기준 · HOST는 셋업 문서 hostname · "
                f"회색 글 = 이 문서 밖 장비(기존·다른 과제)")
    ws['B2'].font = Font(color='555555', size=9)
    r = 4
    C_U, C_FACE, C_PROD, C_HOST = 2, 3, 4, 5
    for rk in view['racks']:
        n = rk['u']
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=10)
        h = ws.cell(r, 2, f"Rack {rk['no']}  ·  {rk['size_text']}")
        h.font, h.alignment, h.fill = Font(bold=True, color='FFFFFF'), CENTER, PatternFill('solid', fgColor='1F3F99')
        r += 1
        for c, t in enumerate(RACK_HEAD, 2):
            put = ws.cell(r, c, t if t != '랙' else '')
            put.font, put.alignment, put.border = Font(bold=True, size=9), CENTER, BOX
            put.fill = TABLE_HEAD_FILL
        head = r
        r += 1
        first = r
        for k in range(n):
            row = first + k
            ws.row_dimensions[row].height = 15
            c = ws.cell(row, C_U, n - k)
            c.alignment, c.font, c.border = CENTER, Font(size=8, color='7F7F7F'), BOX
            f = ws.cell(row, C_FACE)
            f.fill = PatternFill('solid', fgColor='F4F5F8')
            f.border = Border(left=FRAME, right=FRAME, top=Side(style='hair', color='D0D0D0'), bottom=Side(style='hair', color='D0D0D0'))
            for col in range(C_PROD, 11):
                ws.cell(row, col).border = BOX
                ws.cell(row, col).alignment = CENTER
                ws.cell(row, col).font = Font(size=9)
        ws.cell(head, C_FACE).border = Border(left=FRAME, right=FRAME, top=FRAME, bottom=THIN)
        for d in rk['devs']:
            r0 = first + (n - d['top'])
            r1 = r0 + d['size'] - 1
            ear = Side(style='thick', color=d['vendor_color'] if not d['existing'] else '9AA0A8')
            body = PatternFill('solid', fgColor=d['vendor_body'] if not d['existing'] else '8A8F9C')
            for rr in range(r0, r1 + 1):
                cell = ws.cell(rr, C_FACE)
                cell.fill = body
                cell.border = Border(left=ear, right=ear, top=Side(style='thin', color='FFFFFF') if rr == r0 else None,
                                     bottom=Side(style='thin', color='FFFFFF') if rr == r1 else None)
            vals = {C_HOST: d['host'], 6: f"{d['w']}W" if d['w'] else '', 7: d['lan'] or '', 8: d['pip'] or '',
                    9: d['vip'] or '', 10: d['priv'] or ''}
            for col in [C_FACE, *vals]:
                if r1 > r0:
                    ws.merge_cells(start_row=r0, start_column=col, end_row=r1, end_column=col)
            png = _face_png(d)
            if png:   # 스텐실 그림 (유지보수 랙 실장도와 같은 그림) — 칸 크기에 맞춰 얹고, 칸 글은 비움
                img = XLImage(io.BytesIO(png))
                img.width, img.height = FACE_PX_W, round(ROW_PX * d['size']) - 2
                img.anchor = f'{get_column_letter(C_FACE)}{r0}'
                ws.add_image(img)
            else:
                fc = ws.cell(r0, C_FACE, _face_text(d))
                fc.alignment = CENTER
            for col, v in vals.items():
                c = ws.cell(r0, col, v)
                c.alignment = CENTER
                c.font = Font(size=9, bold=col == C_HOST and d['mine'], color='1F2328' if d['mine'] else '8C8C8C')
        # Product: 같은 글이 이어지는 장비끼리 합침 (PPT 실장도와 같은 규칙)
        rows_of = {}
        for d in rk['devs']:
            for u in range(d['u'], d['top'] + 1):
                rows_of[u] = d
        u = n
        while u >= 1:
            d = rows_of.get(u)
            if not d or not d['product']:
                u -= 1
                continue
            end = u
            while end - 1 >= 1 and rows_of.get(end - 1) and rows_of[end - 1]['product'] == d['product']:
                end -= 1
            r0, r1 = first + (n - u), first + (n - end)
            if r1 > r0:
                ws.merge_cells(start_row=r0, start_column=C_PROD, end_row=r1, end_column=C_PROD)
            c = ws.cell(r0, C_PROD, d['product'])
            c.fill, c.alignment, c.font = PRODUCT_FILL, CENTER, Font(size=9)
            u = end - 1
        last = first + n - 1
        f = ws.cell(last, C_FACE)
        f.border = Border(left=f.border.left, right=f.border.right, top=f.border.top, bottom=FRAME)
        r = last + 1
        t = rk['total']
        ws.cell(r, C_HOST, '합계').font = Font(bold=True)
        for col, k in zip(range(6, 11), ('w', 'lan', 'pip', 'vip', 'priv')):
            c = ws.cell(r, col, f"{t[k]}W" if k == 'w' else t[k])
            c.font, c.alignment = Font(bold=True), CENTER
        for col in range(C_HOST, 11):
            ws.cell(r, col).alignment = CENTER
        r += 3
    if view['unplaced']:
        ws.cell(r, 2, '랙 위치 없음 (심의 랙 실장도에 없는 장비 줄): ' +
                ', '.join(f"{x['host'] or '(hostname 없음)'}" for x in view['unplaced'])).font = Font(color='C00000')
        r += 1
    for w in view['warnings']:
        ws.cell(r, 2, w).font = Font(color='C00000', size=9)
        r += 1
    return ws


def filename(doc):
    base = re.sub(r'[^0-9A-Za-z가-힣._ -]+', '', doc.title).strip() or f'setup-{doc.id}'
    return f'{base}_Setup문서_v{doc.version}.xlsx'
