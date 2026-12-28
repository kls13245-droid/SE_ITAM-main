"""
완성된 투자심의 PPT → 심의건 정보 + 구매 사양 줄 (PPT 만들기의 반대 방향)

PPT 엔진(engine/make_ppt.py)이 구매 사양 엑셀로 채우는 표를 거꾸로 읽는다. 표는 위치가 아니라 머리글 모양으로 찾는다.
  - 비용 내역 표 (항목·제조사명·제품명·사양·수량·단가·CIS CODE)  → 서버(부품별 줄)·스토리지·ETC·NW·SW 줄 (주 원본)
  - HW 자원 현황 표 (구분·제조사·제품명·Host명·사양·용도)         → 장비 용도(비고), 스토리지 usable. 비용 표가 없으면 장비 목록
  - SW 자원 현황 표 (구분·제조사·제품명·버전·Edition·라이선스…)   → 비용 표에 SW가 없을 때 라이선스 줄
  - 추진 내용 표 (H/W Server Nea, S/W 제품)                       → 업무명, 장비 수 비교(다르면 경고)
  - SW 구성도 (호스트명 아래 OS 상자)                              → 서버 OS (추정)

기준정보(선택 목록·CPU)에 없는 값은 바꾸거나 추가하지 않고 그대로 넣은 뒤 경고로 알린다
(구매 사양 화면에서도 '목록에 없음'으로 표시됨).

read_ppt(data, master_lists=None, cpu_names=None) → {'info': {...}, 'items': [...], 'warnings': [...]}
"""
import io
import re

from catalog.spec_norm import split_spec

from pptx import Presentation
from pptx.util import Emu

from . import spec

# ---------------------------------------------------------------------------
# 글자 다루기
# ---------------------------------------------------------------------------
_SPACES = re.compile(r'[\s　 ​\x0b]+')


def clean(s):
    """셀 글자: 줄바꿈·전각공백을 공백 하나로"""
    return _SPACES.sub(' ', str(s or '')).strip()


def squash(s):
    """비교용: 공백·기호 없이 대문자 (+는 PLUS로. DL380 Gen10+ = DL380_Gen10Plus)"""
    s = str(s or '').upper().replace('+', 'PLUS')
    return re.sub(r'[^0-9A-Z가-힣]', '', s)


_UNIT = re.compile(r'(?<=\d)\s*(?:GB|TB|G|T|EA)(?![A-Z])')


def loose(s):
    """느슨한 비교용: squash + 숫자 뒤 단위(GB·TB·G·EA) 무시 (DDR5_32GB = DDR5_32)"""
    return squash(_UNIT.sub('', str(s or '').upper()))


def to_num(s):
    """'1', '2ea', '₩5,292,000' → 숫자. 없으면 None"""
    s = clean(s).replace(',', '')
    m = re.search(r'-?\d+(?:\.\d+)?', s)
    return spec.clean_num(float(m.group(0))) if m else None


# ---------------------------------------------------------------------------
# 기준정보와 맞추기 (없으면 그대로 두고 경고)
# ---------------------------------------------------------------------------
class Lists:
    """aliases: {목록 이름: {다른 표기: 기준정보 값}} ('기존 항목과 같음'으로 저장한 별칭)
    codes: {CIS 코드: [품목 이름...]} (CIS 코드 관리. PPT 비용 표의 CIS CODE로 품목을 찾을 때)"""

    def __init__(self, lists=None, cpus=None, aliases=None, codes=None):
        self.lists = {k.upper(): v for k, v in (lists or {}).items()}   # 이름 관리자 이름은 대소문자 무시
        self.cpus = list(cpus or [])
        self.empty = not self.lists
        self.aliases = {k.upper(): {squash(a): v for a, v in m.items()} for k, m in (aliases or {}).items()}
        self.codes = {str(c).strip().upper(): list(n) for c, n in (codes or {}).items() if str(c).strip()}
        self.remapped = {}   # 자동으로 맞춘 값 {(PPT 글자, 기준정보 값): 맞춘 방법}

    def values(self, *names):
        out = []
        for n in names:
            out += [v for v in self.lists.get(n.upper(), []) if v not in out]
        return out

    def match(self, value, *names, extra=(), cis=''):
        """목록 값 중 같은 품목인 값. (값, 찾음 여부)
        순서: 글자 모양(공백·_·- 차이 무시) → 별칭 → PPT CIS 코드 → 단위 무시(DDR5_32GB = DDR5_32, 하나만 맞을 때)"""
        value = clean(value)
        if not value:
            return '', True
        key = squash(value)
        cands = list(self.values(*names)) + [x for x in extra if x not in self.values(*names)]
        for v in cands:
            if squash(v) == key:
                return v, True
        for n in names:
            hit = self.aliases.get(n.upper(), {}).get(key)
            if hit:
                self.remapped[(value, hit)] = '별칭'
                return hit, True
        for pname in self.codes.get(str(cis or '').strip().upper(), []):
            hit = [v for v in cands if loose(v) == loose(pname)]
            if hit:
                if squash(hit[0]) != key:
                    self.remapped[(value, hit[0])] = f'CIS {cis}'
                return hit[0], True
        hit = [v for v in cands if loose(v) == loose(value)]
        if len(hit) == 1:
            self.remapped[(value, hit[0])] = '단위·표기 차이'
            return hit[0], True
        return value, False


def _us(s):
    """모델명 → 이름 관리자 이름 조각 (SpecEditor의 us()와 같은 규칙)"""
    return str(s or '').strip().replace(' ', '_').replace('+', 'Plus')


# ---------------------------------------------------------------------------
# PPT 읽기: 표와 글상자
# ---------------------------------------------------------------------------
def _table_rows(tbl):
    return [[clean(c.text) for c in r.cells] for r in tbl.rows]


def _kind_of(rows):
    """머리글 모양으로 표 종류 판단"""
    head = squash(''.join(rows[0])) if rows else ''
    if all(k in head for k in ('항목', '제조사', '제품명', '사양', '수량')) and ('CIS' in head or '단가' in head):
        return 'cost'
    if all(k in head for k in ('구분', '제조사', '제품명', 'HOST', '사양')):
        return 'hw'
    if all(k in head for k in ('구분', '제조사', '제품명', '버전', 'EDITION')):
        return 'sw'
    if head.startswith('항목') and '내용' in head and any(r and r[0].upper() in ('H/W', 'S/W') for r in rows[1:]):
        return 'summary'
    return ''


def _iter_shapes(shapes, ox=0, oy=0, sx=1.0, sy=1.0):
    """도형을 그룹 안까지 펼쳐서 (도형, 절대 좌표 x, y, w, h)로 (단위 EMU)"""
    for sh in shapes:
        if sh.shape_type == 6:  # 그룹
            xfrm = sh._element.grpSpPr.xfrm
            if xfrm is not None and xfrm.chExt is not None and xfrm.chExt.cx and xfrm.chExt.cy:
                gx, gy = ox + (xfrm.off.x * sx), oy + (xfrm.off.y * sy)
                nsx, nsy = sx * xfrm.ext.cx / xfrm.chExt.cx, sy * xfrm.ext.cy / xfrm.chExt.cy
                yield from _iter_shapes(sh.shapes, gx - xfrm.chOff.x * nsx, gy - xfrm.chOff.y * nsy, nsx, nsy)
            else:
                yield from _iter_shapes(sh.shapes, ox, oy, sx, sy)
            continue
        if sh.left is None or sh.top is None:
            continue
        yield sh, ox + sh.left * sx, oy + sh.top * sy, (sh.width or 0) * sx, (sh.height or 0) * sy


def _texts(slide):
    out = []
    for sh, x, y, w, h in _iter_shapes(slide.shapes):
        if getattr(sh, 'has_text_frame', False) and sh.text_frame.text.strip():
            out.append({'text': sh.text_frame.text.strip(), 'x': x, 'y': y, 'w': w, 'h': h})
    return out


# ---------------------------------------------------------------------------
# 표별 읽기
# ---------------------------------------------------------------------------
_STOP = ('소계', '합계', 'IT기타', '인건비', '비IT')


def cost_groups(rows_list):
    """비용 내역 표(여러 장) → 장비 묶음 목록 [{'cat', 'eq', 'maker', 'rows': [{prod, spec, qty, cis}]}]

    표가 슬라이드 여러 장으로 나뉘어 있어도 이어서 읽는다. 세로 병합된 칸(구분·항목·제조사)은 위 값을 이어받는다.
    """
    groups, cat = [], ''
    for rows in rows_list:
        cur = None
        for r in rows[1:]:
            r = (r + [''] * 12)[:12]
            first = squash(r[0])
            if any(squash(k) in first for k in _STOP) or any(squash(k) in squash(r[1]) for k in ('소계', '합계')):
                cur = None
                continue
            if r[0]:
                cat = r[0].upper().replace(' ', '')
            if not any(r[1:6]):
                continue
            if r[1] or cur is None:
                cur = {'cat': cat, 'eq': r[1], 'maker': r[2], 'rows': []}
                groups.append(cur)
            elif r[2] and not cur['maker']:
                cur['maker'] = r[2]
            cur['rows'].append({'prod': r[3], 'spec': r[4], 'qty': to_num(r[5]), 'cis': r[8].strip(),
                                'maker': r[2] or cur['maker']})
    return groups


def origin_text(s):
    """표의 '구분' 칸 → 'existing'(기존) / 'new'(신규·변경 등 구매하는 것)"""
    return 'existing' if squash(s).startswith('기존') else 'new'


def hw_rows(rows):
    """HW 자원 현황 표 → [{maker, model, host, spec, use, qty, origin}] (구매 수량 칸)

    origin: 첫 칸 '구분'이 '기존'이면 existing (세로 병합으로 비어 있으면 위 값을 이어받음)
    """
    head = rows[0]
    col = {squash(h): i for i, h in enumerate(head)}
    i_host = next((i for k, i in col.items() if 'HOST' in k), 3)
    i_use = next((i for k, i in col.items() if '용도' in k), 5)
    out, origin = [], 'new'
    for r in rows[1:]:
        if len(r) < 6 or not (r[1] or r[2]) or r[1] == '제조사':
            continue
        if r[0]:
            origin = origin_text(r[0])
        qty = to_num(r[-2]) if len(r) >= 12 else None   # TO-BE 구매 수량
        if qty is None and len(r) >= 10:
            qty = to_num(r[-1])                           # 최종 수량 (기존 장비는 구매 수량이 '-')
        out.append({'maker': r[1], 'model': r[2], 'host': r[i_host], 'spec': r[4], 'use': r[i_use], 'qty': qty,
                    'origin': origin})
    return out


def sw_rows(rows):
    """SW 자원 현황 표 → [{maker, model, version, edition, license, unit, use, qty, held, origin}]

    qty: TO-BE 구매 수량, held: AS-IS 보유 수량, origin: 첫 칸 '구분'이 '기존'이면 existing
    """
    out, origin = [], 'new'
    for r in rows[1:]:
        if len(r) < 8 or not r[2] or r[1] in ('제조사',):
            continue
        if not r[1] and not r[3] and not r[4]:
            continue
        if r[0]:
            origin = origin_text(r[0])
        out.append({'maker': r[1], 'model': r[2], 'version': r[3], 'edition': r[4], 'license': r[5], 'unit': r[6],
                    'use': r[7], 'qty': to_num(r[-2]) if len(r) >= 12 else None,
                    'held': to_num(r[-4]) if len(r) >= 12 else None, 'origin': origin})
    return out


def summary_counts(rows):
    """추진 내용 표 → ({'Server': 2, ...}, [S/W 이름...]). '없음'은 0"""
    hw, sw, sec = {}, [], ''
    for r in rows[1:]:
        if len(r) < 3:
            continue
        if r[0]:
            sec = r[0].upper()
        if sec == 'H/W' and r[1]:
            n = to_num(r[2])
            hw[r[1]] = 0 if (n is None and '없음' in r[2]) else n
        elif sec == 'S/W' and r[1]:
            sw.append({'name': r[1], 'qty': r[2]})
    return hw, sw


# ---------------------------------------------------------------------------
# 장비 묶음 → 구매 사양 줄
# ---------------------------------------------------------------------------
# 코어·클럭을 모르면 '(-Core -Ghz)'로 나감 → 그것도 떼어 낸다 (2026-12-21: 수정본 비교에서 CPU 이름에 붙어 엑셀 값과 달라지던 것)
_CPU_SPEC = re.compile(r'^(?P<name>.*?)\s*\((?P<core>\d+|-)\s*Core\s*(?P<clock>[\d.]+|-)\s*Ghz\)\s*$', re.I)
# 종류에 '.숫자'는 뒤에 공백이 올 때만 ('M.2 480GB' → M.2, 'SSD3.84TB'는 SSD 3.84TB 그대로, 2026-12-14)
_DISK = re.compile(r'^(?P<type>[A-Za-z][\w-]*(?:\.\d+(?=\s))?)?\s*(?P<size>\d+(?:\.\d+)?)\s*(?P<unit>TB|GB)\b', re.I)


DASH = '[-\u2010-\u2015\u2212]'   # 하이픈과 긴 대시(– — ‒ ― −): 'R360 – Mainboard'처럼 긴 대시로 쓴 PPT도 (2026-12-14)


def _part(prod):
    """'DL380Gen11 - CPU' → 'CPU' ('R360 – CPU'처럼 긴 대시도)"""
    m = re.search(DASH + r'\s*([A-Za-z]+)\s*$', prod)
    return m.group(1).upper() if m else squash(prod)


def _disk(text):
    m = _DISK.search(clean(text))
    if not m:
        return None
    return {'type': (m.group('type') or '').upper() if (m.group('type') or '').upper() in ('SSD', 'SAS', 'SATA', 'NVME', 'NLSAS', 'HDD') else (m.group('type') or ''),
            'size': spec.clean_num(float(m.group('size'))), 'unit': m.group('unit').upper()}


def _etc_kind(eq, model):
    u = squash(f'{eq} {model}')
    if 'SAN' in u or u.startswith('MDS') or 'MDS' in squash(model):
        return 'SAN'
    for k in ('PDU', 'KVM', 'RACK'):
        if k in u:
            return 'Rack' if k == 'RACK' else k
    return eq or 'ETC'


def _nw_kind(eq, spec_text):
    u = squash(f'{eq} {spec_text}')
    name = squash(eq)
    # 장비 이름의 속도가 먼저. Spec 글자에는 업링크 속도(25GbE)도 있어 '1G L2 스위치'가 25G로 읽혔다 (2026-12-28)
    for src, k in [(name, k) for k in ('25G', '10G', '1G')] + [(u, k) for k in ('25G', '10G', '1G')]:
        if k in src:
            if 'SWITCH' not in u and '스위치' not in u:
                return eq
            if k == '25G':   # 문서에 L3라고 적혀 있을 때만 L3 (2026-12-28)
                return '25G L3 Switch' if 'L3' in name else '25G L2 Switch'
            return {'10G': '10G L2 Switch', '1G': '1G L2 Switch'}[k]
    return eq or 'NW'


# 비용 표 '항목' 칸(또는 제품·제조사) → License 유형. 'OS'는 ROSEHA 같은 단어에도 들어 있어 칸 전체가 같을 때만
_SW_KIND = [('ROSE', 'HA'), ('DBMS', 'DBMS'), ('ORACLE', 'DBMS'), ('MSSQL', 'DBMS'), ('VSPHERE', 'HyperVisor'),
            ('VCENTER', 'HyperVisor'), ('HYPERVISOR', 'HyperVisor'), ('VMWARE', 'HyperVisor'), ('WINDOWS', 'OS'),
            ('REDHAT', 'OS'), ('RHEL', 'OS'), ('UBUNTU', 'OS')]


def _sw_kind(eq, maker, model):
    if squash(eq) in ('OS', 'HA', 'DBMS'):
        return {'OS': 'OS', 'HA': 'HA', 'DBMS': 'DBMS'}[squash(eq)]
    for key in (squash(eq), squash(model), squash(maker)):
        for k, v in _SW_KIND:
            if k in key:
                return v
    return 'SW'


def _split_version(text):
    """'2022 Standard' → ('2022', 'Standard'), '1.0' → ('1.0', ''), '19C Enterprise' → ('19C', 'Enterprise')"""
    parts = clean(text).split(' ', 1)
    if not parts[0] or parts[0] == '-':
        return '', ''
    if re.match(r'^[\d.]+[A-Za-z]?$', parts[0]):
        return parts[0], (parts[1] if len(parts) > 1 else '')
    return '', clean(text)


# OS 이름 → (계열, 버전)
_OS_PAT = [
    ('vsphere', re.compile(r'v\s*sphere\s*(?P<v>\d+(?:\.\d+)?)?', re.I)),
    ('windows', re.compile(r'windows\s*(?:server)?\s*(?P<v>20\d\d)', re.I)),
    ('rhel', re.compile(r'(?:rhel|red\s*hat(?:\s*enterprise)?(?:\s*linux)?)\s*(?P<v>\d+(?:\.\d+)?)?', re.I)),
    ('ubuntu', re.compile(r'ubuntu\s*(?P<v>\d+(?:\.\d+)?)?', re.I)),
    ('centos', re.compile(r'cent\s*os\s*(?P<v>\d+(?:\.\d+)?)?', re.I)),
]
_OS_NAME = {'vsphere': 'vSphere', 'windows': 'Windows', 'rhel': 'RHEL', 'ubuntu': 'Ubuntu', 'centos': 'CentOS'}
_OS_KEY = {'vsphere': 'VSPHERE', 'windows': 'WINDOWS', 'rhel': ('RHEL', 'REDHAT'), 'ubuntu': 'UBUNTU', 'centos': 'CENTOS'}


def os_of(text):
    for fam, pat in _OS_PAT:
        m = pat.search(text or '')
        if m:
            return fam, (m.group('v') or '')
    return None


def os_value(fam, ver, lists, prefer=''):
    """OS 계열·버전 → 기준정보 OS 목록 값 (없으면 만든 이름, 찾음 여부)"""
    keys = _OS_KEY[fam] if isinstance(_OS_KEY[fam], tuple) else (_OS_KEY[fam],)
    major = ver.split('.')[0] if ver else ''
    cands = []
    for v in lists.values('OS'):
        u = squash(v)
        if any(k in u for k in keys):
            nums = re.findall(r'\d+(?:\.\d+)?', v)
            if not major or any(n.split('.')[0] == major for n in nums):
                cands.append(v)
    for want in (prefer, ver):
        if want:
            hit = [c for c in cands if want in re.findall(r'\d+(?:\.\d+)?', c)]
            if hit:
                return hit[0], True
    if len(cands) == 1:
        return cands[0], True
    name = _OS_NAME[fam]
    if fam == 'vsphere':
        return f"vSphere {ver if '.' in ver else (ver + '.0' if ver else '')}".strip(), False
    return f'{name} {prefer or ver}'.strip(), False


def _role_members(label, hosts):
    """구성도 이름표 → 해당 호스트 목록. 'P4M-AGS-ANZ-A / S' → [P4M-AGS-ANZ-A, P4M-AGS-ANZ-S]"""
    norm = re.sub(r'\s+', '', label).upper()
    by = {h.upper(): h for h in hosts}
    if norm in by:
        return [by[norm]]
    if '/' not in norm:
        return []
    first, *rest = norm.split('/')
    m = re.match(r'^(.*?)(\d{1,3}|[A-Z])$', first)
    if not m:
        return []
    base = m.group(1)
    return [by[base + t] for t in [m.group(2)] + rest if base + t in by]


def diagram_os(prs, hosts):
    """SW 구성도에서 서버별 OS 글자 모음 {호스트: [OS 글자...]} (이름표 아래, 가로로 겹치는 상자)"""
    found = {}
    for slide in prs.slides:
        texts = _texts(slide)
        if not any('SW' in t['text'] and 'Configuration' in t['text'] for t in texts) \
                and not any('SW 구성' in t['text'] for t in texts):
            continue
        labels = []
        for t in texts:
            members = _role_members(t['text'], hosts)
            if members:
                labels.append((t, members))
        if not labels:
            continue
        for t in texts:
            if os_of(t['text']) is None or len(t['text']) > 40:
                continue
            cx = t['x'] + t['w'] / 2
            near = [(abs((lb['x'] + lb['w'] / 2) - cx), lb, m) for lb, m in labels
                    if lb['y'] < t['y'] and t['x'] <= lb['x'] + lb['w'] / 2 <= t['x'] + t['w']]
            if not near:
                continue
            _, lb, members = min(near, key=lambda x: x[0])
            for h in members:
                found.setdefault(h, [])
                if t['text'] not in found[h]:
                    found[h].append(t['text'])
    return found


# ---------------------------------------------------------------------------
# 전체
# ---------------------------------------------------------------------------
def _info(prs, file_name=''):
    """업무명·라인명·제품 (1쪽 '▣ 제품 – 기능', '라인명' 표, 추진 내용 표 S/W 첫 줄)"""
    info = {'title': '', 'line': '', 'product': ''}
    for slide in prs.slides:
        for sh, *_ in _iter_shapes(slide.shapes):
            if getattr(sh, 'has_table', False):
                rows = _table_rows(sh.table)
                for r in rows:
                    if r and squash(r[0]) == '라인명' and len(r) > 1 and r[1] and not info['line']:
                        info['line'] = r[1].split('(')[0].strip()
                if _kind_of(rows) == 'summary' and not info['title']:
                    _, sw = summary_counts(rows)
                    if sw:
                        info['title'] = sw[0]['name']
            elif getattr(sh, 'has_text_frame', False) and not info['product']:
                m = re.match(r'^\s*▣\s*(.+?)\s*(?:\(|[–-]\s|$)', sh.text_frame.text.strip())
                if m and '과제' not in m.group(1):
                    info['product'] = clean(m.group(1))
    if not info['title']:
        info['title'] = info['product'] or re.sub(r'\.pptx$', '', file_name, flags=re.I)
    return info


def read_ppt(data, lists=None, cpu_names=None, file_name='', hidden=None):
    """hidden: PPT 안에 숨긴 구매 사양이 없을 때 대신 쓸 값 (수정본 비교에서 원본 PPT의 숨긴 값, 2026-12-28)"""
    try:
        prs = Presentation(io.BytesIO(data))
    except Exception as e:
        raise ValueError(f'PPT 파일을 열 수 없습니다. 회사 보안(DRM)이 걸려 있으면 해제한 뒤 다시 올려 주세요. ({type(e).__name__})')
    lists = lists if isinstance(lists, Lists) else Lists(lists, cpu_names)
    tables = {'cost': [], 'hw': [], 'sw': [], 'summary': []}
    for slide in prs.slides:
        for sh, *_ in _iter_shapes(slide.shapes):
            if getattr(sh, 'has_table', False):
                rows = _table_rows(sh.table)
                kind = _kind_of(rows)
                if kind:
                    tables[kind].append(rows)
    if not any(tables[k] for k in ('cost', 'hw', 'sw')):
        raise ValueError('투자심의 PPT의 비용 내역·HW 자원 현황·SW 자원 현황 표를 찾지 못했습니다. 투자심의 PPT가 맞는지 확인해 주세요.')

    warnings = []
    info = _info(prs, file_name)
    hw = [r for rows in tables['hw'] for r in hw_rows(rows)]
    hw_by_host = {squash(r['host']): r for r in hw if r['host']}
    # 같은 사양 묶음('A/B')으로 적힌 호스트도 한 대씩 찾을 수 있게
    for r in hw:
        for h in str(r['host'] or '').split('/'):
            hw_by_host.setdefault(squash(h), r)
    groups = cost_groups(tables['cost'])
    items = []
    unknown = {}   # 기준정보에 없는 값 {(칸, 값): [장비...]}

    def check(found, where, field, value):
        if not found and value and not lists.empty:
            unknown.setdefault((field, value), []).append(where)

    def matched(value, where, field, *names, extra=(), cis=''):
        v, ok = lists.match(value, *names, extra=extra, cis=cis)
        check(ok, where, field, v)
        return v

    # 서버·스토리지·ETC·NW·SW (비용 내역 표)
    for g in groups:
        prods = [_part(r['prod']) for r in g['rows']]
        eq, maker = g['eq'], g['maker']
        where = eq or maker
        if g['cat'] in ('HW', 'H/W') and 'MAINBOARD' in prods:
            board = g['rows'][prods.index('MAINBOARD')]
            model_raw = board['spec'] or re.sub(r'\s*' + DASH + r'\s*Mainboard\s*$', '', board['prod'], flags=re.I)
            maker = matched(maker, where, '제조사', '제조사_서버')
            model = matched(model_raw, where, '모델', f'서버모델_{maker}', cis=board['cis'])
            d = {'os': '', 'cpu': '', 'cpu_qty': '', 'mem': '', 'mem_qty': '', 'vm_win': '', 'vm_linux': '', 'vm_free': '', 'core': '',
                 'sw': {}, 'disks': [], 'hbas': [], 'nics': [], 'gpus': []}
            for r, p in zip(g['rows'], prods):
                if p == 'CPU':
                    m = _CPU_SPEC.match(r['spec'])
                    name = (m.group('name') if m else r['spec']).strip()
                    d['cpu'], ok = lists.match(name, f'List_{_us(model)}', extra=lists.cpus, cis=r['cis'])
                    hint = f" (PPT: {m.group('core')}Core {m.group('clock')}GHz)" if m and m.group('core') != '-' else ''
                    check(ok, where, 'CPU', d['cpu'] + hint)
                    d['cpu_qty'] = r['qty'] if r['qty'] is not None else ''
                elif p in ('MEMORY', 'RAM', 'MEM'):
                    d['mem'] = matched(r['spec'], where, '메모리', 'MEMORY', cis=r['cis'])
                    d['mem_qty'] = r['qty'] if r['qty'] is not None else ''
                elif p in ('DISK', 'SSD', 'HDD'):
                    dk = _disk(r['spec'])
                    if dk:
                        dk['type'] = matched(dk['type'], where, '디스크 종류', 'DiskType')
                        d['disks'].append(dict(dk, qty=r['qty'] if r['qty'] is not None else ''))
                    else:
                        warnings.append(f"{where}: 디스크 '{r['spec']}'을(를) 읽지 못했어요.")
                elif p == 'GPU':
                    gm = re.sub(r'^\s*NVIDIA\s+', '', r['spec'], flags=re.I)
                    d['gpus'].append({'model': matched(gm, where, 'GPU', f'GPU_{_us(model)}', cis=r['cis']), 'qty': r['qty'] or ''})
                elif p in ('NIC', 'HBA'):
                    key = 'nics' if p == 'NIC' else 'hbas'
                    d[key].append({'model': matched(r['spec'], where, p, p, cis=r['cis']), 'qty': r['qty'] or ''})
            hwr = hw_by_host.get(squash(eq))
            # 대수: HW 자원 현황 표의 구매 수량 (호스트가 한 줄에 그대로 적힌 경우만. 'A/B' 묶음은 1, 2026-12-21)
            qty = hwr['qty'] if hwr and squash(hwr['host']) == squash(eq) and isinstance(hwr.get('qty'), (int, float)) and hwr['qty'] >= 1 else 1
            items.append({'block': 'server', 'kind': '서버', 'name': eq, 'usage': '', 'maker': maker, 'model': model,
                          'qty': qty, 'note': hwr['use'] if hwr else '', 'data': d})
        elif g['cat'] in ('HW', 'H/W') and 'CONTROLLER' in prods:
            ctrl = g['rows'][prods.index('CONTROLLER')]
            maker = matched(maker, where, '제조사', '제조사_스토리지')
            model = matched(ctrl['spec'], where, '모델', f'스토리지모델_{maker}', cis=ctrl['cis'])
            disks = []
            for r, p in zip(g['rows'], prods):
                if p == 'DISK':
                    dk = _disk(r['spec'])
                    if dk:
                        dk['type'] = matched(dk['type'], where, '디스크 종류', 'DiskType')
                        disks.append({**dk, 'count': r['qty'] if r['qty'] is not None else '', 'ratio': ''})
            hwr = hw_by_host.get(squash(eq))
            # HW 표의 'Usable 25.65TB'로 가용율 역산 (usable = 크기 × (개수-2) × 가용율)
            if hwr and len(disks) == 1:
                m = re.search(r'usable\s*([\d.]+)\s*(TB|GB)', hwr['spec'], re.I)
                dk = disks[0]
                if m and isinstance(dk['size'], (int, float)) and isinstance(dk['count'], (int, float)) and dk['count'] > 2:
                    usable = float(m.group(1)) * (1000 if m.group(2).upper() != dk['unit'] and dk['unit'] == 'GB' else 1)
                    dk['ratio'] = round(usable / (dk['size'] * (dk['count'] - 2)), 4)
            items.append({'block': 'storage', 'kind': '스토리지', 'name': eq, 'usage': hwr['use'] if hwr else '',
                          'maker': maker, 'model': model, 'qty': ctrl['qty'] or 1, 'note': '', 'data': {'disks': disks}})
        elif g['cat'] in ('HW', 'H/W', 'NW'):
            r = g['rows'][0]
            block = 'nw' if g['cat'] == 'NW' else 'etc'
            kind = _nw_kind(eq, r['spec']) if block == 'nw' else _etc_kind(eq, r['prod'])
            hwr = hw_by_host.get(squash(eq))
            group = {'SAN': '스위치', 'Rack': 'Rack', 'KVM': 'KVM'}.get(kind, '스위치' if block == 'nw' else '기타')
            maker_lists = [f'제조사_{kind}'] if block == 'etc' else ['제조사_10G스위치', '제조사_25G스위치', '제조사_1G스위치']
            maker = matched(maker, where, '제조사', *maker_lists)
            model = matched(r['prod'], where, '모델', f'모델_{group}_{maker}', cis=r['cis'])
            spec_t, extra = split_spec(r['spec'])   # SAN '(24Active)' = 라이선스, Rack PDU → 칸을 나눔
            spec_v = matched(spec_t, where, 'Spec', f'Spec_{group}_{maker}') if spec_t else ''
            items.append({'block': block, 'kind': kind, 'name': eq, 'usage': hwr['use'] if hwr else '',
                          'maker': maker, 'model': model, 'qty': r['qty'] if r['qty'] is not None else 1,
                          'note': '', 'data': {'spec': spec_v, **extra}})
            extra = [x['prod'] for x in g['rows'][1:] if _part(x['prod']) not in ('WARRANTY', 'SERVICE')
                     and 'WARRANTY' not in x['spec'].upper()]
            if extra:
                warnings.append(f"{where}: 같은 묶음의 {', '.join(extra)} 줄은 구매 사양에 칸이 없어 넣지 않았어요.")
        elif g['cat'] in ('SW', 'S/W'):
            for r in g['rows']:
                items.append(_license(g['eq'], r['maker'] or maker, r['prod'], r['spec'], r['qty'], lists, check, r['cis']))

    # 비용 표에 SW가 없으면 SW 자원 현황 표에서. 비용 표에 있어도 '기존'(보유, 구매 안 함) SW는 SW 자원 현황 표에서
    sw_all = [r for rows in tables['sw'] for r in sw_rows(rows)]
    #   (2026-12-16) 비용 표에 없는 신규 SW(예: 비용 표엔 DAMS만, vSphere는 SW 자원 현황 표에만)도 넣는다 — 전에는 빠졌음
    cost_sw = {loose(it['model']) for it in items if it['block'] == 'license'}
    has_cost_sw = bool(cost_sw)
    for r in sw_all:
        existing = r['origin'] == 'existing'
        qty = (r['held'] if r['held'] is not None else r['qty']) if existing else r['qty']
        if has_cost_sw and not existing:
            if loose(r['model']) in cost_sw or (spec.is_mirero(r['maker']) and any(loose(r['model']) in k or k in loose(r['model']) for k in cost_sw)):
                continue
            probe = _license('', r['maker'], r['model'], f"{r['version']} {r['edition']}".strip(' -'), qty, lists, lambda *a: None)
            if loose(probe['model']) in cost_sw:
                continue
        it = _license('', r['maker'], r['model'], f"{r['version']} {r['edition']}".strip(' -'), qty, lists, check)
        it['note'] = r['use']
        it['origin'] = 'existing' if existing else 'auto'
        items.append(it)

    # 기존/신규: HW 자원 현황 표의 '구분' 칸을 호스트명으로 찾아 넣는다 (못 찾으면 신규)
    for it in items:
        if it['block'] != 'license':
            hwr = hw_by_host.get(squash(it['name'])) if it['name'] else None
            it['origin'] = hwr['origin'] if hwr else 'new'
            if hwr and hwr.get('use'):   # HW 표 '용도 및 사용 범위' → PPT 용도 (비고와 따로)
                it['data']['ppt_use'] = hwr['use']

    # 비용 표가 없으면 HW 자원 현황 표에서 장비만 (세부 사양은 비움)
    if not groups and hw:
        warnings.append('비용 내역 표가 없어 HW 자원 현황 표에서 장비만 읽었어요. CPU·메모리·디스크는 직접 입력해 주세요.')
        items += [_hw_item(r) for r in hw]
    elif hw:
        # 기존 장비는 구매하지 않아 비용 내역 표에 없으므로 HW 자원 현황 표에서 장비만 읽는다
        named = {squash(it['name']) for it in items if it['block'] != 'license' and it['name']}
        old = [r for r in hw if r['origin'] == 'existing'
               and not any(squash(h) in named for h in str(r['host'] or '').split('/'))]
        if old:
            items[:0] = [_hw_item(r) for r in old]
            warnings.append(f"기존 장비 {len(old)}줄은 비용 내역 표에 없어 HW 자원 현황 표에서 장비만 읽었어요. "
                            f"CPU·메모리·디스크는 직접 입력해 주세요.")

    # 서버 OS: SW 구성도에서 (추정)
    servers = [it for it in items if it['block'] == 'server']
    if servers:
        lic_ver = {}
        for it in items:
            if it['block'] == 'license':
                fam = os_of(f"{it['model']} {it['data'].get('version', '')}")
                if fam and it['data'].get('version'):
                    lic_ver[fam[0]] = it['data']['version']
        texts = diagram_os(prs, [s['name'] for s in servers if s['name']])
        no_os = []
        for s in servers:
            fams = [os_of(t) for t in texts.get(s['name'], [])]
            fams = [f for f in fams if f]
            pick = next((f for f in fams if f[0] == 'vsphere'), fams[0] if fams else None)
            if not pick:
                no_os.append(s['name'])
                continue
            value, ok = os_value(pick[0], pick[1], lists, lic_ver.get(pick[0], ''))
            s['data']['os'] = value
            check(ok, s['name'], 'OS', value)
            guests = [f for f in fams if f[0] != 'vsphere']
            if pick[0] == 'vsphere' and guests:
                s['note'] = ' / '.join(x for x in (s['note'], 'VM: ' + ', '.join(sorted({_OS_NAME[g[0]] for g in guests}))) if x)
        if len(no_os) < len(servers):
            warnings.append('서버 OS는 SW 구성도에서 읽은 추정값이에요. 확인해 주세요.'
                            + (' VM 수(Windows·Linux)와 코어 수는 PPT에 없어 비워 뒀어요.' if any(
                                s['data']['os'].upper().startswith('VSPHERE') for s in servers) else ''))
        if no_os:
            warnings.append(f"OS를 찾지 못한 서버 {len(no_os)}대: {', '.join(no_os[:8])}{' …' if len(no_os) > 8 else ''}")

    # 1쪽 추진 내용 표와 장비 수 비교
    for rows in tables['summary'][:1]:
        hw_sum, _ = summary_counts(rows)
        # 추진 내용 표는 구매하는 장비 수라 기존 장비는 빼고 센다
        counted = {'Server': sum((it['qty'] or 0) for it in items if it['block'] == 'server' and it.get('origin') != 'existing'),
                   'Storage': sum((it['qty'] or 0) for it in items if it['block'] == 'storage' and it.get('origin') != 'existing')}
        for k, n in counted.items():
            said = next((v for kk, v in hw_sum.items() if kk.upper() == k.upper()), None)
            if said is not None and spec.clean_num(said) != spec.clean_num(n):
                warnings.append(f"1쪽 추진 내용 표에는 {k} {'없음' if not said else f'{spec.clean_num(said)}대'}인데, "
                                f"비용 내역에는 {spec.clean_num(n)}대가 있어요. PPT 내용이 맞는지 확인해 주세요.")

    if lists.remapped:
        warnings.append(f'PPT 글자와 달라도 같은 품목으로 맞춘 값 {len(lists.remapped)}개 (확인해 주세요):')
        for (src, dst), how in lists.remapped.items():
            warnings.append(f'  · "{src}" → "{dst}" ({how})')
    if unknown:
        warnings.append(f'기준정보 목록에 없는 값 {len(unknown)}개 (구매 사양 화면에서 \'기존 항목과 같음\'으로 연결하거나 목록에 추가해 주세요):')
        for (field, value), wheres in unknown.items():
            wheres = list(dict.fromkeys(wheres))
            warnings.append(f'  · {field} "{value}" — {wheres[0]}' + (f' 외 {len(wheres) - 1}곳' if len(wheres) > 1 else ''))
    if lists.empty:
        warnings.append('기준정보 목록이 비어 있어 모델·CPU 이름을 PPT 글자 그대로 넣었어요.')
    # ITAM이 만든 PPT면 숨겨 넣은 구매 사양으로 표에 없는 NIC·HBA를 채움 (2026-12-09, ppt_embed)
    from . import ppt_embed
    hidden = ppt_embed.read(data) or hidden
    if hidden:
        n = ppt_embed.fill_parts(items, hidden)
        if n:
            warnings.append(f'PPT 표에는 NIC·HBA가 없어, ITAM이 PPT에 넣어 둔 구매 사양으로 서버 {n}줄의 NIC·HBA를 채웠습니다.')
        m = ppt_embed.add_existing(items, hidden, {squash(r['host']) for r in hw if r['host']} | set(hw_by_host))
        if m:
            warnings.append(f'기존 장비 {m}줄은 PPT 표에 사양이 없어, ITAM이 PPT에 넣어 둔 구매 사양에서 가져왔습니다.')
    return {'info': info, 'items': items, 'warnings': warnings, 'hw': hw}


def _hw_item(r):
    """HW 자원 현황 표 한 줄 → 구매 사양 줄 (장비 정보만. 구역은 사양 글자로 추정)"""
    if re.search(r'usable|\d+\s*TB\s*\*', r['spec'], re.I):
        block = 'storage'
    elif re.search(r'switch|스위치', f"{r['host']} {r['model']}", re.I) and not re.search(r'SAN', r['host'], re.I):
        block = 'nw'
    elif re.search(r'\dP/\d+C|Ghz', r['spec'], re.I):
        block = 'server'
    else:
        block = 'etc'
    it = {'block': block, 'kind': {'server': '서버', 'storage': '스토리지'}.get(block, ''), 'name': r['host'],
          'usage': '' if block == 'server' else r['use'], 'maker': r['maker'], 'model': r['model'],
          'qty': r['qty'] or 1, 'note': (r['use'] + ' / ' if block == 'server' and r['use'] else '') + r['spec'],
          'origin': r.get('origin', 'new'), 'data': {}}
    if block == 'etc':
        it['kind'] = _etc_kind(r['host'], r['model'])
        spec_t, extra = split_spec(r['spec'])
        it['data'] = {'spec': spec_t, **extra}
    elif block == 'nw':
        it['kind'] = _nw_kind(r['host'], r['spec'])
        it['data'] = {'spec': r['spec']}
    elif block == 'storage':
        it['data'] = {'disks': []}
    else:
        it['data'] = spec.normalize_server({})
    if r['use']:   # HW 표 '용도 및 사용 범위' → PPT 용도
        it['data']['ppt_use'] = r['use']
    return it


def _by_cis_sw(cis, maker, lists, prod=''):
    """PPT CIS 코드 → CIS 코드 관리 품목(예: 'RedHatLinux 구독 9.5 Enterprise') → (제품, 버전, 에디션). 못 찾으면 None
    같은 CIS를 여러 제품이 같이 쓰면(예: Windows Server DSP·Volume 둘 다 Q430-113796) PPT 제품명과 같은 쪽을 고르고,
    그래도 못 고르면 None (제품명으로 찾게 둔다)"""
    hits = []
    for pname in lists.codes.get(str(cis or '').strip().upper(), []):
        flat = clean(pname.replace('_', ' '))
        for model in sorted(lists.values(f'SW_{maker}'), key=len, reverse=True):
            m = clean(model.replace('_', ' '))
            if flat.upper().startswith(m.upper()) and (len(flat) == len(m) or flat[len(m)] == ' '):
                hit = (model, *_split_version(flat[len(m):]))
                if hit not in hits:
                    hits.append(hit)
                break
    if len({h[0] for h in hits}) > 1:
        base = squash(re.sub(r'\s*\([^)]*\)\s*$', '', prod or ''))
        hits = [h for h in hits if squash(h[0]) == base]
    return hits[0] if len({h[0] for h in hits}) == 1 else None


def _license(eq, maker, prod, spec_text, qty, lists, check, cis=''):
    kind = _sw_kind(eq, maker, prod)
    version, edition = _split_version(spec_text)
    where = prod
    if spec.is_mirero(maker):   # '미래로'·'(주)미래로시스템'·'mirero' → '미래로시스템' (유형 SW, 2026-12-15)
        maker = spec.MIRERO
    m_maker, ok = lists.match(maker, f'제조사_{kind}', '제조사_SW', '제조사_License')
    check(ok, where, '제조사', m_maker)   # 유형 SW도 제조사_SW 목록과 맞춰 보고, 없으면 화면에 '목록에 없음'
    hit = _by_cis_sw(cis, m_maker, lists, prod) if cis else None
    if hit:
        model, v2, e2 = hit
        want = ' '.join(x for x in (model, v2, e2) if x)
        if squash(f'{prod} {spec_text}') != squash(want) and squash(f"{re.sub(r'[(][^)]*[)]', '', prod)} {spec_text}") != squash(want):
            lists.remapped[(f'{prod} {spec_text}'.strip(), want)] = f'CIS {cis}'
        version = lists.match(v2, f'{_us(model)}_ver')[0] if v2 else ''
        edition = lists.match(e2, f'{_us(model)}_Edition')[0] if e2 else ''
        return {'block': 'license', 'kind': kind, 'name': '', 'usage': '', 'maker': m_maker, 'model': model,
                'qty': qty if qty is not None else 0, 'note': '',
                'data': {'version': version, 'edition': edition, 'basis': ''}}
    # 'RedHatLinux_구독 (5년)' → 'RedHatLinux 구독'
    base = re.sub(r'\s*\([^)]*\)\s*$', '', prod)
    model, ok = lists.match(base, f'SW_{m_maker}')
    if not ok:
        model2, ok2 = lists.match(prod, f'SW_{m_maker}')
        model, ok = (model2, True) if ok2 else (clean(base.replace('_', ' ')), False)
    check(ok, where, '제품', model)
    if version:
        version = lists.match(version, f'{_us(model)}_ver')[0]
    if edition:
        edition = lists.match(edition, f'{_us(model)}_Edition')[0]
    return {'block': 'license', 'kind': kind, 'name': '', 'usage': '', 'maker': m_maker, 'model': model,
            'qty': qty if qty is not None else 0, 'note': '',
            'data': {'version': version, 'edition': edition, 'basis': ''}}


def master_lists():
    """DB 기준정보 → Lists"""
    from catalog.models import CpuSpec, MasterList, PartCode, ValueAlias
    aliases, codes = {}, {}
    for a in ValueAlias.objects.all():
        aliases.setdefault(a.list_name, {})[a.alias] = a.value
    for p in PartCode.objects.exclude(cis_code=''):
        codes.setdefault(p.cis_code.strip(), []).append(p.name)
    return Lists({m.name: list(m.values or []) for m in MasterList.objects.all()},
                 [c.name for c in CpuSpec.objects.all()], aliases, codes)
