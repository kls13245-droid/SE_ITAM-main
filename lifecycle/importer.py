"""monday 보드 이관 (2026-12-09 결정: monday 보드 폐기, ITAM에서 관리).

- 'SE파트 - H/W EOL 및 EOSL' 보드 엑셀 → 모델 수명 주기 (catalog.ModelLifecycle)   kind='eol'
- '[라이센스]구독 라이센스 관리' 보드 엑셀 → 구독 라이선스 + 기간 + 키(암호화)        kind='sub'
- 서버 현황(FieldAsset)의 '워런티 종료' 칸 → 워런티 기간 첫 줄                       seed_field_warranty()

monday '엑셀로 내보내기' 파일을 그대로 읽는다 (맨 위 보드 이름 → 그룹 제목 → 머리글(Name …) → 항목 → 하위 아이템).
먼저 검사 결과(미리 보기)만 돌려주고, apply=True일 때 저장한다. 여러 번 넣어도 같은 줄이 두 번 생기지 않는다.
라이선스 키 값은 미리 보기 결과에 넣지 않는다 ('키 있음'만 표시).
"""
import datetime
import re

from django.db import transaction

from assets.services import ValidationError
from core.fileimport import read_rows

from . import crypto


def _norm(v):
    return ''.join(str(v or '').split()).lower()


NAME_HEADERS = {_norm(h) for h in ('Name', '이름', '아이템', '항목', '모델', '제품명')}
SUB_HEADERS = {_norm(h) for h in ('Subitems', '하위 아이템', '하위아이템', 'Subitem')}

COLUMNS = {
    'eol': {
        'category': ('분류',), 'maker': ('제조사',), 'group': ('그룹', 'Group'),
        'eol': ('EOL(단종)', 'EOL', '단종', 'EOL (판매 종료)'), 'eosl': ('EOSL(서비스만료)', 'EOSL', '서비스만료', 'EOSL (기술지원 종료)'),
        'successor': ('대체품', '대체 모델'), 'note': ('비고', '메모'),
    },
    'sub': {
        'group': ('그룹', 'Group'), 'product': ('제품',), 'key': ('라이센스 키', '라이선스 키', '라이센스키', '라이선스키'),
        'end': ('만료일', '종료일'), 'start': ('시작일',), 'qty': ('수량(Core)', '수량', '수량 (Core)'), 'ver': ('VER', '버전', '제품 버전'),
    },
}
LABEL = {'eol': 'H/W EOL·EOSL', 'sub': '구독 라이선스'}


def _header(row, kind):
    if not row or not row[0] or _norm(row[0]) not in NAME_HEADERS:
        return None
    wanted = {_norm(t): col for col, titles in COLUMNS[kind].items() for t in titles}
    cols = {0: 'name'}
    for i, cell in enumerate(row[1:], start=1):
        n = _norm(cell)
        if n in wanted and wanted[n] not in cols.values():
            cols[i] = wanted[n]
    return cols if len(cols) >= 2 else None


def parse(rows, kind):
    """줄 목록 → 항목 목록 [{name, group, <열>: 값, row}]."""
    items, header, group, pending = [], None, '', ''
    nonblank = [i for i, r in enumerate(rows) if any(r)]
    for idx, row in enumerate(rows):
        filled = [c for c in row if c]
        if not filled:
            continue
        h = _header(row, kind)
        if h is not None:
            header, group, pending = h, pending or group, ''
            continue
        if not row[0] or _norm(row[0]) in SUB_HEADERS:
            continue                      # 하위 아이템
        if len(filled) == 1:
            later = [i for i in nonblank if i > idx]
            if later and _header(rows[later[0]], kind) is not None:
                pending = row[0]           # 그룹 제목 (또는 맨 위 보드 이름)
                continue
        if header is None:
            continue
        get = {field: (row[i] if i < len(row) else '') for i, field in header.items()}
        if not get.get('name'):
            continue
        get['group'] = get.get('group') or group
        get['row'] = idx + 1
        items.append(get)
    if header is None:
        raise ValidationError("머리글 줄을 찾지 못했습니다. 첫 칸이 'Name'인 줄이 있어야 합니다 (monday '엑셀로 내보내기' 파일).")
    return items


def parse_date(text):
    s = (text or '').strip()
    if not s or _norm(s) in ('n/a', 'na', '-'):
        return None
    s = s.split(' ')[0].split('T')[0].replace('.', '-').replace('/', '-')
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})$', s)
        if m:
            try:
                return datetime.date(*map(int, m.groups()))
            except ValueError:
                pass
    raise ValidationError(f'날짜를 읽을 수 없습니다: {text}')


# ---------------------------------------------------------------------------
# EOL·EOSL
# ---------------------------------------------------------------------------
MAKER_ALIASES = [
    (('HPE', 'HP'), 'HPE'), (('DELLEMC', 'DELL-EMC'), 'Dell EMC'), (('DELL',), 'Dell'),
    (('PURESTORAGE', 'PURESTRAOGE', 'PURE'), 'Pure Storage'), (('NETAPP',), 'NetApp'), (('ARUBA',), 'Aruba'),
    (('CISCO',), 'Cisco'), (('NVIDIA',), 'NVIDIA'), (('LENOVO',), 'Lenovo'), (('VMWARE',), 'VMware'),
    (('MICROSOFT', 'MS'), 'Microsoft'), (('REDHAT',), 'Red Hat'),
]
ALIAS = {a: name for aliases, name in MAKER_ALIASES for a in aliases}
TYPOS = {'INSTATNT': 'Instant', 'PURESTRAOGE': 'PureStorage'}
DESCRIPTORS = {'L2', 'L3', '10G', '25G', '40G', '100G', 'SAN', 'SWITCH', 'SERVER', 'STORAGE'}
MODEL_PREFIX_MAKER = {'MDS': 'Cisco', 'FA': 'Pure Storage', 'AFF': 'NetApp', 'FAS': 'NetApp'}


def guess_category(group, given=''):
    from catalog.models import ModelLifecycle
    g = (given or '').strip().lower()
    for key, label in ModelLifecycle.CATEGORY_CHOICES:
        if g in (key, label.lower()):
            return key
    t = (group or '').lower()
    if 'server' in t or '서버' in t:
        return 'server'
    if 'storage' in t or '스토리지' in t:
        return 'storage'
    if 'gpu' in t:
        return 'gpu'
    if 'switch' in t or '스위치' in t:
        return 'switch'
    if 's/w' in t or 'software' in t or 'os' == t:
        return 'software'
    return 'etc'


def group_maker(group, category):
    up = (group or '').upper().replace(' ', '')
    for aliases, name in MAKER_ALIASES:
        if any(up.startswith(a) for a in aliases):
            return name
    return 'NVIDIA' if category == 'gpu' else ''


def split_name(name, group, category, maker_given=''):
    """monday 이름 'HPE DL20 GEN10' → (제조사, 모델, 고친 점 목록)."""
    fixes = []
    words = name.split()
    fixed = []
    for w in words:
        if w.upper() in TYPOS and w.upper() not in ALIAS:
            fixes.append(f'{w} → {TYPOS[w.upper()]}')
            w = TYPOS[w.upper()]
        fixed.append(w)
    maker = maker_given.strip()
    model_words = list(fixed)
    pos = next((i for i, w in enumerate(fixed) if w.upper().replace('-', '') in ALIAS), None)
    if pos is not None:
        raw = fixed[pos].upper().replace('-', '')
        if raw == 'PURESTRAOGE':
            fixes.append(f'{fixed[pos]} → Pure Storage')
        maker = maker or ALIAS[raw]
        model_words = fixed[pos + 1:]
    while model_words and model_words[0].upper() in DESCRIPTORS:
        model_words = model_words[1:]
    if not model_words:
        model_words = fixed
    if not maker:
        first = re.split(r'[-\s]', model_words[0])[0].upper()
        maker = MODEL_PREFIX_MAKER.get(first) or group_maker(group, category)
    if not maker:
        fixes.append('제조사를 찾지 못함 → 확인 필요')
    return maker, ' '.join(model_words), fixes


def build_eol(items):
    """항목 → 저장할 줄 목록. 대체품은 이름(글자)으로 두고 저장 때 연결한다."""
    out = []
    for it in items:
        category = guess_category(it.get('group'), it.get('category'))
        maker, model, fixes = split_name(it['name'], it.get('group'), category, it.get('maker', ''))
        warn = list(fixes)
        try:
            eol, eosl = parse_date(it.get('eol')), parse_date(it.get('eosl'))
        except ValidationError as e:
            eol = eosl = None
            warn.append(str(e))
        raw_note = (it.get('note') or '').strip()
        na = _norm(raw_note) in ('n/a', 'na')
        note = '' if na else raw_note
        announce = 'announced' if (eol or eosl) else ('none' if na else 'unknown')
        out.append({
            'row': it['row'], 'source_name': it['name'], 'group': it.get('group', ''), 'category': category,
            'maker': maker, 'model': model, 'eol_date': eol, 'eosl_date': eosl, 'announce': announce,
            'successor_name': (it.get('successor') or '').strip(), 'note': note,
            'extended': '연장' in raw_note, 'warnings': warn,
        })
    return out


def _find_model(rows_by_key, existing, name, category):
    key = re.sub(r'[\s\-_]+', '', name).upper()
    same = [k for k in rows_by_key if k[0] == category and re.sub(r'[\s\-_]+', '', k[2]).upper() == key]
    if same:
        return same[0]
    anyc = [k for k in rows_by_key if re.sub(r'[\s\-_]+', '', k[2]).upper() == key]
    if len(anyc) == 1:
        return anyc[0]
    ex = [m for m in existing if re.sub(r'[\s\-_]+', '', m.model).upper() == key]
    ex.sort(key=lambda m: m.category != category)
    return (ex[0].category, ex[0].maker, ex[0].model) if ex else None


def import_eol(rows_, apply=False, user=None):
    from catalog.models import ModelLifecycle
    rows = build_eol(parse(rows_, 'eol'))
    if not rows:
        raise ValidationError('파일에서 모델을 한 줄도 찾지 못했습니다.')
    existing = list(ModelLifecycle.objects.all())
    ex_map = {(m.category, m.maker.upper(), m.model.upper()): m for m in existing}
    by_key, created, updated, unchanged, dups = {}, 0, 0, 0, []
    for r in rows:
        k = (r['category'], r['maker'], r['model'])
        if k in by_key:
            dups.append(r['source_name'])
            r['warnings'].append('파일 안에 같은 모델이 또 있음 → 뒤 줄 무시')
            r['skip'] = True
            continue
        by_key[k] = r
        old = ex_map.get((r['category'], r['maker'].upper(), r['model'].upper()))
        if not old:
            r['action'] = 'create'
            created += 1
        elif (old.eol_date, old.eosl_date, old.announce) != (r['eol_date'], r['eosl_date'], r['announce']) \
                or (r['note'] and r['note'] not in old.note):
            r['action'] = 'update'
            updated += 1
        else:
            r['action'] = 'same'
            unchanged += 1
    for r in rows:
        if r.get('skip') or not r['successor_name']:
            continue
        target = _find_model(by_key, existing, r['successor_name'], r['category'])
        if target:
            r['successor'] = target
        else:
            r['warnings'].append(f"대체품 '{r['successor_name']}' 모델이 없음 → 메모로 남김")
    result = {
        'kind': 'eol', 'label': LABEL['eol'], 'read': len(rows), 'created': created, 'updated': updated,
        'unchanged': unchanged, 'with_warnings': sum(1 for r in rows if r['warnings']), 'applied': False,
        'rows': [{
            'row': r['row'], 'source_name': r['source_name'], 'group': r['group'], 'category': r['category'],
            'maker': r['maker'], 'model': r['model'], 'eol_date': r['eol_date'].isoformat() if r['eol_date'] else None,
            'eosl_date': r['eosl_date'].isoformat() if r['eosl_date'] else None, 'announce': r['announce'],
            'successor': ' '.join(r['successor'][1:]) if r.get('successor') else (r['successor_name'] or ''),
            'note': r['note'], 'action': 'skip' if r.get('skip') else r.get('action'), 'warnings': r['warnings'],
        } for r in rows],
    }
    if not apply:
        return result
    with transaction.atomic():
        saved = {}
        for k, r in by_key.items():
            old = ex_map.get((r['category'], r['maker'].upper(), r['model'].upper()))
            obj = old or ModelLifecycle(category=r['category'], maker=r['maker'], model=r['model'])
            obj.eol_date, obj.eosl_date, obj.announce = r['eol_date'], r['eosl_date'], r['announce']
            if r['note'] and r['note'] not in obj.note:
                obj.note = (obj.note + '\n' if obj.note else '') + r['note']
            if not obj.source:
                obj.source = 'monday SE파트 - H/W EOL 및 EOSL 보드'
            obj._change_reason = 'monday 이관' + (f" ({r['note']})" if r['extended'] else '')
            obj.save()
            saved[k] = obj
        for r in rows:
            if r.get('skip') or not r['successor_name']:
                continue
            obj = saved[(r['category'], r['maker'], r['model'])]
            tgt = r.get('successor')
            target = saved.get(tgt) if tgt else None
            if tgt and not target:
                target = ModelLifecycle.objects.filter(category=tgt[0], maker=tgt[1], model=tgt[2]).first()
            if target and target.pk != obj.pk:
                if obj.successor_id != target.pk:
                    obj.successor = target
                    obj._change_reason = 'monday 이관: 대체품 연결'
                    obj.save()
            elif f"대체품: {r['successor_name']}" not in obj.note:
                obj.note = (obj.note + '\n' if obj.note else '') + f"대체품: {r['successor_name']}"
                obj._change_reason = 'monday 이관: 대체품 메모'
                obj.save()
    result.update(applied=True, message=f"모델 {len(by_key)}개를 넣었습니다 (새로 {created}, 바뀜 {updated}, 같음 {unchanged}).")
    return result


# ---------------------------------------------------------------------------
# 구독 라이선스
# ---------------------------------------------------------------------------
EDITIONS = ('Enterprise Plus', 'Enterprise', 'Standard', 'Datacenter', 'Foundation', 'Essentials Plus', 'Essentials',
            'Premium', 'Basic')


def split_product(text):
    """'VMware vSphere 8 Standard Subscription (Supports …)' → (제조사, 제품명, 버전, 에디션)."""
    s = re.sub(r'\(.*?\)', '', text or '').strip()
    maker = ''
    for w in s.split():
        if w.upper().replace('-', '') in ALIAS:
            maker = ALIAS[w.upper().replace('-', '')]
            break
    if not maker and re.search(r'red\s*hat|rhel', s, re.I):
        maker = 'Red Hat'
    m = re.search(r'\b(\d+(?:\.\d+)?)\b', s)
    version = m.group(1) if m else ''
    tail = s[m.end():] if m else s      # 에디션은 버전 뒤에서 찾는다 ('Red Hat Enterprise Linux 9 Standard')
    edition = next((e for e in EDITIONS if re.search(rf'\b{re.escape(e)}\b', tail, re.I)), '')
    product = s[:m.start()].strip() if m else s
    product = re.sub(r'\bsubscription\b', '', product, flags=re.I).strip() or s
    return maker, product, version, edition


def build_sub(items):
    out = []
    for it in items:
        ver, qty, end = (it.get('ver') or '').strip(), (it.get('qty') or '').strip(), (it.get('end') or '').strip()
        key = (it.get('key') or '').strip()
        if not (ver or qty or end or key or (it.get('product') or '').strip()):
            out.append({'row': it['row'], 'name': it['name'], 'group': it.get('group', ''), 'skip': True,
                        'warnings': ['내용이 없는 줄 → 넣지 않음']})
            continue
        warn = []
        maker, product, version, edition = split_product(ver or it.get('product', ''))
        try:
            end_d, start_d = parse_date(end), parse_date(it.get('start'))
        except ValidationError as e:
            end_d = start_d = None
            warn.append(str(e))
        if not end_d:
            warn.append('만료일 없음 → 기간 줄을 만들지 않음')
        try:
            q = int(float(qty.replace(',', ''))) if qty else 0
        except ValueError:
            q = 0
            warn.append(f'수량을 읽을 수 없음: {qty}')
        warn.append('고객사·PJT 연결 필요 (이름: 현장)')
        out.append({
            'row': it['row'], 'name': it['name'], 'group': it.get('group', ''), 'maker': maker,
            'product_name': product or ver, 'version': version, 'edition': edition, 'quantity': q,
            'basis': 'core', 'start': start_d, 'end': end_d, 'key': key, 'raw_product': ver, 'warnings': warn,
        })
    return out


def import_sub(rows_, apply=False, user=None):
    from .models import License, LicenseKey, LicenseKeyAccess, LicensePeriod
    rows = build_sub(parse(rows_, 'sub'))
    real = [r for r in rows if not r.get('skip')]
    if not real:
        raise ValidationError('파일에서 라이선스를 한 줄도 찾지 못했습니다.')
    has_keys = any(r['key'] for r in real)
    if apply and has_keys and not crypto.is_configured():
        raise ValidationError('파일에 라이선스 키가 있는데 암호화 설정(ITAM_LICENSE_KEY)이 없어 넣을 수 없습니다. '
                              '서버 설정 후 다시 넣어 주세요.')
    created = updated = 0
    for r in real:
        old = License.objects.filter(kind='subscription', name=r['name'], product_name=r['product_name']).first()
        r['existing'] = old
        if old:
            same = old.quantity == r['quantity'] and (not r['end'] or old.periods.filter(kind='use', end=r['end']).exists())
            r['action'] = 'same' if same else 'update'
            updated += 0 if same else 1
        else:
            r['action'] = 'create'
            created += 1
    result = {
        'kind': 'sub', 'label': LABEL['sub'], 'read': len(rows), 'created': created, 'updated': updated,
        'unchanged': sum(1 for r in real if r['action'] == 'same'), 'skipped': len(rows) - len(real),
        'keys': sum(1 for r in real if r['key']), 'crypto_ready': crypto.is_configured(), 'applied': False,
        'rows': [{
            'row': r['row'], 'name': r['name'], 'group': r['group'],
            **({'action': 'skip'} if r.get('skip') else {
                'action': r['action'], 'maker': r['maker'], 'product_name': r['product_name'], 'version': r['version'],
                'edition': r['edition'], 'quantity': r['quantity'], 'basis': r['basis'],
                'start': r['start'].isoformat() if r['start'] else None, 'end': r['end'].isoformat() if r['end'] else None,
                'has_key': bool(r['key']),
            }),
            'warnings': r['warnings'],
        } for r in rows],
    }
    if not apply:
        return result
    with transaction.atomic():
        for r in real:
            lic = r['existing'] or License(kind='subscription', name=r['name'], product_name=r['product_name'],
                                           created_by=user if getattr(user, 'pk', None) else None)
            lic.maker = lic.maker or r['maker']
            lic.version = lic.version or r['version']
            lic.edition = lic.edition or r['edition']
            lic.basis, lic.quantity = r['basis'], r['quantity']
            lic.source = lic.source or 'monday [라이센스]구독 라이센스 관리 보드'
            if r['raw_product'] and r['raw_product'] not in lic.note:
                lic.note = (lic.note + '\n' if lic.note else '') + f"monday VER: {r['raw_product']}"
            lic._change_reason = 'monday 이관'
            lic.save()
            if r['end'] and not lic.periods.filter(kind='use', end=r['end']).exists():
                LicensePeriod.objects.create(license=lic, kind='use', start=r['start'], end=r['end'], reason='import',
                                             note='monday 이관', created_by=user if getattr(user, 'pk', None) else None)
            if r['key']:
                known = [crypto.decrypt(k.secret) for k in lic.keys.all()]
                if r['key'] not in known:
                    k = LicenseKey.objects.create(license=lic, label='monday 이관', secret=crypto.encrypt(r['key']),
                                                  hint=crypto.hint(r['key']),
                                                  created_by=user if getattr(user, 'pk', None) else None)
                    LicenseKeyAccess.objects.create(key=k, license=lic, key_label=f'{lic} · {k.label}', action='import',
                                                    user=user if getattr(user, 'pk', None) else None)
    result.update(applied=True, message=f'구독 라이선스 {len(real)}건을 넣었습니다 (새로 {created}, 바뀜 {updated}). '
                                        'monday 보드의 라이선스 키 칸은 확인 후 지워 주세요.')
    return result


def import_file(kind, data, filename='', apply=False, user=None):
    if kind not in LABEL:
        raise ValidationError('대상이 올바르지 않습니다.')
    rows = read_rows(data, filename)
    result = (import_eol if kind == 'eol' else import_sub)(rows, apply=apply, user=user)
    result['file_name'] = filename
    return result


# ---------------------------------------------------------------------------
# 서버 현황 '워런티 종료' 칸 → 워런티 기간 첫 줄
# ---------------------------------------------------------------------------
def seed_field_warranty(apply=False, user=None):
    """서버 현황(FieldAsset) 중 S/N과 워런티 종료일이 있고, 워런티 기간 줄이 아직 없는 장비만."""
    from assets.models import FieldAsset
    from .models import WarrantyPeriod
    have = {s.upper() for s in WarrantyPeriod.objects.values_list('serial_number', flat=True)}
    todo, no_sn, seen = [], 0, set()
    for fa in FieldAsset.objects.exclude(warranty_end__isnull=True).order_by('id'):
        sn = (fa.serial_number or '').strip()
        if not sn:
            no_sn += 1
            continue
        if sn.upper() in have or sn.upper() in seen:
            continue
        seen.add(sn.upper())
        todo.append(fa)
    result = {'count': len(todo), 'no_serial': no_sn, 'already': len(have), 'applied': False,
              'sample': [{'serial_number': f.serial_number, 'hostname': f.hostname, 'model_name': f.model_name,
                          'end': f.warranty_end.isoformat()} for f in todo[:15]]}
    if apply:
        from simple_history.utils import bulk_create_with_history
        bulk_create_with_history([WarrantyPeriod(
            serial_number=f.serial_number.strip(), hostname=f.hostname, model_name=f.model_name, end=f.warranty_end,
            reason='import', note='H/W 현황 워런티 종료 칸에서 옮김', created_by=user if getattr(user, 'pk', None) else None,
        ) for f in todo], WarrantyPeriod)
        result.update(applied=True, message=f'워런티 기간 {len(todo)}건을 만들었습니다.')
    return result
