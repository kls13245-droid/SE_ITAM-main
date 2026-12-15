"""셋업 자료 엑셀 읽기 (2026-12-15 박동인, 샘플: MEM_IRIS_SETUP_자료_250930_2.xlsx)

양식:
  머리글: PJT | HOSTNAME | 서비스태그 | 미래로 IP | iDRAC | (Storage …) | HOST-NAME | Core | MEM. | OS | volume Size(C·D·E…) | PraviteIP | Network(Pubilc) | 비고
  장비 1대 = 'HOSTNAME' 칸이 병합된 여러 줄, 줄마다 VM 하나 (VM 칸들).
  표 아래 '설치항목·계정' 등은 읽지 않는다 (계정·비밀번호는 DB에 넣지 않음).
머리글 글자로 칸을 찾으므로 칸 순서가 달라도 읽는다.
"""
import io
import re

from assets.services import ValidationError

GPU_RE = re.compile(r'NVIDIA|\bGPU\b|L40S?\b|A100|H100|H200|\bA40\b|\bL4\b|RTX', re.I)
STORAGE_RE = re.compile(r'UNITY|STORAGE|스토리지|PURE|NETAPP|\bAFF\b|POWERSTORE|POWERVAULT|\bME5\b|\bNAS\b', re.I)
KVM_RE = re.compile(r'\bKVM\b|콘솔', re.I)
SWITCH_RE = re.compile(r'SWITCH|스위치|S/W|\bL2\b|\bL3\b|\bSAN\b|MDS|NEXUS|ARUBA', re.I)


def _s(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _key(v):
    return re.sub(r'[\s.\-_()/]+', '', _s(v)).upper()


# 머리글 → 칸 이름. 앞에서부터 맞춰 보고 처음 맞는 것
HEAD = [
    ('vm_name', ('HOSTNAME2', 'VMNAME', 'VMHOSTNAME', 'GUEST')),
    ('hostname', ('HOSTNAME', '호스트명', '장비명')),
    ('sn', ('서비스태그', 'SERVICETAG', 'SN', 'SERIAL', '시리얼')),
    ('bmc', ('IDRAC', 'ILO', 'IPMI', 'BMC', 'XCC')),
    ('ip', ('미래로IP', '관리IP', 'MGMTIP', 'SERVICEIP', 'IP')),
    ('pjt', ('PJT', '프로젝트')),
    ('core', ('CORE', 'VCORE', 'CPU')),
    ('mem', ('MEM', 'MEMORY', '메모리')),
    ('os', ('OS',)),
    ('volume', ('VOLUMESIZE', '디스크', 'DISK')),
    ('private_ip', ('PRAVITEIP', 'PRIVATEIP', '사설IP')),
    ('public_ip', ('NETWORKPUBILC', 'NETWORKPUBLIC', 'PUBLICIP', '공인IP')),
    ('note', ('비고', 'NOTE', 'REMARK')),
]


def _head_name(text):
    k = _key(text)
    if not k:
        return None
    for name, keys in HEAD:
        if k in keys:
            return name
    return None


def read_setup_xlsx(data):
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception:
        raise ValidationError('엑셀 파일을 열 수 없습니다.')
    for ws in wb.worksheets:
        if ws.sheet_state != 'visible':
            continue
        devices = _read_sheet(ws)
        if devices:
            return {'sheet': ws.title, 'devices': devices}   # 첫 시트(현재 구성)만. '변경 사항' 시트는 참고용
    raise ValidationError("셋업 자료 표를 찾지 못했습니다. ('HOSTNAME' 머리글이 있는 표)")


def _read_sheet(ws):
    top = {}
    for rng in ws.merged_cells.ranges:
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                top[(r, c)] = (rng.min_row, rng.min_col, rng.max_col)

    def is_top(r, c):
        t = top.get((r, c))
        return t is None or t[:2] == (r, c)

    head_row = None
    for r in range(1, min(ws.max_row, 30) + 1):
        if any(_key(ws.cell(r, c).value) == 'HOSTNAME' for c in range(1, ws.max_column + 1)):
            head_row = r
            break
    if not head_row:
        return []
    cols, vol_cols = {}, {}
    seen_host = False
    for c in range(1, ws.max_column + 1):
        if not is_top(head_row, c):
            continue
        text = ws.cell(head_row, c).value
        name = _head_name(text)
        if name == 'hostname' and ('-' in _s(text) or seen_host):   # 'HOST-NAME'·두 번째 호스트명 = VM 이름 칸
            name = 'vm_name'
        if name == 'hostname':
            seen_host = True
        if not name or name in cols:
            continue
        cols[name] = c
        if name == 'volume':   # 아래 줄에 C·D·E… 드라이브 칸
            span = top.get((head_row, c), (head_row, c, c))[2]
            for cc in range(c, span + 1):
                label = _s(ws.cell(head_row + 1, cc).value) or f'{cc - c + 1}'
                vol_cols[label] = cc
    if 'hostname' not in cols:
        return []
    hc = cols['hostname']
    devices, cur, started, blank = [], None, False, 0
    for r in range(head_row + 1, ws.max_row + 1):
        row_vals = [_s(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
        if not any(row_vals):
            blank += 1
            if started and blank >= 1:
                break
            continue
        blank = 0
        host = _s(ws.cell(r, hc).value) if is_top(r, hc) else ''
        if not host and not started:
            continue   # 볼륨 C·D·E 머리글 줄
        if host:
            started = True
            cur = {'hostname': host, 'row': r, 'sn': '', 'ip': '', 'bmc': '', 'pjt': '', 'vms': [], 'notes': []}
            for k in ('sn', 'ip', 'bmc', 'pjt'):
                if k in cols:
                    cur[k] = _s(ws.cell(r, cols[k]).value)
            devices.append(cur)
        if cur is None:
            continue
        vm = {k: _s(ws.cell(r, cols[k]).value) for k in ('vm_name', 'core', 'mem', 'os', 'private_ip', 'public_ip', 'note')
              if k in cols}
        vm['volumes'] = {k: _s(ws.cell(r, c).value) for k, c in vol_cols.items() if _s(ws.cell(r, c).value)}
        if vm.get('note'):
            cur['notes'].append(vm['note'])
        name = vm.get('vm_name', '')
        if name and not (name == cur['hostname'] and not any(vm.get(k) for k in ('core', 'mem', 'os'))):
            cur['vms'].append({'name': name, **{k: v for k, v in vm.items() if k != 'vm_name'}})
    for d in devices:
        text = ' '.join([d['hostname']] + d['notes'])
        d['gpu'] = next((n for n in d['notes'] if GPU_RE.search(n)), '')
        if STORAGE_RE.search(d['hostname']):
            d['asset_type'], d['size_u'] = 'storage', 2
        elif KVM_RE.search(d['hostname']):
            d['asset_type'], d['size_u'] = 'kvm', 1
        elif SWITCH_RE.search(d['hostname']):
            d['asset_type'], d['size_u'] = 'switch', 1
        else:
            d['asset_type'], d['size_u'] = 'server', 2 if GPU_RE.search(text) else 1
        d['note'] = ' / '.join(dict.fromkeys(d.pop('notes')))
    return devices


def place(devices, total_u, occupied):
    """빈 자리에 놓기: 스위치는 맨 위부터 아래로, 스토리지는 맨 아래(U1)부터 위로,
    서버는 스토리지 바로 위에 한 덩어리로 (문서 첫 서버가 덩어리 맨 위). occupied = 이미 찬 U 집합.
    자리가 없으면 start_u = None."""
    used = set(occupied)

    def free(start, size):
        return start >= 1 and start + size - 1 <= total_u and not any(u in used for u in range(start, start + size))

    def take(start, size):
        used.update(range(start, start + size))
        return start

    out = {}
    for i, d in enumerate(devices):   # 스위치·KVM: 위에서부터 (스위치 먼저, 그 아래 KVM)
        if d['asset_type'] == 'switch':
            u = next((s for s in range(total_u - d['size_u'] + 1, 0, -1) if free(s, d['size_u'])), None)
            out[i] = take(u, d['size_u']) if u else None
    for i, d in enumerate(devices):
        if d['asset_type'] == 'kvm':
            u = next((s for s in range(total_u - d['size_u'] + 1, 0, -1) if free(s, d['size_u'])), None)
            out[i] = take(u, d['size_u']) if u else None
    for i, d in enumerate(devices):   # 스토리지: 아래에서부터
        if d['asset_type'] == 'storage':
            u = next((s for s in range(1, total_u + 1) if free(s, d['size_u'])), None)
            out[i] = take(u, d['size_u']) if u else None
    servers = [i for i, d in enumerate(devices) if d['asset_type'] == 'server']
    # 서버 덩어리 바닥 = 스토리지 맨 위 (스토리지가 없으면 U1부터)
    base = max([out[i] + devices[i]['size_u'] - 1 for i in out if out[i] and devices[i]['asset_type'] == 'storage'] + [0])
    block = sum(devices[i]['size_u'] for i in servers)
    top_u = base + block
    for i in servers:   # 덩어리 안에서 문서 순서대로 위 → 아래
        size = devices[i]['size_u']
        s = top_u - size + 1
        if not free(s, size):
            s = next((x for x in range(base + 1, total_u + 1) if free(x, size)), None)
        out[i] = take(s, size) if s else None
        top_u = (s - 1) if s else top_u
    return out
