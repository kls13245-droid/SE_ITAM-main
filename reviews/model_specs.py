"""NW·ETC 모델 ↔ Spec 연결 (ModelSpecLink)

선택 목록은 제조사 단위(모델_{구분}_{제조사}, Spec_{구분}_{제조사})라서, 모델을 골라도 어느 Spec인지 모른다.
이 모듈은 모델별 기준 Spec을 관리한다.
  - 구매 사양 화면: 모델을 고르면 Spec이 비었거나 이전 모델의 기준 Spec 그대로일 때만 새 모델의 Spec으로 채운다.
  - 공식 사양 초안(model_spec_data.SPECS)을 넣고, 담당자가 '확인'으로 바꾼다 (PCIe 슬롯과 같은 방식).
  - 같은 포트 구성인데 글자만 다른 Spec 값(중복 후보)을 찾아 하나로 합친다. 합친 표기는 별칭으로 남긴다.
"""
import datetime
import re
from collections import Counter, defaultdict

from django.db import transaction

from assets.services import ValidationError

GROUPS = ('스위치', 'Rack', 'KVM', '기타')
STATUSES = ('DRAFT', 'OK')
SEED_REASON = '공식 사양 초안'
MERGE_REASON = '중복 Spec 합치기'


# ---------------------------------------------------------------------------
# 이름 규칙
# ---------------------------------------------------------------------------
def etc_group(kind):
    """ETC 유형 → 선택 목록 이름의 가운데 부분 (SpecEditor etcGroup과 같은 규칙)"""
    k = str(kind or '')
    if re.search('SAN', k, re.I):
        return '스위치'
    if re.search('Rack', k, re.I):
        return 'Rack'
    if re.search('KVM', k, re.I):
        return 'KVM'
    return '기타'


def item_group(item):
    """구매 사양 줄 → 구분 (NW는 모두 스위치)"""
    block = item.get('block') if isinstance(item, dict) else item.block
    kind = item.get('kind') if isinstance(item, dict) else item.kind
    if block == 'nw':
        return '스위치'
    if block == 'etc':
        return etc_group(kind)
    return None


def norm_model(v):
    """'S5248F-ON' / 's5248f on' / 'S5248F' → 같은 열쇠 (Dell 스위치 이름 끝의 -ON은 빼고 비교)"""
    s = re.sub(r'[^0-9A-Z]', '', str(v or '').upper())
    return s[:-2] if s.endswith('ON') and len(s) > 4 else s


def link_key(group, maker, model):
    return f"{group}|{str(maker or '').strip().upper()}|{norm_model(model)}"


def list_names(group, maker):
    return f'모델_{group}_{maker}', f'Spec_{group}_{maker}'


def split_list_name(name):
    """'Spec_스위치_DELL' → ('Spec', '스위치', 'DELL'). 규칙에 안 맞으면 None"""
    parts = str(name or '').split('_', 2)
    if len(parts) != 3 or parts[0] not in ('모델', 'Spec') or not parts[1] or not parts[2]:
        return None
    return tuple(parts)


# ---------------------------------------------------------------------------
# Spec 글자 → 포트 구성 (중복 찾기용)
#   'SFP(1/10/25G)*24 & QSFP(100G)*4' = 'SFP(1/10/25Gb) * 24, QSFP(100GbE) * 4'
#   포트 종류(SFP+·SFP28 → SFP, QSFP28 → QSFP, QSFP28-DD → QSFPDD), 최고 속도, 개수가 같고
#   포트 밖의 글자(예: '(24Active)')도 같으면 같은 구성으로 본다.
# ---------------------------------------------------------------------------
_PORT = re.compile(r'([A-Za-z][A-Za-z0-9+\-]*)\s*\(([^)]*)\)\s*[*xX×]\s*(\d+)')


def _port_type(t):
    s = re.sub(r'[^0-9A-Z]', '', t.upper())
    if s.startswith('QSFP') and 'DD' in s:
        return 'QSFPDD'
    if s.startswith('QSFP'):
        return 'QSFP'
    if s.startswith('SFP'):
        return 'SFP'
    if s.startswith('RJ') or 'BASET' in s:
        return 'RJ45'
    return s


def signature(value):
    v = str(value or '')
    ports = []
    for m in _PORT.finditer(v):
        speeds = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', m.group(2))]
        ports.append((_port_type(m.group(1)), max(speeds) if speeds else 0, int(m.group(3))))
    rest = re.sub(r'[^0-9A-Z가-힣]', '', _PORT.sub(' ', v).upper())
    if not ports:
        return ('', rest)
    return (tuple(sorted(ports)), rest)


def same_spec(values, spec):
    """목록 values 중 spec과 같은 구성인 값 (글자 같음 → 포트 구성 같음 순). 없으면 None"""
    squash = lambda s: re.sub(r'\s+', '', str(s or '')).upper()  # noqa: E731
    for v in values:
        if squash(v) == squash(spec):
            return v
    sig = signature(spec)
    hits = [v for v in values if signature(v) == sig]
    return hits[0] if len(hits) >= 1 else None


# ---------------------------------------------------------------------------
# 읽기·저장
# ---------------------------------------------------------------------------
def link_dict(o, listed_keys=None):
    out = {'id': o.id, 'key': link_key(o.group, o.maker, o.model), 'group': o.group, 'maker': o.maker, 'model': o.model,
           'spec': o.spec, 'status': o.status, 'status_label': o.get_status_display(), 'source': o.source,
           'checked_on': o.checked_on.isoformat() if o.checked_on else '', 'note': o.note,
           'updated_at': o.updated_at.isoformat() if o.updated_at else None}
    if listed_keys is not None:
        out['listed'] = out['key'] in listed_keys
    return out


def short_dict(o):
    """구매 사양 화면용 (자동 채우기에 필요한 것만)"""
    return {'key': link_key(o.group, o.maker, o.model), 'spec': o.spec, 'status': o.status}


def _text(v, label, max_len, required=False):
    s = re.sub(r'\s+', ' ', str(v if v is not None else '')).strip()
    if required and not s:
        raise ValidationError(f'{label}을(를) 입력해 주세요.')
    if len(s) > max_len:
        raise ValidationError(f'{label}이(가) 너무 깁니다. ({max_len}자 이하)')
    return s


def _date(v):
    s = str(v or '').strip()
    if not s:
        return None
    if isinstance(v, datetime.date):
        return v
    try:
        return datetime.date.fromisoformat(s[:10])
    except ValueError:
        raise ValidationError('확인일은 2026-12-07 같은 형식으로 입력해 주세요.')


def clean_link(data):
    group = _text(data.get('group'), '구분', 20, required=True)
    if group not in GROUPS:
        raise ValidationError(f"구분은 {', '.join(GROUPS)} 중 하나여야 합니다.")
    maker = _text(data.get('maker'), '제조사', 50, required=True)
    if ' ' in maker:
        raise ValidationError("제조사에는 띄어쓰기 대신 '_'를 써 주세요. (선택 목록 이름과 같게)")
    status = str(data.get('status') or 'DRAFT').upper()
    if status not in STATUSES:
        raise ValidationError('확인 상태는 DRAFT(초안), OK(확인) 중 하나여야 합니다.')
    return {
        'group': group, 'maker': maker,
        'model': _text(data.get('model'), '모델', 100, required=True),
        'spec': _text(data.get('spec'), 'Spec', 150, required=True),
        'status': status, 'source': _text(data.get('source'), '출처', 500),
        'checked_on': _date(data.get('checked_on')), 'note': str(data.get('note') or '').strip()[:2000],
    }


def _find_list(name):
    from catalog.models import MasterList
    return MasterList.objects.filter(name__iexact=name).first()


def _ensure_value(name, value, reason=''):
    """선택 목록에 값이 없으면 더한다 (목록이 없으면 만든다). 이미 있으면 아무것도 안 함. 더했으면 True"""
    from .services import add_list_value
    lst = _find_list(name)
    if lst is not None and value in lst.values:
        return False
    add_list_value(lst.name if lst else name, value)
    return True


def save_link(data, obj=None, sync_lists=True):
    """모델 Spec 저장. sync_lists면 모델·Spec이 선택 목록에 없을 때 목록에도 더한다 (구매 사양에서 고를 수 있게)"""
    from catalog.models import ModelSpecLink
    fields = clean_link(data)
    key = link_key(fields['group'], fields['maker'], fields['model'])
    others = ModelSpecLink.objects.filter(group=fields['group'], maker__iexact=fields['maker'])
    if obj is not None:
        others = others.exclude(pk=obj.pk)
    if any(link_key(o.group, o.maker, o.model) == key for o in others):
        raise ValidationError(f"'{fields['maker']} {fields['model']}'의 Spec이 이미 있습니다.")
    if obj is not None and obj.pk and (obj.group, obj.model, obj.spec) == (fields['group'], fields['model'], fields['spec']):
        sync_lists = False   # 상태·출처만 바꿀 때는 선택 목록을 건드리지 않음
    with transaction.atomic():
        if sync_lists:
            m_name, s_name = list_names(fields['group'], fields['maker'])
            m_list = _find_list(m_name)
            listed = next((v for v in (m_list.values if m_list else []) if norm_model(v) == norm_model(fields['model'])), None)
            if listed:
                fields['model'] = listed
            else:
                _ensure_value(m_name, fields['model'])
            s_list = _find_list(s_name)
            same = next((v for v in (s_list.values if s_list else []) if re.sub(r'\s+', '', v).upper() == re.sub(r'\s+', '', fields['spec']).upper()), None)
            if same:
                fields['spec'] = same
            else:
                _ensure_value(s_name, fields['spec'])
        obj = obj or ModelSpecLink()
        for k, v in fields.items():
            setattr(obj, k, v)
        obj.save()
    return obj


def listed_models():
    """기준정보 모델 목록 [(구분, 제조사, 모델)]"""
    from catalog.models import MasterList
    out = []
    for m in MasterList.objects.filter(name__startswith='모델_'):
        parts = split_list_name(m.name)
        if not parts:
            continue
        out += [(parts[1], parts[2], str(v).strip()) for v in m.values if str(v).strip()]
    return out


def overview():
    """화면 '모델 Spec' 탭: 연결 목록 + 연결 없는 모델 + 중복 Spec 후보"""
    from catalog.models import ModelSpecLink
    links = list(ModelSpecLink.objects.all())
    listed = listed_models()
    listed_keys = {link_key(g, mk, m) for g, mk, m in listed}
    have = {link_key(o.group, o.maker, o.model) for o in links}
    return {
        'items': [link_dict(o, listed_keys) for o in links],
        'missing': [{'group': g, 'maker': mk, 'model': m} for g, mk, m in listed if link_key(g, mk, m) not in have],
        'duplicates': duplicates(links),
        'groups': list(GROUPS),
    }


# ---------------------------------------------------------------------------
# 공식 사양 초안 넣기
# ---------------------------------------------------------------------------
def _untouched(obj):
    return all(h.history_type == '+' or h.history_change_reason == SEED_REASON for h in obj.history.all())


def load_defaults(overwrite=False):
    """model_spec_data.SPECS를 DB에 넣는다 (PCIe 슬롯 초안과 같은 규칙)
    - 없는 모델은 추가. 사용자가 지운 모델은 다시 넣지 않는다
    - 이미 있는 모델은 화면에서 고친 적이 없을 때만 새 초안으로 바꾼다 (overwrite면 고친 것도 덮어씀)
    - 모델이 기준정보 모델 목록에 있으면: 목록의 모델 이름을 쓰고, Spec은 같은 포트 구성의 목록 값을 쓴다.
      같은 구성이 목록에 없으면 Spec 목록에 더한다. 모델이 목록에 없으면 선택 목록은 건드리지 않는다."""
    from catalog.models import ModelSpecLink
    from .model_spec_data import SPECS
    have = {link_key(o.group, o.maker, o.model): o for o in ModelSpecLink.objects.all()}
    deleted = {link_key(h.group, h.maker, h.model) for h in ModelSpecLink.history.filter(history_type='-')}
    added, updated, kept, spec_added = [], [], [], []
    with transaction.atomic():
        for row in SPECS:
            row = dict(row)
            m_name, s_name = list_names(row['group'], row['maker'])
            m_list = _find_list(m_name)
            listed = next((v for v in (m_list.values if m_list else []) if norm_model(v) == norm_model(row['model'])), None)
            if listed:
                row['model'] = listed
                s_list = _find_list(s_name)
                same = same_spec(s_list.values if s_list else [], row['spec'])
                if same:
                    row['spec'] = same
                elif _ensure_value(s_name, row['spec']):
                    spec_added.append(f"{s_name}: {row['spec']}")
            key = link_key(row['group'], row['maker'], row['model'])
            label = f"{row['maker']} {row['model']}"
            obj = have.get(key)
            if obj is not None:
                if not overwrite and not _untouched(obj):
                    kept.append(label)
                    continue
                fields = clean_link(row)
                if all(getattr(obj, k) == v for k, v in fields.items()):
                    continue
                obj._change_reason = SEED_REASON
                save_link(row, obj, sync_lists=False)
                updated.append(label)
                continue
            if key in deleted and not overwrite:
                continue
            obj = ModelSpecLink()
            obj._change_reason = SEED_REASON
            save_link(row, obj, sync_lists=False)
            added.append(label)
    return {'added': added, 'updated': updated, 'kept': kept, 'spec_added': spec_added}


# ---------------------------------------------------------------------------
# 중복 Spec 값 찾기·합치기
# ---------------------------------------------------------------------------
def _usage():
    """(구분, 제조사 대문자, Spec) → 그 값을 쓰는 구매 사양 줄 수"""
    from .models import SpecItem
    c = Counter()
    for it in SpecItem.objects.filter(block__in=('etc', 'nw')).only('block', 'kind', 'maker', 'data'):
        spec = str((it.data or {}).get('spec') or '')
        if spec:
            c[(item_group(it), str(it.maker or '').strip().upper(), spec)] += 1
    return c


def duplicates(links=None):
    """Spec 목록마다 같은 포트 구성인데 글자가 다른 값 묶음.
    남길 값(keep) 제안: 모델 Spec에 연결된 값 → 구매 사양에서 많이 쓴 값 → 목록에서 앞에 있는 값"""
    from catalog.models import MasterList, ModelSpecLink
    links = links if links is not None else list(ModelSpecLink.objects.all())
    linked = {(o.group, o.maker.upper(), o.spec) for o in links}
    usage = _usage()
    out = []
    for m in MasterList.objects.filter(name__startswith='Spec_'):
        parts = split_list_name(m.name)
        if not parts:
            continue
        g, mk = parts[1], parts[2].upper()
        by_sig = defaultdict(list)
        for v in m.values:
            by_sig[signature(v)].append(v)
        for vals in by_sig.values():
            if len(vals) < 2:
                continue
            rows = [{'value': v, 'used': usage[(g, mk, v)], 'linked': (g, mk, v) in linked} for v in vals]
            keep = next((r['value'] for r in rows if r['linked']), None) \
                or max(rows, key=lambda r: r['used'])['value']
            out.append({'list_name': m.name, 'group': g, 'maker': parts[2], 'values': rows, 'keep': keep})
    return out


def merge(list_name, keep, drop):
    """drop 값들을 keep 하나로 합친다.
    - 선택 목록에서 drop 값을 빼고, drop → keep 별칭을 남긴다 (PPT 가져오기 때 같은 값으로 인식)
    - 진행 중인 심의건의 구매 사양 줄에서 drop 값을 keep으로 바꾼다. 완료된 심의건은 그대로 둔다
    - 모델 Spec 연결에 drop 값이 있으면 keep으로 바꾼다"""
    from .models import ReviewCase, SpecItem
    from catalog.models import ModelSpecLink
    from .services import list_dict, save_aliases
    lst = _find_list(list_name)
    parts = split_list_name(lst.name) if lst else None
    if lst is None or not parts or parts[0] != 'Spec':
        raise ValidationError('Spec 목록을 찾을 수 없습니다.')
    keep = str(keep or '').strip()
    drop = [str(d).strip() for d in (drop if isinstance(drop, list) else []) if str(d).strip()]
    if keep not in lst.values:
        raise ValidationError(f"'{keep}'은(는) 이 목록에 없는 값입니다.")
    drop = [d for d in dict.fromkeys(drop) if d != keep]
    if not drop:
        raise ValidationError('합칠 값을 골라 주세요.')
    bad = [d for d in drop if d not in lst.values]
    if bad:
        raise ValidationError(f"목록에 없는 값입니다: {', '.join(bad)}")
    g, mk = parts[1], parts[2].upper()
    reason = f'{MERGE_REASON} → {keep}'
    changed = skipped = links_changed = 0
    with transaction.atomic():
        lst.values = [v for v in lst.values if v not in drop]
        lst._change_reason = reason
        lst.save()
        save_aliases([{'list_name': lst.name, 'alias': d, 'value': keep} for d in drop])
        for it in SpecItem.objects.filter(block__in=('etc', 'nw')).select_related('case'):
            d = it.data or {}
            if d.get('spec') not in drop or item_group(it) != g or str(it.maker or '').strip().upper() != mk:
                continue
            if ReviewCase.STATUS_STAGE.get(it.case.status) == 'DONE':
                skipped += 1
                continue
            it.data = {**d, 'spec': keep}
            it._change_reason = reason
            it.save()
            changed += 1
        for o in ModelSpecLink.objects.filter(group=g, maker__iexact=mk, spec__in=drop):
            o.spec = keep
            o._change_reason = reason
            o.save()
            links_changed += 1
    return {'list': list_dict(lst), 'items_changed': changed, 'items_skipped_done': skipped, 'links_changed': links_changed}
