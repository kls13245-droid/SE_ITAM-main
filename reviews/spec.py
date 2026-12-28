"""
화면에서 입력한 구매 사양 ↔ 엑셀

- compute(items, ...)        : 엑셀 수식이 하던 계산 (장비 구분, Total, Guest 수량, SW-수량산정, 라이선스 수량, CIS 코드)
- build_workbook(case, items): 입력값으로 '구매 사양'·'SW-수량산정'·'리소스 산정'(틀) 시트를 만든다.
                               칸 배치는 심의 매크로 엑셀(V3)과 같아서 기존 PPT 엔진(make_ppt)이 그대로 읽는다.
- read_items(data)           : 올린 매크로 엑셀의 '구매 사양'·'SW-수량산정' 시트를 화면 입력 줄로 옮긴다.

items는 dict 목록이다. 키: block, kind, name, usage, maker, model, qty, note, data (models.SpecItem 설명 참고)
"""
import math
import re

from catalog import disk_types
from catalog.spec_norm import doc_spec, split_spec

import openpyxl
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter

from .xlstyle import set_style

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
    # RHEL 이름의 에디션은 License 줄에서 고른 값(Self-support·Standard·Premium)을 붙인다 (sw_names, 2026-12-16)
    {'key': 'rhel', 'group': 'OS', 'name': 'Red Hat Enterprise Linux 5Yr', 'unit': '2SKT(2VM) 당 1 Copy', 'rule': 'rhel'},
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
# 기존 스토리지에 더하는 디스크 줄 표시 (증설 디스크가 있는 심의건만 칸을 만듦, 2026-12-09). 엔진이 머리글 '증설'로 찾음
DISK_ADD_COL, DISK_ADD_HEADER = 'AT', '증설'
RED_FONT_COLOR = 'FF0000'   # 증설·변경(증설) 글자 (화면·엑셀·PPT 같은 빨강)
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
# 유형은 제품 기능이 아니라 이번 구성에서 맡는 역할로 적는다. 25G도 기본은 L2, L3는 실제로 라우팅에 쓸 때만 고름 (2026-12-28)
NW_KINDS = ['1G L2 Switch', '10G L2 Switch', '25G L2 Switch', '25G L3 Switch']
# SW: OS·HyperVisor·HA·DBMS가 아닌 S/W (미래로 제품 DM·MMS·MiDEWS 등 포함). 제조사 목록 '제조사_SW', 제품 목록 'SW_<제조사>'
#   예전 유형 '자사SW'(2026-12-09)는 'SW'로 합침 (2026-12-15). 자사 제품인지는 제조사(미래로시스템)로 판단
SW_KIND = 'SW'
OLD_OWN_SW_KIND = '자사SW'
LICENSE_KINDS = ['OS', 'HyperVisor', 'HA', 'DBMS', SW_KIND]
# 자사(미래로시스템) 제조사 표기: 저장 값은 '미래로시스템'. 아래 표기는 모두 같은 회사로 본다
MIRERO = '미래로시스템'
MIRERO_KEYS = {'미래로시스템', '미래로', 'MIRERO', 'MIREROSYSTEM', 'MIREROSYSTEMS', '미래로시스템즈'}


def is_mirero(maker):
    """'미래로' = '(주)미래로시스템' = 'mirero' = '미래로 시스템'"""
    s = re.sub(r'\(주\)|주식회사|㈜|\(株\)|\bCO\.?,?\s*LTD\.?|\bINC\.?', '', str(maker or ''), flags=re.I)
    return re.sub(r'[^0-9A-Z가-힣]', '', s.upper()) in MIRERO_KEYS


def normalize_license(it):
    """License 줄 표기 맞춤 (저장·가져오기 때): 유형 '자사SW' → 'SW', 미래로 제조사 표기 → '미래로시스템'"""
    if text(it.get('kind')).replace(' ', '').upper() == OLD_OWN_SW_KIND.upper():
        it['kind'] = SW_KIND
    if is_mirero(it.get('maker')):
        it['maker'] = MIRERO
    return it
LICENSE_KIND_KEYS = {k.upper() for k in LICENSE_KINDS} | {OLD_OWN_SW_KIND.upper()}   # 예전 엑셀의 '자사SW'도 License로 읽음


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


# 같은 벤더의 다른 표기 (공백·'-'·'_'를 뺀 대문자 기준). 화면에서 '벤더 정리'로 합친 표기는 ValueAlias('벤더')에 따로 쌓인다
VENDOR_ALIASES = {'퓨어스토리지': 'PURESTORAGE', '퓨어': 'PURESTORAGE', 'PURE': 'PURESTORAGE', '넷앱': 'NETAPP',
                  '삼성': 'SAMSUNG', '삼성전자': 'SAMSUNG', '엔비디아': 'NVIDIA', '델': 'DELL', 'HP': 'HPE',
                  '레노버': 'LENOVO', '시스코': 'CISCO', '아루바': 'ARUBA', '브로케이드': 'BROCADE',
                  '오라클': 'ORACLE', '레드햇': 'REDHAT'}


def norm_vendor(v):
    """벤더 비교용: 'Dell' = 'DELL', '퓨어스토리지' = 'Pure Storage'"""
    s = re.sub(r'[\s_\-]+', '', str(v or '')).upper()
    return VENDOR_ALIASES.get(s, s)


class Master:
    """기준정보 조회 (CPU 클럭·코어, CIS 코드)"""

    def __init__(self, cpus=None, codes=None, vendor_codes=None, spec_scores=None, usage_codes=None, disk_parts=None):
        # cpus: {이름: (클럭, 코어)}, codes: {이름 관리자 이름(code_*): CIS 코드} (공통)
        # spec_scores: CPU 점수 조회 (catalog.spec_score.Table 같은 것, score(이름, 칩 수) 메서드). 'db'면 처음 쓸 때 DB에서 읽음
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
        # 용도(서버·스토리지)를 정해 둔 품목 {(KEY, 벤더, 용도): CIS} 와 디스크 품목 목록 (확인 상태·같은 용량 후보, 2026-12-22)
        self.usage_codes = {(k.upper(), norm_vendor(vd), u): v for (k, vd, u), v in (usage_codes or {}).items()}
        self.disk_parts = disk_parts or []
        self._spec_scores = spec_scores
        self._vendor_keys = {k for k, _ in self.vendor_codes} | {k for k, v, _ in self.usage_codes if v}
        # 이름 관리자에 없어 '확인필요'가 된 것: {(KEY 대문자, 벤더): (품목, key, 벤더)} (CIS 코드 관리 화면에 '품목 없음'으로 보여 줌)
        #   벤더는 벤더마다 CIS가 다른 DISK·메모리만 구분하고 나머지는 '' (2026-12-22)
        self.missing = {}
        # 계산하면서 찾아 본 품목 전부: {(KEY 대문자, 벤더, 용도): (품목, key, CIS 코드 또는 None=품목 없음, 벤더)} (PPT CIS 비교에 씀)
        self.seen = {}
        # 심의 화면의 줄 종류로 정한 분류 {KEY 대문자: PartCode.category} ('품목 없음' 줄을 추가할 때 분류를 미리 채움, 2026-12-15)
        self.cats = {}

    @classmethod
    def from_db(cls):
        from catalog.models import CpuSpec, PartCode
        codes = list(PartCode.objects.exclude(key=''))
        return cls({c.name: (c.clock, c.cores) for c in CpuSpec.objects.all()},
                   {p.key: p.cis_code for p in codes if not p.vendor and not p.usage},
                   {(p.key, p.vendor): p.cis_code for p in codes if p.vendor and not p.usage}, spec_scores='db',
                   usage_codes={(p.key, p.vendor, p.usage): p.cis_code for p in codes if p.usage},
                   disk_parts=[{'id': p.id, 'name': p.name, 'key': p.key, 'vendor': p.vendor, 'usage': p.usage,
                                'cis_code': p.cis_code, 'verify': p.verify} for p in codes if p.category == 'disk'])

    def cpu_score(self, name, chips):
        """CPU 성능 점수 (SPEC CPU2017, catalog.spec_score). 조회 수단이 없으면 None,
        결과 파일이 아직 없으면 {'score': None, 'no_data': True}"""
        if self._spec_scores == 'db':
            from catalog import spec_score
            self._spec_scores = spec_score.table() or False
        if self._spec_scores is None:
            return None
        if self._spec_scores is False:
            return {'score': None, 'no_data': True}
        if not text(name):
            return None
        return self._spec_scores.score(name, chips)

    @staticmethod
    def model_no(txt):
        m = re.search(r'\d{4}[A-Z]*', (txt or '').upper())
        return m.group(0) if m else ''

    def cpu(self, name):
        name = (name or '').strip()
        if not name:
            return None
        return self.by_upper.get(name.upper()) or self.by_model.get(self.model_no(name))

    def code(self, key, name='', vendor='', cat='', usage=''):
        """CIS 코드. 이름이 없으면 '확인필요', 이름은 있는데 코드가 비어 있으면 빈칸 (엑셀 수식과 같은 결과)
        name: 화면에 보여 줄 품목 이름 (없는 품목을 CIS 코드 관리에서 바로 추가할 때 씀)
        vendor: 서버·스토리지 제조사. 같은 벤더 줄이 있으면 그 코드, 없으면 공통 줄
        usage: 'server'·'storage'. 용도를 정한 줄이 있으면 먼저 (벤더+용도 → 벤더 → 용도 → 공통 순)
        cat: 이 품목의 분류 (server·cpu·memory·disk·gpu·warranty·storage·etc·software·mirero). 심의 줄 종류로 정함"""
        K, V = key.upper(), norm_vendor(vendor)
        if cat and K != 'CODE_':
            self.cats.setdefault(K, cat)
        found, value = True, None
        if V and usage and (K, V, usage) in self.usage_codes:
            value = self.usage_codes[(K, V, usage)]
        elif V and (K, V) in self.vendor_codes:
            value = self.vendor_codes[(K, V)]
        elif usage and (K, '', usage) in self.usage_codes:
            value = self.usage_codes[(K, '', usage)]
        else:
            found, value = False, self.codes.get(K)
        if K != 'CODE_':
            self.seen.setdefault((K, V, usage), (text(name) or key[5:].replace('_', ' '), key, value, text(vendor)))
        if found:
            return value
        by_vendor = V if cat in ('disk', 'memory') else ''
        if K in self.codes:
            # 공통 줄은 비어 있고 다른 벤더 줄만 있으면, 이 벤더 줄이 없는 것으로 알린다
            if by_vendor and not text(self.codes[K]) and K in self._vendor_keys:
                self.missing.setdefault((K, V), (text(name) or key[5:].replace('_', ' '), key, text(vendor)))
            return self.codes[K]
        if K != 'CODE_':
            self.missing.setdefault((K, by_vendor), (text(name) or key[5:].replace('_', ' '), key, text(vendor)))
        return '확인필요'

    def _has(self, key, vendor, usage):
        K, V = key.upper(), norm_vendor(vendor)
        return ((K, V, usage) in self.usage_codes or (K, V) in self.vendor_codes
                or (K, '', usage) in self.usage_codes or K in self.codes)

    def disk(self, dtype, size, unit, vendor, usage):
        """디스크 한 줄의 CIS → {'code', 'state', 'cands'} (2026-12-22)
        state: 'ok' 확정 / 'suspect' 오류 의심 / '' 확인 안 된 코드 / None 코드 없음
        cands: 코드를 못 찾았을 때 용량이 같은 다른 품목 (자동으로 쓰지 않고 사람이 고름)"""
        if not dtype:
            return {'code': '', 'state': None, 'cands': []}
        key, name = _disk_key(dtype, size), _disk_name(dtype, size)
        if disk_types.legacy_hdd(dtype) and not self._has(key, vendor, usage):
            # 예전 심의의 'SATA 4': 품목 이름을 'HDD 4'로 바꾼 뒤에도 코드가 나오게
            alt = _disk_key('HDD', size)
            if self._has(alt, vendor, usage):
                key, name = alt, _disk_name('HDD', size)
        code = self.code(key, name, vendor, 'disk', usage)
        V, K = norm_vendor(vendor), key.upper()
        fits = [p for p in self.disk_parts if norm_vendor(p['vendor']) in ('', V) and p['usage'] in ('', usage)]
        if code and code != '확인필요':
            rows = sorted((p for p in fits if p['key'].upper() == K), key=lambda p: (not p['vendor'], not p['usage']))
            return {'code': code, 'state': rows[0]['verify'] if rows else '', 'cands': []}
        gb = disk_types.size_gb(text(size), unit)
        cands = []
        for p in fits:
            ts = disk_types.part_type_size(p['name'])
            if gb and ts and ts[1] == gb and p['key'].upper() != K:
                cands.append({k: p[k] for k in ('id', 'name', 'vendor', 'usage', 'cis_code')})
        return {'code': code, 'state': None, 'cands': cands}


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
        for k, name, use in (('1G', '1G L2 스위치', '1G Private용 스위치'),
                             ('25G', '25G L3 스위치' if 'L3' in kind.upper() else '25G L2 스위치', '25G Private용 스위치'),
                             ('10G', '10G L2 스위치', '10G Private용 스위치')):
            if k in kind.upper():
                return name, use
        return '_', '_'
    return '', ''


def _mem_gb(spec):
    spec = clean_num(spec) if isinstance(spec, (int, float)) and not isinstance(spec, bool) else spec   # 2024 양식은 숫자(32)로 옴
    m = re.search(r'(\d+)\s*(?:GB)?\s*$', str(spec or ''), re.I)
    return float(m.group(1)) if m else None


def _mul(a, b):
    a, b = num(a), num(b)
    return clean_num(a * b) if a is not None and b is not None else None


# 서버 부품: 디스크·HBA·NIC·GPU는 줄마다 필요한 만큼 넣는다 (예전 Disk1·Disk2 고정 칸 형식도 읽음)
PART_FIELDS = {'disks': ('type', 'size', 'unit', 'qty'), 'hbas': ('model', 'qty'), 'nics': ('model', 'qty'),
               'gpus': ('model', 'qty')}
_OLD_PART = {'hbas': 'hba', 'nics': 'nic', 'gpus': 'gpu'}
SERVER_KEYS = ('os', 'cpu', 'cpu_qty', 'mem', 'mem_qty', 'vm_win', 'vm_linux', 'vm_free', 'core', 'mem_add')   # mem_add: 기존 서버 메모리 증설 개수
# vm_linux = RHEL(유상, RHEL 라이선스 계산), vm_free = 무상 Linux(Ubuntu·CentOS·Rocky 등, 대수만 · 라이선스 없음, 2026-12-14)
FREE_LINUX = re.compile(r'^(UBUNTU|CENTOS|ROCKY|ALMA|DEBIAN|FEDORA|ORACLELINUX|OEL)', re.I)


def is_free_linux(os_name):
    """무상 Linux OS 이름인지 (Ubuntu 22.04, CentOS 7, Rocky 9 …). RHEL·Red Hat은 유상"""
    return bool(FREE_LINUX.match(re.sub(r'[\s_-]', '', text(os_name))))
MAX_PARTS = 20


def _filled(part):
    return any(text(v) for v in part.values())


def server_parts(d):
    """서버 사양(JSON)에서 부품 목록 {'disks': [...], 'hbas': [...], 'nics': [...], 'gpus': [...]}"""
    d = d or {}
    out = {}
    for key, fields in PART_FIELDS.items():
        if isinstance(d.get(key), list):
            # add: 기존 서버에 이번에 더하는 부품 (증설, 2026-12-09)
            parts = [{**{f: p.get(f, '') for f in fields}, **({'add': True} if p.get('add') is True else {})}
                     for p in d[key] if isinstance(p, dict)]
        elif key == 'disks':
            parts = [{'type': d.get(f'disk{n}_type') or '', 'size': d.get(f'disk{n}', ''),
                      'unit': d.get(f'disk{n}_unit') or '', 'qty': d.get(f'disk{n}_qty', '')} for n in (1, 2)]
        else:
            old = _OLD_PART[key]
            parts = [{'model': d.get(old) or '', 'qty': d.get(f'{old}_qty', '')}]
        out[key] = [p for p in parts if _filled({k: v for k, v in p.items() if k not in ('unit', 'add')})][:MAX_PARTS]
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
    """SW 수량 산정 빈 칸의 자동 값 {vm_win, vm_linux, vm_free, core} (없으면 None)"""
    d = item.get('data') or {}
    os_up = text(d.get('os')).upper().replace(' ', '')
    bare = bool(os_up) and 'VSPHERE' not in os_up
    units = num(item.get('qty')) or 1
    cpu_qty, per_cpu = num(d.get('cpu_qty')), num(cores)
    return {
        'vm_win': clean_num(units) if bare and os_up.startswith('WINDOWS') else None,
        'vm_linux': clean_num(units) if bare and os_up.startswith(('RHEL', 'REDHAT')) else None,
        'vm_free': clean_num(units) if bare and is_free_linux(os_up) else None,   # 베어메탈 Ubuntu·CentOS 등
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
    free = num(d.get('vm_free'))
    # 비어 있는 Windows·Linux·Core 칸은 서버 OS·CPU로 채운다 (입력하면 입력값이 우선, 0도 입력값)
    #   베어메탈 Windows 서버 → Windows = 대수, 베어메탈 RHEL 서버 → Linux = 대수, Core = CPU 코어 × CPU 수
    #   VM 호스트(vSphere)는 VM 수를 알 수 없어 채우지 않는다
    auto = sw_auto(item, cores)
    win = auto['vm_win'] if win is None else win
    linux = auto['vm_linux'] if linux is None else linux
    free = auto['vm_free'] if free is None else free
    core = auto['core'] if core is None else core
    # SW-수량산정 시트 J~T열 수식
    sw = {}
    base_w = (roundup(win / 2) if is_vm else win) if win is not None else None
    sw['win_vl'] = 0 if win is None else base_w * (max(16, core or 0) / 2)
    sw['win_dsp'] = 0 if win is None else roundup(base_w * max(16, core or 0) / 16)
    sw['rhel'] = 0 if not linux else (roundup(linux / 2) if is_vm else roundup(cpu_qty / 2))   # 0 = RHEL 없음 (베어메탈 0이 CPU 수로 잡히던 것, 2026-12-14)
    sw['vsphere'] = cpu_qty if is_vm else 0
    manual = d.get('sw') or {}
    for p in SW_PRODUCTS:
        if p['rule'] == 'manual':
            sw[p['key']] = num(manual.get(p['key'])) or 0
    guest = clean_num((win or 0) + (linux or 0) + (free or 0)) if is_vm and (win or linux or free) else None   # 무상 Linux VM도 VM
    return {
        'usage': 'Hypervisor' if is_vm else 'BareMetal',
        'vm': is_vm,
        'clock': text(clock) or '-', 'cores': text(cores) or '-',
        'mem_total': clean_num(mem_gb * num(d.get('mem_qty'))) if mem_gb is not None and num(d.get('mem_qty')) is not None else None,
        'disks': [{'total': _mul(p.get('size'), p.get('qty')),
                   **master.disk(p.get('type'), p.get('size'), p.get('unit'), maker, 'server')}
                  for p in parts['disks']],
        'gpus': [{'code': master.code(_code_key(text(p.get('model')), ' .-'), text(p.get('model')), maker, 'gpu') if text(p.get('model')) else ''}
                 for p in parts['gpus']],
        'guest': guest,
        'sw': {k: clean_num(v) for k, v in sw.items()},
        'sw_auto': auto,                    # 빈 칸에 쓴 자동 값 (화면 회색 글자·엑셀 SW-수량산정)
        'sw_used': {'vm_win': clean_num(win), 'vm_linux': clean_num(linux), 'vm_free': clean_num(free), 'core': clean_num(core)},
        'codes': {
            'svr': master.code(_code_key((item.get('model') or '').strip(), ' .-('), (item.get('model') or '').strip(), maker, 'server') if item.get('model') else '',
            'cpu': master.code(_code_key(d.get('cpu') or '', ' .-'), d.get('cpu'), maker, 'cpu') if d.get('cpu') else '',
            'ram': master.code(_code_key(d.get('mem') or '', ' .-'), d.get('mem'), maker, 'memory') if d.get('mem') else '',
            'war': master.code(f"code_{item.get('maker')}서버_WAR", f"{item.get('maker')}서버 WAR", cat='warranty') if item.get('maker') else '',
        },
    }


def _disk_key(dtype, size):
    s = f"{dtype}_{text(size).upper().replace('GB', '').replace('TB', '')}"
    return _code_key(s, ' .')


def _disk_name(dtype, size):
    return f"{text(dtype)} {text(size).upper().replace('GB', '').replace('TB', '')}".strip()


def server_grow(item):
    """기존 서버의 증설 부품 {'mem': 증설 메모리 개수, 'disks': [...], 'hbas': [...], 'nics': [...], 'gpus': [...]}.
    신규 서버나 증설이 없으면 None"""
    if origin_of(item) != 'existing':
        return None
    d = item.get('data') or {}
    parts = server_parts(d)
    out = {k: [p for p in v if p.get('add')] for k, v in parts.items()}
    out['mem'] = clean_num(num(d.get('mem_add'))) if num(d.get('mem_add')) else None
    return out if out['mem'] or any(out[k] for k in PART_FIELDS) else None


def is_dae(dk):
    """스토리지 줄 안의 DAE(디스크 선반) 줄"""
    return isinstance(dk, dict) and dk.get('dae') is True


def disk_add(item, dk):
    """기존 스토리지에 이번에 더하는 디스크인지 (용량 증설). 신규 스토리지는 모두 구매라 증설 표시 없음"""
    return origin_of(item) == 'existing' and isinstance(dk, dict) and dk.get('add') is True


def usable_input(dk):
    """디스크 줄에 직접 넣은 usable (디스크 크기 단위로 바꾼 값). 없으면 None (2026-12-11)"""
    v = num(dk.get('usable_in'))
    if v is None:
        return None
    u, du = text(dk.get('usable_unit')).upper() or 'TB', text(dk.get('unit')).upper() or 'TB'
    return v * {('TB', 'GB'): 1000, ('GB', 'TB'): 0.001}.get((u, du), 1)


def disk_groups(disks):
    """같은 종류·크기·단위 디스크 줄 묶음 [[줄 번호…]] (DAE 제외, 기존 + 증설 SSD 800GB 등). 순서는 처음 나온 순"""
    groups = []
    for i, dk in enumerate(disks):
        if is_dae(dk):
            continue
        k = (text(dk.get('type')).upper(), num(dk.get('size')), text(dk.get('unit')).upper())
        g = next((g for g in groups if g[0] == k and k[0]), None)
        if g is None:
            groups.append((k, [i]))
        else:
            g[1].append(i)
    return [ix for _, ix in groups]


def storage_calc(item, master):
    """디스크 줄 계산. usable을 직접 넣었으면(같은 종류·크기 묶음의 합) 가용율 = usable ÷ Total(크기 × 개수 합)로 거꾸로 계산
    (RAID 방식이 스토리지마다 달라 계산식에 RAID를 넣지 않음, 2026-12-11).
    예전처럼 가용율만 넣은 줄은 usable = 크기 × (개수 - 2) × 가용율 그대로. 묶음의 usable·가용율은 첫 줄에 (group: 묶음 줄 번호)"""
    maker = text(item.get('maker'))
    raw = (item.get('data') or {}).get('disks') or []
    disks = []
    for dk in raw:
        size, count, ratio = num(dk.get('size')), num(dk.get('count')), num(dk.get('ratio'))
        if is_dae(dk):   # DAE(디스크 선반): 용량 없음
            disks.append({'total': None, 'usable': None, 'code': '', 'add': disk_add(item, dk), 'dae': True})
            continue
        disks.append({
            'total': clean_num(size * count) if size is not None and count is not None else None,
            'usable': clean_num(size * (count - 2) * ratio) if None not in (size, count, ratio) else None,
            'ratio': ratio,
            **master.disk(dk.get('type'), dk.get('size'), dk.get('unit'), maker, 'storage'),
            'add': disk_add(item, dk),
        })
    for ix in disk_groups(raw):
        ins = [usable_input(raw[i]) for i in ix]
        for i in ix:
            disks[i]['group'] = ix
        if all(v is None for v in ins):
            continue
        size = num(raw[ix[0]].get('size'))
        n = sum(num(raw[i].get('count')) or 0 for i in ix)
        u = sum(v for v in ins if v is not None)
        r = round(u / (size * n), 4) if size and n else None
        for i in ix:
            disks[i].update(usable=None, ratio=r, usable_in=True)
        disks[ix[0]]['usable'] = clean_num(round(u, 3))
    model = (item.get('model') or '').strip()
    return {'disks': disks, 'codes': {
        'war': master.code(_code_key(f'{model}_WAR', ' .-('), f'{model} WAR', cat='warranty') if model else '',
        'sto': master.code(_code_key(model, ' .-('), model, cat='storage') if model else '',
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


def rhel_edition(items):
    """License 줄에서 고른 RHEL 에디션 (예: Premium). 없으면 ''"""
    for it in items:
        if it['block'] != 'license':
            continue
        d = it.get('data') or {}
        b = basis_of(it)
        if (b or basis_for(it.get('model'), d.get('edition'))) == 'rhel' and text(d.get('edition')):
            return text(d.get('edition'))
    return ''


def sw_names(items):
    """SW-수량산정 머리글 제품명. Windows는 License 줄 버전으로 (예: Microsoft Windows Server 2022 VL),
    RHEL은 License 줄 에디션으로 (예: Red Hat Enterprise Linux Premium 5Yr, 2026-12-16)"""
    names = {p['key']: p['name'] for p in SW_PRODUCTS}
    for k, v in win_choice(items).items():
        if v:
            names[k] = f'Microsoft Windows Server {v} {WIN_SUFFIX[k]}'
    ed = rhel_edition(items)
    if ed:
        names['rhel'] = f'Red Hat Enterprise Linux {ed} 5Yr'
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
                c['codes'] = {'etc': master.code(_code_key((it.get('model') or '').strip(), ' .-('), (it.get('model') or '').strip(), cat='etc')}
        c['origin'] = origin_of(it)
        if it['block'] == 'storage' and any(d.get('add') for d in c.get('disks') or []):
            c['origin'] = 'mixed'   # 기존 스토리지 + 디스크·DAE 증설 = 변경(증설)
        if it['block'] == 'server' and server_grow(it):
            c['origin'] = 'mixed'   # 기존 서버 + 메모리·디스크·NIC·HBA·GPU 증설 = 변경(증설)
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
        # '기존' 줄 + 수량 기준인데 이 심의에 기존 서버 몫(sw_existing)이 없으면 입력 수량을 보유로 쓴다 (2026-12-16 강재규)
        #   그대로 두면 보유 0 · 전부 구매가 되고, 같은 제품의 '자동' 줄과 구매가 두 번 잡혔음
        held_input = pick == 'existing' and basis in SW_BY_KEY \
            and not (sw_existing.get(basis) or 0) and num(it.get('qty')) is not None
        if held_input:
            basis = ''
        # 자사 SW(제조사 미래로시스템)는 수량을 비워 둘 수 있음: 줄은 PPT·엑셀 표에 그대로 넣고 수량 칸만 빈칸
        #   (심의 문서를 만든 뒤 영업에서 수량을 적음, 2026-12-09)
        own_blank = basis not in SW_BY_KEY and num(it.get('qty')) is None and is_own_sw(it)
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
        c['basis_held_input'] = held_input   # '기존' 줄: 기존 서버 몫이 없어 입력 수량을 보유로 씀
        c['basis_ignored'] = bool(text(d.get('basis'))) and not basis_of(it)   # 제품에 맞지 않는 기준이라 무시함
        c['basis_used'] = basis              # 실제로 쓴 수량 기준 ('' = 입력 수량)
        c['qty'] = clean_num(total - held) if (basis in SW_BY_KEY or num(it.get('qty')) is not None or add) else None
        c['qty_blank_ok'] = own_blank         # 자사SW 빈 수량: 표에는 넣고 수량 칸만 빈칸
        c['qty_missing'] = not total and not held and not own_blank   # 수량이 없어 PPT·엑셀 표에서 빠지는 줄 (화면 경고)
        c['qty_existing'] = clean_num(held)
        c['pick'] = pick
        c['origin'] = ('mixed' if c['qty'] else 'existing') if c['qty_existing'] else \
            ('existing' if pick == 'existing' and not c['qty'] else 'new')
        c['license'] = 'subscription' if '구독' in (it.get('model') or '') else 'Perpetual'
        # 라이선스 단위: 쓴 수량 기준, 없으면(직접 입력) 제품·에디션의 기본 기준 단위 (RoseHA '이중화 구성 당 1 Copy', 2026-12-11)
        ukey = basis if basis in SW_BY_KEY else (basis_of(it) or basis_for(it.get('model'), d.get('edition')))
        c['unit'] = SW_BY_KEY[ukey]['unit'] if ukey in SW_BY_KEY else ''
        sw_name = ' '.join(x for x in (text(it.get('model')), text(d.get('version')), text(d.get('edition'))) if x)
        sw_cat = 'mirero' if is_mirero(it.get('maker')) else 'software'   # 제조사 미래로시스템 → 분류 '미래로'
        c['codes'] = {'sw': master.code(_code_key(sw_name, ' .-()'), sw_name, cat=sw_cat) if sw_name else ''}
    return {'rows': rows, 'sw_total': sw_total, 'sw_existing': sw_existing,
            'license_needs': license_needs(items, sw_total)}


def _sw_base(s):
    """제품 이름 앞 글자 ('DAMS27' · 'DAMS 3.0' → 'DAMS')"""
    m = re.match(r'\s*([A-Za-z][A-Za-z+&]*)', text(s))
    return m.group(1).upper() if m else ''


def purchase_kind(items, case_title=''):
    """구매 구분 문구: HW 신규만 = HW 신규 납품, 기존+신규 HW = HW 증설, HW 없이 S/W = S/W 신규 도입, 구매 없음 = 변경 사항 없음
    (2026-12-17 강재규) HW 없이 S/W인데 업무명이 '제품명+버전'(DAMS27)이고 그 제품 License(DAMS 3.0)가 있으면 = S/W 업그레이드.
    기본값일 뿐이고 심의건 '추진 구분'에서 고칠 수 있음"""
    hw = [it for it in items if it.get('block') in HW_BLOCKS]
    hw_new = any(origin_of(it) != 'existing' for it in hw)
    hw_old = any(origin_of(it) == 'existing' for it in hw)
    if hw_new:
        return 'HW 증설' if hw_old else 'HW 신규 납품'
    rows = compute(items)['rows'] if items else []
    sw_new = any(it.get('block') == 'license' and (c.get('qty') or c.get('qty_blank_ok')) for it, c in zip(items, rows))
    if not sw_new:
        return '변경 사항 없음'
    base = _sw_base(case_title)
    has_ver = bool(re.match(r'\s*[A-Za-z][A-Za-z+&]*\s*[-_ ]?\s*\d', text(case_title)))
    lic = [it for it in items if it.get('block') == 'license']
    same = [it for it in lic if base and _sw_base(it.get('model') or it.get('name')) == base]
    old = {_sw_base(it.get('model') or it.get('name')) for it in lic if origin_of(it) == 'existing'} - {''}
    new = {_sw_base(it.get('model') or it.get('name')) for it in lic if origin_of(it) != 'existing'} - {''}
    if (has_ver and same) or (old & new):
        return 'S/W 업그레이드'
    return 'S/W 신규 도입'


def is_own_sw(item):
    """자사 SW 줄: 유형 SW(예전 자사SW) + 제조사 미래로시스템 (2026-12-15)"""
    kind = text(item.get('kind')).replace(' ', '').upper()
    return kind == OLD_OWN_SW_KIND.upper() or (kind == SW_KIND and is_mirero(item.get('maker')))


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
# 채택 견적 금액 (2026-12-11 견적 비교). 값 = 그 줄 전체 금액(원). 엔진 build_비용이 머리글 '견적금액'으로 찾아 단가·금액을 채움
PRICE_COLS = {'svr': ('AU', 'Server 견적금액'), 'cpu': ('AV', 'CPU 견적금액'), 'ram': ('AW', 'RAM 견적금액'),
              'disk1': ('AX', 'DISK1 견적금액'), 'disk2': ('AY', 'DISK2 견적금액'), 'gpu': ('AZ', 'GPU 견적금액'),
              'war': ('BA', '워런티 견적금액'), 'sto': ('BB', 'STORAGE 견적금액'), 'etc': ('BC', 'ETC 견적금액'),
              'sw': ('BD', 'SW 견적금액')}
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
    # 서식 번호를 기억해 다시 씀 (xlstyle, 결과 같음 — 2026-12-21 최적화)
    font, align = FONT_BOLD if bold else FONT, CENTER_WRAP if wrap else CENTER
    for c in range(1, last_col + 1):
        set_style(ws.cell(r, c), border=BORDER, alignment=align, font=font, fill=fill or None)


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


def _red_font(cell):
    """증설·변경(증설) 글자 빨강 (글꼴 다른 속성은 그대로)"""
    f = cell.font
    cell.font = Font(name=f.name, size=f.sz, bold=f.b, italic=f.i, underline=f.u, color=RED_FONT_COLOR)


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


def build_workbook(case_title, items, master=None, cpus=None, dist=False, projects=None, rack_data=None, product='', line='',
                   res_data=None, sw_data=None, hw_data=None, prices=None, dbms_data=None, purpose=''):
    """화면 입력값 → 엑셀(openpyxl Workbook). 수식 대신 계산값을 넣는다

    prices: 채택 견적 금액 {구매 사양 줄 id: {'svr','cpu','ram','disks','gpu','war','sto','sto_disks','etc','sw'}}
            (quote_service.cost_prices). 있으면 '견적금액' 열(PRICE_COLS)을 만들어 PPT 비용 표 단가·금액이 채워진다

    기존 장비 줄은 연한 회색 바탕(License도 모두 보유면 회색). dist=True(배포용)이면 License 수량 칸에
    합계(보유+구매)를 적고, 기존+신규 섞인 줄은 비고에 '기존 n개 + 신규 n개'와 수량 칸 빨간 글씨.
    dist 엑셀은 PPT 엔진 입력으로 쓰지 않는다.

    rack_data: 랙 실장도 편집값(ReviewDiagram.data). None이 아니면 '랙 실장' 시트를 만든다 (2026-12-08)
    res_data: '리소스 산정' 탭 값(노란 칸·VM 이름), sw_data·hw_data: SW·HW 아키텍처 편집값. None이 아니면 'SW 구성'·'HW 구성' 시트를 만든다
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
        u = (it.get('data') or {}).get('ppt_use')
        if not u and it.get('block') == 'etc' and 'RACK' in text(it.get('kind')).upper():
            return f"{proj(it) or case_title or ''} 서버 랙".strip()   # Rack 용도는 고정 '업무명 서버 랙' (2026-12-17 강재규)
        return u or (proj(it) or None)

    wb = openpyxl.Workbook()
    wb.properties.title = case_title or None
    wb.properties.subject = product or None   # 과제 상세 소제목 '▣ 제품 – 업무명' (엔진 retitle_head)
    # 과제 상세 '추진 배경' 문구용: 라인·구매 구분 (엔진 fill_summary, 2026-12-09)
    wb.properties.category = line or None
    wb.properties.description = text(purpose) or purchase_kind(items, case_title)   # 심의건 '추진 구분'을 고쳤으면 그 글   # 서버 줄이 없는 심의건(S/W만 구매)도 엔진이 업무명을 알 수 있게 (2026-12-09)
    ws = wb.active
    ws.title = SRC_SHEET
    last_col = column_index_from_string(PROJECT_COL if projects else PPT_USE_COL)
    has_add = any((it.get('block') == 'storage' and any(disk_add(it, d) for d in (it.get('data') or {}).get('disks') or []))
                  or (it.get('block') == 'server' and server_grow(it)) for it in items)
    if has_add:   # 증설 디스크 칸 (과제 칸 뒤)
        last_col = column_index_from_string(DISK_ADD_COL)

    def mark(it, r1, r2):
        """과제가 여럿이면 줄(r1~r2행)의 '과제' 칸에 과제명"""
        if projects:
            for rr in range(r1, r2 + 1):
                ws[f'{PROJECT_COL}{rr}'] = proj(it)

    prices = prices or {}
    header = SPEC_HEADER + ([(PROJECT_COL, PROJECT_HEADER, '')] if projects else []) + \
        ([(DISK_ADD_COL, DISK_ADD_HEADER, '')] if has_add else []) + \
        ([(col, h, '') for col, h in PRICE_COLS.values()] if prices else [])
    if prices:
        last_col = column_index_from_string(PRICE_COLS['sw'][0])

    def put_price(it, rr, key, value):
        if prices and it.get('id') in prices and value is not None:
            _put(ws, f'{PRICE_COLS[key][0]}{rr}', value)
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
        if has_add and block == 'storage':
            ws[f'{DISK_ADD_COL}{r}'] = DISK_ADD_HEADER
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
        if dist and c['mem_total'] is not None:   # 배포용: 메모리 Total = 모듈 GB × 수량 (2026-12-11)
            ws[f'N{r}'] = f"={clean_num(_mem_gb(d.get('mem')))}*P{r}"
        pr = prices.get(it.get('id')) or {}
        for key, k2 in (('svr', 'svr'), ('cpu', 'cpu'), ('ram', 'ram'), ('gpu', 'gpu'), ('war', 'war')):
            put_price(it, r, key, pr.get(k2))
        # 부품이 칸(Disk 2개, HBA·NIC·GPU 1개)보다 많으면 아래 행(유형 칸 비움)에 이어서 적는다
        #   PPT 엔진은 유형이 빈 아래 행을 같은 서버의 추가 부품으로 읽는다
        #   기존 서버 증설(2026-12-09): 보유 부품 뒤에 증설 부품만 따로 행을 두고 '증설' 칸 표시·빨간 글씨 (메모리는 첫 증설 행 O·P)
        grow = server_grow(it) if c['origin'] == 'mixed' else None
        idx = {k: [i for i, p in enumerate(parts[k]) if not (grow and p.get('add'))] for k in PART_FIELDS}
        add_idx = {k: [i for i, p in enumerate(parts[k]) if grow and p.get('add')] for k in PART_FIELDS}

        def write_parts(r0, sel, n):
            for j in range(n):
                rr = r0 + j
                for slot, (tot, typ, size, qty, code) in enumerate((('Q', 'R', 'S', 'T', 'AI'), ('U', 'V', 'W', 'X', 'AJ'))):
                    k = 2 * j + slot
                    if k >= len(sel['disks']):
                        continue
                    i = sel['disks'][k]
                    p, pc = parts['disks'][i], c['disks'][i]
                    unit = p.get('unit') or ''
                    _put(ws, f'{tot}{rr}', pc['total'], unit)
                    _put(ws, f'{typ}{rr}', p.get('type'))
                    _put(ws, f'{size}{rr}', clean_num(num(p.get('size'))), unit)
                    _put(ws, f'{qty}{rr}', clean_num(num(p.get('qty'))))
                    if dist and pc['total'] is not None:   # 배포용: Total = 크기 × 수량 (2026-12-11)
                        ws[f'{tot}{rr}'] = f'={size}{rr}*{qty}{rr}'
                    _put(ws, f'{code}{rr}', pc['code'])
                    if sel is idx and i < len(pr.get('disks') or []):
                        put_price(it, rr, 'disk1' if slot == 0 else 'disk2', pr['disks'][i])
                for key, col, qcol in (('hbas', 'Y', 'Z'), ('nics', 'AA', 'AB'), ('gpus', 'AC', 'AD')):
                    if j < len(sel[key]):
                        i = sel[key][j]
                        _put(ws, f'{col}{rr}', text(parts[key][i].get('model')) or None)
                        _put(ws, f'{qcol}{rr}', clean_num(num(parts[key][i].get('qty'))))
                        if key == 'gpus':
                            _put(ws, f'AK{rr}', c['gpus'][i]['code'])
                _style_row(ws, rr, last_col)

        n_old = max(1, math.ceil(len(idx['disks']) / 2), len(idx['hbas']), len(idx['nics']), len(idx['gpus']))
        write_parts(r, idx, n_old)
        n_add = 0
        if grow:
            n_add = max(1 if grow['mem'] else 0, math.ceil(len(add_idx['disks']) / 2), len(add_idx['hbas']),
                        len(add_idx['nics']), len(add_idx['gpus']))
            n_add = max(n_add, 1)
            write_parts(r + n_old, add_idx, n_add)
            if grow['mem']:
                ra = r + n_old
                _put(ws, f'O{ra}', d.get('mem'))
                _put(ws, f'P{ra}', grow['mem'])
                _put(ws, f'AH{ra}', c['codes']['ram'])
                gb = _mem_gb(d.get('mem'))
                _put(ws, f'N{ra}', clean_num(gb * grow['mem']) if gb is not None else None, 'GB')
                if dist and gb is not None:
                    ws[f'N{ra}'] = f'={clean_num(gb)}*P{ra}'
        n_rows = n_old + n_add
        if c['origin'] in ('existing', 'mixed'):
            _gray(ws, r, r + n_rows - 1, 2, last_col)
        for j in range(n_old, n_rows):   # 증설 부품 행: '증설' 표시·비고·빨간 글씨
            rr = r + j
            ws[f'{DISK_ADD_COL}{rr}'] = DISK_ADD_HEADER
            _put(ws, f'AE{rr}', '증설 부품')
            for col in ['N', 'O', 'P', 'Q', 'R', 'S', 'T', 'U', 'V', 'W', 'X', 'Y', 'Z', 'AA', 'AB', 'AC', 'AD', 'AE', DISK_ADD_COL]:
                _red_font(ws[f'{col}{rr}'])
        if grow:
            _red_font(ws[f'{ORIGIN_COL}{r}'])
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
    if dist and servers:
        ws[f'G{r}'] = f'=SUM(G3:G{r - 1})'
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
            # 같은 종류·크기 디스크(기존 + 증설)는 붙여 적고 가용율·usable 칸을 합침 (2026-12-11). DAE 줄은 뒤에
            groups = disk_groups(disks)
            order = [i for g in groups for i in g] + [i for i, dk in enumerate(disks) if is_dae(dk)]
            order += [i for i in range(len(disks)) if i not in order]
            row_of = {}
            for n_, i in enumerate(order):
                dk = disks[i]
                dc = c['disks'][i] if i < len(c['disks']) else {}
                row_of[i] = r
                if n_ == 0:
                    for col, v in {'B': '스토리지', 'C': it.get('name'), 'D': it.get('usage'), 'E': it.get('maker'),
                                   'F': it.get('model'), 'G': clean_num(num(it.get('qty'))), 'AE': it.get('note'),
                                   ORIGIN_COL: ORIGIN_LABEL[c['origin']],
                                   PPT_USE_COL: use_of(it)}.items():
                        _put(ws, f'{col}{r}', v)
                for col, v in {'H': 'DAE' if is_dae(dk) else dk.get('type'), 'K': clean_num(num(dk.get('count'))),
                               'AI': dc.get('code'), 'AL': c['codes']['war'], 'AM': c['codes']['sto']}.items():
                    _put(ws, f'{col}{r}', v)
                pr = prices.get(it.get('id')) or {}
                if n_ == 0:   # 장비 본체·워런티 금액은 스토리지 첫 행 (디스크 줄 순서를 바꿔도)
                    put_price(it, r, 'sto', pr.get('sto'))
                    put_price(it, r, 'war', pr.get('war'))
                if i < len(pr.get('sto_disks') or []):
                    put_price(it, r, 'disk1', pr['sto_disks'][i])
                if is_dae(dk):   # DAE 줄: J칸 = DAE 모델, 용량 칸 없음
                    _put(ws, f'J{r}', text(dk.get('type')) or 'DAE')
                    _style_row(ws, r, last_col)
                    if dc.get('add'):
                        ws[f'{DISK_ADD_COL}{r}'] = DISK_ADD_HEADER
                        _put(ws, f'AE{r}', '증설 DAE')
                    r += 1
                    continue
                unit = dk.get('unit') or ''
                _put(ws, f'I{r}', dc.get('total'), unit, whole=True)
                _put(ws, f'J{r}', clean_num(num(dk.get('size'))), unit)
                if dist and dc.get('total') is not None:   # 배포용: 값을 구하는 수식 (심의위원 검토용, 2026-12-11)
                    ws[f'I{r}'] = f'=J{r}*K{r}'
                _style_row(ws, r, last_col)
                if dc.get('add'):
                    ws[f'{DISK_ADD_COL}{r}'] = DISK_ADD_HEADER
                    # 배포용 엑셀은 AF열부터 숨기므로 보이는 비고 칸에도 적음
                    note = ws[f'AE{r}'].value
                    _put(ws, f'AE{r}', f'증설 디스크 / {note}' if note else '증설 디스크')
                r += 1
            # 가용율(L)·usable(N): 묶음마다 첫 행에, 여러 행이면 칸을 합침
            #   usable 직접 입력: usable = 입력값, 가용율 = usable ÷ Total(크기 × 개수 합)
            #   가용율 입력: usable = 크기 × (개수 - 2) × 가용율
            for g in groups:
                r1, r2 = row_of[g[0]], row_of[g[-1]]
                dk0, dc0 = disks[g[0]], c['disks'][g[0]]
                unit = dk0.get('unit') or ''
                cnt = f'K{r1}' if r1 == r2 else f'SUM(K{r1}:K{r2})'
                if dc0.get('usable_in'):
                    u_unit = text(dk0.get('usable_unit')).upper() or 'TB'
                    u_val = sum(num(disks[i].get('usable_in')) or 0 for i in g)
                    _put(ws, f'N{r1}', clean_num(u_val), u_unit)
                    f = {('TB', 'GB'): '*1000', ('GB', 'TB'): '/1000'}.get((u_unit, unit.upper()), '')
                    ratio_f = f'=IFERROR(N{r1}{f}/SUM(I{r1}:I{r2}),"")'   # 가용율 = usable ÷ Total
                    ws[f'L{r1}'] = ratio_f if dist else dc0.get('ratio')
                else:
                    _put(ws, f'L{r1}', clean_num(num(dk0.get('ratio'))))
                    _put(ws, f'N{r1}', dc0.get('usable'), unit, whole=True)
                    if dist and dc0.get('usable') is not None:
                        ws[f'N{r1}'] = f'=J{r1}*({cnt}-2)*L{r1}'
                        ws[f'N{r1}'].number_format = unit_format(1, unit, True) if unit else ws[f'N{r1}'].number_format
                ws[f'L{r1}'].number_format = '0.0%'
                if r2 > r1:
                    ws.merge_cells(f'L{r1}:L{r2}')
                    ws.merge_cells(f'N{r1}:N{r2}')
            c_disk_row = row_of
            if c['origin'] in ('existing', 'mixed'):
                _gray(ws, first, r - 1, 2, last_col)
            if c['origin'] == 'mixed':   # 증설 디스크 줄은 빨간 글씨, 구분 칸도 빨강
                for i, dc in enumerate(c['disks']):
                    if dc.get('add'):
                        for col in ('H', 'I', 'J', 'K', 'AE', 'AI', DISK_ADD_COL) + (() if dc.get('group') and len(dc['group']) > 1 else ('L', 'N')):
                            _red_font(ws[f'{col}{c_disk_row.get(i, first + i)}'])
                _red_font(ws[f'{ORIGIN_COL}{first}'])
            mark(it, first, r - 1)
            if r - 1 > first:
                for col in list('BCDEFG') + [ORIGIN_COL, PPT_USE_COL] + ([PROJECT_COL] if projects else []):
                    ws.merge_cells(f'{col}{first}:{col}{r - 1}')
        block_label(start, r - 1, '스토리지')
        ws[f'B{r}'] = 'Storage 소계'
        ws.merge_cells(f'B{r}:F{r}')
        ws[f'G{r}'] = clean_num(sum(num(it.get('qty')) or 0 for it in storages))
        if dist:
            ws[f'G{r}'] = f'=SUM(G{start}:G{r - 1})'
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
                           'I': doc_spec(it.get('data')), 'AE': it.get('note'), 'AN': c['codes']['etc'],
                           ORIGIN_COL: ORIGIN_LABEL[c['origin']],
                           PPT_USE_COL: use_of(it)}.items():
                _put(ws, f'{col}{r}', v)
            put_price(it, r, 'etc', (prices.get(it.get('id')) or {}).get('etc'))
            _style_row(ws, r, last_col)
            if c['origin'] == 'existing':
                _gray(ws, r, r, 2, last_col)
            mark(it, r, r)
            r += 1
        block_label(start, r - 1, label)

    # License
    licenses = _sorted(items, 'license')
    lic_links = []   # (행, SW 수량 산정 제품 키): 배포용 엑셀에서 수량을 SW-수량산정 소계로 잇는 줄
    if licenses:
        sub_header('license')
        start = r
        for it in licenses:
            d, c = it.get('data') or {}, calc_of[id(it)]
            qty, note = c['qty'] if c['qty'] is not None else (None if c.get('qty_blank_ok') else 0), it.get('note')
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
            put_price(it, r, 'sw', (prices.get(it.get('id')) or {}).get('sw'))
            ws.merge_cells(f'L{r}:M{r}')
            _style_row(ws, r, last_col)
            if c.get('basis_used') in SW_BY_KEY and not c.get('add_from'):
                lic_links.append((r, c['basis_used']))
            if c['origin'] == 'existing':          # 모두 기존 보유: 연한 회색
                _gray(ws, r, r, 2, last_col)
            elif dist and held:                    # 기존+신규: 합계 칸만 흰 바탕 빨간 글씨
                ws[f'G{r}'].fill = WHITE_FILL
                ws[f'G{r}'].font = FONT_RED
            if c['origin'] == 'mixed':             # 변경(증설): 구매 수량·구분 빨간 글씨 (2026-12-09)
                _red_font(ws[f'G{r}'])
                _red_font(ws[f'{ORIGIN_COL}{r}'])
            mark(it, r, r)
            r += 1
        block_label(start, r - 1, 'License')

    _autofit(ws, header_rows, last_col)
    ws.freeze_panes = 'C3'
    ws.column_dimensions['AE'].width = max(ws.column_dimensions['AE'].width or 0, 36)   # 비고: 250px 이상 (2026-12-08)
    _hide_empty_groups(ws, header_rows)
    if dist:   # 배포용: 비고(AE) 오른쪽 칸(CIS 코드·기존/신규·보유 수량)부터 끝까지 숨김
        ws.column_dimensions.group(DIST_HIDE_FROM, 'XFD', hidden=True)

    sw_total_row = _sw_sheet(wb.create_sheet(SW_SHEET), case_title, sw_rows, calc['sw_total'], sw_names(items),
                             labels=[proj(it) or case_title for it, _ in sw_rows], dist=dist)
    # 배포용: License 수량 = SW-수량산정 소계 칸 참조 (수량 기준을 쓴 줄, 과제 하나일 때, 2026-12-11)
    for rr, key in (lic_links if dist and not projects and sw_rows else []):
        ws[f'G{rr}'] = f"='{SW_SHEET}'!{get_column_letter(SW_FIRST_COL - 1 + SW_KEYS.index(key))}{sw_total_row}"
    _resource_sheet(wb.create_sheet(RESOURCE_SHEET), case_title,
                    [(it, c, proj(it) or case_title) for it, c in sw_rows],
                    [(it, calc_of[id(it)], proj(it) or case_title) for it in storages], res_data, master)
    if rack_data is not None:   # 랙 실장도 (구성도 편집값, 2026-12-08). PPT 엔진이 이 시트로 랙 실장도 쪽을 그림
        from . import rack
        lay = rack.layout(items, rack_data, product)
        if lay['devices']:
            from . import resource
            names = resource.guest_names(items, res_data)
            units = {}
            for d in lay['devices']:
                units.setdefault(d['item_id'], []).append(d['key'])

            def vms_of(d):   # 줄의 VM 이름을 대수만큼 앞에서부터 나눔 (예: ANZ-A/S 2대 → 앞 절반 A, 뒤 절반 S)
                ns, ks = names.get(str(d['item_id']), []), units.get(d['item_id'], [])
                if not ns or d['key'] not in ks:
                    return []
                q, i = len(ks), ks.index(d['key'])
                start = sum(len(ns) // q + (1 if k < len(ns) % q else 0) for k in range(i))
                return ns[start:start + len(ns) // q + (1 if i < len(ns) % q else 0)]
            rack.write_sheet(wb.create_sheet(rack.SHEET), lay,
                             lambda d: (p_name.get(d.get('project')) or product) if d['kind'] in ('server', 'gpu') else '', vms_of)
    if hw_data is not None:   # HW 아키텍처 (구성도 편집값, 2026-12-08). 엔진 fill_hw_config가 이 시트로 HW 구성도 TO-BE 줄을 그림
        from . import hwarch
        lay = hwarch.layout(items, hw_data, res_data, master)
        # 장비가 없어도 시트를 만든다: 없으면 엔진이 예전 방식(템플릿 견본 라벨만 바꿈)으로 그려 견본 스토리지가 남았음 (2026-12-09)
        hwarch.write_sheet(wb.create_sheet(hwarch.SHEET), lay)
    if sw_data is not None:   # SW 아키텍처 (구성도 편집값, 2026-12-08). 엔진 fill_sw_config가 이 시트로 SW 구성도 쪽을 그림
        from . import swarch
        lay = swarch.layout(items, sw_data, res_data, case_title, product, projects)
        if lay['boxes']:   # 서버가 없어도 화면에서 직접 넣은 박스가 있으면 그림 (S/W만 구매, 2026-12-09)
            swarch.write_sheet(wb.create_sheet(swarch.SHEET), lay)
    if dbms_data is not None:   # DBMS 구성 쪽 (구성도 편집값, 2026-12-15). 엔진 fill_dbms가 이 시트로 그 쪽을 채움
        from . import dbms
        pl = dbms.pages(items, dbms_data, res_data, master, projects, case_title)
        if pl:
            dbms.write_sheet(wb.create_sheet(dbms.SHEET), pl)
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


# ── '리소스 산정' 시트 (2026-12-08) ─────────────────────────────────────────────
# 심의 매크로 엑셀 V2.1(Taylor DM·MDW·ADC·SSAT 배포본)과 같은 틀을 만들고, ITAM이 아는 값
# (신규 서버 호스트·사양, VM 수, 스토리지 디스크)만 채운다. 노란 칸은 사용자(기준서버·사용률·VM 이름·
# 디스크 경로)나 DBA(DB 용량)가 채운다. PPT 엔진(make_ppt.read_vms)은 이 시트의 D열(호스트)·
# E열(VM GUEST)·F열(장비 구분 VM)로 HW 구성도 VM을 그린다.
RESOURCE_SHEET = '리소스 산정'
INPUT_FILL = PatternFill('solid', fgColor='FFF2CC')   # 직접 입력 칸
TITLE_FONT = Font(name='맑은 고딕', size=10, bold=True)
GUIDE_FONT = Font(name='맑은 고딕', size=9, italic=True, color='808080')
VM_OS_GB = 200          # VM OS 용량 기본값 (보통 200GB 고정)
USAGE_LIMIT = 0.7       # 사용율 관리 기준 기본값 (매크로 엑셀과 같음)
FLASH_DISKS = ('NVME', 'SSD', 'FLASH', 'DFM')   # 압축률(Dedup)을 적는 디스크 종류

RES_HEAD = {
    4: {'B': '구분', 'C': '기준서버\nHOST', 'D': '신규/증설\nB.M HOST', 'E': '신규/증설서버\nVM GUEST', 'F': '장비\n구분',
        'G': '사용율 관리 기준', 'I': 'CPU', 'W': '메모리', 'AD': 'GPU', 'AP': 'Remark'},
    5: {'G': '메모리', 'H': 'CPU', 'I': '기준서버', 'O': '신규/증설 서버', 'W': '기준서버', 'Z': '신규(증설) 서버',
        'AD': '기준서버', 'AJ': '신규(증설) 서버'},
    6: {'I': 'Specification', 'L': 'CPU Spec', 'M': '사용율', 'O': 'Specification', 'R': 'CPU Spec', 'S': 'vCore',
        'T': 'vCore Spec', 'U': '예상 사용율', 'W': '메모리', 'X': '사용율', 'Z': '물리\n메모리', 'AA': 'VM\n메모리',
        'AB': '예상 사용율', 'AD': 'Specification', 'AH': '사용율', 'AJ': 'Specification', 'AN': '예상 사용율'},
    7: {'I': 'Model & Qty', 'J': 'vCore', 'K': 'Thread', 'M': 'Peak', 'N': 'AVG', 'O': 'Model & Qty', 'P': 'Core',
        'Q': 'Thread', 'U': 'Peak', 'V': 'AVG', 'X': 'Peak', 'Y': 'AVG', 'AB': 'Peak', 'AC': 'AVG', 'AD': '모델',
        'AE': '수량', 'AF': 'FP32', 'AG': 'MEM', 'AH': 'Peak', 'AI': 'AVG', 'AJ': '모델', 'AK': '수량', 'AL': 'FP32',
        'AM': 'MEM', 'AN': 'Peak', 'AO': 'AVG'},
}
RES_MERGE = ('AD4:AO4', 'AP4:AP7', 'B4:B7', 'C4:C7', 'D4:D7', 'E4:E7', 'F4:F7', 'G4:H4', 'I4:V4', 'W4:AC4',
             'AD5:AI5', 'AJ5:AO5', 'G5:G7', 'H5:H7', 'I5:N5', 'O5:V5', 'W5:Y5', 'Z5:AC5', 'AA6:AA7', 'AB6:AC6',
             'AD6:AF6', 'AH6:AI6', 'AJ6:AL6', 'AN6:AO6', 'I6:K6', 'L6:L7', 'M6:N6', 'O6:Q6', 'R6:R7', 'S6:S7',
             'T6:T7', 'U6:V6', 'W6:W7', 'X6:Y6', 'Z6:Z7')
RES_FIRST_ROW = 8
RES_LAST_COL = 42   # AP
# 서버 리소스: 사용자가 채우는 칸 (호스트 줄 / VM GUEST 줄)
RES_HOST_INPUT = ('C', 'I', 'J', 'K', 'L', 'M', 'N', 'R', 'W', 'X', 'Y', 'AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AL', 'AM')
RES_GUEST_INPUT = ('C', 'E', 'I', 'J', 'K', 'L', 'M', 'N', 'S', 'W', 'X', 'Y', 'AA')
STO_MARGIN = 0.2   # Storage 용량 산정 근거 여유율 기본값 (매크로 엑셀 V2.1과 같음)
STO_SUB = ('저장기간\n(Day)', '필요\n용량', '여유율', '필요 용량\n(여유율)')
# 'CASE2. 작성 가이드' 시트의 DB서버 Storage 표 (경로, 도입용량 GB, 상세 내용)
DB_GUIDE_ROWS = (
    ('/users', 20, '인프라 표준'), ('/trace', 5, None), ('/Maxgauge_log', 10, None),
    ('/oracle', 60, 'Oracle Home  (Default : 60GB)'), ('/ora_patch', 30, 'Oracle Patch file  (Default : 30GB)'),
    ('/oradump', 60, 'Oracle Dump File Directory  (Default : 60GB)'),
    ('/ora_grid', 60, 'Oracle Cluster Home  (Default : 60GB)'),
    ('/oracle_upgrade', 120, 'Oracle Patch/Upgrade Diectory (Default : 120GB)'),
    ('/ora_arc1/ARC', None, 'DB 12시간 Archive 발생량 입력\n※만약 30G보다 작을 경우 30GB로 입력'),
    (None, None, 'Oracle 설치 기준서 참고하여 작성'),
    (None, None, '1일 처리해야 할 계측 Data 발생량/보관기간 * 1년'),
)
# (열, 글, 첫 줄, 끝 줄) — 줄 번호는 표 첫 데이터 줄부터 0
DB_GUIDE_GROUPS = (('B', 'DB서버\nStorage', 0, 10), ('C', 'Local\n(서버 1대 기준)', 0, 8), ('C', 'shared 영역', 9, 10),
                   ('D', 'User', 0, 2), ('D', 'Oracle\nHOME', 3, 7), ('D', 'Archive', 8, 8),
                   ('D', 'Oracle 설치 공간', 9, 9), ('D', 'Data 영역', 10, 10))
DB_GUIDE_NOTE_MERGE = ((0, 2),) + tuple((i, i) for i in range(3, 11))
DB_GUIDE_MEMO = (' 1. Oracle을 사용하는 경우 인프라 표준 및 DBA 확인이\n    필요한 영역은 작성하지 않음.\n\n'
                 ' 2. Data 영역의 도입용량은 확인이 어려우면 작성하지 않고,\n'
                 '    도입용량 상세 내용에 Data 영역 산출을 할 수 있는 공식을\n'
                 '    작성하여 설계 담당자가 용량 산정을 할 수 있도록 작성 필요.\n'
                 '    (단, 표준 Table에 기준이 작성되어 있는 경우 그대로 전달)')
DISK_GUIDE_MEMO = ('디스크 도입 용량 작성 가이드\n\n'
                   ' 1. 로컬디스크의 경우 서버의 수 만큼 작성이 필요함.\n'
                   '    (단, 동일 업무 A/S 구성인 경우 1개만 작성, 운영/DR은 분리 必)\n'
                   '    구분 컬럼에는 Host name으로 작성하고\n'
                   '    Host name이 없는 신규 업무의 경우 업무명으로 작성을 함.')
_red = Side(style='medium', color='FF0000')


def _memo(ws, rng, text_):
    """매크로 엑셀의 노란 메모(도형)를 셀 묶음으로: 노란 바탕, 빨간 테두리, 굵은 글씨"""
    cells = [c for row in ws[rng] for c in row]
    for c in cells:
        c.fill = PatternFill('solid', fgColor='FFFF00')
        c.border = Border(left=_red, right=_red, top=_red, bottom=_red)
    first = cells[0]
    first.value = text_
    first.font = Font(name='맑은 고딕', size=9, bold=True)
    first.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
    ws.merge_cells(rng)


def _box(ws, r, c1, c2, fill=None, bold=False):
    """r행 c1~c2열에 테두리·가운데 정렬 (fill이 있으면 바탕색)"""
    font = FONT_BOLD if bold else FONT
    for c in range(column_index_from_string(c1), column_index_from_string(c2) + 1):
        set_style(ws.cell(r, c), border=BORDER, alignment=CENTER_WRAP, font=font, fill=fill or None)


def _inputs(ws, r, cols):
    for col in cols:
        ws[f'{col}{r}'].fill = INPUT_FILL


def _wide(ws, r, last='I'):
    """제목·안내 글은 B~I를 합쳐 한 줄로 (B열이 좁아 글이 세로로 접히던 것, 2026-12-10)"""
    ws.merge_cells(f'B{r}:{last}{r}')
    ws[f'B{r}'].alignment = Alignment(horizontal='left', vertical='center', wrap_text=False)


def _title(ws, r, text_):
    ws[f'B{r}'] = text_
    ws[f'B{r}'].font = TITLE_FONT
    _wide(ws, r)


def _note(ws, r):
    ws[f'B{r}'] = '흰색 영역은 수정 금지'
    ws[f'B{r}'].font = GUIDE_FONT
    _wide(ws, r)


def _add_run(runs, label, r1, r2):
    if runs and runs[-1][0] == label and runs[-1][2] == r1 - 1:
        runs[-1][2] = r2
    else:
        runs.append([label, r1, r2])


def _merge_runs(ws, col, runs):
    for label, r1, r2 in runs:
        ws[f'{col}{r1}'] = label
        if r2 > r1:
            ws.merge_cells(f'{col}{r1}:{col}{r2}')


def _size_gb(size, unit):
    n = num(size)
    if n is None:
        return None
    return clean_num(n * 1000) if text(unit).upper() == 'TB' else clean_num(n)


def _host_name(it):
    return it.get('name') or default_name(it)[0]   # default_name은 (이름, 용도)


def _pair_label(names):
    """같은 사양 서버 묶음 이름: T1-DB-A, T1-DB-S → T1-DB-A/S, SVR-01·02·03 → SVR-01~03"""
    if len(names) == 1:
        return names[0]
    base = names[0].rsplit('-', 1)[0]
    tails = [n.rsplit('-', 1)[1] for n in names]
    if len(names) >= 3 and all(t.isdigit() for t in tails):
        return f'{base}-{tails[0]}~{tails[-1]}'
    return f"{base}-{'/'.join(tails)}"


def _disk_groups(new):
    """디스크 표 묶음: 이름이 '앞부분-끝'으로 같은 앞부분이고 모델·OS·과제가 같은 서버가 이어지면 한 표 (A/S, 01~03)"""
    groups = []
    for it, c, label in new:
        name = _host_name(it)
        key = (name.rsplit('-', 1)[0] if '-' in name else name, it.get('model'),
               (it.get('data') or {}).get('os'), label)
        if groups and groups[-1][0] == key and '-' in name:
            groups[-1][1].append(name)
        else:
            groups.append([key, [name]])
    return [_pair_label(names) for _, names in groups]


def _resource_sheet(ws, case_title, servers, storages, res_data=None, master=None):
    """'리소스 산정' 시트. servers: [(구매 사양 서버 줄, 계산값, 업무 칸 글)], storages: [(스토리지 줄, 계산값, 업무)]
    신규 서버만 넣는다 (기존 장비는 제외). VM 호스트는 VM 수(Windows + Linux)만큼 VM GUEST 칸을 만든다.
    신규 CPU Spec(R열)은 SPEC CPU2017 점수로 채운다 (master.cpu_score, 2026-12-15). 노란 칸 그대로 두어 고칠 수 있고,
    화면에서 직접 넣은 값이 있으면 그 값이 우선. 계산 근거는 화면(리소스 산정 탭 칸 설명)에서 보여 준다."""
    from . import resource
    new = [(it, c, lb) for it, c, lb in servers if c.get('origin') != 'existing']
    saved_rows = (res_data or {}).get('rows') or {}   # 구성도 편집 '리소스 산정' 탭에서 채운 값 (2026-12-08)
    # (2026-12-17 강재규) 제목 한 줄: '리소스 산정 (작성 Guide 우측 메모 확인)', 다른 표 제목처럼 검은 네모.
    #   '■'(U+25A0)는 아래 표 구역 표시(revision._row_sigs·input_map)라 모양이 같은 '◼'(U+25FC)
    ws['B3'] = '◼ 리소스 산정 (작성 Guide ※우측 메모 확인!)'
    ws['B3'].font = TITLE_FONT
    _wide(ws, 3)

    # 1. 서버 리소스 (신규 서버만, 기준서버 HOST·사용률·VM 이름은 사용자가 채움)
    for r, cells in RES_HEAD.items():
        for col, v in cells.items():
            ws[f'{col}{r}'] = v
        _box(ws, r, 'B', 'AP', HEAD_FILL, True)
    for m in RES_MERGE:
        ws.merge_cells(m)
    r, runs, guest_rows = RES_FIRST_ROW, [], {}   # guest_rows: 서버 줄 id → VM GUEST 행 (VM 외부 스토리지 표에서 이름 참조)
    # (2026-12-17 강재규) 기존 장비도 아래에 회색 음영으로 적음 (원본 문서 값 참고용, 노란 입력 칸 아님).
    #   신규가 먼저 (엑셀 미리 보기 입력 칸 매핑 resource.input_map은 신규 줄 순서를 씀), 신규가 없으면 맨 위에 '신규 서버 없음'
    old = [(it, c, lb) for it, c, lb in servers if c.get('origin') == 'existing']
    if not new:
        ws[f'B{r}'] = '신규 서버 없음'
        _wide(ws, r)
        r += 1
    old_runs = []
    for (it, c, label), is_old in [(x, False) for x in new] + [(x, True) for x in old]:
        d = it.get('data') or {}
        first = r
        cpu, cpu_qty = text(d.get('cpu')), clean_num(num(d.get('cpu_qty')))
        core = num(c['sw_used'].get('core'))
        gpus = server_parts(d)['gpus']
        vals = {'D': _host_name(it), 'E': 'Hypervisor' if c['vm'] else None,
                'F': 'VM' if c['vm'] else 'B.M', 'G': USAGE_LIMIT, 'H': USAGE_LIMIT,
                'O': f'{cpu} * {cpu_qty}' if cpu and cpu_qty else (cpu or None),
                'P': clean_num(core), 'Q': clean_num(core * 2) if core else None, 'Z': c.get('mem_total'),
                'AJ': text(gpus[0].get('model')) if gpus else None,
                'AK': clean_num(num(gpus[0].get('qty'))) if gpus else None}
        qty = num(it.get('qty')) or 1
        remarks = ['기존 장비 (참고)'] if is_old else [f'{clean_num(qty)}대 (대별로 나눠 적어 주세요)'] if qty > 1 else []
        score = master.cpu_score(cpu, cpu_qty) if master is not None and cpu else None
        if score is not None:   # 신규 CPU Spec = SPEC CPU2017 점수 (CPU 모델 × 칩 수). 셀 메모는 넣지 않음 (2026-12-15 강재규)
            vals['R'] = score.get('score')
            if score.get('score') is None:
                remarks.append('CPU Spec 직접 입력 (SPEC 점수 없음)')
        # GPU Spec (2026-12-21): 비어 있으면 모델 사양 × 장수 (catalog.gpu_spec). 신규 = 구매 사양 GPU,
        # 기준서버 = 화면에서 넣은 기준 GPU 모델·수량. 직접 넣은 값은 아래 put_values가 덮어씀
        from catalog import gpu_spec
        g = gpu_spec.total(gpus[0].get('model'), gpus[0].get('qty')) if gpus else None
        if g:
            vals['AL'], vals['AM'] = g['fp32'], g['mem']
        sh = (saved_rows.get(str(it.get('id'))) or {}).get('host') or {}
        b = gpu_spec.total(sh.get('AD'), sh.get('AE')) if sh.get('AD') else None
        if b:
            vals['AF'], vals['AG'] = b['fp32'], b['mem']
        if remarks:
            vals['AP'] = ' / '.join(remarks)
        for col, v in vals.items():
            _put(ws, f'{col}{r}', v)
        for col in ('G', 'H'):
            ws[f'{col}{r}'].number_format = '0%'
        if c['vm']:   # VM 호스트: 하이퍼바이저 몫 vCore·메모리는 사용자가 (매크로 엑셀 예: 2 vCore · 4GB)
            _inputs(ws, r, ('S', 'AA'))
        else:         # 베어메탈: 예상 사용율 = 기준서버 CPU Spec × 사용율 ÷ 신규 CPU Spec (메모리도 같은 방식)
            for col, (a, b, cc) in {'U': ('L', 'M', 'R'), 'V': ('L', 'N', 'R'),
                                    'AB': ('W', 'X', 'Z'), 'AC': ('W', 'Y', 'Z')}.items():
                ws[f'{col}{r}'] = f'=IFERROR({a}{r}*{b}{r}/{cc}{r},"")'
        if gpus:   # GPU 예상 사용율 = 기준 GPU MEM × 사용율 ÷ 신규 GPU MEM (매크로 엑셀 V2.1-GPU 예시와 같은 식, 2026-12-15)
            ws[f'AN{r}'] = f'=IFERROR(AG{r}*AH{r}/AM{r},"")'
            ws[f'AO{r}'] = f'=IFERROR(AG{r}*AI{r}/AM{r},"")'
            for col in ('AH', 'AI', 'AN', 'AO'):
                ws[f'{col}{r}'].number_format = '0.0%'
        _box(ws, r, 'B', 'AP')
        if is_old:
            _gray(ws, r, r, 2, RES_LAST_COL)   # 구매 사양 기존 줄과 같은 회색
        else:
            _inputs(ws, r, RES_HOST_INPUT)
        saved = saved_rows.get(str(it.get('id'))) or {}
        resource.put_values(ws, r, saved.get('host'), resource.HOST_KIND)
        host_r = r
        r += 1
        if c['vm']:
            n = int(num(c.get('guest')) or 0)
            guests = saved.get('guests') if isinstance(saved.get('guests'), list) else None
            if is_old:   # 기존 호스트: 이름이 있는 VM 줄만
                guests = [g for g in guests or [] if text(g.get('E'))]
                n = len(guests)
            rows = []
            for gi in range(len(guests) if is_old else max(len(guests) if guests is not None else n, 1)):
                if guests is not None and gi < len(guests):
                    resource.put_values(ws, r, guests[gi], resource.GUEST_KIND)
                ws[f'F{r}'] = 'VM'    # 빈 VM 줄도 엔진이 표 끝으로 보지 않게
                # vCore Spec = 호스트 CPU Spec ÷ 호스트 Thread × vCore, 예상 사용율 = 기준 Spec × 사용율 ÷ vCore Spec
                ws[f'T{r}'] = f'=IF(OR($R${host_r}="",S{r}=""),"",IFERROR($R${host_r}/$Q${host_r}*S{r},""))'   # CPU Spec·vCore가 비면 0 대신 빈칸
                for col, (a, b, cc) in {'U': ('L', 'M', 'T'), 'V': ('L', 'N', 'T'),
                                        'AB': ('W', 'X', 'AA'), 'AC': ('W', 'Y', 'AA')}.items():
                    ws[f'{col}{r}'] = f'=IFERROR({a}{r}*{b}{r}/{cc}{r},"")'
                _box(ws, r, 'B', 'AP')
                if is_old:
                    _gray(ws, r, r, 2, RES_LAST_COL)
                else:
                    _inputs(ws, r, RES_GUEST_INPUT)
                if n == 0 and not guests and not is_old:
                    ws[f'AP{r}'] = 'SW-수량산정 VM 수 미입력'
                rows.append(r)
                r += 1
            guest_rows[id(it)] = (host_r, rows)
        for col in ('U', 'V', 'AB', 'AC'):
            for rr in range(first, r):
                ws[f'{col}{rr}'].number_format = '0.0%'
        _add_run(old_runs if is_old else runs, label, first, r - 1)
    _merge_runs(ws, 'B', runs)
    _merge_runs(ws, 'B', old_runs)
    srv_last = r - 1
    # 서버 리소스 줄은 한 줄로 (줄바꿈 없이, 행 높이 최소). 너비는 아래에서 내용에 맞춤 (2026-12-08)
    for rr in range(RES_FIRST_ROW, r):
        for cc in range(3, column_index_from_string('AP') + 1):
            ws.cell(rr, cc).alignment = CENTER
        ws.row_dimensions[rr].height = 17
    has_vm = any(c['vm'] for _, c, _ in new + old)
    r += 1

    # 2. 서버별 디스크 도입 용량 (신규 서버만, 같은 사양 A/S·01~03은 한 표, 경로·용량은 사용자가 채움)
    _title(ws, r, '■ 디스크 도입 용량 산정 기준')
    r += 1
    _memo(ws, f'K{r}:Q{r + 7}', DISK_GUIDE_MEMO)
    memo_end = r + 7
    if not new:   # (2026-12-17) 스토리지 표처럼 서버 디스크 자리에도 '없음'
        ws[f'B{r}'] = '신규 서버 없음'
        r += 1
    for label in _disk_groups(new):
        _note(ws, r)
        r += 1
        for col, v in (('B', '구분'), ('C', '용도'), ('F', '도입용량'), ('G', '도입용량 상세 내용')):
            ws[f'{col}{r}'] = v
        for m in (f'B{r}:B{r + 1}', f'C{r}:E{r + 1}', f'F{r}:F{r + 1}', f'G{r}:I{r + 1}'):
            ws.merge_cells(m)
        _box(ws, r, 'B', 'I', HEAD_FILL, True)
        _box(ws, r + 1, 'B', 'I', HEAD_FILL, True)
        r += 2
        top = r
        for _ in range(3):
            ws.merge_cells(f'D{r}:E{r}')
            ws.merge_cells(f'G{r}:I{r}')
            _box(ws, r, 'B', 'I')
            _inputs(ws, r, ('D', 'F', 'G'))
            r += 1
        ws[f'C{top}'] = 'User'
        ws.merge_cells(f'C{top}:C{r - 1}')
        ws[f'C{r}'] = '필요 용량'
        ws[f'F{r}'] = f'=SUM(F{top}:F{r - 1})'
        ws[f'G{r}'] = 'RAID 1'
        ws.merge_cells(f'D{r}:E{r}')
        ws.merge_cells(f'G{r}:I{r}')
        _box(ws, r, 'B', 'I', bold=True)
        ws[f'B{top}'] = f'{label}\n로컬디스크'
        ws.merge_cells(f'B{top}:B{r}')
        r += 2

    r = max(r, memo_end + 2)   # 서버가 적어도 다음 표가 메모와 겹치지 않게

    # 3. 스토리지 용량 산정 근거 (2026-12-10: 스토리지마다 표 하나, 디스크 종류마다 한 줄 — 팀 작성 예시와 같은 배치)
    #    줄마다 용도·저장기간·필요 용량·여유율은 사용자, 디스크 사이즈·개수·구매 용량·가용율·usable은 구매 사양에서.
    #    모든 디스크가 플래시(NVMe·SSD)인 스토리지만 압축률·예상 사용량 칸 (디스크가 섞이면 없음)
    _title(ws, r, '■ Storage 용량 산정 근거')
    r += 1
    new_sto = [(it, c, lb) for it, c, lb in storages if c.get('origin') != 'existing']
    # VM 외부 스토리지에 들어갈 VM 호스트 (2026-12-17 강재규, 테일러 자료처럼): 신규 VM 호스트 + VM 이름이 있는 기존 VM 호스트
    vm_hosts = [(it, c, lb) for it, c, lb in servers if c.get('vm') and (
        c.get('origin') != 'existing' or any(text(g.get('E')) for g in (saved_rows.get(str(it.get('id'))) or {}).get('guests') or []))]
    vm_image_cells = []   # 'VM Image' 줄 필요 용량 칸 → 아래 VM 외부 스토리지 표 '계'를 가리킴
    if not new_sto:
        ws[f'B{r}'] = '신규 스토리지 없음'
        r += 2
    for it, c, label in new_sto:
        pairs = [(dk, c['disks'][i] if i < len(c['disks']) else {})
                 for i, dk in enumerate((it.get('data') or {}).get('disks') or [{}]) if not is_dae(dk)] or [({}, {})]
        # 같은 종류·같은 용량 디스크(기존 + 증설)는 한 줄로: 개수 '=5+15', 비고 '기존 5 + 증설 15' (2026-12-10)
        groups = []
        for dk, dc in pairs:
            k = (text(dk.get('type')).upper(), num(dk.get('size')), text(dk.get('unit')).upper())
            g = next((g for g in groups if g[0] == k and k[0]), None)
            if g is None:
                groups.append((k, [(dk, dc)]))
            else:
                g[1].append((dk, dc))
        flash = all(text(dk.get('type')).upper().startswith(FLASH_DISKS) for dk, _ in pairs)
        sub = STO_SUB + (('압축률', '예상 \n사용량') if flash else ()) + \
            ('SingleDisk\n Size(GB)', 'Number\nof Disks', 'Purchasing Capacity', '가용율', 'usable\nCapacity', '비고')
        last = get_column_letter(5 + len(sub))
        for col, v in (('B', '구분'), ('C', '업무명'), ('D', '장비명'), ('E', '용도'), ('F', '산정 근거')):
            ws[f'{col}{r}'] = v
        for k, h in enumerate(sub):
            ws.cell(r + 1, 6 + k, h)
        for m in (f'B{r}:B{r + 1}', f'C{r}:C{r + 1}', f'D{r}:D{r + 1}', f'E{r}:E{r + 1}', f'F{r}:{last}{r}'):
            ws.merge_cells(m)
        _box(ws, r, 'B', last, HEAD_FILL, True)
        _box(ws, r + 1, 'B', last, HEAD_FILL, True)
        r += 2
        top = r
        col = 'L' if flash else 'J'
        c_size, c_cnt, c_buy, c_av, c_use = (get_column_letter(column_index_from_string(col) + k) for k in range(5))
        for _, members in groups:
            dk = members[0][0]
            counts = [clean_num(num(m.get('count'))) for m, _ in members]
            ws[f'I{r}'] = f'=IF(G{r}="","",G{r}/(1-N(H{r})))'
            _box(ws, r, 'B', last)
            _inputs(ws, r, ('E', 'F', 'G', 'H'))
            # 용도 = 구매 사양 디스크 줄의 '디스크 용도' (합친 줄은 이어서), 비었으면 디스크 종류를 적어 둠 (2026-12-11)
            uses = list(dict.fromkeys(text(m.get('purpose')) for m, _ in members if text(m.get('purpose'))))
            if uses:
                ws[f'E{r}'] = ' / '.join(uses)
            elif dk.get('type'):
                ws[f'E{r}'] = f"({text(dk.get('type'))} {text(dk.get('size'))}{dk.get('unit') or ''})"
            if flash:   # 압축률은 사용자, 예상 사용량 = 필요 용량(여유율) × 압축률
                ws[f'J{r}'].fill = INPUT_FILL
                ws[f'K{r}'] = f'=IF(J{r}="","",I{r}*J{r})'
            size_gb = _size_gb(dk.get('size'), dk.get('unit'))
            count = clean_num(sum(n for n in counts if n)) if any(counts) else None
            if len(members) > 1 and all(counts):
                ws[f'{c_cnt}{r}'] = '=' + '+'.join(str(n) for n in counts)
                old = [n for (m, dc_), n in zip(members, counts) if not dc_.get('add')]
                add = [n for (m, dc_), n in zip(members, counts) if dc_.get('add')]
                note = ' + '.join(([f"기존 {'+'.join(map(str, old))}"] if old else []) + ([f"증설 {'+'.join(map(str, add))}"] if add else []))
                ws[f'{last}{r}'] = note
                ws[f'{last}{r}'].font = Font(name='맑은 고딕', size=9, color='FF0000') if add else ws[f'{last}{r}'].font
            else:
                _put(ws, f'{c_cnt}{r}', count)
            _put(ws, f'{c_size}{r}', size_gb)
            ws[f'{c_buy}{r}'] = f'=IFERROR({c_size}{r}*{c_cnt}{r},"")'
            # (2026-12-11) 구매 사양에 usable을 직접 넣었으면 usable = 그 값, 가용율 = usable ÷ Purchasing Capacity(Total)
            #   아니면 가용율 = 구매 사양 값, usable = 크기 × (개수 - 2) × 가용율
            dc0 = members[0][1]
            if dc0.get('usable_in') and dc0.get('usable') is not None:
                _put(ws, f'{c_use}{r}', clean_num(round(_size_gb(dc0['usable'], dk.get('unit')), 3)))
                ws[f'{c_use}{r}'].fill = INPUT_FILL
                ws[f'{c_av}{r}'] = f'=IFERROR({c_use}{r}/{c_buy}{r},"")'
            else:
                ratio = num(dk.get('ratio'))
                if ratio is not None:
                    ws[f'{c_av}{r}'] = ratio
                else:
                    ws[f'{c_av}{r}'].fill = INPUT_FILL
                ws[f'{c_use}{r}'] = f'=IFERROR({c_size}{r}*({c_cnt}{r}-2)*{c_av}{r},"")'
            ws[f'{c_av}{r}'].number_format = '0.0%'
            if any(d_.get('add') for _, d_ in members):   # 증설 디스크가 든 줄: 개수 빨간 글씨
                ws[f'{c_cnt}{r}'].font = Font(name='맑은 고딕', size=9, color='FF0000')
            for cc in (c_size, c_cnt, c_buy, c_use, 'G', 'I'):
                ws[f'{cc}{r}'].number_format = '#,##0'
            ws[f'H{r}'] = STO_MARGIN   # 여유율 기본 20% (노란 칸, 고칠 수 있음) → 최종 필요량 = 필요량 ÷ 0.8 = ×1.25 (2026-12-11)
            ws[f'H{r}'].number_format = '0%'
            # usable 부족 경고 (2026-12-11): 최종 필요량(플래시는 압축률을 넣으면 예상 사용량)이 usable보다 크면 빨간 칸
            need = f'IF(AND(ISNUMBER(J{r}),ISNUMBER(K{r})),K{r},I{r})' if flash else f'I{r}'
            ws.conditional_formatting.add(
                f'I{r}' + (f' K{r}' if flash else ''),
                FormulaRule(formula=[f'AND(ISNUMBER({need}),ISNUMBER({c_use}{r}),{need}>{c_use}{r})'],
                            font=Font(color='C00000', bold=True), fill=PatternFill('solid', fgColor='F8CBAD')))
            r += 1
        if vm_hosts and not vm_image_cells:   # VM 이미지(OS·Data) 줄: 테일러 자료 'VM Image · rolling · VM 외부 스토리지 계'
            ws[f'E{r}'] = 'VM Image'
            ws[f'F{r}'] = 'rolling'
            ws[f'H{r}'] = STO_MARGIN
            ws[f'H{r}'].number_format = '0%'
            ws[f'I{r}'] = f'=IF(G{r}="","",G{r}/(1-N(H{r})))'
            for cc in ('G', 'I'):
                ws[f'{cc}{r}'].number_format = '#,##0'
            _box(ws, r, 'B', last)
            vm_image_cells.append(f'G{r}')
            r += 1
        end = r - 1
        for mc, v in (('B', 'Storage'), ('C', label), ('D', it.get('name') or it.get('model') or '')):
            ws[f'{mc}{top}'] = v
            if end > top:
                ws.merge_cells(f'{mc}{top}:{mc}{end}')
        for cc in ('I', c_use):   # 합계: 필요 용량(여유율) · usable
            ws[f'{cc}{r}'] = f'=SUM({cc}{top}:{cc}{end})'
            ws[f'{cc}{r}'].font = FONT_BOLD
            ws[f'{cc}{r}'].number_format = '#,##0'
        r += 2

    # 4. DB서버 Storage (DBA가 채움) — 매크로 엑셀 'CASE2. 작성 가이드' 시트의 표와 메모를 그대로
    _title(ws, r, '■ DB서버 Storage (DBA 작성)')
    r += 1
    top = r
    ws[f'B{r}'] = '흰색 영역은 수정 금지'
    ws.merge_cells(f'B{r}:I{r}')
    _box(ws, r, 'B', 'I', HEAD_FILL, True)
    ws[f'B{r}'].font = Font(name='맑은 고딕', size=9, bold=True, color='FF0000', underline='single')
    r += 1
    for col, v in (('B', '구분'), ('C', '설정'), ('D', '용도'), ('F', '도입용량'), ('G', '도입용량 상세 내용')):
        ws[f'{col}{r}'] = v
    for m in (f'B{r}:B{r + 1}', f'C{r}:C{r + 1}', f'D{r}:E{r + 1}', f'F{r}:F{r + 1}', f'G{r}:I{r + 1}'):
        ws.merge_cells(m)
    _box(ws, r, 'B', 'I', HEAD_FILL, True)
    _box(ws, r + 1, 'B', 'I', HEAD_FILL, True)
    r += 2
    d0 = r
    for i, (path, gb, note) in enumerate(DB_GUIDE_ROWS):
        rr = d0 + i
        _put(ws, f'E{rr}', path)
        _put(ws, f'F{rr}', gb)
        ws[f'F{rr}'].number_format = '#,###"GB"'
        _put(ws, f'G{rr}', note)
        _box(ws, rr, 'B', 'I')
    for col, v, r1, r2 in DB_GUIDE_GROUPS:
        ws[f'{col}{d0 + r1}'] = v
        if r2 > r1:
            ws.merge_cells(f'{col}{d0 + r1}:{col}{d0 + r2}')
    for r1, r2 in DB_GUIDE_NOTE_MERGE:
        ws.merge_cells(f'G{d0 + r1}:I{d0 + r2}')
    ws.row_dimensions[d0 + 8].height = 36
    ws[f'F{d0 + 10}'].fill = PatternFill('solid', fgColor='FFFF00')   # Data 영역 도입용량 (DBA 입력)
    r = d0 + len(DB_GUIDE_ROWS)
    _memo(ws, f'K{top + 1}:Q{top + 10}', DB_GUIDE_MEMO)
    r += 2

    # 5. VM 외부 스토리지 (VM 호스트가 있을 때만, OS 200GB 기본, Guest 이름은 1번 표의 VM GUEST 칸을 따라감)
    hosts = vm_hosts
    if hosts:
        _title(ws, r, '◼ Virtual Machine external storage')   # ◼: 예전 수정본 칸 이름표(■ DB서버 구역)와 맞춤
        r += 1
        for col, v in (('B', '업무'), ('C', 'HOST(Physical)'), ('D', 'External Storage 용량'), ('H', '비고')):
            ws[f'{col}{r}'] = v
        for col, v in zip('DEFG', ('Guest', '소계', 'OS 용량', 'Data 용량')):
            ws[f'{col}{r + 1}'] = v
        for m in (f'B{r}:B{r + 1}', f'C{r}:C{r + 1}', f'D{r}:G{r}', f'H{r}:H{r + 1}'):
            ws.merge_cells(m)
        _box(ws, r, 'B', 'H', HEAD_FILL, True)
        _box(ws, r + 1, 'B', 'H', HEAD_FILL, True)
        r += 2
        top, vruns = r, []
        for it, c, label in hosts:
            first = r
            ws[f'C{r}'] = _host_name(it)
            sv_g = (saved_rows.get(str(it.get('id'))) or {}).get('guests') or []
            g_rows = guest_rows.get(id(it), (0, []))[1]
            # 신규 호스트: 위 서버 리소스 표의 VM 이름을 따라감 / 기존 호스트: VM 이름을 바로 (2026-12-17)
            for gi in range(len(g_rows) if g_rows else len([g for g in sv_g if text(g.get('E'))])):
                g = (sv_g[gi] if gi < len(sv_g) else {}) if g_rows else [g for g in sv_g if text(g.get('E'))][gi]
                if g_rows:
                    ws[f'D{r}'] = f'=IF($E${g_rows[gi]}="","",$E${g_rows[gi]})'
                else:
                    ws[f'D{r}'] = text(g.get('E'))
                ws[f'E{r}'] = f'=IF(AND(F{r}="",G{r}=""),"",SUM(F{r}:G{r}))'
                ws[f'F{r}'] = num(g.get('OS')) if num(g.get('OS')) is not None else VM_OS_GB   # 원본·화면 값 > 200GB 기본
                _put(ws, f'G{r}', clean_num(num(g.get('DATA'))))
                for cc in ('E', 'F', 'G'):
                    ws[f'{cc}{r}'].number_format = '#,##0"GB"'
                _box(ws, r, 'B', 'H')
                _inputs(ws, r, ('F', 'G', 'H'))
                r += 1
            if r - 1 > first:
                ws.merge_cells(f'C{first}:C{r - 1}')
            _add_run(vruns, label, first, r - 1)
        _merge_runs(ws, 'B', vruns)
        ws[f'B{r}'] = '계'
        ws.merge_cells(f'B{r}:D{r}')
        for col in 'EFG':
            ws[f'{col}{r}'] = f'=SUM({col}{top}:{col}{r - 1})'
            ws[f'{col}{r}'].number_format = '#,##0"GB"'
        _box(ws, r, 'B', 'H', bold=True)
        for cl in vm_image_cells:   # 스토리지 표 'VM Image' 필요 용량 = VM 외부 스토리지 계
            ws[cl] = f'=E{r}'

    widths = {'A': 2, 'B': 16, 'C': 16, 'D': 20, 'E': 22, 'F': 10, 'G': 12, 'AP': 22}
    fit = {}   # 서버 리소스 표 내용 너비 (수식 칸은 숫자 몇 자리로 봄)
    for rr in range(RES_FIRST_ROW, srv_last + 1):
        for cc in range(3, column_index_from_string('AP') + 1):
            v = ws.cell(rr, cc).value
            if v in (None, ''):
                continue
            w = 6 if isinstance(v, str) and v.startswith('=') else _text_width(v, ws.cell(rr, cc).number_format)
            fit[cc] = max(fit.get(cc, 0), w)
    for cc in range(1, column_index_from_string('AP') + 1):
        col = get_column_letter(cc)
        if col in ('A', 'B'):
            ws.column_dimensions[col].width = widths[col]
        elif col in ('C', 'D', 'E', 'F', 'G', 'AP'):   # 아래 디스크·스토리지 표도 쓰는 열: 기본 너비 이상
            ws.column_dimensions[col].width = max(widths[col], fit.get(cc, 0) * 1.1 + 2)
        elif col in ('H', 'I', 'J', 'K', 'L', 'M', 'N', 'O', 'P'):   # 스토리지 표 머리글(SingleDisk Size 등)이 접히지 않게 (2026-12-10)
            ws.column_dimensions[col].width = max(10, fit.get(cc, 0) * 1.1 + 2)
        else:
            ws.column_dimensions[col].width = max(7, fit.get(cc, 0) * 1.1 + 2)
    if not has_vm:   # vCore·vCore Spec·VM 메모리는 VM이 있을 때만 쓰는 칸
        for col in ('S', 'T', 'AA'):
            ws.column_dimensions[col].hidden = True
    if not res_gpu_used(ws, new, srv_last):   # 신규 서버 GPU가 모두 비면 GPU 칸(AD~AO) 숨김 (2026-12-15)
        for cc in range(column_index_from_string(RES_GPU_COLS[0]), column_index_from_string(RES_GPU_COLS[1]) + 1):
            ws.column_dimensions[get_column_letter(cc)].hidden = True
    ws.freeze_panes = f'E{RES_FIRST_ROW}'
    from . import resource   # 엑셀 미리 보기에서 채운 아래 표 노란 칸 (2026-12-15)
    resource.apply_cells(ws, (res_data or {}).get('cells'))


RES_GPU_COLS = ('AD', 'AO')   # 리소스 산정 서버 리소스 표의 GPU 칸 (기준서버·신규)


def res_gpu_used(ws, new, last_row):
    """신규 서버에 GPU가 있거나 서버 리소스 표 GPU 칸에 사람이 넣은 값(수식 아님)이 있으면 True"""
    if any(server_parts(it.get('data') or {})['gpus'] for it, _, _ in new):
        return True
    c1, c2 = column_index_from_string(RES_GPU_COLS[0]), column_index_from_string(RES_GPU_COLS[1])
    for rr in range(RES_FIRST_ROW, last_row + 1):
        for cc in range(c1, c2 + 1):
            v = ws.cell(rr, cc).value
            if v not in (None, '') and not (isinstance(v, str) and v.startswith('=')):
                return True
    return False


def _num_or_text(v):
    n = num(v)
    return clean_num(n) if n is not None and re.fullmatch(r'\s*-?\d+(\.\d+)?\s*', str(v)) else (v or None)


def _sw_formula(k, c, r):
    """SW-수량산정 자동 제품 칸 수식 (server_calc와 같은 규칙, A열을 지우기 전 열 기준: E CPU 수, G Windows, H Linux, I Core)"""
    used, vm = c['sw_used'], c['vm']
    win = f'ROUNDUP(G{r}/2,0)' if vm else f'G{r}'
    if k == 'win_vl':
        return f'={win}*MAX(16,N(I{r}))/2' if used['vm_win'] is not None else None
    if k == 'win_dsp':
        return f'=ROUNDUP({win}*MAX(16,N(I{r}))/16,0)' if used['vm_win'] is not None else None
    if k == 'rhel':
        return (f'=ROUNDUP(H{r}/2,0)' if vm else f'=IF(N(H{r})>0,ROUNDUP(E{r}/2,0),0)') if used['vm_linux'] is not None else None
    if k == 'vsphere':
        return f'=E{r}' if vm else None
    return None


SW_FREE_COL = 'V'   # SW-수량산정 '무상 Linux (VM 수)' 칸: 비고(U) 오른쪽 (V2.1 칸 배치를 밀지 않음)


def _sw_sheet(ws, case_title, rows, totals, names=None, labels=None, dist=False):
    """SW-수량산정 시트. labels: 서버 줄마다 '업무' 칸 글 (과제가 여럿이면 과제명, 같은 글이 이어지면 한 칸으로 합침)
    dist=True(배포용): 자동 제품 칸·소계를 수식으로 (심의위원 검토용, 2026-12-11). 돌려주는 값 = 소계 행 (A열을 지운 뒤 기준)"""
    heads = {'B1': '업무', 'C1': '유형', 'D1': '장비명', 'E1': 'CPU\n수량', 'F1': 'VM\n설치여부', 'G1': 'VM OS Type',
             'G3': 'Windows', 'H3': 'Linux\n(RHEL)', 'I1': 'Core \n수량', SW_FREE_COL + '1': '무상 Linux\n(VM 수)', 'J1': 'OS', 'M1': 'Vmware', 'O1': 'HA', 'R1': 'DBMS',
             'U1': '비고', 'J2': 'Spec.', 'M2': 'Spec.', 'O2': 'Spec.', 'R2': 'Spec.'}
    for ref, v in heads.items():
        ws[ref] = v
    for i, p in enumerate(SW_PRODUCTS):
        col = get_column_letter(SW_FIRST_COL + i)
        ws[f'{col}3'] = (names or {}).get(p['key'], p['name'])
        ws[f'{col}4'] = p['unit']
    for m in ('B1:B4', 'C1:C4', 'D1:D4', 'E1:E4', 'F1:F4', 'I1:I4', 'U1:U4', 'G1:H2', 'G3:G4', 'H3:H4',
              'J1:L1', 'J2:L2', 'M1:N1', 'M2:N2', 'O1:Q1', 'O2:Q2', 'R1:T1', 'R2:T2', f'{SW_FREE_COL}1:{SW_FREE_COL}4'):
        ws.merge_cells(m)
    for r in range(1, 5):
        _style_row(ws, r, 22, HEAD_FILL, True, wrap=True)
    r = 5
    for it, c in rows:
        d = it.get('data') or {}
        vals = {'C': '서버', 'D': it.get('name'), 'E': clean_num(num(d.get('cpu_qty'))), 'F': 'O' if c['vm'] else None,
                'G': c['sw_used']['vm_win'], 'H': c['sw_used']['vm_linux'], 'I': c['sw_used']['core'],
                SW_FREE_COL: c['sw_used'].get('vm_free'),   # 무상 Linux: 라이선스 계산 없이 VM 수만 (2026-12-14)
                'U': '기존 장비' if c.get('origin') == 'existing' else None}
        for i, k in enumerate(SW_KEYS):
            v = c['sw'].get(k)
            vals[get_column_letter(SW_FIRST_COL + i)] = v if v else (0 if SW_BY_KEY[k]['rule'] != 'manual' else None)
        for col, v in vals.items():
            _put(ws, f'{col}{r}', v)
        if dist:
            for i, k in enumerate(SW_KEYS):
                f = _sw_formula(k, c, r)
                if f:
                    ws[f'{get_column_letter(SW_FIRST_COL + i)}{r}'] = f
        _style_row(ws, r, 22)
        if c.get('origin') == 'existing':
            _gray(ws, r, r, 3, 22)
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
        col = get_column_letter(SW_FIRST_COL + i)
        ws[f'{col}{r}'] = f'=SUM({col}5:{col}{r - 1})' if dist and rows else (totals.get(k) or 0)
    _style_row(ws, r, 22, TOTAL_FILL, True)
    total_row = r
    _autofit(ws, {1, 2, 3, 4}, 22)
    ws.row_dimensions[3].height = 48
    # 수량이 하나도 없는 SW 제품 열은 숨김
    for i, k in enumerate(SW_KEYS):
        if not totals.get(k):
            ws.column_dimensions[get_column_letter(SW_FIRST_COL + i)].hidden = True
    _shift_left(ws, 22)   # 빈 A열 없이 '업무'가 A열부터 (2026-12-08). 읽을 때는 sw_offset으로 두 배치 모두 읽음
    return total_row


def _shift_left(ws, last_col):
    """A열을 지우고 B~last_col을 한 칸 왼쪽으로 (값·서식·병합·열 너비·숨김)"""
    merges = [str(m) for m in ws.merged_cells.ranges]
    for m in merges:
        ws.unmerge_cells(m)
    ws.move_range(f'B1:{get_column_letter(last_col)}{ws.max_row}', cols=-1, translate=True)   # 수식 칸 참조도 같이 옮김
    for m in merges:
        a, b = m.split(':')
        sh = lambda ref: get_column_letter(column_index_from_string(re.match(r'[A-Z]+', ref).group()) - 1) + re.search(r'\d+', ref).group()  # noqa: E731
        ws.merge_cells(f'{sh(a)}:{sh(b)}')
    dims = {c: (ws.column_dimensions[get_column_letter(c)].width, ws.column_dimensions[get_column_letter(c)].hidden)
            for c in range(2, last_col + 1)}
    for c, (w, h) in dims.items():
        d = ws.column_dimensions[get_column_letter(c - 1)]
        d.width, d.hidden = w, h
    last = ws.column_dimensions[get_column_letter(last_col)]
    last.hidden = False


def sw_offset(ws):
    """SW-수량산정 열 위치 보정: ITAM 엑셀(2026-12-08부터)은 '업무'가 A열 → -1, 매크로 엑셀(B열) → 0"""
    return -1 if text(ws['A1'].value) == '업무' else 0



# ---------------------------------------------------------------------------
# 올린 엑셀 → 화면 입력 줄
# ---------------------------------------------------------------------------
SERVER_COLS = {
    'os': 'I', 'cpu': 'J', 'cpu_qty': 'M', 'mem': 'O', 'mem_qty': 'P',
    'disk1_type': 'R', 'disk1': 'S', 'disk1_qty': 'T', 'disk2_type': 'V', 'disk2': 'W', 'disk2_qty': 'X',
    'hba': 'Y', 'hba_qty': 'Z', 'nic': 'AA', 'nic_qty': 'AB', 'gpu': 'AC', 'gpu_qty': 'AD',
}
_SW_REF = re.compile(r"SW-수량산정'?!\$?([A-Z]+)\$?(\d+)")


_KIND_BY_LOWER = {k.lower(): k for k in LICENSE_KINDS}


def _legacy_license(it, usage):
    """예전 매크로 엑셀(2024): License 유형이 모두 'SW'이고 용도 칸에 OS·Hypervisor·HA·DBMS, 제품명은 밑줄
    (Windows_Server_volume) → 유형·제품명을 기준정보 이름으로 (PPT로 읽은 것과 같게, 2026-12-16)"""
    if text(it.get('kind')) == SW_KIND and not is_mirero(it.get('maker')):
        k = _KIND_BY_LOWER.get(text(usage).lower().replace(' ', ''))
        if k and k != SW_KIND:
            it['kind'] = k
    model = text(it.get('model'))
    if '_' in model:
        fixed = re.sub(r'\s+', ' ', model.replace('_', ' ')).strip()
        canon = {n.lower(): n for n in LICENSE_BASIS}
        it['model'] = canon.get(fixed.lower(), fixed)
    return it


_LEGACY_NW = re.compile(r'^\s*(1|10|25)\s*G\s*스위치\s*$', re.I)
NW_KIND_BY_SPEED = {'1': '1G L2 Switch', '10': '10G L2 Switch', '25': '25G L2 Switch'}


def _legacy_switch(it):
    """예전 엑셀 ETC 유형: '1G스위치' 등은 NW 블록(PPT와 같은 유형), 'SAN스위치'는 SAN (2026-12-16)"""
    k = text(it.get('kind'))
    m = _LEGACY_NW.match(k)
    if it['block'] == 'etc' and m:
        it['block'], it['kind'] = 'nw', NW_KIND_BY_SPEED[m.group(1)]
    elif it['block'] == 'etc' and re.fullmatch(r'\s*SAN\s*스위치\s*', k, re.I):
        it['kind'] = 'SAN'
    return it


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


_SHEET_NO = re.compile(r'^\s*\d+\s*[.)_-]\s*')


def find_sheet(wb, name):
    """시트 이름 찾기: 정확히 같은 이름, 없으면 앞 번호를 뗀 이름이 같은 시트 (2024 양식 '1.구매 사양', '2.SW-수량산정', 2026-12-14)"""
    if wb is None:
        return None
    if name in wb.sheetnames:
        return name
    return next((n for n in wb.sheetnames if _SHEET_NO.sub('', n).strip() == name), None)


def _sq(v):
    return re.sub(r'\s', '', text(v)).upper()


def legacy_parts(ws):
    """2024 양식(HBA·NIC에 'Port' 칸, NIC 02 묶음)의 서버 부품 칸 위치. 지금 양식이면 None (2026-12-14)
    → {'hba': [(제품, Port, 수량)], 'nic': [(종류, Port, 수량), ...], 'gpu': (제품, 수량), 'note': 비고} (열 번호)"""
    heads = [(c, _sq(ws.cell(1, c).value)) for c in range(1, ws.max_column + 1) if _sq(ws.cell(1, c).value)]
    groups = {}
    for i, (c, h) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else ws.max_column + 1
        groups[h] = [(cc, _sq(ws.cell(2, cc).value)) for cc in range(c, end)]

    def trio(h):
        cols = groups.get(h) or []
        if not cols:
            return None
        port = next((c for c, s2 in cols if 'PORT' in s2), None)
        qty = next((c for c, s2 in cols if s2 == '수량'), None)
        return (cols[0][0], port, qty)
    nics = [t for t in (trio('NIC01') or trio('NIC'), trio('NIC02')) if t]
    hba = trio('HBA')
    if not (any(t[1] for t in nics) or (hba and hba[1]) or 'NIC02' in groups):
        return None
    gpu = trio('GPU')
    note = next((c for c, h in heads if h == '비고'), None)
    return {'hba': [hba] if hba else [], 'nic': nics, 'gpu': (gpu[0], gpu[2]) if gpu else None, 'note': note}


def _port_part(ws, r, t):
    """2024 양식 부품 한 묶음 → {'model': '10G 2Port', 'qty': 2} (속도·Port가 숫자로 나뉜 칸을 ITAMS 표기로)"""
    c, port_c, qty_c = t
    val, port = _cell_value(ws.cell(r, c).value), _cell_value(ws.cell(r, port_c).value) if port_c else ''
    qty = _cell_value(ws.cell(r, qty_c).value) if qty_c else ''
    if text(val) in ('', '-') or text(qty) == '-':
        return None
    n, p = num(val), num(port)
    if n is not None:
        model = f'{clean_num(n)}G' + (f' {clean_num(p)}Port' if p is not None else '')
    else:
        model = text(val) + (f' {clean_num(p)}Port' if p is not None and 'PORT' not in text(val).upper() else '')
    return {'model': model, 'qty': clean_num(num(qty)) if num(qty) is not None else ''}


def read_items(values_wb, formulas_wb=None):
    """매크로 엑셀(값으로 읽은 것, 수식으로 읽은 것) → (items, 경고 목록)"""
    src = find_sheet(values_wb, SRC_SHEET)
    if src is None:
        raise ValueError(f"'{SRC_SHEET}' 시트가 없습니다. (시트 이름: {', '.join(values_wb.sheetnames)})")
    ws = values_wb[src]
    fsrc = find_sheet(formulas_wb, SRC_SHEET)
    fws = formulas_wb[fsrc] if fsrc else None
    legacy = legacy_parts(ws)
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
                last_storage['data']['disks'].append(_storage_disk(v, r, ws.cell(r, column_index_from_string('J') + off), ws.cell(r, column_index_from_string('N') + off)))
            # 서버 아래 줄: 같은 서버의 추가 디스크·HBA·NIC·GPU
            elif block == 'server' and last_server is not None:
                more = server_parts(_server_cols(v, ws, r, off, legacy))
                for key in PART_FIELDS:
                    last_server['data'][key] = (last_server['data'][key] + more[key])[:MAX_PARTS]
            continue
        if block == 'server' and b not in ('서버', 'SERVER', 'Server'):
            # 업무 칸이 비어 있는 다른 구역 (예: 업무명 없이 바로 License)
            if b.upper().replace(' ', '') in LICENSE_KIND_KEYS:
                block = 'license'
            else:
                warnings.append(f'{r}행: 유형 "{b}"을(를) 서버로 읽었습니다.')
        note = text(_cell_value(ws.cell(r, legacy['note']).value)) if legacy and legacy['note'] else text(v(r, 'AE'))
        it = {'block': block, 'kind': b, 'name': c, 'usage': '', 'maker': text(v(r, 'E')), 'model': text(v(r, 'F')),
              'qty': num(raw(r, 'G')), 'note': note, 'data': {}}
        it['origin'] = 'existing' if origin_c and text(ws.cell(r, origin_c).value) == '기존' else 'new'
        if block == 'license' or b.upper().replace(' ', '') in LICENSE_KIND_KEYS:
            normalize_license(it)
            _legacy_license(it, text(v(r, 'D')))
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
            it['data'] = normalize_server(_server_cols(v, ws, r, off, legacy))
            last_server = it
        elif block == 'storage':
            it['kind'] = '스토리지'
            it['usage'] = text(v(r, 'D'))
            it['data'] = {'disks': [_storage_disk(v, r, ws.cell(r, column_index_from_string('J') + off), ws.cell(r, column_index_from_string('N') + off))]}
            last_storage = it
        elif block in ('etc', 'nw'):
            _legacy_switch(it)   # it['block']만 바꿈 (다음 줄의 구역(block)은 그대로)
            auto_name, auto_use = default_name(it)
            if c == auto_name:
                it['name'] = ''
            d = text(v(r, 'D'))
            it['usage'] = '' if d == auto_use else d
            spec_t, extra = split_spec(text(v(r, 'I')))   # SAN '(24Active)' = 라이선스 칸, Rack PDU = PDU 칸
            it['data'] = {'spec': spec_t, **extra}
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


def _server_cols(v, ws, r, off, legacy=None):
    d = {k: v(r, col) for k, col in SERVER_COLS.items()}
    if legacy:   # 2024 양식: HBA·NIC(01·02)·GPU는 머리글로 찾은 칸에서 (2026-12-14)
        for key in ('hba', 'hba_qty', 'nic', 'nic_qty', 'gpu', 'gpu_qty'):
            d.pop(key, None)
        d['hbas'] = [p for p in (_port_part(ws, r, t) for t in legacy['hba']) if p]
        d['nics'] = [p for p in (_port_part(ws, r, t) for t in legacy['nic']) if p]
        g = legacy['gpu']
        gm = text(_cell_value(ws.cell(r, g[0]).value)) if g else ''
        d['gpus'] = [{'model': gm, 'qty': clean_num(num(ws.cell(r, g[1]).value)) if g[1] and num(ws.cell(r, g[1]).value) is not None else ''}] \
            if gm and gm != '-' else []
    # 단위: 칸 표시 형식 → 값에 붙은 글자('3.2TB') → 크기로 판단 (2026-12-21: 사람이 빈 Disk2 칸에 3.2를 적으면
    # 형식이 없어 GB로 읽혀 PPT의 3.2TB와 달라지고, 수정본 비교에서 반영이 빠지던 문제)
    for key, col in (('disk1', 'S'), ('disk2', 'W')):
        d[key], d[f'{key}_unit'] = _size_unit(ws.cell(r, column_index_from_string(col) + off), d.get(key))
    # 글자 칸에 숫자가 온 경우(2024 양식 메모리 '32' 등)는 글자로 (기준정보 코드 찾기·용량 계산이 글자를 기대, 2026-12-14)
    for key in ('os', 'cpu', 'mem', 'hba', 'nic', 'gpu', 'disk1_type', 'disk2_type'):
        if isinstance(d.get(key), (int, float)) and not isinstance(d.get(key), bool):
            d[key] = str(clean_num(d[key]))
    return d


def _sw_total_row(wb):
    sw = find_sheet(wb, SW_SHEET)
    if sw is None:
        return None
    ws = wb[sw]
    off = sw_offset(ws)
    for r in range(5, ws.max_row + 1):
        if '소계' in text(ws.cell(r, 2 + off).value):
            return r
    return None


def _unit_of(cell, default=''):
    """칸의 표시 형식에서 단위(TB/GB)를 읽는다. 값이 비었거나 단위가 없으면 default"""
    fmt = (cell.number_format or '').upper()
    for u in ('TB', 'GB'):
        if f'"{u}"' in fmt:
            return u
    return default


DISK_TB_BELOW = 100   # 단위를 모를 때: 100 미만은 TB(3.2·7.68), 이상은 GB(480·960·1920)
_SIZE_TEXT = re.compile(r'^\s*([0-9]+(?:\.[0-9]+)?)\s*(TB|GB|T|G)\s*$', re.I)


def _size_unit(cell, size):
    """디스크 크기 칸 → (크기, 단위). 표시 형식에 단위가 있으면 그것, '3.2TB'처럼 글자로 적었으면 숫자와 단위를 나누고,
    둘 다 없으면 크기로 정한다 (사람이 새로 적은 칸은 형식이 없음, 2026-12-21)"""
    u = _unit_of(cell, '')
    m = _SIZE_TEXT.match(size) if isinstance(size, str) else None
    if m:
        size = clean_num(float(m.group(1)))
        u = u or ('TB' if m.group(2).upper().startswith('T') else 'GB')
    if u:
        return size, u
    n = num(size)
    if n is None:
        return size, ''
    return size, 'TB' if n < DISK_TB_BELOW else 'GB'


def _storage_disk(v, r, size_cell, usable_cell=None):
    size, unit = _size_unit(size_cell, v(r, 'J'))
    d = {'type': text(v(r, 'H')), 'size': size, 'unit': unit or 'TB', 'count': v(r, 'K'),
         'ratio': v(r, 'L')}
    # usable(N)을 직접 넣은 줄 (2026-12-11): 가용율이 비었거나, 크기 × (개수 - 2) × 가용율과 다르면 usable을 입력값으로 읽음
    #   (같은 종류 묶음이면 가용율은 묶음 개수 합으로 계산되어 이 줄만으로는 맞지 않음) → 가용율은 거꾸로 계산
    u = num(v(r, 'N')) if usable_cell is not None else None
    if u is not None:
        unit = _unit_of(usable_cell, d['unit'])
        size, count, ratio = num(d['size']), num(d['count']), num(d['ratio'])
        expect = size * (count - 2) * ratio if None not in (size, count, ratio) else None
        u_same = u * {('TB', 'GB'): 1000, ('GB', 'TB'): 0.001}.get((unit.upper(), d['unit'].upper()), 1)
        if expect is None or abs(u_same - expect) > max(abs(expect) * 0.005, 0.01):
            d.update(usable_in=u, usable_unit=unit)
    return d


def _read_sw_sheet(wb, items, warnings):
    """SW-수량산정 시트에서 서버별 VM 수·코어 수·직접 입력 제품 수량을 장비명으로 찾아 넣는다"""
    sw = find_sheet(wb, SW_SHEET)
    if sw is None:
        return
    ws = wb[sw]
    servers = {}
    for it in items:
        if it['block'] == 'server' and it['name']:
            servers.setdefault(it['name'].strip().upper(), it)
    off = sw_offset(ws)
    # 무상 Linux 칸(ITAMS 엑셀) · RHEL 라이선스 칸 위치 (머리글 1~5행에서, 2026-12-14)
    free_c = rhel_c = None
    for c in range(1, ws.max_column + 1):
        h = ' '.join(text(ws.cell(rr, c).value) for rr in range(1, 6)).upper()
        if '무상' in h and 'LINUX' in h:
            free_c = c
        elif rhel_c is None and c >= SW_FIRST_COL + off - 1 and ('RED HAT' in h or 'REDHAT' in h or 'RHEL' in h):
            rhel_c = c
    moved = []
    for r in range(5, ws.max_row + 1):
        host = text(ws.cell(r, 4 + off).value)
        if not host or '소계' in text(ws.cell(r, 2 + off).value):
            continue
        it = servers.get(host.upper())
        if it is None:
            warnings.append(f"SW-수량산정 {r}행: 장비명 '{host}'을(를) 구매 사양에서 찾지 못해 건너뛰었습니다.")
            continue
        d = it['data']
        for key, col in (('vm_win', 7), ('vm_linux', 8), ('core', 9)):
            d[key] = _cell_value(ws.cell(r, col + off).value)
        if free_c:
            d['vm_free'] = _cell_value(ws.cell(r, free_c).value)
        elif num(d.get('vm_linux')) and (rhel_c is None or num(ws.cell(r, rhel_c).value) == 0):
            # RHEL 라이선스 칸이 없거나(2024 양식) 이 서버의 RHEL이 0인데 Linux VM이 있으면 무상 Linux(Ubuntu 등)로 봄
            d['vm_free'], d['vm_linux'] = d['vm_linux'], 0
            moved.append(host)
        for i, p in enumerate(SW_PRODUCTS):
            if p['rule'] == 'manual':
                n = num(ws.cell(r, SW_FIRST_COL + i + off).value)
                if n:
                    d['sw'][p['key']] = clean_num(n)
    if moved:
        warnings.append(f"SW-수량산정: RHEL 라이선스가 없는 Linux VM을 '무상 Linux'(Ubuntu·CentOS 등)로 넣었습니다 — {', '.join(moved)}. RHEL이면 화면에서 옮겨 주세요.")
