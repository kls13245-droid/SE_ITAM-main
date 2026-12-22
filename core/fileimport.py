"""엑셀·CSV 파일로 PJT 코드·고객사 코드·제품 버전 넣기 (monday API를 쓸 수 없을 때).

- monday 보드의 '엑셀로 내보내기' 파일을 그대로 읽는다:
    맨 위 보드 이름 줄 → (그룹 제목 줄 → 머리글 줄(Name, …) → 항목 줄들 → 빈 줄) 반복.
    하위 아이템(Subitems) 줄(첫 칸이 빈 줄)은 건너뛴다. 머리글은 그룹마다 다시 나와도 된다.
- 직접 만든 표(첫 줄 머리글)도 된다: 양식은 template_xlsx()로 내려받는다.
- 대상: PJT 코드(pjt), 고객사 코드(cust), 사업장(site, monday '사업장' 보드: 사업장 이름 → 사이트 코드),
  제품 버전(prod, monday '제품 버전' 보드).
- 결과는 monday API로 가져올 때와 같은 함수(build_*_rows, _upsert)로 저장한다.
- monday 내보내기에는 항목 ID가 없다. 'Item ID' 열이 있으면 그 값을 쓰고, 없으면 코드가 같은
  기존 줄을 이어받는다 (같은 코드가 여러 줄이면 순서대로). 새 코드는 'file:코드#번호'를 ID로 쓴다.
- 파일에 없는 기존 코드는 기본으로 그대로 둔다. deactivate_missing=True일 때만 is_active=False.
"""
import csv
import io
from collections import Counter

import openpyxl
from django.utils import timezone

from assets.services import ValidationError, decode_csv
from .models import CustomerCode, MondaySync, PjtCode, ProductVersion, SiteOffice
from .monday import (CUSTOMER_COLUMNS, CUSTOMER_FIELDS, PJT_COLUMNS, PJT_FIELDS, PRODUCT_COLUMNS, PRODUCT_FIELDS,
                     _mark_dups, _upsert, build_customer_rows, build_pjt_rows, build_product_rows, clean_name, pjt_groups)

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 20000


def _norm(v):
    return ''.join(str(v or '').split()).lower()


NAME_HEADERS = {_norm(h) for h in ('Name', '이름', '아이템', '항목', 'Item', 'PJT 코드', 'PJT코드', '프로젝트 코드',
                                   '고객사+라인', '고객사 코드', '코드', '제품+버전')}
ID_HEADERS = {_norm(h) for h in ('Item ID', 'Item Id', '아이템 ID', '항목 ID', 'monday 항목 ID', 'monday ID')}
GROUP_HEADERS = {_norm(h) for h in ('Group', '그룹', 'monday 그룹')}
SUB_HEADERS = {_norm(h) for h in ('Subitems', '하위 아이템', '하위아이템', 'Subitem')}

SITE_FIELDS = ('code', 'raw_name', 'site', 'description', 'monday_updated_at', 'issues')


def build_site_rows(items):
    """'사업장' 보드 항목 → {항목 ID: SiteOffice 칸}."""
    rows = {}
    for it in items:
        code, issues = clean_name(it.get('name'))
        vals = {c.get('id'): (c.get('text') or '') for c in (it.get('column_values') or [])}
        site = vals.get('site', '').strip()[:50]
        if not site:
            issues.append('사이트 코드 없음')
        rows[str(it['id'])] = dict(code=code, raw_name=it.get('name') or '', site=site,
                                   description=vals.get('description', ''), monday_updated_at=None, issues=issues)
    return rows


# 대상별: 표 이름, 모델, 저장 칸, 열 ID → 인식할 머리글
KINDS = {
    'pjt': {
        'label': 'PJT 코드', 'model': PjtCode, 'fields': PJT_FIELDS, 'max_code': 60,
        'columns': {'label': ('코드 구분',), 'status': ('상태',), 'color': ('매출 년도', '매출 연도')},
        'template': ['Name', '코드 구분', '상태', '매출 년도', '그룹'],
        'example': ['H26-SEC15L-IRS40-01', '매출', '사용 중', '', '2026년 매출'],
    },
    'cust': {
        'label': '고객사 코드', 'model': CustomerCode, 'fields': CUSTOMER_FIELDS, 'max_code': 30,
        'columns': {'board_relation7': ('고객사',), 'board_relation9': ('라인',), 'board_relation6': ('사이트', '사업부'),
                    'board_relation5': ('고객사 그룹',), 'long_text': ('설명',)},
        'template': ['Name', '고객사', '라인', '사이트', '고객사 그룹', '설명'],
        'example': ['SEC15L', 'SEC', '15L', 'MEM', 'SSE', ''],
    },
    'site': {
        'label': '사업장', 'model': SiteOffice, 'fields': SITE_FIELDS, 'max_code': 100,
        'columns': {'site': ('사이트 (사업부)', '사이트', '사업부', '사이트 코드'), 'description': ('설명',)},
        'template': ['Name', '사이트 (사업부)', '설명'],
        'example': ['삼성전자 Foundry 8인치', 'FOU', '6L, 7L'],
    },
    'prod': {
        'label': '제품 버전', 'model': ProductVersion, 'fields': PRODUCT_FIELDS, 'max_code': 60,
        'columns': {'text': ('제품명',), 'board_relation': ('제품군',), 'color': ('상태',),
                    'base___': ('BASE 버전', 'BASE버전'), 'long_text': ('제품 설명', '설명')},
        'template': ['Name', '상태', '제품군', 'BASE 버전', '제품명', '제품 설명'],
        'example': ['ABC10', '진행', 'ABC', 'ABC10', '제품 이름', ''],
    },
}
assert set(KINDS['prod']['columns']) == set(PRODUCT_COLUMNS)
assert set(KINDS['pjt']['columns']) == set(PJT_COLUMNS) and set(KINDS['cust']['columns']) == set(CUSTOMER_COLUMNS)


def read_rows(data, filename=''):
    """파일 → 줄 목록 (칸은 앞뒤 공백을 뺀 글자). .xlsx(첫 시트)와 .csv를 읽는다."""
    if not data:
        raise ValidationError('파일이 비어 있습니다.')
    if len(data) > MAX_BYTES:
        raise ValidationError('파일이 너무 큽니다 (10MB까지).')
    name = (filename or '').lower()
    if data.startswith(b'PK\x03\x04') or name.endswith(('.xlsx', '.xlsm')):
        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        except Exception:
            raise ValidationError('엑셀(.xlsx) 파일을 열 수 없습니다. monday에서 내보낸 .xlsx 파일인지 확인해 주세요.')
        ws = wb.worksheets[0]
        rows = [['' if c is None else str(c).strip() for c in r] for r in ws.iter_rows(values_only=True)]
        wb.close()
    elif data.startswith(b'\xd0\xcf\x11\xe0'):
        raise ValidationError('옛 엑셀(.xls) 형식은 읽을 수 없습니다. .xlsx로 저장해서 올려 주세요.')
    else:
        text = decode_csv(data)
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=',;\t')
        except csv.Error:
            dialect = csv.excel
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    if len(rows) > MAX_ROWS:
        raise ValidationError(f'줄이 너무 많습니다 ({len(rows)}줄, {MAX_ROWS}줄까지).')
    return rows


def _header(row, kind):
    """머리글 줄이면 {열 번호: 'name'|'id'|'group'|monday 열 ID}, 아니면 None.

    첫 칸이 비어 있는 줄(monday 하위 아이템 머리글 등)은 머리글로 보지 않는다.
    """
    if not row or not row[0]:
        return None
    cols = {}
    wanted = {_norm(t): col for col, titles in KINDS[kind]['columns'].items() for t in titles}
    for i, cell in enumerate(row):
        n = _norm(cell)
        if not n:
            continue
        if n in NAME_HEADERS and 'name' not in cols.values():
            cols[i] = 'name'
        elif n in ID_HEADERS:
            cols[i] = 'id'
        elif n in GROUP_HEADERS:
            cols[i] = 'group'
        elif n in wanted and wanted[n] not in cols.values():
            cols[i] = wanted[n]
    return cols if 'name' in cols.values() and len(cols) >= 2 else None


def parse_rows(rows, kind):
    """줄 목록 → (항목 목록, 정보). 항목은 monday API 항목과 같은 모양 (id는 없을 수 있음)."""
    items, errors = [], []
    header = None
    group = ''
    pending_title = ''
    found_cols = set()
    nonblank = [i for i, r in enumerate(rows) if any(r)]

    def next_is_header(pos):
        later = [i for i in nonblank if i > pos]
        return bool(later) and _header(rows[later[0]], kind) is not None

    for idx, row in enumerate(rows):
        filled = [c for c in row if c]
        if not filled:
            continue
        h = _header(row, kind)
        if h is not None:
            header = h
            group = pending_title or ('' if 'group' in h.values() else group)
            pending_title = ''
            found_cols |= set(h.values())
            continue
        # monday 하위 아이템: 'Subitems' 머리글과 그 아래 줄은 첫 칸이 비어 있다 → 건너뜀
        if not row[0] or _norm(row[0]) in SUB_HEADERS:
            continue
        if len(filled) == 1 and row[0] and next_is_header(idx):
            pending_title = row[0]           # 그룹 제목 (또는 맨 위 보드 이름)
            continue
        if header is None:
            continue
        get = {field: (row[i] if i < len(row) else '') for i, field in header.items()}
        name = get.get('name', '')
        if not name:
            continue
        if len(name) > KINDS[kind]['max_code'] or '\x00' in name or '�' in name:
            errors.append({'row': idx + 1, 'name': name[:80], 'reason': '코드가 너무 길거나 깨진 글자가 있어 건너뜀'})
            continue
        items.append({
            'id': get.get('id', ''), 'name': name, 'updated_at': None,
            'group': {'title': get.get('group') or group},
            'column_values': [{'id': col, 'text': get.get(col, '')} for col in KINDS[kind]['columns']],
            'row': idx + 1,
        })
    if header is None:
        raise ValidationError("머리글 줄을 찾지 못했습니다. 첫 칸이 'Name'(또는 'PJT 코드'·'고객사 코드')인 줄이 있어야 합니다.")
    missing = [titles[0] for col, titles in KINDS[kind]['columns'].items() if col not in found_cols]
    return items, {'errors': errors, 'missing_columns': missing, 'has_item_id': 'id' in found_cols}


def assign_ids(items, model):
    """항목 ID가 없는 줄에 ID를 붙인다: 같은 코드의 기존 줄을 순서대로 이어받고, 없으면 'file:코드#번호'."""
    pool = {}
    for mid, code in model.objects.order_by('id').values_list('monday_item_id', 'code'):
        pool.setdefault(code.upper(), []).append(mid)
    taken = {str(it['id']) for it in items if it['id']}
    for ids in pool.values():
        ids[:] = [i for i in ids if i not in taken]
    used = set(taken)
    for it in items:
        if it['id']:
            it['id'] = str(it['id'])
            continue
        code = clean_name(it['name'])[0].upper()
        ids = pool.get(code) or []
        if ids:
            it['id'] = ids.pop(0)
        else:
            n = 1
            while f'file:{code}#{n}' in used or model.objects.filter(monday_item_id=f'file:{code}#{n}').exists():
                n += 1
            it['id'] = f'file:{code}#{n}'
        used.add(it['id'])
    return items


def _diff(model, rows, fields):
    existing = {o.monday_item_id: o for o in model.objects.filter(monday_item_id__in=rows.keys())}
    created = sum(1 for mid in rows if mid not in existing)
    changed = sum(1 for mid, r in rows.items() if mid in existing
                  and (not existing[mid].is_active or any(getattr(existing[mid], f) != r[f] for f in fields)))
    return created, changed


def import_file(kind, data, filename='', user=None, groups=None, deactivate_missing=False, apply=False):
    """파일을 읽어 결과를 돌려준다. apply=True면 저장하고 기록(MondaySync)을 남긴다.

    groups (PJT만): 가져올 그룹 이름 목록. None이면 올해·내년 매출 그룹이 파일에 있을 때 그것만, 없으면 전체.
    """
    if kind not in KINDS:
        raise ValidationError('대상이 올바르지 않습니다.')
    conf = KINDS[kind]
    model, fields = conf['model'], conf['fields']
    items, info = parse_rows(read_rows(data, filename), kind)
    if not items:
        raise ValidationError('파일에서 코드를 한 줄도 찾지 못했습니다.')
    assign_ids(items, model)

    group_counts = Counter(it['group']['title'] for it in items)
    file_groups = [g for g in group_counts if g]
    if kind == 'pjt':
        if groups is None:
            wanted = [g for g in pjt_groups() if g in group_counts]
            groups = wanted if wanted else []
        groups = [g for g in groups if g in group_counts] if groups else []
        rows = build_pjt_rows(items, groups)
    else:
        groups = []
        rows = {'cust': build_customer_rows, 'site': build_site_rows, 'prod': build_product_rows}[kind](items)
    if not rows:
        raise ValidationError('고른 그룹에 해당하는 코드가 없습니다.')
    _mark_dups(rows)
    # 파일에는 monday 수정 시각이 없다 → 이미 있는 줄은 기존 값을 그대로 둔다 (안 바뀐 줄이 '바뀜'으로 세지 않게)
    known = dict(model.objects.filter(monday_item_id__in=rows.keys()).values_list('monday_item_id', 'monday_updated_at'))
    for mid, r in rows.items():
        if r['monday_updated_at'] is None and mid in known:
            r['monday_updated_at'] = known[mid]

    created, changed = _diff(model, rows, fields)
    missing_qs = model.objects.filter(is_active=True).exclude(monday_item_id__in=rows.keys())
    result = {
        'kind': kind, 'label': conf['label'], 'file_name': filename, 'read': len(items), 'importing': len(rows),
        'groups': [{'name': g, 'count': group_counts[g]} for g in file_groups], 'selected_groups': groups,
        'created': created, 'updated': changed, 'unchanged': len(rows) - created - changed,
        'not_in_file': missing_qs.count(), 'deactivate_missing': bool(deactivate_missing),
        'with_issues': sum(1 for r in rows.values() if r['issues']),
        'missing_columns': info['missing_columns'], 'has_item_id': info['has_item_id'], 'errors': info['errors'][:50],
        'sample': [{k: r.get(k, '') for k in ('code', 'customer', 'line', 'site', 'monday_group', 'code_type', 'monday_status',
                                              'description', 'name', 'family', 'status', 'base_version')}
                   | {'issues': r['issues']} for r in list(rows.values())[:15]],
        'applied': False,
    }
    if not apply:
        return result

    keep = None if deactivate_missing else model.objects.values_list('monday_item_id', flat=True)
    log = MondaySync.objects.create(kind=kind, board_id='file', started_by=user if getattr(user, 'pk', None) else None)
    log.created, log.updated, log.deactivated = _upsert(model, rows, fields, timezone.now(), keep)
    log.ok = True
    log.total = len(rows)
    log.with_issues = result['with_issues']
    note = f' (그룹: {", ".join(groups)})' if groups else ''
    log.message = f'엑셀 {filename or "파일"}에서 {len(rows)}건을 넣었습니다.{note}'
    log.save()
    result.update(applied=True, created=log.created, updated=log.updated, deactivated=log.deactivated, message=log.message)
    return result


def template_xlsx(kind):
    """직접 작성용 양식 (.xlsx): 머리글 + 예시 한 줄."""
    conf = KINDS[kind]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = conf['label']
    ws.append(conf['template'])
    ws.append(conf['example'])
    for i, title in enumerate(conf['template'], start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = max(14, len(title) * 2 + 4)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
