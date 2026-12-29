"""견적 회차·매핑·업체 비교·채택 (2026-12-11 강재규)

- 회차(QuoteRound): 견적요청 한 번. 만들 때 구매 사양 줄 사본을 남긴다.
- add_quote: 견적서 엑셀을 읽어(quote_read) 줄을 심의 구조로 나누고(quote_classify) 구매 사양 줄과 자동으로 짝짓는다.
- round_summary: 요청 장비(사본 줄) × 항목 행마다 견적서별 금액, 경고. 화면 비교 표.
- cost_prices: 채택 견적이 있는 가장 최근 회차의 금액 → PPT 비용 표 단가·금액 (spec.build_workbook prices).

금액 규칙
- 서버: 묶음 분류별 대당 금액 = Σ 줄 금액 ÷ (대당 줄이면 1, 아니면 묶음 수량) + 붙인 교체 부품 ÷ 그 묶음 수량.
  매핑한 구매 사양 줄마다 대당 금액 × 줄 수량.
- 스토리지: controller(본체·구성품 전부) / disk / service. 한 금액이면 controller에 전부, 경고.
- ETC·NW·License: 매핑한 줄 금액 합.
- OS·Oracle(직접 구매): 견적에 매핑된 줄(OEM)이 있으면 견적 금액, 없으면 DirectPrice 단가 × 사양 수량.
"""
import json
import re

from django.db import transaction
from django.utils import timezone

from assets.services import ValidationError
from catalog import mem_spec
from catalog.models import DirectPrice
from receiving.delivery_pdf import specs_from_parts
from receiving.services import same_model, spec_fields
from receiving.spec_keys import _PARSERS, _cpu, _disk, _split_qty, same_by_key

from .quote_disks import quote_parts_check
from . import spec
from .models import Quote, QuoteGroup, QuoteLine, QuoteRound, SpecItem
from .quote_classify import classify, is_oem, part_key
from .quote_date import price_date
from .quote_read import read_quote
from .quote_add_storage import model_text, same_storage
from .services import case_items, item_dict

SERVER_CATS = ('mainboard', 'cpu', 'memory', 'disk', 'gpu', 'service')
STORAGE_CATS = ('controller', 'disk', 'service')
LUMP_WARN = '스토리지 금액이 나뉘지 않음 — 업체에 분리 요청'
DSP_WARN = '사양서는 DSP(OEM)인데 견적에 OEM 없음 — 직접 구매 단가로 넣음'
VL_WARN = '사양서는 VL인데 견적에 OEM 있음'
NO_DIRECT = '직접 구매 단가 미등록'
DIRECT_KEYS = ('win_vl', 'win_dsp', 'rhel', 'oracle_ee', 'oracle_se', 'mssql')   # 직접 구매 단가를 둘 수 있는 제품
SNAP_KEYS = ('id', 'block', 'kind', 'name', 'maker', 'model', 'qty', 'origin', 'data')


# ---------------------------------------------------------------------------
# 회차·견적서 등록
# ---------------------------------------------------------------------------
def create_round(case, user=None, stage='SPEC', note=''):
    if stage not in dict(QuoteRound.STAGE_CHOICES):
        raise ValidationError('단계 값이 올바르지 않습니다.')
    last = case.quote_rounds.order_by('-no').first()
    return QuoteRound.objects.create(case=case, no=(last.no + 1) if last else 1, stage=stage, note=note,
                                     spec_snapshot=case_items(case), created_by=user, requested_on=timezone.localdate())


def _maker(fmt):
    return {'tobedone': 'HPE', 'tni': 'DELL'}.get(fmt, '')


@transaction.atomic
def add_quote(rnd, fileobj, file_name, sheet=None, vendor='', user=None):
    from datetime import date
    from django.core.files import File
    q = read_quote(fileobj, sheet)
    meta = q['meta']
    quote = Quote(round=rnd, vendor=(vendor or meta['vendor'] or '').strip(), maker=_maker(q['fmt']),
                  quote_no=meta['quote_no'], quote_date=date.fromisoformat(meta['quote_date']) if meta['quote_date'] else None,
                  file_name=file_name, sheet=q['sheet'], fmt=q['fmt'], conditions=meta['conditions'],
                  total_supply=meta['stated_total'], read_total=q['read_total'], uploaded_by=user)
    quote.price_date, quote.price_date_src = price_date(file_name, fileobj, quote.quote_date)
    quote.save()
    if hasattr(fileobj, 'seek'):
        fileobj.seek(0)
    quote.file.save(file_name or 'quote.xlsx', File(fileobj, name=file_name or 'quote.xlsx'), save=True)
    groups = {}
    for g in q['groups']:
        groups[g['key']] = QuoteGroup.objects.create(quote=quote, order=g['key'], label=g['label'][:150],
                                                     desc=g['desc'][:500], qty=g['qty'] or 1, kind=g['kind'])
    for i, ln in enumerate(q['lines']):
        g = groups.get(ln['group'])
        if ln['head']:
            cat = ''
        elif ln['note']:
            cat = 'note'
        else:
            cat = classify(ln, g and g.kind, g and f'{g.label} {g.desc}')
        qty = ln['qty'] or 0
        QuoteLine.objects.create(
            quote=quote, group=g, order=i, row=ln['row'], label=ln['label'][:50], part_no=ln['part_no'][:100],
            desc=ln['desc'][:500], qty=ln['qty'], unit_supply=ln['unit_supply'], amount_supply=ln['amount_supply'],
            unit_list=ln['unit_list'], amount_list=ln['amount_list'], per_unit=ln['per_unit'], head=ln['head'],
            category=cat, auto_category=cat,
            part_key=part_key(cat, ln)[:150] if cat and cat != 'note' else '',
            unit_part_price=round(ln['amount_supply'] / qty, 2) if cat and cat != 'note' and qty else ln['unit_supply'])
    if rnd:
        auto_map(quote)
    return quote


# 단가가 있는 파츠 줄 (파츠 단가 화면이 읽는 줄)
def _priced_lines():
    return QuoteLine.objects.filter(head=False, unit_part_price__gt=0).exclude(category__in=('', 'note')).exclude(part_key='')


def add_price_quotes(fileobj, file_name, user=None):
    """단가용 견적서 (2026-12-22 강재규): 심의·유지보수 건 없이 파츠 단가에만 넣는다. 견적서로 읽히는 시트는 모두 한 건씩.
    이미 단가용으로 올린 시트(파일 이름·시트·공급사·합계가 같음)는 건너뛰고, 넣을 시트가 하나도 없으면 오류"""
    from .quote_read import FORMAT_MSG, quote_sheets
    sheets = quote_sheets(fileobj)
    if not sheets:
        raise ValidationError(FORMAT_MSG)
    out, dup = [], 0
    try:
        with transaction.atomic():
            for name in sheets:
                fileobj.seek(0)
                quote = add_quote(None, fileobj, file_name, sheet=name, user=user)
                out.append(quote)
                same = Quote.objects.filter(round=None, file_name=quote.file_name, sheet=quote.sheet, vendor=quote.vendor,
                                            read_total=quote.read_total).exclude(pk=quote.pk).exists()
                if same or not _priced_lines().filter(quote=quote).exists():
                    dup += same
                    out.pop()
                    quote.delete()
                    quote.file.storage.delete(quote.file.name)
            if not out:
                raise ValidationError('이미 올린 단가용 견적서입니다.' if dup else '단가가 있는 파츠 줄을 찾지 못했습니다.')
    except Exception:
        for quote in out:   # 저장이 취소되면 원본 파일도 남기지 않음
            quote.file.storage.delete(quote.file.name)
        raise
    return out


def price_quote_dict(quote):
    return {'id': quote.id, 'file_name': quote.file_name, 'sheet': quote.sheet, 'vendor': quote.vendor,
            'date': quote.price_date.isoformat() if quote.price_date else '', 'date_src': quote.get_price_date_src_display(),
            'parts': _priced_lines().filter(quote=quote).values('category', 'part_key').distinct().count(),
            'uploaded_by': quote.uploaded_by.username if quote.uploaded_by else '',
            'uploaded_on': timezone.localdate(quote.uploaded_at).isoformat()}


# ---------------------------------------------------------------------------
# 자동 매핑
# ---------------------------------------------------------------------------
def _live_items(rnd):
    ids = [s['id'] for s in rnd.spec_snapshot]
    return {o.id: o for o in SpecItem.objects.filter(id__in=ids, case_id=rnd.case_id)}


def _purchasable(o):
    return o.origin != 'existing'


def _priced(ln):
    return not ln.head and ln.category not in ('', 'note') and ln.amount_supply


def _license_key(o):
    d = o.data or {}
    return spec.basis_of(item_dict(o)) or spec.basis_for(o.model, d.get('edition')) or ''


# 랙 전원 품목 (2026-12-29 강재규): 심의는 Rack 한 줄(PDU는 PDU 칸)인데 견적서는 PDU·리셉터클을 따로 적는다 → Rack 줄에 합침
_RACK_POWER = re.compile(r'\bPDU\b|RECEPTACLE|리셉터클|리셉타클|콘센트', re.I)
_RACK_BODY = re.compile(r'\b\d{2}U\b', re.I)      # '42U Rack (PDU 포함)'은 랙 본체


def is_rack_power(desc):
    return bool(_RACK_POWER.search(desc or '')) and not _RACK_BODY.search(desc or '')


def _etc_kind(o):
    """ETC 줄이 PDU·Rack 중 무엇인지 (유형 칸 우선, 없으면 이름·모델). 아니면 ''"""
    if o.block != 'etc':
        return ''
    kind = (o.kind or '').upper()
    if kind in ('KVM', 'SAN'):
        return ''
    words = f'{kind} {o.name} {o.model}'.upper()
    return 'PDU' if 'PDU' in words else 'RACK' if 'RACK' in words else ''


def _rack_power_item(items):
    """랙 전원 품목이 들어갈 구매 사양 줄: PDU 줄이 따로 있으면 거기, 없으면 Rack 줄"""
    return next((o for k in ('PDU', 'RACK') for o in items if _etc_kind(o) == k), None)


def _item_match(o, text_):
    """견적 줄(또는 묶음) 글자 ↔ ETC·NW·License·스토리지 사양 줄"""
    up = (text_ or '').upper()
    words = ' '.join(x for x in (o.kind, o.name, o.model) if x).upper()
    if o.model and same_model(o.model, text_):
        return True
    if o.block == 'etc':
        for w in ('KVM', 'RACK', 'PDU'):
            if w in up and w in words:
                return True
    if o.block == 'license':
        if 'ROSE' in up and 'ROSE' in words:
            return ('MIRROR' in up) == ('MIRROR' in words)
        for w in ('VSPHERE', 'VCENTER', 'MSSQL', 'SQL SERVER'):
            if w in up and w.split()[0] in words:
                return True
    return False


def _os_match(o, ln):
    key = _license_key(o)
    up = ln.desc.upper()
    if ln.category == 'oracle':
        return key.startswith('oracle')
    if 'WINDOWS' in up:
        return key.startswith('win')
    if 'RED HAT' in up or 'RHEL' in up or 'REDHAT' in up:
        return key == 'rhel'
    return False


def _srv_name(t):
    """서버 이름 비교용: 띄어쓰기·기호·'서버' 글자를 뺀 대문자 ('ADMS DB-A' → 'ADMSDBA')"""
    return re.sub(r'[\s\-_./()]+|서버|SERVER', '', (t or '').upper())


def _name_fits(group, o):
    name = _srv_name(group.label)
    return bool(name) and name in _srv_name(o.name)


def _pair_doubt(group, servers):
    """이름이 맞는 서버를 두고 다른 서버와 짝지어진 묶음 → 확인 문구 (없으면 '')"""
    paired = list(group.spec_items.all())
    ids = {o.id for o in paired}
    odd = [o for o in paired if not _name_fits(group, o)]
    better = [o for o in servers if o.id not in ids and _name_fits(group, o) and (not o.model or same_model(o.model, group.desc))]
    if not odd or not better:
        return ''
    names = lambda xs: ', '.join(o.name or o.model for o in xs)  # noqa: E731
    return f"{group.label}: 짝지은 서버({names(odd)})와 이름이 다릅니다. 이름이 맞는 서버: {names(better)} — 줄 보기에서 확인해 주세요"


def _storage_doubt(o, lines):
    """스토리지가 하나뿐이면 모델이 달라도 짝짓는다 → 모델이 다르면 확인 문구 (2026-12-29 강재규)"""
    texts = [ln.desc for ln in lines if ln.category == 'controller' and ln.amount_supply]
    heads = [f'{ln.group.label} {ln.group.desc}' for ln in lines if ln.group]
    seen = [t for t in texts if model_text(t)]
    if not o.model or not seen or any(same_storage(o.model, t) for t in texts + heads):
        return ''
    return f'스토리지 모델 확인: 요청 {o.model} / 견적 {seen[0][:60]}'


def auto_map(quote, blanks_only=False):
    """견적 줄·서버 묶음 ↔ 구매 사양 줄. blanks_only: 이미 짝이 있는 것은 그대로 두고 빈 것만"""
    items = [o for o in _live_items(quote.round).values() if _purchasable(o)]
    items.sort(key=lambda o: (o.order, o.id))
    servers = [o for o in items if o.block == 'server']
    lines = list(quote.lines.select_related('group').order_by('order'))
    taken = set(quote.groups.filter(kind='server', spec_items__isnull=False).values_list('spec_items', flat=True)) if blanks_only else set()
    # 1) 서버 묶음 ↔ 서버 줄 (모델 + CPU 모델, 같은 사양이 여러 줄이면 묶음 수량만큼 순서대로)
    #    이름이 맞는 서버를 모든 묶음에 먼저 주고 (긴 이름부터), 모자란 만큼만 남은 서버로 채운다 (2026-12-29 강재규)
    todo = [g for g in quote.groups.filter(kind='server').order_by('order') if not (blanks_only and g.spec_items.exists())]
    picks = {g.id: [] for g in todo}
    for named in (True, False):
        for g in sorted(todo, key=lambda g: -len(_srv_name(g.label))) if named else todo:
            cpu = next((ln.part_key.split(':', 1)[1] for ln in lines if ln.group_id == g.id and ln.category == 'cpu'), '')

            def fits(o, need_cpu=True):
                ok_model = same_model(o.model, g.desc) or same_model(o.model, g.label)
                ok_cpu = cpu and _cpu(str((o.data or {}).get('cpu') or '')) == cpu
                return o.id not in taken and (ok_model or not o.model) and (ok_cpu or not need_cpu)
            cands = [o for o in servers if fits(o)] or [o for o in servers if fits(o, False) and same_model(o.model, g.desc)]
            if named:
                cands = [o for o in cands if _name_fits(g, o)]
            pick = cands[:max(0, int(g.qty or 1) - len(picks[g.id]))]
            picks[g.id] += pick
            taken.update(o.id for o in pick)
    for g in todo:
        g.spec_items.set(picks[g.id])
    others = [o for o in items if o.block != 'server']
    # 2) 서버 밖 줄
    group_hit = {}
    for g in quote.groups.exclude(kind='server'):
        if g.kind == 'item':
            hit = next((o for o in others if _item_match(o, f'{g.label} {g.desc}')), None)
            if hit:
                group_hit[g.id] = hit
    server_keys = {}
    for ln in lines:
        if ln.group and ln.group.kind == 'server' and ln.category in ('memory', 'disk'):
            server_keys.setdefault(ln.part_key, set()).add(ln.group_id)
    for ln in lines:
        if not _priced(ln) or (ln.group and ln.group.kind == 'server' and ln.category not in ('os', 'oracle')):
            continue
        if blanks_only and (ln.spec_item_id or ln.target_group_id):
            continue
        if ln.category in ('memory', 'disk'):        # 교체 부품 → 같은 부품을 가진 서버 묶음이 하나면 거기
            gs = server_keys.get(ln.part_key, set())
            if len(gs) == 1:
                ln.target_group_id = next(iter(gs))
                ln.warn = ''
            else:
                ln.warn = '교체 대상 서버 묶음을 골라 주세요'
            ln.save(update_fields=['target_group', 'warn'])
            continue
        hit = None
        if ln.category in ('os', 'oracle'):
            hit = next((o for o in others if o.block == 'license' and _os_match(o, ln)), None)
        elif ln.category == 'controller':
            stos = [o for o in others if o.block == 'storage']
            hit = next((o for o in stos if _item_match(o, ln.desc)), None) or (stos[0] if len(stos) == 1 else None)
        elif is_rack_power(ln.desc):
            hit = _rack_power_item(others)
        else:
            hit = next((o for o in others if _item_match(o, ln.desc)), None)
        if not hit and ln.group_id in group_hit:
            hit = group_hit[ln.group_id]
        if hit:
            ln.spec_item = hit
            ln.save(update_fields=['spec_item'])


# ---------------------------------------------------------------------------
# 사용자가 고치기·채택
# ---------------------------------------------------------------------------
def _check_item(quote, spec_item_id):
    if spec_item_id in (None, ''):
        return None
    o = SpecItem.objects.filter(id=spec_item_id, case_id=quote.round.case_id).first()
    if not o:
        raise ValidationError('이 심의건의 구매 사양 줄이 아닙니다.')
    return o


def refill(quote):
    """빈 짝 다시 찾기 (2026-12-29): 사람이 고른 짝은 그대로 두고 비어 있는 줄·서버 묶음만. → 새로 짝지은 수"""
    if quote.merged_into_id:
        raise ValidationError('합쳐진 견적은 대표 견적에서 해 주세요.')

    def count():
        return (quote.lines.exclude(spec_item=None, target_group=None).count()
                + quote.groups.filter(kind='server', spec_items__isnull=False).distinct().count())
    before = count()
    with transaction.atomic():
        auto_map(quote, blanks_only=True)
    return count() - before


def _fill_rack_power(line):
    """Rack 본체 줄에 Rack 사양을 고르면 같은 묶음의 짝 없는 PDU·리셉터클도 같이"""
    if not line.spec_item or _etc_kind(line.spec_item) != 'RACK' or is_rack_power(line.desc):
        return
    items = [o for o in _live_items(line.quote.round).values() if _purchasable(o)]
    to = next((o for o in items if _etc_kind(o) == 'PDU'), line.spec_item)
    for ln in line.quote.lines.filter(group=line.group_id, spec_item=None, head=False, category='item'):
        if is_rack_power(ln.desc):
            ln.spec_item = to
            ln.save(update_fields=['spec_item'])


# 삼성 제조 확인 뒤 처리 (2026-12-29 강재규): 품명에 삼성 근거가 없는 줄을 업체에 확인한 결과
MAKER_STATUS = {'samsung': '삼성 제조 확인', 'exempt': '예외 인정', 'replace': '교체 요청'}


@transaction.atomic
def set_maker_check(line, status, note='', user=None):
    """확인 결과 저장. 같은 회차의 같은 부품(P/N·내역이 같은 서버 줄)에 함께 적용. status ''이면 지움. → 적용한 줄 수"""
    status, note = str(status or ''), str(note or '').strip()[:300]
    if status and status not in MAKER_STATUS:
        raise ValidationError('처리 결과 값이 올바르지 않습니다.')
    if line.category not in ('memory', 'disk'):
        raise ValidationError('메모리·디스크 줄에만 넣을 수 있습니다.')
    if status in ('samsung', 'exempt') and not note:
        raise ValidationError('근거를 적어 주세요. (예: 업체 회신 내용, 예외 사유)')
    val = {'status': status, 'note': note, 'by': user.username if user else '',
           'on': timezone.localdate().isoformat()} if status else {}
    n = 0
    for ln in QuoteLine.objects.select_for_update().filter(quote__round_id=line.quote.round_id, category=line.category, desc=line.desc,
                                                           part_no=line.part_no):
        ln.maker_check = val
        ln.save(update_fields=['maker_check'])
        n += 1
    return n


def line_mem(ln):
    """메모리 줄의 규격: 고친 값이 있으면 그 값, 없으면 내역에서 읽은 값"""
    return {**dict.fromkeys(mem_spec.KEYS), **ln.mem} if ln.mem else mem_spec.parse(ln.desc)


def quote_memory(spec_item_id):
    """구매 사양 서버 줄 → 채택 견적의 대당 메모리 [{규격, qty}] (예정 값). 채택 견적·메모리 줄이 없으면 []
    교체 부품(예: 삼성 Parts)이 붙은 묶음은 교체 부품이 실제 들어올 메모리다."""
    if not spec_item_id:
        return []
    g = (QuoteGroup.objects.filter(kind='server', spec_items=spec_item_id, quote__adopted=True, quote__merged_into=None)
         .order_by('-quote__round__no').first())
    if not g:
        return []
    lines = QuoteLine.objects.filter(quote_id=g.quote_id, category='memory', head=False)
    swap = list(lines.filter(target_group=g).select_related('group'))
    gq = g.qty or 1
    if swap:    # 교체 부품 묶음 'Parts ×8' 아래 줄은 1개로 적힘 → 묶음 수량을 곱해 전체 개수
        return mem_spec.merge([{**line_mem(ln), 'qty': (ln.qty or 0) * ((ln.group.qty or 1) if ln.group_id else 1) / gq}
                               for ln in swap])
    return mem_spec.merge([{**line_mem(ln), 'qty': (ln.qty or 0) / (1 if ln.per_unit else gq)} for ln in lines.filter(group=g)])


def set_line(line, category=None, spec_item_id=..., target_group_id=..., mem=...):
    if mem is not ...:
        if (category or line.category) != 'memory':
            raise ValidationError('메모리 줄에만 규격을 넣을 수 있습니다.')
        new = mem_spec.clean(mem) if mem else {}
        line.mem = {} if new == mem_spec.parse(line.desc) else new   # 자동값과 같으면 저장하지 않음
    if category is not None:
        if category not in dict(QuoteLine.CATEGORY_CHOICES):
            raise ValidationError('분류 값이 올바르지 않습니다.')
        line.category = category
    if spec_item_id is not ...:
        line.spec_item = _check_item(line.quote, spec_item_id)
    if target_group_id is not ...:
        if target_group_id in (None, ''):
            line.target_group = None
        else:
            g = QuoteGroup.objects.filter(id=target_group_id, quote_id=line.quote_id, kind='server').first()
            if not g:
                raise ValidationError('같은 견적서의 서버 묶음이 아닙니다.')
            line.target_group = g
            line.warn = ''
    line.save()
    if spec_item_id is not ... and line.spec_item_id:
        _fill_rack_power(line)
    return line


def set_group(group, spec_item_ids):
    group.spec_items.set([_check_item(group.quote, i) for i in spec_item_ids or []])
    return group


def adopt(quote):
    if quote.merged_into_id:
        raise ValidationError('합쳐진 견적은 대표 견적에서 채택해 주세요.')
    quote.adopted = True
    quote.save()


def unadopt(quote):
    quote.adopted = False
    quote.save(update_fields=['adopted'])


# ---------------------------------------------------------------------------
# 견적 합치기 (2026-12-22 강재규)
# 같은 업체 견적이 시트·파일 여러 개로 쪼개져 오면 채택이 회차당 하나라 한쪽 금액만 PPT에 들어갔다.
# 합치면 줄·묶음을 대표 견적으로 옮기고(src_quote = 원래 견적) 합쳐진 견적은 화면·비교·채택에서 빠진다.
# 원본 파일·견적서 합계·읽은 합계는 각 견적에 그대로 두고 대표 견적에서 더해 보여 준다 → 풀기로 되돌림.
# ---------------------------------------------------------------------------
def visible_quotes(rnd):
    """화면·비교에 나오는 견적 (합쳐진 견적 제외)"""
    return rnd.quotes.filter(merged_into__isnull=True)


def quote_parts(quote):
    """대표 견적 + 합쳐진 견적 (id 순)"""
    return [quote] + list(quote.merged_parts.order_by('id'))


def _sum_or_none(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals), 2) if vals else None


def merged_totals(quote):
    """(견적서 합계, 읽은 합계) — 합친 견적이면 원본마다 더함"""
    parts = quote_parts(quote)
    return _sum_or_none(p.total_supply for p in parts), _sum_or_none(p.read_total for p in parts)


@transaction.atomic
def merge_quotes(target, others):
    """others 견적들을 target으로 합침. 이미 다른 견적에 합쳐진 견적·다른 회차 견적은 안 됨"""
    target = Quote.objects.select_for_update().get(pk=target.pk)
    if target.merged_into_id:
        raise ValidationError('이미 다른 견적에 합쳐진 견적입니다.')
    ids = [o.pk if isinstance(o, Quote) else int(o) for o in others or []]
    ids = [i for i in dict.fromkeys(ids) if i != target.pk]
    if not ids:
        raise ValidationError('합칠 견적을 골라 주세요.')
    srcs = list(Quote.objects.select_for_update().filter(pk__in=ids))
    if len(srcs) != len(ids):
        raise ValidationError('없는 견적이 있습니다.')
    adopted = target.adopted
    for src in srcs:
        if src.round_id != target.round_id:
            raise ValidationError('같은 회차의 견적만 합칠 수 있습니다.')
        if src.merged_into_id:
            raise ValidationError(f'{src.vendor} {src.sheet}: 이미 다른 견적에 합쳐진 견적입니다.')
        adopted = adopted or src.adopted
        g_base = (target.groups.order_by('-order').values_list('order', flat=True).first() or 0) + 1
        l_base = (target.lines.order_by('-order').values_list('order', flat=True).first() or 0) + 1
        # 합쳐 있던 견적(src의 자식)은 대표를 target으로 바꿈. 줄의 src_quote는 이미 그 자식이므로 그대로
        Quote.objects.filter(merged_into=src).update(merged_into=target)
        for g in src.groups.all():
            g.quote, g.order, g.src_quote_id = target, g.order + g_base, g.src_quote_id or src.pk
            g.save(update_fields=['quote', 'order', 'src_quote'])
        for ln in src.lines.all():
            ln.quote, ln.order, ln.src_quote_id = target, ln.order + l_base, ln.src_quote_id or src.pk
            ln.save(update_fields=['quote', 'order', 'src_quote'])
        src.merged_into, src.adopted = target, False
        src.save(update_fields=['merged_into', 'adopted'])
    if adopted and not target.adopted:   # 합친 쪽 중 하나라도 채택이었으면 대표가 채택을 이어받음
        target.adopted = True
        target.save()
    return target


@transaction.atomic
def unmerge_quote(part):
    """합쳐진 견적 하나를 원래대로 (줄·묶음을 되돌리고, 서로 다른 견적을 가리키는 교체 부품 대상은 비움)"""
    part = Quote.objects.select_for_update().get(pk=part.pk)
    target = part.merged_into
    if not target:
        raise ValidationError('합쳐진 견적이 아닙니다.')
    QuoteGroup.objects.filter(quote=target, src_quote=part).update(quote=part, src_quote=None)
    QuoteLine.objects.filter(quote=target, src_quote=part).update(quote=part, src_quote=None)
    mine = set(part.groups.values_list('id', flat=True))
    QuoteLine.objects.filter(quote=part, target_group__isnull=False).exclude(target_group_id__in=mine) \
        .update(target_group=None)
    QuoteLine.objects.filter(quote=target, target_group_id__in=mine).update(target_group=None)
    part.merged_into = None
    part.save(update_fields=['merged_into'])
    return target


# ---------------------------------------------------------------------------
# VAT·사양 차이 설명 (2026-12-22 강재규)
#   견적 줄은 공급가(VAT 별도)인데 업체가 '합계 금액' 칸에 VAT 포함 금액을 적는 일이 있어 '합계와 다름'으로 잘못 경고했다.
#   읽은 합의 1.1배와 맞으면 VAT 포함으로 보고 공급가로 바꿔 비교한다.
# ---------------------------------------------------------------------------
VAT = 1.1
VAT_TOL = 10   # 원. 부가세를 원·십원 단위에서 끊는 차이


def vat_kind(stated, read):
    """견적서에 적힌 합계의 종류: 'excl' VAT 별도 / 'incl' VAT 포함 / '' 어느 쪽과도 안 맞음 / None 견줄 값 없음"""
    if stated is None or read is None:
        return None
    if abs(stated - read) < 1:
        return 'excl'
    return 'incl' if abs(stated - read * VAT) <= VAT_TOL else ''


def stated_supply(quote):
    """견적서 합계를 공급가(VAT 별도)로 (합친 견적이면 원본마다 바꿔 더함)"""
    return _sum_or_none(p.read_total if vat_kind(p.total_supply, p.read_total) == 'incl' else p.total_supply
                        for p in quote_parts(quote))


def _total_warnings(quote):
    parts = quote_parts(quote)
    out = []
    for p in parts:
        if vat_kind(p.total_supply, p.read_total) == '':
            d = p.total_supply - p.read_total
            out.append(f"{p.sheet + ': ' if len(parts) > 1 and p.sheet else ''}견적서 합계와 다름 — 견적서 {p.total_supply:,.0f} / 읽은 줄 합 "
                       f"{p.read_total:,.0f} (차이 {d:+,.0f}, VAT 차이 아님). 빠지거나 두 번 읽은 줄이 있는지 '줄 보기'에서 확인해 주세요")
    return out


def _tb(size_key):
    n = float(size_key.replace('GB', ''))
    return f'{n / 1000:g}TB' if n >= 1000 else f'{n:g}GB'


def spec_diff(field, want, got):
    """요청 사양과 견적 사양의 다른 점을 부품별 문장으로 (예: '3.84TB 종류 다름: 요청 SSD × 4 / 견적 NVMe × 4')"""
    def read(text_):
        out = {}
        for part in [p for p in str(text_ or '').split(',') if p.strip()]:
            name, qty = _split_qty(part)
            k = _PARSERS[field](name) or name.upper()
            old = out.get(k)
            out[k] = (old[0] if old else name, (old[1] if old else 0) + qty)
        return out
    w, g = read(want), read(got)
    out = []
    for k in [k for k in w if k in g]:
        (name, a), (_, b) = w.pop(k), g.pop(k)
        if a != b:
            out.append(f'{name} 수량 다름: 요청 {a:g}개 / 견적 {b:g}개')
    if field == '디스크':   # 용량이 같고 종류(SSD·NVMe·HDD)만 다른 것
        kind = lambda k: {'NVME': 'NVMe'}.get(k.partition(' ')[2], k.partition(' ')[2]) or '종류 표시 없음'  # noqa: E731
        for k in list(w):
            m = next((x for x in g if x.split(' ')[0] == k.split(' ')[0] and 'GB' in k.split(' ')[0]), None)
            if m:
                a, b = w.pop(k)[1], g.pop(m)[1]
                out.append(f"{_tb(k.split(' ')[0])} 디스크 종류 다름: 요청 {kind(k)} × {a:g} / 견적 {kind(m)} × {b:g}")
    if len(w) == 1 and len(g) == 1:
        (a, qa), (b, qb) = next(iter(w.values())), next(iter(g.values()))
        w, g = {}, {}
        out.append(f'부품 다름: 요청 {a} × {qa:g} / 견적 {b} × {qb:g}')
    out += [f'견적에 없음: 요청 {n} × {q:g}' for n, q in w.values()]
    out += [f'요청에 없음: 견적 {n} × {q:g}' for n, q in g.values()]
    return out


# ---------------------------------------------------------------------------
# 금액 계산
# ---------------------------------------------------------------------------
def _num(v):
    return spec.num(v) or 0


def _line_cat(o):
    """구매 사양 줄 → 비교 표 항목들"""
    if o['block'] == 'server':
        cats = list(SERVER_CATS)
        if not (o.get('data') or {}).get('gpus'):
            cats.remove('gpu')
        return cats
    if o['block'] == 'storage':
        return list(STORAGE_CATS)
    if o['block'] == 'license':
        model = str(o.get('model') or '').upper()
        if 'ORACLE' in model:
            return ['oracle']
        if 'WINDOWS' in model or 'REDHAT' in model.replace(' ', '') or 'RHEL' in model:
            return ['os']
    return ['item']


def _disk_key(p):
    return _disk(f"{p.get('size') or ''}{p.get('unit') or 'GB'} {p.get('type') or ''}")


def _server_amounts(quote, lines, item):
    """서버 묶음 → {구매 사양 줄 id: {분류: 대당 금액, 'disks': [대당 금액…], 'spec': {항목: 견적 사양}}}"""
    out = {}
    by_group = {}
    for ln in lines:
        gid = ln.target_group_id if ln.target_group_id else (ln.group_id if ln.group and ln.group.kind == 'server' else None)
        if gid and _priced(ln) and ln.category not in ('os', 'oracle'):
            by_group.setdefault(gid, []).append(ln)
    for g in quote.groups.filter(kind='server').prefetch_related('spec_items'):
        gq = g.qty or 1
        unit = {c: 0.0 for c in SERVER_CATS}
        disk_lines, parts = [], []
        for ln in by_group.get(g.id, []):
            own = ln.group_id == g.id
            div = 1 if (own and ln.per_unit) else gq
            amt = ln.amount_supply / div
            cat = ln.category if ln.category in SERVER_CATS else 'mainboard'
            unit[cat] += amt
            if cat == 'disk':
                disk_lines.append((ln, amt))
            if own and cat in ('cpu', 'memory', 'disk', 'gpu'):
                parts.append({'name': ln.desc, 'qty': (ln.qty or 0) / (1 if ln.per_unit else gq), 'cat': cat, 'row': ln.row,
                              'part_no': ln.part_no, 'amount': round(amt, 2)})
        for o in g.spec_items.all():
            disks = spec.server_parts(o.data or {})['disks']
            split = [0.0] * max(1, len(disks))
            keys = [_disk_key(p) for p in disks]
            for ln, amt in disk_lines:
                k = _disk(ln.desc)   # 저장된 part_key 대신 지금 분류 기준으로 (M.2·SSD 구분, 2026-12-22)
                split[keys.index(k) if k in keys else 0] += amt
            out[o.id] = {**unit, 'disks': split, 'spec': specs_from_parts(parts), 'parts': parts, 'group': g}
    return out


UNMAPPED_WARN = '구매 사양과 짝짓지 못한 견적 줄'


def _quote_calc(quote, snap, live):
    """견적서 하나의 금액 {구매 사양 줄 id: {분류: 금액(줄 전체), 'disks', 'sto_disks', source, check}} + 경고·매핑 안 된 줄"""
    lines = list(quote.lines.select_related('group').all())
    srv = _server_amounts(quote, lines, None)
    res, warnings = {}, []
    by_item = {}
    for ln in lines:
        if _priced(ln) and ln.spec_item_id and not ln.target_group_id \
                and not (ln.group and ln.group.kind == 'server' and ln.category not in ('os', 'oracle')):
            by_item.setdefault(ln.spec_item_id, []).append(ln)
    direct = {d.key: d for d in DirectPrice.objects.all()}
    for s in snap:
        sid = s['id']
        o = live.get(sid)
        if s.get('origin') == 'existing':
            continue
        r = {'source': None, 'check': []}
        if o is None:
            r['check'].append('구매 사양 줄이 지워짐')
            res[sid] = r
            continue
        qty = _num(o.qty) or 1
        if o.block == 'server':
            a = srv.get(sid)
            if a:
                for c in SERVER_CATS:
                    r[c] = round(a[c] * qty, 2)
                r['disks'] = [round(x * qty, 2) for x in a['disks']]
                r['source'] = 'quote'
                want = spec_fields('server', o.data or {})
                for field, label in (('CPU', 'cpu'), ('메모리', 'memory'), ('디스크', 'disk'), ('GPU', 'gpu')):
                    if field in want or field in a['spec']:
                        if same_by_key(field, want.get(field, ''), a['spec'].get(field, '')) == 'changed':
                            r.setdefault('checks', {}).setdefault(label, []).append(
                                f"{field}: 요청 {want.get(field, '-')} / 견적 {a['spec'].get(field, '-')}")
                            r.setdefault('diffs', {})[label] = {
                                'want': want.get(field, ''), 'got': a['spec'].get(field, ''),
                                'items': spec_diff(field, want.get(field, ''), a['spec'].get(field, '')),
                                'lines': [{k: p[k] for k in ('row', 'part_no', 'name', 'qty', 'amount')}
                                          for p in a['parts'] if p['cat'] == label]}
            else:
                r['check'].append('견적 없음')
        elif o.block == 'storage':
            ls = by_item.get(sid, [])
            if ls:
                for c in STORAGE_CATS:
                    r[c] = sum(ln.amount_supply for ln in ls if ln.category == c or (c == 'controller' and ln.category == 'item'))
                if r['controller'] and not r['disk'] and not r['service']:
                    r['check'].append(LUMP_WARN)
                    if LUMP_WARN not in warnings:
                        warnings.append(LUMP_WARN)
                doubt = _storage_doubt(o, ls)
                if doubt:
                    r['check'].append(doubt)
                    warnings.append(doubt)
                n = max(1, len((o.data or {}).get('disks') or []))
                r['sto_disks'] = [r['disk']] + [0] * (n - 1)
                r['source'] = 'quote'
            else:
                r['check'].append('견적 없음')
        else:
            ls = by_item.get(sid, [])
            cat = _line_cat(item_dict(o))[0]
            key = _license_key(o) if o.block == 'license' else ''
            if ls:
                r[cat] = sum(ln.amount_supply for ln in ls)
                r['source'] = 'quote'
                if _etc_kind(o) == 'RACK':
                    if len(ls) > 1:
                        r['includes'] = [{'row': ln.row, 'name': ln.desc, 'qty': ln.qty, 'amount': ln.amount_supply} for ln in ls]
                    want = (_num((o.data or {}).get('pdu_qty')) or 0) * qty
                    got = sum(ln.qty or 0 for ln in ls if re.search(r'\bPDU\b', ln.desc, re.I) and is_rack_power(ln.desc))
                    if want and got and want != got:
                        r['check'].append(f'PDU 수량: 요청 {want:g}개 / 견적 {got:g}개')
                if key == 'win_vl' and any(is_oem({'desc': ln.desc}) for ln in ls):
                    r['check'].append(VL_WARN)
            elif o.block == 'license' and key in DIRECT_KEYS:
                d = direct.get(key)
                if d and d.unit_price is not None:
                    r[cat] = round(d.unit_price * qty, 2)
                    r['source'] = 'direct'
                else:
                    r[cat] = None
                    r['check'].append(NO_DIRECT)
                if key == 'win_dsp':
                    r['check'].append(DSP_WARN)
            else:
                r['check'].append('견적 없음')
        res[sid] = r
    # 경고: 합계, 묶음 수량, 매핑 안 된 줄
    warnings += _total_warnings(quote)
    snap_ids = {s['id'] for s in snap}
    late = [ln for sid, ls in by_item.items() if sid not in snap_ids for ln in ls]
    if late:
        warnings.append(f'회차를 만든 뒤 추가한 구매 사양과 짝지은 줄 {len(late)}개 (합 {sum(_line_total(ln) for ln in late):,.0f}, VAT 별도)'
                        ' — 이 회차 표와 PPT 비용 표에 들어가지 않습니다. 새 회차를 만들어 다시 올려 주세요')
    for g in quote.groups.filter(kind='server').prefetch_related('spec_items'):
        n = g.spec_items.count()
        if n != int(g.qty or 1):
            warnings.append(f'{g.label or g.desc[:20]}: 견적은 {g.qty:g}대인데 구매 사양 서버는 {n}대가 짝지어짐')
        doubt = _pair_doubt(g, [o for o in live.values() if o.block == 'server' and _purchasable(o)])
        if doubt:
            warnings.append(doubt)
    mapped_groups = {g.id for g in quote.groups.filter(kind='server') if g.spec_items.exists()}
    unmapped = []
    for ln in lines:
        if not _priced(ln):
            continue
        in_server = ln.group and ln.group.kind == 'server' and ln.category not in ('os', 'oracle')
        if ln.target_group_id:
            ok = ln.target_group_id in mapped_groups
        elif in_server:
            ok = ln.group_id in mapped_groups
        else:
            ok = bool(ln.spec_item_id)
        if not ok:
            unmapped.append(ln)
    if unmapped:
        warnings.append(f'{UNMAPPED_WARN} {len(unmapped)}개 (합 {sum(_line_total(ln) for ln in unmapped):,.0f}, VAT 별도)'
                        ' — PPT 비용 표에 들어가지 않습니다')
    return res, warnings, unmapped


def _line_total(ln):
    if ln.per_unit and ln.group:
        return ln.amount_supply * (ln.group.qty or 1)
    return ln.amount_supply


def _line_qty(ln):
    return (ln.qty or 0) * ((ln.group.qty or 1) if ln.per_unit and ln.group else 1)


def _unmapped_dict(ln, names):
    """짝짓지 못한 견적 줄: 무엇이 왜 빠졌는지 (2026-12-22)"""
    g = ln.group
    if ln.target_group_id or (g and g.kind == 'server' and ln.category not in ('os', 'oracle')):
        t = ln.target_group if ln.target_group_id else g
        why = f"서버 묶음 '{t.label or t.desc[:30]}'이 구매 사양 서버와 짝이 없음"
    elif ln.category in ('memory', 'disk'):
        why = '서버 묶음 밖 부품이라 어느 서버에 넣을지 정해야 함'
    elif ln.category in ('os', 'oracle'):
        why = '구매 사양 License에 같은 제품이 없음'
    elif ln.category == 'controller':
        why = '구매 사양에 맞는 스토리지가 없음'
    else:
        why = '구매 사양에서 같은 모델·품목을 찾지 못함'
    return {'id': ln.id, 'row': ln.row, 'part_no': ln.part_no, 'desc': ln.desc, 'qty': ln.qty, 'amount': round(_line_total(ln), 2),
            'can_add': ln.category == 'controller',
            'category': ln.get_category_display(), 'group': (g.label or g.desc[:40]) if g else '',
            'sheet': names.get(ln.src_quote_id or ln.quote_id, ''), 'reason': why}


def _snap_changed(rnd, live):
    now = {o.id: item_dict(o) for o in live.values()}
    for s in rnd.spec_snapshot:
        cur = now.get(s['id'])
        if cur is None or any(cur.get(k) != s.get(k) for k in SNAP_KEYS):
            return True
    return len(set(rnd.case.spec_items.values_list('id', flat=True)) - {s['id'] for s in rnd.spec_snapshot}) > 0


def _cat_amount(r, cat):
    if cat not in r:
        return None
    return r[cat]


def round_summary(rnd):
    live = _live_items(rnd)
    snap = rnd.spec_snapshot
    quotes = list(visible_quotes(rnd).order_by('id'))
    calc = {q.id: _quote_calc(q, snap, live) for q in quotes}
    rows = []
    for s in snap:
        if s.get('origin') == 'existing':
            continue
        o = live.get(s['id'])
        base = item_dict(o) if o else s
        for cat in _line_cat(base):
            row = {'spec_item': s['id'] if o else None, 'name': s.get('name') or s.get('model') or '',
                   'block': s['block'], 'model': s.get('model') or '', 'qty': s.get('qty'), 'category': cat,
                   'amounts': {}, 'source': {}, 'check': {}, 'diffs': {}, 'includes': {}}
            for q in quotes:
                r = calc[q.id][0].get(s['id'], {})
                row['amounts'][q.id] = _cat_amount(r, cat)
                row['source'][q.id] = r.get('source') if row['amounts'][q.id] is not None else None
                checks = list(r.get('checks', {}).get(cat, []))
                if cat in ('mainboard', 'controller', 'item', 'os', 'oracle'):
                    checks = list(r.get('check', [])) + checks
                row['check'][q.id] = checks
                if r.get('includes'):
                    row['includes'][q.id] = r['includes']
                if cat in r.get('diffs', {}):
                    row['diffs'][q.id] = r['diffs'][cat]
            rows.append(row)
    unmapped_row = {'spec_item': None, 'name': '구매 사양에 없는 견적 줄', 'block': '', 'model': '', 'qty': None,
                    'category': 'unmapped', 'amounts': {}, 'source': {}, 'check': {}}
    for q in quotes:
        um = calc[q.id][2]
        unmapped_row['amounts'][q.id] = round(sum(_line_total(ln) for ln in um), 2) if um else None
        unmapped_row['check'][q.id] = []
    if any(v for v in unmapped_row['amounts'].values()):
        if rnd.case.is_parts:   # 사양과 짝지을 일이 없음: 견적 줄을 그대로 보이고 '짝 없음' 경고를 뺌
            rows += _parts_rows(quotes, calc)
            calc = {k: (r, [w for w in warns if not w.startswith(UNMAPPED_WARN)], []) for k, (r, warns, _) in calc.items()}
        else:
            rows.append(unmapped_row)
    out_quotes = []
    for q in quotes:
        total = sum((r['amounts'][q.id] or 0) for r in rows)
        stated, read = merged_totals(q)
        parts = quote_parts(q)
        kinds = {vat_kind(p.total_supply, p.read_total) for p in parts} - {None}
        out_quotes.append({
            'id': q.id, 'vendor': q.vendor, 'maker': q.maker, 'sheet': q.sheet, 'file_name': q.file_name,
            'quote_no': q.quote_no, 'quote_date': q.quote_date.isoformat() if q.quote_date else '',
            'adopted': q.adopted, 'conditions': q.conditions, 'stated_total': stated,
            'read_total': read, 'total': round(total, 2), 'warnings': calc[q.id][1],
            'disk_check': quote_parts_check(q),
            'stated_supply': stated_supply(q), 'stated_vat': kinds.pop() if len(kinds) == 1 else 'mixed' if kinds else None,
            'total_vat': round(total * VAT),
            'price_date': q.price_date.isoformat() if q.price_date else '', 'price_date_src': q.get_price_date_src_display(),
            'parts': [{'id': p.id, 'vendor': p.vendor, 'sheet': p.sheet, 'file_name': p.file_name,
                       'quote_no': p.quote_no, 'stated_total': p.total_supply, 'read_total': p.read_total,
                       'stated_vat': vat_kind(p.total_supply, p.read_total)}
                      for p in parts] if len(parts) > 1 else []})
    return {'round': round_dict(rnd), 'spec_changed': _snap_changed(rnd, live), 'quotes': out_quotes, 'rows': rows,
            'unmapped': {q.id: [ln.id for ln in calc[q.id][2]] for q in quotes},
            'unmapped_lines': {q.id: [_unmapped_dict(ln, {p.id: p.sheet or p.file_name for p in quote_parts(q)}) for ln in calc[q.id][2]]
                               for q in quotes}}


def _stage_label(rnd, case):
    return '견적요청' if case.is_parts else rnd.get_stage_display()


def round_dict(rnd):
    return {'id': rnd.id, 'case': rnd.case_id, 'no': rnd.no, 'stage': rnd.stage, 'stage_label': _stage_label(rnd, rnd.case),
            'note': rnd.note, 'requested_on': rnd.requested_on.isoformat() if rnd.requested_on else '',
            'created_at': rnd.created_at.isoformat(), 'adopted': rnd.quotes.filter(adopted=True).exists(),
            'quote_count': visible_quotes(rnd).count(),
            'added': [{'name': s.get('name') or s.get('model') or '', 'model': s.get('model') or '', **s['added']}
                      for s in rnd.spec_snapshot if s.get('added')]}


def adopted_quote(case):
    """채택 견적이 있는 가장 최근 회차의 채택 견적 (없으면 None)"""
    return Quote.objects.filter(round__case=case, adopted=True, merged_into__isnull=True).order_by('-round__no').first()


def cost_prices(case):
    """PPT 비용 표용 {구매 사양 줄 id: {'svr','cpu','ram','disks','gpu','war','sto','sto_disks','etc','sw'}} (원, 줄 전체 금액)"""
    q = adopted_quote(case)
    if not q:
        return {}
    rnd = q.round
    live = _live_items(rnd)
    res = _quote_calc(q, rnd.spec_snapshot, live)[0]
    out = {}
    for sid, r in res.items():
        o = live.get(sid)
        if not o or r.get('source') is None and not any(r.get(c) for c in ('os', 'oracle', 'item')):
            continue
        if o.block == 'server':
            p = {'svr': r['mainboard'], 'cpu': r['cpu'], 'ram': r['memory'], 'disks': r['disks'], 'gpu': r['gpu'],
                 'war': r['service']}
        elif o.block == 'storage':
            p = {'sto': r['controller'], 'sto_disks': r['sto_disks'], 'war': r['service']}
        elif o.block == 'license':
            v = next((r.get(c) for c in ('os', 'oracle', 'item') if r.get(c) is not None), None)
            if v is None:
                continue
            p = {'sw': v}
        else:
            p = {'etc': r.get('item')}
        out[sid] = p
    return out


# ---------------------------------------------------------------------------
# 심의 화면에 보여 줄 견적 상태 (2026-12-22 강재규)
# ---------------------------------------------------------------------------
def adopted_total(q):
    """채택 견적 비교 합계 (round_summary의 total과 같은 값)"""
    s = round_summary(q.round)
    return next(x['total'] for x in s['quotes'] if x['id'] == q.id)


def _pick(case):
    """미리 읽어 둔(prefetch) 회차·견적서에서 (마지막 회차, 그 회차의 견적서, 채택 견적)"""
    rounds = sorted(case.quote_rounds.all(), key=lambda r: -r.no)
    shown = {r.id: [q for q in r.quotes.all() if not q.merged_into_id] for r in rounds}
    adopted = next((q for r in rounds for q in shown[r.id] if q.adopted), None)
    return (rounds[0] if rounds else None), (shown[rounds[0].id] if rounds else []), adopted


def quote_brief(case):
    """목록용: 회차, 받은 견적서(업체), 채택 업체·금액. 견적이 없으면 round=None"""
    rnd, quotes, adopted = _pick(case)
    return {'round': {'no': rnd.no, 'stage_label': _stage_label(rnd, case), 'id': rnd.id} if rnd else None,
            'quotes': [q.vendor for q in quotes],
            'adopted': {'vendor': adopted.vendor, 'total': adopted_total(adopted), 'round': adopted.round.no} if adopted else None}


def unmapped_brief(case):
    """채택 견적에서 짝이 없어 PPT 비용 표에 들어가지 않는 줄 [{desc, amount, reason…}]"""
    q = adopted_quote(case)
    if not q or case.is_parts:
        return []
    rnd = q.round
    return [_unmapped_dict(ln, {}) for ln in _quote_calc(q, rnd.spec_snapshot, _live_items(rnd))[2]]


def missing_prices(case):
    """채택 견적이 있는데 단가가 비는 구매 사양 줄 [{id, name, model, qty, reason}]
    (견적을 받은 뒤 심의에서 줄을 더했거나, 견적서에 없거나, 직접 구매 단가가 없는 줄). 채택 견적이 없으면 빈 목록"""
    q = adopted_quote(case)
    if not q or case.is_parts:
        return []
    prices = cost_prices(case)
    snap = {s['id'] for s in q.round.spec_snapshot}
    items = [o for o in case.spec_items.order_by('order', 'id') if _purchasable(o)]
    new_server = any(o.block == 'server' for o in items)
    out = []
    for o in items:
        if o.block == 'license' and (spec.is_own_sw({'kind': o.kind, 'maker': o.maker}) or (o.origin == 'auto' and not new_server)):
            continue   # 자사 SW는 업체 견적 대상이 아님 / 새 서버가 없으면 자동 라이선스는 사지 않음
        p = prices.get(o.id)
        if p and any(v if not isinstance(v, list) else any(v) for v in p.values()):
            continue
        if o.id not in snap:
            reason = '견적 회차 뒤에 추가한 줄'
        elif o.block == 'license' and _license_key(o) in DIRECT_KEYS:
            reason = NO_DIRECT
        else:
            reason = '채택 견적에 없음'
        out.append({'id': o.id, 'name': o.name or o.kind or '', 'model': o.model, 'qty': spec.clean_num(o.qty), 'reason': reason})
    return out


PRICE_ONLY = '단가용'   # 심의건 없이 올린 견적서의 심의건 칸


def price_rows(part_key='', vendor='', date_from=None, date_to=None):
    """부품별 단가 목록 (가격 추이용, 규칙은 나중에)"""
    qs = QuoteLine.objects.filter(head=False).exclude(category__in=('', 'note')).exclude(part_key='') \
        .select_related('quote__round__case', 'src_quote')
    if part_key:
        qs = qs.filter(part_key__icontains=part_key)
    if vendor:
        qs = qs.filter(quote__vendor__icontains=vendor)
    if date_from:
        qs = qs.filter(quote__quote_date__gte=date_from)
    if date_to:
        qs = qs.filter(quote__quote_date__lte=date_to)
    out = []
    for ln in qs.order_by('part_key', 'quote__quote_date', 'id'):
        q = ln.quote
        o = ln.src_quote or q   # 합친 견적이면 줄이 원래 있던 견적서의 날짜·번호
        out.append({'price_date': o.price_date.isoformat() if o.price_date else '', 'quote_date': o.quote_date.isoformat() if o.quote_date else '', 'vendor': o.vendor, 'maker': o.maker,
                    'quote_no': o.quote_no, 'case': q.round.case.title if q.round else PRICE_ONLY, 'round': q.round.no if q.round else None,
                    'category': ln.get_category_display(), 'part_key': ln.part_key, 'part_no': ln.part_no,
                    'desc': ln.desc, 'qty': ln.qty, 'unit_part_price': ln.unit_part_price, 'adopted': q.adopted})
    return out


def part_prices(q='', category=''):
    """파츠별 최신 단가 (2026-12-22 강재규). 올린 모든 견적서의 부품 줄을 부품 열쇠로 묶어 단가 기준일(price_date)이
    가장 늦은 것을 최신으로 본다. 같은 날 값이 여럿이면 낮은 단가, 전체 목록은 history.
    증감(prev·diff)은 같은 공급사의 바로 앞 기준일 단가와 비교 (제조사가 다르면 값이 다르므로 섞지 않음)"""
    rows = _priced_lines().select_related('quote__round__case', 'src_quote')
    parts = {}
    for ln in rows:
        o = ln.src_quote or ln.quote
        rnd = ln.quote.round   # 단가용 견적서는 없음
        part = parts.setdefault((ln.category, ln.part_key), {})
        key = (o.price_date, o.vendor, ln.unit_part_price)   # 같은 견적을 회차마다 다시 올린 것은 한 번만
        h = {'date': o.price_date.isoformat() if o.price_date else '', 'date_src': o.get_price_date_src_display(),
             'quote_date': o.quote_date.isoformat() if o.quote_date else '', 'vendor': o.vendor, 'maker': o.maker,
             'price': ln.unit_part_price, 'desc': ln.desc, 'part_no': ln.part_no, 'qty': ln.qty, 'quote': o.id,
             'quote_no': o.quote_no, 'file_name': o.file_name, 'sheet': o.sheet, 'case': rnd.case.title if rnd else PRICE_ONLY,
             'case_id': rnd.case_id if rnd else None, 'round': rnd.no if rnd else None, 'adopted': ln.quote.adopted, 'category': ln.get_category_display()}
        rank = lambda x: (x['adopted'], bool(x['case_id']), x['quote'])   # noqa: E731
        if key not in part or rank(h) > rank(part[key]):
            part[key] = h
    words = [w for w in str(q or '').upper().split() if w]
    out = []
    for (cat, pkey), found in parts.items():
        if category and cat != category:
            continue
        hist = sorted(found.values(), key=lambda h: h['price'])
        hist.sort(key=lambda h: h['date'], reverse=True)
        blob = ' '.join([pkey] + [f"{h['desc']} {h['part_no']} {h['vendor']} {h['maker']}" for h in hist]).upper()
        if not all(w in blob for w in words):
            continue
        top = hist[0]
        prev = next((h for h in hist if h['vendor'] == top['vendor'] and h['date'] < top['date']), None)
        vendors = {}
        for h in hist:
            vendors.setdefault(h['vendor'], h)
        out.append({'key': f'{cat}|{pkey}', 'part_key': pkey, 'category': cat, 'category_label': top['category'],
                    'latest': top, 'prev': {'date': prev['date'], 'price': prev['price']} if prev else None,
                    'diff': round(top['price'] - prev['price'], 2) if prev else None,
                    'vendors': [{'vendor': v, 'price': h['price'], 'date': h['date']} for v, h in vendors.items()],
                    'history': hist})
    order = [c for c, _ in QuoteLine.CATEGORY_CHOICES]
    out.sort(key=lambda p: ((order.index('cpu') if p['category'] == 'cpu' else 99 if p['category'] == 'mainboard'
                             else order.index(p['category'])), p['latest']['desc'].upper()))
    return out


def set_price_date(quote, value):
    """단가 기준일 직접 고치기. 비우면 파일 이름·파일 날짜로 다시 정함"""
    from datetime import date
    if value:
        try:
            v = date.fromisoformat(str(value))
        except ValueError:
            raise ValidationError('날짜 형식이 올바르지 않습니다. (예: 2026-08-07)')
        quote.price_date, quote.price_date_src = v, 'manual'
    else:
        quote.price_date, quote.price_date_src = stored_price_date(quote)
    quote.save(update_fields=['price_date', 'price_date_src'])
    return quote


def stored_price_date(quote):
    """이미 올린 견적서의 기준일 (저장해 둔 원본 파일에서)"""
    up = timezone.localdate(quote.uploaded_at)
    try:
        with quote.file.open('rb') as f:
            return price_date(quote.file_name, f, quote.quote_date, up)
    except Exception:   # 원본 파일이 없거나 열 수 없음
        return price_date(quote.file_name, None, quote.quote_date, up)


# ---------------------------------------------------------------------------
# H/W SPEC 산정 › 견적서 메뉴 (2026-12-11)
# ---------------------------------------------------------------------------
NO_SPEC = '요청 사양(구매 사양)을 먼저 입력해 주세요.'


def need_spec(case):
    """심의건은 구매 사양이 있어야 견적 회차를 만든다. 유지보수 파츠 건은 사양 없이 바로 (2026-12-22)"""
    if not case.is_parts and not case.spec_items.exists():
        raise ValidationError(NO_SPEC)


# 유지보수 파츠 건 (2026-12-22): 심의·구매 사양 없이 견적서만 올려 비교·채택한다
def parts_state(case):
    """유지보수 파츠 건의 진행 상태 (심의 상태 대신): 완료 버튼을 누르기 전까지는 견적서·채택 여부로 정해짐"""
    if case.status == 'DONE':
        return {'key': 'DONE', 'label': '완료'}
    _, quotes, adopted = _pick(case)
    if adopted:
        return {'key': 'ADOPTED', 'label': '견적 채택'}
    return {'key': 'QUOTED', 'label': '견적 받음'} if quotes else {'key': 'WAIT', 'label': '견적 대기'}


def incident_brief(inc):
    return {'id': inc.id, 'title': inc.title, 'kind_label': inc.get_kind_display(), 'status_label': inc.get_status_display(),
            'asset': (inc.field_asset.hostname if inc.field_asset_id else '') or inc.asset_name,
            'occurred_on': inc.occurred_on.isoformat()} if inc else None


def pick_incident(value):
    from incidents.models import Incident
    if value in (None, ''):
        return None
    try:
        return Incident.objects.get(id=int(value))
    except (Incident.DoesNotExist, TypeError, ValueError):
        raise ValidationError('장애·유지보수 건을 찾을 수 없습니다.')


def set_parts(case, data):
    """유지보수 파츠 건의 연결한 장애 건·완료 여부 {incident?, done?}. 건 구분은 등록할 때만 정한다"""
    if not case.is_parts:
        raise ValidationError('유지보수 파츠 건이 아닙니다.')
    if 'incident' in data:
        case.incident = pick_incident(data['incident'])
    if 'done' in data:
        case.status = 'DONE' if data['done'] else 'DRAFT'
    case.save()
    return case


def _parts_rows(quotes, calc):
    """유지보수 파츠 건의 비교 표: 구매 사양 대신 견적 줄이 그대로 한 줄. 업체가 달라도 같은 부품(part_key)이면 한 줄로 묶음"""
    rows = {}
    for q in quotes:
        for ln in calc[q.id][2]:
            row = rows.setdefault((ln.category, ln.part_key or ln.desc), {
                'spec_item': None, 'name': ln.desc or ln.part_no or ln.label, 'block': 'parts', 'model': ln.part_no, 'qty': None,
                'category': ln.category, 'amounts': {}, 'source': {}, 'check': {}, 'diffs': {}, 'qtys': {}})
            row['amounts'][q.id] = round((row['amounts'].get(q.id) or 0) + _line_total(ln), 2)
            row['source'][q.id] = 'quote'
            row['qtys'][q.id] = (row['qtys'].get(q.id) or 0) + _line_qty(ln)
    for row in rows.values():
        qtys = row.pop('qtys')
        if len(set(qtys.values())) == 1:
            row['qty'] = spec.clean_num(next(iter(qtys.values())))
        for q in quotes:
            row['amounts'].setdefault(q.id, None)
            row['source'].setdefault(q.id, None)
            row['check'][q.id] = [f"수량 {spec.clean_num(qtys[q.id])}"] if q.id in qtys and len(set(qtys.values())) > 1 else []
    return list(rows.values())


def ensure_round(case, user=None):
    """IMPORT 때 쓸 회차: 없으면 지금 사양으로 1차(SPEC 산정)를 만들고, 있으면 마지막 회차"""
    need_spec(case)
    return case.quote_rounds.order_by('-no').first() or create_round(case, user)


def pjts_of(data):
    """요청의 PJT 코드 목록 (없으면 None = 바꾸지 않음). multipart로 오면 JSON 글자 (ADB 심의, 2026-12-15)"""
    if 'pjts' not in data:
        return None
    rows = data.get('pjts')
    if isinstance(rows, str):
        try:
            rows = json.loads(rows or '[]')
        except ValueError:
            raise ValidationError('PJT 코드 형식이 잘못되었습니다.')
    if not isinstance(rows, list):
        raise ValidationError('PJT 코드 형식이 잘못되었습니다.')
    return rows


def set_pjts(case, codes, rows=None):
    """PJT 코드 목록 저장 (monday PJT 표. 심의건은 끝 01 코드만, 유지보수 파츠 건은 51 등 모든 코드. 대소문자 무시 중복 제거, 순서 유지)
    rows: resolve_pjts로 미리 확인해 둔 목록 (파일을 저장하기 전에 코드부터 검사할 때)"""
    from .models import ReviewCasePjt
    if rows is None:
        rows = resolve_pjts(codes, any_suffix=case.is_parts)
    with transaction.atomic():
        case.pjts.all().delete()
        for i, p in enumerate(rows):
            ReviewCasePjt.objects.create(case=case, order=i, code=p.code, pjt=p)
    return [p.code for p in rows]


def pjt_line_code(case):
    """첫 PJT 코드의 사업장+라인 6자리 (H26-SECC3W-ADC25-51 → SECC3W). 없거나 형식이 다르면 ''"""
    return next((p.pjt.customer + p.pjt.line for p in case.pjts.select_related('pjt') if p.pjt and p.pjt.customer and p.pjt.line), '')


def apply_line(case, code=''):
    """라인을 코드로 정함 (2026-12-22 강재규): PJT 코드가 있으면 그 코드의 라인, 없으면 화면에서 고른 code.
    라인명(line)은 우리말 이름(core.CodeName), 이름이 없으면 라인 3자리. 둘 다 없으면 손대지 않는다"""
    from core.models import CodeName, PjtCode
    picked = pjt_line_code(case)
    if not picked and code:
        code = str(code).strip().upper()
        if not PjtCode.objects.filter(customer=code[:3], line=code[3:]).exclude(line='').exists():
            raise ValidationError('PJT 코드에 없는 라인입니다. 목록에서 골라 주세요.')
        picked = code
    if not picked:
        return False
    name = CodeName.objects.filter(code=picked).values_list('name', flat=True).first() or picked[3:]
    if (case.line_code, case.line) == (picked, name):
        return False
    case.line_code, case.line = picked, name
    case.save()
    return True


def resolve_pjts(codes, any_suffix=False):
    """PJT 코드 글자 목록 → monday PjtCode 목록 (없는 코드면 ValidationError). 저장은 하지 않음"""
    from core.models import PjtCode
    rows, seen = [], set()
    for raw in codes or []:
        code = str(raw or '').strip()
        if not code or code.upper() in seen:
            continue
        base = PjtCode.objects.filter(is_active=True) if any_suffix else PjtCode.main_codes()
        p = base.filter(code__iexact=code).first()
        if not p:
            raise ValidationError(f'monday PJT 코드 목록에 없는 코드입니다: {code}')
        seen.add(code.upper())
        rows.append(p)
    return rows


def _sheet_title(name, used):
    t = re.sub(r'[\[\]:*?/\\]', ' ', name).strip()[:31] or '줄'
    base, n = t, 2
    while t in used:
        suf = f' ({n})'
        t = base[:31 - len(suf)] + suf
        n += 1
    used.add(t)
    return t


def export_round(rnd):
    """정리된 견적 엑셀: '비교' 시트 + 견적서마다 '줄-<업체>' 시트"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    s = round_summary(rnd)
    quotes = s['quotes']
    same = {q['vendor'] for q in quotes if sum(1 for x in quotes if x['vendor'] == q['vendor']) > 1}
    name = lambda q: f"{q['vendor']} · {q['sheet']}" if q['vendor'] in same else (q['vendor'] or '공급사')  # noqa: E731
    labels = {'mainboard': 'Mainboard', 'cpu': 'CPU', 'memory': 'Memory', 'disk': 'Disk', 'gpu': 'GPU',
              'service': 'Service', 'controller': 'Controller', 'item': '품목', 'os': 'OS', 'oracle': 'Oracle',
              'unmapped': '구매 사양에 없는 견적 줄'}
    wb = Workbook()
    ws = wb.active
    ws.title = '비교'
    bold, head = Font(bold=True), PatternFill('solid', fgColor='EDE9FE')
    two = len(quotes) >= 2
    ws.append(['요청 장비', '모델', '수량', '항목'] + [name(q) for q in quotes] + (['차액 (둘째 − 첫째)'] if two else []))
    for c in ws[1]:
        c.font, c.fill = bold, head
    money = '#,##0'
    for r in s['rows']:
        vals = [r['amounts'].get(q['id']) for q in quotes]
        diff = (vals[1] - vals[0]) if two and vals[0] is not None and vals[1] is not None else None
        ws.append([r['name'], r['model'], r['qty'], labels.get(r['category'], r['category'])] + vals + ([diff] if two else []))
    ws.append(['합계 (공급가, VAT 별도)', None, None, None] + [q['total'] for q in quotes]
              + ([quotes[1]['total'] - quotes[0]['total']] if two else []))
    for c in ws[ws.max_row]:
        c.font = bold
    ws.append(['합계 (VAT 포함)', None, None, None] + [q['total_vat'] for q in quotes])
    for k, label in (('납기', '납기'), ('결제', '결제 조건'), ('유효기간', '유효기간'), ('보증', '무상보증')):
        ws.append([label, None, None, None] + [(q['conditions'] or {}).get(k, '') for q in quotes])
    ws.append(['견적서 합계 (견적서에 적힌 값)', None, None, None] + [q['stated_total'] for q in quotes])
    ws.append(['견적서 합계의 VAT', None, None, None] + [{'incl': 'VAT 포함', 'excl': 'VAT 별도', 'mixed': '시트마다 다름', '': '확인 필요'}
                                                  .get(q['stated_vat'], '-') for q in quotes])
    for row in ws.iter_rows(min_row=2, min_col=5):
        for c in row:
            if isinstance(c.value, (int, float)):
                c.number_format = money
    for col, w in zip('ABCD', (28, 22, 8, 14)):
        ws.column_dimensions[col].width = w
    for i in range(len(quotes) + (1 if two else 0)):
        ws.column_dimensions[ws.cell(1, 5 + i).column_letter].width = 22
    ws.freeze_panes = 'E2'
    used = {'비교'}
    items = {o.id: o for o in rnd.case.spec_items.all()}
    for q in visible_quotes(rnd).order_by('id'):
        sh = wb.create_sheet(_sheet_title(f'줄-{q.vendor or "공급사"}', used))
        sh.append(['행', '묶음', 'A열·P/N', '내역', '수량', '공급 금액', '대당', '분류', '짝 (구매 사양 줄 / 교체 대상)'])
        for c in sh[1]:
            c.font, c.fill = bold, head
        for ln in q.lines.select_related('group', 'target_group').order_by('order'):
            g = ln.group
            pair = ''
            if ln.target_group_id:
                pair = f'교체 대상: {ln.target_group.label}'
            elif g and g.kind == 'server' and ln.category not in ('os', 'oracle'):
                pair = '서버 묶음: ' + ', '.join(o.name or o.model for o in g.spec_items.all())
            elif ln.spec_item_id in items:
                o = items[ln.spec_item_id]
                pair = o.name or o.model
            sh.append([ln.row, (g.label or g.desc) if g and not ln.head else '', ln.label, ln.desc, ln.qty,
                       ln.amount_supply, '대당' if ln.per_unit else '', '묶음 머리' if ln.head else ln.get_category_display(),
                       pair])
            if ln.head:
                for c in sh[sh.max_row]:
                    c.font = bold
        for row in sh.iter_rows(min_row=2, min_col=6, max_col=6):
            for c in row:
                c.number_format = money
        for col, w in zip('ABCDEFGHI', (6, 20, 16, 60, 7, 14, 7, 12, 30)):
            sh.column_dimensions[col].width = w
        for row in sh.iter_rows(min_row=2, min_col=4, max_col=4):
            for c in row:
                c.alignment = Alignment(wrap_text=False)
    return wb
