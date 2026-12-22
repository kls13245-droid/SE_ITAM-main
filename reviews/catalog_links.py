"""구매 사양 줄(SpecItem) ↔ 기준정보(catalog) FK 연결 (2026-12-08 DB 재설계)

예전에는 구매 사양 줄의 모델·CPU 글자를 기준정보 이름과 '글자로' 맞춰 봤다.
그래서 기준정보 이름을 바꾸면 이미 저장된 구매 사양과 연결이 끊겼다.

이제는
  1) 줄을 저장할 때 글자로 맞는 기준정보를 찾아 FK로도 기억해 두고 (resolve_links)
  2) 기준정보 이름이 바뀌면 FK로 이어진 줄의 글자를 새 이름으로 따라 바꾼다 (follow_rename)
PPT·배포용 엑셀 엔진은 지금처럼 글자를 읽으므로 고치지 않는다.

맞추는 규칙은 엔진과 같다.
  품목 CIS(PartCode): 이름 관리자 이름(code_모델) + 벤더(제조사) 줄 → 없으면 공통 줄
  CPU(CpuSpec): 이름 그대로
  PCIe 슬롯(ServerSlotSpec): 모델 열쇠 (slots.norm_model)
  모델별 Spec(ModelSpecLink): 구분 + 제조사 + 모델 열쇠 (model_specs.link_key)
"""
from catalog.models import CpuSpec, ModelSpecLink, PartCode, ServerSlotSpec

from . import model_specs, slots, spec

LINK_FIELDS = ('part_code', 'cpu_spec', 'slot_spec', 'model_spec')


class LinkIndex:
    """기준정보를 한 번에 읽어 두고 여러 줄을 맞출 때 쓴다 (저장된 줄 일괄 연결용)"""

    def __init__(self):
        self.codes, self.vendor_codes = {}, {}
        for p in PartCode.objects.exclude(key='').filter(usage=''):   # 용도별 줄은 디스크뿐이라 장비 모델과 이을 일이 없음
            if p.vendor:
                self.vendor_codes[(p.key.upper(), spec.norm_vendor(p.vendor))] = p.id
            else:
                self.codes[p.key.upper()] = p.id
        self.cpus = {c.name: c.id for c in CpuSpec.objects.all()}
        self.slots = {slots.norm_model(s.model): s.id for s in ServerSlotSpec.objects.all()}
        self.links = {model_specs.link_key(o.group, o.maker, o.model): o.id for o in ModelSpecLink.objects.all()}

    def part_code(self, model, maker):
        if not model:
            return None
        key = spec._code_key(model, ' .-(').upper()
        vendor = spec.norm_vendor(maker)
        return self.vendor_codes.get((key, vendor)) if vendor and (key, vendor) in self.vendor_codes \
            else self.codes.get(key)

    def resolve(self, item):
        """줄 하나 → {칸: 기준정보 id 또는 None}"""
        model = (item.model or '').strip()
        maker = (item.maker or '').strip()
        data = item.data if isinstance(item.data, dict) else {}
        out = dict.fromkeys(LINK_FIELDS)
        if item.block in ('server', 'storage', 'etc', 'nw'):
            out['part_code'] = self.part_code(model, maker)
        if item.block == 'server':
            out['cpu_spec'] = self.cpus.get((data.get('cpu') or '').strip())
            out['slot_spec'] = self.slots.get(slots.norm_model(model)) if model else None
        group = model_specs.item_group(item)
        if group and model:
            out['model_spec'] = self.links.get(model_specs.link_key(group, maker, model))
        return out


def resolve_links(item, index=None):
    """줄의 FK 칸을 글자에 맞게 채운다 (저장 전에 부름). 바뀐 칸 이름 목록을 돌려준다."""
    index = index or LinkIndex()
    changed = []
    for field, value in index.resolve(item).items():
        if getattr(item, f'{field}_id') != value:
            setattr(item, f'{field}_id', value)
            changed.append(field)
    return changed


# ---------------------------------------------------------------------------
# 기준정보 이름이 바뀌면 FK로 이어진 구매 사양 글자를 따라 바꾼다
# ---------------------------------------------------------------------------
def _same(a, b, norm=None):
    norm = norm or (lambda v: str(v or '').strip().upper())
    return norm(a) == norm(b)


def follow_rename(instance, old):
    """instance: 저장된 기준정보, old: 바뀌기 전 값 dict. 고친 구매 사양 줄 수를 돌려준다."""
    from .models import SpecItem
    count = 0
    if isinstance(instance, CpuSpec):
        if old.get('name') and old['name'] != instance.name:
            for it in SpecItem.objects.filter(cpu_spec=instance):
                data = dict(it.data or {})
                if data.get('cpu') == old['name']:
                    data['cpu'] = instance.name
                    it.data = data
                    it.save()
                    count += 1
        return count
    if isinstance(instance, ServerSlotSpec):
        rel, field, norm = 'slot_spec', 'model', slots.norm_model
    elif isinstance(instance, ModelSpecLink):
        rel, field, norm = 'model_spec', 'model', model_specs.norm_model
    elif isinstance(instance, PartCode):
        rel, field, norm = 'part_code', 'name', None
    else:
        return 0
    before, after = old.get(field), getattr(instance, field)
    if not before or _same(before, after, norm):
        return 0
    for it in SpecItem.objects.filter(**{rel: instance}):
        if _same(it.model, before, norm):
            it.model = after
            it.save()
            count += 1
    return count
