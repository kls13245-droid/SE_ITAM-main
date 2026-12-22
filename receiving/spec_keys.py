"""사양 항목 글자 → 비교용 열쇠 (입고 1-1, 2026-12-08)

심의 사양(예: 'Xeon Gold 6430 × 2', 'DDR5 32 × 4', '10/25G 2p × 2')과
납품확인서에서 뽑은 글자(예: 'Intel Xeon 6511P 2.3GHz … × 1', '64GB × 2')는 표기가 달라도
같은 부품이면 같은 열쇠가 되게 한다. 열쇠를 못 만들면 None → 비교 결과 '확인 필요'.
"""
import re
from typing import Optional

from catalog import disk_types

KEYED_FIELDS = ('CPU', '메모리', '디스크', 'NIC', 'HBA', '전원', 'GPU')

_QTY = re.compile(r'\s*[×xX*]\s*(\d+(?:\.\d+)?)\s*$')


def _split_qty(part):
    """'이름 × 2' → ('이름', 2). 개수가 없으면 1."""
    m = _QTY.search(part)
    if m:
        return part[:m.start()].strip(), float(m.group(1))
    return part.strip(), 1.0


def _num(n):
    return str(int(n)) if float(n).is_integer() else f'{n:g}'


def _cpu(name):
    up = name.upper()
    m = re.search(r'\b(\d{4}[A-Z]{0,2}\+?)(?![\w.])', up) or re.search(r'\b(9\d{3}[A-Z]?)\b', up)
    if not m:
        return None
    tok = m.group(1)
    # 2.3GHZ, 150W 같은 숫자를 모델로 오인하지 않게 4자리 숫자로 시작하는 토큰만
    return tok


def _memory(name):
    up = name.upper()
    m = re.search(r'(\d+)\s*GB', up)
    if m:
        return f'{m.group(1)}GB'
    m = re.search(r'DDR\d\s*(\d+)\b', up)   # 심의 표기 'DDR5 32'
    if m:
        return f'{m.group(1)}GB'
    m = re.fullmatch(r'\s*(\d+)\s*', up)
    return f'{m.group(1)}GB' if m else None


def _disk(name):
    up = name.upper()
    m = re.search(r'(\d+(?:\.\d+)?)\s*(TB|GB)', up)
    if not m:
        return None
    size = float(m.group(1)) * (1000 if m.group(2) == 'TB' else 1)
    # 종류는 M.2·NVMe·SSD·HDD (catalog.disk_types). M.2와 SSD는 CIS 코드가 달라 따로 본다 (2026-12-22, 12-18에는 같게 봄).
    # SAS·SATA 글자만 있으면 예전 표기대로 HDD
    kind = disk_types.classify(up).upper() or ('HDD' if 'SAS' in up or 'SATA' in up else '')
    return f'{_num(size)}GB {kind}'.strip()


def _port_speed(name, fc=False):
    up = name.upper()
    speeds = [int(x) for x in re.findall(r'(\d+)\s*(?:GB?E?|G)(?![A-Z])', up.replace('/', 'G '))]
    # '10/25G' → 10, 25 둘 다 잡히도록 '/'를 'G '로 바꿈
    m = re.search(r'(\d+)\s*-?\s*P(?:ORT)?S?\b', up)
    if not speeds or not m:
        return None
    return f'{max(speeds)}G {m.group(1)}P'


def _psu(name):
    m = re.search(r'(\d+)\s*W\b', name.upper())
    return f'{m.group(1)}W' if m else None


def _gpu_old(name):
    m = re.search(r'\b([A-Z]{1,2}\d{2,4}[A-Z]?)\b', name.upper())
    return m.group(1) if m else None


def _gpu(name):
    """GPU: 'NVIDIA RTX PRO 6000 Blackwell …' = 'RTX PRO 6000' → RTXPRO6000, 'NVIDIA L40S 48GB' → L40S"""
    up = name.upper().split('NVIDIA', 1)[-1]
    m = re.search(r'\b((?:RTX\s+)?(?:PRO\s+)?[A-Z]{0,3}\d{1,4}[A-Z]{0,2}(?:\s+ADA)?)\b(?!\s*(?:GB|W\b))', up)
    return re.sub(r'\s+', '', m.group(1)) if m else _gpu_old(name)


_PARSERS = {'CPU': _cpu, '메모리': _memory, '디스크': _disk, 'NIC': _port_speed, 'HBA': _port_speed,
            '전원': _psu, 'GPU': _gpu}


def field_key(field: str, text: str) -> Optional[str]:
    """항목 글자 → 열쇠. 여러 부품(쉼표)은 같은 열쇠끼리 개수를 더하고 정렬해 잇는다.
    열쇠를 정의하지 않은 항목(OS 등)이나 읽을 수 없는 글자는 None."""
    parser = _PARSERS.get(field)
    text = str(text or '').strip()
    if not parser or not text:
        return None
    totals = {}
    for part in [p for p in text.split(',') if p.strip()]:
        name, qty = _split_qty(part)
        key = parser(name)
        if key is None:
            return None
        totals[key] = totals.get(key, 0) + qty
    return ', '.join(f'{k}×{_num(q)}' for k, q in sorted(totals.items()))


def _squash(s):
    return re.sub(r'\s+', '', str(s or '')).upper().replace('×', 'X')


def same_by_key(field: str, a: str, b: str) -> str:
    """기준 값 a, 비교 값 b → 'same' | 'changed' | 'missing' | 'added' | 'unsure'"""
    a, b = str(a or '').strip(), str(b or '').strip()
    if not a and not b:
        return 'same'
    if not b:
        return 'missing'
    if not a:
        return 'added'
    if field in KEYED_FIELDS:
        ka, kb = field_key(field, a), field_key(field, b)
        if ka is None or kb is None:
            return 'same' if _squash(a) == _squash(b) else 'unsure'
        return 'same' if ka == kb else 'changed'
    return 'same' if _squash(a) == _squash(b) else 'changed'


def disk_upgrade(base, target):
    """심의 디스크보다 상위 규격이 온 것인지 (재고 때문에 SSD 대신 NVMe 등). 한 종류끼리, 개수 같고 용량이 같거나 클 때만"""
    a, b = field_key('디스크', base), field_key('디스크', target)
    ma, mb = (re.fullmatch(r'([\d.]+)GB (\S+)×([\d.]+)', k or '') for k in (a, b))
    if not ma or not mb or ma.group(3) != mb.group(3) or float(mb.group(1)) < float(ma.group(1)):
        return False
    names = {t.upper(): t for t in disk_types.DISK_TYPES}
    return disk_types.is_upgrade(names.get(ma.group(2)), names.get(mb.group(2)))
