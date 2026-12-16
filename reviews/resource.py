"""리소스 산정 편집 (구성도 편집 '리소스 산정' 탭, 2026-12-08)

엑셀 '리소스 산정' 시트의 서버 리소스 표(신규 서버만)를 ITAM 화면에서 채운다.
  - ITAM이 채우는 칸(호스트·CPU·코어·메모리·GPU)은 구매 사양으로 늘 다시 계산하고, 사람이 넣는 노란 칸만 저장한다.
  - VM 호스트는 VM GUEST 줄이 붙는다. 줄 수는 SW-수량산정 VM 수가 기본이고, 화면에서 더하거나 뺄 수 있다.
  - 저장 형식(ReviewDiagram kind='res'):
      {'rows': {'<구매 사양 줄 id>': {'host': {열: 값}, 'guests': [{열: 값}, ...]}}}
    'guests'가 없으면 기본 줄 수(빈 칸)로 만든다.
  - VM GUEST 이름(E열)은 PPT 엔진이 HW 구성도에 VM을 그릴 때 읽고, SW 아키텍처 탭의 VM 박스 기본값이 된다.
"""
import json
import re

from .spec import text, num, clean_num

# (열, 화면 머리글, 종류) 종류: t=글, n=숫자, p=사용율(%)  — 엑셀 V2.1 배치와 같은 열
HOST_FIELDS = [
    ('C', '기준서버 HOST', 't'), ('I', '기준 Model & Qty', 't'), ('J', '기준 vCore', 'n'), ('K', '기준 Thread', 'n'),
    ('L', '기준 CPU Spec', 'n'), ('M', 'CPU Peak', 'p'), ('N', 'CPU AVG', 'p'),
    ('R', '신규 CPU Spec', 'n'), ('S', 'Hypervisor vCore', 'n'),
    ('W', '기준 메모리(GB)', 'n'), ('X', '메모리 Peak', 'p'), ('Y', '메모리 AVG', 'p'), ('AA', 'Hypervisor 메모리(GB)', 'n'),
    # GPU (2026-12-15): 기준서버 GPU 모델·수량·FP32·MEM·사용율, 신규 GPU FP32·MEM (모델·수량은 구매 사양)
    ('AD', '기준 GPU 모델', 't'), ('AE', '기준 GPU 수량', 'n'), ('AF', '기준 GPU FP32', 'n'), ('AG', '기준 GPU MEM(GB)', 'n'),
    ('AH', 'GPU Peak', 'p'), ('AI', 'GPU AVG', 'p'), ('AL', '신규 GPU FP32', 'n'), ('AM', '신규 GPU MEM(GB)', 'n'),
]
GPU_COLS = ('AD', 'AE', 'AF', 'AG', 'AH', 'AI', 'AL', 'AM')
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


def servers(items, master=None, existing_vm=False):
    """신규 서버 줄과 계산값 [(줄, 계산값)] — 엑셀 '리소스 산정' 시트와 같은 대상
    existing_vm=True: 기존 VM 호스트(vSphere)도 넣음 — 화면 탭에서 VM 이름만 받기 위해 (2026-12-16, HW 신규 없이 SW만 바뀌는 심의).
    엑셀 '리소스 산정' 시트에는 여전히 신규만 적는다"""
    from . import spec
    if not items:
        return []
    calc = spec.compute(items, master)
    return [(it, c) for it, c in zip(items, calc['rows'])
            if it.get('block') == 'server' and (c.get('origin') != 'existing' or (existing_vm and c.get('vm')))]


def default_guests(c):
    return int(num(c.get('guest')) or 0) if c.get('vm') else 0


def rows(items, data=None, master=None, project_name=None):
    """화면용 줄: 자동값 + 저장값"""
    from . import spec
    saved = (data or {}).get('rows') or {}
    out = []
    for it, c in servers(items, master, existing_vm=True):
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
            'existing': c.get('origin') == 'existing',   # 기존 VM 호스트: VM 이름만 (엑셀 리소스 시트에는 안 들어감)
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
    calc = {str(it.get('id')): c for it, c in servers(items, existing_vm=True)} if items is not None else None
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
    res = {'rows': out} if out else {}
    cells = clean_cells(data.get('cells'))
    if cells:
        res['cells'] = cells
    return res


# ---------------------------------------------------------------------------
# 아래 표(디스크·스토리지·DB·VM 외부 스토리지) 노란 칸 (엑셀 미리 보기에서 직접 입력, 2026-12-15)
#   저장 형식: data['cells'] = {'<줄 이름표 JSON>': {열: 값}}
#   줄 이름표 = (■ 제목, B열 묶음, ITAMS가 쓴 글자들, 같은 이름표 순번) — '수정본 올리기'가 노란 칸을 옮길 때 쓰는 것과 같음
#   (구매 사양이 바뀌어 줄이 밀려도 같은 줄을 찾는다. 찾지 못한 줄의 값은 쓰지 않음)
# ---------------------------------------------------------------------------
MAX_CELL_ROWS = 500
COL_RE = re.compile(r'[A-Z]{1,3}')


def sig_key(sig):
    section, group, label, n = sig[0], sig[1], sig[2], sig[3]
    return json.dumps([section, group, list(label), n], ensure_ascii=False)


def _cell_value(v):
    """아래 표 칸 값: 숫자(쉼표·% 허용)는 숫자로, 아니면 글(200자). 빈 값은 None"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return clean_num(v) if -10 ** 9 <= v <= 10 ** 9 else None
    s = str(v).strip()
    if not s or s.startswith('='):   # 수식은 받지 않음 (엑셀에서 넣은 수식 칸은 ITAMS가 만듦)
        return None
    t = s.replace(',', '')
    pct = t.endswith('%')
    try:
        n = float(t[:-1] if pct else t)
        return clean_num(round(n / 100, 6)) if pct else clean_num(n)   # '20%' → 0.2
    except ValueError:
        return s[:200]


def clean_cells(raw):
    out = {}
    if not isinstance(raw, dict):
        return out
    for key, vals in list(raw.items())[:MAX_CELL_ROWS]:
        try:
            sig = json.loads(key)
        except (TypeError, ValueError):
            continue
        if not (isinstance(sig, list) and len(sig) == 4 and isinstance(sig[2], list) and isinstance(sig[3], int)):
            continue
        if not isinstance(vals, dict):
            continue
        row = {}
        for col, v in vals.items():
            if not COL_RE.fullmatch(str(col)):
                continue
            cv = _cell_value(v)
            if cv is not None:
                row[str(col)] = cv
        if row:
            out[key] = row
    return out


def _sigs(ws):
    from . import revision
    return {sig_key(sig): r for sig, r in revision._row_sigs(ws).items()}


def _is_input(cell):
    from . import revision
    return revision._is_input(cell)


def apply_cells(ws, cells):
    """저장한 아래 표 노란 칸 값을 시트에 넣는다. 넣은 칸 수"""
    from openpyxl.cell.cell import MergedCell
    if not cells:
        return 0
    rows = _sigs(ws)
    n = 0
    for key, vals in cells.items():
        r = rows.get(key)
        if r is None:
            continue
        for col, v in vals.items():
            cell = ws[f'{col}{r}']
            if isinstance(cell, MergedCell) or not _is_input(cell):
                continue
            if isinstance(v, (int, float)) and '%' in (cell.number_format or '') and v > 1:
                v = v / 100           # % 칸에 20을 넣으면 20%
            cell.value = v
            n += 1
    return n


def input_map(ws, items, data=None):
    """엑셀 미리 보기에서 고칠 수 있는 노란 칸 {(행, 열): 키}
    키: 'h|<줄 id>|<열>' 서버 리소스 호스트 줄, 'g|<줄 id>|<VM 순번>|<열>' VM 줄, 'c|<줄 이름표>|<열>' 아래 표"""
    from openpyxl.cell.cell import MergedCell
    from . import spec
    out = {}
    # 1) 서버 리소스 표: 시트 줄 순서 = 신규 서버 순서 (호스트 줄 + VM 줄)
    order = [str(it.get('id')) for it, _ in servers(items)]
    cur, gi, hi = None, 0, 0
    for r in range(spec.RES_FIRST_ROW, ws.max_row + 1):
        b = text(ws[f'B{r}'].value)
        if b.startswith('■'):
            break
        if text(ws[f'D{r}'].value):
            cur = order[hi] if hi < len(order) else None
            hi, gi = hi + 1, 0
            if cur:
                for col in HOST_KIND:
                    out[(r, col)] = f'h|{cur}|{col}'
        elif text(ws[f'F{r}'].value).upper() == 'VM' and cur:
            for col in GUEST_KIND:
                out[(r, col)] = f'g|{cur}|{gi}|{col}'
            gi += 1
    # 2) 아래 표: 노란 칸 전부
    for key, r in _sigs(ws).items():
        for c in ws[r]:
            if isinstance(c, MergedCell) or not _is_input(c):
                continue
            out[(r, c.column_letter)] = f'c|{key}|{c.column_letter}'
    return out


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
    return n + sum(len(v) for v in ((data or {}).get('cells') or {}).values())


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


def with_base_guests(data, base_names):
    """저장한 VM 줄이 없는 서버에 원본(PPT·엑셀)에서 읽은 VM 이름을 기본으로 넣은 리소스 값 (2026-12-16)
    base_names: {구매 사양 줄 id(str): [VM 이름]}"""
    if not base_names:
        return data or {}
    out = dict(data or {})
    rows = {k: dict(v) for k, v in (out.get('rows') or {}).items()}
    for key, names in base_names.items():
        r = rows.get(str(key)) or {}
        if isinstance(r.get('guests'), list):
            continue
        rows[str(key)] = {**r, 'guests': [{'E': n} for n in names], 'base': True}
    out['rows'] = rows
    return out


def read_excel_vm_names(data):
    """엑셀(매크로 V2·V3, 배포용)의 리소스 산정 시트에서 호스트별 VM 이름 {호스트: [VM 이름]} (2026-12-16)
    시트 이름에 '리소스'가 들어간 첫 시트. D열 = 호스트(B.M HOST), 그 아래 D가 빈 줄의 E열 = VM GUEST ('Hypervisor'는 뺌)"""
    import io
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception:
        return {}
    ws = next((wb[n] for n in wb.sheetnames if '리소스' in n), None)
    if ws is None:
        return {}
    out, cur, started = {}, None, False
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row or 0, 600), max_col=6, values_only=True):
        b, d, e = (text(row[i]) if len(row) > i else '' for i in (1, 3, 4))
        if b.startswith('■'):
            if started:
                break
            continue
        if 'HOST' in d.upper() or 'GUEST' in e.upper():   # 머리글
            started = True
            continue
        if not started:
            continue
        if d:
            cur = d
            out.setdefault(cur, [])
        elif e and cur and e.lower() not in ('hypervisor', 'baremetal', 'bare metal'):
            out[cur].append(e)
    return {h: v for h, v in out.items() if v}
