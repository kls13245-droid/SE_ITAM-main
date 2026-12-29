"""서버 모델별 PCIe 슬롯 검사

구매 사양의 서버 한 줄(모델·CPU 수·NIC·HBA·GPU)이 그 모델의 슬롯에 들어가는지 본다.
  - 전용 NIC 슬롯(OCP 3.0·rNDC·FlexibleLOM)은 PCIe 슬롯과 따로 세고, NIC를 먼저 넣는다.
  - 나머지 NIC·HBA·GPU는 PCIe 슬롯에 넣는다. GPU는 x16 전체 높이(FH) 슬롯에만 넣는다.
  - RAID 카드는 입력받지 않고 모델로 추정한다 (raid_ocp, 2026-12-29). 추정이라 RAID 때문에 모자라면 막지 않고 warn.
  - 결과 place: 카드마다 어느 슬롯 형태로 사야 하는지 (화면 안내)
  - 두 번째 CPU가 있어야 쓰는 슬롯은 CPU 수가 1이면 빼고 센다.
  - 라이저 구성이 여러 개면 앞에서부터 맞춰 보고, 들어가는 첫 구성을 알려 준다.
결과 level: ok(들어감) / warn(넘치지만 슬롯 정보가 '확인 필요') / error(넘침, PPT 만들기 막음) / unknown(슬롯 정보 없음)
"""
import re

from catalog import disk_types
from assets.services import ValidationError

LANES = ('x1', 'x4', 'x8', 'x16')
HEIGHTS = ('FH', 'LP', '')
NIC_KINDS = ('OCP 3.0', 'rNDC', 'FlexibleLOM', 'OCP 2.0')
STATUSES = ('DRAFT', 'CHECK', 'OK')
RAID_OWN_SLOT = ('DL20GEN11', 'DL20GEN12')   # OCP형 RAID가 내부 전용 슬롯(OROC)에 들어가는 모델 (Gen12는 Gen11과 같다고 봄)
NO_RAID = 'RAID 불가'   # 라이저 구성 이름에 이 글자가 있으면 RAID 카드를 함께 못 쓰는 구성 (화면에서 고쳐도 남도록 이름에 적음)


def norm_model(v):
    """'DL380 Gen10+' / 'DL380 Gen10 Plus' / 'dl380  gen10plus' → 같은 열쇠"""
    s = str(v or '').upper().replace('PLUS', '+')
    return re.sub(r'[\s_\-]+', '', s)


def _num(v):
    try:
        f = float(str(v).strip())
    except (TypeError, ValueError):
        return None
    return f if f >= 0 else None


def _count(parts):
    """부품 목록의 장수 합계 (제품만 고르고 수를 비우면 1장)"""
    total = 0
    for p in parts or []:
        if not str(p.get('model') or '').strip():
            continue
        q = _num(p.get('qty'))
        total += 1 if q is None else int(q)
    return total


def gpu_ok(slot):
    return slot.get('lanes') == 'x16' and slot.get('height') != 'LP'


def slot_label(slot):
    s = ' '.join(x for x in (slot.get('lanes'), slot.get('height')) if x) or '규격 미상'
    return s + (' (CPU2)' if slot.get('cpu2') else '')


def _fit(slots, gpus, others):
    """GPU는 x16 FH 슬롯에, 나머지는 남은 아무 슬롯에. 들어가면 True"""
    big = sum(1 for s in slots if gpu_ok(s))
    return gpus <= big and gpus + others <= len(slots)


def _nic_slots(slots, one_cpu):
    return [s for s in slots or [] if not (one_cpu and s.get('cpu2'))]


def needs_raid(disks):
    """RAID 카드가 필요한 서버로 볼지. 디스크가 부팅용 M.2(BOSS·NS204)뿐이면 자체 컨트롤러라 RAID 카드 없음"""
    kinds = [disk_types.classify(str(p.get('type') or '')) for p in disks if str(p.get('type') or '').strip()]
    return not kinds or any(k != 'M.2' for k in kinds)


def raid_ocp(spec):
    """RAID 카드가 차지하는 OCP 슬롯 수 추정. HPE Gen11·Gen12는 OCP형(MR216i-o 등) 1장,
    그 밖(Dell PERC 등)은 전용 슬롯이라 0"""
    key = norm_model(spec.model)
    return int(str(spec.maker).upper() == 'HPE' and key.endswith(('GEN11', 'GEN12')) and key not in RAID_OWN_SLOT)


def _place(parts, r, raid, own):
    """카드별 자리 [{part, qty, slot}]. NIC는 적은 순서대로 전용 슬롯(OCP 등)부터. own: RAID 카드가 OCP를 쓰지 않을 때 자리 이름 (카드가 없으면 빈 글자)"""
    kind = str(r.get('nic_kind') or 'OCP').replace(' 3.0', '').replace(' 2.0', '')
    left, out = r['nic_slot_used'] - r['raid'], []
    for key, label in (('nics', 'NIC'), ('hbas', 'HBA'), ('gpus', 'GPU')):
        for p in parts[key]:
            n = _count([p])
            a = min(n, left) if key == 'nics' else 0
            left -= a
            out += [{'part': f"{label} {p['model']}", 'qty': q, 'slot': s} for q, s in ((a, kind), (n - a, 'PCIe')) if q]
    return out + ([{'part': 'RAID (추정)', 'qty': 1, 'slot': 'OCP' if raid else own}] if raid or own else [])


def check(spec, cpu_qty, nics, hbas, gpus, raid=0):
    """spec: ServerSlotSpec 또는 같은 키를 가진 dict. 카드 수는 서버 1대 기준.
    raid: OCP 슬롯을 먼저 차지하는 RAID 카드 수.
    라이저 구성에 nic_slots가 있으면 그 구성에서는 그것을 전용 NIC 슬롯으로 쓴다 (예: FlexibleLOM 라이저)"""
    get = spec.get if isinstance(spec, dict) else (lambda k, d=None: getattr(spec, k, d))
    one_cpu = cpu_qty is not None and cpu_qty < 2
    status = get('status') or 'DRAFT'
    base_nic = get('nic_slots') or []

    tries = []  # (구성 이름, PCIe 슬롯, 전용 NIC 슬롯, 전용 슬롯에 넣은 NIC 수, PCIe에 넣을 카드 수)
    for c in get('configs') or []:
        slots = [s for s in (c.get('slots') or []) if not (one_cpu and s.get('cpu2'))]
        nic_slots = _nic_slots(c['nic_slots'] if 'nic_slots' in c else base_nic, one_cpu)
        in_nic = min(nics, max(0, len(nic_slots) - raid))
        tries.append((c.get('name') or '', slots, nic_slots, in_nic, nics - in_nic + hbas + gpus))
    max_pcie = max((len(t[1]) for t in tries), default=0)
    out = {'pcie_max': max_pcie, 'config': '', 'status': status}

    for name, slots, nic_slots, in_nic, need in tries:
        if raid > len(nic_slots) or not _fit(slots, gpus, need - gpus):
            continue
        parts = [f'PCIe {need}/{len(slots)}']
        if nic_slots:
            parts.append(f"{nic_slots[0].get('kind')} {raid + in_nic}/{len(nic_slots)}")
        if len(tries) > 1 and (need or in_nic):
            parts.append(f'라이저: {name}')
        out.update(level='ok', config=name, pcie_need=need, nic_slot_used=raid + in_nic, nic_slot_total=len(nic_slots),
                   nic_kind=nic_slots[0].get('kind') if nic_slots else '', raid=raid,
                   riser=name if len(tries) > 1 else '', use=' · '.join(parts[:2 if nic_slots else 1]),
                   text=' · '.join(parts) + (' (슬롯 정보 확인 필요)' if status == 'CHECK' else ''))
        return out

    # 어느 구성에도 안 들어감: 가장 많이 들어가는 구성 기준으로 설명
    name, slots, nic_slots, in_nic, need = max(tries, key=lambda t: (len(t[1]) + len(t[2]), len(t[1])),
                                               default=('', [], [], 0, nics + hbas + gpus))
    reasons = []
    big = max((sum(1 for s in t[1] if gpu_ok(s)) for t in tries), default=0)
    if need > len(slots) or not tries:
        reasons.append(f'PCIe 카드 {need}장 (NIC {nics - in_nic} · HBA {hbas} · GPU {gpus})인데 최대 {len(slots)}슬롯'
                       + (f' (NIC {in_nic}장은 전용 NIC 슬롯에 넣고 셈)' if in_nic else ''))
    if gpus > big:
        reasons.append(f'GPU {gpus}장인데 x16 전체 높이 슬롯 최대 {big}개')
    if not reasons:
        reasons.append('한 라이저 구성 안에서 GPU와 다른 카드를 함께 넣을 수 없음')
    if one_cpu and any(s.get('cpu2') for c in (get('configs') or []) for s in (c.get('slots') or []) + (c.get('nic_slots') or [])) \
            or one_cpu and any(s.get('cpu2') for s in base_nic):
        reasons.append('CPU 1개라 CPU2 슬롯은 뺐음')
    out.update(level='warn' if status == 'CHECK' else 'error', pcie_need=need,
               nic_slot_used=in_nic, nic_slot_total=len(nic_slots),
               text='슬롯 부족: ' + ', '.join(reasons) + (' (슬롯 정보 확인 필요)' if status == 'CHECK' else ''))
    return out


class Index:
    """모델 이름 → 슬롯 정보 (DB에서 한 번에 읽어 둔다)"""

    def __init__(self, specs):
        self.by_key = {norm_model(s.model if not isinstance(s, dict) else s['model']): s for s in specs}

    @classmethod
    def from_db(cls):
        from catalog.models import ServerSlotSpec
        return cls(list(ServerSlotSpec.objects.all()))

    def get(self, model):
        return self.by_key.get(norm_model(model))


def check_item(item, index):
    """구매 사양 서버 한 줄 → 검사 결과 (서버가 아니거나 모델이 비면 None)"""
    from . import spec as spec_mod
    if item.get('block') != 'server' or not str(item.get('model') or '').strip():
        return None
    d = item.get('data') or {}
    parts = spec_mod.server_parts(d)
    nics, hbas, gpus = _count(parts['nics']), _count(parts['hbas']), _count(parts['gpus'])
    s = index.get(item.get('model'))
    if s is None:
        return {'level': 'unknown', 'text': f"'{item.get('model')}' 슬롯 정보가 없어 검사하지 못함 (기준정보 > PCIe 슬롯에서 추가)",
                'pcie_need': nics + hbas + gpus}
    has_raid = needs_raid(parts['disks'])
    cpu, raid = _num(d.get('cpu_qty')), raid_ocp(s) if has_raid else 0
    r = check(s, cpu, nics, hbas, gpus, raid)
    if raid and r['level'] != 'ok':
        base = check(s, cpu, nics, hbas, gpus)
        if base['level'] != 'ok':
            return base          # RAID와 상관없이 모자람
        r.update(level='warn', text='RAID 카드가 OCP 슬롯을 쓰면 ' + r['text'] + '. RAID를 빼거나 전용 슬롯에 넣으면 장착 가능')
        return r
    if r['level'] == 'ok':
        own = ('전용 (PERC)' if str(s.maker).upper() == 'DELL' else '전용 슬롯') if has_raid else ''
        r['place'] = _place(parts, r, raid, own)
        if has_raid and NO_RAID in r['config']:
            r['note'] = '이 라이저 구성에는 RAID 카드를 넣을 수 없음. 카드를 줄이거나 다른 모델 검토'
            r.update(level='warn', text=f"{r['text']} · {r['note']}")
    return r


def check_items(items, index=None):
    index = index or Index.from_db()
    return [check_item(it, index) for it in items]


def blocking_errors(items, index=None):
    """PPT 만들기를 막을 슬롯 초과 목록 ['장비명: 이유', ...]"""
    out = []
    for it, r in zip(items, check_items(items, index)):
        if r and r['level'] == 'error':
            out.append(f"{it.get('name') or it.get('model')} ({it.get('model')}): {r['text']}")
    return out


# ---------------------------------------------------------------------------
# 화면에서 슬롯 정보 고치기
# ---------------------------------------------------------------------------
def spec_dict(s):
    return {'id': s.id, 'model': s.model, 'maker': s.maker, 'sockets': s.sockets, 'configs': s.configs,
            'nic_slots': s.nic_slots, 'gpu_note': s.gpu_note, 'status': s.status,
            'status_label': s.get_status_display(), 'note': s.note, 'source': s.source,
            'updated_at': s.updated_at.isoformat() if s.updated_at else None,
            'pcie_max': max((len(c.get('slots') or []) for c in s.configs or []), default=0)}


def _text(v, label, max_len, required=False):
    s = re.sub(r'\s+', ' ', str(v if v is not None else '')).strip()
    if required and not s:
        raise ValidationError(f'{label}을(를) 입력해 주세요.')
    if len(s) > max_len:
        raise ValidationError(f'{label}이(가) 너무 깁니다. ({max_len}자 이하)')
    return s


def clean_slot(s):
    if not isinstance(s, dict):
        raise ValidationError('슬롯 형식이 올바르지 않습니다.')
    lanes = str(s.get('lanes') or '').strip().lower()
    height = str(s.get('height') or '').strip().upper()
    if lanes not in LANES:
        raise ValidationError(f"슬롯 레인은 {', '.join(LANES)} 중 하나여야 합니다.")
    if height not in HEIGHTS:
        raise ValidationError('슬롯 높이는 FH(전체 높이), LP(로우 프로파일), 빈칸 중 하나여야 합니다.')
    return {'lanes': lanes, 'height': height, 'cpu2': bool(s.get('cpu2'))}


def clean_nic_slots(rows):
    out = []
    for s in rows[:4]:
        kind = str((s or {}).get('kind') or '').strip() if isinstance(s, dict) else ''
        if kind not in NIC_KINDS:
            raise ValidationError(f"전용 NIC 슬롯 종류는 {', '.join(NIC_KINDS)} 중 하나여야 합니다.")
        out.append({'kind': kind, 'cpu2': bool(s.get('cpu2'))})
    return out


def clean_spec(data):
    configs = data.get('configs') if isinstance(data.get('configs'), list) else []
    if not configs:
        raise ValidationError('라이저 구성을 하나 이상 넣어 주세요.')
    out_configs = []
    for i, c in enumerate(configs[:12]):
        if not isinstance(c, dict):
            raise ValidationError('라이저 구성 형식이 올바르지 않습니다.')
        slots = [clean_slot(s) for s in (c.get('slots') or [])[:16]]
        conf = {'name': _text(c.get('name'), '구성 이름', 100) or f'구성 {i + 1}', 'slots': slots}
        if isinstance(c.get('nic_slots'), list):
            conf['nic_slots'] = clean_nic_slots(c['nic_slots'])
        out_configs.append(conf)
    nic_slots = clean_nic_slots(data.get('nic_slots') if isinstance(data.get('nic_slots'), list) else [])
    status = str(data.get('status') or 'DRAFT').upper()
    if status not in STATUSES:
        raise ValidationError('확인 상태는 DRAFT, CHECK, OK 중 하나여야 합니다.')
    sockets = _num(data.get('sockets'))
    return {
        'model': _text(data.get('model'), '서버 모델', 100, required=True),
        'maker': _text(data.get('maker'), '제조사', 50),
        'sockets': 1 if sockets == 1 else 2,
        'configs': out_configs, 'nic_slots': nic_slots,
        'gpu_note': _text(data.get('gpu_note'), 'GPU 메모', 255),
        'status': status, 'note': str(data.get('note') or '').strip()[:2000],
        'source': _text(data.get('source'), '근거', 500),
    }


def save_spec(data, obj=None):
    from catalog.models import ServerSlotSpec
    fields = clean_spec(data)
    dup = ServerSlotSpec.objects.filter(model__iexact=fields['model'])
    if obj is not None:
        dup = dup.exclude(pk=obj.pk)
    if dup.exists():
        raise ValidationError(f"'{fields['model']}' 슬롯 정보가 이미 있습니다.")
    obj = obj or ServerSlotSpec()
    for k, v in fields.items():
        setattr(obj, k, v)
    obj.save()
    return obj


SEED_REASON = '사양서 초안'


def _untouched(obj):
    """화면에서 고친 적이 없는 슬롯 정보인지 (만든 기록과 사양서 초안 갱신 기록만 있음)"""
    return all(h.history_type == '+' or h.history_change_reason == SEED_REASON for h in obj.history.all())


def load_defaults(overwrite=False):
    """제조사 사양서 초안(slot_data.SPECS)을 DB에 넣는다.
    - 없는 모델은 추가. 사용자가 지운 모델은 다시 넣지 않는다 (변경 이력에 삭제가 남아 있으면 건너뜀)
    - 이미 있는 모델은 화면에서 고친 적이 없을 때만 새 초안으로 바꾼다 (overwrite면 고친 것도 덮어씀)"""
    from catalog.models import ServerSlotSpec
    from .slot_data import SPECS
    have = {norm_model(o.model): o for o in ServerSlotSpec.objects.all()}
    deleted = {norm_model(h.model) for h in ServerSlotSpec.history.filter(history_type='-')}
    added, updated, kept = [], [], []
    for row in SPECS:
        key = norm_model(row['model'])
        obj = have.get(key)
        if obj is not None:
            if not overwrite and not _untouched(obj):
                kept.append(row['model'])
                continue
            fields = clean_spec(row)
            if all(getattr(obj, k) == v for k, v in fields.items()):
                continue
            obj._change_reason = SEED_REASON
            save_spec(row, obj)
            updated.append(row['model'])
            continue
        if key in deleted and not overwrite:
            continue
        obj = ServerSlotSpec()
        obj._change_reason = SEED_REASON
        save_spec(row, obj)
        added.append(row['model'])
    return {'added': added, 'updated': updated, 'kept': kept}
