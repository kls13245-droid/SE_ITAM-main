"""납품확인서 엑셀·PDF 양식 읽기 (2026-12-09, 강민수 님이 준 양식)

읽는 양식 (머리줄 글자로 알아본다 — 열 순서·위치가 달라도 된다)
- Dell 「장비 납품 및 설치 확인서」 엑셀: 품명 / 세부 내용(▶ 줄 = 부품, 그 옆 칸 = 부품 수량) / 수량 / Services Tag / 비고
- 같은 양식의 PDF: 글자가 놓인 가로 위치로 열을 나눈다 (글자만 뽑으면 수량·태그가 섞여서)
- 견적서 엑셀 (투비던아이티 QUOTATION): P/N / 내역 / 수량. 서버 요약 줄 아래에 P/N 부품 줄, 「소 계」에서 끝
- 그 밖의 엑셀: 머리줄에 품명(또는 모델)과 수량이 있는 한 줄 = 한 품목 표

결과는 delivery_pdf.parse_lines 와 같은 모양 ({'meta', 'groups'}) + 'format'(알아본 양식 이름).
"""
import io
import re
from datetime import date, datetime

from .delivery_pdf import UnknownFormat, _PARTNO, _storage_specs, server_model, specs_from_parts
from .delivery_pdf import to_items as _to_items

__all__ = ['read_xlsx', 'read_pdf', 'parse_dell_words', 'to_items', 'UnknownFormat']

XLSX_UNKNOWN = ('이 엑셀 양식은 아직 못 읽습니다. 머리줄에 품명(또는 모델)과 수량 칸이 있는지 확인해 주세요. '
                '자주 쓰는 양식이면 견본을 주시면 읽도록 추가하겠습니다.')
XLS_OLD = '옛 엑셀 형식(.xls)은 읽지 못합니다. 엑셀에서 「다른 이름으로 저장」 → .xlsx 로 저장한 뒤 올려 주세요.'

DELL_MAKER_WORDS = ('POWEREDGE', 'UNITY', 'POWERSTORE', 'POWERVAULT', 'POWERSWITCH', 'EMC')


def _key(v):
    """머리줄 글자 비교용: 공백·기호 빼고 소문자 ('품     명' → '품명', "Q'TY" → 'qty')"""
    return re.sub(r"[\s'·.\-_/():]", '', str(v or '')).lower()


def _num(v):
    if v is None or v == '':
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(?:ea|EA|대|개|식|set|SET)?\s*', str(v))
    return float(m.group(1)) if m else None


def _date(v):
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    m = re.search(r'(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})', str(v or ''))
    return f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}' if m else ''


def _block(text):
    up = text.upper()
    if '스토리지' in text or 'STORAGE' in up or any(w in up for w in ('UNITY', 'POWERSTORE', 'POWERVAULT', 'NETAPP', 'ME5')):
        return 'storage'
    if '서버' in text or 'SERVER' in up and not any(w in up for w in ('LINUX', 'WINDOWS', 'EDITION')):
        return 'server'
    if 'KVM' in up:
        return 'etc'
    if any(w in up for w in ('SWITCH',)) or any(w in text for w in ('스위치', '스위칭')):
        return 'nw'
    return 'etc'


def _serials(v):
    return [s.strip() for s in re.split(r'[\n,;/]+', str(v or '')) if s.strip() and s.strip() not in ('-', '–')]


def _group(name, block, model, qty, parts, serials, summary='', part_no=''):
    g = {'name': name, 'block': block, 'summary': summary, 'model': model, 'qty': int(qty or 0),
         'parts': parts, 'serials': serials, 'part_no': part_no}
    if block == 'server':
        g['specs'] = specs_from_parts(parts)
    elif block == 'storage':
        g['specs'] = _storage_specs(parts) or _drive_specs(parts)
    else:
        g['specs'] = {}
    return g


def _drive_specs(parts):
    """Dell 스토리지 부품 줄 ('D4 6TB NLSAS 15X3.5 DRIVE', 수량 7) → {'디스크': '6TB NLSAS × 7'}"""
    disks = {}
    for p in parts:
        up = p['name'].upper()
        # 'D4 SYSPACK 4X400GB FLASH SSD' = 400GB SSD 4개, 'Unity 400GB FAST CACHE SSD' × 3 도 디스크 (2026-12-18)
        m = re.search(r'\b(\d+)\s*X\s*(\d+(?:\.\d+)?)\s*(TB|GB)\b', up)
        per = int(m.group(1)) if m else 1
        m = (re.search(r'(\d+(?:\.\d+)?)\s*(TB|GB)\b', up[m.start(2) - 0:]) if m else
             re.search(r'\b(\d+(?:\.\d+)?)\s*(TB|GB)\b', up))
        if not m or not any(w in up for w in ('DRIVE', 'SSD', 'HDD', 'FLASH')):
            continue
        kind = 'NVME' if 'NVME' in up else ('SSD' if ('SSD' in up or 'FLASH' in up) and 'NLSAS' not in up else
                                            next((k for k in ('NLSAS', 'SAS', 'SATA', 'HDD') if k in up), ''))
        label = f'{m.group(1)}{m.group(2)} {"NVMe" if kind == "NVME" else kind}'.strip()
        disks[label] = disks.get(label, 0) + float(p.get('qty') or 1) * per
    return {'디스크': ', '.join(f'{k} × {int(v) if v.is_integer() else v}' for k, v in disks.items())} if disks else {}


def _split_dell_head(text):
    """'PowerEdge R660 Server - DM' → (이름 'DM', 모델 'PowerEdge R660')
    'PowerEdge R660 Server [T1-DAQ25-M]' → (이름 'T1-DAQ25-M', 모델 'PowerEdge R660') (2026-12-18 티엔아이)"""
    text = re.sub(r'\s+', ' ', text).strip()
    br = re.search(r'\[([^\]]+)\]\s*$', text)
    if br and ' - ' not in text:
        return br.group(1).strip(), re.sub(r'\s+Server\b', '', text[:br.start()], flags=re.I).strip()
    head, _, role = text.partition(' - ')
    model = re.sub(r'\s+Server\b', '', head, flags=re.I).strip()
    return (role.strip() or text), model or text


def to_items(parsed):
    items = _to_items(parsed)
    for it in items:
        if not it['maker'] and any(w in (it['model'] or '').upper() for w in DELL_MAKER_WORDS):
            it['maker'] = 'Dell'
        if not it['maker'] and (it['model'] or '').upper().startswith('ARUBA'):
            it['maker'] = 'Aruba'
    return items


# ---------------------------------------------------------------------------
# 엑셀
# ---------------------------------------------------------------------------
def _rows(ws):
    """시트 → [(행 번호, {열 번호: 값})] (빈 행은 뺌). 아주 긴 빈 꼬리는 읽지 않는다."""
    out, empty = [], 0
    for r in ws.iter_rows():
        vals = {c.column: c.value for c in r if c.value not in (None, '') and str(c.value).strip() != ''}
        if vals:
            out.append((r[0].row, vals))
            empty = 0
        else:
            empty += 1
            if empty > 200 and out:
                break
    return out


def _find_header(rows, want):
    """머리줄 찾기: want = {이름: (열쇠 후보…)} 를 모두 가진 첫 줄 → (줄 위치, {이름: 열 번호})"""
    for i, (_, vals) in enumerate(rows[:60]):
        cols = {}
        for col, v in vals.items():
            k = _key(v)
            for name, keys in want.items():
                if name not in cols and any(k == x or k.startswith(x) for x in keys):
                    cols[name] = col
        if all(n in cols for n in want if not n.startswith('?')):
            return i, cols
    return None, None


def _meta_from_rows(rows):
    meta = {'vendor': '', 'received_on': '', 'title': ''}
    for _, vals in rows[:20]:
        cells = list(vals.items())
        for j, (col, v) in enumerate(cells):
            k = _key(v)
            text = str(v)
            if not meta['vendor'] and ('상호' in k or '납품업체' in k):
                after = text.split(':', 1)[1] if ':' in text else (str(cells[j + 1][1]) if j + 1 < len(cells) else '')
                meta['vendor'] = re.sub(r'\(주\)|㈜|주식회사', '', after).strip()
            if not meta['received_on'] and (k.startswith('납품일') or k in ('date', '일자', '날짜')):
                nxt = cells[j + 1][1] if j + 1 < len(cells) else ''
                meta['received_on'] = _date(text.split(':', 1)[1] if ':' in text and _date(text) else nxt)
    return meta


def _dell_xlsx(rows, hi, cols):
    """Dell 장비 납품 및 설치 확인서"""
    c_name, c_det, c_qty = cols['name'], cols['detail'], cols['qty']
    c_tag = cols.get('?tag')
    # ▶ 줄: 세부 내용 칸에 ▶, 다음 칸에 부품 이름, 그 다음 칸에 부품 수량
    groups, cur = [], None
    for _, vals in rows[hi + 1:]:
        det = str(vals.get(c_det, '')).strip()
        if det == '▶' or det.startswith('▶'):
            if cur is None:
                continue
            text = det.lstrip('▶').strip() or str(vals.get(c_det + 1, '')).strip()
            q = _num(vals.get(c_det + 2))
            if text:
                cur['parts'].append({'part_no': '', 'name': text, 'qty': q if q is not None else 1, 'serial': ''})
            continue
        qty = _num(vals.get(c_qty))
        if not det or qty is None:
            continue
        label = re.sub(r'\s+', ' ', str(vals.get(c_name, '') or '')).strip()
        cur = {'label': label, 'head': det, 'qty': qty, 'parts': [],
               'serials': _serials(vals.get(c_tag)) if c_tag else []}
        groups.append(cur)
    return [_dell_group(g['label'], g['head'], g['qty'], g['parts'], g['serials']) for g in groups]


MAKER_LABELS = ('ARUBA', 'CISCO', 'DELL', 'HPE', 'HP', 'NETAPP', 'ARISTA', 'ATEN', 'POWEREDGE', 'POWERVAULT', 'UNITY',
                'JUNIPER', 'HUAWEI', 'LENOVO', 'EMC')
GENERIC_LABELS = ('STORAGE', '스토리지', 'SAN', 'NW', 'SWITCH', '스위치', 'NETWORK')
NW_WORDS = ('MDS', 'DCS-', 'ARISTA', 'NEXUS', 'CATALYST', 'S5224', 'S5248', 'S4148', 'Z9264', 'N3248', 'SWITCH')


def _dell_group(label, head, qty, parts, serials):
    block = _block(f'{label} {head}')
    lab_up = label.upper()
    if lab_up in ('OS', 'SW', 'S/W') or any(w in head.upper() for w in ('ROSEHA', 'WINDOWS', 'RHEL', 'VMWARE')):
        block = 'license'   # 심의 License 구역과 맞춤 (2026-12-18)
    elif block != 'server' and (any(w in head.upper() for w in NW_WORDS) or re.search(r'-(L2|L3|SAN|SW)\b', lab_up)):
        block = 'nw'
    if block == 'server':
        name, model = _split_dell_head(head)
        # 품명 칸 모델이 더 자세하면 그걸로 ('PowerEdge R660xs Server' 칸 + 'PowerEdge R660 Server [..-CLIP]' 머리)
        lm = re.search(r'\b([RTXC]\d{3,4}[A-Za-z]{0,3})\b', label)
        hm = re.search(r'\b([RTXC]\d{3,4}[A-Za-z]{0,3})\b', model)
        if lm and hm and lm.group(1).upper() != hm.group(1).upper() and lm.group(1).upper().startswith(hm.group(1).upper()):
            model = model.replace(hm.group(1), lm.group(1))
    elif label.upper() in ('OS', 'SW', 'S/W', 'RACK', 'KVM') or \
            (label and block in ('nw', 'storage', 'license') and label.upper() not in GENERIC_LABELS
             and label.split()[0].upper() not in MAKER_LABELS):
        name, model = label, re.sub(r'\s+', ' ', head).strip()   # 품명 칸 이름(T1-DAQ25-SAN 등)을 장비명으로
        if block == 'storage':
            model = _full_storage_model(model, parts)
    else:
        name = model = re.sub(r'\s+', ' ', head).strip()
        if block == 'storage':
            model = _full_storage_model(model, parts)
    return _group(name, block, model, qty, parts, serials)


def _full_storage_model(model, parts):
    """머리 'Unity 380' + 첫 부품 'Unity XT 380 DPE 25x2.5 …' → 'Unity XT 380' (부품 줄의 온전한 이름)"""
    model = re.sub(r'\s*\*\s*\d+\s*ea\s*$', '', model, flags=re.I).strip()   # 'Unity 380 * 1ea' → 'Unity 380'
    toks = model.split()
    best = model
    for p in parts[:3]:
        words = p['name'].split()
        if not toks or not words or words[0].upper() != toks[0].upper():
            continue
        up = [w.upper() for w in words]
        if all(t.upper() in up for t in toks):
            cand = ' '.join(words[:up.index(toks[-1].upper()) + 1])
            if len(cand) > len(best):   # 'Unity XT 380 DPE …' 처럼 더 온전한 이름
                best = cand
    return best


def _quote_xlsx(rows, hi, cols):
    """견적서: 서버 요약 줄(P/N 칸에 이름) 아래 P/N 부품 줄들, 「소 계」에서 끝. 서버 아닌 부품은 줄마다 한 품목."""
    c_pn, c_desc, c_qty = cols['pn'], cols['desc'], cols['qty']
    groups, head = [], None
    for _, vals in rows[hi + 1:]:
        pn = str(vals.get(c_pn, '') or '').strip()
        desc = re.sub(r'\s+', ' ', str(vals.get(c_desc, '') or '')).strip()
        qty = _num(vals.get(c_qty))
        if _key(pn).startswith('소계') or _key(pn).startswith('총공급가') or _key(pn).startswith('합계'):
            head = None
            continue
        if not desc or desc.startswith('**'):
            continue
        is_part = bool(_PARTNO.match(pn.replace(' ', '')))
        if not is_part and pn and qty is not None:
            if _block(desc) == 'server' or re.match(r'^(DL|ML|R)\d', desc, re.I):
                # 서버 요약 줄 ('LLM' | 'DL380gen12 16core …' | 1) → 아래 P/N 줄이 이 서버의 부품
                head = {'name': pn, 'summary': desc, 'qty': qty, 'parts': [], 'model': '', 'part_no': ''}
                groups.append(head)
            else:
                # 스위치·KVM 같은 한 줄 품목 ('24포트' | 'Dell EMC 스위치 S5224F-ON …' | 1)
                head = None
                groups.append({'single': True, 'name': pn, 'row': {'part_no': '', 'name': desc, 'qty': qty, 'serial': ''}})
            continue
        if not is_part and not pn and head is None:
            continue   # 'SW'·'랙 옵션' 같은 묶음 머리 줄, 번호 없는 부속 줄
        if qty is None:
            continue
        row = {'part_no': pn.strip(), 'name': desc, 'qty': qty, 'serial': ''}
        if head is not None:
            head['parts'].append(row)
            up = desc.upper()
            if not head['model'] and ('CONFIGURE-TO-ORDER' in up or re.search(r'\b(DL|ML)\d{3}\s+GEN', up)):
                head['model'], head['part_no'] = server_model(desc), row['part_no']
        else:
            groups.append({'single': True, 'row': row})
    out = []
    for g in groups:
        if g.get('single'):
            r = g['row']
            m = re.search(r'\b[A-Z]{1,4}\d{3,5}[A-Z]{0,3}(?:-[A-Z0-9]{1,6})*\b', r['name'])
            model = m.group(0) if m and _block(r['name']) == 'nw' else r['name']
            out.append(_group(g.get('name') or r['name'], _block(r['name']), model, r['qty'], [r], [], part_no=r['part_no']))
        else:
            out.append(_group(g['name'], 'server', g['model'] or server_model(g['summary']), g['qty'], g['parts'], [],
                              summary=g['summary'], part_no=g['part_no']))
    return out


def _flat_xlsx(rows, hi, cols):
    c_name, c_model, c_qty, c_sn = cols.get('?name'), cols.get('?model'), cols['qty'], cols.get('?sn')
    out = []
    for _, vals in rows[hi + 1:]:
        qty = _num(vals.get(c_qty))
        name = re.sub(r'\s+', ' ', str(vals.get(c_name, '') or '')).strip() if c_name else ''
        model = re.sub(r'\s+', ' ', str(vals.get(c_model, '') or '')).strip() if c_model else ''
        if qty is None or not (name or model):
            continue
        out.append(_group(name or model, _block(f'{name} {model}'), model or name, qty, [],
                          _serials(vals.get(c_sn)) if c_sn else []))
    return out


FORMS = [
    ('Dell 장비 납품 및 설치 확인서 (엑셀)', _dell_xlsx,
     {'name': ('품명',), 'detail': ('세부내용',), 'qty': ('수량', 'qty'), '?tag': ('servicestag', 'servicetag', 'sn')}),
    ('견적서 (P/N · 내역 · 수량)', _quote_xlsx,
     {'pn': ('pn', 'partno', 'productid'), 'desc': ('내역', 'description', 'modelname', '품명'), 'qty': ('수량', 'qty')}),
    ('일반 표 (품명·모델·수량)', _flat_xlsx,
     {'qty': ('수량', 'qty'), '?name': ('품명', '품목', '제품명', '장비명', '구분', '내역'),
      '?model': ('모델', 'model', 'modelname'), '?sn': ('sn', 'servicetag', 'serial', '시리얼', '일련번호')}),
]


def read_xlsx(fileobj):
    import openpyxl
    data = fileobj.read() if hasattr(fileobj, 'read') else fileobj
    if data[:4] == b'\xd0\xcf\x11\xe0':
        raise UnknownFormat(XLS_OLD)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception:
        raise UnknownFormat(XLSX_UNKNOWN)
    sheets = [_rows(ws) for ws in wb.worksheets]
    for label, reader, want in FORMS:
        groups, meta = [], None
        for rows in sheets:
            hi, cols = _find_header(rows, want)
            if hi is None:
                continue
            if reader is _flat_xlsx and not (cols.get('?name') or cols.get('?model')):
                continue
            got = reader(rows, hi, cols)
            if got:
                groups += got
                meta = meta or _meta_from_rows(rows)
            if reader is _flat_xlsx and groups:
                break        # 일반 표는 첫 표만 (요약 시트 등이 겹치지 않게)
        if groups:
            return {'meta': meta, 'groups': groups, 'format': label}
    raise UnknownFormat(XLSX_UNKNOWN)


# ---------------------------------------------------------------------------
# Dell 납품·설치 확인서 PDF (글자 위치로 열 나누기)
# ---------------------------------------------------------------------------
def _lines(words, tol=2.5):
    out = []
    for w in sorted(words, key=lambda w: (w['top'], w['x0'])):
        if out and abs(out[-1][0] - w['top']) <= tol:
            out[-1][1].append(w)
        else:
            out.append([w['top'], [w]])
    return [sorted(ws, key=lambda w: w['x0']) for _, ws in out]


def parse_dell_words(pages):
    """pages = [[{'text','x0','x1','top'}, …] (쪽마다)] → {'meta','groups','format'}"""
    words = [w for page in pages for w in page]
    head = None
    for ln in _lines(pages[0] if pages else []):
        texts = [w['text'] for w in ln]
        if '수량' in texts and any(t.startswith('Service') for t in texts):
            head = ln
            break
    if not head:
        raise UnknownFormat()
    x_qty = next(w['x0'] for w in head if w['text'] == '수량')
    x_tag = next(w['x0'] for w in head if w['text'].startswith('Service'))
    x_note = next((w['x0'] for w in head if w['text'] == '비' and w['x0'] > x_tag), x_tag + 60)
    head_top = head[0]['top']
    meta = {'vendor': '', 'received_on': '', 'title': ''}
    for ln in _lines(words):
        joined = ''.join(w['text'] for w in ln)
        if not meta['received_on'] and '납품일자' in joined:
            meta['received_on'] = _date(' '.join(w['text'] for w in ln))
        if '납품업체' in joined and not meta['vendor']:
            meta['vendor'] = re.sub(r'납품업체|\(주\)|㈜|설치장소', '', joined).strip()
    # 납품업체 이름이 다음 줄에 있는 경우
    lines_all = _lines(pages[-1]) if pages else []
    for i, ln in enumerate(lines_all):
        if ''.join(w['text'] for w in ln).startswith('납품업체') and i + 1 < len(lines_all):
            nxt = ''.join(w['text'] for w in lines_all[i + 1] if w['x0'] < 330)
            meta['vendor'] = re.sub(r'\(주\)|㈜', '', nxt).strip() or meta['vendor']
            break
    body = [ln for ln in _lines(pages[0]) if ln[0]['top'] > head_top + 3]
    for page in pages[1:]:
        body += _lines(page)
    # 세부 내용 칸이 시작하는 위치: ▶ 가 놓인 곳
    arrows = [w['x0'] for ln in body for w in ln if w['text'].startswith('▶')]
    if not arrows:
        raise UnknownFormat()
    x_det = min(arrows)
    groups, cur, part = [], None, None
    for ln in body:
        name_ws = [w for w in ln if w['x0'] < x_det - 8]
        det_ws = [w for w in ln if x_det - 8 <= w['x0'] < x_qty - 20]
        sub_ws = [w for w in ln if x_qty - 20 <= w['x0'] < x_qty - 2]
        qty_ws = [w for w in ln if x_qty - 2 <= w['x0'] < x_tag - 5]
        tag_ws = [w for w in ln if x_tag - 5 <= w['x0'] < x_note - 15]   # 비고 칸 글자(예: 'SCS DAQ25')는 빼고
        det = ' '.join(w['text'] for w in det_ws).strip()
        if det and det.startswith('-') and cur is not None and not cur['parts']:
            # 묶음 머리 아래 '- 4TB NL-SAS * 27ea …' 요약 줄은 새 묶음이 아니라 요약 (2026-12-18 티엔아이 스토리지·SAN)
            cur['summary'] = f"{cur.get('summary', '')} {det}".strip()
            cur['label'] += [w['text'] for w in name_ws]
            for w in qty_ws:
                q = _num(w['text'])
                if q is not None and cur['qty'] is None:
                    cur['qty'] = q
            continue
        if det and not det.startswith('▶') and abs(det_ws[0]['x0'] - x_det) <= 3:
            cur = {'label': [], 'head': det, 'qty': None, 'parts': [], 'serials': []}
            groups.append(cur)
            part = None
        elif det.startswith('▶') and cur is not None:
            part = {'part_no': '', 'name': det.lstrip('▶').strip(), 'qty': None, 'serial': ''}
            cur['parts'].append(part)
        elif det and part is not None:      # ▶ 다음 줄로 넘어간 부품 이름
            part['name'] = f"{part['name']} {det}".strip()
        if cur is None:
            continue
        cur['label'] += [w['text'] for w in name_ws]
        for w in sub_ws:
            q = _num(w['text'])
            if q is not None and part is not None and part['qty'] is None:
                part['qty'] = q
        for w in qty_ws:
            q = _num(w['text'])
            if q is not None and cur['qty'] is None:
                cur['qty'] = q
        cur['serials'] += [s for w in tag_ws for s in _serials(w['text'])]
    out = []
    for g in groups:
        if g['qty'] is None:
            continue
        for p in g['parts']:
            if p['qty'] is None:
                p['qty'] = 1
        g['parts'] = [p for p in g['parts'] if p['name']]
        label = ' '.join(dict.fromkeys(' '.join(g['label']).split())).strip()   # 쪽이 넘어가 같은 품명이 두 번 → 한 번
        label = label.split()[0] if label.split() and label.split()[0].upper() in ('OS', 'SW', 'RACK', 'STORAGE') else label
        grp = _dell_group(label, g['head'], g['qty'], g['parts'], g['serials'])
        grp['summary'] = g.get('summary', '')
        out.append(grp)
    if not out:
        raise UnknownFormat()
    return {'meta': meta, 'groups': out, 'format': 'Dell 장비 납품 및 설치 확인서 (PDF)'}


def read_pdf(fileobj):
    """PDF: 투비던아이티형이면 그 규칙으로, 아니면 Dell 납품·설치 확인서로 읽어 본다."""
    import pdfplumber
    from . import delivery_pdf
    data = fileobj.read() if hasattr(fileobj, 'read') else fileobj
    try:
        parsed = delivery_pdf.parse_lines(delivery_pdf.pdf_lines(io.BytesIO(data)))
        parsed['format'] = '물품납품 인수 확인서 (투비던아이티형 PDF)'
        return parsed
    except UnknownFormat:
        pass
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = [p.extract_words(x_tolerance=1.5) for p in pdf.pages]
    except Exception:
        raise UnknownFormat()
    if not any(pages):   # 글자가 없는 스캔본 → 글자 읽기(OCR) (2026-12-18)
        return read_scanned_pdf(data)
    return parse_dell_words(pages)


def read_scanned_pdf(data):
    """스캔본 납품확인서 (투비던아이티 「물품납품(설치) 인수 확인서」 표) → parse_lines 결과 + 경고"""
    from . import delivery_ocr, delivery_pdf
    lines, top, kor = delivery_ocr.pdf_lines(data)
    try:
        parsed = delivery_pdf.parse_lines(lines)
    except UnknownFormat:
        raise UnknownFormat('스캔본 PDF 의 글자를 읽었지만 아는 양식(PRODUCT ID · MODEL NAME · Q\'TY 표)이 아닙니다. '
                            'PDF 내용을 「붙여넣기」로 넣어 주세요.')
    parsed['meta'] = _ocr_meta(top) or parsed['meta']
    parsed['format'] = '물품납품 인수 확인서 (투비던아이티형 스캔본 · 글자 읽기)'
    parsed['warnings'] = ['스캔본이라 글자를 읽어(OCR) 넣었습니다. 모델·수량을 원본과 한 번 대조해 주세요.',
                          'S/N 은 손글씨라 읽지 않았습니다. 확정 뒤 입고 장비에서 넣어 주세요.']
    if not kor:
        parsed['warnings'].append('서버에 한글 글자 읽기(tesseract-langpack-kor)가 없어 묶음 이름(한글)이 깨질 수 있습니다.')
    for g in parsed['groups']:   # 손글씨 S/N 은 쓰지 않는다
        g['serials'] = []
    return parsed


def _ocr_meta(top):
    """스캔본 머리 글 → 납품업체·납품일·건명 ('납 품 일 : 2026년 05월 06일' 이 '20264 052 06일' 로 읽혀도)"""
    meta = {'vendor': '', 'received_on': '', 'title': ''}
    text = '\n'.join(top)
    if '투비던' in text or 'be done' in text.lower() or 'tobedone' in text.lower():
        meta['vendor'] = '투비던아이티'
    m = (re.search(r'(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일', text)
         or re.search(r'(20\d{2})[\d년]?\s*(\d{1,2})[\d월]?\s*(\d{1,2})\s*일', text))   # '년'·'월' 을 숫자로 읽은 경우
    if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31:
        meta['received_on'] = f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}'
    m = re.search(r'건\s*명\s*[:：]\s*(.+)', text)
    if m:
        meta['title'] = m.group(1).strip()
    return meta if any(meta.values()) else None
