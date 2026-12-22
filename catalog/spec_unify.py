"""운영 DB 표기 통일 (2026-12-21 강재규 요청, python manage.py unify_specs)

기본은 미리 보기(바꿀 것만 돌려줌). apply=True면 한 트랜잭션으로 반영하고 변경 이력 사유 'Spec 통일'을 남긴다.
여러 번 돌려도 같은 결과 (이미 표준이면 건너뜀).

  1. 장비 모델명   : 서버 현황(FieldAsset)·랙 장비(ServerAsset)·사내 입고(IntakeServer) → spec_norm.norm_model
  2. 선택 목록     : 잘못된 Spec 값 정정, 바뀐 값은 별칭(ValueAlias)으로 남김 (PPT 가져오기 때 같은 값으로 인식)
  3. 구매 사양 줄  : NW·ETC Spec을 모델 기준 Spec으로, SAN '(24Active)'는 Active 칸으로, Rack PDU는 PDU 칸으로,
                     GPU 'L4 24GB' → 'L4',
                     제조사·모델을 선택 목록 표기로. 완료된 심의건도 포함 (이미 만든 PPT·엑셀 파일은 그대로)
  4. 모델별 Spec   : 공식 사양 초안(reviews.model_spec_data) 넣기
"""
from django.db import transaction

from .spec_norm import gpu_name, norm_model, split_active, split_pdu, split_spec

REASON = 'Spec 통일'

# 선택 목록 값 정정: (목록, 지금 값, 표준 값). 표준 값이 목록에 없으면 그 자리에 바꿔 넣는다
LIST_FIXES = [
    ('Spec_스위치_ARUBA', 'RJ45(10/100/1000)*48 & SFP(1/10/25GbE)*4', 'RJ45(1G)*48 & SFP(1G)*4'),
    ('Spec_스위치_ARISTA', 'RJ45(10/100/1000)*48 & SFP(1/10/25GbE)*4', 'RJ45(1G)*48 & SFP(1/10/25G)*4'),   # DCS 7010TX, 표기 형식만
    ('Spec_스위치_CISCO', 'FC(8/16/32)*48 (24Active)', 'FC(8/16/32)*48'),
    ('Spec_Rack_HPE', '42U/597 x 1125 x 2006(W x D x H)/32A PDU * 4ea', '42U/600mm x 1075mm/32A PDU * 4ea'),
    ('GPU_DL360_Gen12', 'L4 24GB', 'L4'),
    # 2026-12-22: 연결 없는 모델 3개
    ('모델_기타_APC', '6009A', 'AP6009A'),   # 정식 모델명
    ('Spec_기타_APC', '200~220V 32A (220v 기준 7040W)', '220~240V 32A (220V 기준 7040W)/C13*20 & C19*6'),
]
# 목록에 더할 값 (모델 기준 Spec이 목록에 없을 때)
LIST_ADDS = [
    ('Spec_스위치_DELL', 'SFP(1/10G)*48 & QSFP(40G)*2 & QSFP(100G)*4'),   # S4148F-ON
    ('Spec_스위치_ARUBA', 'RJ45(1G)*48 & SFP(1G)*4 & PoE+ 24포트(370W)'),   # JL815A (PoE)
]
# 별칭이 잘못된 값을 가리키는 것 바로잡기: (목록, 별칭, 표준 값)
ALIAS_FIXES = [
    ('Spec_스위치_DELL', '10G SFP+ ×48, 40G QSFP+ ×2, 100G QSFP28 ×4', 'SFP(1/10G)*48 & QSFP(40G)*2 & QSFP(100G)*4'),
]

# 구매 사양 줄: (제조사, 모델) 대문자·공백 무시 → 표준 Spec. Rack은 PDU 구성이 달라 정해진 잘못만 고침
ITEM_SPECS = {
    ('DELL', 'S4148FON'): 'SFP(1/10G)*48 & QSFP(40G)*2 & QSFP(100G)*4',
    ('ARUBA', 'JL814AINSTANTON1830'): 'RJ45(1G)*48 & SFP(1G)*4',
    ('ARUBA', 'JL815AINSTANTON1830'): 'RJ45(1G)*48 & SFP(1G)*4 & PoE+ 24포트(370W)',
    ('ARISTA', 'DCS7050SX3'): 'SFP(1/10/25G)*48 & QSFP(100G)*8',
    ('A10', 'THUNDER1060S'): 'RJ45(1G)*7 & SFP(10/25G)*2 & SFP(1/10G)*4',
}
ITEM_SPEC_FIXES = {   # (제조사, 모델, 지금 Spec(PDU 뗀 뒤)) → 표준
    ('HPE', 'ADVG2KITPLLTRACK', '42U/597 x 1125 x 2006(W x D x H)'): '42U/600mm x 1075mm',
    ('DELL', 'NETSHELTERSXAR3300', '42U/600mm x 1200mm'): '42U/600 x 1200 x 1991(W x D x H)',
}
# 제조사·모델을 선택 목록 표기로: (제조사, 모델) → (제조사, 모델)
ITEM_NAMES = {
    ('NETSHELTER', 'SXAR3300'): ('DELL', 'Netshelter SX AR3300'),
    ('APC', '6009A'): ('APC', 'AP6009A'),
}


def _k(s):
    import re
    return re.sub(r'[^0-9A-Z가-힣]', '', str(s or '').upper())


def _save(obj, apply, **kw):
    if apply:
        obj._change_reason = REASON
        obj.save(**kw)


# ---------------------------------------------------------------------------
def unify_assets(apply=False):
    from assets.models import FieldAsset, ServerAsset
    from intake.models import IntakeServer
    out = []
    sources = (
        ('서버 현황', FieldAsset.objects.exclude(model_name=''), lambda o: o.hw_type),
        ('랙 장비', ServerAsset.objects.exclude(model_name=''), lambda o: (o.specs or {}).get('asset_type') or 'server'),
        ('사내 입고', IntakeServer.objects.exclude(model_name=''), lambda o: o.asset_type or 'server'),
    )
    for label, qs, kind in sources:
        for o in qs:
            new, note = norm_model(o.model_name, kind(o))
            if new == o.model_name:
                continue
            out.append({'table': label, 'id': o.id, 'old': o.model_name, 'new': new, 'note': note})
            # save()가 다시 표준화하므로 값만 바꿔 저장. update_fields로 다른 칸(동기화 등)을 건드리지 않음
            o.model_name = new
            _save(o, apply, update_fields=['model_name'])
    return out


def unify_lists(apply=False):
    from .models import MasterList, ValueAlias
    out = []
    for name, old, new in LIST_FIXES:
        lst = MasterList.objects.filter(name=name).first()
        if lst is None or old not in lst.values:
            continue
        vals = [new if v == old else v for v in lst.values]
        lst.values = list(dict.fromkeys(vals))
        out.append({'table': '선택 목록', 'id': lst.id, 'old': f'{name}: {old}', 'new': new, 'note': '별칭으로 남김'})
        _save(lst, apply)
        if apply:
            ValueAlias.objects.update_or_create(list_name=name, alias=old, defaults={'value': new})
            ValueAlias.objects.filter(list_name=name, value=old).update(value=new)
    for name, value in LIST_ADDS:
        lst = MasterList.objects.filter(name=name).first()
        if lst is None or value in lst.values:
            continue
        lst.values = list(lst.values) + [value]
        out.append({'table': '선택 목록', 'id': lst.id, 'old': f'{name}: (없음)', 'new': value, 'note': '모델 기준 Spec 추가'})
        _save(lst, apply)
    # Rack Spec 목록: PDU 구성만 다른 값(*2·*4, 32A·63A)을 본체 Spec 하나로 (2026-12-22)
    for lst in MasterList.objects.filter(name__startswith='Spec_Rack_'):
        vals = list(lst.values or [])
        new_vals = list(dict.fromkeys(split_pdu(v)[0] for v in vals))
        if new_vals == vals:
            continue
        for v in vals:
            base = split_pdu(v)[0]
            if base != v:
                out.append({'table': '선택 목록', 'id': lst.id, 'old': f'{lst.name}: {v}', 'new': base, 'note': 'PDU는 PDU 칸으로'})
                if apply:
                    ValueAlias.objects.update_or_create(list_name=lst.name, alias=v, defaults={'value': base})
                    ValueAlias.objects.filter(list_name=lst.name, value=v).update(value=base)
        lst.values = new_vals
        _save(lst, apply)
    # PPT 가져오기는 '(24Active)'·PDU를 먼저 떼고 목록·별칭을 찾으므로 별칭 쪽도 뗀 글자로 (2026-12-21)
    for a in ValueAlias.objects.filter(list_name__startswith='Spec_'):
        base, extra = split_spec(a.alias)
        if not extra or base == a.value or ValueAlias.objects.filter(list_name=a.list_name, alias=base).exists():
            continue
        out.append({'table': '별칭', 'id': a.id, 'old': a.alias, 'new': base, 'note': 'Active·PDU 떼기'})
        if apply:
            a.alias = base
            a.save()
    for name, alias, value in ALIAS_FIXES:
        a = ValueAlias.objects.filter(list_name=name, alias=alias).first()
        if a is None or a.value == value:
            continue
        out.append({'table': '별칭', 'id': a.id, 'old': f'{alias} → {a.value}', 'new': value, 'note': '잘못된 값을 가리킴'})
        if apply:
            a.value = value
            a.save()
    return out


def unify_items(apply=False):
    from reviews.models import ReviewCase, SpecItem
    out = []
    for it in SpecItem.objects.select_related('case').order_by('id'):
        d = dict(it.data or {})
        changes = []
        maker, model = it.maker, it.model
        if it.block in ('etc', 'nw'):
            named = ITEM_NAMES.get((_k(maker), _k(model)))
            if named:
                maker, model = named
            spec = str(d.get('spec') or '')
            base, active = split_active(spec)
            if active and not d.get('active'):
                d['active'] = active
                changes.append(f'Active {active} 칸으로')
            base, amp, qty = split_pdu(base)
            if amp and not d.get('pdu_amp'):
                d['pdu_amp'] = amp
                if qty:
                    d['pdu_qty'] = qty
                changes.append(f'PDU {amp}A' + (f' × {qty}' if qty else '') + ' 칸으로')
            std = ITEM_SPECS.get((_k(maker), _k(model))) \
                or ITEM_SPEC_FIXES.get((_k(maker), _k(model), base)) or base
            if std != spec:
                d['spec'] = std
                changes.append(f'Spec {spec} → {std}')
        elif it.block == 'server':
            gpus = d.get('gpus') if isinstance(d.get('gpus'), list) else []
            new_gpus = [{**g, 'model': gpu_name(g.get('model'))} if isinstance(g, dict) and g.get('model') else g for g in gpus]
            if new_gpus != gpus:
                d['gpus'] = new_gpus
                changes.append('GPU ' + ', '.join(f"{g.get('model')} → {gpu_name(g.get('model'))}"
                                                 for g in gpus if isinstance(g, dict) and gpu_name(g.get('model')) != g.get('model')))
        if (maker, model) != (it.maker, it.model):
            changes.insert(0, f'{it.maker} {it.model} → {maker} {model}')
        if not changes:
            continue
        out.append({'table': '구매 사양', 'id': it.id, 'old': f'#{it.case_id} {it.maker} {it.model}',
                    'new': ' / '.join(changes), 'note': '완료된 심의건' if ReviewCase.STATUS_STAGE.get(it.case.status) == 'DONE' else ''})
        it.maker, it.model, it.data = maker, model, d
        _save(it, apply)
    return out


def load_model_specs(apply=False):
    from catalog.models import ModelSpecLink
    from reviews.model_spec_data import SPECS
    from reviews.model_specs import link_key
    out = []
    for o in ModelSpecLink.objects.filter(group='Rack'):   # 이미 넣은 Rack 기준 Spec에서 PDU 떼기 (2026-12-22)
        base = split_pdu(o.spec)[0]
        if base != o.spec:
            out.append({'table': '모델별 Spec', 'id': o.id, 'old': f'{o.maker} {o.model}: {o.spec}', 'new': base, 'note': 'PDU는 PDU 칸으로'})
            o.spec = base
            _save(o, apply)
    from reviews.model_specs import _untouched
    links = {link_key(o.group, o.maker, o.model): o for o in ModelSpecLink.objects.all()}
    todo = [r for r in SPECS if link_key(r['group'], r['maker'], r['model']) not in links]
    for r in SPECS:   # 이미 넣은 초안 중 초안 값이 바뀐 것 (화면에서 고친 적 없는 것만 바뀜)
        o = links.get(link_key(r['group'], r['maker'], r['model']))
        if o is not None and o.spec.replace(' ', '') != r['spec'].replace(' ', '') and _untouched(o):
            out.append({'table': '모델별 Spec', 'id': o.id, 'old': f'{o.maker} {o.model}: {o.spec}', 'new': r['spec'], 'note': '초안 갱신'})
    if apply and (todo or len(out)):
        from reviews.model_specs import load_defaults
        load_defaults()
    return out + [{'table': '모델별 Spec', 'id': '', 'old': '(없음)', 'new': f"{r['maker']} {r['model']}: {r['spec']}", 'note': '초안'}
                  for r in todo]


def run(apply=False):
    with transaction.atomic():
        report = {'assets': unify_assets(apply), 'lists': unify_lists(apply), 'items': unify_items(apply),
                  'model_specs': load_model_specs(apply)}
        if not apply:
            transaction.set_rollback(True)
    return report
