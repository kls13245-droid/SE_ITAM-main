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
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

THIN = Side(style='thin', color='808080')
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill('solid', fgColor='D9E1F2')
GROUP = PatternFill('solid', fgColor='B4C6E7')
CENTER = Alignment(horizontal='center', vertical='center', wrap_text=True)
LEFT = Alignment(horizontal='left', vertical='center', wrap_text=True)
WIDTHS = {'A': 2, 'B': 10, 'C': 20, 'D': 14, 'E': 16, 'F': 10, 'G': 14, 'H': 15, 'I': 20, 'J': 6, 'K': 6, 'L': 13,
          'M': 14, 'N': 14, 'O': 18, 'P': 10, 'Q': 10, 'R': 8, 'S': 16, 'T': 20, 'U': 14}


def _split2(text):
    """'/ 50GB · /home 나머지' → ('/ 50GB', '/home 나머지') (Local Volume 2칸)"""
    parts = [p.strip() for p in re.split(r'\s*[·,]\s*|\n', text or '') if p.strip()]
    return (parts[0] if parts else '', ' · '.join(parts[1:]))


def _split3(text):
    parts = [p.strip() for p in re.split(r'\s*[·,]\s*|\n', text or '') if p.strip()]
    return (parts + ['', '', ''])[:3] if len(parts) <= 3 else [parts[0], parts[1], ' · '.join(parts[2:])]


def build(doc):
    wb = Workbook()
    ws = wb.active
    ws.title = (doc.product or 'Setup')[:31]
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
        for c, v in vals.items():
            put(r, ws[f'{c}1'].column, v, align=LEFT if c in ('O', 'U') else CENTER)
        for g in guests:
            r += 1
            glv = _split2(g.local_volume)
            gsv = _split3(g.storage_volume)
            gv = {'I': g.hostname, 'J': g.core, 'K': g.mem, 'L': g.os, 'M': glv[0], 'N': glv[1], 'O': gsv[0], 'P': gsv[1],
                  'Q': gsv[2], 'S': g.public_ip, 'T': g.private_ip, 'U': g.note}
            for col in range(2, 22):
                ws.cell(r, col).border = BOX
            for c, v in gv.items():
                put(r, ws[f'{c}1'].column, v)
        if r > top:
            for c in 'CDEH':
                ws.merge_cells(f'{c}{top}:{c}{r}')
        r += 1
    for u in others:
        put(r, 3, u.hostname)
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
        ws.row_dimensions[row].height = 18
    ws.freeze_panes = 'D5'
    ws.cell(r + 1, 2, f'PJT 코드: {doc.pjt_code or "없음 — 회사 발급 전사 코드를 넣어 주세요"}').font = Font(
        color='C00000' if not doc.pjt_code else '000000')
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def filename(doc):
    base = re.sub(r'[^0-9A-Za-z가-힣._ -]+', '', doc.title).strip() or f'setup-{doc.id}'
    return f'{base}_Setup문서_v{doc.version}.xlsx'
