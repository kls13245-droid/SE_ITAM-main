"""Parts 정보 파일 읽기 (2026-12-15 박동인, 샘플: 20261203_천안S-PKG연구소_DM25_PARTS_정보.xlsx)

양식 (공급사 납품 Parts 정보):
  머리글 1줄: 고객사 | 제품 | Server, Storage, L2, SAN, Rack | SSD/HDD | CPU | Memory   (묶음마다 4칸 병합)
  머리글 2줄:                 | 제조사 | Part_No | Model | S/N | 제조사 | Part_No | Model | S/N | …
  장비 1대 = '제품' 칸이 병합된 여러 줄. 첫 묶음(Server…)이 장비 자체, 나머지 묶음은 부품.
  부품 수량 = S/N 개수 (줄마다 하나씩, 또는 한 칸에 줄바꿈으로 여러 개). S/N이 없으면 1.
머리글 글자로 칸 위치를 찾으므로 묶음 순서·개수가 달라도 읽는다 (예: GPU·NIC 묶음 추가).
PDF·CSV 등 표로 읽지 못하는 파일은 글자만 꺼내 장비 이름·S/N이 나오는지로 짝짓기만 한다 (text_of).
"""
import io
import re

from assets.services import ValidationError

SUB_KEYS = {'제조사': 'maker', 'part_no': 'part_no', 'partno': 'part_no', 'part no': 'part_no', 'p/n': 'part_no',
            'model': 'model', '모델': 'model', 's/n': 'sn', 'sn': 'sn', 'serial': 'sn', '시리얼': 'sn'}
DEVICE_GROUP_HINT = ('server', 'storage', 'l2', 'san', 'rack', '장비')


def _s(v):
    return '' if v is None else str(v).strip()


def _serials(v):
    return [x.strip() for x in re.split(r'[\n\r,;/]+', _s(v)) if x.strip()]


def _merged_value(ws):
    """병합 칸은 왼쪽 위 칸 값만 있으므로, 병합 범위의 모든 칸이 같은 값을 보도록 표를 만든다.
    단 S/N 칸은 병합돼도 값 하나이므로 첫 칸만 쓰도록 'top' 표시를 남긴다."""
    top = {}
    for rng in ws.merged_cells.ranges:
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                top[(r, c)] = (rng.min_row, rng.min_col)
    return top


def read_parts_xlsx(data):
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception:
        raise ValidationError('엑셀 파일을 열 수 없습니다.')
    devices, meta = [], {}
    for ws in wb.worksheets:
        devices += _read_sheet(ws, meta)
    if not devices:
        raise ValidationError("Parts 정보 표를 찾지 못했습니다. ('제조사 · Part_No · Model · S/N' 머리글이 있는 표)")
    return {'meta': meta, 'devices': devices}


def _read_sheet(ws, meta):
    top = _merged_value(ws)

    def val(r, c):
        tr, tc = top.get((r, c), (r, c))
        return ws.cell(tr, tc).value

    def is_top(r, c):
        return top.get((r, c), (r, c)) == (r, c)

    # 1) 머리글 2줄 찾기: S/N 이 두 번 이상 나오는 줄
    sub_row = None
    for r in range(1, min(ws.max_row, 30) + 1):
        keys = [SUB_KEYS.get(_s(ws.cell(r, c).value).lower()) for c in range(1, ws.max_column + 1)]
        if keys.count('sn') >= 1 and 'part_no' in keys:
            sub_row = r
            break
    if not sub_row:
        return []
    for r in range(1, sub_row):
        for c in range(1, ws.max_column + 1):
            t = _s(ws.cell(r, c).value)
            m = re.match(r'^[□■\-\s]*(과제명|납품일|프로젝트|고객사)\s*[:：]\s*(.+)$', t)
            if m:
                meta[m.group(1)] = m.group(2).strip()
    # 2) 묶음: 위 줄(그룹 이름) 아래 [제조사, Part_No, Model, S/N]
    groups, name_col = [], None
    for c in range(1, ws.max_column + 1):
        key = SUB_KEYS.get(_s(ws.cell(sub_row, c).value).lower())
        head = _s(val(sub_row - 1, c))
        if not key:
            if head in ('제품', '장비', '장비명', '호스트명', 'hostname', 'Hostname'):
                name_col = c
            continue
        if not groups or groups[-1]['head'] != head or key in groups[-1]['cols']:
            groups.append({'head': head, 'cols': {}})
        groups[-1]['cols'][key] = c
    if name_col is None or not groups:
        return []
    dev_group = next((g for g in groups if any(h in g['head'].lower() for h in DEVICE_GROUP_HINT)), groups[0])
    part_groups = [g for g in groups if g is not dev_group]
    # 3) 장비 덩어리: '제품' 칸의 병합 범위(없으면 다음 이름이 나올 때까지)
    devices, r = [], sub_row + 1
    while r <= ws.max_row:
        name = _s(ws.cell(r, name_col).value) if is_top(r, name_col) else ''
        if not name:
            r += 1
            continue
        end = r
        while end + 1 <= ws.max_row and not (is_top(end + 1, name_col) and _s(ws.cell(end + 1, name_col).value)):
            if not any(_s(ws.cell(end + 1, c).value) for c in range(1, ws.max_column + 1)):
                break
            end += 1
        devices.append(_read_block(ws, r, end, name, dev_group, part_groups, val, is_top))
        r = end + 1
    return devices


def _read_items(ws, r0, r1, group, val, is_top):
    """한 묶음(예: Memory)에서 부품 줄들: Part_No/Model 칸이 새로 시작하는 곳마다 새 부품, S/N은 모음"""
    cols = group['cols']
    items, cur = [], None
    for r in range(r0, r1 + 1):
        # 제조사·Part_No·Model 중 하나라도 새로 시작하면 새 부품 (Part_No가 빈 양식도 있음: NetApp AFF-A30)
        starts = any(is_top(r, cols[k]) and _s(ws.cell(r, cols[k]).value) for k in ('maker', 'part_no', 'model') if k in cols)
        if starts:
            cur = {'maker': _s(val(r, cols['maker'])) if 'maker' in cols else '',
                   'part_no': _s(val(r, cols['part_no'])) if 'part_no' in cols else '',
                   'model': _s(val(r, cols['model'])) if 'model' in cols else '', 'serials': []}
            items.append(cur)
        if 'sn' in cols and is_top(r, cols['sn']):
            sns = _serials(ws.cell(r, cols['sn']).value)
            if sns and cur is None:
                cur = {'maker': '', 'part_no': '', 'model': '', 'serials': []}
                items.append(cur)
            if cur is not None:
                cur['serials'] += sns
    for it in items:
        it['qty'] = max(1, len(it['serials']))
    return items


def _read_block(ws, r0, r1, name, dev_group, part_groups, val, is_top):
    dev_items = _read_items(ws, r0, r1, dev_group, val, is_top)
    dev = dev_items[0] if dev_items else {'maker': '', 'part_no': '', 'model': '', 'serials': []}
    parts = []
    for g in part_groups:
        for it in _read_items(ws, r0, r1, g, val, is_top):
            parts.append({'category': g['head'], **it})
    return {'name': name, 'maker': dev['maker'], 'part_no': dev['part_no'], 'model': dev['model'],
            'serials': dev['serials'], 'parts': parts, 'row': r0}


def text_of(data, ext):
    """표로 못 읽는 파일: 글자만 꺼냄 (PDF·CSV·TXT)"""
    if ext == '.pdf':
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                return '\n'.join(p.extract_text() or '' for p in pdf.pages)
        except Exception:
            return ''
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return ''


# ---------- 랙 장비와 짝짓기 ----------

def _norm(s):
    return re.sub(r'[\s_]+', '-', _s(s).upper())


def match_devices(devices, servers):
    """읽은 장비 → 랙 장비 id. S/N이 같으면 확실, 아니면 이름(호스트명이 같거나 '-이름'으로 끝남).
    여러 대에 걸리면 정하지 않는다 (화면에서 고름). 한 랙 장비는 한 번만 짝지음."""
    by_sn = {}
    for s in servers:
        if s.serial_number:
            by_sn[s.serial_number.strip().upper()] = s
    used, out = set(), []
    for d in devices:
        hit, how = None, ''
        for sn in d['serials']:
            s = by_sn.get(sn.strip().upper())
            if s and s.id not in used:
                hit, how = s, 'S/N'
                break
        if not hit:
            n = _norm(d['name'])
            cands = [s for s in servers if s.id not in used and s.hostname and
                     (_norm(s.hostname) == n or _norm(s.hostname).endswith('-' + n))]
            if len(cands) == 1:
                hit, how = cands[0], '이름'
        if hit:
            used.add(hit.id)
        out.append({**d, 'server_id': hit.id if hit else None, 'match': how})
    return out


def match_by_text(text, servers):
    """PDF 등: 글자 안에 호스트명 또는 S/N이 나오는 랙 장비"""
    up = _s(text).upper()
    hits = []
    for s in servers:
        keys = [k for k in (s.serial_number, s.hostname) if k]
        if any(k.upper() in up for k in keys):
            hits.append(s.id)
    return hits
