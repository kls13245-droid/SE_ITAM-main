"""벤더(제조사) 표기 통일 (2026-12-22, CIS 코드 관리 탭)

사람이 글자로 적으면 PURE·PURESTORAGE·퓨어처럼 같은 벤더가 여러 개로 갈라진다.
  - canonical()          : 저장할 때 이미 등록된 표기로 맞춘다. 처음 보는 벤더는 사용자가 '새 벤더'라고 확인해야 저장된다.
  - check_maker_values() : 제조사 선택 목록(제조사_*)에 표기만 다른 값을 더하지 못하게 막는다.
  - groups()·unify()     : 이미 갈라진 표기를 찾아 한 번에 합친다. 합친 표기는 ValueAlias('벤더')에 남아 다음부터 자동으로 맞춘다.
"""
from collections import Counter

from django.db import transaction

from assets.services import ValidationError
from catalog.models import MasterList, PartCode, ValueAlias

from .spec import norm_vendor

ALIAS_LIST = '벤더'


def _maker_names():
    """제조사 선택 목록의 표기 (서버·스토리지 먼저: 심의 화면에서 고르는 이름과 같아야 하므로)"""
    lists = sorted(MasterList.objects.filter(name__startswith='제조사_'),
                   key=lambda m: (m.name not in ('제조사_서버', '제조사_스토리지'), m.name))
    return [str(v).strip() for m in lists for v in m.values or [] if str(v).strip()]


def _counts():
    return Counter(PartCode.objects.exclude(vendor='').values_list('vendor', flat=True))


def known():
    """{비교용 이름: 대표 표기}. 대표 = 제조사 목록의 표기, 없으면 CIS 품목에서 가장 많이 쓴 표기"""
    out = {}
    for v in _maker_names() + [v for v, _ in sorted(_counts().items(), key=lambda x: (-x[1], x[0]))]:
        out.setdefault(norm_vendor(v), v)
    return out


def names():
    return sorted(known().values(), key=str.upper)


def canonical(vendor, allow_new=False):
    """등록된 표기로 맞춘 벤더. 처음 보는 벤더면 allow_new일 때만 그대로 돌려준다"""
    reg = known()
    n = norm_vendor(vendor)
    if n in reg:
        return reg[n]
    for a in ValueAlias.objects.filter(list_name=ALIAS_LIST):
        if norm_vendor(a.alias) == n:
            return reg.get(norm_vendor(a.value), a.value)
    if not allow_new:
        raise ValidationError(f"'{vendor}'은(는) 등록되지 않은 벤더입니다. 목록에서 고르거나 '새 벤더로 등록'을 체크해 주세요.")
    return vendor


def check_maker_values(list_name, before, after):
    """제조사 목록에 새로 넣는 값이 남아 있는 다른 값과 표기만 다르면 막는다 (이름 바꾸기는 괜찮음)"""
    if not list_name.startswith('제조사_'):
        return
    for v in after:
        if v in before:
            continue
        twin = next((o for o in after if o != v and norm_vendor(o) == norm_vendor(v)), None)
        if twin:
            raise ValidationError(f"'{v}'은(는) 이미 있는 '{twin}'과(와) 같은 제조사입니다. '{twin}'을(를) 써 주세요.")


def groups():
    """CIS 품목에서 표기가 갈라진 벤더 [{to, variants: [{name, count}]}]"""
    reg, by = known(), {}
    for v, c in _counts().items():
        by.setdefault(norm_vendor(v), []).append({'name': v, 'count': c})
    return [{'to': reg[n], 'variants': sorted(vs, key=lambda x: -x['count'])} for n, vs in sorted(by.items())
            if len(vs) > 1 or vs[0]['name'] != reg[n]]


@transaction.atomic
def unify(to, sources):
    """sources 표기를 쓰는 CIS 품목의 벤더를 to로 바꾼다. to에 같은 품목이 이미 있으면 건드리지 않고 skipped로 알려 준다"""
    to = str(to or '').strip()
    sources = [str(s).strip() for s in sources if str(s).strip()] if isinstance(sources, list) else []
    sources = [s for s in dict.fromkeys(sources) if s != to]
    if not to or not sources:
        raise ValidationError('합칠 표기와 남길 벤더를 골라 주세요.')
    if to not in known().values():
        raise ValidationError(f"'{to}'은(는) 등록된 벤더가 아닙니다.")
    changed, skipped = 0, []
    for p in PartCode.objects.select_for_update().filter(vendor__in=sources):
        if PartCode.objects.filter(vendor=to, usage=p.usage).exclude(id=p.id).filter(name__iexact=p.name).exists() \
                or (p.key and PartCode.objects.filter(vendor=to, usage=p.usage, key__iexact=p.key).exclude(id=p.id).exists()):
            skipped.append(f'{p.name} ({p.vendor})')
            continue
        p.vendor = to
        p._change_reason = '벤더 표기 통일'
        p.save()
        changed += 1
    for s in sources:
        if norm_vendor(s) != norm_vendor(to):
            ValueAlias.objects.update_or_create(list_name=ALIAS_LIST, alias=s, defaults={'value': to})
    return {'changed': changed, 'skipped': skipped}
