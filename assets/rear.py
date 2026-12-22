"""장비 후면 포트 (2026-12-15 박동인) — 사이트 현황(랙 장비)·사내 입고 공통

목적: 포트에 여유가 있는지 보기. 장비마다 후면 구성(layout)과 포트 연결(links)을 JSON 하나에 둔다.
  rear = {'layout': {...}, 'links': {포트 id: {'dev': 장비 id, 'port': 상대 포트 id, 'cable': 케이블, 'note': ''}
                                              | {'text': '랙 밖 대상', 'cable': .., 'note': ..}}}
  사이트 현황 ServerAsset → specs['rear'], 사내 입고 IntakeServer → rear 칸.
같은 랙 장비끼리는 한쪽에서 이으면 반대쪽도 같이 이어진다 (양쪽 links에 서로를 적음).

1단계(이번): 서버 — MGMT 포트만 있는 기본 그림 + Riser(슬롯) + 카드(NIC·HBA)를 끌어 넣기.
            스위치 — 포트 수만큼 기본 그림 (편집기는 2단계). 스토리지 — 3단계(DPE·DAE·SAS 케이블).
포트 id는 Riser id(r1, r2 …)·슬롯·포트 번호로 정해 두어, 다른 Riser를 빼도 남은 포트의 연결이 그대로 남는다.
"""
from assets.services import ValidationError

CABLES = ['UTP (Cat6)', 'DAC', 'AOC', '광 MM (LC-LC)', '광 SM (LC-LC)', 'FC', 'SAS', '기타']

# 카드: 포트 수·종류·속도. kind = 화면 색, label = 부품 상자 이름
CARDS = {
    'nic1g2': {'label': '1G NIC 2포트', 'ports': 2, 'kind': 'rj45', 'speed': '1G'},
    'nic1g4': {'label': '1G NIC 4포트', 'ports': 4, 'kind': 'rj45', 'speed': '1G'},
    'nic10g1': {'label': '10G NIC 1포트', 'ports': 1, 'kind': 'sfp', 'speed': '10G'},
    'nic10g2': {'label': '10G NIC 2포트', 'ports': 2, 'kind': 'sfp', 'speed': '10G'},
    'nic10gt2': {'label': '10G NIC 2포트 (RJ45)', 'ports': 2, 'kind': 'rj45', 'speed': '10G'},
    'nic25g2': {'label': '25G NIC 2포트', 'ports': 2, 'kind': 'sfp', 'speed': '25G'},
    'hba1': {'label': 'HBA 1포트', 'ports': 1, 'kind': 'fc', 'speed': 'FC'},
    'hba2': {'label': 'HBA 2포트', 'ports': 2, 'kind': 'fc', 'speed': 'FC'},
    # 2026-12-21: Parts 정보에서 자주 나오는 카드 (Parts → 후면 자동 넣기)
    'nic10g4': {'label': '10G NIC 4포트', 'ports': 4, 'kind': 'sfp', 'speed': '10G'},
    'nic25g1': {'label': '25G NIC 1포트', 'ports': 1, 'kind': 'sfp', 'speed': '25G'},
    'nic25g4': {'label': '25G NIC 4포트', 'ports': 4, 'kind': 'sfp', 'speed': '25G'},
    'nic100g2': {'label': '100G NIC 2포트', 'ports': 2, 'kind': 'sfp', 'speed': '100G'},
    'hba4': {'label': 'HBA 4포트', 'ports': 4, 'kind': 'fc', 'speed': 'FC'},
}
RISERS = {
    'riser2': {'label': 'Riser 2슬롯', 'slots': 2},
    'riser3': {'label': 'Riser 3슬롯', 'slots': 3},
    'riser4': {'label': 'Riser 4슬롯', 'slots': 4},   # (2026-12-22) Dell R750·R760 Riser 2 (슬롯 3~6)
}
MAX_RISERS = 5  # (2026-12-22) 모델별 후면 그림: Riser 1~3 + 아래(OCP·FlexibleLOM) 슬롯
SWITCH_PORTS = (8, 12, 16, 24, 28, 48, 52)


def catalog():
    return {'cards': [{'key': k, **v} for k, v in CARDS.items()],
            'risers': [{'key': k, **v} for k, v in RISERS.items()],
            'cables': CABLES, 'max_risers': MAX_RISERS, 'switch_ports': SWITCH_PORTS}


# ---------- 장비 감싸기 (사이트 현황 / 사내 입고) ----------

class Dev:
    """후면을 가진 장비 한 대. scope = 'site' | 'intake'"""

    def __init__(self, scope, obj):
        self.scope, self.obj = scope, obj

    @property
    def id(self):
        return self.obj.id

    @property
    def type(self):
        if self.scope == 'intake':
            return self.obj.asset_type
        return (self.obj.specs or {}).get('asset_type') or 'server'

    @property
    def name(self):
        o = self.obj
        return o.hostname or o.model_name or f'U{o.start_u}'

    @property
    def rack_id(self):
        return self.obj.rack_id

    def get_rear(self):
        raw = self.obj.rear if self.scope == 'intake' else (self.obj.specs or {}).get('rear')
        rear = {'layout': dict((raw or {}).get('layout') or default_layout(self.type)),
                'links': {k: dict(v) for k, v in ((raw or {}).get('links') or {}).items()}}
        if not raw:   # 사이트 현황 스위치의 예전 포트 메모를 처음 한 번 '랙 밖 대상' 연결로 옮겨 읽음
            for n, text in self.legacy_text().items():
                if n.isdigit():
                    rear['links'][f'p{n}'] = {'text': str(text)[:100], 'cable': '', 'note': ''}
        return rear

    def set_rear(self, rear):
        if self.scope == 'intake':
            self.obj.rear = rear
            self.obj.save(update_fields=['rear', 'updated_at'])
            return
        specs = dict(self.obj.specs or {})
        specs['rear'] = rear
        if self.type == 'switch':   # 예전 스위치 포트 그림(specs.switch_ports)도 같은 값으로 (화면 호환)
            specs['switch_ports'] = switch_ports_text(self, rear)
        self.obj.specs = specs
        self.obj.save(update_fields=['specs'])

    def legacy_text(self):
        """사이트 현황 스위치의 예전 포트 메모 {번호: 글자}"""
        if self.scope != 'site' or self.type != 'switch':
            return {}
        return {str(k): v for k, v in ((self.obj.specs or {}).get('switch_ports') or {}).items() if v}


def load(scope, dev_id):
    if scope == 'intake':
        from intake.models import IntakeServer
        return Dev(scope, IntakeServer.objects.select_related('rack').get(id=dev_id))
    if scope == 'site':
        from assets.models import ServerAsset
        return Dev(scope, ServerAsset.objects.select_related('rack').get(id=dev_id))
    raise ValidationError('장비 구분이 올바르지 않습니다.')


def rack_devices(dev):
    if dev.scope == 'intake':
        from intake.models import IntakeServer
        qs = IntakeServer.objects.filter(rack_id=dev.rack_id)
    else:
        from assets.models import ServerAsset
        qs = ServerAsset.objects.filter(rack_id=dev.rack_id)
    return [Dev(dev.scope, o) for o in qs.order_by('-start_u', 'id')]


# ---------- 구성 → 포트 ----------

def default_layout(dev_type):
    if dev_type == 'switch':
        return {'ports': 48, 'uplinks': 4}
    if dev_type == 'server':
        return {'risers': []}
    return {}


def ports(dev_type, layout):
    """구성에서 포트 목록: [{id, label, kind, speed, group}]"""
    out = []
    if dev_type == 'server':
        out.append({'id': 'mgmt', 'label': 'MGMT', 'kind': 'mgmt', 'speed': '1G', 'group': '기본'})
        slot_no = 0
        for r in layout.get('risers', []):
            for si, card in enumerate(r.get('cards', [])):
                slot_no += 1
                if not card or card not in CARDS:
                    continue
                c = CARDS[card]
                for pi in range(c['ports']):
                    out.append({'id': f"{r['id']}s{si + 1}p{pi + 1}", 'label': f'S{slot_no}-{pi + 1}',
                                'kind': c['kind'], 'speed': c['speed'], 'group': f"슬롯 {slot_no} · {c['label']}"})
    elif dev_type == 'switch':
        for i in range(1, int(layout.get('ports') or 0) + 1):
            out.append({'id': f'p{i}', 'label': str(i), 'kind': 'rj45', 'speed': '', 'group': '포트'})
        for i in range(1, int(layout.get('uplinks') or 0) + 1):
            out.append({'id': f'u{i}', 'label': f'U{i}', 'kind': 'sfp', 'speed': '', 'group': '업링크'})
        out.append({'id': 'mgmt', 'label': 'MGMT', 'kind': 'mgmt', 'speed': '1G', 'group': '기본'})
    return out


def clean_layout(dev_type, layout):
    if dev_type == 'server':
        risers, ids = [], set()
        for r in (layout or {}).get('risers', [])[:MAX_RISERS + 1]:
            kind = r.get('kind')
            if kind not in RISERS:
                raise ValidationError('Riser 종류가 올바르지 않습니다.')
            rid = str(r.get('id') or '')
            if not rid.startswith('r') or not rid[1:].isdigit() or rid in ids:
                raise ValidationError('Riser 번호가 올바르지 않습니다.')
            ids.add(rid)
            n = RISERS[kind]['slots']
            cards = list(r.get('cards') or [])[:n] + [None] * max(0, n - len(r.get('cards') or []))
            for c in cards:
                if c is not None and c not in CARDS:
                    raise ValidationError('카드 종류가 올바르지 않습니다.')
            risers.append({'id': rid, 'kind': kind, 'cards': cards})
        if len(risers) > MAX_RISERS:
            raise ValidationError(f'Riser는 {MAX_RISERS}개까지 넣을 수 있습니다.')
        return {'risers': risers}
    if dev_type == 'switch':
        try:
            n, up = int(layout.get('ports')), int(layout.get('uplinks') or 0)
        except (TypeError, ValueError, AttributeError):
            raise ValidationError('포트 수는 숫자로 입력해 주세요.')
        if n not in SWITCH_PORTS or not 0 <= up <= 8:
            raise ValidationError('포트 수가 올바르지 않습니다.')
        return {'ports': n, 'uplinks': up}
    raise ValidationError('이 장비 종류의 후면 구성은 아직 준비 중입니다.')


# ---------- 화면용 ----------

def _label_of(devs, dev_id, port_id):
    d = devs.get(dev_id)
    if not d:
        return '(없는 장비)', port_id
    p = next((p for p in ports(d.type, d.get_rear()['layout']) if p['id'] == port_id), None)
    return d.name, (p['label'] if p else port_id)


def device_view(dev, devs=None):
    devs = devs or {d.id: d for d in rack_devices(dev)}
    rear = dev.get_rear()
    plist = ports(dev.type, rear['layout'])
    links = {}
    for p in plist:
        ln = rear['links'].get(p['id'])
        if ln and ln.get('dev'):
            name, plabel = _label_of(devs, ln['dev'], ln['port'])
            links[p['id']] = {**ln, 'peer': f'{name} · {plabel}', 'peer_name': name, 'peer_port': plabel}
        elif ln and ln.get('text'):
            links[p['id']] = {**ln, 'peer': ln['text']}
    used = len(links)
    return {'id': dev.id, 'scope': dev.scope, 'name': dev.name, 'type': dev.type, 'layout': rear['layout'],
            'model': getattr(dev.obj, 'model_name', '') or '',
            'ports': plist, 'links': links, 'total': len(plist), 'used': used, 'free': len(plist) - used,
            'editable': dev.type in ('server', 'switch')}


def rack_view(dev):
    """같은 랙 장비들의 포트 (연결 상대 고르기용)"""
    devs = {d.id: d for d in rack_devices(dev)}
    out = []
    for d in devs.values():
        v = device_view(d, devs)
        if not v['ports']:
            continue
        out.append({'id': d.id, 'name': d.name, 'type': d.type, 'free': v['free'], 'total': v['total'],
                    'ports': [{'id': p['id'], 'label': p['label'], 'kind': p['kind'], 'used': p['id'] in v['links'],
                               'peer': v['links'].get(p['id'], {}).get('peer', '')} for p in v['ports']]})
    return out


def response(dev):
    devs = {d.id: d for d in rack_devices(dev)}
    return {'device': device_view(dev, devs), 'rack': rack_view(dev), 'catalog': catalog()}


# ---------- 저장 ----------

def _unlink(devs, touched, dev, pid):
    """dev의 pid 연결을 끊고, 같은 랙 상대 쪽도 끊는다"""
    rear = touched.setdefault(dev.id, dev.get_rear())
    ln = rear['links'].pop(pid, None)
    if ln and ln.get('dev') and ln['dev'] in devs:
        peer = devs[ln['dev']]
        prear = touched.setdefault(peer.id, peer.get_rear())
        back = prear['links'].get(ln['port'])
        if back and back.get('dev') == dev.id and back.get('port') == pid:
            prear['links'].pop(ln['port'], None)


def save(dev, data):
    """data = {layout?: 새 구성, links?: {포트 id: None(끊기) | {dev, port, cable, note} | {text, cable, note}}}"""
    from django.db import transaction
    devs = {d.id: d for d in rack_devices(dev)}
    dev = devs.get(dev.id, dev)
    touched = {}
    with transaction.atomic():
        rear = touched.setdefault(dev.id, dev.get_rear())
        if 'layout' in data:
            new_layout = clean_layout(dev.type, data['layout'])
            keep = {p['id'] for p in ports(dev.type, new_layout)}
            # 같은 슬롯이라도 카드가 바뀌면 (예: 10G NIC → HBA) 그 슬롯 포트의 연결은 끊음 (2026-12-21)
            old_cards = {(r['id'], i): c for r in rear['layout'].get('risers', []) for i, c in enumerate(r.get('cards', []))}
            new_cards = {(r['id'], i): c for r in new_layout.get('risers', []) for i, c in enumerate(r.get('cards', []))}
            changed = {f'{rid}s{i + 1}p' for (rid, i), c in new_cards.items() if c and old_cards.get((rid, i)) not in (None, c)}
            keep = {pid for pid in keep if not any(pid.startswith(x) for x in changed)}
            for pid in [p for p in list(rear['links']) if p not in keep]:   # 없어진 포트의 연결은 양쪽 다 끊음
                _unlink(devs, touched, dev, pid)
            rear['layout'] = new_layout
        my_ports = {p['id'] for p in ports(dev.type, rear['layout'])}
        for pid, val in (data.get('links') or {}).items():
            if pid not in my_ports:
                raise ValidationError(f'이 장비에 없는 포트입니다: {pid}')
            _unlink(devs, touched, dev, pid)
            if not val:
                continue
            cable = str(val.get('cable') or '')[:30]
            note = str(val.get('note') or '')[:200]
            if val.get('dev'):
                peer = devs.get(int(val['dev']))
                if not peer:
                    raise ValidationError('같은 랙에 있는 장비만 이을 수 있습니다.')
                ppid = str(val.get('port') or '')
                prear = touched.setdefault(peer.id, peer.get_rear())
                if ppid not in {p['id'] for p in ports(peer.type, prear['layout'])}:
                    raise ValidationError(f"'{peer.name}'에 없는 포트입니다.")
                if peer.id == dev.id and ppid == pid:
                    raise ValidationError('같은 포트끼리는 이을 수 없습니다.')
                other = prear['links'].get(ppid)
                if other:
                    who = other.get('text') or _label_of(devs, other.get('dev'), other.get('port'))[0]
                    _, plabel = _label_of(devs, peer.id, ppid)
                    raise ValidationError(f"'{peer.name}' {plabel} 포트는 이미 '{who}'에 이어져 있습니다.")
                rear['links'][pid] = {'dev': peer.id, 'port': ppid, 'cable': cable, 'note': note}
                prear['links'][ppid] = {'dev': dev.id, 'port': pid, 'cable': cable, 'note': note}
            elif str(val.get('text') or '').strip():
                rear['links'][pid] = {'text': str(val['text']).strip()[:100], 'cable': cable, 'note': note}
        for did, r in touched.items():
            devs.get(did, dev).set_rear(r)
    return response(load(dev.scope, dev.id))


def switch_ports_text(dev, rear):
    """사이트 현황 예전 스위치 그림용 {포트 번호: '장비 · 포트'}"""
    out = {}
    devs = None
    for pid, ln in rear.get('links', {}).items():
        if not pid.startswith('p') or not pid[1:].isdigit():
            continue
        if ln.get('dev'):
            devs = devs or {d.id: d for d in rack_devices(dev)}
            name, plabel = _label_of(devs, ln['dev'], ln['port'])
            out[pid[1:]] = f'{name} {plabel}'
        elif ln.get('text'):
            out[pid[1:]] = ln['text']
    return out
