"""견적서의 스토리지 줄을 구매 사양에 추가 (2026-12-29 강재규)

구매 사양에 스토리지가 없어 짝을 못 짓는 견적 줄에서, 값을 읽어 초안을 보여 주고(draft) 사용자가 확인한 값으로
구매 사양 줄을 만든 뒤 지금 회차의 사양 사본에도 넣고 짝짓는다(add). 새 회차를 만들어 다시 올리지 않아도 된다.
누가 언제 넣었는지는 회차 사본(added)과 관리 화면 로그·구매 사양 이력에 남는다.
"""
import re

from django.contrib.admin.models import ADDITION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from assets.services import ValidationError
from catalog.disk_types import classify
from catalog.models import MasterList
from receiving.services import same_model

from . import spec
from .models import QuoteLine, QuoteRound, SpecItem
from .services import clean_items, item_dict

_SIZE = re.compile(r'(\d+(?:\.\d+)?)\s*(TB|GB)\b', re.I)
_USABLE = re.compile(r'(?:USABLE|가용)\D{0,6}(\d+(?:\.\d+)?)\s*(TB|GB)\b', re.I)
_RAID = re.compile(r'\bR(?:AID)?\s*-?\d+\s*\(\s*(\d+)\s*(?:D\s*)?\+\s*(\d+)\s*P?\s*\)', re.I)
_SPARE = re.compile(r'(?:\bHS\b|HOT\s*SPARE)\s*[*x×:]?\s*(\d+)', re.I)


def same_storage(model, text):
    """스토리지 모델이 같은지. 'Unity XT 380' ↔ 'Dell Unity380'처럼 가운데 말이 달라도 계열 이름과 숫자가 같으면 같다"""
    if same_model(model, text):
        return True
    up, t = str(model or '').upper(), str(text or '').upper()
    words, nums = re.findall(r'[A-Z]{3,}', up), re.findall(r'\d{2,}', up)
    words = [w for w in words if w not in ('DELL', 'EMC', 'HPE', 'NETAPP', 'PURE', 'PURESTORAGE', 'HITACHI', 'IBM')]
    return bool(words and nums) and words[0] in t and all(n in re.findall(r'\d{2,}', t) for n in nums)


def model_text(text):
    """견적 글자에 모델 이름처럼 보이는 말(글자+숫자)이 있는지. '컨트롤러 본체' 같은 줄은 비교하지 않는다"""
    return bool(re.search(r'[A-Z]{2,}[ -]?\d{2,}', _SIZE.sub(' ', str(text or '')), re.I))


def _lists():
    get = {m.name: [str(v) for v in m.values or []] for m in MasterList.objects.filter(name__contains='스토리지')}
    return {mk: get.get(f'스토리지모델_{mk}', []) for mk in get.get('제조사_스토리지', [])}


def _check(line):
    if line.category != 'controller' or line.head:
        raise ValidationError('스토리지(Controller) 줄만 구매 사양에 추가할 수 있습니다.')
    if line.spec_item_id:
        raise ValidationError('이미 구매 사양과 짝지은 줄입니다.')
    if line.quote.merged_into_id:
        raise ValidationError('합쳐진 견적은 대표 견적에서 해 주세요.')


def _below(line):
    """스토리지 줄 바로 아래로 이어지는 설명·구성 줄. 업체 엑셀은 금액이 맞는 줄에서 묶음이 끝나 그 아래 설명 줄은 묶음 없이 저장된다"""
    out = []
    for ln in line.quote.lines.filter(src_quote=line.src_quote_id, order__gt=line.order).order_by('order'):
        same = line.group_id and ln.group_id == line.group_id
        if ln.head or not (same or (ln.group_id is None and not ln.amount_supply)) or (ln.desc or '').strip().startswith('**'):
            break
        out.append(ln)
    return out


def draft(line):
    """견적 줄 + 바로 아래 설명 줄 → 구매 사양 초안"""
    _check(line)
    lists = _lists()
    maker = next((m for m in lists if re.search(rf'(?<![A-Z]){re.escape(m.upper())}', line.desc.upper())), '')
    if not maker:
        maker = next((m for m, models in lists.items() if any(same_storage(x, line.desc) for x in models)), '')
    if not maker:
        hit = re.match(r'\s*(DELL|HPE|NETAPP|PURE|HITACHI|IBM)\b', line.desc, re.I)
        maker = hit.group(1).upper() if hit else ''
    model = next((x for x in lists.get(maker, []) if same_storage(x, line.desc)), '')
    if not model:
        model = re.sub(rf'^\s*{re.escape(maker)}(?:\s+EMC)?\s*', '', line.desc, flags=re.I).strip() if maker else line.desc.strip()
    disks, notes, checks = [], [], []
    for ln in _below(line):
        if ln.category == 'controller' and ln.amount_supply:
            continue
        text = (ln.desc or '').strip()
        if text:
            notes.append({'row': ln.row, 'text': text, 'qty': spec.clean_num(ln.qty)})
        size, dtype = _SIZE.search(text), classify(text)
        if not (size and dtype and ln.qty):
            continue
        dk = {'type': dtype, 'size': spec.clean_num(float(size.group(1))), 'unit': size.group(2).upper(), 'count': spec.clean_num(ln.qty)}
        usable = _USABLE.search(text)
        if usable:
            dk.update(usable_in=spec.clean_num(float(usable.group(1))), usable_unit=usable.group(2).upper())
        disks.append(dk)
        raid, spare = _RAID.search(text), _SPARE.search(text)
        if raid:
            grp, hs = int(raid.group(1)) + int(raid.group(2)), int(spare.group(1)) if spare else 0
            left = ln.qty - hs
            if left <= 0 or left % grp:
                checks.append(f"디스크 수량 확인: RAID {raid.group(1)}+{raid.group(2)}"
                              f"{f'에 Hot Spare {hs}개' if hs else ''}면 {grp + hs}개인데 견적은 {spec.clean_num(ln.qty)}개입니다")
    return {'line': line.id, 'desc': line.desc, 'amount': line.amount_supply, 'maker': maker, 'model': model[:100],
            'qty': spec.clean_num(line.qty) or 1, 'disks': disks, 'notes': notes, 'checks': checks, 'makers': lists,
            'projects': [{'id': p.id, 'name': p.name} for p in line.quote.round.case.projects.all()],
            'has_storage': [o.name or o.model for o in line.quote.round.case.spec_items.filter(block='storage')]}


@transaction.atomic
def add(line, values, user=None):
    """확인한 값으로 구매 사양 스토리지 줄을 만들고 지금 회차에 넣어 짝짓는다. → 만든 SpecItem"""
    _check(line)
    rnd = QuoteRound.objects.select_for_update().get(pk=line.quote.round_id)
    line = QuoteLine.objects.select_for_update().get(pk=line.pk)     # 두 번 누르면 두 번째는 '이미 짝지은 줄'
    _check(line)
    case = rnd.case
    v = {k: values.get(k) for k in ('name', 'usage', 'maker', 'model', 'qty', 'note', 'project')}
    it = clean_items([{**v, 'block': 'storage', 'origin': 'new', 'data': {'disks': values.get('disks') or [{}]}}])[0]
    if not it['model']:
        raise ValidationError('모델을 입력해 주세요.')
    if not it['qty'] or it['qty'] <= 0:
        raise ValidationError('수량은 1 이상이어야 합니다.')
    projects = list(case.projects.values_list('id', flat=True))
    project = (it['project'] if it['project'] in projects else projects[0]) if projects else None
    before = spec.BLOCKS[:spec.BLOCKS.index('storage') + 1]          # 화면 순서: 서버 → 스토리지 → ETC …
    last = case.spec_items.filter(block__in=before).order_by('-order').first()
    order = last.order + 1 if last else 0
    case.spec_items.filter(order__gte=order).exclude(block__in=before).update(order=F('order') + 1)
    o = SpecItem.objects.create(case=case, order=order, project_id=project,
                                **{k: x for k, x in it.items() if k not in ('id', 'project')})
    o.refresh_from_db()
    added = {'by': user.username if user else '', 'on': timezone.localdate().isoformat(), 'quote': line.quote_id, 'row': line.row}
    rnd.spec_snapshot = [*rnd.spec_snapshot, {**item_dict(o), 'added': added}]
    rnd.save(update_fields=['spec_snapshot'])
    line.spec_item = o
    line.save(update_fields=['spec_item'])
    # 같은 회차의 다른 견적에서 짝 없는 같은 스토리지 줄도 같이
    for ln in QuoteLine.objects.filter(quote__round=rnd, category='controller', head=False, spec_item=None).exclude(amount_supply=0):
        if same_storage(o.model, ln.desc):
            ln.spec_item = o
            ln.save(update_fields=['spec_item'])
    if user:
        LogEntry.objects.create(user=user, content_type=ContentType.objects.get_for_model(case), object_id=str(case.id),
                                object_repr=str(case)[:200], action_flag=ADDITION,
                                change_message=f"견적서 {line.row}행에서 구매 사양 스토리지 추가: {o.maker} {o.model} × {spec.clean_num(o.qty)} ({rnd.no}차 회차에 포함)")
    return o
