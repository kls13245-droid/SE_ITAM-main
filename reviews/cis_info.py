"""CIS 코드 관리 탭에 보여 줄 부가 정보 (2026-12-22): 품목 Spec, ETC 세부 구분

저장하지 않고 다른 기준정보에서 읽어 온다 (CPU 사양, GPU 사양 표, 모델별 Spec, 제조사별 모델 목록, 심의 구매 사양 줄).
"""
import re

from catalog import gpu_spec
from catalog.models import CpuSpec, MasterList, ModelSpecLink, PartCode

from .model_specs import norm_model

_GROUP_SUB = {'스위치': 'switch', 'RACK': 'rack', 'KVM': 'kvm', 'PDU': 'pdu'}


def _kind_sub(kind):
    """구매 사양 ETC·NW 줄의 유형 → ETC 구분"""
    k = str(kind or '').upper()
    for word, sub in (('SAN', 'san'), ('RACK', 'rack'), ('PDU', 'pdu'), ('KVM', 'kvm')):
        if word in k:
            return sub
    return 'switch' if re.search(r'\d+G|스위치|SWITCH', k) else ''


class Info:
    """기준정보를 한 번만 읽어 두고 여러 품목에 쓴다"""

    def __init__(self):
        from .models import SpecItem
        self.cpus = {c.name.upper(): c for c in CpuSpec.objects.all()}
        self.links, self.makers, self.subs = {}, {}, {}
        for m in MasterList.objects.all():
            for pre in ('서버모델_', '스토리지모델_'):
                if m.name.startswith(pre):
                    for v in m.values or []:
                        self.makers.setdefault(norm_model(v), m.name[len(pre):])
            if m.name.startswith('모델_'):
                sub = _GROUP_SUB.get(m.name.split('_')[1].upper(), '')
                for v in (m.values or []) if sub else []:
                    self.subs.setdefault(norm_model(v), sub)
        for o in ModelSpecLink.objects.all():
            self.links.setdefault(norm_model(o.model), o)
            sub = _GROUP_SUB.get(o.group.upper(), '')
            if sub:
                self.subs[norm_model(o.model)] = 'san' if sub == 'switch' and o.spec.upper().startswith('FC') else sub
        # 심의에서 실제로 고른 유형이 가장 정확하다 (SAN과 일반 스위치 구분)
        for model, kind in SpecItem.objects.filter(block__in=('etc', 'nw')).exclude(model='').values_list('model', 'kind').distinct():
            sub = _kind_sub(kind)
            if sub:
                self.subs[norm_model(model)] = sub

    def subtype(self, name, category, saved=''):
        if category != 'etc':
            return ''
        if saved:
            return saved
        return self.subs.get(norm_model(name)) or _kind_sub(name) or 'other'

    def spec(self, name, category):
        """품목 Spec 한 줄 (모르면 '')"""
        from .master_edit import unit_name
        if category == 'cpu':
            c = self.cpus.get(name.upper())
            return ' · '.join(x for x in (c.cores and f'{c.cores}코어', c.clock and f'{c.clock}GHz') if x) if c else ''
        if category == 'gpu':
            g = gpu_spec.find(name)
            return f"GPU 메모리 {g['mem']}GB" if g else ''
        if category in ('disk', 'memory'):
            m = re.match(r'^(.*?)[ _]?(\d+(?:\.\d+)?(?:GB|TB))$', unit_name(name, category) or name, re.I)
            return f"{m.group(1).strip()} · {'용량' if category == 'disk' else '1개'} {m.group(2)}" if m and m.group(1).strip() else ''
        if category in ('server', 'storage'):
            return self.makers.get(norm_model(name), '')
        if category == 'etc':
            o = self.links.get(norm_model(name))
            return ' · '.join(x for x in (o.maker, o.spec) if x) if o else ''
        return ''


def all_codes(info=None):
    from .master_edit import code_dict
    info = info or Info()
    return [code_dict(p, info) for p in PartCode.objects.all()]


def decorate(missing, info):
    """'품목 없음' 줄에도 같은 정보를 붙인다"""
    from .master_edit import unit_name
    for m in missing:
        m.update(unit_name=unit_name(m['name'], m['category']), spec=info.spec(m['name'], m['category']),
                 subtype=info.subtype(m['name'], m['category']))
    return missing
