"""monday에서 기준정보 가져오기 (PJT 코드, 고객사 코드, 미래로 제품 버전).

- 관리자가 화면의 'monday에서 가져오기' 버튼을 누를 때만 실행한다 (자동 주기 없음).
- 토큰: 환경변수 MONDAY_API_TOKEN, 없으면 /etc/itam/monday.env 의 MONDAY_API_TOKEN=... 줄.
  토큰은 코드·저장소에 넣지 않는다.
- 보드·그룹 (환경변수 또는 /etc/itam/monday.env 로 바꿀 수 있음):
    MONDAY_PJT_BOARD_ID        '프로젝트 코드' 보드 (기본 5143996341)
    MONDAY_PJT_GROUPS          가져올 그룹 이름, 쉼표로 여러 개 (기본 '{year}년 매출, {next}년 매출' = 올해·내년 매출 그룹).
                               {year}는 가져오는 날의 연도(한국 시간), {next}는 그 다음 해로 바뀐다. 예: '{year}년 매출, 2025년 매출'.
                               비우면 전체
    MONDAY_CUSTOMER_BOARD_ID   '고객사 코드' 보드 (기본 5560608175)
    MONDAY_PRODUCT_BOARD_ID    '제품 버전' 보드 (기본 5564157174)
- 서버가 api.monday.com 에 접속할 수 있어야 한다. monday에는 읽기만 한다.
"""
import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from .models import CustomerCode, MondaySync, PjtCode, ProductVersion

API_URL = 'https://api.monday.com/v2'
API_VERSION = '2024-10'
DEFAULT_PJT_BOARD_ID = '5143996341'
DEFAULT_PJT_GROUPS = '{year}년 매출, {next}년 매출'   # 내년 코드를 연말에 미리 씀 (2026-12-22)
DEFAULT_CUSTOMER_BOARD_ID = '5560608175'
DEFAULT_PRODUCT_BOARD_ID = '5564157174'
CONF_FILE = Path('/etc/itam/monday.env')
PAGE_SIZE = 500
TIMEOUT = 60

# 보드 열 ID → 표 칸
PJT_COLUMNS = {'label': 'code_type', 'status': 'monday_status', 'color': 'monday_year'}
CUSTOMER_COLUMNS = {'board_relation7': 'customer', 'board_relation9': 'line', 'board_relation6': 'site',
                    'board_relation5': 'customer_group', 'long_text': 'description'}
PRODUCT_COLUMNS = {'text': 'name', 'board_relation': 'family', 'color': 'status', 'base___': 'base_version',
                   'long_text': 'description'}

# H26-SEC15L-IRS40-01 : H연도2 - 고객사3+라인3 - 제품3+버전2 - 구분2
CODE_RE = re.compile(r'^H(\d{2})-([A-Za-z0-9]{6})-([A-Za-z0-9]{5})-([A-Za-z0-9]{2})$')
# ADC60 → ADC + 60, M-ATOMS10 → M-ATOMS + 10
PRODUCT_RE = re.compile(r'^(.*\D)(\d{2})$')
INVISIBLE_RE = re.compile('[﻿​‌‍⁠ ]')
INVISIBLE_ISSUE = '보이지 않는 글자·앞뒤 공백 있음'
DUP_ISSUE = 'monday에 같은 코드가 여러 건'


class MondayError(Exception):
    """화면에 그대로 보여 줄 수 있는 문장으로 만든다."""


def _conf():
    conf = {}
    try:
        for line in CONF_FILE.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                conf[k.strip()] = v.strip().strip('"\'')
    except OSError:
        pass
    return conf


def get_setting(key, default=''):
    if key in os.environ:
        return os.environ[key].strip()
    return _conf().get(key, default).strip()


def pjt_board_id():
    return get_setting('MONDAY_PJT_BOARD_ID', DEFAULT_PJT_BOARD_ID)


def pjt_groups(today=None):
    """가져올 그룹 이름 목록. 빈 목록 = 전체. '{year}'는 오늘(settings.TIME_ZONE, 한국 시간)의 연도, '{next}'는 다음 해로 바꾼다."""
    year = (today or timezone.localdate()).year
    return [g.strip().replace('{year}', str(year)).replace('{next}', str(year + 1))
            for g in get_setting('MONDAY_PJT_GROUPS', DEFAULT_PJT_GROUPS).split(',') if g.strip()]


def customer_board_id():
    return get_setting('MONDAY_CUSTOMER_BOARD_ID', DEFAULT_CUSTOMER_BOARD_ID)


def product_board_id():
    return get_setting('MONDAY_PRODUCT_BOARD_ID', DEFAULT_PRODUCT_BOARD_ID)


def is_configured():
    return bool(get_setting('MONDAY_API_TOKEN'))


def _post(query, variables):
    token = get_setting('MONDAY_API_TOKEN')
    if not token:
        raise MondayError('monday API 토큰이 설정되지 않았습니다. 서버의 /etc/itam/monday.env 에 '
                          'MONDAY_API_TOKEN=... 을 적고 서비스를 다시 시작해 주세요.')
    req = urllib.request.Request(
        API_URL, data=json.dumps({'query': query, 'variables': variables}).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Authorization': token, 'API-Version': API_VERSION},
        method='POST')
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
            data = json.loads(res.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise MondayError('monday가 토큰을 거부했습니다. 토큰이 맞는지, 보드를 볼 권한이 있는지 확인해 주세요.')
        raise MondayError(f'monday 응답 오류 ({e.code}). 잠시 뒤 다시 시도해 주세요.')
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise MondayError(f'monday에 접속할 수 없습니다. 서버가 인터넷(api.monday.com)에 접속할 수 있는지 확인해 주세요. ({e})')
    if data.get('errors') or data.get('error_message'):
        msg = (data.get('errors') or [{}])[0].get('message') or data.get('error_message')
        raise MondayError(f'monday가 요청을 처리하지 못했습니다: {msg}')
    return data.get('data') or {}


def fetch_items(board_id, column_ids):
    """보드의 모든 항목: [{id, name, updated_at, group:{title}, column_values:[{id,text}]}].

    다른 보드와 연결한 열은 text가 비어 오고 display_value에 연결된 항목 이름이 온다.
    """
    fields = ('id name updated_at group { title } column_values(ids: [%s]) '
              '{ id text ... on BoardRelationValue { display_value } }'
              % ', '.join(f'"{c}"' for c in column_ids))
    first = 'query ($b: [ID!]) { boards(ids: $b) { name items_page(limit: %d) { cursor items { %s } } } }' % (PAGE_SIZE, fields)
    nxt = 'query ($c: String!) { next_items_page(limit: %d, cursor: $c) { cursor items { %s } } }' % (PAGE_SIZE, fields)
    boards = _post(first, {'b': [str(board_id)]}).get('boards') or []
    if not boards:
        raise MondayError(f'monday 보드({board_id})를 찾을 수 없습니다. 보드 ID와 토큰 권한을 확인해 주세요.')
    page = boards[0].get('items_page') or {}
    items = list(page.get('items') or [])
    cursor = page.get('cursor')
    while cursor:
        page = _post(nxt, {'c': cursor}).get('next_items_page') or {}
        items += page.get('items') or []
        cursor = page.get('cursor')
    return items


def fetch_pjt_items(board_id):
    return fetch_items(board_id, list(PJT_COLUMNS))


def fetch_customer_items(board_id):
    return fetch_items(board_id, list(CUSTOMER_COLUMNS))


def fetch_product_items(board_id):
    return fetch_items(board_id, list(PRODUCT_COLUMNS))


def clean_name(name):
    raw = name or ''
    code = INVISIBLE_RE.sub('', raw).strip()
    return code, ([INVISIBLE_ISSUE] if code != raw else [])


def parse_code(name):
    """monday 이름 → (code, 나눈 값 dict, 확인할 점 list). 코드 글자는 바꾸지 않는다."""
    code, issues = clean_name(name)
    parts = dict(sales_year='', customer='', line='', product='', version='', suffix='')
    m = CODE_RE.match(code)
    if not m:
        issues.append('형식 불일치 (H연도-고객사3라인3-제품3버전2-구분2)')
        return code, parts, issues
    yy, cust_line, prod, suffix = m.groups()
    if cust_line != cust_line.upper() or prod != prod.upper() or suffix != suffix.upper():
        issues.append('소문자 포함')
    cust_line, prod = cust_line.upper(), prod.upper()
    parts.update(sales_year=f'20{yy}', customer=cust_line[:3], line=cust_line[3:],
                 product=prod[:3], version=prod[3:], suffix=suffix.upper())
    return code, parts, issues


def _dt(value):
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=dt_timezone.utc)


def _cols(item, mapping, limit=50):
    vals = {c.get('id'): (c.get('text') or c.get('display_value') or '') for c in (item.get('column_values') or [])}
    return {field: (vals.get(col, '') if field == 'description' else vals.get(col, '')[:limit])
            for col, field in mapping.items()}


def _upsert(model, rows, fields, now, board_ids=None):
    """rows: {monday_item_id: {칸: 값}} → (추가, 바뀜, 사라짐).

    board_ids: 이번에 monday 보드에 있던 항목 ID 전체 (가져오지 않은 그룹 포함). 여기에 없는 항목만
    is_active=False로 바꾼다. 그래서 해가 바뀌어 올해 그룹만 가져와도 지난해 코드는 그대로 남는다.
    비우면 rows를 기준으로 한다.
    """
    for r in rows.values():
        r['is_active'] = True
    fields = list(fields) + ['is_active']
    with transaction.atomic():
        existing = {o.monday_item_id: o for o in model.objects.all()}
        new_objs, changed, seen = [], 0, []
        for mid, r in rows.items():
            o = existing.get(mid)
            if o is None:
                new_objs.append(model(monday_item_id=mid, synced_at=now, **r))
                continue
            if any(getattr(o, f) != r[f] for f in fields):
                for f in fields:
                    setattr(o, f, r[f])
                changed += 1
            o.synced_at = now
            seen.append(o)
        model.objects.bulk_create(new_objs, batch_size=500)
        model.objects.bulk_update(seen, fields + ['synced_at'], batch_size=500)
        keep = set(rows) | set(board_ids or ())
        gone = model.objects.filter(is_active=True).exclude(monday_item_id__in=keep).update(is_active=False)
    return len(new_objs), changed, gone


def _mark_dups(rows):
    dup = {c for c, n in Counter(r['code'].upper() for r in rows.values()).items() if n > 1}
    for r in rows.values():
        if r['code'].upper() in dup:
            r['issues'] = r['issues'] + [DUP_ISSUE]


def _run(kind, board_id, user, fetch, build, model, fields, note=''):
    log = MondaySync.objects.create(kind=kind, board_id=board_id, started_by=user if getattr(user, 'pk', None) else None)
    try:
        items = fetch(board_id)
    except MondayError as e:
        log.message = str(e)
        log.save()
        return log
    rows = build(items)
    _mark_dups(rows)
    board_ids = {str(it['id']) for it in items}
    log.created, log.updated, log.deactivated = _upsert(model, rows, fields, timezone.now(), board_ids)
    log.ok = True
    log.total = len(rows)
    log.with_issues = sum(1 for r in rows.values() if r['issues'])
    log.message = f'{len(rows)}건을 가져왔습니다.{note}'
    log.save()
    return log


PJT_FIELDS = ('code', 'raw_name', 'sales_year', 'customer', 'line', 'product', 'version', 'suffix',
              'monday_group', 'code_type', 'monday_status', 'monday_year', 'monday_updated_at', 'issues')
CUSTOMER_FIELDS = ('code', 'raw_name', 'customer', 'line', 'site', 'customer_group', 'description',
                   'monday_updated_at', 'issues')


def build_pjt_rows(items, groups):
    """monday 항목 목록 → {항목 ID: PjtCode 칸}. groups에 든 그룹만 (빈 목록 = 전체)."""
    rows = {}
    for it in items:
        group = ((it.get('group') or {}).get('title') or '')
        if groups and group not in groups:
            continue
        code, parts, issues = parse_code(it.get('name'))
        rows[str(it['id'])] = dict(code=code, raw_name=it.get('name') or '', **parts, monday_group=group[:100],
                                   **_cols(it, PJT_COLUMNS), monday_updated_at=_dt(it.get('updated_at')), issues=issues)
    return rows


def build_customer_rows(items):
    """monday 항목 목록 → {항목 ID: CustomerCode 칸}."""
    rows = {}
    for it in items:
        code, issues = clean_name(it.get('name'))
        if len(code) != 6:
            issues.append('고객사3+라인3 (6자리)이 아님')
        rows[str(it['id'])] = dict(code=code, raw_name=it.get('name') or '', **_cols(it, CUSTOMER_COLUMNS),
                                   monday_updated_at=_dt(it.get('updated_at')), issues=issues)
    return rows


PRODUCT_FIELDS = ('code', 'raw_name', 'product', 'version', 'name', 'family', 'status', 'base_version', 'description',
                  'monday_updated_at', 'issues')
NO_VERSION_ISSUE = '이름 끝에 버전(숫자 2자리) 없음'


def split_product(code):
    """'ADC60' → ('ADC', '60'). 끝이 두 자리 숫자가 아니면 (전체, '')."""
    m = PRODUCT_RE.match(code)
    return (m.group(1).upper(), m.group(2)) if m else (code.upper(), '')


def build_product_rows(items):
    """monday 항목 목록 → {항목 ID: ProductVersion 칸}."""
    rows = {}
    for it in items:
        code, issues = clean_name(it.get('name'))
        product, version = split_product(code)
        if not version:
            issues.append(NO_VERSION_ISSUE)
        rows[str(it['id'])] = dict(code=code, raw_name=it.get('name') or '', product=product, version=version,
                                   **_cols(it, PRODUCT_COLUMNS, limit=100),
                                   monday_updated_at=_dt(it.get('updated_at')), issues=issues)
    return rows


def sync_pjt_codes(user=None, fetch=None, groups=None):
    """'프로젝트 코드' 보드 → PjtCode. groups(그룹 이름 목록)에 든 항목만 가져온다 (빈 목록 = 전체).

    기본 그룹은 올해·내년 매출 그룹. 가져오지 않은 그룹의 코드는 건드리지 않고,
    monday 보드에서 지워진 코드만 is_active=False가 된다. fetch는 테스트용.
    """
    groups = pjt_groups() if groups is None else groups
    note = f' (그룹: {", ".join(groups)})' if groups else ''
    return _run('pjt', pjt_board_id(), user, fetch or fetch_pjt_items, lambda items: build_pjt_rows(items, groups),
                PjtCode, PJT_FIELDS, note)


def sync_customer_codes(user=None, fetch=None):
    """'고객사 코드' 보드 → CustomerCode (전체)."""
    return _run('cust', customer_board_id(), user, fetch or fetch_customer_items, build_customer_rows,
                CustomerCode, CUSTOMER_FIELDS)


def sync_products(user=None, fetch=None):
    """'제품 버전' 보드 → ProductVersion (전체)."""
    return _run('prod', product_board_id(), user, fetch or fetch_product_items, build_product_rows,
                ProductVersion, PRODUCT_FIELDS)


def sync_all(user=None, fetch_pjt=None, fetch_customer=None, fetch_product=None):
    """버튼 한 번: 고객사 코드 → PJT 코드 → 제품 버전 순서로 가져온다. 하나가 실패해도 나머지는 진행한다."""
    return [sync_customer_codes(user, fetch_customer), sync_pjt_codes(user, fetch_pjt), sync_products(user, fetch_product)]


def site_map():
    """고객사+라인 코드(대문자) → 사이트 목록 (monday 순서, 중복 제거)."""
    m = {}
    for code, site in CustomerCode.objects.filter(is_active=True).values_list('code', 'site'):
        sites = m.setdefault(code.upper(), [])
        for s in [x.strip() for x in site.split(',') if x.strip()]:
            if s not in sites:
                sites.append(s)
    return m
