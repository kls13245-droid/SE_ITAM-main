"""CIS 코드 갱신 (CIS 코드 관리 탭)

ITAMS의 품목 CIS 코드를 바깥 자료와 맞춰 본다. 바로 바꾸지 않고 비교표를 먼저 보여 주고, 고른 줄만 반영한다.
  - monday 'SE파트 - CIS코드 관리' 보드: 보드를 엑셀로 내보낸 파일을 올리거나, 서버에 monday API 토큰이 있으면 바로 읽는다.
  - 심의 PPT 비용 표의 CIS CODE: 심의건에 올린 원본 PPT(또는 새로 올린 PPT)의 코드로 'CIS 확인'(품목 없음)·빈 코드를 채운다.
반영하면 품목마다 출처(monday 보드 / 심의 PPT / 화면 입력 / 매크로 엑셀)와 기준일이 남고, 바뀐 내용은 변경 이력에 남는다.
"""
import io
import json
import os
import re
import urllib.request
from datetime import date, datetime

from django.db import transaction
from django.utils import timezone

from assets.services import ValidationError
from catalog.models import CpuSpec, MasterList, PartCode
from .spec import _code_key, norm_vendor

CIS_PATTERN = re.compile(r'^Q4\w{2}-\w+$')
CATEGORY_LABELS = dict(PartCode.CATEGORY_CHOICES)
CATEGORY_BY_LABEL = {v.upper(): k for k, v in PartCode.CATEGORY_CHOICES}
CATEGORY_BY_LABEL.update({'SOFTWARE': 'software', 'SW': 'software', 'HDD': 'disk', 'SSD': 'disk', 'WAR': 'warranty'})
SOURCE_LABELS = dict(PartCode.SOURCE_CHOICES)
MONDAY_BOARD_ID = os.environ.get('MONDAY_CIS_BOARD_ID', '9134237526')
MONDAY_URL = f'https://mirero-company.monday.com/boards/{MONDAY_BOARD_ID}'


def clean_cis(v):
    """CIS 코드 다듬기: 앞뒤·가운데 공백(전각 공백 포함) 없애고 대문자로"""
    return re.sub(r'[\s　]+', '', str(v or '')).upper()


def norm(s):
    """품목 이름 비교용: 대소문자·공백·기호 무시 (DL20 Gen11 = DL20_Gen11 = dl20gen11)"""
    return re.sub(r'[^0-9A-Z가-힣]', '', str(s or '').upper())


def norm_unit(s):
    """단위까지 무시 (SSD 480GB = SSD 480, DDR5 32GB = DDR5_32)"""
    return re.sub(r'(?<=\d)(GB|TB|G|T)', '', norm(s))


def toks(s):
    """낱말 단위 (단위 GB·TB는 뗌): 'NVIDIA L4' → ['NVIDIA', 'L4'], 'SSD 3.84TB' → ['SSD', '3.84']"""
    out = []
    for t in re.findall(r'[0-9A-Z가-힣.]+', str(s or '').upper().replace('_', ' ')):
        t = re.sub(r'(?<=\d)(GB|TB)$', '', t).strip('.')
        if t:
            out.append(t)
    return out


def contains(name, text):
    """품목 이름의 낱말이 글 안에 그대로 이어서 있는지 (L4 ⊂ 'NVIDIA L4', Xeon 6515P ⊂ 'Xeon 6515P (16C 2.3GHz)')"""
    n, t = toks(name), toks(text)
    return bool(n) and any(t[i:i + len(n)] == n for i in range(len(t) - len(n) + 1))


def category_from_label(v):
    s = str(v or '').strip()
    if s in CATEGORY_LABELS:
        return s
    return CATEGORY_BY_LABEL.get(s.upper(), '')


# ---------------------------------------------------------------------------
# 분류 추측 (분류가 비어 있는 품목에 처음 한 번 채울 때 / 새로 추가할 때)
# ---------------------------------------------------------------------------
_DISK = re.compile(r'^(UNITY\s*|넷앱\s*|U\.3\s*)?(SSD|SAS|SATA|NVME|NL-?SAS|HDD|M\.2)\b', re.I)
_SW = re.compile(r'WINDOWS|REDHAT|RHEL|UBUNTU|LINUX|ORACLE|MSSQL|SQL\s*SERVER|VSPHERE|VCENTER|ROSE|TIBERO|VMWARE', re.I)


def list_index():
    """선택 목록 값 → 목록 이름들 (대문자 비교)"""
    idx = {}
    for m in MasterList.objects.all():
        for v in m.values or []:
            idx.setdefault(norm(v), []).append(m.name)
    for c in CpuSpec.objects.all():
        idx.setdefault(norm(c.name), []).append('List_CPU')
    return idx


def guess_category(name, key='', idx=None):
    n, k = str(name or ''), str(key or '')
    up = (n + ' ' + k).upper()
    if k.upper().endswith('_WAR') or re.search(r'\bWAR\b|WARRANTY|PROSUPPORT', up):
        return 'warranty'
    words = n.split()
    names = []
    for i in range(len(words), 0, -1):   # 'APMI ADC-R 1.0' → 'APMI ADC-R' (뒤의 버전·에디션을 떼고 다시)
        names += (idx or {}).get(norm(' '.join(words[:i])), [])
        if names:
            break
    for ln in names:
        if ln == '제조사_서버' or ln.startswith('서버모델_'):
            return 'server'
        if ln.startswith('스토리지모델_'):
            return 'storage'
        if ln.startswith('List_') or ln.upper() == 'CPU':
            return 'cpu'
        if ln.upper() == 'MEMORY':
            return 'memory'
        if ln.upper().startswith('GPU'):
            return 'gpu'
        if ln.startswith('SW_미래로'):
            return 'mirero'
        if ln == 'OS' or ln.startswith('SW_'):
            return 'software'
        if ln.startswith('모델_'):
            return 'etc'
    if _DISK.search(n):
        return 'disk'
    if re.search(r'^DDR\d', n, re.I):
        return 'memory'
    if re.search(r'XEON|EPYC', n, re.I):
        return 'cpu'
    if re.search(r'NVIDIA|RTX|\bA\d{2}\b|\bL4', n, re.I):
        return 'gpu'
    if _SW.search(n):
        return 'software'
    return ''


def fill_categories():
    """분류가 빈 품목에 추측한 분류를 채운다 (변경 이력에 '분류 자동 채움'으로 남음). 채운 개수를 돌려준다"""
    idx = list_index()
    n = 0
    for p in PartCode.objects.filter(category=''):
        cat = guess_category(p.name, p.key, idx)
        if cat:
            p.category = cat
            p._change_reason = '분류 자동 채움'
            p.save()
            n += 1
    return n


# ---------------------------------------------------------------------------
# monday 보드 읽기
# ---------------------------------------------------------------------------
HEADERS = {
    'name': ('NAME', '품목', '이름', '항목'),
    'cis': ('CODE', 'CIS코드', 'CISCODE', 'CIS'),
    'vendor': ('벤더', '제조사', 'VENDOR'),
    'date': ('업데이트날짜', '기준일', '출처기준일', 'DATE'),
    'status': ('상태', 'MONDAY상태', 'STATUS'),
    'note': ('비고', 'NOTE'),
    'group': ('분류', '그룹', 'GROUP'),
    'item_id': ('ITEMID', 'MONDAY품목번호', '품목번호'),
}


def _cell(v):
    if v is None:
        return ''
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _header_map(row):
    keys = [re.sub(r'\s+', '', c).upper() for c in row]
    out = {}
    for field, names in HEADERS.items():
        for i, k in enumerate(keys):
            if k in names and field not in out:
                out[field] = i
    return out if 'name' in out and 'cis' in out else None


def parse_board_excel(data):
    """monday 보드를 '엑셀로 내보내기' 한 파일 (또는 ITAMS CIS 코드 내려받기 파일) → 줄 목록

    monday 내보내기: 보드 이름 → [그룹 이름 줄, 머리글 줄(Name·벤더·CODE…), 품목 줄…] 이 그룹마다 반복된다.
    하위 아이템 줄은 A열이 비어 있어 건너뛴다."""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception as e:
        raise ValidationError(f'엑셀 파일을 열 수 없습니다. ({type(e).__name__})')
    rows = []
    for ws in wb.worksheets:
        head, group, prev = None, '', []
        for raw in ws.iter_rows(values_only=True):
            r = [_cell(v) for v in raw]
            filled = [c for c in r if c]
            if not filled:
                prev = r
                continue
            h = _header_map(r)
            if h:
                head = h
                pf = [c for c in prev if c]
                group = pf[0] if len(pf) == 1 else ''
                prev = r
                continue
            prev = r
            if head is None or not r[0] or r[0] == 'Subitems':
                continue
            get = lambda f: r[head[f]] if f in head and head[f] < len(r) else ''  # noqa: E731
            if len(filled) == 1 and not get('cis'):   # 다음 그룹 이름 줄
                continue
            rows.append({'name': r[head['name']], 'cis': clean_cis(get('cis')), 'vendor': get('vendor'),
                         'date': get('date')[:10], 'status': get('status'), 'note': get('note'),
                         'group': get('group') or group, 'item_id': get('item_id')})
    if not rows:
        raise ValidationError("품목을 찾지 못했습니다. monday 보드에서 '엑셀로 내보내기' 한 파일인지 확인해 주세요. "
                              "(머리글에 Name·CODE 칸이 있어야 합니다)")
    return rows


def monday_token():
    return os.environ.get('MONDAY_API_TOKEN', '').strip()


def fetch_board_api():
    """monday API로 보드를 바로 읽는다 (서버 환경 변수 MONDAY_API_TOKEN 이 있을 때만)"""
    token = monday_token()
    if not token:
        raise ValidationError('서버에 monday API 토큰(MONDAY_API_TOKEN)이 없어 바로 읽을 수 없습니다. 보드를 엑셀로 내보내 올려 주세요.')
    query = '''query ($b: [ID!]) { boards(ids: $b) { columns { id title }
      items_page(limit: 500) { items { id name group { title } column_values { id text } } } } }'''
    req = urllib.request.Request('https://api.monday.com/v2', method='POST',
                                 data=json.dumps({'query': query, 'variables': {'b': [MONDAY_BOARD_ID]}}).encode(),
                                 headers={'Authorization': token, 'Content-Type': 'application/json', 'API-Version': '2024-10'})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            data = json.loads(res.read().decode())
    except Exception as e:
        raise ValidationError(f'monday에 연결하지 못했습니다. ({type(e).__name__}) 보드를 엑셀로 내보내 올려 주세요.')
    if data.get('errors') or not (data.get('data') or {}).get('boards'):
        raise ValidationError('monday 보드를 읽지 못했습니다. 토큰 권한과 보드 번호를 확인해 주세요.')
    board = data['data']['boards'][0]
    col = _header_map([c['title'] for c in board['columns']]) or {}
    ids = [c['id'] for c in board['columns']]
    rows = []
    for it in board['items_page']['items']:
        vals = {c['id']: (c['text'] or '') for c in it['column_values']}
        get = lambda f: vals.get(ids[col[f]], '') if f in col else ''  # noqa: E731
        rows.append({'name': it['name'], 'cis': clean_cis(get('cis')), 'vendor': get('vendor'),
                     'date': get('date')[:10], 'status': get('status'), 'note': get('note'),
                     'group': (it.get('group') or {}).get('title', ''), 'item_id': str(it['id'])})
    return rows


# ---------------------------------------------------------------------------
# 비교
# ---------------------------------------------------------------------------
# 벤더마다 CIS가 다른 분류 (같은 품목에 벤더별 줄을 따로 둠)
VENDOR_CATS = ('disk', 'memory')


def code_dict(p):
    return {'id': p.id, 'name': p.name, 'key': p.key, 'cis_code': p.cis_code, 'category': p.category,
            'vendor': p.vendor, 'usage': p.usage, 'monday_status': p.monday_status}


def _pick(cands, vendor, usage=''):
    """같은 품목 줄들 중: 같은 벤더 줄, 없으면 공통 줄 → (줄, 같은 벤더인지).
    usage: 심의 줄의 용도(server·storage). 그 용도 줄 → 용도 공통 줄 순, 다른 용도 줄은 쓰지 않는다.
    용도를 모르면(monday 보드) 용도 공통 줄을 먼저 본다"""
    v = norm_vendor(vendor)
    if usage:
        cands = [p for p in cands if p.usage in ('', usage)]
    order = sorted(cands, key=lambda p: (p.usage != usage, p.usage))
    same = next((p for p in order if v and norm_vendor(p.vendor) == v), None)
    if same:
        return same, True
    common = next((p for p in order if not p.vendor), None)
    return common, False


def _usage_unclear(cur, cands):
    """monday 보드에는 용도가 없어, 서버용·스토리지용으로 나눈 품목은 어느 줄인지 정할 수 없다"""
    return bool(cur and cur.usage and
                sum(1 for p in cands if norm_vendor(p.vendor) == norm_vendor(cur.vendor)) > 1)


def _finder():
    """이름으로 ITAMS 품목 찾기: 이름·이름 관리자 이름 → (그래도 없으면) 단위 무시하고 하나만 맞을 때"""
    codes = list(PartCode.objects.all())
    exact, loose = {}, {}
    for p in codes:
        for k in {norm(p.name), norm(p.key[5:] if p.key.lower().startswith('code_') else p.key)}:
            if k:
                exact.setdefault(k, p)
        for k in {norm_unit(p.name), norm_unit(p.key[5:])}:
            if k:
                loose.setdefault(k, set()).add(p)

    groups = {}
    for p in codes:
        groups.setdefault((norm(p.name), p.key.upper()), []).append(p)

    def find(name):
        p = exact.get(norm(name))
        if not p:
            hits = loose.get(norm_unit(name)) or set()
            hits = {(norm(h.name), h.key.upper()) for h in hits}
            if len(hits) != 1:
                return None
            p = groups[next(iter(hits))][0]
        return p

    def find_all(name):
        """같은 품목(이름·이름 관리자 이름)의 벤더별 줄 전부"""
        p = find(name)
        return groups.get((norm(p.name), p.key.upper()), [p]) if p else []
    find.all = find_all
    return codes, find


def _decide(cur, cis):
    """이미 있는 품목과 새 코드 → 할 일"""
    have = clean_cis(cur.cis_code)
    if not cis:
        return 'nocode'
    if have == cis:
        return 'same'
    if not have or not CIS_PATTERN.match(have):
        return 'fill'
    return 'update'


def compare_board(rows):
    """monday 보드 줄 ↔ ITAMS 품목.
    action: same(같음) / fill(ITAMS가 비어 있음 → 채움) / update(코드 다름) / add(ITAMS에 없음) /
            conflict(같은 품목이 보드에 여러 줄, 코드가 서로 다름) / nocode(보드에 코드 없음)
    checked: 처음에 골라 둘지 (채움·분류만 다름은 고름, 코드 다름·추가는 직접 고르게 둠)"""
    codes, find = _finder()
    idx = list_index()
    by_target = {}
    out = []
    for i, r in enumerate(rows):
        cands = find.all(r['name'])
        cat = category_from_label(r.get('group')) or guess_category(r['name'], '', idx)
        vendor = r.get('vendor', '')
        cur, same_vendor = _pick(cands, vendor)
        e = {'row': i, 'name': r['name'], 'cis': r['cis'], 'category': cat, 'vendor': vendor,
             'date': r.get('date', ''), 'status': r.get('status', ''), 'note': r.get('note', ''),
             'item_id': r.get('item_id', ''), 'target_vendor': '', 'match': None}
        base = cur or (cands[0] if cands else None)
        if base and vendor and not same_vendor and (cat in VENDOR_CATS or not cur):
            # DISK·메모리: 공통 줄이 있어도 벤더별 줄을 따로 추가 (같은 용량이라도 벤더마다 코드가 다름)
            e.update({'name': base.name, 'key': base.key, 'board_name': r['name'], 'target_vendor': vendor,
                      'base': code_dict(base), 'action': 'add' if r['cis'] else 'nocode', 'vendor_add': True})
            e['meta'] = False
            by_target.setdefault((base.key.upper(), norm_vendor(vendor)), []).append(e)
        elif cur:
            e['match'] = code_dict(cur)
            e['action'] = _decide(cur, r['cis'])
            if _usage_unclear(cur, cands) and e['action'] in ('fill', 'update'):
                e['action'] = 'conflict'
            e['meta'] = cur.category != cat or cur.monday_status != e['status']
            by_target.setdefault(cur.id, []).append(e)
        else:
            e['action'] = 'add' if r['cis'] else 'nocode'
            e['target_vendor'] = vendor if cat in VENDOR_CATS else ''
            e['meta'] = False
        out.append(e)
    for es in by_target.values():
        if len({e['cis'] for e in es if e['cis']}) > 1:
            for e in es:
                if e['action'] != 'nocode':
                    e['action'] = 'conflict'
    for e in out:   # CIS 형식이 아닌 코드(예: Q730-…)는 확정될 때까지 반영하지 않음
        if e['cis'] and not CIS_PATTERN.match(e['cis']):
            e['action'] = 'badcode'
    for e in out:
        e['checked'] = e['action'] == 'fill' or (e['action'] == 'same' and e['meta']) \
            or (bool(e.get('vendor_add')) and e['action'] == 'add')
    _missing_targets(out, lambda e: e['name'], idx)
    matched = {(e['match'] or e.get('base') or {}).get('id') for e in out}
    only_itam = [code_dict(p) for p in codes if p.id not in matched]
    return {'rows': out, 'only_itam': only_itam, 'board_url': MONDAY_URL, 'summary': _summary(out)}


def _missing_targets(out, text_of, idx):
    """심의건에서 'CIS 확인'(품목 없음)인 품목을 비교 줄과 이름으로 맞춰, 그 품목 이름·이름 관리자 이름으로 추가하게 바꾼다.
    (monday 'NVIDIA L4' → 심의건이 찾는 'L4' / code_L4). 이름이 똑같으면 골라 두고, 낱말만 겹치면 확인하게 둔다."""
    from .services import missing_codes
    for m in missing_codes():
        cands = [e for e in out if e['action'] == 'add' and not e.get('key') and e['cis']]
        hit = next((e for e in cands if norm_unit(text_of(e)) == norm_unit(m['name'])), None)
        exact = hit is not None
        if not hit:
            hits = [e for e in cands if contains(m['name'], text_of(e))]
            hit = hits[0] if len(hits) == 1 else None
        if hit:
            cat = hit['category'] or guess_category(m['name'], m['key'], idx)
            hit.update({'board_name': hit['name'], 'name': m['name'], 'key': m['key'], 'missing': True,
                        'loose': not exact, 'checked': exact, 'category': cat,
                        'target_vendor': (hit.get('vendor') or m.get('vendor') or '') if cat in VENDOR_CATS else '',
                        'cases': [c['title'] for c in m['cases']]})


def _summary(rows):
    s = {}
    for e in rows:
        s[e['action']] = s.get(e['action'], 0) + 1
    return s


def ppt_cost_rows(data):
    """PPT 비용 표에서 CIS CODE가 있는 줄 [{text, prod, spec, cis}]"""
    from .ppt_read import _iter_shapes, _kind_of, _table_rows, cost_groups
    from pptx import Presentation
    try:
        prs = Presentation(io.BytesIO(data))
    except Exception as e:
        raise ValidationError(f'PPT 파일을 열 수 없습니다. 회사 보안(DRM)이 걸려 있으면 해제한 뒤 다시 올려 주세요. ({type(e).__name__})')
    tables = []
    for slide in prs.slides:
        for sh, *_ in _iter_shapes(slide.shapes):
            if getattr(sh, 'has_table', False):
                rows = _table_rows(sh.table)
                if _kind_of(rows) == 'cost':
                    tables.append(rows)
    if not tables:
        raise ValidationError('PPT에서 비용 내역 표를 찾지 못했습니다.')
    out = []
    for g in cost_groups(tables):
        for r in g['rows']:
            cis = clean_cis(r['cis'])
            if CIS_PATTERN.match(cis):
                out.append({'prod': r['prod'], 'spec': r['spec'], 'cis': cis, 'eq': g['eq'],
                            'text': ' '.join(x for x in (r['prod'], r['spec']) if x)})
    return out


def _ppt_match(name, rows):
    """품목 이름 ↔ PPT 줄 (제품명+사양 / 제품명 / 사양 / 사양+제품명 중 하나가 같으면)"""
    n, nu = norm(name), norm_unit(name)
    for r in rows:
        cands = {norm(r['prod'] + r['spec']), norm(r['prod']), norm(r['spec']), norm(r['spec'] + r['prod'])}
        if n in cands - {''}:
            return r
    for r in rows:
        cands = {norm_unit(r['prod'] + r['spec']), norm_unit(r['prod']), norm_unit(r['spec'])}
        if nu in cands - {''}:
            return r
    # 낱말이 이어서 들어 있으면 (사양 'Xeon 6515P (16C 2.3GHz)', 'NVIDIA L4') — 한 줄만 맞을 때
    hits = [r for r in rows if contains(name, r['spec']) or contains(name, r['prod'])]
    if len(hits) == 1 or (hits and len({r['cis'] for r in hits}) == 1):
        r = hits[0]
        r.setdefault('loose_for', set()).add(name)
        return r
    return None


def _target(e):
    """반영했을 때 바뀌는 품목 줄: 이미 있는 품목 id 또는 (이름 관리자 이름, 벤더)"""
    return e['match']['id'] if e['match'] else (e['key'].upper(), norm_vendor(e.get('target_vendor', '')))


def _one_per_target(rows):
    """같은 품목이 되는 줄은 하나로 합친다. DELL·HPE 서버가 같은 GPU를 쓰면 같은 품목 줄이 두 번 나와
    반영할 때 '이미 있습니다'로 전부 취소되던 것 (2026-12-22). 코드가 서로 다르면 둘 다 두고 고르게 한다"""
    groups = {}
    for e in rows:
        groups.setdefault(_target(e), []).append(e)
    out = []
    for es in groups.values():
        by_cis = {}
        for e in es:
            k = by_cis.setdefault(e['cis'], e)
            if k is not e and k.get('loose') and not e.get('loose'):
                by_cis[e['cis']] = e
        if len(by_cis) > 1:
            for e in by_cis.values():
                e.update(action='conflict', checked=False)
        out += by_cis.values()
    from .master_edit import unit_name
    for i, e in enumerate(out):
        e['row'], e['unit_name'] = i, unit_name(e['name'], e['category'])
    return out


def case_ppt_rows(case):
    """심의건 원본 PPT의 비용 표 CIS 줄. 화면을 열 때마다 PPT를 다시 읽지 않도록 파일별로 기억해 둔다"""
    import hashlib
    from django.core.cache import cache
    name = case.source_ppt.name
    try:
        key = 'cis-ppt:' + hashlib.md5(f'{name}|{case.source_ppt.size}'.encode()).hexdigest()
    except OSError:
        raise ValidationError('원본 PPT 파일을 찾을 수 없습니다.')
    hit = cache.get(key)
    if hit is None:
        with case.source_ppt.open('rb') as f:
            data = f.read()
        try:
            hit = {'rows': ppt_cost_rows(data)}
        except ValidationError as e:
            hit = {'error': str(e)}
        cache.set(key, hit, 24 * 3600)
    if 'error' in hit:
        raise ValidationError(hit['error'])
    return [dict(r) for r in hit['rows']]


def compare_all_ppt():
    """원본 PPT가 있는 모든 심의건을 한 번에 비교해 '품목 없음'·빈 코드 중 채울 수 있는 것만 모은다 (2026-12-22).
    rows: 채울 수 있는 줄 / unresolved: 채울 수 없는 '품목 없음' 품목과 이유"""
    from .models import ReviewCase
    from .services import missing_codes
    missing = missing_codes()
    rows, errors, with_ppt = [], {}, set()
    for case in ReviewCase.objects.exclude(source_ppt='').exclude(source_ppt=None).prefetch_related('spec_items').order_by('-id'):
        with_ppt.add(case.id)
        try:
            res = compare_ppt(case)
        except ValidationError as e:
            errors[case.id] = str(e)
            continue
        for e in res['rows']:
            blank_base = not ((e.get('base') or {}).get('cis_code') or '').strip()
            if e['action'] == 'fill' or (e['action'] in ('add', 'conflict') and not e['match'] and blank_base):
                e.update(case_title=case.title or f'#{case.id}', file_name=res['file_name'])
                rows.append(e)
    rows = _one_per_target(rows)
    done = {_target(e) for e in rows}
    unresolved = []
    for m in missing:
        if (m['key'].upper(), norm_vendor(m['vendor'])) in done:
            continue
        ids = [c['id'] for c in m['cases']]
        err = next((errors[i] for i in ids if i in errors), '')
        reason = err or ('PPT 비용 표에 이 품목의 CIS가 없음' if any(i in with_ppt for i in ids) else '올린 원본 PPT가 없는 심의건')
        unresolved.append({'name': m['name'], 'key': m['key'], 'vendor': m['vendor'], 'reason': reason,
                           'cases': [c['title'] for c in m['cases']]})
    return {'rows': rows, 'unresolved': unresolved, 'ppt_only': [], 'file_name': '', 'summary': _summary(rows)}


def compare_ppt(case=None, data=None, file_name=''):
    """심의 PPT 비용 표 CIS ↔ 심의건이 찾는 품목 CIS.
    심의건 구매 사양을 계산하면서 찾은 품목(code_*)마다 PPT 줄을 이름으로 맞춰 본다.
      add: ITAMS에 품목이 없음(심의건 'CIS 확인') → PPT 코드로 품목 추가
      fill: 품목은 있는데 코드가 빔 / update: 코드가 다름 / same: 같음"""
    from . import spec
    from .services import case_items
    if data is None:
        if not case or not case.source_ppt:
            raise ValidationError('이 심의건에는 올린 원본 PPT가 없습니다. PPT 파일을 골라 주세요.')
        file_name = case.source_ppt_name or os.path.basename(case.source_ppt.name)
        ppt = case_ppt_rows(case)
    else:
        ppt = ppt_cost_rows(data)
    master = spec.Master.from_db()
    if case is not None:
        items = case_items(case)
        if items:
            spec.compute(items, master)
    by_key = {}
    for p in PartCode.objects.exclude(key=''):
        by_key.setdefault(p.key.upper(), []).append(p)
    idx = list_index()
    out, used = [], set()
    for (k, _v, usage), (name, key, value, vendor) in sorted(master.seen.items()):
        r = _ppt_match(name, ppt)
        if not r:
            continue
        used.add(id(r))
        cur, same_vendor = _pick(by_key.get(k, []), vendor, usage)
        cat = cur.category if cur and cur.category else guess_category(name, key, idx)
        e = {'row': len(out), 'name': name, 'key': key, 'cis': r['cis'], 'ppt_text': r['text'], 'ppt_eq': r['eq'],
             'category': cat, 'vendor': vendor, 'target_vendor': '', 'match': code_dict(cur) if cur else None}
        e['loose'] = name in r.get('loose_for', ())   # 이름이 똑같지 않고 낱말만 겹침 → 확인하고 고르게
        e['missing'] = cur is None
        if cur and vendor and not same_vendor and cat in VENDOR_CATS and clean_cis(cur.cis_code) != r['cis']:
            # DISK·메모리: 공통 줄과 코드가 다르면 이 벤더 줄을 따로 추가
            e.update({'match': None, 'base': code_dict(cur), 'target_vendor': vendor, 'action': 'add', 'vendor_add': True})
            e['checked'] = not cur.cis_code.strip() and not e['loose']
        else:
            e['action'] = _decide(cur, r['cis']) if cur else 'add'
            if not cur and cat in VENDOR_CATS:
                e['target_vendor'] = vendor
            e['checked'] = e['action'] in ('add', 'fill') and not e['loose']
        out.append(e)
    out = _one_per_target(out)
    # DISK·메모리는 벤더마다 코드가 다른데 PPT 줄에는 어느 벤더 것인지 확실하지 않다.
    # 한 심의건에서 같은 품목을 두 벤더가 쓰면 엉뚱한 코드가 들어갈 수 있어 자동으로 고르지 않는다 (2026-12-22)
    makers = {}
    for (k, v, _u) in master.seen:
        makers.setdefault(k, set()).add(v)
    for e in out:
        if e['category'] in VENDOR_CATS and len(makers.get(e['key'].upper(), ())) > 1 and e['action'] in ('add', 'fill'):
            e.update(loose=True, vendor_check=True, checked=False)
    if case is None:   # 심의건 없이 PPT만 올렸을 때: PPT 줄마다 같은 이름의 품목을 찾아 본다
        _, find = _finder()
        for r in ppt:
            cur = find(r['text']) or find(r['prod']) or (find(r['spec']) if r['spec'] else None)
            if not cur:
                continue
            used.add(id(r))
            e = {'row': len(out), 'name': cur.name, 'key': cur.key, 'cis': r['cis'], 'ppt_text': r['text'], 'ppt_eq': r['eq'],
                 'category': cur.category or guess_category(cur.name, cur.key, idx), 'match': code_dict(cur),
                 'action': _decide(cur, r['cis'])}
            e['checked'] = e['action'] == 'fill'
            out.append(e)
    rest = [{'text': r['text'], 'cis': r['cis'], 'eq': r['eq']} for r in ppt if id(r) not in used]
    return {'rows': out, 'ppt_only': rest, 'file_name': file_name, 'summary': _summary(out)}


# ---------------------------------------------------------------------------
# 반영
# ---------------------------------------------------------------------------
def _date(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


@transaction.atomic
def apply(rows, source, source_note=''):
    """비교표에서 고른 줄 반영. rows: [{action, match_id?, name, key?, cis, category, date?, status?, item_id?, note?}]
    코드가 같은 줄은 분류·monday 상태만 맞춘다(출처는 그대로)."""
    from . import master_edit
    if source not in ('monday', 'ppt'):
        raise ValidationError('반영할 출처가 올바르지 않습니다.')
    if not isinstance(rows, list) or not rows:
        raise ValidationError('반영할 줄을 골라 주세요.')
    reason = {'monday': 'monday 보드 반영', 'ppt': '심의 PPT CIS 반영'}[source]
    today = timezone.localdate()
    done = {'added': 0, 'updated': 0, 'meta': 0}
    seen_targets = set()
    for r in rows:
        cis = clean_cis(r.get('cis'))
        if cis and not CIS_PATTERN.match(cis):
            raise ValidationError(f"'{r.get('name')}' CIS 코드 '{cis}' 형식이 올바르지 않습니다. (예: Q430-123456)")
        cat = category_from_label(r.get('category'))
        extra = {'monday_item_id': str(r.get('item_id') or '')[:30], 'monday_status': str(r.get('status') or '')[:20]} \
            if source == 'monday' else {}
        note = str(r.get('file_name') or '') or source_note or ((r.get('board_name') or r.get('name')) if source == 'monday' else '')
        src_date = (_date(r.get('date')) or today) if source == 'monday' else today
        if r.get('match_id'):
            p = PartCode.objects.select_for_update().get(id=r['match_id'])
            if p.id in seen_targets:
                raise ValidationError(f"'{p.name}' 품목을 두 줄 이상 골랐습니다. 한 줄만 골라 주세요.")
            seen_targets.add(p.id)
            code_changed = bool(cis) and clean_cis(p.cis_code) != cis
            if code_changed:
                p.cis_code = cis
                p.verify = ''   # 새 코드는 다시 확인
                p.source, p.source_note, p.source_date = source, note[:255], src_date
                done['updated'] += 1
            elif source == 'monday' and p.source == 'monday':
                p.source_date = src_date
            if cat:
                p.category = cat
            for f, v in extra.items():
                setattr(p, f, v)
            if not code_changed:
                done['meta'] += 1
            p._change_reason = reason
            p.save()
        else:
            p = master_edit.save_code({'name': r.get('name'), 'key': r.get('key') or '', 'cis_code': cis,
                                       'vendor': r.get('vendor') or '', 'category': cat}, source=source, reason=reason)
            p.category = cat or guess_category(p.name, p.key, list_index())
            p.source_note, p.source_date = note[:255], src_date
            for f, v in extra.items():
                setattr(p, f, v)
            p._change_reason = reason
            p.save()
            done['added'] += 1
    return done


# ---------------------------------------------------------------------------
# 내려받기
# ---------------------------------------------------------------------------
def codes_excel():
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'CIS 코드'
    from .master_edit import unit_name
    head = ['분류', '품목', '벤더', 'CIS 코드', '단위 붙인 이름', '이름 관리자 이름', 'CIS 출처', '출처 메모', '출처 기준일',
            'monday 상태', '최근 수정', 'ETC 구분', 'Spec', '용도', '확인 상태', '고객사 등록명']
    ws.append(head)
    from .cis_info import Info
    info, subs = Info(), dict(PartCode.SUBTYPE_CHOICES)
    order = {k: i for i, (k, _) in enumerate(PartCode.CATEGORY_CHOICES)}
    for p in sorted(PartCode.objects.all(), key=lambda p: (order.get(p.category, 99), p.name.upper(), p.vendor.upper())):
        ws.append([CATEGORY_LABELS.get(p.category, ''), p.name, p.vendor, p.cis_code, unit_name(p.name, p.category), p.key,
                   SOURCE_LABELS.get(p.source, ''),
                   p.source_note, p.source_date.isoformat() if p.source_date else '', p.monday_status,
                   timezone.localtime(p.updated_at).strftime('%Y-%m-%d %H:%M') if p.updated_at else '',
                   subs.get(info.subtype(p.name, p.category, p.subtype), ''), info.spec(p.name, p.category),
                   p.get_usage_display() if p.usage else '', p.get_verify_display() if p.verify else '', p.customer_name])
    fill = PatternFill('solid', fgColor='DDEBF7')
    for c in ws[1]:
        c.font, c.fill, c.alignment = Font(bold=True), fill, Alignment(horizontal='center')
    for col, w in zip('ABCDEFGHIJKLMNOP', (11, 36, 13, 16, 20, 34, 13, 30, 12, 11, 17, 11, 34, 10, 11, 30)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    for sheet in wb.worksheets:   # 눈금선 끄기
        sheet.sheet_view.showGridLines = False
    wb.save(buf)
    return buf.getvalue()


def auto_fill_from_ppt(case, data, file_name=''):
    """PPT로 심의건을 만들거나 구매 사양을 다시 가져올 때: PPT 비용 표 CIS로
    CIS 코드 관리에 없는 품목은 추가, 코드가 빈 품목은 채운다. 이름이 똑같은 줄만, 이미 있는 코드는 바꾸지 않는다.
    채운 품목 이름 목록을 돌려준다 (실패해도 가져오기는 막지 않음)."""
    try:
        res = compare_ppt(case, data, file_name)
    except ValidationError:
        return []
    rows = [{'match_id': e['match']['id'] if e['match'] else None, 'name': e['name'], 'key': e['key'],
             'cis': e['cis'], 'category': e['category'], 'vendor': e.get('target_vendor', '')}
            for e in res['rows'] if e['action'] in ('add', 'fill') and not e.get('loose')]
    if not rows:
        return []
    apply(rows, 'ppt', file_name)
    return [r['name'] for r in rows]


RESULT_LABELS = {'same': '같음', 'fill': 'ITAMS 비어 있음 → 채움', 'update': '코드 다름', 'add': 'ITAMS에 없음 → 추가',
                 'conflict': '같은 품목 여러 줄 (코드 다름)', 'nocode': 'monday에 코드 없음',
                 'badcode': 'CIS 형식 아님 → 제외'}


def compare_excel(res):
    """monday 비교 결과 엑셀: 분류·벤더·monday 품목·monday CIS·상태·ITAMS 품목·ITAMS CIS·결과·할 일 + monday에 없는 ITAMS 품목"""
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    from .master_edit import unit_name
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'monday 비교'
    ws.append(['분류', '벤더', 'monday 품목', 'monday CIS', 'monday 상태', 'monday 업데이트', 'ITAMS 품목', 'ITAMS 벤더',
               'ITAMS CIS', '결과', '할 일', 'monday 비고'])
    todo = {'same': '', 'fill': 'ITAMS에 채우기', 'update': '어느 쪽이 맞는지 확인 후 반영', 'add': 'ITAMS에 추가할지 확인',
            'conflict': 'monday 줄 중 맞는 것 고르기', 'nocode': 'monday에 CIS 입력 필요',
            'badcode': 'monday에서 코드 확정 후 다시 비교'}
    colors = {'fill': 'E2EFDA', 'update': 'FFF2CC', 'add': 'DDEBF7', 'conflict': 'F8CBAD', 'nocode': 'EDEDED'}
    for e in res['rows']:
        cur = e.get('match') or e.get('base') or {}
        result = f"{e['target_vendor']} 벤더 줄 추가" if e.get('vendor_add') and e['action'] == 'add' \
            else RESULT_LABELS.get(e['action'], e['action'])
        ws.append([CATEGORY_LABELS.get(e['category'], ''), e.get('vendor', ''), e.get('board_name') or e['name'], e['cis'],
                   e.get('status', ''), e.get('date', ''), (e['name'] if e.get('missing') or e.get('vendor_add') else cur.get('name', '')),
                   (e.get('target_vendor') if e.get('vendor_add') else cur.get('vendor', '')) or '',
                   cur.get('cis_code', '') if not e.get('missing') else '', result,
                   todo.get(e['action'], '') + (' (심의건 CIS 확인 품목)' if e.get('missing') else ''), e.get('note', '')])
        if e['action'] in colors:
            for c in ws[ws.max_row][9:11]:
                c.fill = PatternFill('solid', fgColor=colors[e['action']])
    for p in res.get('only_itam', []):
        ws.append([CATEGORY_LABELS.get(p.get('category'), ''), '', '', '', '', '', p['name'], p.get('vendor', ''),
                   p['cis_code'], 'monday에 없음', 'monday에 올릴지 확인 (이름이 달라 못 맞춘 것일 수도)', ''])
        for c in ws[ws.max_row][9:11]:
            c.fill = PatternFill('solid', fgColor='FCE4D6')
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill('solid', fgColor='D9D9D9')
    for col, w in zip('ABCDEFGHIJKL', (10, 13, 30, 15, 9, 12, 30, 11, 15, 28, 36, 28)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    for sheet in wb.worksheets:   # 눈금선 끄기
        sheet.sheet_view.showGridLines = False
    wb.save(buf)
    return buf.getvalue()
