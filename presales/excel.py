"""가견적 산출서 엑셀 (2026-12-28)

시트: 가견적 산출서(요약·줄별 금액·합계) / 단가 근거(부품별 단가·기준일·공급사·찾은 방법) / 설비 capa(설비별 용량·서버·디스크 제안) / 랙·전력 확인
맨 위에 '기존 견적 단가로 낸 예상 금액 — 공급사 견적이 아님'을 적어 둔다.
"""
import io
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

THIN = Side(style='thin', color='A6A6A6')
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD = PatternFill('solid', fgColor='DCE6F1')
TOTAL = PatternFill('solid', fgColor='F2F2F2')
WARN = PatternFill('solid', fgColor='FFF2CC')
BAD = PatternFill('solid', fgColor='FCE4D6')
CENTER = Alignment(horizontal='center', vertical='center', wrap_text=True)
LEFT = Alignment(horizontal='left', vertical='center', wrap_text=True)
RIGHT = Alignment(horizontal='right', vertical='center')
WON = '#,##0'
STATE_LABEL = {'ok': '단가 있음', 'old': '오래된 단가', 'partial': '일부 부품 단가 없음', 'none': '단가 없음',
               'manual': '직접 입력', 'existing': '기존 장비', 'own': '자사 SW'}
BLOCK_LABEL = {'server': '서버', 'storage': '스토리지', 'etc': 'ETC', 'nw': 'NW', 'license': 'License'}


def spec_text(it):
    from reviews.spec import server_parts
    d = it.get('data') or {}
    b = it.get('block')
    if b == 'server':
        bits = []
        if d.get('cpu'):
            bits.append(f"{d['cpu']} ×{d.get('cpu_qty') or 1}")
        if d.get('mem'):
            m = str(d['mem'])
            bits.append(f"{m if re.search('[A-Za-z]', m) else m + 'GB'} ×{d.get('mem_qty') or 1}")
        parts = server_parts(d)
        for k in parts.get('disks') or []:
            t = ' '.join(str(k.get(f) or '') for f in ('size', 'unit', 'type')).strip()
            if t:
                bits.append(f"{t} ×{k.get('qty') or 1}")
        for g in parts.get('gpus') or []:
            if g.get('model'):
                bits.append(f"{g['model']} ×{g.get('qty') or 1}")
        if d.get('os'):
            bits.append(str(d['os']))
        return ' · '.join(bits)
    if b == 'storage':
        return ' · '.join(f"{k.get('type') or ''} {k.get('size') or ''}{k.get('unit') or ''} ×{k.get('count') or ''}".strip()
                          for k in d.get('disks') or [])
    if b in ('etc', 'nw'):
        return str(d.get('spec') or '')
    return ' '.join(str(d.get(k) or '') for k in ('version', 'edition')).strip()


def build(p, detail):
    est, capa = detail['estimate'], detail['capa']
    wb = Workbook()
    ws = wb.active
    ws.title = '가견적 산출서'
    widths = [5, 9, 22, 26, 46, 7, 14, 15, 16, 30]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws['A1'] = f'가견적 산출서  ·  {p.no}'
    ws['A1'].font = Font(bold=True, size=15)
    ws['A2'] = '기존 견적서 단가로 낸 예상 금액입니다. 공급사 견적이 아니며, 실제 견적은 H/W Spec 산정에서 받습니다.'
    ws['A2'].font = Font(italic=True, color='C00000')
    info = [('업무명', p.title), ('고객사·라인', f'{p.line_name} ({p.line_code})' if p.line_code else '-'),
            ('사이트', ' '.join(x for x in (detail.get('site_name'), p.building) if x) or '-'), ('제품', p.product or '-'),
            ('구분', p.kind or '-'), ('PJT 코드', p.pjt_code or '(발급 전)'),
            ('표준사양서', detail.get('standard_label') or '-'),
            ('설비 capa', (f"{detail.get('equip_capa_title')} · 설비 {((detail.get('sizing') or {}).get('totals') or {}).get('equip', 0)}대 · "
                         f"{((detail.get('sizing') or {}).get('totals') or {}).get('tb', 0):,.2f}TB") if detail.get('equip_capa_title') else '-'),
            ('단가 기준', f"{p.get_price_basis_display()} · 예비율 {p.contingency:g}% · 기준일 {str(est.get('made_at', ''))[:10]}"),
            ('실적 보정 가견적', (f"{(detail.get('calibrated') or {}).get('total', 0):,.0f}원 (채택 견적 {(detail.get('calibrated') or {}).get('n')}건 기준, 참고)"
                              if detail.get('calibrated') else '채택 견적이 쌓이면 표시')),
            ('상태', p.get_status_display())]
    r = 4
    for k, v in info:
        ws.cell(r, 1, k).font = Font(bold=True)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        ws.cell(r, 3, v)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=7)
        r += 1
    r += 1
    heads = ['No', '구역', '장비명', '제조사 · 모델', '주요 사양', '수량', '대당 단가', '금액 (공급가)', '단가 상태', '비고']
    for c, h in enumerate(heads, 1):
        x = ws.cell(r, c, h)
        x.font, x.fill, x.border, x.alignment = Font(bold=True), HEAD, BOX, CENTER
    top = r + 1
    r += 1
    for i, row in enumerate(est['rows'], 1):
        it = (p.lines or [])[row['index']] if row['index'] < len(p.lines or []) else {}
        vals = [i, BLOCK_LABEL.get(row['block'], row['block']), row['name'], ' '.join(x for x in (row['maker'], row['model']) if x),
                spec_text(it), row['qty'], row['unit'], row['amount'] or 0, STATE_LABEL.get(row['state'], row['state']), row['note']]
        for c, v in enumerate(vals, 1):
            x = ws.cell(r, c, v)
            x.border = BOX
            x.alignment = RIGHT if c in (6, 7, 8) else (CENTER if c in (1, 2, 9) else LEFT)
            if c in (7, 8):
                x.number_format = WON
        if row['state'] in ('none', 'partial'):
            ws.cell(r, 9).fill = BAD
        elif row['state'] == 'old':
            ws.cell(r, 9).fill = WARN
        r += 1
    bottom = r - 1
    t = est['totals']
    for label, val, formula in (('H/W 소계', t['hw'], None), ('S/W 소계', t['sw'], None),
                                ('공급가 합계', t['supply'], f'=SUM(H{top}:H{bottom})' if bottom >= top else None),
                                (f"예비비 ({p.contingency:g}%)", t['contingency'], None), ('가견적 합계 (VAT 별도)', t['total'], None),
                                ('VAT 10%', t['vat'], None), ('가견적 합계 (VAT 포함)', t['total_vat'], None)):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
        a = ws.cell(r, 1, label)
        a.font, a.alignment, a.fill = Font(bold=True), RIGHT, TOTAL
        b = ws.cell(r, 8, formula or val)
        b.number_format, b.font, b.fill, b.border = WON, Font(bold=True), TOTAL, BOX
        for c in range(1, 11):
            ws.cell(r, c).border = BOX
        r += 1
    cov = est['coverage']
    ws.cell(r + 1, 1, f"단가를 찾은 줄 {cov['found']}/{cov['lines']} ({cov['rate']}%) · 오래된 단가({est.get('old_days', 180)}일 넘음) {cov['old']}줄"
                      f" · 단가 없는 줄 {cov['missing']}줄").font = Font(color='7F7F7F')
    ws.freeze_panes = ws.cell(top, 1)

    # 단가 근거
    w2 = wb.create_sheet('단가 근거')
    for i, w in enumerate([5, 22, 34, 7, 14, 15, 12, 18, 40, 34], 1):
        w2.column_dimensions[get_column_letter(i)].width = w
    heads = ['No', '장비명', '부품', '개수(대당)', '단가', '금액(대당)', '기준일', '공급사', '견적서 내역 / 파일', '찾은 방법']
    for c, h in enumerate(heads, 1):
        x = w2.cell(1, c, h)
        x.font, x.fill, x.border, x.alignment = Font(bold=True), HEAD, BOX, CENTER
    r = 2
    for i, row in enumerate(est['rows'], 1):
        for part in row.get('parts') or []:
            s = part.get('src') or {}
            vals = [i, row['name'], part['name'], part['qty'], part['unit'], part['amount'], s.get('date', ''), s.get('vendor', ''),
                    ' / '.join(x for x in (s.get('desc', ''), s.get('file', '')) if x), part.get('how', '')]
            for c, v in enumerate(vals, 1):
                x = w2.cell(r, c, v)
                x.border = BOX
                x.alignment = RIGHT if c in (4, 5, 6) else LEFT
                if c in (5, 6):
                    x.number_format = WON
            if part['state'] == 'none':
                w2.cell(r, 5).fill = BAD
            elif part['state'] == 'old':
                w2.cell(r, 7).fill = WARN
            r += 1
    w2.freeze_panes = 'A2'

    # 설비 capa · 산정
    sizing = detail.get('sizing') or {}
    w4 = wb.create_sheet('설비 capa')
    for i, w in enumerate([28, 8, 14, 14, 10, 16, 30], 1):
        w4.column_dimensions[get_column_letter(i)].width = w
    w4['A1'] = f"설비 capa: {detail.get('equip_capa_title') or '(고르지 않음)'}"
    w4['A1'].font = Font(bold=True, size=13)
    for c, h in enumerate(['설비 이름', '대수', '1일 데이터(GB)', '보관일', '1대당(GB)', '필요 용량(GB)', '비고'], 1):
        x = w4.cell(3, c, h)
        x.font, x.fill, x.border, x.alignment = Font(bold=True), HEAD, BOX, CENTER
    r = 4
    from .sizing import row_gb
    for row in (p.equip_capa.rows if p.equip_capa_id else []):
        each = row_gb(row)
        for c, v in enumerate([row.get('name'), row.get('count'), row.get('daily'), row.get('days'), each,
                               (row.get('count') or 0) * each, row.get('note')], 1):
            x = w4.cell(r, c, v)
            x.border = BOX
            if c in (5, 6):
                x.number_format = '#,##0.0'
        r += 1
    t = sizing.get('totals') or {}
    w4.cell(r, 1, '합계').font = Font(bold=True)
    w4.cell(r, 2, t.get('equip', 0)).font = Font(bold=True)
    w4.cell(r, 6, t.get('gb', 0)).font = Font(bold=True)
    w4.cell(r, 6).number_format = '#,##0.0'
    r += 2
    w4.cell(r, 1, f"필요 usable {sizing.get('need_usable_tb', 0):,.2f}TB (여유율 {p.margin:g}%)").font = Font(bold=True)
    r += 1
    for c, h in enumerate(['장비', '항목', '지금', '제안', '', '근거'], 1):
        if h:
            x = w4.cell(r, c, h)
            x.font, x.fill, x.border = Font(bold=True), HEAD, BOX
    r += 1
    for it in sizing.get('items') or []:
        for c, v in enumerate([it['name'], '대수' if it['kind'] == 'server' else '디스크 개수(대당)', it['current'], it['suggest'], None, it['text']], 1):
            if v is not None:
                w4.cell(r, c, v).border = BOX
        r += 1
    for n in sizing.get('notes') or []:
        w4.cell(r, 1, n).font = Font(color='7F7F7F')
        r += 1

    # 랙·전력
    w3 = wb.create_sheet('랙·전력 확인')
    for i, w in enumerate([16, 14, 14, 18], 1):
        w3.column_dimensions[get_column_letter(i)].width = w
    w3['A1'] = capa.get('text', '')
    w3['A1'].font = Font(bold=True)
    for c, h in enumerate(['항목', '필요', '남은 capa', '판정'], 1):
        x = w3.cell(3, c, h)
        x.font, x.fill, x.border, x.alignment = Font(bold=True), HEAD, BOX, CENTER
    r = 4
    for row in capa.get('rows') or []:
        for c, v in enumerate([row['label'], f"{row['need']:,} {row['unit']}",
                               '-' if row['free'] is None else f"{row['free']:,} {row['unit']}", row['text']], 1):
            x = w3.cell(r, c, v)
            x.border = BOX
        if row['state'] == 'short':
            w3.cell(r, 4).fill = BAD
        r += 1
    n = capa.get('need') or {}
    w3.cell(r + 1, 1, f"새 장비 {n.get('devices', 0)}대 · 랙 {n.get('racks', 0)}개 분량 (전력은 심의 랙 실장도와 같은 일괄 값)").font = Font(color='7F7F7F')
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def filename(p):
    base = re.sub(r'[^0-9A-Za-z가-힣._ -]+', '', p.title).strip() or 'prespec'
    return f'{p.no}_{base}_가견적산출서.xlsx'
