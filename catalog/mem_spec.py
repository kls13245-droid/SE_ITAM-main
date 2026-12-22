"""메모리 규격 읽기 (2026-12-22): 견적서·납품확인서 글자 → 세대·용량·속도·랭크·종류

기준정보(선택 목록·CIS)는 'DDR5 32'처럼 세대+용량만 그대로 쓰고, 속도·랭크는 견적서에서 읽어(예정 값)
납품 비교로 대조한 뒤 사내 입고에서 S/N별로 확정한다. 심의에는 속도·랭크를 두지 않는다.
  '16GB RDIMM 6400Mt/s, Single Rank'         (티앤아이) → 속도로 DDR5 추정
  'Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE'    (투비던)
  'HPE 32GB (1x32GB) Dual Rank x8 DDR5-4800 … Unbuffered …'
규격 dict: {'gen': 'DDR5', 'gb': 64, 'mts': 6400, 'rank': 2, 'width': 4, 'type': 'RDIMM'} — 못 읽은 칸은 None
"""
import re

KEYS = ('gen', 'gb', 'mts', 'rank', 'width', 'type')
DETAIL = ('mts', 'rank', 'width', 'type')      # 심의에 없고 견적부터 생기는 칸
LABELS = {'gen': '세대', 'gb': '용량', 'mts': '속도', 'rank': '랭크', 'width': '칩 폭', 'type': '종류'}
GENS = ('DDR3', 'DDR4', 'DDR5')
TYPES = ('RDIMM', 'UDIMM', 'LRDIMM', 'MRDIMM')
_RANKS = {'SINGLE': 1, 'DUAL': 2, 'QUAD': 4, 'OCTAL': 8}


def parse(text):
    up = str(text or '').upper()
    out = dict.fromkeys(KEYS)
    m = re.search(r'DDR\s*([345])', up) or re.search(r'\bPC([345])', up)
    if m:
        out['gen'] = f'DDR{m.group(1)}'
    elif re.search(r'\bPCS-\d{4}', up):          # OCR 이 PC5 를 PCS 로 읽음
        out['gen'] = 'DDR5'
    m = re.search(r'(?<![\d.])(\d+)\s*GB\b', up) or re.search(r'DDR\d[\s_]*(\d{1,3})(?!\d)', up)
    if m:
        out['gb'] = int(m.group(1))
    m = re.search(r'(\d{4,5})\s*(?:MT/S|MHZ)', up) or re.search(r'(?:DDR|PC)[345S]\w?-(\d{4,5})', up)
    if m:
        v = int(m.group(1))
        out['mts'] = {17000: 2133, 19200: 2400, 21300: 2666, 23400: 2933, 25600: 3200}.get(v, v)  # PC4-25600 = 대역폭 표기
    m = re.search(r'\b(\d)RX(\d{1,2})\b', up)
    if m:
        out['rank'], out['width'] = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r'\b(SINGLE|DUAL|QUAD|OCTAL)[\s-]*RANK(?:\s*X(\d{1,2})\b)?', up)
        if m:
            out['rank'] = _RANKS[m.group(1)]
            out['width'] = int(m.group(2)) if m.group(2) else None
    m = re.search(r'\b(LRDIMM|MRDIMM|RDIMM|UDIMM)\b', up)
    if m:
        out['type'] = m.group(1)
    elif 'UNBUFFERED' in up:
        out['type'] = 'UDIMM'
    elif 'LOAD REDUCED' in up:
        out['type'] = 'LRDIMM'
    elif 'REGISTERED' in up or re.search(r'\bPC[45S]-\d{4,5}\w*-R\b', up):
        out['type'] = 'RDIMM'
    return infer(out)


def infer(s):
    """세대가 안 적힌 견적(티앤아이): 서버 메모리는 3200 이하가 DDR4, 4000 이상이 DDR5"""
    if not s.get('gen') and s.get('mts'):
        s['gen'] = 'DDR5' if s['mts'] >= 4000 else 'DDR4' if 2133 <= s['mts'] <= 3200 else None
    return s


def clean(data):
    """화면에서 넣은 값 → 규격 dict. 이상하면 ValidationError"""
    from assets.services import ValidationError
    d = data if isinstance(data, dict) else {}
    out = dict.fromkeys(KEYS)
    for k, lo, hi in (('gb', 1, 1024), ('mts', 800, 20000), ('rank', 1, 8), ('width', 4, 16)):
        v = d.get(k)
        if v in (None, ''):
            continue
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise ValidationError(f'메모리 {LABELS[k]}은(는) 숫자로 넣어 주세요.')
        if not lo <= n <= hi:
            raise ValidationError(f'메모리 {LABELS[k]} 값({n})을 확인해 주세요.')
        out[k] = n
    for k, allowed in (('gen', GENS), ('type', TYPES)):
        v = str(d.get(k) or '').strip().upper()
        if v and v not in allowed:
            raise ValidationError(f"메모리 {LABELS[k]}은(는) {'·'.join(allowed)} 중에서 골라 주세요.")
        out[k] = v or None
    return out


def rank_label(s):
    if not s.get('rank'):
        return ''
    return f"{s['rank']}Rx{s['width']}" if s.get('width') else f"{s['rank']}R"


def label(s, qty=None):
    """'DDR5 64GB 6400 2Rx4 RDIMM × 2' (모르는 칸은 뺌)"""
    text = ' '.join(x for x in (s.get('gen'), f"{s['gb']}GB" if s.get('gb') else '', str(s.get('mts') or ''),
                                rank_label(s), s.get('type')) if x)
    return f'{text} × {qty:g}' if text and qty else text


def has_detail(rows):
    return any(r.get(k) for r in rows for k in DETAIL)


def merge(rows):
    """같은 규격끼리 개수를 더함"""
    out = {}
    for r in rows:
        k = tuple(r.get(x) for x in KEYS)
        if k in out:
            out[k]['qty'] += r.get('qty') or 0
        else:
            out[k] = {**{x: r.get(x) for x in KEYS}, 'qty': r.get('qty') or 0}
    return sorted(out.values(), key=lambda r: (-(r['gb'] or 0), -(r['mts'] or 0), r['rank'] or 0))


def rows_label(rows):
    return ', '.join(label(r, r.get('qty')) for r in rows)


def _pairs(base, target):
    """용량이 같은 줄끼리, 아는 칸이 많이 맞는 순서로 짝"""
    left, out = list(target), []
    for b in base:
        same = [t for t in left if t.get('gb') == b.get('gb')]
        t = max(same, key=lambda x: sum(x.get(k) == b.get(k) and b.get(k) is not None for k in KEYS), default=None)
        if t is not None:
            left.remove(t)
        out.append((b, t))
    return out, left


def compare(base, target):
    """예정 값(견적) ↔ 납품 값 → 'same' | 'changed' | 'unsure'
    아는 칸끼리 다르면 변경. 견적에 있는 속도·랭크가 납품에 안 적혔으면 확인 필요. 견적에 없는 칸은 묻지 않는다."""
    if not base:
        return 'same'
    if not target:
        return 'unsure'
    pairs, left = _pairs(base, target)
    if left or any(t is None for _, t in pairs):
        return 'changed'
    unsure = False
    for b, t in pairs:
        if (b.get('qty') or 0) != (t.get('qty') or 0):
            return 'changed'
        for k in KEYS:
            if b.get(k) and t.get(k) and b[k] != t[k]:
                return 'changed'
            unsure = unsure or bool(k in ('mts', 'rank') and b.get(k) and not t.get(k))
    return 'unsure' if unsure else 'same'


def fill(rows, other):
    """rows 의 빈 칸만 other 의 같은 용량 줄 값으로 채움 (적혀 있는 값은 그대로)"""
    pairs, _ = _pairs(rows, other)
    out = []
    for r, o in pairs:
        clash = o and any(r.get(k) and o.get(k) and r[k] != o[k] for k in KEYS)
        out.append({**r, **{k: o[k] for k in KEYS if o and not clash and not r.get(k) and o.get(k)}})
    return out
