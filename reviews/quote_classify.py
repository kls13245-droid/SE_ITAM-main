"""견적 줄 → 심의 분류 (2026-12-11 강재규)

심의 비용 표(엔진 build_비용)와 같은 줄로 나눈다. 고객사 심의는 CIS 코드가 붙는 중요 부품만 따로 금액을 보이고
나머지는 서버 본체(Mainboard) 금액에 합친다.
  서버 묶음: cpu · memory · disk · gpu · service(워런티) / 그 밖(NIC·HBA·RAID·전원·레일·케이블·라이선스…) = mainboard
  서버 밖  : controller(스토리지 본체·구성품) · item(ETC·NW·SW 한 줄) · os · oracle(직접 구매 대상) · 교체 부품 memory/disk
  금액 없음: note
"""
import re

from receiving.delivery_pdf import _classify
from receiving.spec_keys import _PARSERS

CATEGORIES = ('mainboard', 'cpu', 'memory', 'disk', 'gpu', 'service', 'controller', 'item', 'os', 'oracle', 'note')

# 티앤아이 A열 분류 글자 (소문자·기호 제거)
_LABEL = {'cpu': 'cpu', 'memory': 'memory', 'ssd': 'disk', 'hdd': 'disk', 'disk': 'disk', 'nvme': 'disk',
          'gpu': 'gpu', 'warranty': 'service', 'os': 'os'}
_LABEL_PART = {'base', 'nic', 'perc', 'hba', 'raid', 'riser', 'psu', 'power'}   # 서버 묶음 안이면 mainboard
_STORAGE = re.compile(r'NETAPP|UNITY|POWERSTORE|PURESTORAGE|PURE STORAGE|POWERVAULT|\bME5|스토리지|넷앱|\bSTORAGE\b')
_SERVICE = re.compile(r'TECH ?CARE|PROSUPPORT|CARE ?PACK|HW SERVICE|\bWARRANTY\b')
_RAID = re.compile(r'\bMR\d{3}|\bPERC\b|\bSR\d{3}|CONTROLLER|BACKPLANE|CABLE')
_OS = re.compile(r'WINDOWS (SERVER|20\d\d)|RED ?HAT|\bRHEL\b')


def _lk(s):
    return re.sub(r'[\s\-_/.()]', '', str(s or '')).lower()


def classify(line, group_kind=None, head_label=''):
    """line: quote_read 줄 dict, group_kind: 'server'·'item'·'section'·None, head_label: 묶음 머리 줄의 A·B열 글자"""
    if not line.get('amount_supply'):
        return 'note'
    desc = str(line.get('desc') or '')
    up = desc.upper()
    label = _lk(line.get('label'))
    in_server = group_kind == 'server'
    if 'ORACLE' in up:
        return 'oracle'
    if _OS.search(up) or label == 'os':
        return 'os'
    if in_server:
        if label in _LABEL:
            return _LABEL[label]
        if label in _LABEL_PART:
            return 'mainboard'
        if _RAID.search(up) and not re.search(r'\b(SSD|HDD|NVME)\b', up):
            return 'mainboard'
        c = _classify(desc)
        if c:
            return {'CPU': 'cpu', '메모리': 'memory', '디스크': 'disk', 'GPU': 'gpu'}.get(c[0], 'mainboard')
        if _SERVICE.search(up):
            return 'service'
        return 'mainboard'
    head = str(head_label or '').upper()
    if _STORAGE.search(up) or _STORAGE.search(head):
        return 'controller'
    c = _classify(desc)
    if c and c[0] in ('메모리', '디스크'):     # 서버 밖 교체 부품 (예: 삼성 Parts)
        return 'memory' if c[0] == '메모리' else 'disk'
    if label in ('memory',) or (label == 'parts' and re.search(r'\bGB\b', up) and 'DIMM' in up):
        return 'memory'
    return 'item'


def part_key(category, line):
    """같은 부품이면 같은 열쇠 (부품별 가격 추이용). cpu·memory·disk·gpu는 사양 열쇠, 그 밖은 P/N, 없으면 내역"""
    field = {'cpu': 'CPU', 'memory': '메모리', 'disk': '디스크', 'gpu': 'GPU'}.get(category)
    desc = str(line.get('desc') or '')
    if field:
        k = _PARSERS[field](desc)   # 내역 전체를 한 부품으로 (쉼표로 나누지 않음: 'Xeon 6511P 2.3G, 16C/32T, …')
        if k:
            return f'{category}:{k}'
    pn = re.sub(r'\s+', '', str(line.get('part_no') or '')).upper()
    if re.match(r'^[A-Z0-9]{2,}[A-Z0-9\-]{3,}$', pn) and re.search(r'\d', pn):
        return f'pn:{pn}'
    return 'desc:' + re.sub(r'\s+', ' ', desc).strip().upper()[:60]


def is_oem(line):
    return 'OEM' in str(line.get('desc') or '').upper()
