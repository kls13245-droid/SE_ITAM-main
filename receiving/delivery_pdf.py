"""납품확인서 읽기 (입고 1-1, 2026-12-08)

- 투비던아이티형 「물품납품(설치) 인수 확인서」: PRODUCT ID / MODEL NAME / Q'TY / REMARK 표
- 글자 PDF는 pdfplumber로 줄을 얻고, 붙여넣은 글자도 같은 규칙으로 읽는다 (parse_lines)
- 서버 묶음은 부품 줄에서 CPU·메모리·디스크·NIC·HBA·전원을 뽑는다 (specs_from_parts)
  표시 글자는 receiving.spec_keys.field_key 로 다시 읽혀 심의 사양과 열쇠로 대조된다
"""
import re

# 사양에 넣지 않는 부품 (부품 목록에만 남김)
_SKIP = ('CONFIGURE-TO-ORDER', 'TRANSCEIVER', 'STORAGE CONTROLLER', 'CABLE', 'RISER', 'FAN KIT', 'RAIL',
         'BEZEL', 'LICENSE', 'TECH CARE', 'HEAT SINK', 'BACKPLANE', 'MANAGEMENT MODULE', 'SERVICE',
         'OPTIONAL LOM', 'IDRAC', 'PROSUPPORT', 'CHASSIS', 'ENABLEMENT')   # 2026-12-09 Dell 납품·설치 확인서 줄
# 'Dual Port' 처럼 글자로 쓴 포트 수
_PORT_WORDS = {'SINGLE': 1, 'DUAL': 2, 'QUAD': 4}


def _ports(up):
    m = re.search(r'(\d+)\s*-?\s*P(?:ORT)?\b', up)
    if m:
        return m.group(1)
    m = re.search(r'\b(SINGLE|DUAL|QUAD)[\s-]+PORT', up)
    return str(_PORT_WORDS[m.group(1)]) if m else None


def _n(q):
    return str(int(q)) if float(q).is_integer() else f'{q:g}'


def _classify(name):
    """부품 이름 → (항목, 표시 이름) 또는 None"""
    up = name.upper()
    if any(w in up for w in _SKIP):
        return None
    if 'PROCESSOR' in up or 'XEON' in up or 'EPYC' in up:
        fam = 'EPYC' if 'EPYC' in up else 'Xeon'
        m = re.search(r'\b(\d{4}[A-Z]{0,2}\+?)(?![\w.])', up)   # 6333P, 4509Y, 6767P, 9354P (2026-12-18)
        if m:
            return 'CPU', f'{fam} {m.group(1)}'
        m = re.search(r'(XEON|EPYC)\s+(?:(?:GOLD|SILVER|PLATINUM|BRONZE)\s+)?(\w[\w-]*\+?)', up)
        if m:
            fam = 'Xeon' if m.group(1) == 'XEON' else 'EPYC'
            return 'CPU', f'{fam} {m.group(2)}'
        return 'CPU', name
    if 'POWER SUPPLY' in up or '전원 공급' in name:
        m = re.search(r'(\d+)\s*W\b', up)
        return '전원', f'{m.group(1)}W' if m else name
    if 'HBA' in up or re.search(r'\bFC\b', up) or 'FIBRE CHANNEL' in up:
        speed = re.search(r'(\d+)\s*GB?\b', up)
        ports = _ports(up)
        if speed and ports:
            return 'HBA', f'{speed.group(1)}G {ports}P'
        return 'HBA', name
    if 'ETHERNET' in up or 'GBE' in up or ('ADAPTER' in up and 'GB' in up):
        speeds = [int(x) for x in re.findall(r'(\d+)(?=(?:/\d+)*\s*GB)', up)] + \
                 [int(x) for x in re.findall(r'/(\d+)\s*GB', up)]
        m = re.search(r'(\d+)\s*-\s*PORT', up)
        ports = m.group(1) if m else _ports(up)
        if speeds and ports:
            return 'NIC', f'{max(speeds)}G {ports}P'
        return 'NIC', name
    if re.search(r'\d+\s*GB', up) and (any(w in up for w in ('DDR', 'PC5', 'PC4', 'PCS-', 'RDIMM', 'UDIMM', 'MEMORY', 'DIMM'))
                                       or re.search(r'\b\dRX\d', up)):   # 'Samsung 32GB 2Rx8 PC5-6400B-R Kit'
        m = re.search(r'(\d+)\s*GB', up)
        return '메모리', f'{m.group(1)}GB'
    disk = re.search(r'(\d+(?:\.\d+)?)\s*(TB|GB)\b', up)
    if disk and any(w in up for w in ('SSD', 'HDD', 'NVME', 'M.2')):
        kind = 'NVMe' if 'NVME' in up else ('SSD' if 'SSD' in up else ('M.2' if 'M.2' in up else 'HDD'))
        return '디스크', f'{disk.group(1)}{disk.group(2)} {kind}'
    if 'GPU' in up or 'NVIDIA' in up or 'ACCELERATOR' in up:
        return 'GPU', gpu_name(name)
    return None


def gpu_name(name):
    """'NVIDIA RTX PRO 6000 Blackwell Server Edition 96GB PCIe …' → 'NVIDIA RTX PRO 6000', 'NVIDIA L40S, PCIe …' → 'NVIDIA L40S'"""
    up = name.upper()
    m = re.search(r'\b((?:RTX\s+)?(?:PRO\s+)?[A-Z]{0,3}\d{1,4}[A-Z]{0,2}(?:\s+ADA)?)\b(?!\s*(?:GB|W\b))',
                  up.split('NVIDIA', 1)[-1])
    return f"NVIDIA {m.group(1).strip()}" if m else name


def specs_from_parts(parts):
    """서버 묶음 부품 목록 → {항목: '이름 × 개수, …'} (같은 이름은 개수를 더함). 없는 항목은 뺀다."""
    found = {}
    for p in parts:
        c = _classify(str(p.get('name') or ''))
        if not c:
            continue
        field, label = c
        qty = float(p.get('qty') or 0)
        if field == '전원' and qty <= 1 and re.search(r'\(\s*1\s*\+\s*1\s*\)', str(p.get('name') or '')):
            qty = 2   # 'Redundant (1+1)' = 전원 2개 (Dell 은 수량 1 로 적음)
        bucket = found.setdefault(field, {})
        bucket[label] = bucket.get(label, 0) + qty
    order = ('CPU', '메모리', '디스크', 'NIC', 'HBA', 'GPU', '전원')
    return {f: ', '.join(f'{label} × {_n(q)}' for label, q in found[f].items()) for f in order if f in found}


def server_model(name):
    """서버 본체 이름 → 모델 ('… DL320 Gen12 SFF Configure-to-order Server' → 'DL320 Gen12')"""
    m = re.search(r'\b([A-Z]{1,3}\d{2,4}[A-Z]?)\s+(GEN\s?\d+)\b', name.upper())
    if m:
        gen = re.sub(r'GEN\s?', '', m.group(2))
        return f'{m.group(1)} Gen{gen}'
    m = re.search(r'\b([A-Z]{1,3}\d{3,4}[A-Z]{0,2})\b', name.upper())
    return m.group(1) if m else name.strip()


# ---------------------------------------------------------------------------
# 글자 줄 → 묶음 목록
# ---------------------------------------------------------------------------
from assets.services import ValidationError  # noqa: E402

UNKNOWN_MSG = '이 양식은 아직 못 읽습니다. PDF 내용을 복사해 붙여넣기로 넣어 주세요.'


class UnknownFormat(ValidationError):
    def __init__(self, msg=UNKNOWN_MSG):
        super().__init__(msg)


# 매 쪽 머리·꼬리 (건너뜀). 메타는 따로 뽑는다
_PAGE_LINE = re.compile(r"^(?:.*㈜.*TEL|물품납품|Company Name|납\s*품\s*일|건\s*명|PRODUCT ID|Delivered by|Accepted by|"
                        r"Customer Name|Signature|\d+\s*/\s*\d+$)")
_PART = re.compile(r'^(?P<body>.*?\S)\s+(?P<qty>\d+)\s*$')
_SN = re.compile(r'\s*S/N\s*:\s*(?P<sn>\S*)\s*$')
_PARTNO = re.compile(r'^(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9]{3,}(?:-[A-Za-z0-9]{2,4})?$')
_SERVER_HEAD = re.compile(r'^(?P<name>\S+\s*서버)\s*(?P<summary>.*)$')
_MAKERS = ('HPE', 'Dell', 'NetApp', 'Cisco', 'Aruba', 'Aten', 'Lenovo', 'Supermicro', 'Intel', 'Samsung')


LICENSE_WORDS = ('ROSEHA', 'RED HAT', 'REDHAT', 'RHEL', 'WINDOWS', 'VMWARE', 'VSPHERE', 'ORACLE', 'MSSQL', 'SQL SERVER',
                 'LICENSE', '라이선스', '라이센스', 'SUBSCRIPTION')
ACCESSORY = re.compile(r'TRANSCEIVER|\bSFP28\s*$|\bSFP\+?\s*$|POWER CABLE|CABLE KIT|\bCORD|\bRAIL\b', re.I)


def item_block(model, head_block):
    """서버 아닌 묶음의 품목 → 구역 (2026-12-18: 묶음 머리 글자가 OCR 로 깨져도 품목 이름으로 정한다)"""
    up = model.upper()
    if any(w in up for w in LICENSE_WORDS) and 'SWITCH' not in up:
        return 'license'
    if ('SWITCH' in up or '스위치' in model) and 'KVM' not in up:   # KVM 스위치는 그대로 (ETC)
        return 'nw'
    if any(w in up for w in ('NETAPP', 'EF300', 'EF600', 'UNITY', 'POWERSTORE', 'PURESTORAGE', 'PURE STORAGE', 'MSA ')):
        return 'storage'
    return head_block


def _block_of(name):
    up = name.upper()
    if '서버' in name or 'SERVER' in up:
        return 'server'
    if '스토리지' in name or 'STORAGE' in up:
        return 'storage'
    if 'SWITCH' in up or '스위치' in name:
        return 'nw'
    return 'etc'


def _meta(lines):
    meta = {'vendor': '', 'received_on': '', 'title': ''}
    for ln in lines:
        if not meta['vendor'] and '㈜' in ln:
            meta['vendor'] = ln.split('㈜')[0].strip()
        m = re.search(r'납\s*품\s*일\s*:\s*(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일', ln)
        if m and not meta['received_on']:
            meta['received_on'] = f'{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}'
        m = re.search(r'건\s*명\s*:\s*(.+)$', ln)
        if m and not meta['title']:
            meta['title'] = m.group(1).strip()
    return meta


def _storage_specs(parts):
    disks = {}
    for p in parts:
        for size, unit, kind_qty in re.findall(r'(\d+(?:\.\d+)?)\s*(TB|GB)\s*[xX×]\s*(\d+)', p['name'], re.I):
            kind = 'NVMe' if 'NVME' in p['name'].upper() else ('SSD' if 'SSD' in p['name'].upper() else
                                                              ('HDD' if 'HDD' in p['name'].upper() else ''))
            label = f'{size}{unit.upper()} {kind}'.strip()
            disks[label] = disks.get(label, 0) + int(kind_qty)
    return {'디스크': ', '.join(f'{k} × {v}' for k, v in disks.items())} if disks else {}


def parse_lines(lines):
    """납품확인서 글자 줄 → {'meta': {...}, 'groups': [...]} (저장 안 함)
    서버 묶음: 한 항목(본체 줄 수량 = 대수, 부품 → 사양). 그 밖의 묶음: 제품 줄마다 한 항목."""
    lines = [str(ln).rstrip() for ln in lines if str(ln).strip()]
    if not any("PRODUCT ID" in ln.upper() and "Q'TY" in ln.upper() for ln in lines):
        raise UnknownFormat()
    groups, head, last = [], None, None
    for raw in lines:
        if _PAGE_LINE.match(raw.strip()):
            continue
        ln = raw.strip()
        sn_m = _SN.search(ln)
        sn = sn_m.group('sn') if sn_m else ''
        body = ln[:sn_m.start()] if sn_m else ln
        part = _PART.match(body)
        server = _SERVER_HEAD.match(ln)
        if server and not part:
            head = {'name': server.group('name'), 'block': 'server', 'summary': server.group('summary').strip(),
                    'model': '', 'qty': 0, 'parts': [], 'serials': []}
            groups.append(head)
            last = head
            continue
        if not part:
            if last is not None and (ln.startswith('-') or '포함' in body):
                last['parts'].append({'part_no': '', 'name': body.strip(' -'), 'qty': 0, 'serial': sn})
                if sn:
                    last['serials'].append(sn)
            else:   # 서버 아닌 묶음 머리 (넷앱 스토리지, HA, 25G Switch, 랙 옵션 …)
                head = {'name': ln, 'block': _block_of(ln), 'summary': '', 'model': '', 'qty': 0, 'parts': [],
                        'serials': []}
                last = None
            continue
        if head is None:
            raise UnknownFormat()
        text, qty = part.group('body').strip(), float(part.group('qty'))
        first = text.split()[0]
        part_no = first if _PARTNO.match(first) and len(text.split()) > 1 else ''
        name = text[len(part_no):].strip() if part_no else re.sub(r'^\d+포트\s+', '', text)
        row = {'part_no': part_no, 'name': name, 'qty': qty, 'serial': sn}
        if head['block'] != 'server' and 'CONFIGURE-TO-ORDER' in name.upper():
            # 묶음 머리가 '호스트명  DL340gen12 12core …' 요약 줄이면 서버 묶음 (2026-12-18 투비던아이티 스캔본)
            hm = re.match(r'^([A-Za-z0-9][\w\-]*(?:\s*,\s*[A-Za-z0-9]{1,2}\b)?)\s*(.*)$', head['name'])
            head = {'name': hm.group(1) if hm else head['name'], 'block': 'server',
                    'summary': (hm.group(2) if hm else '').strip(), 'model': '', 'qty': 0, 'parts': [], 'serials': []}
            groups.append(head)
        if head['block'] == 'server':
            head['parts'].append(row)
            if 'CONFIGURE-TO-ORDER' in name.upper():
                head['model'], head['qty'] = server_model(name), int(qty)
            if sn:
                head['serials'].append(sn)
        else:
            if last is not None and last.get('_head') is head and ACCESSORY.search(name) \
                    and not item_block(name, '') == 'nw':
                last['parts'].append(row)   # 같은 묶음 안의 트랜시버·케이블은 앞 품목의 부품으로
                continue
            item = {'name': head['name'], 'block': item_block(name, head['block']), 'summary': '', 'model': name,
                    'qty': int(qty), 'part_no': part_no, 'parts': [row], 'serials': [sn] if sn else [], '_head': head}
            groups.append(item)
            last = item
    for g in groups:
        g.pop('_head', None)
        if g['block'] == 'server':
            g['specs'] = specs_from_parts(g['parts'])
            g.setdefault('part_no', next((p['part_no'] for p in g['parts']
                                          if 'CONFIGURE-TO-ORDER' in p['name'].upper()), ''))
        elif g['block'] == 'storage':
            g['specs'] = _storage_specs(g['parts'])
        else:
            g['specs'] = {}
    if not groups:
        raise UnknownFormat()
    return {'meta': _meta(lines), 'groups': groups}


def _line_with_qty(chars, band):
    """한 줄의 글자들 → (수량 칸을 뺀 글, 수량). 이름이 길어 수량 칸까지 넘치면 pdfplumber가
    'Memo1ry'처럼 붙여 읽으므로, Q'TY 머리 칸(band) 안의 숫자 글자만 수량으로 뗀다."""
    lo, hi = band
    text, qty, prev = [], [], None
    for c in sorted(chars, key=lambda c: c['x0']):
        mid = (c['x0'] + c['x1']) / 2
        if c['text'].isdigit() and lo <= mid <= hi:
            qty.append(c['text'])
            continue
        if prev is not None and c['x0'] - prev['x1'] > 1.5:
            text.append(' ')
        text.append(c['text'])
        prev = c
    return re.sub(r'\s+', ' ', ''.join(text)).strip(), ''.join(qty)


def _page_lines(page):
    words = page.extract_words()
    head = next((w for w in words if w['text'].upper() == "Q'TY"), None)
    if head is None:
        return [ln for ln in (page.extract_text() or '').splitlines() if ln.strip()]
    band = (head['x0'] - 6, head['x1'] + 6)
    out = []
    for ln in page.extract_text_lines(return_chars=True):
        plain = ln['text']
        first = (plain.split() or [''])[0]
        body = _SN.sub('', plain)
        # 수량이 제대로 떨어져 있거나 품번 줄이 아니면(묶음 머리·요약 줄) 그대로 쓴다
        if ln['top'] <= head['bottom'] or _PART.match(body) or not _PARTNO.match(first):
            out.append(plain)
            continue
        text, qty = _line_with_qty(ln['chars'], band)
        if qty:
            body, sep, rest = text.partition(' S/N')
            text = f'{body} {qty}' + (f' S/N{rest}' if sep else '')
        if text.strip():
            out.append(text)
    return out


def pdf_lines(fileobj):
    """글자 PDF → 줄 목록. 글자가 없으면(스캔본) UnknownFormat."""
    import pdfplumber
    try:
        with pdfplumber.open(fileobj) as pdf:
            lines = []
            for page in pdf.pages:
                lines += _page_lines(page)
    except Exception:
        raise UnknownFormat()
    if not lines:
        raise UnknownFormat()
    return lines


def _maker(model):
    first = (model.split() or [''])[0].upper()
    return next((m for m in _MAKERS if m.upper() == first), '')


def to_items(parsed):
    """parse_lines 결과 → services.add_doc 줄 목록"""
    out = []
    for g in parsed['groups']:
        maker = 'HPE' if g['block'] == 'server' and re.match(r'^(DL|ML|SY|BL)\d', g['model'] or '') else _maker(g['model'])
        out.append({'block': g['block'], 'name': g['name'], 'maker': maker, 'model': g['model'], 'qty': g['qty'],
                    'part_no': g.get('part_no', ''), 'specs': g['specs'], 'summary': g['summary'],
                    'parts': g['parts'], 'serial_number': ', '.join(g['serials'])})
    return out
