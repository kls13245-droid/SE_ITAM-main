"""납품확인서 읽기 (입고 1-1, 2026-12-08)

- 투비던아이티형 「물품납품(설치) 인수 확인서」: PRODUCT ID / MODEL NAME / Q'TY / REMARK 표
- 글자 PDF는 pdfplumber로 줄을 얻고, 붙여넣은 글자도 같은 규칙으로 읽는다 (parse_lines)
- 서버 묶음은 부품 줄에서 CPU·메모리·디스크·NIC·HBA·전원을 뽑는다 (specs_from_parts)
  표시 글자는 receiving.spec_keys.field_key 로 다시 읽혀 심의 사양과 열쇠로 대조된다
"""
import re

# 사양에 넣지 않는 부품 (부품 목록에만 남김)
_SKIP = ('CONFIGURE-TO-ORDER', 'TRANSCEIVER', 'STORAGE CONTROLLER', 'CABLE', 'RISER', 'FAN KIT', 'RAIL',
         'BEZEL', 'LICENSE', 'TECH CARE', 'HEAT SINK', 'BACKPLANE', 'MANAGEMENT MODULE', 'SERVICE')


def _n(q):
    return str(int(q)) if float(q).is_integer() else f'{q:g}'


def _classify(name):
    """부품 이름 → (항목, 표시 이름) 또는 None"""
    up = name.upper()
    if any(w in up for w in _SKIP):
        return None
    if 'PROCESSOR' in up or 'XEON' in up or 'EPYC' in up:
        m = re.search(r'(XEON|EPYC)\s+(?:(?:GOLD|SILVER|PLATINUM|BRONZE)\s+)?(\w+\+?)', up)
        if m:
            fam = 'Xeon' if m.group(1) == 'XEON' else 'EPYC'
            return 'CPU', f'{fam} {m.group(2)}'
        return 'CPU', name
    if 'POWER SUPPLY' in up:
        m = re.search(r'(\d+)\s*W\b', up)
        return '전원', f'{m.group(1)}W' if m else name
    if 'HBA' in up or re.search(r'\bFC\b', up):
        speed = re.search(r'(\d+)\s*GB?\b', up)
        ports = re.search(r'(\d+)\s*-?\s*P(?:ORT)?\b', up)
        if speed and ports:
            return 'HBA', f'{speed.group(1)}G {ports.group(1)}P'
        return 'HBA', name
    if 'ETHERNET' in up or ('ADAPTER' in up and 'GB' in up):
        speeds = [int(x) for x in re.findall(r'(\d+)(?=(?:/\d+)*\s*GB)', up)] + \
                 [int(x) for x in re.findall(r'/(\d+)\s*GB', up)]
        ports = re.search(r'(\d+)\s*-\s*PORT', up)
        if speeds and ports:
            return 'NIC', f'{max(speeds)}G {ports.group(1)}P'
        return 'NIC', name
    if re.search(r'\d+\s*GB', up) and any(w in up for w in ('DDR', 'PC5', 'PC4', 'RDIMM', 'MEMORY', 'DIMM')):
        m = re.search(r'(\d+)\s*GB', up)
        return '메모리', f'{m.group(1)}GB'
    disk = re.search(r'(\d+(?:\.\d+)?)\s*(TB|GB)\b', up)
    if disk and any(w in up for w in ('SSD', 'HDD', 'NVME')):
        kind = 'NVMe' if 'NVME' in up else ('SSD' if 'SSD' in up else 'HDD')
        return '디스크', f'{disk.group(1)}{disk.group(2)} {kind}'
    if 'GPU' in up or 'NVIDIA' in up:
        return 'GPU', name
    return None


def specs_from_parts(parts):
    """서버 묶음 부품 목록 → {항목: '이름 × 개수, …'} (같은 이름은 개수를 더함). 없는 항목은 뺀다."""
    found = {}
    for p in parts:
        c = _classify(str(p.get('name') or ''))
        if not c:
            continue
        field, label = c
        bucket = found.setdefault(field, {})
        bucket[label] = bucket.get(label, 0) + float(p.get('qty') or 0)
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
