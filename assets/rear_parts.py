"""Parts 정보 → 서버 후면 카드 자동 넣기 (2026-12-21 박동인)

사내 입고에 Parts 정보를 올려 장비와 짝지으면, 부품 중 NIC·HBA 줄의 모델명을 읽어 후면 카드로 바꿔 빈 슬롯에 넣는다.
  예) 'Broadcom BCM57414 Ethernet 10/25Gb 2-port SFP28 OCP3 Adapter'  → 25G NIC 2포트 (OCP → 아래 슬롯)
      'Intel I350 Ethernet 1Gb 4-port BASE-T Adapter'                  → 1G NIC 4포트
      'Emulex LPe35002 32Gb 2-port Fibre Channel HBA'                   → HBA 2포트
      'Intel X710-DA2 10GbE SFP+ Dual Port'                             → 10G NIC 2포트
  수량(qty)만큼 넣는다. RAID·SAS 컨트롤러·GPU·메모리 같은 부품은 건너뛴다.
놓는 자리 (후면 사진 순서와 같음): OCP·LOM·rNDC 같은 보드 카드는 아래 슬롯(3번째 Riser) 먼저, 나머지는 Riser 1 → Riser 2 → 아래 슬롯.
후면에 카드가 이미 하나라도 있으면 사람이 손댄 것으로 보고 건드리지 않는다 (건너뜀).
"""
import re

from . import rear

NET = re.compile(r'NIC|ETHERNET|GBE|\d+\s?GB?\b|SFP|BASE-?T|NETWORK|LAN\b|ADAPTER|CONNECTX|FIBRE|\bFC\b|HBA|OCP|LOM|RNDC|'
                 r'X710|X550|X540|I350|E810|5720|57414|57416|57504|LPE\d|QLE\d', re.I)
SKIP = re.compile(r'RAID|CONTROLLER|SMART ARRAY|PERC|MEGARAID|TRI-?MODE|\bSAS\b(?!.*FIBRE)|NVME|SSD|HDD|GPU|MEMORY|DIMM|'
                  r'PROCESSOR|XEON|EPYC|POWER SUPPLY|\bPSU\b|RISER|CABLE|TRANSCEIVER|\bSFP\+? MODULE|BOSS|IDRAC|ILO', re.I)
FC = re.compile(r'FIBRE|\bFC\b|\d+\s?GB?\s?FC|HBA|LPE\d|QLE\d|SN1\d{3}Q', re.I)
ONBOARD = re.compile(r'OCP|FLEXLOM|\bLOM\b|RNDC|MEZZ|DAUGHTER|NDC\b', re.I)
COPPER = re.compile(r'BASE-?T|RJ-?45|COPPER', re.I)


def _ports(t):
    if re.search(r'QUAD|4[\s-]?PORT|\b4P\b|4X\d|\bX4\b', t, re.I):
        return 4
    if re.search(r'SINGLE|1[\s-]?PORT|\b1P\b', t, re.I):
        return 1
    return 2   # Dual·2-port, 또는 적혀 있지 않으면 2


def _speed(t):
    if re.search(r'100\s?G', t, re.I):
        return 100
    if re.search(r'25\s?G|SFP28|10/25', t, re.I):
        return 25
    if re.search(r'10\s?G|SFP\+|10GBASE|X710|X550|X540|57416', t, re.I):
        return 10
    return 1


def card_of(category, model, part_no=''):
    """(카드 키, 보드 카드 여부) 또는 None"""
    t = ' '.join(x for x in (category, model, part_no) if x)
    if not t.strip() or not NET.search(t):
        return None
    fc = (bool(FC.search(t)) and not re.search(r'ETHERNET|GBE\b', t, re.I)
          and not (re.search(r'\bSAS\b', t, re.I) and not re.search(r'FIBRE|\bFC\b', t, re.I)))
    if SKIP.search(t) and not fc and not re.search(r'ETHERNET|NIC|GBE', t, re.I):
        return None
    if SKIP.search(model or '') and not (fc or re.search(r'ETHERNET|NIC|GBE|ADAPTER', model or '', re.I)):
        return None
    n = _ports(t)
    onboard = bool(ONBOARD.search(t))
    if fc:
        return ({1: 'hba1', 4: 'hba4'}.get(n, 'hba2'), onboard)
    sp = _speed(t)
    if sp == 100:
        key = 'nic100g2'
    elif sp == 25:
        key = {1: 'nic25g1', 4: 'nic25g4'}.get(n, 'nic25g2')
    elif sp == 10:
        key = 'nic10gt2' if COPPER.search(t) else {1: 'nic10g1', 4: 'nic10g4'}.get(n, 'nic10g2')
    else:
        key = 'nic1g4' if n == 4 else 'nic1g2'
    return (key, onboard)


def cards_from_parts(parts):
    """parts: [{category, model, part_no, qty}] → [(카드 키, 보드 카드 여부, 부품 모델)] (수량만큼)"""
    out = []
    for p in parts:
        hit = card_of(p.get('category', ''), p.get('model', ''), p.get('part_no', ''))
        if hit:
            out += [(hit[0], hit[1], p.get('model', ''))] * max(1, min(int(p.get('qty') or 1), 8))
    return out


# 후면 사진과 같은 자리: Riser 1(3슬롯) · Riser 2(3슬롯) · 아래 슬롯(2)
TEMPLATE = [('r1', 'riser3', 3), ('r2', 'riser3', 3), ('r3', 'riser2', 2)]


def plan_layout(cards):
    risers = [{'id': i, 'kind': k, 'cards': [None] * n} for i, k, n in TEMPLATE]
    order_board = [(2, 0), (2, 1), (0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2)]
    order_pcie = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (2, 0), (2, 1)]
    left = []
    for key, onboard, model in sorted(cards, key=lambda c: not c[1]):   # 보드 카드 먼저 자리 잡기
        for ri, si in (order_board if onboard else order_pcie):
            if risers[ri]['cards'][si] is None:
                risers[ri]['cards'][si] = key
                break
        else:
            left.append(model or rear.CARDS[key]['label'])
    return {'risers': risers}, left


def has_cards(layout):
    return any(c for r in (layout or {}).get('risers', []) for c in r.get('cards', []))


def fill_intake_server(server, parts=None):
    """사내 입고 서버 하나: 후면이 비어 있으면 Parts의 NIC·HBA로 채움. 결과 {'made': n, 'skipped': 이유, 'left': [...]}"""
    if server.asset_type != 'server':
        return {'made': 0, 'skipped': 'not_server', 'left': []}
    if parts is None:
        parts = [{'category': p.category, 'model': p.model, 'part_no': p.part_no, 'qty': p.qty} for p in server.parts.all()]
    cards = cards_from_parts(parts)
    if not cards:
        return {'made': 0, 'skipped': 'no_nic', 'left': []}
    dev = rear.Dev('intake', server)
    if has_cards(dev.get_rear()['layout']):
        return {'made': 0, 'skipped': 'already', 'left': [], 'found': len(cards)}
    layout, left = plan_layout(cards)
    rear.save(dev, {'layout': layout})
    return {'made': len(cards) - len(left), 'skipped': '', 'left': left}
