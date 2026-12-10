"""SW 아키텍처 편집 (구성도 편집 'SW 아키텍처' 탭, 2026-12-08)

심의 PPT 'Technical Architecture 변화 (SW Configuration)' 쪽을 값으로 편집한다.
  - 서버 박스: 구매 사양 서버를 PPT 엔진과 같은 규칙(group_servers_by_role)으로 묶음 (예: DB-A·DB-S → DB-A/S)
  - 박스 안 프로그램(위→아래 순서, OS는 맨 아래 고정): 기본값은 SW-수량산정에서 그 서버에 잡힌 제품 (Rose HA·Oracle·vSphere 등)
  - VM 박스: '리소스 산정' 탭의 VM 이름을 같은 규칙으로 묶음 (예: AGS-WEB-01·02 → AGS-WEB-01/02), 안에 프로그램
  - Public(빨강)·Private(파랑) 선: Public은 랙 실장도 LAN이 있는 서버만 기본으로 켬
  - 저장 형식(ReviewDiagram kind='sw'): {'title': 글, 'titles': {과제 id: 틀 제목}, 'order': [박스 키], 'boxes': {박스 키: {고친 칸만}}}
  - 과제(제품)가 둘 이상이면 과제마다 바깥 틀을 따로 그림 (시트 FRAME 줄)
    박스 키 = 자동 박스 이름. 사양이 바뀌어 키가 사라지면 그 편집값은 쓰지 않는다.
  - 엑셀 'SW 구성' 시트(A열 꼬리표)를 엔진 fill_sw_config가 읽어 그 쪽을 다시 그림
  - 구역(2026-12-09): 기존 서버는 AS-IS(쪽 위), 신규는 TO-BE(쪽 아래). 박스마다 'row'로 바꿀 수 있음
    (2026-12-10) TO-BE 칸 = AS-IS 박스를 그대로 내리고 + 신규 박스 (기존이 있으면 신규는 연한 파랑 바탕)
  - 직접 넣은 박스(2026-12-09): 서버 없이 S/W만 사는 심의건 등. data['extra'] = [{key: 'm:번호', 박스 칸...}]
"""
import re

from .spec import text, num

SHEET = 'SW 구성'
SW_LABEL = {   # SW-수량산정 제품 키 → 박스 글 (위→아래 순서도 이 순서)
    'roseha_win': 'Rose HA', 'roseha_linux': 'Rose HA', 'rose_mirror': 'Rose Mirror HA',
    'oracle_ee': 'Oracle Enter. 19C', 'oracle_se': 'Oracle Std. 19C', 'mssql': 'MS-SQL 2022',
    'vsphere': 'VMware vSphere Standard',
}
BOX_FIELDS = ('title', 'os', 'programs', 'vms', 'public', 'private', 'row')
SPLITS = ('one', 'two')   # AS-IS·TO-BE 쪽: 한 쪽 / 두 쪽 (없으면 자동: 장비가 많을 때만 나눔)
ROWS = ('asis', 'tobe')
MAX_BOXES, MAX_PROGRAMS, MAX_VMS = 40, 20, 20


def os_label(os_):
    s = text(os_)
    if s.lower().startswith('windows') and 'server' not in s.lower():
        return s.replace('Windows', 'Windows Server', 1).replace('windows', 'Windows Server', 1)
    return s


def _group(names):
    """이름 목록을 엔진 규칙으로 묶음 → [(묶음 이름, [원래 이름...])]"""
    from .engine.make_ppt import group_servers_by_role
    gs = group_servers_by_role([{'host': n, 'qty': 1} for n in names])
    return [(g['host'], g['members']) for g in gs]


def auto_boxes(items, res_data=None):
    """자동 박스 목록 (편집 전)"""
    from . import spec, rack, resource
    from .engine.make_ppt import group_servers_by_role
    if not items:
        return []
    calc = spec.compute(items)
    calc_of = {id(it): c for it, c in zip(items, calc['rows'])}
    lan = {}
    for d in rack.devices(items)[0]:
        lan[d['item_id']] = lan.get(d['item_id'], 0) + d['auto']['lan']
    guests = resource.guest_names(items, res_data)
    srv = [it for it in items if it.get('block') == 'server']   # 신규 = TO-BE, 기존 = AS-IS (2026-12-09)
    rows = [{'host': spec._host_name(it), 'qty': num(it.get('qty')) or 1,
             'origin': '기존' if it.get('origin') == 'existing' else '신규', '_it': it} for it in srv]
    by_host = {}
    for r in rows:
        by_host.setdefault(r['host'], []).append(r['_it'])
    out, seen = [], set()
    for g in group_servers_by_role([{k: v for k, v in r.items() if k != '_it'} for r in rows]):
        its = []
        for h in g['members']:
            for it in by_host.get(h, []):
                if id(it) not in {id(x) for x in its}:
                    its.append(it)
        os_ = text((its[0].get('data') or {}).get('os')) if its else ''
        hyper = bool(re.search(r'vsphere|esxi', os_, re.I))   # VM 호스트는 OS 칸이 하이퍼바이저 (예: vSphere 8.0)
        progs = []
        for k in SW_LABEL:
            if hyper and k == 'vsphere':
                continue
            if any(num((calc_of[id(it)].get('sw') or {}).get(k)) for it in its) and SW_LABEL[k] not in progs:
                progs.append(SW_LABEL[k])
        names = [n for it in its for n in guests.get(str(it.get('id')), [])]
        key = g['host']
        while key in seen:
            key += '*'
        seen.add(key)
        out.append({
            'key': key, 'title': g['host'], 'os': (f'VMware {os_}' if hyper and 'vmware' not in os_.lower() else os_) if hyper else os_label(os_),
            'programs': progs, 'vms': [{'name': n, 'programs': []} for n, _ in _group(names)] if names else [],
            'public': any(lan.get(it.get('id'), 0) > 0 for it in its), 'private': True,
            'origin': g.get('origin', '신규'), 'members': g['members'], 'group': str(its[0].get('project') or '') if its else '',
            'vm_host': any(calc_of[id(it)].get('vm') for it in its),
            'row': 'asis' if g.get('origin') == '기존' else 'tobe',
        })
    return out


def _clean_box(v):
    e = {}
    if not isinstance(v, dict):
        return e
    for f in ('title', 'os'):
        if f in v and isinstance(v[f], str):
            e[f] = text(v[f])[:80]
    if isinstance(v.get('programs'), list):
        e['programs'] = [text(p)[:60] for p in v['programs'][:MAX_PROGRAMS] if text(p)]
    if isinstance(v.get('vms'), list):
        vms = []
        for vm in v['vms'][:MAX_VMS]:
            if isinstance(vm, dict) and text(vm.get('name')):
                vms.append({'name': text(vm['name'])[:60],
                            'programs': [text(p)[:60] for p in (vm.get('programs') or [])[:MAX_PROGRAMS] if text(p)]})
        e['vms'] = vms
    for f in ('public', 'private'):
        if isinstance(v.get(f), bool):
            e[f] = v[f]
    if v.get('row') in ROWS:
        e['row'] = v['row']
    return e


def blank_box(key, title='', row='tobe'):
    return {'key': key, 'title': title or 'SW', 'os': '', 'programs': [], 'vms': [], 'public': False, 'private': True,
            'row': row, 'origin': '추가', 'members': [], 'group': '', 'vm_host': False, 'manual': True}


def clean_extra(raw):
    """직접 넣은 박스 목록 [{key: 'm:번호', 칸...}] (키는 'm:'로 시작, 중복 없음)"""
    out, seen = [], set()
    for v in (raw or [])[:MAX_BOXES]:
        if not isinstance(v, dict):
            continue
        k = text(v.get('key'))[:20]
        if not k.startswith('m:') or k in seen:
            continue
        seen.add(k)
        e = _clean_box(v)
        b = {**blank_box(k), **e}
        if isinstance(v.get('group'), str):
            b['group'] = text(v['group'])[:20]
        out.append(b)
    return out


def default_title(case_title, product):
    return ' - '.join(x for x in (text(case_title), text(product)) if x)


def clean_data(data, items=None, res_data=None, case_title='', product='', projects=None):
    """편집값 검사. 자동값과 같은 칸은 버린다 (저장은 고친 값만)"""
    if not isinstance(data, dict):
        raise ValueError('SW 아키텍처 편집값 형식이 잘못되었습니다.')
    auto = {b['key']: b for b in auto_boxes(items, res_data)} if items is not None else None
    boxes = {}
    for k, v in (data.get('boxes') or {}).items():
        k = text(k)[:100]
        e = _clean_box(v)
        if auto is not None:
            a = auto.get(k)
            if a is None:
                continue
            for f in list(e):
                if e[f] == a[f]:
                    e.pop(f)
        if e:
            boxes[k] = e
    out = {}
    extra = clean_extra(data.get('extra'))
    if extra:
        out['extra'] = [{f: b[f] for f in ('key', 'group', *BOX_FIELDS) if f in b} for b in extra]
    order = [text(k) for k in (data.get('order') or []) if isinstance(k, str)][:MAX_BOXES]
    if auto is not None:
        known = set(auto) | {b['key'] for b in extra}
        order = [k for k in order if k in known]
        if order == [k for k in auto if k in order] + [b['key'] for b in extra if b['key'] in order] \
                and len(order) == len(known):
            order = []
        auto = dict(auto)
    if order:
        out['order'] = order
    if data.get('split') in SPLITS:
        out['split'] = data['split']
    title = text(data.get('title'))[:120] if isinstance(data.get('title'), str) else ''
    if title and title != default_title(case_title, product):
        out['title'] = title
    defaults = {f['key']: f['auto_title'] for f in frames_of(projects, case_title, product)}
    titles = {}
    for k, v in (data.get('titles') or {}).items():
        k, v = text(k)[:20], text(v)[:120] if isinstance(v, str) else ''
        if k in defaults and v and v != defaults[k]:
            titles[k] = v
    if titles:
        out['titles'] = titles
    if boxes:
        out['boxes'] = boxes
    return out


def frames_of(projects, case_title='', product=''):
    """바깥 틀 목록 [{key, auto_title}]. 과제(제품)가 둘 이상이면 과제마다 틀 하나 (예: AMADEUS 가상화 - AMD_가상화 | AMADEUS LLM - LLM)"""
    if projects and len(projects) >= 2:
        return [{'key': str(p['id']), 'auto_title': ' - '.join(x for x in (text(p.get('name')), text(p.get('product'))) if x)}
                for p in projects]
    return [{'key': '', 'auto_title': default_title(case_title, product)}]


def layout(items, data=None, res_data=None, case_title='', product='', projects=None):
    """화면·엑셀용: 자동값에 편집값을 얹은 박스 목록 + 바깥 틀(과제·제품별)"""
    data = data or {}
    auto = auto_boxes(items, res_data) + clean_extra(data.get('extra'))
    by_key = {b['key']: b for b in auto}
    order = [k for k in data.get('order') or [] if k in by_key]
    order += [b['key'] for b in auto if b['key'] not in order]
    edits = data.get('boxes') or {}
    boxes = []
    for k in order:
        a = by_key[k]
        e = edits.get(k) or {}
        b = dict(a, **{f: e[f] for f in BOX_FIELDS if f in e})
        b['edited'] = sorted(f for f in BOX_FIELDS if f in e)
        b['auto'] = {f: a[f] for f in BOX_FIELDS}
        b.setdefault('manual', False)
        boxes.append(b)
    stale = [k for k in edits if k not in by_key]
    frames = frames_of(projects, case_title, product)
    keys = [f['key'] for f in frames]
    for b in boxes:   # 과제가 하나면 모두 한 틀, 과제를 모르는 박스는 첫 틀
        b['group'] = b['group'] if b['group'] in keys and len(keys) > 1 else keys[0]
    boxes.sort(key=lambda b: keys.index(b['group']))   # 틀 순서대로 (틀 안 순서는 그대로)
    titles = data.get('titles') or {}
    for f in frames:
        f['title'] = titles.get(f['key']) or (data.get('title') if f['key'] == '' and data.get('title') else f['auto_title'])
        f['boxes'] = [b['key'] for b in boxes if b['group'] == f['key']]
    frames = [f for f in frames if f['boxes']]
    return {'title': frames[0]['title'] if frames else default_title(case_title, product),
            'auto_title': default_title(case_title, product), 'boxes': boxes, 'frames': frames, 'stale': stale,
            'moved': bool(data.get('order')), 'split': data.get('split') if data.get('split') in SPLITS else 'auto'}


def edited_count(data):
    return (1 if (data or {}).get('split') else 0) + len((data or {}).get('extra') or []) + sum(len(v) for v in ((data or {}).get('boxes') or {}).values()) + (1 if (data or {}).get('order') else 0) \
        + (1 if (data or {}).get('title') else 0) + len((data or {}).get('titles') or {})


def write_sheet(ws, lay):
    """'SW 구성' 시트: A열 꼬리표(TITLE/BOX/PRG/VM/VPRG). 엔진 make_ppt.read_sw_config가 읽음"""
    from openpyxl.styles import Font, PatternFill
    head = PatternFill('solid', fgColor='DDEBF7')
    ws['A1'], ws['B1'] = 'TITLE', lay['title']
    ws['B1'].font = Font(bold=True, size=12)
    ws['A2'], ws['B2'], ws['C2'], ws['D2'], ws['E2'], ws['F2'] = '꼬리표', '이름 (박스·프로그램·VM)', 'Public', 'Private', 'OS', '구역'
    for c in 'ABCDEF':
        ws[f'{c}2'].fill = head
        ws[f'{c}2'].font = Font(bold=True)
    r = 3
    frame_of = {k: f for f in lay.get('frames') or [] for k in f['boxes']}
    cur = None
    for b in lay['boxes']:
        f = frame_of.get(b['key'])
        if f is not None and f is not cur:   # 바깥 틀(과제·제품) 시작
            ws[f'A{r}'], ws[f'B{r}'] = 'FRAME', f['title']
            ws[f'B{r}'].font = Font(bold=True, color='1F3FD0')
            cur = f
            r += 1
        ws[f'A{r}'], ws[f'B{r}'] = 'BOX', b['title']
        ws[f'C{r}'], ws[f'D{r}'], ws[f'E{r}'] = 1 if b['public'] else 0, 1 if b['private'] else 0, b['os'] or None
        ws[f'F{r}'] = 'AS-IS' if b.get('row') == 'asis' else 'TO-BE'
        ws[f'B{r}'].font = Font(bold=True)
        r += 1
        for vm in b['vms']:
            ws[f'A{r}'], ws[f'B{r}'] = 'VM', vm['name']
            r += 1
            for p in vm['programs']:
                ws[f'A{r}'], ws[f'B{r}'] = 'VPRG', p
                r += 1
        for p in b['programs']:
            ws[f'A{r}'], ws[f'B{r}'] = 'PRG', p
            r += 1
    if lay.get('split') in SPLITS:
        ws[f'A{r}'], ws[f'B{r}'], ws[f'C{r}'] = 'OPT', 'split', lay['split']
    ws.column_dimensions['A'].width = 8
    ws.column_dimensions['B'].width = 36
