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
  - 같은 용도 합치기(2026-12-10): 신규 'X-S'와 기존 'X'·'X-A'는 TO-BE에서 한 박스 'X-A/S' (OS·프로그램이 같을 때, VM 이어 붙임).
    다르면 기존 바로 옆에. 박스마다 'pair'(합침 여부)를 고칠 수 있음 (HW 구성도와 같은 규칙)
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
BOX_FIELDS = ('title', 'os', 'vm_os', 'programs', 'vms', 'public', 'private', 'row')   # vm_os: VM들의 OS (무상 Linux 호스트, 2026-12-14)   # + 'pair'(합침 여부, 후보가 있는 박스만, 2026-12-10)
SPLITS = ('one', 'two')   # AS-IS·TO-BE 쪽: 한 쪽 / 두 쪽 (없으면 자동: 장비가 많을 때만 나눔)
LAYOUTS = ('updown',)     # 배치 (2026-12-16): updown = Public·Private 선을 가운데 두고 박스를 위·아래로 (없으면 선 아래 한 줄)
FONT_MIN, FONT_MAX = 50, 150   # 글자 크기 % (없으면 100 = 자동 크기)
ROWS = ('asis', 'tobe')
MAX_BOXES, MAX_PROGRAMS, MAX_VMS = 40, 20, 20
FREE_VM_OS = 'Linux'   # 무상 Linux VM이 있는 호스트의 VM OS 기본 글 (화면에서 'Ubuntu 22.04' 등으로 고침)


def vm_os_line(name):
    """PPT 박스 막대 글: 'OS Ubuntu 22.04' (사용자가 'OS '를 붙여 적어도 한 번만)"""
    s = re.sub(r'^OS\s+', '', text(name), flags=re.I)
    return f'OS {s}' if s else ''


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


def auto_boxes(items, res_data=None, base=None):
    """자동 박스 목록 (편집 전). base = read_ppt_values 결과 (원본 PPT에 그려진 값이 있으면 그 값이 기본값, 2026-12-16)"""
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
        free = any(num((calc_of[id(it)].get('sw_used') or {}).get('vm_free')) for it in its)
        vm_host = any(calc_of[id(it)].get('vm') for it in its)
        key = g['host']
        while key in seen:
            key += '*'
        seen.add(key)
        out.append({
            'key': key, 'title': g['host'], 'os': (f'VMware {os_}' if hyper and 'vmware' not in os_.lower() else os_) if hyper else os_label(os_),
            'programs': progs, 'vms': [{'name': n, 'programs': []} for n, _ in _group(names)] if names else [],
            'public': any(lan.get(it.get('id'), 0) > 0 for it in its), 'private': True,
            'origin': g.get('origin', '신규'), 'members': g['members'], 'group': str(its[0].get('project') or '') if its else '',
            'vm_host': vm_host,
            'free_linux': free,   # SW-수량산정 '무상 Linux'가 있는 서버 (화면 표시)
            'vm_os': FREE_VM_OS if free and vm_host else '',
            'row': 'asis' if g.get('origin') == '기존' else 'tobe',
        })
    for k, v in match_base(out, base).items():   # 원본 PPT 값 (2026-12-16)
        b = next(x for x in out if x['key'] == k)
        b['os'] = v['os'] or b['os']
        b['vm_os'] = v['vm_os'] if v['vms'] else b['vm_os']
        b['programs'] = list(v['programs'])
        if v['vms']:
            b['vms'] = [{'name': m['name'], 'programs': list(m['programs'])} for m in v['vms']]
        b['src'] = 'ppt'
    return out


def _clean_box(v):
    e = {}
    if not isinstance(v, dict):
        return e
    for f in ('title', 'os', 'vm_os'):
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
    if isinstance(v.get('pair'), bool):
        e['pair'] = v['pair']
    return e


def blank_box(key, title='', row='tobe'):
    return {'key': key, 'title': title or 'SW', 'os': '', 'vm_os': '', 'free_linux': False, 'programs': [], 'vms': [], 'public': False, 'private': True,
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


def clean_data(data, items=None, res_data=None, case_title='', product='', projects=None, base=None):
    """편집값 검사. 자동값과 같은 칸은 버린다 (저장은 고친 값만)"""
    if not isinstance(data, dict):
        raise ValueError('SW 아키텍처 편집값 형식이 잘못되었습니다.')
    auto = {b['key']: b for b in auto_boxes(items, res_data, base)} if items is not None else None
    boxes = {}
    for k, v in (data.get('boxes') or {}).items():
        k = text(k)[:100]
        e = _clean_box(v)
        if auto is not None:
            a = auto.get(k)
            if a is None:
                continue
            for f in list(e):
                if f != 'pair' and e[f] == a.get(f):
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
    if data.get('layout') in LAYOUTS:
        out['layout'] = data['layout']
    font = clean_font(data.get('font'))
    if font:
        out['font'] = font
    title = text(data.get('title'))[:120] if isinstance(data.get('title'), str) else ''
    if title and title != default_title(case_title, product):
        out['title'] = title
    defaults = {f['key']: f['auto_title'] for f in frames_of(projects, case_title, product)}
    # (2026-12-17 강재규) AS-IS 틀 제목은 따로: 'asis:<틀 키>' (TO-BE 제목을 고치면 AS-IS까지 같이 바뀌던 것)
    defaults.update({f'asis:{k}': v for k, v in list(defaults.items())})
    titles = {}
    for k, v in (data.get('titles') or {}).items():
        k, v = text(k)[:30], text(v)[:120] if isinstance(v, str) else ''
        if k in defaults and v and v != defaults[k]:
            titles[k] = v
    if titles:
        out['titles'] = titles
    if boxes:
        out['boxes'] = boxes
    return out


def clean_font(v):
    """글자 크기 % (50~150, 100은 기본이라 저장 안 함)"""
    n = num(v)
    if n is None:
        return None
    n = int(round(max(FONT_MIN, min(FONT_MAX, n))))
    return None if n == 100 else n


def frames_of(projects, case_title='', product=''):
    """바깥 틀 목록 [{key, auto_title}]. 과제(제품)가 둘 이상이면 과제마다 틀 하나 (예: AMADEUS 가상화 - AMD_가상화 | AMADEUS LLM - LLM)"""
    if projects and len(projects) >= 2:
        return [{'key': str(p['id']), 'auto_title': ' - '.join(x for x in (text(p.get('name')), text(p.get('product'))) if x)}
                for p in projects]
    return [{'key': '', 'auto_title': default_title(case_title, product)}]


def layout(items, data=None, res_data=None, case_title='', product='', projects=None, base=None):
    """화면·엑셀용: 자동값에 편집값을 얹은 박스 목록 + 바깥 틀(과제·제품별)"""
    data = data or {}
    if base is None:
        base = data.get('_base')   # PPT 만들기: 엑셀 시트를 만들 때 원본 PPT 값을 data에 실어 보냄 (DBMS와 같은 방식)
    auto = auto_boxes(items, res_data, base) + clean_extra(data.get('extra'))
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
        b['auto'] = {f: a.get(f) for f in BOX_FIELDS}
        b.setdefault('manual', False)
        boxes.append(b)
    stale = [k for k in edits if k not in by_key]
    frames = frames_of(projects, case_title, product)
    keys = [f['key'] for f in frames]
    for b in boxes:   # 과제가 하나면 모두 한 틀, 과제를 모르는 박스는 첫 틀
        b['group'] = b['group'] if b['group'] in keys and len(keys) > 1 else keys[0]
    boxes.sort(key=lambda b: keys.index(b['group']))   # 틀 순서대로 (틀 안 순서는 그대로)
    for b in boxes:   # 같은 용도 기존 박스가 있는 신규 박스: 합침 후보 (기본 = OS·프로그램이 같으면 합침)
        o = _pair_target(b, boxes)
        b.pop('pair_with', None)
        if o is None:
            b.pop('pair', None)
            b['auto'].pop('pair', None)
            continue
        b['pair_with'] = o['title']
        b['auto']['pair'] = _same_sw(b, o)
        b['pair'] = (edits.get(b['key']) or {}).get('pair', b['auto']['pair'])
        if b['pair'] != b['auto']['pair']:
            b['edited'] = sorted(b['edited'] + ['pair'])
    titles = data.get('titles') or {}
    for f in frames:
        f['title'] = titles.get(f['key']) or (data.get('title') if f['key'] == '' and data.get('title') else f['auto_title'])
        f['title_asis'] = titles.get(f"asis:{f['key']}") or f['auto_title']   # AS-IS 틀 제목 (따로 고침, 2026-12-17)
        f['boxes'] = [b['key'] for b in boxes if b['group'] == f['key']]
    frames = [f for f in frames if f['boxes']]
    return {'title': frames[0]['title'] if frames else default_title(case_title, product),
            'auto_title': default_title(case_title, product), 'boxes': boxes, 'frames': frames, 'stale': stale,
            'moved': bool(data.get('order')), 'split': data.get('split') if data.get('split') in SPLITS else 'auto',
            'layout': data.get('layout') if data.get('layout') in LAYOUTS else '', 'font': clean_font(data.get('font')) or 100}


def _role(title):
    from .engine.make_ppt import _role_key
    return _role_key(title or '')


def _same_sw(a, b):
    return text(a.get('os')) == text(b.get('os')) and list(a.get('programs') or []) == list(b.get('programs') or [])


def _pair_target(n, boxes, used=()):
    """신규 박스 n('X-S')과 같은 용도·같은 틀의 기존 박스('X' 또는 'X-A'). 없으면 None"""
    if n.get('row') == 'asis':
        return None
    rk = _role(n['title'])
    if not rk or rk[1] != 'AS' or rk[2] != 'S':
        return None
    for o in boxes:
        if o.get('row') != 'asis' or o['key'] in used or o.get('group') != n.get('group'):
            continue
        ro = _role(o['title'])
        if (ro[0] if ro and ro[1] == 'AS' and ro[2] == 'A' else o['title']).upper() == rk[0].upper():
            return o
    return None


def tobe_boxes(boxes):
    """TO-BE 칸 박스: 기존(순서 그대로) 뒤에 같은 용도 신규를 바로 붙이거나(다름·합침 끔) 한 박스 'X-A/S'로 합치고, 나머지 신규는 끝에.
    박스마다 mark: '' = 기존, '추가' = 신규, '증설' = 합친 박스"""
    old = [b for b in boxes if b.get('row') == 'asis']
    new = [b for b in boxes if b.get('row') != 'asis']
    after, used, taken = {}, set(), set()
    for n in new:
        o = _pair_target(n, old, used)
        if o is not None:
            after[o['key']] = n
            used.add(o['key'])
            taken.add(n['key'])
    out = []
    for o in old:
        n = after.get(o['key'])
        if n is not None and n.get('pair'):
            out.append(dict(o, key=f"{o['key']}+{n['key']}", title=f"{_role(n['title'])[0]}-A/S", mark='증설',
                            vms=list(o['vms']) + list(n['vms']), public=o['public'] or n['public'],
                            private=o['private'] or n['private'], merged=[o['key'], n['key']]))
        else:
            out.append(dict(o, mark=''))
            if n is not None:
                out.append(dict(n, mark='추가'))
    return out + [dict(n, mark='추가') for n in new if n['key'] not in taken]


def edited_count(data):
    return (1 if (data or {}).get('split') else 0) + (1 if (data or {}).get('layout') else 0) + (1 if (data or {}).get('font') else 0) + len((data or {}).get('extra') or []) + sum(len(v) for v in ((data or {}).get('boxes') or {}).values()) + (1 if (data or {}).get('order') else 0) \
        + (1 if (data or {}).get('title') else 0) + len((data or {}).get('titles') or {})


def write_sheet(ws, lay):
    """'SW 구성' 시트: A열 꼬리표(TITLE/BOX/PRG/VM/VPRG). 엔진 make_ppt.read_sw_config가 읽음"""
    from openpyxl.styles import Font, PatternFill
    head = PatternFill('solid', fgColor='DDEBF7')
    ws['A1'], ws['B1'] = 'TITLE', lay['title']
    ws['B1'].font = Font(bold=True, size=12)
    ws['A2'], ws['B2'], ws['C2'], ws['D2'], ws['E2'], ws['F2'], ws['G2'] = '꼬리표', '이름 (박스·프로그램·VM)', 'Public', 'Private', 'OS', '구역', '표시'
    for c in 'ABCDEFG':
        ws[f'{c}2'].fill = head
        ws[f'{c}2'].font = Font(bold=True)
    r = 3
    frame_of = {k: f for f in lay.get('frames') or [] for k in f['boxes']}
    cur = None
    # (2026-12-10) AS-IS 박스와 TO-BE 박스를 따로 적음: TO-BE = 기존을 그대로 내리고 같은 용도 신규는 붙이거나 합침 (tobe_boxes)
    keys = [f['key'] for f in lay.get('frames') or []]
    olds = [dict(b, mark='') for b in lay['boxes'] if b.get('row') == 'asis']
    tobe = sorted(tobe_boxes(lay['boxes']), key=lambda b: keys.index(b['group']) if b.get('group') in keys else 0)
    for b, row in [(b, 'AS-IS') for b in olds] + [(b, 'TO-BE') for b in tobe]:
        f = frame_of.get((b.get('merged') or [b['key']])[0])
        if f is not None and (f, row) != cur:   # 바깥 틀(과제·제품) 시작 (AS-IS·TO-BE 따로)
            ws[f'A{r}'], ws[f'B{r}'] = 'FRAME', f.get('title_asis', f['title']) if row == 'AS-IS' else f['title']
            ws[f'B{r}'].font = Font(bold=True, color='1F3FD0')
            cur = (f, row)
            r += 1
        ws[f'A{r}'], ws[f'B{r}'] = 'BOX', b['title']
        ws[f'C{r}'], ws[f'D{r}'], ws[f'E{r}'] = 1 if b['public'] else 0, 1 if b['private'] else 0, b['os'] or None
        ws[f'F{r}'], ws[f'G{r}'] = row, b.get('mark') or None
        ws[f'B{r}'].font = Font(bold=True)
        r += 1
        for vm in b['vms']:
            ws[f'A{r}'], ws[f'B{r}'] = 'VM', vm['name']
            r += 1
            for p in vm['programs']:
                ws[f'A{r}'], ws[f'B{r}'] = 'VPRG', p
                r += 1
        for p in b['programs'] + ([vm_os_line(b['vm_os'])] if vm_os_line(b.get('vm_os')) else []):   # VM OS 막대는 하이퍼바이저(OS) 바로 위
            ws[f'A{r}'], ws[f'B{r}'] = 'PRG', p
            r += 1
    ws[f'A{r}'], ws[f'B{r}'], ws[f'C{r}'] = 'OPT', 'tobe', 'full'   # 엔진: TO-BE 박스를 시트 그대로
    r += 1
    if lay.get('split') in SPLITS:
        ws[f'A{r}'], ws[f'B{r}'], ws[f'C{r}'] = 'OPT', 'split', lay['split']
        r += 1
    if lay.get('layout') in LAYOUTS:
        ws[f'A{r}'], ws[f'B{r}'], ws[f'C{r}'] = 'OPT', 'layout', lay['layout']
        r += 1
    if lay.get('font') and lay['font'] != 100:
        ws[f'A{r}'], ws[f'B{r}'], ws[f'C{r}'] = 'OPT', 'font', lay['font']
    ws.column_dimensions['A'].width = 8
    ws.column_dimensions['B'].width = 36


# ---------------------------------------------------------------------------
# 원본 PPT의 SW 구성도 읽기 (2026-12-16, DAMS)
#   기존 심의 PPT를 올렸을 때 SW 탭이 원본에 그려진 프로그램·VM을 몰라 비어 보이던 것.
#   손으로 그린 쪽을 도형 위치로 읽는다: 호스트 이름 글상자 → 그 아래 빈 사각형(호스트 틀) → 안의 VM 이름·VM 틀·막대.
#   읽은 값은 자동 박스의 기본값(원본 PPT 값)으로 쓰고, 화면에서 고친 값이 그보다 우선.
# ---------------------------------------------------------------------------
SW_SLIDE = re.compile(r'SW\s*Configuration|S/W\s*구성|SW\s*구성', re.I)
_MARK = re.compile(r'^\[\s*(AS-IS|TO-BE)\s*\]$', re.I)


def _sq(s):
    from .ppt_read import squash
    return squash(s)


def _inside(px, py, r, pad=0):
    x, y, w, h = r
    return x - pad <= px <= x + w + pad and y - pad <= py <= y + h + pad


def _clean_bar(t):
    return re.sub(r'\s+', ' ', t).strip()


def _strip_os(t):
    return re.sub(r'^OS\s+', '', t, flags=re.I).strip()


def read_ppt_values(path, hosts=None):
    """원본 PPT SW 구성도 → [{'title', 'row'(asis/tobe), 'os', 'vm_os', 'programs', 'vms': [{name, programs}]}]
    hosts: 호스트 이름 후보(구매 사양 서버·묶음 이름). 이 이름과 같은 글상자만 호스트로 본다 (없으면 'XXX-YYY' 모양 전부)"""
    from pptx import Presentation
    from .ppt_read import _iter_shapes, clean
    prs = Presentation(str(path))
    want = {_sq(h) for h in hosts or [] if text(h)}
    out = []
    for sl in prs.slides:
        flat = list(_iter_shapes(sl.shapes))
        heads = [clean(sh.text_frame.text) for sh, x, y, w, h in flat
                 if getattr(sh, 'has_text_frame', False) and y < prs.slide_height * 0.2]
        if not any(SW_SLIDE.search(t) for t in heads):
            continue
        rects, bars, labels, marks = [], [], [], []
        for sh, x, y, w, h in flat:
            t = clean(sh.text_frame.text) if getattr(sh, 'has_text_frame', False) else ''
            m = _MARK.match(t)
            if m:
                marks.append(('asis' if m.group(1).upper() == 'AS-IS' else 'tobe', y))
                continue
            if y < prs.slide_height * 0.2:
                continue
            st = sh.shape_type
            if st == 1 and not t and w > 200000 and h > 200000:
                rects.append((x, y, w, h))
            elif st == 1 and t:
                bars.append({'t': _clean_bar(t), 'x': x, 'y': y, 'w': w, 'h': h, 'cx': x + w / 2, 'cy': y + h / 2})
            elif st == 17 and t:
                labels.append({'t': _clean_bar(t), 'x': x, 'y': y, 'w': w, 'h': h, 'cx': x + w / 2, 'cy': y + h / 2})
        if not labels:
            continue
        marks.sort(key=lambda m: m[1])

        def row_of(y):
            if not marks:
                return 'tobe'
            if len({m[0] for m in marks}) == 1:
                return marks[0][0]
            r = marks[0][0]
            for name, my in marks:
                if y >= my - 200000:
                    r = name
            return r

        def is_host(lb):
            k = _sq(lb['t'])
            if want:
                return k in want
            return bool(re.match(r'^[A-Za-z0-9]+[-_][A-Za-z0-9]', lb['t'])) and not lb['t'].lower().startswith('v')
        hl = [lb for lb in labels if is_host(lb)]

        def frame_of(lb, pool, others):
            """글상자 바로 아래(또는 테두리에 걸친) 빈 사각형. 다른 호스트 이름이 들어 있는 큰 틀은 뺌"""
            cands = []
            for r in pool:
                x, y, w, h = r
                if not (x <= lb['cx'] <= x + w):
                    continue
                if not (lb['y'] - lb['h'] * 0.5 <= y <= lb['y'] + lb['h'] * 1.8):
                    continue
                if any(o is not lb and _inside(o['cx'], o['cy'], r) for o in others):
                    continue
                cands.append((abs(y - lb['cy']), w * h, r))
            return min(cands)[2] if cands else None

        for lb in hl:
            hr = frame_of(lb, rects, hl)
            if hr is None:
                continue
            inner = [r for r in rects if r != hr and _inside(r[0] + r[2] / 2, r[1] + r[3] / 2, hr)]
            vls = [v for v in labels if v is not lb and v not in hl and _inside(v['cx'], v['cy'], hr)
                   and v['t'].lower() not in ('public', 'private')]
            vms = []
            for v in sorted(vls, key=lambda v: v['x']):
                vr = frame_of(v, inner, vls)
                if vr is not None:
                    vms.append({'name': v['t'], 'rect': vr, 'progs': []})
            hb = []
            for b in bars:
                if not _inside(b['cx'], b['cy'], hr, pad=hr[3] * 0.02):
                    continue
                vm = next((m for m in vms if _inside(b['cx'], b['cy'], m['rect'])), None)
                (vm['progs'] if vm else hb).append(b)
            hb.sort(key=lambda b: b['y'])
            os_, vm_os, progs = '', '', []
            if hb:
                os_ = _strip_os(hb[-1]['t']) if not vms else hb[-1]['t']
                hb = hb[:-1]
            for b in hb:
                covered = [m for m in vms if b['x'] - b['w'] * 0.02 <= m['rect'][0] + m['rect'][2] / 2 <= b['x'] + b['w'] * 1.02]
                if vms and covered and len(covered) < len(vms):
                    for m in covered:   # 일부 VM 아래 막대 = 그 VM들의 OS (예: vDB·vFile만 Windows)
                        m['progs'].append(dict(b, t=_strip_os(b['t']), y=m['rect'][1] + m['rect'][3]))
                elif vms and covered and re.match(r'^OS\s', b['t'], re.I) and not vm_os:
                    vm_os = _strip_os(b['t'])
                else:
                    progs.append(b['t'])
            out.append({
                'title': lb['t'], 'row': row_of(lb['y']), 'os': os_, 'vm_os': vm_os, 'programs': progs,
                'vms': [{'name': m['name'], 'programs': [p['t'] for p in sorted(m['progs'], key=lambda p: p['y'])]} for m in vms],
            })
    return out


def match_base(boxes, base):
    """읽은 원본 값을 자동 박스에 맞춤 {박스 키: 원본 값}. 같은 이름(공백·기호 무시) 또는 묶음 구성원 이름. TO-BE 값 우선"""
    out = {}
    if not base:
        return out
    ordered = sorted(base, key=lambda v: 0 if v.get('row') == 'tobe' else 1)
    for b in boxes:
        names = {_sq(b.get('title'))} | {_sq(m) for m in b.get('members') or []}
        hit = next((v for v in ordered if _sq(v['title']) in names), None)
        if hit is not None:
            out[b['key']] = hit
    return out


def base_hosts(items):
    """원본 읽기용 호스트 이름 후보: 서버 이름 + 묶음 이름"""
    from . import spec
    names = [spec._host_name(it) for it in items or [] if it.get('block') == 'server']
    return names + [g for g, _ in _group(names)] if names else []


def _split_vm(name, n):
    """VM 묶음 이름을 n개로: 'vDB-A/S' → vDB-A, vDB-S / 'vLDR-01~04' → 4개 / 모양을 모르면 None"""
    from .rack import unit_names
    names = unit_names(name, n)
    return names if n > 1 and not names[0].endswith(f'(1/{n})') else None


def _vm_count(name):
    m = re.match(r'^(.*-)([^-/~]+(?:/[^-/~]+)+)$', text(name))
    if m:
        return len(m.group(2).split('/'))
    m = re.match(r'^(.*-)(\d+)~(\d+)$', text(name))
    if m and int(m.group(3)) >= int(m.group(2)):
        return int(m.group(3)) - int(m.group(2)) + 1
    return 1


def base_vm_names(items, base):
    """원본 SW 구성도의 VM 이름을 서버 줄마다 나눔 {줄 id(str): [VM 이름]}
    묶음 박스(DB-01/02)의 'vDB-A/S'는 구성원 수로 나눠(vDB-A → DB-01, vDB-S → DB-02), 'vLDR-01~04'는 차례로 나눔.
    모양을 모르면 첫 서버에 그대로"""
    from . import spec
    if not base or not items:
        return {}
    by_host = {spec._host_name(it): it for it in items if it.get('block') == 'server'}
    boxes = auto_boxes(items)
    out = {}
    for k, v in match_base(boxes, base).items():
        b = next(x for x in boxes if x['key'] == k)
        its = [by_host[m] for m in b['members'] if m in by_host]
        if not its or not v['vms']:
            continue
        q = len(its)
        for vm in v['vms']:
            c = _vm_count(vm['name'])
            names = _split_vm(vm['name'], c) if c > 1 else [vm['name']]
            if names is None:
                names = [vm['name']]
            if q > 1 and len(names) % q == 0:
                per = len(names) // q
                parts = [names[i * per:(i + 1) * per] for i in range(q)]
            else:
                parts = [names] + [[] for _ in range(q - 1)]
            for it, ns in zip(its, parts):
                out.setdefault(str(it.get('id')), []).extend(ns)
    return out
