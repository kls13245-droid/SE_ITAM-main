"""심의 PPT 랙 실장도 (2026-12-08)

구매 사양 줄(case_items 형식 dict)에서 랙에 들어갈 장비를 뽑아 자동으로 배치하고, 실장 표 값(전기·LAN·P.IP·V.IP·Private)과
요약표를 계산한다. 사용자가 편집 화면에서 고친 값(ReviewDiagram.data)만 따로 저장하고, 자동값은 늘 다시 계산한다.

  data = {'units': {키: {u, rack, size, w, lan, pip, ha, vm, priv}}, 'spec': {rack_size, pdu}}
    키 = '<구매 사양 줄 id>#<대 순번>' (수량 n인 줄 → n대). 사양이 바뀌어 키가 사라지면 그 편집값은 무시한다.

규칙 (DB 재설계 공유 노트 4장 15번)
  - 장비: 서버·스토리지·NW 줄 + ETC 유형 KVM·SAN. ETC Rack·PDU는 SPEC 칸으로.
    기존 장비도 같은 랙에 있으므로 넣는다 (2026-12-10, 'existing' 표시). [별첨] LAN/IP 필요 사항(Infra 신청 정보)도 기존 + 신규 합계.
  - 자동 배치: 기존 장비를 먼저 같은 규칙으로 놓고 신규는 남은 자리에 (기존 위에 쌓음, 2026-12-10).
    스위치·SAN은 맨 위부터 아래로, 스토리지는 U1부터 위로, 그 위에 GPU 서버, 그 위에 일반 서버,
    KVM은 랙 가운데(42U → U22), 엔트리급(CTR·CLT)은 KVM 바로 아래. 자리가 없으면 다음 랙.
  - LAN·IP: 같은 속도 NIC 포트 4개 이상(10G 4P, 1G 4P …) → LAN 2 · P.IP 1, 아니면 MIRERO 회선만 (2026-12-11), 엔트리급(HPE DL20·Dell R360 등) → LAN 1 · P.IP 1, 서버 Private 2.
  - 전력: 정해진 산출 기준이 없어 크기·GPU별 일괄 값 (POWER).
  - SPEC: ETC Rack 줄 Spec을 '/'로 나눠 읽음 (42U/600mm x 1075mm/32A PDU * 4ea). PDU 전력 = A × 220V.
"""
import math
import re

from catalog.spec_norm import doc_spec

from .spec import clean_num, num, server_parts, text

DEFAULT_U = 42
VOLT = 220
# 크기·종류별 일괄 전력 (W). 정해진 산출 기준이 생기면 여기만 고친다
POWER = {'server1': 330, 'server2': 660, 'gpu': 660, 'switch': 110, 'kvm': 110, 'storage': 880, 'shelf': 550, 'etc': 110,
         'controller': 330}   # controller: 디스크 선반이 따로 있는 스토리지 본체(Unity DPE 등)
PRIVATE = {'server': 2, 'gpu': 2, 'ctr': 2, 'switch': 1, 'kvm': 0, 'storage': 2, 'shelf': 0, 'etc': 0}
# 엔트리급 1소켓 서버 (CTR·CLT 용도) — 기준정보 칸이 생기면 그쪽으로
ENTRY_MODEL = re.compile(r'(DL20|DL320e|ML30|R2[56]0|R3[56]0|T3[56]0)\b', re.I)
# 2U 서버 모델 (모델 이름으로 추정, 편집 화면에서 크기를 고칠 수 있음)
TWO_U_MODEL = re.compile(r'(DL38\d|DL560|R7\d\d|R75\d|XE\d|SR65\d|DL345)', re.I)
SERVER_KINDS = ('server', 'gpu', 'ctr')
KIND_LABEL = {'server': '서버', 'gpu': 'GPU 서버', 'ctr': '엔트리급 서버', 'switch': '스위치', 'kvm': 'KVM', 'storage': '스토리지',
              'shelf': '디스크 선반(DAE)', 'etc': '기타 장비'}
EDIT_KEYS = ('u', 'rack', 'size', 'w', 'lan', 'pip', 'ha', 'vm', 'priv', 'shelf')
KEY_RE = re.compile(r'\d+#\d+(?:s\d+)?|m\d+')   # 구매 사양 장비 '<줄 id>#<대>', 디스크 선반 '<줄 id>#<대>s<번호>', 직접 넣은 장비 'm<번호>'
MAX_SHELVES, MAX_EXTRA = 20, 30
# 디스크 선반(DAE) 자동 수 (2026-12-16, DAMS Unity380H): 심의에는 스토리지 1식으로 사서 선반이 따로 안 나오고 디스크 수로 정함
#   Dell Unity: 3.5인치(4TB 이상·NL-SAS) 디스크는 15개 들어가는 3U 선반에 모두, 2.5인치는 본체(DPE) 25개 + 2U 선반 25개씩
#   그 밖의 스토리지는 0 (화면에서 수를 넣으면 그만큼)
SHELF_MODEL = re.compile(r'UNITY|POWERSTORE|POWERVAULT|\bME[45]\d{3}|MSA', re.I)
VALUE_KEYS = ('w', 'lan', 'pip', 'ha', 'vm', 'priv')


def _int(v, default=None):
    n = num(v)
    return int(round(n)) if n is not None else default


def unit_names(name, qty):
    """수량 n인 줄의 대별 이름. 'X-A/S'가 2대면 X-A·X-S, 'X-01~03'이 3대면 X-01~X-03, 아니면 'X (1/2)'"""
    name = text(name)
    if qty <= 1:
        return [name]
    # 하이픈 또는 띄어쓰기 뒤 (2026-12-16: 'DAMS SAN TOP/BOT' → DAMS SAN TOP · DAMS SAN BOT)
    m = re.match(r'^(.*[-\s])([^-/~\s]+(?:/[^-/~\s]+)+)$', name)
    if m and len(m.group(2).split('/')) == qty:
        return [m.group(1) + t for t in m.group(2).split('/')]
    m = re.match(r'^(.*[-\s])(\d+)~(\d+)$', name)
    if m and int(m.group(3)) - int(m.group(2)) + 1 == qty:
        w = len(m.group(2))
        return [f'{m.group(1)}{i:0{w}d}' for i in range(int(m.group(2)), int(m.group(3)) + 1)]
    return [f'{name} ({i}/{qty})' for i in range(1, qty + 1)]


PUBLIC_MIN_PORTS = 4   # 같은 속도 NIC 포트가 이만큼 있어야 Public LAN 2·P.IP 1 (10G 4P, 10G 2P × 2, 1G 4P …)


def _nic_ports(d):
    """속도별 NIC 포트 수 {'10G': 4, '1G': 2} = 속도마다 Σ 포트(모델 'nG 4Port'의 4, 없으면 1) × 수량
    (2026-12-11: 4포트 NIC 1장이 '1'로 세여 LAN 0이던 것. 속도가 다른 포트는 합치지 않음)"""
    ports = {}
    for p in server_parts(d)['nics']:
        model = text(p.get('model')).upper()
        if not model:
            continue
        m = re.search(r'(\d+)\s*P(?:ORT)?\b', model)
        sp = re.search(r'(\d+(?:\.\d+)?)\s*G', model)
        speed = f'{sp.group(1)}G' if sp else '?'
        ports[speed] = ports.get(speed, 0) + (int(m.group(1)) if m else 1) * (num(p.get('qty')) or 0)
    return ports


def _ports_text(ports):
    return ', '.join(f'{s} {clean_num(n)}포트' for s, n in ports.items()) or 'NIC 없음'


def _has_gpu(d):
    return any(text(p.get('model')) for p in server_parts(d)['gpus'])


def parse_rack_spec(spec_text):
    """'42U/600mm x 1075mm/32A PDU * 4ea' → {u, width, depth, amp, pdu_n}"""
    out = {}
    for part in [p.strip() for p in text(spec_text).split('/') if p.strip()]:
        m = re.search(r'(\d+)\s*U\b', part, re.I)
        if m and 'u' not in out:
            out['u'] = int(m.group(1))
            continue
        m = re.search(r'(\d+)\s*mm\s*[x×*]\s*(\d+)\s*mm', part, re.I)
        if m:
            out['width'], out['depth'] = int(m.group(1)), int(m.group(2))
            continue
        # Dell 표기 '600 x 1200 x 1991(W x D x H)' (2026-12-22 Spec 통일 뒤 Dell 랙 기준 표기)
        m = re.search(r'(\d+)\s*[x×*]\s*(\d+)\s*[x×*]\s*\d+\s*(?:mm)?\s*\(\s*W\s*[x×*]\s*D', part, re.I)
        if m:
            out['width'], out['depth'] = int(m.group(1)), int(m.group(2))
            continue
        m = re.search(r'(\d+)\s*A\b.*?[*x×]\s*(\d+)', part, re.I)
        if m:
            out['amp'], out['pdu_n'] = int(m.group(1)), int(m.group(2))
            continue
        m = re.search(r'(\d+)\s*A\b', part, re.I)
        if m:
            out['amp'] = int(m.group(1))
    return out


def rack_specs(items):
    """ETC Rack 줄(수량 = 랙 수)과 PDU 줄에서 랙 SPEC. 줄이 없으면 기본값 42U 1개"""
    racks = [it for it in items if it.get('block') == 'etc' and text(it.get('kind')).upper() == 'RACK']
    if any(it.get('origin') != 'existing' for it in racks):   # 새 랙을 사면 그 랙, 아니면 기존 랙 Spec (2026-12-10)
        racks = [it for it in racks if it.get('origin') != 'existing']
    pdus = [it for it in items if it.get('block') == 'etc' and text(it.get('kind')).upper() == 'PDU']
    out = []
    for it in racks:
        p = parse_rack_spec(doc_spec(it.get('data')))   # PDU 칸을 이어 붙인 글자 (2026-12-22)
        for _ in range(max(1, _int(it.get('qty'), 1))):
            out.append(dict(p, model=text(it.get('model')), name=text(it.get('name'))))
    if not out:
        out = [{}]
    if pdus:   # PDU 줄이 따로 있으면 그 Spec을 우선 (A·수량)
        p = parse_rack_spec(doc_spec(pdus[0].get('data')))
        n = _int(pdus[0].get('qty'))
        for r in out:
            r.setdefault('amp', p.get('amp'))
            if n and not r.get('pdu_n'):
                r['pdu_n'] = max(1, n // len(out))
    for r in out:
        r['u'] = r.get('u') or DEFAULT_U
    return out


def spec_text(r):
    """SPEC 칸 글: Rack Size, PDU"""
    size = f"{r['u']}U" + (f" x {r['width']} x {r['depth']} mm ( H x W x D)" if r.get('width') else '')
    pdu = '상 : 단상, 선식 : 3선식'
    if r.get('amp'):
        pdu += f", 전압 : {r['amp']}A, 전력 : {r['amp'] * VOLT}W" + (f" * {r['pdu_n']}EA" if r.get('pdu_n') else '')
    return size, pdu


def _disk_count_size(d):
    """스토리지 디스크 (개수 합, 가장 큰 디스크 TB, 3.5인치로 볼지)"""
    n, big, large = 0, 0.0, False
    for p in (d.get('disks') or []):
        c = num(p.get('count')) if p.get('count') not in (None, '') else num(p.get('qty'))
        c = c or 0
        size = num(p.get('size')) or 0
        tb = size / 1000 if text(p.get('unit')).upper().startswith('G') else size
        n += c
        big = max(big, tb)
        if c and (tb >= 4 or 'NL' in text(p.get('type')).upper()):
            large = True
    return int(n), big, large


def auto_shelves(it):
    """스토리지 줄 → (선반 수, 선반 크기 U, 근거 글)"""
    d = it.get('data') or {}
    model = f"{text(it.get('maker'))} {text(it.get('model'))}"
    n, _, large = _disk_count_size(d)
    if not SHELF_MODEL.search(model) or not n:
        return 0, 3, '본체에 디스크가 들어가는 모델 (선반 수는 직접 입력)'
    if large:
        k = math.ceil(n / 15)
        return k, 3, f'3.5인치 디스크 {n}개 ÷ 선반 15개 = {k}'
    k = max(0, math.ceil((n - 25) / 25))
    return k, 2, f'2.5인치 디스크 {n}개: 본체 25개' + (f' + 선반 {k}개(25개씩)' if k else '로 충분')


def clean_extra(raw):
    """직접 넣은 장비 [{key: 'm<번호>', host, kind, size, w, lan, pip, priv, model}] (2026-12-16)"""
    out, seen = [], set()
    for v in (raw or [])[:MAX_EXTRA]:
        if not isinstance(v, dict):
            continue
        k = text(v.get('key'))[:10]
        if not re.fullmatch(r'm\d+', k) or k in seen:
            continue
        seen.add(k)
        kind = v.get('kind') if v.get('kind') in KIND_LABEL else 'etc'
        out.append({'key': k, 'host': text(v.get('host'))[:80] or KIND_LABEL[kind], 'kind': kind,
                    'model': text(v.get('model'))[:80], 'size': max(1, min(10, _int(v.get('size'), 1)))})
    return out


def devices(items, data=None):
    """구매 사양 줄 → 랙 장비 목록 (자동값 포함). License·Rack·PDU는 뺀다. 기존 장비는 existing=True
    data(편집값)가 있으면 스토리지 디스크 선반 수(units[키].shelf)와 직접 넣은 장비(extra)도 붙임 (2026-12-16)"""
    from . import spec
    calc = spec.compute(items) if items else {'rows': []}
    calc_of = {id(it): c for it, c in zip(items, calc['rows'])}
    out, warnings = [], []
    for it in items:
        block, d = it.get('block'), it.get('data') or {}
        if block == 'license':
            continue
        kind_txt = text(it.get('kind')).upper()
        if block == 'server':
            gpu = _has_gpu(d)
            entry = bool(ENTRY_MODEL.search(text(it.get('model'))))
            kind = 'ctr' if entry else ('gpu' if gpu else 'server')
            size = 2 if (gpu or TWO_U_MODEL.search(text(it.get('model')))) and not entry else 1
        elif block == 'storage':
            kind, size = 'storage', 2
        elif block == 'nw':
            kind, size = 'switch', 1
        elif block == 'etc' and kind_txt == 'SAN':
            kind, size = 'switch', 1
        elif block == 'etc' and kind_txt == 'KVM':
            kind, size = 'kvm', 1
        elif block == 'etc' and kind_txt in ('RACK', 'PDU'):
            continue
        else:
            if block == 'etc':
                warnings.append(f"ETC '{it.get('name') or it.get('model') or kind_txt}'(유형 {it.get('kind') or '-'})은 랙에 넣을지 몰라 빼었습니다.")
            continue
        qty = max(1, _int(it.get('qty'), 1))
        c = calc_of.get(id(it)) or {}
        guests = int(num(c.get('guest')) or 0) if block == 'server' else 0
        nics = _nic_ports(d) if block == 'server' else {}
        names = unit_names(it.get('name') or it.get('model') or KIND_LABEL[kind], qty)
        for i in range(qty):
            vm = guests // qty + (1 if i < guests % qty else 0)
            if kind == 'ctr':
                lan, why_lan = 1, '엔트리급(CTR·CLT)은 1회선'
            elif kind in SERVER_KINDS:
                # 같은 속도 포트가 4개 이상 = Public, 아니면 MIRERO 회선만 (2026-12-11)
                lan = 2 if any(n >= PUBLIC_MIN_PORTS for n in nics.values()) else 0
                why_lan = f'NIC {_ports_text(nics)} → ' + ('Public A/S 2회선' if lan else
                                                           f'같은 속도 {PUBLIC_MIN_PORTS}포트 미만, MIRERO 회선만')
            else:
                lan, why_lan = 0, '서버가 아님'
            out.append({
                'key': f"{it.get('id')}#{i}", 'item_id': it.get('id'), 'host': names[i], 'model': text(it.get('model')),
                'maker': text(it.get('maker')), 'kind': kind, 'block': block, 'project': it.get('project'),
                'existing': it.get('origin') == 'existing',
                'auto_size': size,
                'auto': {'lan': lan, 'pip': 1 if lan else 0, 'ha': 0, 'vm': vm, 'priv': PRIVATE[kind]},
                'why': {'lan': why_lan, 'pip': '회선 수와 관계없이 서비스 IP 1개' if lan else 'LAN 없음',
                        'ha': 'HA용 신청 수 (직접 입력)',
                        'vm': f'SW-수량산정 VM {vm}개' if vm else 'VM 없음',
                        'priv': {'switch': '관리 포트 1', 'kvm': '해당 없음', 'storage': '스토리지 관리 포트 (모델별로 고침)'}
                        .get(kind, 'iLO + L2 내부망, 서버는 2 고정')},
            })
            if kind == 'storage':   # 디스크 선반 (DAE): 본체 바로 위에 따로 한 대씩
                auto_n, shelf_u, why = auto_shelves(it)
                key = f"{it.get('id')}#{i}"
                e = ((data or {}).get('units') or {}).get(key) or {}
                n_sh = max(0, min(MAX_SHELVES, _int(e.get('shelf'), auto_n)))
                body = out[-1]
                body['auto_shelf'], body['shelf'], body['why']['shelf'] = auto_n, n_sh, why
                if n_sh:
                    body['ctrl'] = True   # 선반이 있으면 본체는 컨트롤러 (전력 330W)
                    body['host'] = f"{names[i]} Controller" if 'CONTROL' not in names[i].upper() else names[i]
                for k in range(1, n_sh + 1):
                    out.append({
                        'key': f'{key}s{k}', 'item_id': it.get('id'), 'host': f"{text(it.get('model')) or names[i]} Disk Shelf #{k}",
                        'model': text(it.get('model')), 'maker': text(it.get('maker')), 'kind': 'shelf', 'block': block,
                        'project': it.get('project'), 'existing': it.get('origin') == 'existing', 'auto_size': shelf_u,
                        'parent': key, 'auto': {'lan': 0, 'pip': 0, 'ha': 0, 'vm': 0, 'priv': 0},
                        'why': {'lan': '디스크 선반', 'pip': 'LAN 없음', 'ha': 'HA용 신청 수 (직접 입력)', 'vm': 'VM 없음',
                                'priv': '선반은 본체(컨트롤러)로 연결'},
                    })
    for x in clean_extra((data or {}).get('extra')):   # 직접 넣은 장비 (구매 사양에 없는 기존 장비 등)
        out.append({'key': x['key'], 'item_id': None, 'host': x['host'], 'model': x['model'], 'maker': '', 'kind': x['kind'],
                    'block': 'extra', 'project': None, 'existing': True, 'auto_size': x['size'], 'manual': True,
                    'auto': {'lan': 0, 'pip': 0, 'ha': 0, 'vm': 0, 'priv': PRIVATE.get(x['kind'], 0)},
                    'why': {'lan': '직접 넣은 장비', 'pip': '직접 입력', 'ha': '직접 입력', 'vm': '직접 입력', 'priv': '직접 입력'}})
    return out, warnings


def _power(kind, size, ctrl=False):
    if kind in ('server', 'ctr'):
        return POWER['server2'] if size >= 2 else POWER['server1']
    if kind == 'storage' and ctrl:
        return POWER['controller']
    return POWER.get(kind, POWER['etc'])


def layout(items, data=None, product=''):
    """자동값 + 편집값 → 랙 배치·실장 표·요약표. data는 ReviewDiagram.data (편집값만)"""
    data = data or {}
    edits = {k: v for k, v in (data.get('units') or {}).items() if isinstance(v, dict)}
    devs, warnings = devices(items, data)
    racks = rack_specs(items)
    keys = {d['key'] for d in devs}
    stale = sorted(k for k in edits if k not in keys)

    for d in devs:
        e = edits.get(d['key'], {})
        d['size'] = max(1, min(10, _int(e.get('size'), d['auto_size'])))
        d['auto']['w'] = _power(d['kind'], d['size'], d.get('ctrl'))
        d['why']['w'] = {'gpu': 'GPU 서버 일괄 값'}.get(d['kind'], '디스크 선반이 있어 컨트롤러 값' if d.get('ctrl') else
                                                   f"{d['size']}U {KIND_LABEL[d['kind']]} 일괄 값")
        d['val'] = {k: (_int(e[k], d['auto'][k]) if k in e else d['auto'][k]) for k in VALUE_KEYS}
        d['edited'] = sorted(k for k in EDIT_KEYS if k in e)

    # 배치: 고정 위치(편집값 u·rack)를 먼저 놓고 나머지를 규칙대로
    occ = [[None] * (r['u'] + 1) for r in racks]

    def free(ri, u, h):
        top = racks[ri]['u']
        return 1 <= u and u + h - 1 <= top and all(occ[ri][x] is None for x in range(u, u + h))

    def put(d, ri, u):
        d['rack'], d['u'] = ri + 1, u
        for x in range(u, u + d['size']):
            occ[ri][x] = d['key']

    unplaced = []
    for d in devs:
        e = edits.get(d['key'], {})
        ri, u = _int(e.get('rack'), 1) - 1, _int(e.get('u'))
        d['rack'] = d['u'] = None
        if u is not None and 0 <= ri < len(racks) and free(ri, u, d['size']):
            put(d, ri, u)

    def place(d, order):
        for ri in range(len(racks)):
            for u in order(racks[ri]['u'], d['size']):
                if free(ri, u, d['size']):
                    return put(d, ri, u)
        unplaced.append(d)

    down = lambda top, h: range(top - h + 1, 0, -1)          # noqa: E731
    up = lambda top, h: range(1, top - h + 2)                # noqa: E731
    mid = lambda top, h: list(range(top // 2 + 1, top - h + 2)) + list(range(top // 2, 0, -1))   # noqa: E731
    below_kvm = lambda top, h: list(range(top // 2, 0, -1)) + list(range(top // 2 + 1, top - h + 2))  # noqa: E731
    rest = [d for d in devs if d['u'] is None]
    # 기존 장비는 이미 랙에 달려 있으므로 먼저 놓고, 신규는 그 위(빈 자리)에 쌓는다 (2026-12-10)
    for group in ([d for d in rest if d.get('existing')], [d for d in rest if not d.get('existing')]):
        for kinds, order in ((('switch',), down), (('storage', 'shelf'), up), (('kvm',), mid), (('ctr',), below_kvm),
                             (('gpu',), up), (('server', 'etc'), up)):
            for d in group:
                if d['kind'] in kinds:
                    place(d, order)
    for d in unplaced:
        warnings.append(f"빈 자리가 없어 '{d['host']}'을(를) 랙에 넣지 못했습니다.")

    placed = [d for d in devs if d['u'] is not None]
    for ri, r in enumerate(racks):
        r['no'] = ri + 1
        r['size_text'], r['pdu_text'] = spec_text(r)
        user = (data.get('spec') or {}).get(str(ri + 1)) or {}
        r['size_text'] = user.get('rack_size') or r['size_text']
        r['pdu_text'] = user.get('pdu') or r['pdu_text']
        m = re.search(r'(\d+)\s*W\s*\*\s*(\d+)', r['pdu_text'])
        r['pdu_capacity'] = int(m.group(1)) * int(m.group(2)) // 2 if m else None   # 이중화(A/B) 기준 가용
        r['power'] = sum(d['val']['w'] for d in placed if d['rack'] == ri + 1)
        if r['pdu_capacity'] and r['power'] > r['pdu_capacity']:
            warnings.append(f"랙 {ri + 1}: 총 전력 {r['power']}W가 PDU 이중화 기준 가용 {r['pdu_capacity']}W를 넘습니다.")

    return {'racks': racks, 'devices': devs, 'unplaced': [d['key'] for d in unplaced], 'stale': stale,
            'summary': summary(placed, product), 'warnings': warnings,
            'totals': {k: sum(d['val'][k] for d in placed) for k in VALUE_KEYS}}


def _group(devs, key_fn):
    rows = {}
    for d in devs:
        k = key_fn(d)
        if not k:
            continue
        key, name, per, n = k
        g = rows.setdefault(key, {'names': [], 'per': per, 'count': 0})
        if name not in g['names']:
            g['names'].append(name)
        g['count'] += n
    return [{'label': ', '.join(g['names']), 'per': g['per'], 'count': g['count'], 'total': g['per'] * g['count']}
            for g in rows.values()]


def summary(devs, product=''):
    """실장 표를 집계한 요약표 5개 (전기, Public LAN, Public IP, Virtual IP, Private LAN)"""
    pre = f'{product} ' if product else ''

    def srv(d, with_u=True):
        if d['kind'] == 'ctr':
            return 'Control PC'
        return f"{pre}{d['size']}U Server" if with_u else f'{pre}Server'

    def other(d):
        return d['model'] or KIND_LABEL[d['kind']]

    def power(d):
        w = d['val']['w']
        if not w:
            return None
        if d['kind'] in SERVER_KINDS:
            return ('s', d['size'], w), srv(d), w, 1
        if d['kind'] == 'storage':
            return ('st', d['model'], w), other(d) + (' Controller' if d.get('ctrl') else ''), w, 1
        if d['kind'] == 'shelf':
            return ('sh', d['model'], w), f"{d['model']} Disk Shelf".strip(), w, 1
        if d['kind'] == 'etc':
            return ('e', d['host'], w), d['host'], w, 1
        return ('n', w), 'KVM' if d['kind'] == 'kvm' else 'Switch', w, 1

    def by(k):
        def f(d):
            v = d['val'][k]
            if not v or d['kind'] not in SERVER_KINDS:
                return None
            return (d['kind'] == 'ctr', d['size'], v), srv(d), v, 1
        return f

    def priv(d):
        v = d['val']['priv']
        if not v:
            return None
        if d['kind'] in SERVER_KINDS:
            return ('s', v), srv(d, False), v, 1
        if d['kind'] == 'storage':
            return ('st', d['model'], v), other(d), v, 1
        if d['kind'] == 'etc':
            return ('e', d['host'], v), d['host'], v, 1
        return ('n', v), 'Switch', v, 1

    ha = sum(d['val']['ha'] for d in devs)
    vm = sum(d['val']['vm'] for d in devs)
    vip = [r for r in ({'label': f'{pre}(HA)', 'per': 1, 'count': ha, 'total': ha},
                       {'label': f'{pre}VM', 'per': 1, 'count': vm, 'total': vm}) if r['count']]
    tables = [('power', '전기', '전력', 'W', _group(devs, power)),
              ('lan', 'Public LAN', 'LAN', 'ea', _group(devs, by('lan'))),
              ('pip', 'Public IP', 'IP', 'ea', _group(devs, by('pip'))),
              ('vip', 'Virtual IP', 'IP', 'ea', vip),
              ('priv', 'Private LAN', 'LAN', 'ea', _group(devs, priv))]
    return [{'key': k, 'title': t, 'col': col, 'unit': u, 'rows': rows, 'total': sum(r['total'] for r in rows)}
            for k, t, col, u, rows in tables]


def clean_data(data, items=None):
    """편집값 검사: 숫자만, 키·칸 이름 제한. 자동값과 같은 값은 버린다(저장은 고친 값만)"""
    if not isinstance(data, dict):
        raise ValueError('편집값 형식이 잘못되었습니다.')
    units = {}
    for k, v in (data.get('units') or {}).items():
        if not isinstance(v, dict) or not KEY_RE.fullmatch(str(k)):
            continue
        e = {}
        for f in EDIT_KEYS:
            n = _int(v.get(f))
            if n is not None and 0 <= n <= 100000:
                e[f] = n
        if e:
            units[str(k)] = e
    extra = clean_extra(data.get('extra'))
    if items is not None:   # 자동값과 같은 값은 지운다
        auto = {d['key']: d for d in devices(items, {'units': units, 'extra': extra})[0]}
        for k, e in list(units.items()):
            d = auto.get(k)
            if not d:
                continue
            if e.get('size') == d['auto_size']:
                e.pop('size')
            if 'shelf' in e and e['shelf'] == d.get('auto_shelf'):
                e.pop('shelf')
            if 'shelf' in e and d['kind'] != 'storage':
                e.pop('shelf')
            size = e.get('size', d['auto_size'])
            ref = dict(d['auto'], w=_power(d['kind'], size, d.get('ctrl')))
            for f in VALUE_KEYS:
                if f in e and e[f] == ref[f]:
                    e.pop(f)
            if not e:
                units.pop(k)
    spec_ = {}
    for no, v in (data.get('spec') or {}).items():
        if isinstance(v, dict) and str(no).isdigit():
            s = {f: text(v.get(f))[:200] for f in ('rack_size', 'pdu') if text(v.get(f))}
            if s:
                spec_[str(no)] = s
    out = {}
    if units:
        out['units'] = units
    if spec_:
        out['spec'] = spec_
    if extra:
        out['extra'] = extra
    return out


def edited_count(data):
    return sum(len(v) for v in (data.get('units') or {}).values()) + sum(len(v) for v in (data.get('spec') or {}).values()) \
        + len(data.get('extra') or [])


# ---------------------------------------------------------------------------
# PPT용 엑셀 '랙 실장' 시트 — PPT 엔진(make_ppt.fill_rack)이 A열 표시(RACK·SPEC·HEAD·DEV·TOTAL·SUM)로 읽는다
# ---------------------------------------------------------------------------
SHEET = '랙 실장'
DEV_HEAD = ('No(U)', '크기(U)', 'Product', 'HOST', '전기', 'LAN', 'P.IP', 'V.IP', 'Private', '종류', '모델')


def write_sheet(ws, lay, product_of=None, vms_of=None):
    """layout() 결과를 시트로. product_of(장비) → Product 칸 글, vms_of(장비) → VM 이름 목록 (LAN/IP 별첨용)"""
    from openpyxl.styles import Font, PatternFill
    head_fill = PatternFill('solid', fgColor='DDEBF7')
    tag_font = Font(name='맑은 고딕', size=8, color='A6A6A6')
    bold = Font(name='맑은 고딕', size=9, bold=True)
    product_of = product_of or (lambda d: '')
    vms_of = vms_of or (lambda d: [])
    order = {d['key']: i for i, d in enumerate(lay['devices'])}   # 구매 사양 순서 (LAN/IP 별첨 표 순서)
    ws['B1'] = '랙 실장도 (ADB 심의 > 구성도 편집에서 만든 값 · PPT 랙 실장도 쪽을 이 시트로 그림)'
    ws['B1'].font = bold
    r = 3
    for rk in lay['racks']:
        devs = sorted((d for d in lay['devices'] if d['rack'] == rk['no']), key=lambda d: -(d['u'] + d['size'] - 1))
        ws.append([])
        for row in (('RACK', f"랙 {rk['no']}", rk['u'], 'Rack Size', rk['size_text']),
                    ('SPEC', '', '', 'PDU', rk['pdu_text'])):
            for c, v in enumerate(row, 1):
                ws.cell(r, c, v)
            ws.cell(r, 2).font = bold
            r += 1
        ws.cell(r, 1, 'HEAD')
        for c, v in enumerate(DEV_HEAD, 2):
            ws.cell(r, c, v).fill = head_fill
            ws.cell(r, c).font = bold
        r += 1
        for d in devs:
            v = d['val']
            row = ('DEV', d['u'] + d['size'] - 1, d['size'], product_of(d), d['host'], v['w'], v['lan'], v['pip'],
                   v['ha'] + v['vm'], v['priv'], d['kind'], d['model'], '\n'.join(vms_of(d)) or None, order[d['key']],
                   '기존' if d.get('existing') else None, d.get('maker') or None)   # P열 제조사: 벤더 모양 (2026-12-21)
            for c, val in enumerate(row, 1):
                ws.cell(r, c, val)
            r += 1
        ws.cell(r, 1, 'TOTAL')
        ws.cell(r, 5, '합계').font = bold
        for c, k in zip(range(6, 11), ('w', 'lan', 'pip', 'vip', 'priv')):
            ws.cell(r, c, sum((d['val']['ha'] + d['val']['vm']) if k == 'vip' else d['val'][k] for d in devs)).font = bold
        r += 2
    for t in lay['summary']:
        ws.cell(r, 1, 'SUM')
        ws.cell(r, 2, t['title']).font = bold
        for c, v in zip(range(3, 7), ('항목', t['col'], '서버수', '합계')):
            ws.cell(r, c, v).fill = head_fill
        r += 1
        for row in t['rows']:
            for c, v in enumerate(('SUMROW', t['title'], row['label'], row['per'], row['count'], row['total'], t['unit']), 1):
                ws.cell(r, c, v)
            r += 1
        for c, v in enumerate(('SUMTOTAL', t['title'], '총 합계', '', '', t['total'], t['unit']), 1):
            ws.cell(r, c, v)
        ws.cell(r, 6).font = bold
        r += 2
    for row in ws.iter_rows(min_col=1, max_col=1):
        row[0].font = tag_font
    for col, w in zip('ABCDEFGHIJKL', (8, 8, 8, 14, 28, 8, 6, 6, 6, 8, 10, 18)):
        ws.column_dimensions[col].width = w
