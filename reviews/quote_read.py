"""견적서 엑셀 읽기 (2026-12-11 강재규)

읽는 양식 (머리줄 P/N | 내 역 | 수량 | 소비자가(단가·합계) | 공급가(단가·합계), 열 위치는 머리줄로 찾음)
- 투비던아이티(HPE) QUOTATION: 서버 묶음 머리 줄(예 'DB 서버' ×2) 아래 P/N 부품 줄. 부품 금액은 **대당**
  (자식 합 = 머리 줄 공급 단가). 구역 머리(A열 빈칸, 예 '스위치')와 '소 계' 줄로 구역을 나눈다.
- 티앤아이(Dell): 묶음 머리 줄(예 'T-ATOMS-DB' ×2) 아래 Base·CPU·Memory·SSD… 줄. 부품 금액은 **묶음 전체**
  (자식 합 = 머리 줄 공급 합계). 머리 줄과 같은 금액을 되풀이하는 상세 줄이 있다 (예 OS 아래 1개분 줄).

묶음 판정: 금액 있는 줄 R 아래 금액 줄을 차례로 더해 R의 공급 합계(또는 공급 단가)와 같아지면 R = 머리.
2단계(머리 + 잎)만 본다. 대당(공급 단가와 합이 같음) 판정은 투비던만. 자식 안에서 다시 묶지 않는다 (Rack 1,000,000 다음 PDU 1,000,000 같은 이웃을 묶지 않게).
금액 합(read_total)에는 머리 줄을 넣지 않고 잎만 넣는다 (대당 줄은 × 묶음 수량).
"""
import re

from openpyxl import load_workbook

from assets.services import ValidationError
from receiving.delivery_forms import _date, _find_header, _key, _num, _rows

__all__ = ['QuoteFormatError', 'quote_sheets', 'read_quote', 'sheet_names']

FORMAT_MSG = '이 견적서 양식은 아직 못 읽습니다. 투비던아이티·티앤아이 견적서 엑셀인지 확인해 주세요.'
TOL = 1.0   # 원 단위 반올림 오차


class QuoteFormatError(ValidationError):
    pass


def _open(fileobj):
    if hasattr(fileobj, 'seek'):
        fileobj.seek(0)
    try:
        return load_workbook(fileobj, data_only=True)
    except Exception:
        raise QuoteFormatError('엑셀 파일을 열 수 없습니다. .xlsx 파일인지, 암호(DRM)가 걸려 있지 않은지 확인해 주세요.')


def sheet_names(fileobj):
    return _open(fileobj).sheetnames


def _text(v):
    return re.sub(r'\s+', ' ', str(v if v is not None else '')).strip()


def _after_colon(t):
    return t.split(':', 1)[1].strip() if ':' in t else ''


def _fmt(rows_before):
    blob = ' '.join(_text(v) for _, vals in rows_before for v in vals.values()).upper()
    if 'QUOTATION' in blob or '투비던' in blob:
        return 'tobedone'
    if 'NO : TNI' in blob or 'NO :TNI' in blob or 'TNITECH' in blob or re.search(r'NO\s*:\s*TNI', blob):
        return 'tni'
    return None


def _meta(fmt, rows_before, rows_after):
    meta = {'vendor': '', 'quote_no': '', 'quote_date': '', 'conditions': {}, 'stated_total': None}
    cond = meta['conditions']
    if fmt == 'tni':
        meta['vendor'] = '티앤아이'
        for _, vals in rows_before:
            for v in vals.values():
                t = _text(v)
                k = _key(t)
                if k.startswith('no') and ':' in t and not meta['quote_no']:
                    meta['quote_no'] = _after_colon(t)
                elif k.startswith('일자') and not meta['quote_date']:
                    meta['quote_date'] = _date(t)
                elif isinstance(v, (int, float)) and meta['stated_total'] is None and v > 0:
                    meta['stated_total'] = float(v)
        for _, vals in rows_after:
            for v in vals.values():
                t = _text(v)
                if '유효기간' in t:
                    cond['유효기간'] = _after_colon(t)
                elif '무상하자' in t or '보증' in t:
                    cond['보증'] = _after_colon(t)
                elif '대금지급' in t or '결제' in t:
                    cond['결제'] = _after_colon(t)
                elif '납기' in t:
                    cond['납기'] = _after_colon(t)
        return meta
    # 투비던: A열 '납품 기한:' 등 + 옆 칸 값, E열 'Date :' + 옆 칸 값
    names = {'납품기한': '납기', '결제조건': '결제', '유효일자': '유효기간'}
    for _, vals in rows_before:
        cells = sorted(vals.items())
        for j, (col, v) in enumerate(cells):
            t = _text(v)
            k = _key(t)
            nxt = cells[j + 1][1] if j + 1 < len(cells) else None
            if k.startswith('상호') and not meta['vendor']:
                meta['vendor'] = re.sub(r'\(주\)|㈜|주식회사', '', _after_colon(t)).strip()
            elif k == 'date' and not meta['quote_date']:
                meta['quote_date'] = _date(nxt)
            elif k.startswith('합계금액') and isinstance(nxt, (int, float)) and nxt > 0:
                meta['stated_total'] = float(nxt)
            else:
                for prefix, name in names.items():
                    if k.startswith(prefix) and nxt not in (None, ''):
                        cond[name] = _text(nxt)
    return meta


def _is_stop(t):
    k = _key(t)
    return k.startswith('소계') or k.startswith('총공급가') or k.startswith('합계')


def quote_sheets(fileobj):
    """견적서로 읽을 수 있는 시트 이름 (한 파일에 안이 여러 개일 때 고르게)"""
    wb = _open(fileobj)
    out = []
    for ws in wb.worksheets:
        try:
            _read_sheet(ws)
            out.append(ws.title)
        except QuoteFormatError:
            pass
    return out


def _find_sheet(wb, sheet):
    """시트 이름 찾기. 똑같은 이름이 먼저, 없으면 앞뒤·연속 공백을 무시하고 하나로 정해질 때만 (업체 파일 예 '케이스 2      ')"""
    if sheet in wb.sheetnames:
        return sheet
    same = [n for n in wb.sheetnames if _text(n) == _text(sheet)]
    if len(same) == 1:
        return same[0]
    if same:
        raise QuoteFormatError(f"'{sheet}' 시트가 공백만 다른 이름으로 {len(same)}개 있습니다. 엑셀에서 시트 이름을 다르게 바꿔 주세요.")
    raise QuoteFormatError(f"'{sheet}' 시트가 없습니다. (이 파일의 시트: {', '.join(_text(n) for n in wb.sheetnames[:8])})")


def read_quote(fileobj, sheet=None):
    """sheet를 안 주면 읽을 수 있는 첫 시트 (심의 사양 시트 등 견적서가 아닌 시트는 건너뜀)"""
    wb = _open(fileobj)
    if sheet:
        return _read_sheet(wb[_find_sheet(wb, sheet)])
    for ws in wb.worksheets:
        try:
            return _read_sheet(ws)
        except QuoteFormatError:
            continue
    raise QuoteFormatError(FORMAT_MSG)


def _read_sheet(ws):
    rows = _rows(ws)
    hi, cols = _find_header(rows, {'pn': ('pn',), 'desc': ('내역',), 'qty': ('수량',), 'supply': ('공급가',)})
    if hi is None:
        raise QuoteFormatError(FORMAT_MSG)
    fmt = _fmt(rows[:hi])
    if not fmt:
        raise QuoteFormatError(FORMAT_MSG)
    c_pn, c_desc, c_qty, c_su = cols['pn'], cols['desc'], cols['qty'], cols['supply']
    c_st, c_lu, c_lt = c_su + 1, c_su - 2, c_su - 1   # 공급 합계, 소비자 단가·합계

    # 1) 줄 모으기 (머리줄 아래 '단가/합계' 줄은 건너뜀). 끝: 티앤아이 첫 '소 계', 투비던 '총 공급가'
    raw, tail = [], []
    body = rows[hi + 1:]
    for i, (r, vals) in enumerate(body):
        a, b = _text(vals.get(c_pn)), _text(vals.get(c_desc))
        if not a and not b:
            if any(_key(v) in ('단가', '합계') for v in vals.values()):
                continue
            continue
        if _is_stop(a) or _is_stop(b):
            if fmt == 'tni' or _key(a or b).startswith('총공급가'):
                tail = body[i:]
                break
            raw.append({'stop': True})
            continue
        if b.startswith('※') or a.startswith('※'):
            tail = body[i:]
            break
        amount = _num(vals.get(c_st))
        raw.append({'row': r, 'label': a, 'part_no': a, 'desc': b, 'qty': _num(vals.get(c_qty)),
                    'unit_supply': _num(vals.get(c_su)), 'amount_supply': amount,
                    'unit_list': _num(vals.get(c_lu)), 'amount_list': _num(vals.get(c_lt)),
                    'group': None, 'per_unit': False, 'head': False, 'note': not amount})

    # 2) 묶음 판정 (2단계)
    groups, lines = [], []
    i, prev_labeled = 0, None
    while i < len(raw):
        ln = raw[i]
        if ln.get('stop'):
            i += 1
            continue
        if ln['note']:
            lines.append(ln)
            i += 1
            continue
        g_amt, f_amt = ln['amount_supply'], ln['unit_supply']
        cum, end, per_unit, j = 0.0, None, False, i + 1
        f_end = None
        while j < len(raw) and not raw[j].get('stop'):
            if not raw[j]['note']:
                cum += raw[j]['amount_supply']
                if abs(cum - g_amt) < TOL:
                    end = j
                    break
                if fmt == 'tobedone' and f_amt and f_end is None and abs(cum - f_amt) < TOL and abs(f_amt - g_amt) >= TOL:
                    f_end = j
                if cum > max(g_amt, f_amt or 0) + TOL:
                    break
            j += 1
        if end is None and f_end is not None:
            end, per_unit = f_end, True
        if end is not None:
            key = len(groups)
            kids = raw[i + 1:end + 1]
            has_cpu = any(_key(k['label']) == 'cpu' or re.search(r'XEON|EPYC|PROCESSOR', k['desc'].upper())
                          for k in kids if not k['note'])
            kind = 'server' if has_cpu else ('section' if not ln['label'] else 'item')
            groups.append({'key': key, 'label': ln['label'], 'desc': ln['desc'], 'qty': ln['qty'] or 1, 'kind': kind})
            ln.update(group=key, head=True)
            lines.append(ln)
            for k in kids:
                k['group'] = key   # 구역(section) 자식도 구역 번호를 갖되, 매핑은 줄마다 따로 (QuoteGroup.kind)
                k['per_unit'] = per_unit and not k['note']
                lines.append(k)
            i = end + 1
            prev_labeled = None
            continue
        # 잎 줄. 티앤아이 되풀이 상세 줄: A열 빈칸·수량 1·금액 = 바로 위 A열 있는 줄의 공급 단가
        if (fmt == 'tni' and not ln['label'] and (ln['qty'] or 0) == 1 and prev_labeled
                and prev_labeled['unit_supply'] and abs(ln['amount_supply'] - prev_labeled['unit_supply']) < TOL):
            ln['note'] = True
        elif ln['label']:
            prev_labeled = ln
        lines.append(ln)
        i += 1

    def counted(ln):
        if ln['head'] or ln['note']:
            return 0.0
        if ln['per_unit']:
            return ln['amount_supply'] * groups[ln['group']]['qty']
        return ln['amount_supply']

    read_total = round(sum(counted(ln) for ln in lines), 2)
    meta = _meta(fmt, rows[:hi], tail)
    if fmt == 'tobedone' and meta['stated_total'] is None:
        # '합계 금액' 칸이 비어 있으면 업체가 적은 묶음·구역 금액(머리 줄과 묶음 밖 줄)의 합
        meta['stated_total'] = round(sum(ln['amount_supply'] for ln in lines
                                         if not ln['note'] and (ln['head'] or ln['group'] is None)), 2)
    for ln in lines:
        ln.pop('stop', None)
        ln['part_no'] = ln['part_no'].strip()
    return {'fmt': fmt, 'sheet': ws.title, 'meta': meta, 'groups': groups, 'lines': lines, 'read_total': read_total}
