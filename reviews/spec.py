"""
화면에서 입력한 구매 사양 ↔ 엑셀

- compute(items, ...)        : 엑셀 수식이 하던 계산 (장비 구분, Total, Guest 수량, SW-수량산정, 라이선스 수량, CIS 코드)
- build_workbook(case, items): 입력값으로 '구매 사양'·'SW-수량산정'·'CPU 호환 모델' 시트를 만든다.
                               칸 배치는 심의 매크로 엑셀(V3)과 같아서 기존 PPT 엔진(make_ppt)이 그대로 읽는다.
- read_items(data)           : 올린 매크로 엑셀의 '구매 사양'·'SW-수량산정' 시트를 화면 입력 줄로 옮긴다.

items는 dict 목록이다. 키: block, kind, name, usage, maker, model, qty, note, data (models.SpecItem 설명 참고)
"""
import math
import re

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter

SRC_SHEET = '구매 사양'
SW_SHEET = 'SW-수량산정'
CPU_SHEET = 'CPU 호환 모델'

BLOCKS = ['server', 'storage', 'etc', 'nw', 'license']
BLOCK_LABEL = {'server': '서버', 'storage': '스토리지', 'etc': 'ETC', 'nw': 'NW', 'license': 'License'}

# ---------------------------------------------------------------------------
# SW-수량산정 제품 (엑셀 SW-수량산정 시트 J~T열과 같은 순서)
#   rule: 자동 계산 규칙. manual = 서버마다 직접 입력한 수량을 더함
# ---------------------------------------------------------------------------
SW_PRODUCTS = [
    {'key': 'win_vl', 'group': 'OS', 'name': 'Microsoft Windows Server 2025 VL', 'unit': '2Core당 1 Copy', 'rule': 'win_2core'},
    {'key': 'win_dsp', 'group': 'OS', 'name': 'Microsoft Windows Server 2022 DSP', 'unit': '16Core당 1 Copy', 'rule': 'win_16core'},
    {'key': 'rhel', 'group': 'OS', 'name': 'Red Hat Enterprise Linux Standard 5Yr', 'unit': '2SKT(2VM) 당 1 Copy', 'rule': 'rhel'},
    {'key': 'vsphere', 'group': 'Vmware', 'name': 'VMw vSphere Std', 'unit': 'Socket 당 1 Copy', 'rule': 'socket'},
    {'key': 'vcenter', 'group': 'Vmware', 'name': 'VMware vCenter Server Standard (per Instance)', 'unit': '인스턴스 당 1 Copy', 'rule': 'manual'},
    {'key': 'roseha_win', 'group': 'HA', 'name': 'RoseHA for Windows Server Edition (SAN)', 'unit': '이중화 구성 당 1 Copy', 'rule': 'manual'},
    {'key': 'rose_mirror', 'group': 'HA', 'name': 'Rose Mirror HA for Windows Server', 'unit': '이중화 구성 당 1 Copy', 'rule': 'manual'},
    {'key': 'roseha_linux', 'group': 'HA', 'name': 'RoseHA for Linux Server Edition (SAN)', 'unit': '이중화 구성 당 1 Copy', 'rule': 'manual'},
    {'key': 'oracle_ee', 'group': 'DBMS', 'name': 'Oracle19C Enterprise', 'unit': 'Copy (250NUP용)', 'rule': 'manual'},
    {'key': 'oracle_se', 'group': 'DBMS', 'name': 'Oracle19C Standard', 'unit': '소켓당 1 Copy', 'rule': 'manual'},
    {'key': 'mssql', 'group': 'DBMS', 'name': 'MS-SQL 2022', 'unit': 'Device 당 1 Copy', 'rule': 'manual'},
]
SW_KEYS = [p['key'] for p in SW_PRODUCTS]
SW_BY_KEY = {p['key']: p for p in SW_PRODUCTS}
SW_FIRST_COL = 10  # J열

# 라이선스 제품(SW_* 목록 값) → 고를 수 있는 수량 기준(SW-수량산정 제품 키). 제품을 고르면 기준 목록을 이것만 보여 준다
LICENSE_BASIS = {
    'Windows Server Volume': ['win_vl'], 'Windows Server DSP': ['win_dsp'],
    'RedHatLinux 구독': ['rhel'], 'RedHatLinux': ['rhel'],
    'vSphere 구독': ['vsphere'], 'vSphere': ['vsphere'], 'vCenter': ['vcenter'],
    'RoseHA SAN': ['roseha_win', 'roseha_linux'], 'RoseHA Mirror': ['rose_mirror'],
    'Oracle': ['oracle_ee', 'oracle_se'], 'MSSQL': ['mssql'],
}
# 서버 OS·SW-수량산정으로 필요한 라이선스 줄 (key, 조건 설명, 줄 기본값)
_LIC = lambda kind, maker, model, version='', edition='', basis='': {  # noqa: E731
    'block': 'license', 'kind': kind, 'maker': maker, 'model': model, 'qty': None, 'name': '', 'usage': '', 'note': '',
    'data': {'version': version, 'edition': edition, 'basis': basis}}
MANUAL_LICENSE = {
    'vcenter': _LIC('HyperVisor', 'VMWare', 'vCenter', '8', 'Standard', 'vcenter'),
    'roseha_win': _LIC('HA', 'RoseDataSystems', 'RoseHA SAN', '9', 'Windows', 'roseha_win'),
    'rose_mirror': _LIC('HA', 'RoseDataSystems', 'RoseHA Mirror', '6', 'Windows', 'rose_mirror'),
    'roseha_linux': _LIC('HA', 'RoseDataSystems', 'RoseHA SAN', '10', 'Linux', 'roseha_linux'),
    'oracle_ee': _LIC('DBMS', 'Oracle', 'Oracle', '19C', 'Enterprise', 'oracle_ee'),
    'oracle_se': _LIC('DBMS', 'Oracle', 'Oracle', '19C', 'Standard', 'oracle_se'),
    'mssql': _LIC('DBMS', 'MicroSoft', 'MSSQL', '2022', 'Standard', 'mssql'),
}

# 기존 장비 / 신규 장비 (서버·스토리지·ETC·NW 줄마다 고름. License 줄은 서버 줄의 구분으로 나눠 계산)
HW_BLOCKS = ('server', 'storage', 'etc', 'nw')
ORIGIN_LABEL = {'new': '신규', 'existing': '기존', 'mixed': '변경(증설)'}
ORIGIN_COL, HELD_COL = 'AP', 'AQ'   # 엑셀 '기존/신규'·'보유 수량' 칸 (V3 엑셀엔 없음 → 없으면 모두 신규)
ORIGIN_HEADER, HELD_HEADER = '기존/신규', '보유 수량'
# PPT HW 자원 현황 '용도 및 사용 범위' 칸에 넣을 글 (비고와 따로). 구매 사양 줄의 data['ppt_use']
PPT_USE_COL, PPT_USE_HEADER = 'AR', 'PPT 용도'
# 과제(PJT)가 2개 이상인 심의건만: 줄마다 속한 과제명 칸과 과제 목록 시트 (PPT 엔진이 과제별 추진 내용 쪽을 만든다)
PROJECT_COL, PROJECT_HEADER = 'AS', '과제'
PROJECT_SHEET = '과제'


def origin_of(item):
    """줄의 기존/신규 구분

    서버·스토리지·ETC·NW: 'existing' / 'new' (값이 없는 예전 줄은 'new')
    License: 'auto'(서버 줄의 구분으로 보유·구매 수량을 나눔, 기본) / 'new'(모두 구매) / 'existing'(모두 보유, 구매 안 함)
    """
    v = str(item.get('origin') or '').strip().lower()
    if v in ('existing', '기존', '기존 장비'):
        return 'existing'
    if item.get('block') == 'license':
        return 'new' if v in ('new', '신규') else 'auto'
    return 'new'


ETC_KINDS = ['SAN', 'Rack', 'PDU', 'KVM']
NW_KINDS = ['1G L2 Switch', '10G L2 Switch', '25G L3 Switch']
LICENSE_KINDS = ['OS', 'HyperVisor', 'HA', 'DBMS']


# ---------------------------------------------------------------------------
# 값 다루기
# ---------------------------------------------------------------------------
def num(v):
    """숫자로 바꾼다. 비었거나 숫자가 아니면 None ('2EA'처럼 숫자로 시작하면 앞 숫자)"""
    if v is None or v == '' or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.match(r'\s*(-?\d+(?:\.\d+)?)', str(v))
    return float(m.group(1)) if m else None


def clean_num(v):
    """화면·엑셀에 쓸 숫자: 정수면 int, 아니면 소수점 아래 불필요한 0 없이"""
    if v is None:
        return None
    v = round(float(v), 6)
    return int(v) if v.is_integer() else v


def text(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    # 엑셀 오류값(#REF!, #N/A ...)은 빈칸
    return '' if re.match(r'^#[A-Z/0!?]+[!?A]?$', s) else s


def roundup(x):
    return math.ceil(x - 1e-9)


def _code_key(text_, chars):
    s = text_
    for ch in chars:
        s = s.replace(ch, '_')
    return 'code_' + s


VENDOR_ALIASES = {'퓨어스토리지': 'PURESTORAGE', 'PURE': 'PURESTORAGE', '넷앱': 'NETAPP', '삼성': 'SAMSUNG',
                  '엔비디아': 'NVIDIA', '델': 'DELL', 'HP': 'HPE'}


def norm_vendor(v):
    """벤더 비교용: 'Dell' = 'DELL', '퓨어스토리지' = 'Pure Storage'"""
    s = re.sub(r'[\s_\-]+', '', str(v or '')).upper()
    return VENDOR_ALIASES.get(s, s)


class Master:
    """기준정보 조회 (CPU 클럭·코어, CIS 코드)"""

    def __init__(self, cpus=None, codes=None, vendor_codes=None):
        # cpus: {이름: (클럭, 코어)}, codes: {이름 관리자 이름(code_*): CIS 코드} (공통)
        # vendor_codes: {(이름 관리자 이름, 벤더): CIS 코드} (벤더마다 다른 코드. 서버·스토리지 제조사로 먼저 찾음)
        self.cpus = cpus or {}
        self.by_upper = {k.upper(): v for k, v in self.cpus.items()}
        self.by_model = {}
        for k, v in self.cpus.items():
            m = self.model_no(k)
            if m:
                self.by_model.setdefault(m, v)
        # 엑셀 이름 관리자처럼 대소문자를 구분하지 않음 (code_Unity380H = code_UNITY380H)
        self.codes = {k.upper(): v for k, v in (codes or {}).items()}
        self.vendor_codes = {(k.upper(), norm_vendor(vd)): v for (k, vd), v in (vendor_codes or {}).items()}
        # 이름 관리자에 없어 '확인필요'가 된 것: {KEY 대문자: (품목, key, 벤더)} (CIS 코드 관리 화면에 '품목 없음'으로 보여 줌)
        self.missing = {}
        # 계산하면서 찾아 본 품목 전부: {(KEY 대문자, 벤더): (품목, key, CIS 코드 또는 None=품목 없음, 벤더)} (PPT CIS 비교에 씀)
        self.seen = {}

    @classmethod
    def from_db(cls):
        from catalog.models import CpuSpec, PartCode
        codes = list(PartCode.objects.exclude(key=''))
        return cls({c.name: (c.clock, c.cores) for c in CpuSpec.objects.all()},
                   {p.key: p.cis_code for p in codes if not p.vendor},
                   {(p.key, p.vendor): p.cis_code for p in codes if p.vendor})

    @staticmethod
    def model_no(txt):
        m = re.search(r'\d{4}[A-Z]*', (txt or '').upper())
        return m.group(0) if m else ''

    def cpu(self, name):
        name = (name or '').strip()
        if not name:
            return None
        return self.by_upper.get(name.upper()) or self.by_model.get(self.model_no(name))

    def code(self, key, name='', vendor=''):
        """CIS 코드. 이름이 없으면 '확인필요', 이름은 있는데 코드가 비어 있으면 빈칸 (엑셀 수식과 같은 결과)
        name: 화면에 보여 줄 품목 이름 (없는 품목을 CIS 코드 관리에서 바로 추가할 때 씀)
        vendor: 서버·스토리지 제조사. 같은 벤더 줄이 있으면 그 코드, 없으면 공통 줄"""
        K, V = key.upper(), norm_vendor(vendor)
        found = (K, V) in self.vendor_codes if V else False
        value = self.vendor_codes[(K, V)] if found else self.codes.get(K)
        if K != 'CODE_':
            self.seen.setdefault((K, V), (text(name) or key[5:].replace('_', ' '), key, value, text(vendor)))
        if found:
            return value
        if K in self.codes:
            return self.codes[K]
        if K != 'CODE_':
            self.missing.setdefault(K, (text(name) or key[5:].replace('_', ' '), key, text(vendor)))
        return '확인필요'


# ---------------------------------------------------------------------------
# 계산 (엑셀 수식 대체)
# ---------------------------------------------------------------------------
def default_name(item):
    """ETC·NW 장비명·용도 자동 (엑셀 C·D열 IFS 수식)"""
    kind = (item.get('kind') or '')
    if item['block'] == 'etc':
        for k, name, use in (('SAN', 'SAN스위치', '스토리지 통신용'), ('RACK', 'Rack', '서버 및 장비 실장'),
                             ('PDU', 'PDU', '전원 분배 및 공급'), ('KVM', 'KVM', '콘솔 제어 및 유지보수')):
            if k in kind.upper():
                return name, use
        return '_', '_'
    if item['block'] == 'nw':
        for k, name, use in (('1G', '1G L2 스위치', '1G Private용 스위치'), ('25G', '25G L3 스위치', '25G Private용 스위치'),
                             ('10G', '10G L2 스위치', '10G Private용 스위치')):
            if k in kind.upper():
                return name, use
        return '_', '_'
    return '', ''


def _mem_gb(spec):
    m = re.search(r'(\d+)\s*(?:GB)?\s*$', spec or '', re.I)
    return float(m.group(1)) if m else None


def _mul(a, b):
    a, b = num(a), num(b)
    return clean_num(a * b) if a is not None and b is not None else None


# 서버 부품: 디스크·HBA·NIC·GPU는 줄마다 필요한 만큼 넣는다 (예전 Disk1·Disk2 고정 칸 형식도 읽음)
PART_FIELDS = {'disks': ('type', 'size', 'unit', 'qty'), 'hbas': ('model', 'qty'), 'nics': ('model', 'qty'),
               'gpus': ('model', 'qty')}
_OLD_PART = {'hbas': 'hba', 'nics': 'nic', 'gpus': 'gpu'}
SERVER_KEYS = ('os', 'cpu', 'cpu_qty', 'mem', 'mem_qty', 'vm_win', 'vm_linux', 'core')
MAX_PARTS = 20


def _filled(part):
    return any(text(v) for v in part.values())


def server_parts(d):
    """서버 사양(JSON)에서 부품 목록 {'disks': [...], 'hbas': [...], 'nics': [...], 'gpus': [...]}"""
    d = d or {}
    out = {}
    for key, fields in PART_FIELDS.items():
        if isinstance(d.get(key), list):
            parts = [{f: p.get(f, '') for f in fields} for p in d[key] if isinstance(p, dict)]
        elif key == 'disks':
            parts = [{'type': d.get(f'disk{n}_type') or '', 'size': d.get(f'disk{n}', ''),
                      'unit': d.get(f'disk{n}_unit') or '', 'qty': d.get(f'disk{n}_qty', '')} for n in (1, 2)]
        else:
            old = _OLD_PART[key]
            parts = [{'model': d.get(old) or '', 'qty': d.get(f'{old}_qty', '')}]
        out[key] = [p for p in parts if _filled({k: v for k, v in p.items() if k != 'unit'})][:MAX_PARTS]
    return out


def normalize_server(d):
    """예전 형식(disk1·hba 등 고정 칸)을 부품 목록 형식으로 바꾼다"""
    d = d or {}
    out = {k: d.get(k, '') for k in SERVER_KEYS}
    out['sw'] = d.get('sw') if isinstance(d.get('sw'), dict) else {}
    out.update(server_parts(d))
    if d.get('ppt_use'):
        out['ppt_use'] = d['ppt_use']
    return out


def sw_auto(item, cores=''):
    """SW 수량 산정 빈 칸의 자동 값 {vm_win, vm_linux, core} (없으면 None)"""
    d = item.get('data') or {}
    os_up = text(d.get('os')).upper().replace(' ', '')
    bare = bool(os_up) and 'VSPHERE' not in os_up
    units = num(item.get('qty')) or 1
    cpu_qty, per_cpu = num(d.get('cpu_qty')), num(cores)
    return {
        'vm_win': clean_num(units) if bare and os_up.startswith('WINDOWS') else None,
        'vm_linux': clean_num(units) if bare and os_up.startswith(('RHEL', 'REDHAT')) else None,
        'core': clean_num(per_cpu * cpu_qty) if per_cpu and cpu_qty else None,
    }


def server_calc(item, master):
    d = item.get('data') or {}
    maker = text(item.get('maker'))
    parts = server_parts(d)
    os_name = d.get('os') or ''
    is_vm = 'VSPHERE' in os_name.upper()
    spec = master.cpu(d.get('cpu'))
    clock, cores = (spec if spec else ('', ''))
    mem_gb = _mem_gb(d.get('mem'))
    cpu_qty = num(d.get('cpu_qty')) or 0
    win, linux, core = num(d.get('vm_win')), num(d.get('vm_linux')), num(d.get('core'))
    # 비어 있는 Windows·Linux·Core 칸은 서버 OS·CPU로 채운다 (입력하면 입력값이 우선, 0도 입력값)
    #   베어메탈 Windows 서버 → Windows = 대수, 베어메탈 RHEL 서버 → Linux = 대수, Core = CPU 코어 × CPU 수
    #   VM 호스트(vSphere)는 VM 수를 알 수 없어 채우지 않는다
    auto = sw_auto(item, cores)
    win = auto['vm_win'] if win is None else win
    linux = auto['vm_linux'] if linux is None else linux
    core = auto['core'] if core is None else core
    # SW-수량산정 시트 J~T열 수식
    sw = {}
    base_w = (roundup(win / 2) if is_vm else win) if win is not None else None
    sw['win_vl'] = 0 if win is None else base_w * (max(16, core or 0) / 2)
    sw['win_dsp'] = 0 if win is None else roundup(base_w * max(16, core or 0) / 16)
    sw['rhel'] = 0 if linux is None else (roundup(linux / 2) if is_vm else roundup(cpu_qty / 2))
    sw['vsphere'] = cpu_qty if is_vm else 0
    manual = d.get('sw') or {}
    for p in SW_PRODUCTS:
        if p['rule'] == 'manual':
            sw[p['key']] = num(manual.get(p['key'])) or 0
    guest = clean_num((win or 0) + (linux or 0)) if is_vm and (win or linux) else None
    return {
        'usage': 'Hypervisor' if is_vm else 'BareMetal',
        'vm': is_vm,
        'clock': text(clock) or '-', 'cores': text(cores) or '-',
        'mem_total': clean_num(mem_gb * num(d.get('mem_qty'))) if mem_gb is not None and num(d.get('mem_qty')) is not None else None,
        'disks': [{'total': _mul(p.get('size'), p.get('qty')),
                   'code': master.code(_disk_key(p.get('type'), p.get('size')), _disk_name(p.get('type'), p.get('size')), maker) if p.get('type') else ''}
                  for p in parts['disks']],
        'gpus': [{'code': master.code(_code_key(text(p.get('model')), ' .-'), text(p.get('model')), maker) if text(p.get('model')) else ''}
                 for p in parts['gpus']],
        'guest': guest,
        'sw': {k: clean_num(v) for k, v in sw.items()},
        'sw_auto': auto,                    # 빈 칸에 쓴 자동 값 (화면 회색 글자·엑셀 SW-수량산정)
        'sw_used': {'vm_win': clean_num(win), 'vm_linux': clean_num(linux), 'core': clean_num(core)},
        'codes': {
            'svr': master.code(_code_key((item.get('model') or '').strip(), ' .-('), (item.get('model') or '').strip(), maker) if item.get('model') else '',
            'cpu': master.code(_code_key(d.get('cpu') or '', ' .-'), d.get('cpu'), maker) if d.get('cpu') else '',
            'ram': master.code(_code_key(d.get('mem') or '', ' .-'), d.get('mem'), maker) if d.get('mem') else '',
            'war': master.code(f"code_{item.get('maker')}서버_WAR", f"{item.get('maker')}서버 WAR") if item.get('maker') else '',
        },
    }


def _disk_key(dtype, size):
    s = f"{dtype}_{text(size).upper().replace('GB', '').replace('TB', '')}"
    return _code_key(s, ' .')


def _disk_name(dtype, size):
    return f"{text(dtype)} {text(size).upper().replace('GB', '').replace('TB', '')}".strip()


def storage_calc(item, master):
    maker = text(item.get('maker'))
    disks = []
    for dk in (item.get('data') or {}).get('disks') or []:
        size, count, ratio = num(dk.get('size')), num(dk.get('count')), num(dk.get('ratio'))
        disks.append({
            'total': clean_num(size * count) if size is not None and count is not None else None,
            'usable': clean_num(size * (count - 2) * ratio) if None not in (size, count, ratio) else None,
            'code': master.code(_disk_key(dk.get('type'), dk.get('size')), _disk_name(dk.get('type'), dk.get('size')), maker) if dk.get('type') else '',
        })
    model = (item.get('model') or '').strip()
    return {'disks': disks, 'codes': {
        'war': master.code(_code_key(f'{model}_WAR', ' .-('), f'{model} WAR') if model else '',
        'sto': master.code(_code_key(model, ' .-('), model) if model else '',
    }}


WIN_KEYS = ('win_vl', 'win_dsp')
WIN_SUFFIX = {'win_vl': 'VL', 'win_dsp': 'DSP'}


def win_choice(items):
    """License 줄에서 고른 Windows 수량 기준 {키: 버전}. 고른 줄이 없으면 빈 dict (Volume·DSP 둘 다 계산)"""
    out = {}
    for it in items:
        if it['block'] != 'license':
            continue
        d = it.get('data') or {}
        b = basis_of(it)
        k = b if b in WIN_KEYS else basis_for(it.get('model'), d.get('edition'))
        if k in WIN_KEYS:
            v = text(d.get('version'))
            if v or k not in out:
                out[k] = out.get(k) or v
    return out


def sw_names(items):
    """SW-수량산정 머리글 제품명. Windows는 License 줄 버전으로 (예: Microsoft Windows Server 2022 VL)"""
    names = {p['key']: p['name'] for p in SW_PRODUCTS}
    for k, v in win_choice(items).items():
        if v:
            names[k] = f'Microsoft Windows Server {v} {WIN_SUFFIX[k]}'
    return names


def project_groups(items):
    """줄의 과제(project) 값별로 묶은 [(과제, [줄 번호...])]. 과제 값이 2가지 미만이면 None (한 과제)"""
    groups = {}
    for i, it in enumerate(items):
        groups.setdefault(it.get('project'), []).append(i)
    return list(groups.items()) if len(groups) >= 2 else None


def compute(items, master=None):
    """줄마다 계산값(calc)과 SW 합계를 돌려준다: {'rows': [calc...], 'sw_total': {키: 수량}, 'sw_existing': {키: 수량}}

    sw_existing: 기존 장비 서버에서 나온 수량 (이미 보유한 것으로 보고 구매 수량에서 뺀다)

    과제가 2개 이상(줄의 project 값이 여러 가지)이면 과제마다 따로 계산한다:
      License 수량 기준(SW 수량 산정)은 같은 과제의 서버만 더하고, 빠진 라이선스도 과제마다 알려 준다.
      sw_total·sw_existing은 과제 합계를 다시 더한 값 (화면 소계 줄용)
    """
    master = master or Master()
    groups = project_groups(items)
    if not groups:
        return _compute_one(items, master)
    rows = [None] * len(items)
    sw_total, sw_existing, needs = {k: 0 for k in SW_KEYS}, {k: 0 for k in SW_KEYS}, []
    for project, idx in groups:
        part = _compute_one([items[i] for i in idx], master)
        for i, c in zip(idx, part['rows']):
            rows[i] = c
        for k in SW_KEYS:
            sw_total[k] += part['sw_total'].get(k) or 0
            sw_existing[k] += part['sw_existing'].get(k) or 0
        for n in part['license_needs']:
            n = dict(n, project=project, key=f"{project}:{n['key']}")
            if n.get('row'):
                n['row'] = dict(n['row'], project=project)
            if n.get('choice'):
                n['choice'] = [dict(ch, row=dict(ch['row'], project=project)) for ch in n['choice']]
            needs.append(n)
    return {'rows': rows, 'sw_total': {k: clean_num(v) for k, v in sw_total.items()},
            'sw_existing': {k: clean_num(v) for k, v in sw_existing.items()}, 'license_needs': needs}


def _compute_one(items, master):
    """과제 하나(또는 과제 구분 없는 심의건)의 계산 (compute 설명 참고)"""
    rows, sw_total, sw_existing = [], {k: 0 for k in SW_KEYS}, {k: 0 for k in SW_KEYS}
    # Windows는 License 줄에서 고른 것(Volume 또는 DSP)만 센다. 아직 안 골랐으면 둘 다 (화면에서 고르게)
    win = win_choice(items)
    for it in items:
        if it['block'] == 'server':
            c = server_calc(it, master)
            if win:
                for k in WIN_KEYS:
                    if k not in win:
                        c['sw'][k] = 0
            for k, v in c['sw'].items():
                sw_total[k] += v or 0
                if origin_of(it) == 'existing':
                    sw_existing[k] += v or 0
        elif it['block'] == 'storage':
            c = storage_calc(it, master)
        else:
            c = {}
            if it['block'] in ('etc', 'nw'):
                name, use = default_name(it)
                c['name'], c['usage'] = name, use
                c['codes'] = {'etc': master.code(_code_key((it.get('model') or '').strip(), ' .-('), (it.get('model') or '').strip())}
        c['origin'] = origin_of(it)
        rows.append(c)
    sw_total = {k: clean_num(v) for k, v in sw_total.items()}
    sw_existing = {k: clean_num(v) for k, v in sw_existing.items()}
    # License: 수량 산정 기준(basis)이 있으면 SW-수량산정 합계를 수량으로
    # 신규 구매로 잡힌 제품 (이 제품은 '기존' 줄에 신규 서버분을 더하지 않음)
    buy_keys = set()
    for it in items:
        if it['block'] == 'license' and origin_of(it) != 'existing':
            d = it.get('data') or {}
            buy_keys.add(basis_of(it) or basis_for(it.get('model'), d.get('edition')))
    buy_keys.discard('')
    for it, c in zip(items, rows):
        if it['block'] != 'license':
            continue
        d = it.get('data') or {}
        basis = basis_of(it)
        # 수량 기준이 있으면: 구매 수량 = 신규 장비분, 보유 수량 = 기존 장비분 / 직접 입력이면 모두 구매 수량
        #   줄의 선택이 '신규'면 모두 구매. '기존' + 수량 기준: 자동과 같음 (기존 서버분 보유, 신규 서버분 구매 = 증설)
        #   '기존' + 직접 입력: 입력 수량 = 보유. 같은 제품의 신규 서버분(SW 수량 산정)은 구매(증설)로 더한다
        #     (같은 제품을 신규 줄로 따로 넣었으면 그 줄이 구매하므로 더하지 않음)
        pick = origin_of(it)
        add, key = 0, ''
        # 수량 기준을 골랐어도 SW 수량 산정에 그 제품 수량이 하나도 없으면(빈 표) 직접 입력처럼 입력 수량을 쓴다.
        #   그대로 두면 구매·보유가 모두 0이 되어 화면에 '-'로 나오고 PPT·엑셀에서 줄이 빠진다
        basis_empty = basis in SW_BY_KEY and not (sw_total.get(basis) or 0)
        if basis_empty:
            basis = ''
        if basis in SW_BY_KEY:
            total = sw_total.get(basis) or 0
            held = sw_existing.get(basis) or 0
        else:
            total, held = num(it.get('qty')) or 0, 0
        if pick == 'new':
            held = 0
        elif pick == 'existing' and basis not in SW_BY_KEY:
            held = total
            key = basis_for(it.get('model'), d.get('edition'))
            if key and key not in buy_keys:
                add = (sw_total.get(key) or 0) - (sw_existing.get(key) or 0)
                total += add
                buy_keys.add(key)   # 같은 제품의 다른 '기존' 줄에는 또 더하지 않음
        c['add_from'] = key if add else ''   # 신규 서버분을 더한 SW 수량 산정 제품 키
        c['basis_empty'] = basis_empty       # 수량 기준을 골랐지만 SW 수량 산정 값이 없어 입력 수량을 씀
        c['basis_ignored'] = bool(text(d.get('basis'))) and not basis_of(it)   # 제품에 맞지 않는 기준이라 무시함
        c['basis_used'] = basis              # 실제로 쓴 수량 기준 ('' = 입력 수량)
        c['qty'] = clean_num(total - held) if (basis in SW_BY_KEY or num(it.get('qty')) is not None or add) else None
        c['qty_existing'] = clean_num(held)
        c['pick'] = pick
        c['origin'] = ('mixed' if c['qty'] else 'existing') if c['qty_existing'] else \
            ('existing' if pick == 'existing' and not c['qty'] else 'new')
        c['license'] = 'subscription' if '구독' in (it.get('model') or '') else 'Perpetual'
        c['unit'] = SW_BY_KEY[basis]['unit'] if basis in SW_BY_KEY else ''
        sw_name = ' '.join(x for x in (text(it.get('model')), text(d.get('version')), text(d.get('edition'))) if x)
        c['codes'] = {'sw': master.code(_code_key(sw_name, ' .-()'), sw_name) if sw_name else ''}
    return {'rows': rows, 'sw_total': sw_total, 'sw_existing': sw_existing,
            'license_needs': license_needs(items, sw_total)}


def basis_of(item):
    """License 줄에 고른 수량 기준. 그 제품에 맞지 않는 기준은 '' (직접 입력)

    자사 프로그램처럼 수량 기준이 없는 제품에 예전에 잘못 골라 둔 기준(예: APMI ADC-R + Win VL)이
    다른 제품의 합계를 가져오지 않게 한다. 화면도 제품에 맞는 기준만 보여 준다.
    """
    b = text((item.get('data') or {}).get('basis'))
    return b if b in SW_BY_KEY and b in LICENSE_BASIS.get(text(item.get('model')), []) else ''


def basis_for(model, edition=''):
    """제품·에디션에 맞는 수량 기준 (여러 개면 에디션으로 고름, 못 고르면 첫 번째)"""
    keys = LICENSE_BASIS.get(text(model), [])
    ed = text(edition).upper()
    for k in keys:
        if (ed == 'LINUX' and k.endswith('linux')) or (ed == 'WINDOWS' and k.endswith('win')) \
                or (ed == 'ENTERPRISE' and k.endswith('_ee')) or (ed == 'STANDARD' and k.endswith('_se')):
            return k
    return keys[0] if keys else ''


def license_needs(items, sw_total):
    """서버 OS와 SW-수량산정으로 필요한데 License 표에 아직 없는 라이선스 줄 (화면에서 한 번에 추가)

    Windows는 DSP(16Core당)와 Volume(2Core당) 중 사용자가 고르므로 두 가지를 같이 돌려준다 (choice).
    """
    lic = [it for it in items if it['block'] == 'license']
    have_basis = {basis_of(it) for it in lic}
    have_model = {text(it.get('model')).upper() for it in lic}
    servers = [it for it in items if it['block'] == 'server']

    def os_of(it):
        return text((it.get('data') or {}).get('os'))

    def count(pred):
        return sum(int(num(it.get('qty')) or 1) for it in servers if pred(os_of(it).upper()))

    def version(prefix):
        vs = [re.sub(r'^\D*', '', os_of(it)) for it in servers if os_of(it).upper().startswith(prefix)]
        vs = [v for v in vs if v]
        return max(set(vs), key=vs.count) if vs else ''

    out = []
    win = count(lambda o: re.match(r'WINDOWS\s*20\d\d', o) is not None) + sum(
        num((it.get('data') or {}).get('vm_win')) or 0 for it in servers)
    if win and not have_basis & {'win_vl', 'win_dsp'} and not have_model & {'WINDOWS SERVER VOLUME', 'WINDOWS SERVER DSP'}:
        v = version('WINDOWS') or '2025'
        out.append({'key': 'windows', 'label': f'Windows Server {v}', 'reason': 'Windows 서버·VM이 있음',
                    'choice': [{'label': 'Volume (국내, 2Core당)', 'row': _LIC('OS', 'MicroSoft', 'Windows Server Volume', v, 'Standard', 'win_vl')},
                               {'label': 'DSP (해외, 16Core당)', 'row': _LIC('OS', 'MicroSoft', 'Windows Server DSP', v, 'Standard', 'win_dsp')}]})
    if count(lambda o: o.startswith('RHEL')) and 'rhel' not in have_basis and not have_model & {'REDHATLINUX 구독', 'REDHATLINUX'}:
        v = version('RHEL')
        out.append({'key': 'rhel', 'label': f'RedHatLinux 구독 {v}'.strip(), 'reason': 'RHEL 서버가 있음',
                    'row': _LIC('OS', 'RedHat', 'RedHatLinux 구독', v, '', 'rhel')})
    if count(lambda o: 'VSPHERE' in o) and 'vsphere' not in have_basis and not have_model & {'VSPHERE 구독', 'VSPHERE'}:
        v = version('VSPHERE').split('.')[0]
        out.append({'key': 'vsphere', 'label': f'vSphere 구독 {v}'.strip(), 'reason': 'vSphere 서버가 있음',
                    'row': _LIC('HyperVisor', 'VMWare', 'vSphere 구독', v, 'Standard', 'vsphere')})
    for prefix, maker, model in (('UBUNTU', '캐노니컬', 'Ubuntu'), ('CENTOS', 'RedHat', 'CentOS')):
        n = count(lambda o, p=prefix: o.startswith(p))
        if n and model.upper() not in have_model:
            row = _LIC('OS', maker, model, version(prefix))
            row['qty'] = n
            out.append({'key': model.lower(), 'label': f'{model} {version(prefix)}'.strip(), 'reason': f'{model} 서버 {n}대',
                        'row': row})
    for key, row in MANUAL_LICENSE.items():
        covered = any(text(it.get('model')).upper() == row['model'].upper()
                      and text((it.get('data') or {}).get('edition')).upper() in ('', row['data']['edition'].upper())
                      for it in lic)
        if (sw_total.get(key) or 0) > 0 and key not in have_basis and not covered:
            out.append({'key': key, 'label': ' '.join(x for x in (row['model'], row['data']['version'], row['data']['edition']) if x),
                        'reason': f"SW 수량 산정 {SW_BY_KEY[key]['name']} {clean_num(sw_total[key])}", 'row': row})
    return out


# ---------------------------------------------------------------------------
# 엑셀 만들기 (V3 매크로 엑셀과 같은 칸 배치)
# ---------------------------------------------------------------------------
# 1·2행 헤더: (열, 1행, 2행)
SPEC_HEADER = [
    ('A', '업무', ''), ('B', '유형', ''), ('C', '장비명', ''), ('D', '장비\n구분', ''), ('E', '제조사', ''),
    ('F', 'Model', ''), ('G', '수량', ''), ('H', 'Guest\n수량', ''), ('I', 'OS', ''),
    ('J', 'CPU', '모델'), ('K', '', '속도(GHz)'), ('L', '', 'core'), ('M', '', '수량'),
    ('N', 'MEMORY', 'Total(GB)'), ('O', '', '구매 사양'), ('P', '', '수량'),
    ('Q', 'Disk1(GB)', 'Total(GB)'), ('R', '', 'Type'), ('S', '', '구매 사양'), ('T', '', '수량'),
    ('U', 'Disk2(GB)', 'Total(GB)'), ('V', '', 'Type'), ('W', '', '구매 사양'), ('X', '', '수량'),
    ('Y', 'HBA', '제품'), ('Z', '', '수량'), ('AA', 'NIC 01', '종류'), ('AB', '', '수량'),
    ('AC', 'GPU', '제품'), ('AD', '', '수량'), ('AE', '비고', ''),
    ('AF', 'Server CIS-CODE', ''), ('AG', 'CPU CIS-CODE', ''), ('AH', 'RAM CIS-CODE', ''),
    ('AI', 'DISK1 CIS-CODE', ''), ('AJ', 'DISK2 CIS-CODE', ''), ('AK', 'GPU CIS-CODE', ''),
    ('AL', '워런티 CIS-CODE', ''), ('AM', 'STORAGE CIS-CODE', ''), ('AN', 'ETC CIS-CODE', ''), ('AO', 'SW CIS-CODE', ''),
    (ORIGIN_COL, ORIGIN_HEADER, ''), (HELD_COL, HELD_HEADER, ''), (PPT_USE_COL, PPT_USE_HEADER, ''),
]
DIST_HIDE_FROM = 'AF'   # 배포용 엑셀에서 이 열부터 오른쪽 끝까지 숨김
# 서버 부품 칸 묶음: 모든 줄이 비어 있으면 숨김 (Disk2·HBA·NIC·GPU)
HIDE_IF_EMPTY = [('U', 'X'), ('Y', 'Z'), ('AA', 'AB'), ('AC', 'AD')]
HEADER_MERGE = ['J1:M1', 'N1:P1', 'Q1:T1', 'U1:X1', 'Y1:Z1', 'AA1:AB1', 'AC1:AD1']
SUB_HEADERS = {
    'storage': {'A': '업무', 'B': '유형', 'C': '장비명', 'D': '용도', 'E': '제조사', 'F': 'Model', 'G': '수량',
                'H': 'Type', 'I': 'Total', 'J': '디스크(TB)', 'K': ' 수량', 'L': '가용율', 'N': 'usable', 'AE': '비고',
                ORIGIN_COL: ORIGIN_HEADER},
    'etc': {'A': '업무', 'B': '유형', 'C': '장비명', 'D': '용도', 'E': '제조사', 'F': 'Model', 'G': '수량', 'I': 'Spec', 'AE': '비고',
            ORIGIN_COL: ORIGIN_HEADER},
    'license': {'A': '업무', 'B': '유형', 'C': '장비명', 'D': '용도', 'E': '제조사', 'F': 'Model', 'G': '구매 수량',
                'I': '버전', 'J': 'Edition', 'K': '라이선스', 'L': '라이선스 단위', 'AE': '비고',
                ORIGIN_COL: ORIGIN_HEADER, HELD_COL: '보유 수량 (기존 장비분)'},
}
SUB_HEADERS['nw'] = SUB_HEADERS['etc']

_thin = Side(style='thin', color='BFBFBF')
BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)
HEAD_FILL = PatternFill('solid', fgColor='DDEBF7')
SUB_FILL = HEAD_FILL          # 구역 머리글 (스토리지·ETC·NW·License)도 같은 색 (V3 엑셀과 같음)
TOTAL_FILL = None             # 소계 행은 색 없이 굵게
OLD_FILL = PatternFill('solid', fgColor='EDEDED')   # 기존 장비 줄 (연한 회색). 신규 구매 줄은 흰색
FONT = Font(name='맑은 고딕', size=9)
FONT_BOLD = Font(name='맑은 고딕', size=9, bold=True)
FONT_RED = Font(name='맑은 고딕', size=9, color='FF0000')
WHITE_FILL = PatternFill('solid', fgColor='FFFFFF')
CENTER = Alignment(horizontal='center', vertical='center')
CENTER_WRAP = Alignment(horizontal='center', vertical='center', wrap_text=True)
LEFT = Alignment(horizontal='left', vertical='center')
MAX_WIDTH = 45      # 칸 너비 상한 (넘는 글자는 줄바꿈)
HEADER_CAP = 14     # 머리글 글자는 이 너비까지만 칸을 넓히고 나머지는 줄바꿈


def _put(ws, ref, value, unit=None, whole=False):
    if value is None or value == '':
        return
    ws[ref] = value
    if unit and isinstance(value, (int, float)):
        ws[ref].number_format = unit_format(value, unit, whole)


def unit_format(value, unit, whole=False):
    """3.2 + TB → 0.0"TB" (엑셀에 3.2TB로 보이게). whole=True면 소수점 없이 (usable 등)"""
    frac = '' if whole or float(value).is_integer() else str(clean_num(value)).split('.')[1]
    return ('0.' + '0' * len(frac) if frac else '0') + f'"{unit}"'


def _style_row(ws, r, last_col, fill=None, bold=False, wrap=False):
    for c in range(1, last_col + 1):
        cell = ws.cell(r, c)
        cell.border = BORDER
        cell.alignment = CENTER_WRAP if wrap else CENTER
        cell.font = FONT_BOLD if bold else FONT
        if fill:
            cell.fill = fill


def _text_width(v, fmt=''):
    """엑셀 칸에 보이는 글자 폭 (한글 2, 그 외 1)"""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        s = str(clean_num(v)) + ''.join(re.findall(r'"([^"]*)"', fmt or ''))
        if '%' in (fmt or ''):
            s = f'{v * 100:.1f}%'
    else:
        s = str(v)
    return max((sum(2 if ord(ch) > 0x1100 else 1 for ch in line) for line in s.split('\n')), default=0)


def _autofit(ws, header_rows, last_col):
    """내용에 맞게 칸 너비를 정한다. 머리글은 HEADER_CAP까지만 넓히고, 너무 긴 값은 줄바꿈한다"""
    merged = {}
    for rng in ws.merged_cells.ranges:
        if rng.max_col > rng.min_col:
            for row in range(rng.min_row, rng.max_row + 1):
                for col in range(rng.min_col, rng.max_col + 1):
                    merged[(row, col)] = True
    widths = {}
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=last_col):
        for cell in row:
            if cell.value in (None, '') or (cell.row, cell.column) in merged:
                continue
            w = _text_width(cell.value, cell.number_format)
            if cell.row in header_rows:
                w = min(w, HEADER_CAP)
            elif w > MAX_WIDTH:
                cell.alignment = CENTER_WRAP
                w = MAX_WIDTH
            widths[cell.column] = max(widths.get(cell.column, 0), w)
    for c in range(1, last_col + 1):
        ws.column_dimensions[get_column_letter(c)].width = max(4.5, widths.get(c, 3) * 1.1 + 1.5)


def _sorted(items, block):
    return [it for it in items if it['block'] == block]


def _fmt_n(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


def _gray(ws, r1, r2, c1, c2):
    for rr in range(r1, r2 + 1):
        for cc in range(c1, c2 + 1):
            ws.cell(rr, cc).fill = OLD_FILL


def _hide_empty_groups(ws, header_rows):
    """HIDE_IF_EMPTY 칸 묶음 중 머리글 아래 모든 줄이 비어 있는 묶음은 열을 숨김"""
    for a, b in HIDE_IF_EMPTY:
        c1, c2 = column_index_from_string(a), column_index_from_string(b)
        used = any(ws.cell(r, c).value not in (None, '')
                   for r in range(3, ws.max_row + 1) if r not in header_rows for c in range(c1, c2 + 1))
        if not used:
            for c in range(c1, c2 + 1):
                ws.column_dimensions[get_column_letter(c)].hidden = True


def build_workbook(case_title, items, master=None, cpus=None, dist=False, projects=None):
    """화면 입력값 → 엑셀(openpyxl Workbook). 수식 대신 계산값을 넣는다

    기존 장비 줄은 연한 회색 바탕(License도 모두 보유면 회색). dist=True(배포용)이면 License 수량 칸에
    합계(보유+구매)를 적고, 기존+신규 섞인 줄은 비고에 '기존 n개 + 신규 n개'와 수량 칸 빨간 글씨.
    dist 엑셀은 PPT 엔진 입력으로 쓰지 않는다.

    projects: 과제가 2개 이상인 심의건의 과제 목록 [{id, name, product}] (2026-12-07)
      - 구역마다 줄을 과제 순서로 묶고, 서버 줄의 '업무'(A열)는 과제명 (PPT 변경 내용 표가 과제별로 묶임)
      - 줄마다 '과제' 칸(PROJECT_COL)에 과제명, '과제' 시트에 업무명과 과제 목록 (PPT 엔진이 과제별 추진 내용 쪽을 만듦)
      - PPT 용도를 비워 둔 장비 줄은 과제명을 용도로 (HW 자원 현황 '용도 및 사용 범위')
    """
    master = master or Master()
    projects = projects if projects and len(projects) >= 2 else None
    p_name = {}
    if projects:
        order = {p['id']: i for i, p in enumerate(projects)}
        p_name = {p['id']: p['name'] for p in projects}
        first = projects[0]['id']
        # 과제가 없거나 모르는 과제인 줄은 첫 과제로 (저장할 때도 같은 규칙)
        items = [it if it.get('project') in order else dict(it, project=first) for it in items]
        items = sorted(items, key=lambda it: order[it['project']])   # 같은 과제 안에서는 화면 순서 그대로
    calc = compute(items, master)
    calc_of = {id(it): c for it, c in zip(items, calc['rows'])}

    def proj(it):
        return p_name.get(it.get('project'), '')

    def use_of(it):
        """PPT 용도: 입력값, 과제가 여럿이면 비었을 때 과제명"""
        return (it.get('data') or {}).get('ppt_use') or (proj(it) or None)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SRC_SHEET
    last_col = column_index_from_string(PROJECT_COL if projects else PPT_USE_COL)

    def mark(it, r1, r2):
        """과제가 여럿이면 줄(r1~r2행)의 '과제' 칸에 과제명"""
        if projects:
            for rr in range(r1, r2 + 1):
                ws[f'{PROJECT_COL}{rr}'] = proj(it)

    header = SPEC_HEADER + ([(PROJECT_COL, PROJECT_HEADER, '')] if projects else [])
    for col, h1, h2 in header:
        _put(ws, f'{col}1', h1)
        _put(ws, f'{col}2', h2)
        if not h2 and col not in ('K', 'L', 'M'):
            ws.merge_cells(f'{col}1:{col}2')
    for m in HEADER_MERGE:
        ws.merge_cells(m)
    _style_row(ws, 1, last_col, HEAD_FILL, True, wrap=True)
    _style_row(ws, 2, last_col, HEAD_FILL, True, wrap=True)
    header_rows = {1, 2}

    r = 3
    sw_rows = []  # SW-수량산정 시트용 (서버 줄, 계산값)

    def sub_header(block):
        nonlocal r
        for col, v in SUB_HEADERS[block].items():
            ws[f'{col}{r}'] = v
        if projects:
            ws[f'{PROJECT_COL}{r}'] = PROJECT_HEADER
        _style_row(ws, r, last_col, SUB_FILL, True, wrap=True)
        header_rows.add(r)
        r += 1

    def block_label(first_row, last_row, label):
        ws[f'A{first_row}'] = label
        if last_row > first_row:
            ws.merge_cells(f'A{first_row}:A{last_row}')

    # 서버
    servers = _sorted(items, 'server')
    runs = []   # (업무 칸 글, 첫 행, 끝 행)
    for it in servers:
        d, c = it.get('data') or {}, calc_of[id(it)]
        parts = server_parts(d)
        vals = {
            'B': '서버', 'C': it.get('name'), 'D': it.get('usage') or c['usage'], 'E': it.get('maker'),
            'F': it.get('model'), 'G': clean_num(num(it.get('qty'))), 'H': c['guest'], 'I': d.get('os'),
            'J': d.get('cpu'), 'K': c['clock'] if d.get('cpu') else None, 'L': c['cores'] if d.get('cpu') else None,
            'M': clean_num(num(d.get('cpu_qty'))), 'O': d.get('mem'), 'P': clean_num(num(d.get('mem_qty'))),
            'AE': it.get('note'), 'AF': c['codes']['svr'], 'AG': c['codes']['cpu'], 'AH': c['codes']['ram'],
            'AL': c['codes']['war'], ORIGIN_COL: ORIGIN_LABEL[c['origin']], PPT_USE_COL: use_of(it),
        }
        for col, v in vals.items():
            _put(ws, f'{col}{r}', v)
        _put(ws, f'N{r}', c['mem_total'], 'GB')
        # 부품이 칸(Disk 2개, HBA·NIC·GPU 1개)보다 많으면 아래 행(유형 칸 비움)에 이어서 적는다
        #   PPT 엔진은 유형이 빈 아래 행을 같은 서버의 추가 부품으로 읽는다
        n_rows = max(1, math.ceil(len(parts['disks']) / 2), len(parts['hbas']), len(parts['nics']), len(parts['gpus']))
        for j in range(n_rows):
            rr = r + j
            for slot, (tot, typ, size, qty, code) in enumerate((('Q', 'R', 'S', 'T', 'AI'), ('U', 'V', 'W', 'X', 'AJ'))):
                i = 2 * j + slot
                if i >= len(parts['disks']):
                    continue
                p, pc = parts['disks'][i], c['disks'][i]
                unit = p.get('unit') or ''
                _put(ws, f'{tot}{rr}', pc['total'], unit)
                _put(ws, f'{typ}{rr}', p.get('type'))
                _put(ws, f'{size}{rr}', clean_num(num(p.get('size'))), unit)
                _put(ws, f'{qty}{rr}', clean_num(num(p.get('qty'))))
                _put(ws, f'{code}{rr}', pc['code'])
            for key, col, qcol in (('hbas', 'Y', 'Z'), ('nics', 'AA', 'AB'), ('gpus', 'AC', 'AD')):
                if j < len(parts[key]):
                    _put(ws, f'{col}{rr}', text(parts[key][j].get('model')) or None)
                    _put(ws, f'{qcol}{rr}', clean_num(num(parts[key][j].get('qty'))))
            if j < len(parts['gpus']):
                _put(ws, f'AK{rr}', c['gpus'][j]['code'])
            _style_row(ws, rr, last_col)
        if c['origin'] == 'existing':
            _gray(ws, r, r + n_rows - 1, 2, last_col)
        mark(it, r, r + n_rows - 1)
        runs.append((proj(it) or case_title, r, r + n_rows - 1))
        sw_rows.append((it, c))
        r += n_rows
    # 서버 '업무' 칸: 과제가 하나면 업무명, 여럿이면 같은 과제의 서버끼리 묶어 과제명
    merged_runs = []
    for label, r1, r2 in runs:
        if merged_runs and merged_runs[-1][0] == label:
            merged_runs[-1][2] = r2
        else:
            merged_runs.append([label, r1, r2])
    for label, r1, r2 in merged_runs:
        block_label(r1, r2, label)
    ws[f'B{r}'] = '서버 소계'
    ws.merge_cells(f'B{r}:F{r}')
    ws[f'G{r}'] = clean_num(sum(num(it.get('qty')) or 0 for it in servers))
    _style_row(ws, r, last_col, TOTAL_FILL, True)
    ws[f'B{r}'].alignment = LEFT
    r += 1

    # 스토리지 (디스크 줄마다 한 행, 첫 행에만 장비 정보)
    storages = _sorted(items, 'storage')
    if storages:
        sub_header('storage')
        start = r
        for it in storages:
            c = calc_of[id(it)]
            disks = (it.get('data') or {}).get('disks') or [{}]
            first = r
            for i, dk in enumerate(disks):
                dc = c['disks'][i] if i < len(c['disks']) else {}
                if i == 0:
                    for col, v in {'B': '스토리지', 'C': it.get('name'), 'D': it.get('usage'), 'E': it.get('maker'),
                                   'F': it.get('model'), 'G': clean_num(num(it.get('qty'))), 'AE': it.get('note'),
                                   ORIGIN_COL: ORIGIN_LABEL[c['origin']],
                                   PPT_USE_COL: use_of(it)}.items():
                        _put(ws, f'{col}{r}', v)
                for col, v in {'H': dk.get('type'), 'K': clean_num(num(dk.get('count'))),
                               'AI': dc.get('code'), 'AL': c['codes']['war'], 'AM': c['codes']['sto']}.items():
                    _put(ws, f'{col}{r}', v)
                unit = dk.get('unit') or ''
                _put(ws, f'I{r}', dc.get('total'), unit, whole=True)
                _put(ws, f'J{r}', clean_num(num(dk.get('size'))), unit)
                _put(ws, f'N{r}', dc.get('usable'), unit, whole=True)
                _put(ws, f'L{r}', clean_num(num(dk.get('ratio'))))
                if num(dk.get('ratio')) is not None:
                    ws[f'L{r}'].number_format = '0.0%'
                _style_row(ws, r, last_col)
                r += 1
            if c['origin'] == 'existing':
                _gray(ws, first, r - 1, 2, last_col)
            mark(it, first, r - 1)
            if r - 1 > first:
                for col in list('BCDEFG') + [ORIGIN_COL, PPT_USE_COL] + ([PROJECT_COL] if projects else []):
                    ws.merge_cells(f'{col}{first}:{col}{r - 1}')
        block_label(start, r - 1, '스토리지')
        ws[f'B{r}'] = 'Storage 소계'
        ws.merge_cells(f'B{r}:F{r}')
        ws[f'G{r}'] = clean_num(sum(num(it.get('qty')) or 0 for it in storages))
        _style_row(ws, r, last_col, TOTAL_FILL, True)
        ws[f'B{r}'].alignment = LEFT
        r += 1

    # ETC, NW
    for block, label in (('etc', 'ETC'), ('nw', 'NW')):
        rows = _sorted(items, block)
        if not rows:
            continue
        sub_header(block)
        start = r
        for it in rows:
            c = calc_of[id(it)]
            for col, v in {'B': it.get('kind'), 'C': it.get('name') or c['name'], 'D': it.get('usage') or c['usage'],
                           'E': it.get('maker'), 'F': it.get('model'), 'G': clean_num(num(it.get('qty'))),
                           'I': (it.get('data') or {}).get('spec'), 'AE': it.get('note'), 'AN': c['codes']['etc'],
                           ORIGIN_COL: ORIGIN_LABEL[c['origin']],
                           PPT_USE_COL: use_of(it)}.items():
                _put(ws, f'{col}{r}', v)
            _style_row(ws, r, last_col)
            if c['origin'] == 'existing':
                _gray(ws, r, r, 2, last_col)
            mark(it, r, r)
            r += 1
        block_label(start, r - 1, label)

    # License
    licenses = _sorted(items, 'license')
    if licenses:
        sub_header('license')
        start = r
        for it in licenses:
            d, c = it.get('data') or {}, calc_of[id(it)]
            qty, note = c['qty'] if c['qty'] is not None else 0, it.get('note')
            held = c['qty_existing'] or 0
            if dist and held:   # 배포용: 기존 보유분도 적는다. 수량 칸은 합계(보유+구매)
                qty = held + (c['qty'] or 0)
                if c['qty']:
                    mix = f"기존 {_fmt_n(held)}개 + 신규 {_fmt_n(c['qty'])}개"
                    note = f'{mix} / {note}' if note else mix
            for col, v in {'B': it.get('kind'), 'C': it.get('name') or '-', 'D': it.get('usage') or it.get('kind'),
                           'E': it.get('maker'), 'F': it.get('model'), 'G': qty,
                           'I': _num_or_text(d.get('version')), 'J': d.get('edition'), 'K': c['license'], 'L': c['unit'],
                           'AE': note, 'AO': c['codes']['sw'],
                           ORIGIN_COL: ORIGIN_LABEL[c['origin']],
                           HELD_COL: None if dist else (c['qty_existing'] or None)}.items():
                _put(ws, f'{col}{r}', v)
            ws.merge_cells(f'L{r}:M{r}')
            _style_row(ws, r, last_col)
            if c['origin'] == 'existing':          # 모두 기존 보유: 연한 회색
                _gray(ws, r, r, 2, last_col)
            elif dist and held:                    # 기존+신규: 합계 칸만 흰 바탕 빨간 글씨
                ws[f'G{r}'].fill = WHITE_FILL
                ws[f'G{r}'].font = FONT_RED
            mark(it, r, r)
            r += 1
        block_label(start, r - 1, 'License')

    _autofit(ws, header_rows, last_col)
    ws.freeze_panes = 'C3'
    _hide_empty_groups(ws, header_rows)
    if dist:   # 배포용: 비고(AE) 오른쪽 칸(CIS 코드·기존/신규·보유 수량)부터 끝까지 숨김
        ws.column_dimensions.group(DIST_HIDE_FROM, 'XFD', hidden=True)

    _sw_sheet(wb.create_sheet(SW_SHEET), case_title, sw_rows, calc['sw_total'], sw_names(items),
              labels=[proj(it) or case_title for it, _ in sw_rows])
    if projects:
        _project_sheet(wb.create_sheet(PROJECT_SHEET), case_title, projects, hidden=dist)
    # 'CPU 호환 모델' 시트는 넣지 않는다 (K·L열에 클럭·코어 값을 넣으므로 PPT 엔진도 필요 없음)
    for sheet in wb.worksheets:   # 눈금선 끄기
        sheet.sheet_view.showGridLines = False
    return wb


def _project_sheet(ws, case_title, projects, hidden=False):
    """'과제' 시트: 1행 업무명, 3행부터 과제 순서·과제명·제품 (PPT 엔진 make_ppt.read_projects가 읽음)"""
    ws['A1'], ws['B1'] = '업무명', case_title
    for col, v in zip('ABC', ('순서', '과제명', '제품')):
        ws[f'{col}2'] = v
    _style_row(ws, 2, 3, HEAD_FILL, True)
    for i, p in enumerate(projects, 1):
        ws[f'A{i + 2}'], ws[f'B{i + 2}'], ws[f'C{i + 2}'] = i, p['name'], p.get('product') or ''
        _style_row(ws, i + 2, 3)
    ws.column_dimensions['B'].width = 30
    ws.column_dimensions['C'].width = 20
    if hidden:
        ws.sheet_state = 'hidden'


def _num_or_text(v):
    n = num(v)
    return clean_num(n) if n is not None and re.fullmatch(r'\s*-?\d+(\.\d+)?\s*', str(v)) else (v or None)


def _sw_sheet(ws, case_title, rows, totals, names=None, labels=None):
    """SW-수량산정 시트. labels: 서버 줄마다 '업무' 칸 글 (과제가 여럿이면 과제명, 같은 글이 이어지면 한 칸으로 합침)"""
    heads = {'B1': '업무', 'C1': '유형', 'D1': '장비명', 'E1': 'CPU\n수량', 'F1': 'VM\n설치여부', 'G1': 'VM OS Type',
             'G3': 'Windows', 'H3': 'Linux', 'I1': 'Core \n수량', 'J1': 'OS', 'M1': 'Vmware', 'O1': 'HA', 'R1': 'DBMS',
             'U1': '비고', 'J2': 'Spec.', 'M2': 'Spec.', 'O2': 'Spec.', 'R2': 'Spec.'}
    for ref, v in heads.items():
        ws[ref] = v
    for i, p in enumerate(SW_PRODUCTS):
        col = get_column_letter(SW_FIRST_COL + i)
        ws[f'{col}3'] = (names or {}).get(p['key'], p['name'])
        ws[f'{col}4'] = p['unit']
    for m in ('B1:B4', 'C1:C4', 'D1:D4', 'E1:E4', 'F1:F4', 'I1:I4', 'U1:U4', 'G1:H2', 'G3:G4', 'H3:H4',
              'J1:L1', 'J2:L2', 'M1:N1', 'M2:N2', 'O1:Q1', 'O2:Q2', 'R1:T1', 'R2:T2'):
        ws.merge_cells(m)
    for r in range(1, 5):
        _style_row(ws, r, 21, HEAD_FILL, True, wrap=True)
    r = 5
    for it, c in rows:
        d = it.get('data') or {}
        vals = {'C': '서버', 'D': it.get('name'), 'E': clean_num(num(d.get('cpu_qty'))), 'F': 'O' if c['vm'] else None,
                'G': c['sw_used']['vm_win'], 'H': c['sw_used']['vm_linux'], 'I': c['sw_used']['core'],
                'U': '기존 장비' if c.get('origin') == 'existing' else None}
        for i, k in enumerate(SW_KEYS):
            v = c['sw'].get(k)
            vals[get_column_letter(SW_FIRST_COL + i)] = v if v else (0 if SW_BY_KEY[k]['rule'] != 'manual' else None)
        for col, v in vals.items():
            _put(ws, f'{col}{r}', v)
        _style_row(ws, r, 21)
        if c.get('origin') == 'existing':
            _gray(ws, r, r, 3, 21)
        r += 1
    # 업무 칸: 과제가 하나면 업무명 한 칸, 여럿이면 같은 과제의 서버끼리 묶어 과제명
    runs = []
    for i, label in enumerate(labels or [case_title] * len(rows)):
        label = label or case_title
        if runs and runs[-1][0] == label:
            runs[-1][2] = 5 + i
        else:
            runs.append([label, 5 + i, 5 + i])
    for label, r1, r2 in runs:
        ws[f'B{r1}'] = label
        ws[f'B{r1}'].alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        if r2 > r1:
            ws.merge_cells(f'B{r1}:B{r2}')
    ws[f'B{r}'] = '소계'
    ws.merge_cells(f'B{r}:I{r}')
    for i, k in enumerate(SW_KEYS):
        ws[f'{get_column_letter(SW_FIRST_COL + i)}{r}'] = totals.get(k) or 0
    _style_row(ws, r, 21, TOTAL_FILL, True)
    _autofit(ws, {1, 2, 3, 4}, 21)
    ws.row_dimensions[3].height = 48
    # 수량이 하나도 없는 SW 제품 열은 숨김
    for i, k in enumerate(SW_KEYS):
        if not totals.get(k):
            ws.column_dimensions[get_column_letter(SW_FIRST_COL + i)].hidden = True



# ---------------------------------------------------------------------------
# 올린 엑셀 → 화면 입력 줄
# ---------------------------------------------------------------------------
SERVER_COLS = {
    'os': 'I', 'cpu': 'J', 'cpu_qty': 'M', 'mem': 'O', 'mem_qty': 'P',
    'disk1_type': 'R', 'disk1': 'S', 'disk1_qty': 'T', 'disk2_type': 'V', 'disk2': 'W', 'disk2_qty': 'X',
    'hba': 'Y', 'hba_qty': 'Z', 'nic': 'AA', 'nic_qty': 'AB', 'gpu': 'AC', 'gpu_qty': 'AD',
}
_SW_REF = re.compile(r"SW-수량산정'?!\$?([A-Z]+)\$?(\d+)")


def _block_of(a):
    u = a.upper().replace(' ', '')
    if u in ('스토리지', 'STORAGE'):
        return 'storage'
    if u == 'ETC':
        return 'etc'
    if u in ('NW', 'NETWORK'):
        return 'nw'
    if u in ('LICENSE', 'S/W', 'SW'):
        return 'license'
    return 'server'


def _cell_value(v):
    """숫자는 숫자 그대로, 글자는 다듬어서"""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return clean_num(v)
    return text(v)


def read_items(values_wb, formulas_wb=None):
    """매크로 엑셀(값으로 읽은 것, 수식으로 읽은 것) → (items, 경고 목록)"""
    if SRC_SHEET not in values_wb.sheetnames:
        raise ValueError(f"'{SRC_SHEET}' 시트가 없습니다.")
    ws = values_wb[SRC_SHEET]
    fws = formulas_wb[SRC_SHEET] if formulas_wb is not None and SRC_SHEET in formulas_wb.sheetnames else None
    # 열 밀림 보정 (make_ppt.Sheet와 같은 규칙): 1행에서 '유형' 헤더 위치로 칸 수 계산
    off = 0
    for c in range(1, min(ws.max_column, 10) + 1):
        if text(ws.cell(1, c).value) == '유형':
            off = max(0, c - 2)
            break

    def v(r, col):
        return _cell_value(ws.cell(r, column_index_from_string(col) + off).value)

    def raw(r, col):
        return ws.cell(r, column_index_from_string(col) + off).value

    items, warnings, block, last_storage, last_server = [], [], 'server', None, None
    sw_total_row = _sw_total_row(values_wb)
    # '기존/신규' 칸 (ITAMS가 만든 엑셀에만 있음. 없으면 모두 신규)
    origin_c = next((c for c in range(1, ws.max_column + 1) if text(ws.cell(1, c).value) == ORIGIN_HEADER), None)
    ppt_use_c = next((c for c in range(1, ws.max_column + 1) if text(ws.cell(1, c).value) == PPT_USE_HEADER), None)
    for r in range(3, ws.max_row + 1):
        if ws.row_dimensions[r].hidden:
            continue
        a, b, c = v(r, 'A'), v(r, 'B'), v(r, 'C')
        a, b, c = text(a), text(b), text(c)
        if a == '업무' or b == '유형':
            continue
        if a:
            block = _block_of(a)
        if '소계' in b or '소계' in a:
            continue
        if not b:
            # 스토리지 아래 줄: 같은 스토리지의 추가 디스크
            if block == 'storage' and last_storage is not None and (v(r, 'H') or v(r, 'J') != ''):
                last_storage['data']['disks'].append(_storage_disk(v, r, ws.cell(r, column_index_from_string('J') + off)))
            # 서버 아래 줄: 같은 서버의 추가 디스크·HBA·NIC·GPU
            elif block == 'server' and last_server is not None:
                more = server_parts(_server_cols(v, ws, r, off))
                for key in PART_FIELDS:
                    last_server['data'][key] = (last_server['data'][key] + more[key])[:MAX_PARTS]
            continue
        if block == 'server' and b not in ('서버', 'SERVER', 'Server'):
            # 업무 칸이 비어 있는 다른 구역 (예: 업무명 없이 바로 License)
            if b.upper() in ('OS', 'HYPERVISOR', 'HA', 'DBMS'):
                block = 'license'
            else:
                warnings.append(f'{r}행: 유형 "{b}"을(를) 서버로 읽었습니다.')
        it = {'block': block, 'kind': b, 'name': c, 'usage': '', 'maker': text(v(r, 'E')), 'model': text(v(r, 'F')),
              'qty': num(raw(r, 'G')), 'note': text(v(r, 'AE')), 'data': {}}
        it['origin'] = 'existing' if origin_c and text(ws.cell(r, origin_c).value) == '기존' else 'new'
        if block == 'license' or b.upper() in ('OS', 'HYPERVISOR', 'HA', 'DBMS'):
            # License: '기존'·'변경(증설)'은 기존 줄 (수량 = 보유 수량. 증설분은 SW 수량 산정의 신규 서버분으로 다시 계산)
            #          그 밖(신규)은 자동 (수량 = 구매 수량)
            label = text(ws.cell(r, origin_c).value) if origin_c else ''
            held_c = origin_c + 1 if origin_c and text(ws.cell(1, origin_c + 1).value) == HELD_HEADER else None
            held = num(ws.cell(r, held_c).value) if held_c else None
            if label in ('기존', '변경(증설)') and held:
                it['origin'], it['qty'] = 'existing', clean_num(held)
            else:
                it['origin'] = 'auto'
        if block == 'server':
            it['kind'] = '서버'
            it['data'] = normalize_server(_server_cols(v, ws, r, off))
            last_server = it
        elif block == 'storage':
            it['kind'] = '스토리지'
            it['usage'] = text(v(r, 'D'))
            it['data'] = {'disks': [_storage_disk(v, r, ws.cell(r, column_index_from_string('J') + off))]}
            last_storage = it
        elif block in ('etc', 'nw'):
            auto_name, auto_use = default_name(it)
            if c == auto_name:
                it['name'] = ''
            d = text(v(r, 'D'))
            it['usage'] = '' if d == auto_use else d
            it['data'] = {'spec': text(v(r, 'I'))}
        else:
            it['name'] = '' if c == '-' else c
            d = text(v(r, 'D'))
            it['usage'] = '' if d == b else d
            basis = ''
            if fws is not None:
                m = _SW_REF.search(str(fws.cell(r, column_index_from_string('G') + off).value or ''))
                # SW-수량산정 '소계' 행을 가리킬 때만 자동 계산으로 본다 (다른 칸을 가리키면 값 그대로 직접 입력)
                if m and int(m.group(2)) == sw_total_row:
                    idx = column_index_from_string(m.group(1)) - SW_FIRST_COL
                    if 0 <= idx < len(SW_KEYS):
                        basis = SW_KEYS[idx]
            it['data'] = {'version': text(v(r, 'I')), 'edition': text(v(r, 'J')), 'basis': basis}
        if ppt_use_c and block != 'license' and text(ws.cell(r, ppt_use_c).value):
            it['data']['ppt_use'] = text(ws.cell(r, ppt_use_c).value)
        items.append(it)

    _read_sw_sheet(values_wb, items, warnings)
    return items, warnings


def _server_cols(v, ws, r, off):
    d = {k: v(r, col) for k, col in SERVER_COLS.items()}
    d['disk1_unit'] = _unit_of(ws.cell(r, column_index_from_string('S') + off), 'TB')
    d['disk2_unit'] = _unit_of(ws.cell(r, column_index_from_string('W') + off), 'GB')
    return d


def _sw_total_row(wb):
    if SW_SHEET not in wb.sheetnames:
        return None
    ws = wb[SW_SHEET]
    for r in range(5, ws.max_row + 1):
        if '소계' in text(ws.cell(r, 2).value):
            return r
    return None


def _unit_of(cell, default=''):
    """칸의 표시 형식에서 단위(TB/GB)를 읽는다. 값이 비었거나 단위가 없으면 default"""
    fmt = (cell.number_format or '').upper()
    for u in ('TB', 'GB'):
        if f'"{u}"' in fmt:
            return u
    return default


def _storage_disk(v, r, size_cell):
    return {'type': text(v(r, 'H')), 'size': v(r, 'J'), 'unit': _unit_of(size_cell, 'TB'), 'count': v(r, 'K'),
            'ratio': v(r, 'L')}


def _read_sw_sheet(wb, items, warnings):
    """SW-수량산정 시트에서 서버별 VM 수·코어 수·직접 입력 제품 수량을 장비명으로 찾아 넣는다"""
    if SW_SHEET not in wb.sheetnames:
        return
    ws = wb[SW_SHEET]
    servers = {}
    for it in items:
        if it['block'] == 'server' and it['name']:
            servers.setdefault(it['name'].strip().upper(), it)
    for r in range(5, ws.max_row + 1):
        host = text(ws.cell(r, 4).value)
        if not host or '소계' in text(ws.cell(r, 2).value):
            continue
        it = servers.get(host.upper())
        if it is None:
            warnings.append(f"SW-수량산정 {r}행: 장비명 '{host}'을(를) 구매 사양에서 찾지 못해 건너뛰었습니다.")
            continue
        d = it['data']
        for key, col in (('vm_win', 7), ('vm_linux', 8), ('core', 9)):
            d[key] = _cell_value(ws.cell(r, col).value)
        for i, p in enumerate(SW_PRODUCTS):
            if p['rule'] == 'manual':
                n = num(ws.cell(r, SW_FIRST_COL + i).value)
                if n:
                    d['sw'][p['key']] = clean_num(n)
