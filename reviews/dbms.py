"""DBMS 구성 쪽 (구성도 편집 'DBMS 구성' 탭, 2026-12-15)

심의 PPT 'Ⅰ. 과제 개요 – 3. DBMS 구성' 쪽(DBMS 구성 종류 체크 · DBMS 활용 목적 상세 표 · DBMS Architecture 그림)을
구매 사양·리소스 산정 값으로 채운다. 자동값은 저장하지 않고 고친 칸만 저장한다 (ReviewDiagram kind='dbms').

  - DB 서버: SW-수량산정에서 DBMS 라이선스(Oracle EE/SE, MS-SQL)가 잡힌 서버. 없으면 장비명에 'DB'가 들어간 서버.
    화면에서 직접 고르면 그 서버 (data['servers'] = [구매 사양 줄 id]).
  - 과제가 2개 이상이면 과제마다 쪽 하나, 한 쪽에 DB 묶음이 여럿이면 '묶음 이름 : 값' 줄로 함께 적음.
  - 기본값: RTO 4시간 이내 · 상시(24hr) · OLTP · 정규형 · 이중화면 Active/Standby · 백업 = 스토리지 스냅샷 기능 활용 · DR 없음.
  - 1일 발생량·보관 주기·총 필요 용량: 리소스 산정 'Storage 용량 산정 근거' 표에서 용도에 'DB'가 들어간 줄
    (필요 용량 ÷ 저장기간 = 1일 발생량, 필요 용량(여유율) = 총 필요 용량). 엑셀 미리 보기 노란 칸에서 채운 값.
  - 그림: 서버 1대 = 단일, 2대 이상 + SAN 스위치 = SAN 이중화(스위치 2대 교차), 아니면 DAS 이중화. A-Sync DR 스토리지는 선택.
  - 저장 형식: {'servers': [줄 id] (없으면 자동), 'pages': {'<쪽 키>': {칸: 값}}}  쪽 키 = 과제 id (과제 하나면 '')
"""
import json
import re

from .spec import text, num, clean_num

SHEET = 'DBMS 구성'
KINDS = ('신규', '변경(증설)', '변경(교체)')
ARCHS = ('single', 'das', 'san')
ARCH_LABEL = {'single': '단일 구성', 'das': 'DAS 이중화', 'san': 'SAN 이중화'}
DB_SW = {'oracle_ee': 'Oracle Enterprise 19c', 'oracle_se': 'Oracle Standard 19c', 'mssql': 'MS-SQL 2022'}
DEFAULTS = {'rto': '4시간 이내', 'hours': '상시(24hr)', 'trans': 'OLTP', 'source': '정규형',
            'backup': '스토리지 스냅샷 기능 활용', 'dr': '없음'}
# 화면·엑셀 칸: (키, 화면 이름, 종류) 종류 t=글, b=켜기/끄기, c=선택
FIELDS = [
    ('kind', '구성 종류', 'c'), ('users', '1일 사용자 수 / 동시 접속 사용자 수', 't'), ('rto', '시스템 등급 / 장애 허용 시간(RTO)', 't'),
    ('hours', '주 사용 시간대', 't'), ('daily', '1일 발생량 / 보관 주기', 't'), ('total', '총 필요 Storage 용량', 't'),
    ('trans', '트랜잭션 특성', 't'), ('source', 'Source 데이터', 't'), ('mode', '서비스 가동 형태', 't'),
    ('dbtype', 'DB 종류 및 버전', 't'), ('backup', 'DB 백업', 't'), ('dr', 'DR 구성', 't'),
    ('arch', '그림 형태', 'c'), ('async', 'A-Sync DR 스토리지', 'b'), ('dr_name', 'DR 스토리지 이름', 't'),
    ('caption', '그림 위 문구', 't'), ('server_label', '서버 라벨', 't'), ('storage_label', '스토리지 이름', 't'),
    ('labels', '서버별 DB 라벨 (/로 나눔)', 't'),
    ('os', '아래 글: OS', 't'), ('server', '아래 글: 서버', 't'), ('storage', '아래 글: 스토리지', 't'),
]
FIELD_KEYS = [k for k, _, _ in FIELDS]
TEXT_MAX = 300


DB_SHORT = {'oracle_ee': 'Oracle', 'oracle_se': 'Oracle', 'mssql': 'MS-SQL'}
OTHER_DB = [(r'postgre', 'PostgreSQL'), (r'mysql', 'MySQL'), (r'maria', 'MariaDB'), (r'tibero', 'Tibero'),
            (r'altibase', 'Altibase'), (r'cubrid', 'CUBRID'), (r'mongo', 'MongoDB'), (r'ms-?sql|sql\s*server', 'MS-SQL'),
            (r'oracle', 'Oracle')]


def _db_names(dbtype):
    """'Oracle 19c Ent. / Postgres16' → ['Oracle', 'PostgreSQL'] (글에 나온 순서)"""
    t = text(dbtype).lower()
    hits = sorted((m.start(), name) for pat, name in OTHER_DB for m in [re.search(pat, t)] if m)
    out = []
    for _, name in hits:
        if name not in out:
            out.append(name)
    return out


def node_labels(servers, dbtype, fallback='DBMS'):
    """서버 대마다 그림 라벨 (2026-12-16 강재규: 4대를 골라도 2대만 그려지던 것).
    servers = [(호스트, 수량, DBMS 라이선스 키들)]. 라이선스가 잡힌 서버 = 그 DB(Oracle·MS-SQL),
    같은 역할(DB-01·DB-02)이면 같은 DB, 나머지는 'DB 종류 및 버전' 글에 나온 다른 DB(예: Postgres16 → PostgreSQL)"""
    names = _db_names(dbtype)
    by_role = {}
    for host, _, keys in servers:
        if keys:
            by_role.setdefault(_role(host).upper(), DB_SHORT[keys[0]])
    used = set(by_role.values())
    others = [n for n in names if n not in used] or names or [fallback]
    out, oi, role_other = [], 0, {}
    for host, qty, keys in servers:
        role = _role(host).upper()
        if keys:
            lab = DB_SHORT[keys[0]]
        elif role in by_role:
            lab = by_role[role]
        else:
            if role not in role_other:
                role_other[role] = others[min(oi, len(others) - 1)]
                oi += 1
            lab = role_other[role]
        out += [lab] * max(1, qty)
    return out


def _role(host):
    """역할 이름 (DB-A·DB-S → DB). 꼬리표가 없으면 이름 그대로"""
    m = re.match(r"^(.+?)[-_=]\s*([AS])$", host.strip(), re.I) or re.match(r"^(.+?)[-_]?\d{1,3}$", host.strip())
    return (m.group(1) if m else host).strip()


def _host(it):
    from .spec import _host_name
    return _host_name(it)


def _sw_keys(it):
    sw = (it.get('data') or {}).get('sw') or {}
    return [k for k in DB_SW if num(sw.get(k))]


def auto_db_ids(items):
    """자동으로 고른 DB 서버 줄 id"""
    servers = [it for it in items if it.get('block') == 'server']
    hit = [it for it in servers if _sw_keys(it)]
    if not hit:
        hit = [it for it in servers if 'DB' in text(it.get('name')).upper().replace('ADB', '')]
    return [it.get('id') for it in hit]


def _db_license_names(items, project=None):
    out = []
    for it in items:
        if it.get('block') != 'license' or text(it.get('kind')).upper() != 'DBMS':
            continue
        if project is not None and it.get('project') not in (project, None):
            continue
        d = it.get('data') or {}
        name = ' '.join(p for p in (text(it.get('model')), text(d.get('edition')), text(d.get('version'))) if p)
        if name and name not in out:
            out.append(name)
    return out


def _tb(gb):
    if gb is None:
        return ''
    if gb >= 1000:
        return f'{clean_num(round(gb / 1024, 1))}TB'
    return f'{clean_num(round(gb, 2))}GB'


def _keep(days):
    d = clean_num(days)
    return f'{clean_num(round(days / 30.4))}개월' if days >= 60 else f'{d}일'


def storage_rows(res_data, extra_cells=None):
    """리소스 산정 'Storage 용량 산정 근거' 표에서 채운 줄 [{use, days, need, margin}]
    MiSM에 저장한 노란 칸(res.cells)이 우선, 없으면 기준 엑셀(수정본)의 값(extra_cells, 2026-12-15)"""
    out = []
    cells = {**(extra_cells or {}), **((res_data or {}).get('cells') or {})}
    for key, vals in cells.items():
        try:
            sig = json.loads(key)
        except (TypeError, ValueError):
            continue
        if 'Storage 용량 산정' not in str(sig[0]) or not isinstance(vals, dict):
            continue
        use = text(vals.get('E')) or ' '.join(str(x) for x in sig[2])
        days, need = num(vals.get('F')), num(vals.get('G'))
        margin = num(vals.get('H'))
        if need is None:
            continue
        out.append({'use': use, 'days': days, 'need': need, 'margin': margin if margin is not None and margin < 1 else 0.2})
    return out


def _data_values(res_data, extra_cells=None):
    """(1일 발생량 / 보관 주기, 총 필요 용량) — 용도에 'DB'가 들어간 줄 (없고 줄이 하나면 그 줄)"""
    rows = storage_rows(res_data, extra_cells)
    db = [r for r in rows if 'DB' in r['use'].upper()] or (rows if len(rows) == 1 else [])
    if not db:
        return '', ''
    daily, total = [], []
    for r in db:
        if r['days']:
            daily.append(f"{_tb(r['need'] / r['days'])} / {_keep(r['days'])}")
        total.append(_tb(r['need'] / (1 - r['margin'])))
    if len(db) > 1:
        daily = [f"{r['use']} : {d}" for r, d in zip([r for r in db if r['days']], daily)]
        total = [f"{r['use']} : {t}" for r, t in zip(db, total)]
    return '\n'.join(daily), '\n'.join(total)


def _join(groups, key):
    vals = [(g['name'], g[key]) for g in groups if g.get(key)]
    if len({v for _, v in vals}) <= 1:
        return vals[0][1] if vals else ''
    return '\n'.join(f'{n} : {v}' for n, v in vals)


def pages(items, data=None, res_data=None, master=None, projects=None, case_title='', base=None):
    """화면·엑셀용 쪽 목록 [{key, title, groups, auto, val, edited, src, candidates}] (DB 서버가 없으면 [])
    base: 기준 파일에서 읽은 값 {'ppt': [쪽마다 {칸: 값}], 'cells': 기준 엑셀 Storage 표 칸} (2026-12-15)
      값 우선순위: 화면에서 고친 값 > 기준 PPT(수정본)의 DBMS 쪽 값 > 기준 엑셀 > 자동 계산"""
    from . import spec
    data = data or {}
    base = base or data.get('_base') or {}
    if not items:
        return []
    calc = spec.compute(items, master)
    rows = {it.get('id'): (it, c) for it, c in zip(items, calc['rows'])}
    picked = data.get('servers') if isinstance(data.get('servers'), list) else None
    ids = [i for i in (picked if picked is not None else auto_db_ids(items)) if i in rows and rows[i][0].get('block') == 'server']
    candidates = [{'id': it.get('id'), 'host': _host(it), 'auto': it.get('id') in auto_db_ids(items), 'on': it.get('id') in ids}
                  for it in items if it.get('block') == 'server']
    if not ids:
        return []
    names = {p['id']: p['name'] for p in projects or []}
    keys = [p['id'] for p in projects] if projects else [None]
    out = []
    for pk in keys:
        mine = [rows[i] for i in ids if (pk is None or rows[i][0].get('project') == pk)]
        if not mine:
            continue
        groups = []
        node_src = [(_host(it), int(num(it.get('qty')) or 1), _sw_keys(it)) for it, _ in mine]
        for it, c in mine:
            d = it.get('data') or {}
            host = _host(it)
            role = _role(host)
            g = next((x for x in groups if x['role'] == role and x['origin'] == c.get('origin')), None)
            qty = int(num(it.get('qty')) or 1)
            core = num(c['sw_used'].get('core'))
            spec_line = ' '.join(p for p in (text(it.get('maker')), text(it.get('model'))) if p)
            if core:
                spec_line += f' {clean_num(core)}core'
            if c.get('mem_total'):
                spec_line += f", {clean_num(c['mem_total'])}GB RAM"
            db = [DB_SW[k] for k in _sw_keys(it)]
            if g is None:
                groups.append({'role': role, 'name': host, 'origin': c.get('origin'), 'qty': qty, 'os': text(d.get('os')),
                               'server': spec_line, 'dbtype': ' / '.join(db)})
            else:
                g['qty'] += qty
                g['name'] = f"{g['name']}/{host}"
        n = sum(g['qty'] for g in groups)
        sto = [(it, c) for it, c in (rows[i] for i in rows) if it.get('block') == 'storage'
               and (pk is None or it.get('project') == pk)]
        sto_db = [x for x in sto if 'DB' in (text(x[0].get('name')) + text(x[0].get('usage'))).upper()] or sto
        san = [it for it, _ in (rows[i] for i in rows) if it.get('block') == 'etc' and text(it.get('kind')).upper() == 'SAN'
               and (pk is None or it.get('project') == pk)]
        dbtype = _join(groups, 'dbtype') or ' / '.join(_db_license_names(items, pk))
        auto = dict(DEFAULTS)
        auto['mode'] = 'Active/Standby' if n >= 2 else 'Active'
        auto['dbtype'] = dbtype
        auto['os'] = _join(groups, 'os')
        auto['server'] = _join(groups, 'server')
        auto['users'] = ''
        auto['daily'], auto['total'] = _data_values(res_data, base.get('cells'))
        src = {k: 'excel' for k in ('daily', 'total') if auto[k] and not _data_values(res_data)[0 if k == 'daily' else 1]}
        if sto_db:
            it, c = sto_db[0]
            usable = sum(num(dk.get('usable')) or 0 for dk in c.get('disks') or [])
            unit = text(((it.get('data') or {}).get('disks') or [{}])[0].get('unit')).upper() or 'TB'
            name = ' '.join(p for p in (text(it.get('maker')), text(it.get('model'))) if p)
            auto['storage'] = f'{name}, Usable {clean_num(round(usable, 1))}{unit}' if usable else name
            auto['storage_label'] = text(it.get('name')) or name or 'Storage'
        else:
            auto['storage'] = '없음. 서버 디스크.'
            auto['storage_label'] = ''
            auto['backup'] = '없음'   # 스토리지가 없으면 스냅샷도 없음
        auto['arch'] = 'single' if n <= 1 else ('san' if san else 'das')
        auto['async'] = False
        auto['dr_name'] = 'DR Storage'
        auto['server_label'] = dbtype.split('\n')[0].split(' : ')[-1] if dbtype else 'DBMS'
        # 구성 종류: 신규 DB 서버 + 기존 DB 서버 = 교체, 신규 DB 서버 = 신규, 기존 서버 + 스토리지 증설 = 증설
        new_srv = any(g['origin'] != 'existing' for g in groups)
        old_srv = any(g['origin'] == 'existing' for g in groups)
        sto_orig = {c.get('origin') for _, c in sto_db}
        roles = lambda o: {_role(g['name'].split('/')[0]).upper() for g in groups if (g['origin'] == 'existing') == o}   # noqa: E731
        if new_srv and old_srv and roles(True) & roles(False):
            auto['kind'] = '변경(증설)'   # 기존 DB에 같은 용도 서버를 더함 (예: DB + DB-S 이중화 증설, 2026-12-15 ADMS27)
        elif new_srv and old_srv:
            auto['kind'] = '변경(교체)'
        elif new_srv:
            auto['kind'] = '신규'
        elif 'mixed' in sto_orig:
            auto['kind'] = '변경(증설)'
        elif 'new' in sto_orig:
            auto['kind'] = '변경(교체)'
        else:
            auto['kind'] = '신규'
        ppt_vals = (base.get('ppt') or [])[len(out)] if len(base.get('ppt') or []) > len(out) else {}
        for k, v in ppt_vals.items():   # 기준 PPT(사람이 고친 수정본) 값이 자동값보다 우선
            if k in FIELD_KEYS and v not in (None, ''):
                auto[k] = v
                src[k] = 'ppt'
        key = '' if pk is None else str(pk)
        edited = {k: v for k, v in ((data.get('pages') or {}).get(key) or {}).items() if k in FIELD_KEYS}
        val = {**auto, **edited}
        if val.get('async') and 'dr' not in edited:
            val['dr'] = f"{val.get('dr_name') or 'DR Storage'}에 A-Sync"
        auto['labels'] = ' / '.join(node_labels(node_src, auto['dbtype'], auto['server_label']))
        if 'labels' not in edited:   # DB 종류 글을 고쳤으면 그 글로 다시
            val['labels'] = ' / '.join(node_labels(node_src, val.get('dbtype'), val.get('server_label') or 'DBMS'))
        val['nodes'] = [x.strip() for x in str(val.get('labels') or '').split('/') if x.strip()][:max(n, 1)]
        # 서버 대마다 호스트명 (2026-12-17 강재규: 그림에 DB 이름만 있고 호스트명이 빠짐)
        from .rack import unit_names
        val['hosts'] = [h for host, qty, _ in node_src for h in unit_names(host, qty)][:max(n, 1)]
        if 'caption' not in edited:
            val['caption'] = caption(val['arch'], n, bool(val['storage_label']), val['mode'])
        auto['caption'] = caption(auto['arch'], n, bool(auto['storage_label']), auto['mode'])
        # 계산값 (기준 PPT 값과 다를 때 화면에서 비교·선택, 2026-12-16)
        calc = dict(zip(('daily', 'total'), _data_values(res_data, base.get('cells'))))
        out.append({'key': key, 'title': names.get(pk) or case_title, 'n': n, 'groups': groups, 'auto': auto, 'val': val,
                    'edited': sorted(edited), 'src': src, 'calc': calc, 'candidates': candidates})
    return out


def caption(arch, n, storage, mode):
    if arch == 'single':
        return f'단일 구성(서버 {n}대)'
    if arch == 'san':
        if n > 2:   # 서버 4대 등: '이중화 구성(서버 4대 + 스토리지 1대 + 스위치 2대)' (실제 심의 문서)
            return f'이중화 구성(서버 {n}대' + (' + 스토리지 1대' if storage else '') + ' + 스위치 2대)'
        return f'이중화 구성({mode.replace("/", "-")})'
    return f'이중화 구성(서버 {n}대' + (' + 스토리지 1대)' if storage else ')')


def _value(kind, v):
    if kind == 'b':
        return bool(v)
    if v is None:
        return None
    return str(v).replace('\r\n', '\n')[:TEXT_MAX]


def clean_data(raw, items=None):
    """저장값 검사: 아는 칸만, 자동값과 같은 칸은 버림"""
    if not isinstance(raw, dict):
        raise ValueError('DBMS 구성 값 형식이 잘못되었습니다.')
    out = {}
    ids = {it.get('id') for it in items or [] if it.get('block') == 'server'}
    if isinstance(raw.get('servers'), list):
        sv = [int(x) for x in raw['servers'] if str(x).isdigit() and (not ids or int(x) in ids)]
        if items is None or sorted(sv) != sorted(auto_db_ids(items)):
            out['servers'] = sv
    kinds = {k: t for k, _, t in FIELDS}
    pg = {}
    for key, vals in (raw.get('pages') or {}).items():
        if not isinstance(vals, dict):
            continue
        e = {}
        for k, v in vals.items():
            if k not in kinds:
                continue
            v = _value(kinds[k], v)
            if v is None:
                continue
            if k == 'kind' and v not in KINDS:
                continue
            if k == 'arch' and v not in ARCHS:
                continue
            e[k] = v
        if e:
            pg[str(key)[:20]] = e
    if pg:
        out['pages'] = pg
    return out


def strip_auto(data, page_list):
    """자동값과 같은 편집값은 버림 (저장할 때)"""
    pages_ = dict((data or {}).get('pages') or {})
    for p in page_list:
        e = pages_.get(p['key'])
        if not e:
            continue
        e = {k: v for k, v in e.items() if p['auto'].get(k) != v}
        if e:
            pages_[p['key']] = e
        else:
            pages_.pop(p['key'], None)
    out = {k: v for k, v in (data or {}).items() if k != 'pages'}
    if pages_:
        out['pages'] = pages_
    return out


def edited_count(data):
    d = data or {}
    return sum(len(v) for v in (d.get('pages') or {}).values()) + (1 if isinstance(d.get('servers'), list) else 0)


def write_sheet(ws, page_list):
    """엔진(make_ppt.read_dbms)이 읽는 시트: A1 = 쪽 목록 JSON (사람이 볼 시트가 아니므로 숨김)"""
    ws['A1'] = json.dumps([{'title': p['title'], 'n': p['n'], **p['val']} for p in page_list], ensure_ascii=False)
    ws.sheet_state = 'hidden'


# ---------------------------------------------------------------------------
# 기준 파일(수정본)에서 값 읽기 (2026-12-15)
#   사람이 PPT에서 직접 채운 DBMS 쪽 값(사용자 수·1일 발생량 등)이 MiSM 화면에 비어 보이던 것
# ---------------------------------------------------------------------------
ROW_KEYS = [   # 표 '상세 작성 항목' 글 → 칸 (앞에서부터 처음 맞는 것)
    (('사용자',), 'users'), (('RTO',), 'rto'), (('장애',), 'rto'), (('시간대',), 'hours'), (('발생량',), 'daily'),
    (('STORAGE', '용량'), 'total'), (('필요', '용량'), 'total'), (('트랜잭션',), 'trans'), (('SOURCE',), 'source'),
    (('가동',), 'mode'), (('백업',), 'backup'), (('종류',), 'dbtype'),
]
LINE_KEYS = {'OS': 'os', '서버': 'server', '스토리지': 'storage'}


def _cell_text(cell):
    return '\n'.join(p.text for p in cell.text_frame.paragraphs).strip()


def _split_backup(v):
    """'스토리지 스냅샷 / DR 구성 없음' → (백업, DR)"""
    if '/' not in v:
        return v.strip(), None
    a, b = v.split('/', 1)
    b = re.sub(r'^\s*DR\s*(구성)?\s*[:：]?\s*', '', b.strip())
    return a.strip(), (b.strip() or None)


def read_ppt_values(path):
    """PPT의 DBMS 구성 쪽마다 {칸: 값} (표의 구성 근거 칸·오른쪽 아래 글)"""
    from pptx import Presentation
    from .engine import make_ppt
    out = []
    for sl in make_ppt._dbms_slides(Presentation(str(path))):
        v = {}
        for sh in sl.shapes:
            if getattr(sh, 'has_table', False) and sh.has_table:
                tbl = sh.table
                head = ' '.join(_cell_text(c) for c in tbl.rows[0].cells)
                if '구성' not in head or '근거' not in head:
                    continue
                for row in list(tbl.rows)[1:]:
                    cells = [_cell_text(c) for c in row.cells]
                    if len(cells) < 2:
                        continue
                    label, val = cells[-2].upper().replace(' ', ''), cells[-1].strip()
                    for words, key in ROW_KEYS:
                        if all(w.replace(' ', '') in label for w in words) and key not in v:
                            if key == 'backup':
                                v['backup'], dr = _split_backup(val)
                                if dr:
                                    v['dr'] = '없음' if dr in ('없음', '구성 없음') else dr
                            else:
                                v[key] = val
                            break
            elif sh.has_text_frame:
                for p in sh.text_frame.paragraphs:
                    m = re.match(r'^[\s\-–—·]*([^:：]+?)\s*[:：]\s*(.+)$', p.text.strip())
                    if m and m.group(1).strip() in LINE_KEYS and p.text.strip()[:1] in '-–—·':
                        v.setdefault(LINE_KEYS[m.group(1).strip()], m.group(2).strip())
        out.append({k: x for k, x in v.items() if x})
    return out


def read_excel_cells(data):
    """기준 엑셀(수정본) '리소스 산정' Storage 표의 칸 값 {'<줄 이름표>': {열: 값}} (수식은 저장된 계산값)"""
    import io
    import openpyxl
    from . import revision, spec
    wb = openpyxl.load_workbook(io.BytesIO(data))
    if spec.RESOURCE_SHEET not in wb.sheetnames:
        return {}
    vb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    ws, wv = wb[spec.RESOURCE_SHEET], vb[spec.RESOURCE_SHEET]
    out = {}
    for sig, r in revision._row_sigs(ws).items():
        if 'Storage 용량 산정' not in str(sig[0]):   # '■ Storage 용량 산정 근거' 표만 ('■ DB서버 Storage' 표 제외)
            continue
        vals = {c: wv[f'{c}{r}'].value for c in 'EFGH' if wv[f'{c}{r}'].value not in (None, '')}
        if vals:
            out[sig_key_of(sig)] = vals
    return out


def sig_key_of(sig):
    from .resource import sig_key
    return sig_key(sig)
