"""HW 아키텍처 편집 (구성도 편집 'HW 아키텍처' 탭, 2026-12-08)

심의 PPT 'Technical Architecture 변화 (HW Configuration)' 쪽의 TO-BE 줄을 값으로 편집한다.
  - 서버: SW 아키텍처와 같은 묶음(DB-A·DB-S → DB-A/S). 라벨 = 호스트 / (제조사/모델 / 클럭, CPU/코어, 메모리), 아이콘 = 대수
  - 상태(박스 색): 신규·증설·해지·투자없음. 기본은 신규, 기존 장비는 투자없음
  - 망 연결(세로선): 서비스 Active·서비스 Standby·관리용(위쪽 선), SAN·미래로(아래쪽 선)
      기본: Active = 랙 실장도 LAN이 있는 서버, Standby = LAN 2회선, 관리용 = 모두, SAN = HBA가 있는 서버, 미래로 = 모두
  - 스토리지 라벨: 모델 아래 '(Usable 48TB)'. 구매 사양에서 모르면 '(Usable ooTB)'로 쓰고 화면에서 직접 입력 (2026-12-10)
  - VM: '리소스 산정' 탭 VM 이름을 서버 아래에 (엑셀 '리소스 산정' 시트와 같은 값)
  - 스토리지·SAN 스위치·L2 스위치: 아래 줄에 상자로 (스토리지·SAN 스위치 = SAN, 스위치 = 미래로)
  - 구역(2026-12-09): 기존 장비는 AS-IS 줄, 신규는 TO-BE 줄 ('구분/구성' 표의 두 줄). 화면에서 끌어 옮기거나 고를 수 있음
    (2026-12-10) TO-BE 줄 = AS-IS 장비를 그대로 내리고 + 신규. 상태 색은 TO-BE 줄에만 (AS-IS 줄은 흰색)
  - 저장 형식(ReviewDiagram kind='hw'): {'order': [서버 키], 'dorder': [장비 키], 'boxes': {키: {status, nets, row}}}  (고친 값만)
  - 엑셀 'HW 구성' 시트(A열 꼬리표) → 엔진 fill_hw_config가 TO-BE 줄을 다시 그림
"""
import re

from .spec import text, num, clean_num

SHEET = 'HW 구성'
STATUS = ['신규', '증설', '해지', '투자없음']
NETS = [('act', '서비스 Active'), ('stb', '서비스 Standby'), ('mgmt', '관리용'), ('san', '스토리지 SAN'), ('mir', '미래로')]
NET_KEYS = [k for k, _ in NETS]
SPLITS = ('one', 'two')   # AS-IS·TO-BE 쪽: 한 쪽 / 두 쪽 (없으면 자동: 장비가 많을 때만 나눔)
ROWS = ['asis', 'tobe']
ROW_LABEL = {'asis': 'AS-IS', 'tobe': 'TO-BE'}
FIELDS = ('status', 'nets', 'row', 'usable')
USABLE_BLANK = 'ooTB'   # 스토리지 usable을 모를 때 PPT에 쓰는 자리 글 (사용자가 채움, 2026-12-10)
DEV_NETS = {'storage': ['san'], 'san': ['san'], 'switch': ['mir']}


def _mem_text(it):
    from . import spec
    d = it.get('data') or {}
    g, q = spec._mem_gb(d.get('mem')), num(d.get('mem_qty'))
    return f'{clean_num(g * q)}GB' if g is not None and q else ''


def auto_items(items, res_data=None, master=None):
    """자동 서버 박스·아래 장비 목록"""
    from . import spec, rack, resource
    from .engine.make_ppt import group_servers_by_role
    if not items:
        return [], []
    calc = spec.compute(items, master)
    calc_of = {id(it): c for it, c in zip(items, calc['rows'])}
    lan = {}
    for d in rack.devices(items)[0]:
        lan[d['item_id']] = max(lan.get(d['item_id'], 0), d['auto']['lan'])
    guests = resource.guest_names(items, res_data)
    srv = [it for it in items if it.get('block') == 'server']
    rows = []
    for it in srv:
        c = calc_of[id(it)]
        d = it.get('data') or {}
        rows.append({'host': spec._host_name(it), 'qty': num(it.get('qty')) or 1,
                     'origin': '기존' if it.get('origin') == 'existing' else '신규',
                     'manuf': text(it.get('maker')), 'model': text(it.get('model')),
                     'speed': text(c.get('clock')) or '-', 'core': text(c.get('cores')) or '-',
                     'cpu_qty': text(clean_num(num(d.get('cpu_qty')))), 'mem': _mem_text(it), '_it': it})
    by_host = {}
    for r in rows:
        by_host.setdefault(r['host'], []).append(r['_it'])
    boxes, seen = [], set()
    for g in group_servers_by_role([{k: v for k, v in r.items() if k != '_it'} for r in rows]):
        its = []
        for h in g['members']:
            for it in by_host.get(h, []):
                if all(it is not x for x in its):
                    its.append(it)
        key = g['host']
        while key in seen:
            key += '*'
        seen.add(key)
        spec_ = []
        if g.get('speed', '-') not in ('-', '') and g.get('core', '-') not in ('-', ''):
            spec_.append(f"{g['speed']}GHz, {g.get('cpu_qty') or 1}P/{g['core']}C")
        if g.get('mem'):
            spec_.append(f"{g['mem']} MEM")
        gpus = [p for it in its for p in spec.server_parts(it.get('data') or {})['gpus'] if text(p.get('model'))]
        if gpus:
            spec_.append(f"{text(gpus[0].get('model'))}*{clean_num(num(gpus[0].get('qty'))) or 1}")
        ln = max([lan.get(it.get('id'), 0) for it in its] + [0])
        hba = any(spec.server_parts(it.get('data') or {})['hbas'] for it in its)
        vmh = [{'host': spec._host_name(it), 'vms': guests.get(str(it.get('id')), [])} for it in its
               if guests.get(str(it.get('id')))]
        boxes.append({
            'key': key, 'title': g['host'], 'qty': int(g['qty']),
            'lines': [f"({g.get('manuf', '')}/{g.get('model', '')}" + ('' if spec_ else ')')] + ([', '.join(spec_) + ')'] if spec_ else []),
            # 기존 서버 부품 증설 = 증설 (2026-12-09)
            'status': '증설' if any(spec.server_grow(it) for it in its) else '투자없음' if g.get('origin') == '기존' else '신규',
            'nets': {'act': ln >= 1, 'stb': ln >= 2, 'mgmt': True, 'san': bool(hba), 'mir': True},
            'vmhosts': vmh, 'row': 'asis' if g.get('origin') == '기존' else 'tobe',
        })
    devs = []
    for it in items:
        block, kind_txt = it.get('block'), text(it.get('kind')).upper()
        if block == 'storage':
            kind = 'storage'
        elif block == 'nw':
            kind = 'san' if 'SAN' in (kind_txt + text(it.get('name')).upper()) else 'switch'
        elif block == 'etc' and kind_txt == 'SAN':
            kind = 'san'
        else:
            continue
        name = text(it.get('name')) or text(it.get('model'))
        c = calc_of[id(it)]
        usable = ''
        if kind == 'storage':
            usable = _auto_usable(it, c)
            lines = [f'{name} Storage' if 'STORAGE' not in name.upper() else name,
                     f"{text(it.get('maker'))} {text(it.get('model'))}".strip()]
        else:
            lines = [name or ('SAN Switch' if kind == 'san' else 'Switch'), f"{text(it.get('maker'))} {text(it.get('model'))}".strip()]
        key = f"dev:{it.get('id')}"
        devs.append({'key': key, 'kind': kind, 'title': lines[0], 'lines': lines[1:], 'qty': int(num(it.get('qty')) or 1),
                     # 기존 스토리지 + 디스크 증설 = 증설 (2026-12-09)
                     'status': '증설' if c.get('origin') == 'mixed' else '투자없음' if it.get('origin') == 'existing' else '신규',
                     'nets': {k: k in DEV_NETS[kind] for k in NET_KEYS},
                     'row': 'asis' if it.get('origin') == 'existing' else 'tobe', 'usable': usable})
    return boxes, devs


def _auto_usable(it, c):
    """스토리지 usable 자동값: 구매 사양 디스크 줄(DAE 제외)의 usable 합 (단위별). 하나라도 모르면 ''"""
    ds = [(dc, dk) for dc, dk in zip(c.get('disks') or [], (it.get('data') or {}).get('disks') or []) if not dc.get('dae')]
    if not ds or any(num(dc.get('usable')) is None for dc, _ in ds):
        return ''
    from .spec import _size_gb
    units = {(text(dk.get('unit')) or 'TB').upper() for _, dk in ds}
    if len(units) == 1:   # 단위가 같으면 그 단위로 합
        return f"{clean_num(round(sum(num(dc['usable']) for dc, _ in ds), 1))}{units.pop()}"
    gb = sum(_size_gb(dc['usable'], text(dk.get('unit')) or 'TB') for dc, dk in ds)   # 섞이면 TB로 (1TB = 1000GB, 구매 사양과 같은 규칙)
    return f'{clean_num(round(gb / 1000, 1))}TB'


def usable_text(v):
    """usable 입력값 → 글. 숫자만 쓰면 TB를 붙임, 비면 자리 글 ooTB"""
    s = text(v).replace(' ', '')
    if not s:
        return USABLE_BLANK
    return f'{s}TB' if re.fullmatch(r'\d+(\.\d+)?', s) else s


def usable_line(v):
    return f'(Usable {usable_text(v)})'


def _clean_entry(v):
    e = {}
    if not isinstance(v, dict):
        return e
    if v.get('status') in STATUS:
        e['status'] = v['status']
    if isinstance(v.get('nets'), dict):
        e['nets'] = {k: bool(v['nets'].get(k)) for k in NET_KEYS}
    if v.get('row') in ROWS:
        e['row'] = v['row']
    if isinstance(v.get('usable'), str):
        e['usable'] = text(v['usable'])[:40]
    return e


def clean_data(data, items=None, res_data=None):
    if not isinstance(data, dict):
        raise ValueError('HW 아키텍처 편집값 형식이 잘못되었습니다.')
    auto = None
    if items is not None:
        b, d = auto_items(items, res_data)
        auto = {x['key']: x for x in b + d}
        srv_keys = [x['key'] for x in b]
    out_boxes = {}
    for k, v in (data.get('boxes') or {}).items():
        k = text(k)[:100]
        e = _clean_entry(v)
        if auto is not None:
            a = auto.get(k)
            if a is None:
                continue
            if a.get('kind') != 'storage':
                e.pop('usable', None)
            for f in list(e):
                if e[f] == a.get(f):
                    e.pop(f)
        if e:
            out_boxes[k] = e
    out = {}
    order = [text(k) for k in (data.get('order') or []) if isinstance(k, str)][:60]
    dorder = [text(k) for k in (data.get('dorder') or []) if isinstance(k, str)][:60]
    if auto is not None:
        order = [k for k in order if k in auto and not k.startswith('dev:')]
        if order == srv_keys[:len(order)] and len(order) == len(srv_keys):
            order = []
        dev_keys = [x['key'] for x in d]
        dorder = [k for k in dorder if k in dev_keys]
        if dorder == dev_keys:
            dorder = []
    if order:
        out['order'] = order
    if dorder:
        out['dorder'] = dorder
    if data.get('split') in SPLITS:
        out['split'] = data['split']
    if out_boxes:
        out['boxes'] = out_boxes
    return out


def layout(items, data=None, res_data=None, master=None):
    data = data or {}
    boxes, devs = auto_items(items, res_data, master)
    by = {b['key']: b for b in boxes}
    order = [k for k in data.get('order') or [] if k in by]
    order += [b['key'] for b in boxes if b['key'] not in order]
    edits = data.get('boxes') or {}
    dby = {d['key']: d for d in devs}
    dorder = [k for k in data.get('dorder') or [] if k in dby]
    dorder += [d['key'] for d in devs if d['key'] not in dorder]

    def apply(a):
        e = edits.get(a['key']) or {}
        b = dict(a, **{f: e[f] for f in FIELDS if f in e and f in a})
        b['edited'] = sorted(f for f in FIELDS if f in e and f in a)
        b['auto'] = {f: a[f] for f in FIELDS if f in a}
        return b
    known = set(by) | set(dby)
    return {'boxes': [apply(by[k]) for k in order], 'devices': [apply(dby[k]) for k in dorder],
            'stale': [k for k in edits if k not in known], 'nets': NETS, 'status': STATUS, 'rows': ROWS,
            'split': data.get('split') if data.get('split') in SPLITS else 'auto'}


def edited_count(data):
    return (1 if (data or {}).get('split') else 0) + len((data or {}).get('boxes') or {}) + (1 if (data or {}).get('order') else 0)


def write_sheet(ws, lay):
    """'HW 구성' 시트: A열 꼬리표 SRV/VMH/VM/DEV. 엔진 make_ppt.read_hw_config가 읽음"""
    from openpyxl.styles import Font, PatternFill
    head = ['꼬리표', '이름', '라벨 2줄', '라벨 3줄', '대수', '상태'] + [label for _, label in NETS] + ['종류', '구역']
    for i, h in enumerate(head, 1):
        c = ws.cell(1, i, h)
        c.fill = PatternFill('solid', fgColor='DDEBF7')
        c.font = Font(bold=True)
    r = 2

    def put(tag, b, kind=''):
        nonlocal r
        lines = b['lines'] + ([usable_line(b.get('usable'))] if kind == 'storage' else []) + ['', '']
        vals = [tag, b['title'], lines[0] or None, lines[1] or None, b['qty'], b['status']] + \
            [1 if b['nets'].get(k) else 0 for k in NET_KEYS] + [kind or None, ROW_LABEL.get(b.get('row'), 'TO-BE')]
        for i, v in enumerate(vals, 1):
            ws.cell(r, i, v)
        r += 1
    for b in lay['boxes']:
        put('SRV', b)
        for vh in b['vmhosts']:
            ws.cell(r, 1, 'VMH')
            ws.cell(r, 2, vh['host'])
            r += 1
            for vm in vh['vms']:
                ws.cell(r, 1, 'VM')
                ws.cell(r, 2, vm)
                r += 1
    for d in lay['devices']:
        put('DEV', d, d['kind'])
    if lay.get('split') in SPLITS:
        ws.cell(r, 1, 'OPT')
        ws.cell(r, 2, 'split')
        ws.cell(r, 3, lay['split'])
    ws.column_dimensions['B'].width = 28
    ws.column_dimensions['C'].width = 26
    ws.column_dimensions['D'].width = 30
