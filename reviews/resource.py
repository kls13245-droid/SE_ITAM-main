"""리소스 산정 편집 (구성도 편집 '리소스 산정' 탭, 2026-12-08)

엑셀 '리소스 산정' 시트의 서버 리소스 표(신규 서버만)를 ITAM 화면에서 채운다.
  - ITAM이 채우는 칸(호스트·CPU·코어·메모리·GPU)은 구매 사양으로 늘 다시 계산하고, 사람이 넣는 노란 칸만 저장한다.
  - VM 호스트는 VM GUEST 줄이 붙는다. 줄 수는 SW-수량산정 VM 수가 기본이고, 화면에서 더하거나 뺄 수 있다.
  - 저장 형식(ReviewDiagram kind='res'):
      {'rows': {'<구매 사양 줄 id>': {'host': {열: 값}, 'guests': [{열: 값}, ...]}}}
    'guests'가 없으면 기본 줄 수(빈 칸)로 만든다.
  - VM GUEST 이름(E열)은 PPT 엔진이 HW 구성도에 VM을 그릴 때 읽고, SW 아키텍처 탭의 VM 박스 기본값이 된다.
"""
import re

from .spec import text, num, clean_num

# (열, 화면 머리글, 종류) 종류: t=글, n=숫자, p=사용율(%)  — 엑셀 V2.1 배치와 같은 열
HOST_FIELDS = [
    ('C', '기준서버 HOST', 't'), ('I', '기준 Model & Qty', 't'), ('J', '기준 vCore', 'n'), ('K', '기준 Thread', 'n'),
    ('L', '기준 CPU Spec', 'n'), ('M', 'CPU Peak', 'p'), ('N', 'CPU AVG', 'p'),
    ('R', '신규 CPU Spec', 'n'), ('S', 'Hypervisor vCore', 'n'),
    ('W', '기준 메모리(GB)', 'n'), ('X', '메모리 Peak', 'p'), ('Y', '메모리 AVG', 'p'), ('AA', 'Hypervisor 메모리(GB)', 'n'),
]
GUEST_FIELDS = [
    ('E', 'VM 이름', 't'), ('C', '기준서버 HOST', 't'), ('I', '기준 Model & Qty', 't'), ('J', '기준 vCore', 'n'),
    ('K', '기준 Thread', 'n'), ('L', '기준 CPU Spec', 'n'), ('M', 'CPU Peak', 'p'), ('N', 'CPU AVG', 'p'),
    ('S', 'vCore', 'n'), ('W', '기준 메모리(GB)', 'n'), ('X', '메모리 Peak', 'p'), ('Y', '메모리 AVG', 'p'),
    ('AA', 'VM 메모리(GB)', 'n'),
]
HOST_KIND = {c: k for c, _, k in HOST_FIELDS}
GUEST_KIND = {c: k for c, _, k in GUEST_FIELDS}
VM_ONLY = ('S', 'AA')          # 호스트 줄에서 VM 호스트만 쓰는 칸 (하이퍼바이저 몫)
BM_ONLY = ('R',)               # 베어메탈만 쓰는 칸 (VM 호스트는 R도 VM vCore Spec 계산에 쓰므로 같이 둔다)
MAX_GUESTS = 64


def servers(items, master=None):
    """신규 서버 줄과 계산값 [(줄, 계산값)] — 엑셀 '리소스 산정' 시트와 같은 대상"""
    from . import spec
    if not items:
        return []
    calc = spec.compute(items, master)
    return [(it, c) for it, c in zip(items, calc['rows'])
            if it.get('block') == 'server' and c.get('origin') != 'existing']


def default_guests(c):
    return int(num(c.get('guest')) or 0) if c.get('vm') else 0


def rows(items, data=None, master=None, project_name=None):
    """화면용 줄: 자동값 + 저장값"""
    from . import spec
    saved = (data or {}).get('rows') or {}
    out = []
    for it, c in servers(items, master):
        d = it.get('data') or {}
        key = str(it.get('id'))
        s = saved.get(key) or {}
        cpu, cpu_qty = text(d.get('cpu')), clean_num(num(d.get('cpu_qty')))
        core = num(c['sw_used'].get('core'))
        gpus = spec.server_parts(d)['gpus']
        n = default_guests(c)
        guests = s.get('guests') if isinstance(s.get('guests'), list) else [{} for _ in range(max(n, 1) if c.get('vm') else 0)]
        score = master.cpu_score(cpu, cpu_qty) if master is not None and cpu else None   # SPEC CPU2017 점수 (2026-12-15)
        if score is not None:
            from catalog.spec_score import note as score_note
            score_text = score_note(None if score.get('no_data') else score)
        else:
            score_text = ''
        out.append({
            'key': key, 'host': spec._host_name(it), 'qty': clean_num(num(it.get('qty'))) or 1, 'vm': bool(c.get('vm')),
            'project': (project_name or {}).get(it.get('project'), ''), 'os': text(d.get('os')),
            'auto': {'O': f'{cpu} * {cpu_qty}' if cpu and cpu_qty else cpu, 'P': clean_num(core),
                     'Q': clean_num(core * 2) if core else None, 'Z': c.get('mem_total'),
                     'AJ': text(gpus[0].get('model')) if gpus else '', 'AK': clean_num(num(gpus[0].get('qty'))) if gpus else None,
                     'R': (score or {}).get('score'), 'R_note': score_text},
            'guest_auto': n, 'host_vals': s.get('host') or {}, 'guests': guests,
        })
    return out


def _value(kind, v):
    if v is None:
        return None
    if kind == 't':
        s = text(v)[:200]
        return s or None
    s = str(v).strip().replace('%', '').replace(',', '')
    if s == '':
        return None
    try:
        n = float(s)
    except ValueError:
        return None
    if not (0 <= n <= 10 ** 7):
        return None
    return clean_num(n)


def _clean_vals(raw, kinds):
    out = {}
    if isinstance(raw, dict):
        for col, kind in kinds.items():
            v = _value(kind, raw.get(col))
            if v is not None:
                out[col] = v
    return out


def clean_data(data, items=None):
    """저장값 검사: 아는 열만, 글 200자·숫자만. 구매 사양에 없는 줄·기본과 같은 빈 VM 줄은 버림"""
    if not isinstance(data, dict):
        raise ValueError('리소스 산정 값 형식이 잘못되었습니다.')
    calc = {str(it.get('id')): c for it, c in servers(items)} if items is not None else None
    out = {}
    for key, v in (data.get('rows') or {}).items():
        if not isinstance(v, dict) or not re.fullmatch(r'\d+', str(key)):
            continue
        if calc is not None and str(key) not in calc:
            continue
        e = {}
        host = _clean_vals(v.get('host'), HOST_KIND)
        if host:
            e['host'] = host
        if isinstance(v.get('guests'), list):
            guests = [_clean_vals(g, GUEST_KIND) for g in v['guests'][:MAX_GUESTS]]
            c = calc.get(str(key)) if calc is not None else None
            n = default_guests(c) if c else None
            is_default = c is not None and len(guests) == (max(n, 1) if c.get('vm') else 0) and not any(guests)
            if not is_default:
                e['guests'] = guests
        if e:
            out[str(key)] = e
    return {'rows': out} if out else {}


def guest_names(items, data):
    """구매 사양 줄 id → VM 이름 목록 (빈 이름 제외)"""
    out = {}
    for key, v in ((data or {}).get('rows') or {}).items():
        names = [text(g.get('E')) for g in v.get('guests') or [] if isinstance(g, dict) and text(g.get('E'))]
        if names:
            out[key] = names
    return out


def filled_count(data):
    n = 0
    for v in ((data or {}).get('rows') or {}).values():
        n += len(v.get('host') or {}) + sum(len(g) for g in v.get('guests') or [])
    return n


def put_values(ws, r, vals, kinds):
    """엑셀 줄에 저장값을 넣는다. 사용율(%)은 0.45처럼 넣고 % 서식"""
    for col, v in (vals or {}).items():
        kind = kinds.get(col)
        if kind is None or v in (None, ''):
            continue
        if kind == 'p':
            ws[f'{col}{r}'] = v / 100
            ws[f'{col}{r}'].number_format = '0.0%'   # 24.3%처럼 (2026-12-10)
        else:
            ws[f'{col}{r}'] = v
