"""발주·납품 비교 로직 (2026-12-08 DB 재설계)

- 심의 자료 만들기: ADB 심의 최종본(지금 구매 사양)을 그대로 떠서 심의 자료 줄로 남긴다 (make_po)
- 심의가 그 뒤에 바뀌었는지 (po_changes)
- 자동 대조: 제품(모델·품번)·수량 판정 + 사양 항목 대조 (compare)
- 확정: 차이마다 사유가 있어야 하고, 확정하면 입고 장비가 1대 = 1줄로 생긴다 (confirm)
"""
import re

from django.db import transaction
from django.utils import timezone

from assets.services import ValidationError
from reviews import spec as spec_mod

from .models import CheckLine, CheckRound, ReceivingUnit, SourceDoc, SourceItem
from .delivery_pdf import _classify
from .spec_keys import _split_qty, field_key, same_by_key
from catalog import mem_spec

UNIT_BLOCKS = ('server', 'storage', 'nw')   # 입고 장비(1대 = 1줄)를 만드는 구역
FIELD_ORDER = ('CPU', '메모리', '디스크', 'HBA', 'NIC', 'GPU', '전원', 'OS')


# ---------------------------------------------------------------------------
# 사양 항목 (구매 사양 data → 대조용 글자)
# ---------------------------------------------------------------------------
def _qty(v):
    n = spec_mod.num(v)
    return spec_mod.clean_num(n) if n else ''


def _times(name, qty):
    name = str(name or '').strip()
    if not name:
        return ''
    q = _qty(qty)
    return f'{name} × {q}' if q else name


def _parts(parts, label):
    out = []
    for p in parts or []:
        if label == 'disk':
            size = ' '.join(x for x in (str(p.get('size') or '').strip(), str(p.get('unit') or '').strip()) if x)
            name = ' '.join(x for x in (size, str(p.get('type') or '').strip()) if x)
            out.append(_times(name, p.get('qty') or p.get('count')))
        else:
            out.append(_times(p.get('model'), p.get('qty')))
    return ', '.join(x for x in out if x)


def spec_fields(block, data):
    """구매 사양 data → {항목: 글자}. 빈 항목은 뺀다."""
    d = data if isinstance(data, dict) else {}
    out = {}
    if block == 'server':
        parts = spec_mod.server_parts(d)
        out = {'CPU': _times(d.get('cpu'), d.get('cpu_qty')), '메모리': _times(d.get('mem'), d.get('mem_qty')),
               '디스크': _parts(parts['disks'], 'disk'), 'HBA': _parts(parts['hbas'], 'part'),
               'NIC': _parts(parts['nics'], 'part'), 'GPU': _parts(parts['gpus'], 'part'),
               '전원': str(d.get('psu') or '').strip(), 'OS': str(d.get('os') or '').strip()}
    elif block == 'storage':
        out = {'디스크': _parts(d.get('disks'), 'disk')}
    elif block in ('etc', 'nw'):
        from catalog.spec_norm import doc_spec
        out = {'Spec': doc_spec(d)}   # 납품확인서 비교는 라이선스·PDU까지 포함한 글자
    return {k: v for k, v in out.items() if v}


# ---------------------------------------------------------------------------
# 심의 자료 (= 심의 최종본)
# ---------------------------------------------------------------------------
def _case_items(project):
    if not project.case_id:
        raise ValidationError('프로젝트에 심의건이 연결되어 있지 않습니다.')
    qs = project.case.spec_items.all()
    if project.review_project_id:
        qs = qs.filter(project_id=project.review_project_id)
    return qs.order_by('order', 'id')


def make_po(project, user=None, doc_no='', vendor=''):
    """ADB 심의 구매 사양(지금 값)을 떠서 심의 자료를 만든다. 그 시각을 기준 시각으로 남긴다.
    (2026-12-18 강민수) 비교는 심의에 적힌 '구매하는' 줄 기준: 기존 장비(origin=existing)는 빼고, 뺀 줄은 메모에 남긴다."""
    all_items = list(_case_items(project))
    if not all_items:
        raise ValidationError('심의건에 구매 사양 줄이 없습니다.')
    items = [it for it in all_items if it.origin != 'existing']
    skipped = [it for it in all_items if it.origin == 'existing']
    if not items:
        raise ValidationError('심의건 구매 사양이 모두 기존 장비라 비교할 줄이 없습니다.')
    note = ('기존 장비라 비교에서 뺀 줄: ' + ', '.join(f"{it.name or it.model} {it.model if it.name else ''}".strip()
                                                 for it in skipped))[:1000] if skipped else ''
    with transaction.atomic():
        doc = SourceDoc.objects.create(project=project, kind='PO', doc_no=doc_no, vendor=vendor, note=note,
                                       review_snapshot_at=timezone.now(), created_by=user)
        SourceItem.objects.bulk_create([
            SourceItem(doc=doc, order=i, block=it.block, name=it.name or '', maker=it.maker, model=it.model or it.name,
                       part_no=(it.part_code.cis_code if it.part_code_id else ''), qty=it.qty,
                       specs=spec_fields(it.block, it.data), spec_item=it)
            for i, it in enumerate(items)
        ])
    return doc


def po_changes(po):
    """심의 자료를 만든 뒤 ADB 심의 구매 사양이 바뀐 기록 (최근 순). 없으면 빈 목록."""
    from reviews.models import SpecItem
    if po.kind != 'PO' or not po.review_snapshot_at or not po.project.case_id:
        return []
    qs = SpecItem.history.filter(case_id=po.project.case_id, history_date__gt=po.review_snapshot_at)
    if po.project.review_project_id:
        qs = qs.filter(project_id=po.project.review_project_id)
    kinds = {'+': '추가', '~': '수정', '-': '삭제'}
    return [{'at': h.history_date.isoformat(), 'by': getattr(h.history_user, 'username', '') or '',
             'what': f"{kinds.get(h.history_type, '')} {h.name or h.model}".strip()}
            for h in qs.select_related('history_user').order_by('-history_date')[:50]]


def add_doc(project, kind, items, user=None, **meta):
    """비교 자료를 줄 목록(dict)으로 넣는다. 엑셀·PDF 읽기는 다음 단계에서 이 함수를 부른다."""
    if kind not in dict(SourceDoc.KIND_CHOICES):
        raise ValidationError(f'알 수 없는 자료 종류: {kind}')
    if kind == 'PO':
        raise ValidationError('심의 자료는 ADB 심의 최종본에서 만듭니다 (심의 자료 만들기).')
    if not items:
        raise ValidationError('자료에 줄이 하나도 없습니다.')
    allowed = {'doc_no', 'vendor', 'received_on', 'note', 'file_name'}
    with transaction.atomic():
        doc = SourceDoc.objects.create(project=project, kind=kind, created_by=user,
                                       **{k: v for k, v in meta.items() if k in allowed and v not in (None,)})
        rows = []
        for i, r in enumerate(items):
            specs = r.get('specs') or {}
            if not isinstance(specs, dict):
                raise ValidationError(f'{i + 1}번째 줄: 사양 항목 형식이 올바르지 않습니다.')
            qty = r.get('qty')
            parts = r.get('parts') or []
            if not isinstance(parts, list) or not all(isinstance(p, dict) for p in parts):
                raise ValidationError(f'{i + 1}번째 줄: 부품 목록 형식이 올바르지 않습니다.')
            rows.append(SourceItem(doc=doc, order=i, block=str(r.get('block') or '').strip(),
                                   name=str(r.get('name') or '').strip()[:100],
                                   summary=str(r.get('summary') or '').strip()[:300], parts=parts[:200],
                                   maker=str(r.get('maker') or '').strip(), model=str(r.get('model') or '').strip(),
                                   part_no=str(r.get('part_no') or '').strip(),
                                   qty=float(qty) if qty not in (None, '') else None,
                                   specs={str(k): str(v).strip() for k, v in specs.items() if str(v).strip()},
                                   serial_number=str(r.get('serial_number') or '').strip()))
        SourceItem.objects.bulk_create(rows)
    return doc


# ---------------------------------------------------------------------------
# 자동 대조
# ---------------------------------------------------------------------------
_MODEL_NOISE = re.compile(r'\b(HPE|HP|PROLIANT|COMPUTE|DELL|EMC|POWEREDGE|LENOVO|THINKSYSTEM|SUPERMICRO|NETAPP|'
                          r'CISCO|ARUBA|JUNIPER|HUAWEI|IBM|ATEN|INTEL|PURESTORAGE|PURE|FLASHARRAY|FA)\b')


def norm_model(v):
    """모델 비교용: 제조사·시리즈 낱말, 공백·기호를 뺀다 ('HPE ProLiant DL20 Gen11' = 'DL20gen11')
    (2026-12-18) 괄호 안 설명·용량 꼬리도 뺀다: 'PureStorage FA//X50R5-63TB (4.5TB*14ea)' = 'FlashArray X50R5' = 'X50R5'"""
    up = re.sub(r'\([^)]*\)', ' ', str(v or '').upper())
    up = re.sub(r'-\d+(?:\.\d+)?\s*TB\b', ' ', up)
    return re.sub(r'[\s_\-/]+', '', _MODEL_NOISE.sub(' ', up))


def same_model(a, b):
    """같은 모델인지: 정규화해 같거나, 짧은 쪽(4글자 이상)이 긴 쪽 설명 안에 들어 있으면 같다
    ('MDS 9148T' ↔ 'Cisco MDS 9148T 32G FC switch, w/ 24 active ports')"""
    na, nb = norm_model(a), norm_model(b)
    if not na or not nb:
        return False
    short, long_ = sorted((na, nb), key=len)
    return na == nb or (len(short) >= 4 and short in long_)


_LICENSE_FAMILIES = [('RHEL', ('RHEL', 'RED HAT', 'REDHAT')), ('WINDOWS', ('WINDOWS',)), ('ROSEHA', ('ROSEHA', 'ROSE HA')),
                     ('VSPHERE', ('VSPHERE', 'VMWARE', 'ESXI')), ('VCENTER', ('VCENTER',)), ('ORACLE', ('ORACLE',)),
                     ('MSSQL', ('MSSQL', 'SQL SERVER')), ('VEEAM', ('VEEAM',)), ('ACRONIS', ('ACRONIS',))]


def license_family(v):
    """라이선스 제품군 ('RHEL, 2SKT …' = 'Red Hat Enterprise Linux …' = RHEL). 모르면 ''"""
    up = str(v or '').upper()
    hits = [fam for fam, words in _LICENSE_FAMILIES if any(w in up for w in words)]
    if 'WINDOWS' in hits and 'ROSEHA' in hits:   # 'RoseHA for (windows) Server Edition' 은 RoseHA
        hits.remove('WINDOWS')
    return hits[0] if hits else ''


def same_product(b, t):
    """같은 제품인지: 품번 같음 / 모델 같음 / (라이선스) 제품군 같음"""
    if b.part_no and t.part_no and b.part_no.upper() == t.part_no.upper():
        return True
    if same_model(b.model, t.model):
        return True
    if 'license' in (b.block, t.block):
        fam = license_family(b.model) or license_family(b.name)
        return bool(fam) and fam == (license_family(t.model) or license_family(t.name))
    return False


def norm_name(v):
    """장비명(역할) 비교용: 'DB 서버' = 'DB', 'Control 서버' = 'control'"""
    return re.sub(r'\s+|서버|SERVER', '', str(v or '').upper())


def pair_items(base, target):
    """기준 줄과 비교 줄을 짝짓는다 → [(기준, 비교)] (한쪽이 None이면 누락·추가)
    1) 장비명(역할)과 모델이 같으면 2) 품번이 같으면 3) 모델이 같으면 4) 남은 줄은 같은 구역 안에서 순서대로
    (같은 모델이 DB·Service처럼 역할로 나뉘어도 엇갈리지 않게 장비명을 먼저 본다)"""
    pairs, left = [], list(target)

    def take(pred):
        for t in left:
            if pred(t):
                left.remove(t)
                return t
        return None

    rest = []
    for b in base:
        t = (take(lambda t: norm_name(b.name) and norm_name(b.name) == norm_name(t.name)
                  and same_model(b.model, t.model))
             or take(lambda t: b.part_no and t.part_no and b.part_no.upper() == t.part_no.upper())
             or take(lambda t: same_model(b.model, t.model))
             or take(lambda t: same_product(b, t)))
        if t:
            pairs.append((b, t))
        else:
            rest.append(b)
    for b in rest:
        t = take(lambda t: b.block and t.block == b.block)
        pairs.append((b, t))
    pairs.extend((None, t) for t in left)
    return pairs


def product_result(b, t):
    if t is None:
        return 'missing'
    if b is None:
        return 'added'
    if not same_product(b, t):
        return 'product'
    if (b.qty or 0) != (t.qty or 0):
        return 'qty'
    return 'same'


MEM_DETAIL = '메모리 속도·랭크'      # 채택 견적 ↔ 납품확인서


def text_memory(text):
    """'DDR5 32 × 4, …' → [{규격, qty}]"""
    rows = []
    for part in [p for p in str(text or '').split(',') if p.strip()]:
        name, qty = _split_qty(part)
        s = mem_spec.parse(name)
        if s['gb']:
            rows.append({**s, 'qty': qty})
    return mem_spec.merge(rows)


def item_memory(it):
    """납품 줄 → 대당 메모리 [{규격, qty}]. 부품 원문에서 읽고, 미리보기에서 메모리 칸을 고쳐 부품과 다르면 그 글자를 따른다"""
    text = (it.specs or {}).get('메모리', '')
    typed = text_memory(text)
    if mem_spec.has_detail(typed):
        return typed
    rows = []
    for p in it.parts or []:
        c = _classify(str(p.get('name') or '')) if isinstance(p, dict) else None
        if c and c[0] == '메모리':
            s = mem_spec.parse(p['name'])
            if s['gb']:
                rows.append({**s, 'qty': float(p.get('qty') or 0)})
    rows = mem_spec.merge(rows)
    key = ', '.join(f"{r['gb']}GB × {r['qty']:g}" for r in rows)
    return rows if rows and (not text or field_key('메모리', key) == field_key('메모리', text)) else typed


def memory_lines(b, t, base_text, target_text, result):
    """메모리 항목 → [(항목, 기준 값, 비교 값, 결과)]. 심의와는 세대·용량·수량, 채택 견적과는 속도·랭크까지 본다"""
    from reviews.quote_service import quote_memory
    got = item_memory(t)
    gens = {r['gen'] for r in text_memory(base_text)} - {None}
    if result == 'same' and gens and {r['gen'] for r in got} - {None} - gens:
        result = 'changed'      # DDR4 32GB ↔ DDR5 32GB (예전에는 용량만 봐서 일치로 나왔음)
        target_text = mem_spec.rows_label(got)
    out = [('메모리', base_text, target_text, result)]
    plan = quote_memory(b.spec_item_id) if b.block == 'server' else []
    if mem_spec.has_detail(plan):
        out.append((MEM_DETAIL, f'채택 견적: {mem_spec.rows_label(plan)}', mem_spec.rows_label(got), mem_spec.compare(plan, got)))
    return out


def compare(project, base_doc, target_doc, user=None):
    """자동 대조 → 비교 회차 하나 (제품 줄 + 항목 줄)"""
    if base_doc.project_id != project.project_code or target_doc.project_id != project.project_code:
        raise ValidationError('다른 프로젝트의 자료와는 비교할 수 없습니다.')
    if base_doc.id == target_doc.id:
        raise ValidationError('같은 자료끼리는 비교할 수 없습니다.')
    base = list(base_doc.items.all())
    target = list(target_doc.items.all())
    with transaction.atomic():
        rnd = CheckRound.objects.create(project=project, base_doc=base_doc, target_doc=target_doc)
        order = 0
        for b, t in pair_items(base, target):
            parent = CheckLine.objects.create(
                round=rnd, order=order, level='PRODUCT', base_item=b, target_item=t,
                base_value=_product_text(b), target_value=_product_text(t), result=product_result(b, t))
            order += 1
            if b is None or t is None:
                continue
            bs, ts = b.specs or {}, t.specs or {}
            # 기준(심의 자료)에 있는 항목만 대조한다 (심의에 없는 전원 등으로 사유가 쏟아지지 않게)
            keys = [k for k in FIELD_ORDER if k in bs] + sorted(set(bs) - set(FIELD_ORDER))
            for k in keys:
                if k == 'OS' and k not in ts:   # OS 는 납품확인서에 거의 안 적혀 대조하지 않는다
                    continue
                if k == 'Spec' and not ts.get('Spec'):
                    # NW·ETC Spec 글: 납품확인서 모델·요약·부품 글에 심의 Spec 의 숫자(포트 수·속도 등)가 다 있는지 (2026-12-18)
                    tv = _item_text(t)
                    CheckLine.objects.create(round=rnd, parent=parent, order=order, level='ITEM', field=k,
                                             base_item=b, target_item=t, base_value=bs[k], target_value=tv[:300],
                                             result=spec_numbers_result(bs[k], tv))
                    order += 1
                    continue
                if not ts:
                    # 심의에는 있는데 납품확인서에서 사양을 못 찾음 → 건너뛰지 않고 '확인 필요' (2026-12-18 심의 기준)
                    res = 'unsure'
                else:
                    res = same_by_key(k, bs.get(k, ''), ts.get(k, ''))
                found = [(k, bs.get(k, ''), ts.get(k, ''), res)]
                if k == '메모리':
                    found = memory_lines(b, t, *found[0][1:])
                for field, bv, tv, r in found:
                    CheckLine.objects.create(round=rnd, parent=parent, order=order, level='ITEM', field=field,
                                             base_item=b, target_item=t, base_value=bv[:300], target_value=tv[:300], result=r)
                    order += 1
    return rnd


def _item_text(it):
    parts = ' '.join(str(p.get('name') or '') for p in (it.parts or []) if isinstance(p, dict))
    return re.sub(r'\s+', ' ', ' '.join(x for x in (it.model, it.summary, parts) if x)).strip()


_SPEC_NUM = re.compile(r'(\d+(?:\.\d+)?)')


def spec_numbers_result(spec, text):
    """심의 Spec 글의 숫자(2글자 이상 또는 단위 붙은 수)가 납품 글에 모두 있으면 일치, 하나라도 없으면 확인 필요"""
    nums = {n for n in _SPEC_NUM.findall(str(spec or '')) if len(n) >= 2 or re.search(rf'\b{n}\s*(G|P|U|T)', spec, re.I)}
    if not nums:
        return 'unsure'
    have = set(_SPEC_NUM.findall(str(text or '')))
    return 'same' if nums <= have else 'unsure'


def _product_text(it):
    if it is None:
        return ''
    q = spec_mod.clean_num(it.qty) if it.qty is not None else ''
    return f"{it.model}{' × ' + str(q) if q != '' else ''}"


# ---------------------------------------------------------------------------
# 사유·확정
# ---------------------------------------------------------------------------
def set_reason(line, reason, user=None):
    if line.round.status == 'CONFIRMED':
        raise ValidationError('확정된 비교입니다. 확정을 푼 뒤 고쳐 주세요.')
    line.reason = str(reason or '').strip()[:300]
    line.reason_by = user if line.reason else None
    line.save()
    return line


def missing_reasons(rnd):
    return [ln for ln in rnd.lines.all() if ln.needs_reason]


def confirm(rnd, user=None):
    """확정: 차이마다 사유가 있어야 한다. 심의 자료가 심의보다 오래됐으면 막는다.
    확정하면 비교 자료 줄(서버·스토리지·NW)마다 수량만큼 입고 장비를 만든다 (이미 있으면 그대로)."""
    if rnd.status == 'CONFIRMED':
        return []
    left = missing_reasons(rnd)
    if left:
        raise ValidationError(f'차이 나는 줄에 사유를 적어 주세요 (남은 사유 {len(left)}개).')
    if rnd.base_doc.kind == 'PO' and po_changes(rnd.base_doc):
        raise ValidationError('심의 자료를 만든 뒤 ADB 심의 사양이 바뀌었습니다. 최신 심의로 심의 자료를 다시 만들거나 '
                              '바뀐 내용을 확인해 주세요.')
    created = []
    with transaction.atomic():
        rnd.status, rnd.confirmed_by, rnd.confirmed_at = 'CONFIRMED', user, timezone.now()
        rnd.save()
        if rnd.target_doc.kind == 'DELIVERY':
            spec_by_target = {ln.target_item_id: ln.base_item.spec_item_id
                              for ln in rnd.lines.filter(level='PRODUCT').select_related('base_item')
                              if ln.target_item_id and ln.base_item_id}
            for it in rnd.target_doc.items.all():
                if it.block not in UNIT_BLOCKS or not it.qty or it.units.exists():
                    continue
                serials = [s.strip() for s in re.split(r'[,;\n]+', it.serial_number or '') if s.strip()]
                for n in range(1, int(it.qty) + 1):
                    created.append(ReceivingUnit.objects.create(
                        project=rnd.project, source_item=it, spec_item_id=spec_by_target.get(it.id), seq=n,
                        block=it.block, maker=it.maker, model=it.model,
                        serial_number=serials[n - 1] if n <= len(serials) else None))
            if created:   # 같은 PJT 사내 입고 랙 빈 자리에 자동 등록 (2026-12-18 강민수)
                from intake.flow import register_receiving
                rnd.intake_registered = register_receiving(rnd.project.project_code)
    return created


def reopen(rnd):
    rnd.status, rnd.confirmed_by, rnd.confirmed_at = 'CHECKING', None, None
    rnd.save()
    return rnd


# ---------------------------------------------------------------------------
# 입고 장비 저장 (S/N은 막고, 호스트명·IP는 경고)
# ---------------------------------------------------------------------------
UNIT_FIELDS = ('serial_number', 'hostname', 'ipmi_ip', 'service_ip', 'switch_port', 'stage')


def save_unit(unit, data):
    from assets.models import ServerAsset
    for f in UNIT_FIELDS:
        if f in data:
            setattr(unit, f, str(data[f] or '').strip())
    if unit.stage not in dict(ReceivingUnit.STAGE_CHOICES):
        raise ValidationError(f'알 수 없는 단계: {unit.stage}')
    v = (unit.serial_number or '').strip()
    if v and ReceivingUnit.objects.filter(serial_number__iexact=v).exclude(id=unit.id).exists():
        raise ValidationError(f'S/N {v}은(는) 이미 다른 입고 장비에 등록되어 있습니다.')
    warnings = []
    sn = (unit.serial_number or '').strip()
    if sn:
        other = ServerAsset.objects.filter(serial_number__iexact=sn).exclude(receiving_unit=unit).first()
        if other:
            warnings.append(f'S/N {sn}이(가) 랙 장비({other.hostname or other.model_name})에도 있습니다.')
    if unit.hostname and ReceivingUnit.objects.filter(hostname__iexact=unit.hostname).exclude(id=unit.id).exists():
        warnings.append(f'호스트명 {unit.hostname}을(를) 다른 입고 장비도 씁니다.')
    for f in ('ipmi_ip', 'service_ip'):
        for ip in [p.strip() for p in re.split(r'[,;\s]+', getattr(unit, f) or '') if p.strip()]:
            if ReceivingUnit.objects.filter(**{f'{f}__icontains': ip}).exclude(id=unit.id).exists():
                warnings.append(f'IP {ip}을(를) 다른 입고 장비도 씁니다.')
    if unit.switch_port and ReceivingUnit.objects.filter(switch_port__iexact=unit.switch_port).exclude(id=unit.id).exists():
        warnings.append(f'스위치 포트 {unit.switch_port}이(가) 겹칩니다.')
    unit.save()
    return warnings


# ---------------------------------------------------------------------------
# 지우기 (2026-12-09): 프로젝트 · 비교 자료(심의 자료·납품확인서) · 비교표(회차)
#  - 확정된 비교표가 걸려 있으면 막는다 ('확정 풀기' 먼저)
#  - 입고 장비에 S/N·호스트명·IP·포트를 넣었거나 단계가 '셋업 대기'가 아니거나 랙·현장 장비와 이어졌으면 막는다
#  - 아직 아무것도 넣지 않은 입고 장비는 함께 지운다
#  - 지운 기록은 simple_history 에 남는다 (누가·언제)
# ---------------------------------------------------------------------------
def unit_has_data(u):
    """사람이 손댄 입고 장비인가: 만든 뒤 한 번이라도 고쳤거나, 셋업이 진행됐거나, 랙·현장 장비와 이어졌다.
    (확정할 때 납품확인서에 적힌 S/N을 그대로 넣은 것은 손댄 것으로 보지 않는다)"""
    return bool(u.stage != 'WAIT' or u.server_asset_id or u.field_asset_id
                or u.history.exclude(history_type='+').exists())


def _scope(target):
    """지울 대상과 함께 지워질 것: (이름, 비교표 qs, 자료 qs, 입고 장비 list)"""
    from .models import Project
    if isinstance(target, CheckRound):
        return '비교표', CheckRound.objects.filter(id=target.id), SourceDoc.objects.none(), []
    if isinstance(target, SourceDoc):
        from django.db.models import Q
        rounds = CheckRound.objects.filter(Q(base_doc=target) | Q(target_doc=target))
        units = list(ReceivingUnit.objects.filter(source_item__doc=target))
        label = f"{target.get_kind_display().split(' (')[0]} {target.doc_no or ''}".strip()
        return label, rounds, SourceDoc.objects.filter(id=target.id), units
    if isinstance(target, Project):
        return (f'프로젝트 {target.project_code}', target.rounds.all(), target.docs.all(), list(target.units.all()))
    raise ValidationError('지울 수 없는 대상입니다.')


def delete_plan(target):
    """지우기 전 확인: {'target', 'blockers': [막는 이유], 'along': [함께 지워지는 것]}"""
    from .models import Project
    label, rounds, docs, units = _scope(target)
    blockers, along = [], []
    confirmed = [r for r in rounds if r.status == 'CONFIRMED']
    if confirmed:
        blockers.append(f"확정된 비교표{'' if isinstance(target, CheckRound) else f' {len(confirmed)}개'}가 있습니다. "
                        f"비교표에서 「확정 풀기」를 먼저 해 주세요.")
    filled = [u for u in units if unit_has_data(u)]
    if filled:
        blockers.append(f'입고 장비 {len(filled)}대에 S/N·호스트명·IP 등을 입력했거나 셋업이 진행됐습니다. '
                        f'셋업 중인 장비가 사라지지 않도록 막았습니다.')
    if isinstance(target, Project):
        for kind, name in SourceDoc.KIND_CHOICES:
            n = docs.filter(kind=kind).count()
            if n:
                along.append(f"{name.split(' (')[0]} {n}건")
    n_rounds = rounds.count() if not isinstance(target, CheckRound) else 0
    if n_rounds:
        along.append(f'비교표 {n_rounds}개')
    if units:
        along.append(f'입고 장비 {len(units)}대 (아직 정보를 넣지 않은 것)')
    return {'target': label, 'blockers': blockers, 'along': along}


def delete_target(target):
    plan = delete_plan(target)
    if plan['blockers']:
        raise ValidationError(' '.join(plan['blockers']))
    from .models import Project
    _, rounds, docs, units = _scope(target)
    with transaction.atomic():
        # 지우는 순서: 입고 장비(프로젝트를 PROTECT) → 비교표(자료를 PROTECT) → 자료 → 프로젝트
        for u in units:
            u.delete()
        for r in list(rounds):
            r.delete()
        for d in list(docs):
            d.delete()
        if isinstance(target, Project):
            target.delete()
    return plan
