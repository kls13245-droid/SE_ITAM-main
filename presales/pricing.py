"""가견적 산출 — 기존 견적서 단가로 가SPEC 줄의 예상 금액을 계산한다 (2026-12-28)

단가 출처는 'H/W Spec 산정 › 견적서·파츠 단가'에 올린 모든 견적서 (심의 견적 + 단가용 견적).
  서버   = 본체(같은 모델 서버 묶음의 Mainboard·Service 줄, 대당) + CPU × 개수 + 메모리 × 개수 + 디스크 × 개수 + GPU × 개수
           CPU·메모리·디스크·GPU는 파츠 단가와 같은 '부품 열쇠'(cpu:6430, memory:64GB, disk:1920GB SSD …)로 찾는다
  스토리지 = 같은 모델 견적 묶음의 대당 합계 → 없으면 모델이 들어간 견적 줄
  ETC·NW = 모델(P/N)이 들어간 견적 줄 → 없으면 견적 묶음
  License = 직접 구매 단가(Windows·Oracle …) → 없으면 모델이 들어간 견적 줄. 수량은 심의와 같은 SW 수량 산정(spec.compute)
           자사 SW(미래로시스템)는 견적 대상이 아니라 0원
단가 기준: 최근 단가(기본) / 최근 3건 평균 / 1년 안 최저가. 기준일이 OLD_DAYS보다 오래되면 '오래된 단가'로 표시.
대당 단가를 직접 넣은 줄(unit_price)은 그 값을 쓴다 (찾은 부품 단가는 참고로 같이 보임).
"""
import re
from datetime import date, timedelta

from django.utils import timezone

OLD_DAYS = 180
VAT = 0.1
BRAND = re.compile(r'PROLIANT|POWEREDGE|THINKSYSTEM|HPE|DELL(EMC)?|LENOVO|EMC|SERVER|서버')
SERVER_TOKEN = re.compile(r'(?:DL|ML|XL|BL)\d{2,3}(?:GEN\d+|[A-FH-Z](?:GEN\d+)?)?|R\d{3,4}[A-Z]{0,2}|XE\d{4}[A-Z]?|SR\d{3}[A-Z]?|T\d{3}')


def norm(s):
    return re.sub(r'[^0-9A-Z가-힣]', '', str(s or '').upper())


def model_keys(model):
    """모델 글자 → 찾을 열쇠 목록 (정확한 것부터). 'ProLiant DL380 Gen11' → ['DL380GEN11', 'DL380']"""
    n = BRAND.sub('', norm(model))
    keys = []
    for t in SERVER_TOKEN.findall(n):
        keys.append(t)
        base = re.sub(r'GEN\d+$', '', t)
        if base != t:
            keys.append(base)
    if not keys and len(n) >= 3:
        keys.append(n)
    out = []
    for k in keys:
        if k not in out:
            out.append(k)
    return out


def _qdate(ln):
    o = ln.src_quote or ln.quote
    return o.price_date or o.quote_date or timezone.localdate(o.uploaded_at), o


class PriceBook:
    """견적서 단가를 한 번 읽어 두고 찾는다"""

    def __init__(self, basis='latest', today=None):
        from reviews.models import QuoteGroup, QuoteLine
        self.basis = basis
        self.today = today or timezone.localdate()
        self.parts = {}    # part_key → [cand]
        self.lines = []    # (norm 글자, cand)  서버 밖 견적 줄
        self.servers = []  # (norm 글자, cand)  서버 묶음 본체 (대당)
        self.groups = []   # (norm 글자, cand)  서버 밖 묶음 (대당 합계)
        seen = set()
        priced = QuoteLine.objects.filter(head=False, unit_part_price__gt=0).exclude(category__in=('', 'note')) \
            .select_related('quote', 'src_quote', 'group')
        for ln in priced:
            d, o = _qdate(ln)
            c = {'price': ln.unit_part_price, 'date': d, 'vendor': o.vendor, 'quote': o.id, 'desc': ln.desc[:120],
                 'file': o.file_name, 'adopted': ln.quote.adopted}
            sig = (ln.part_key, d, o.vendor, round(ln.unit_part_price or 0, 2))
            if ln.part_key and sig not in seen:   # 같은 견적서를 회차마다 다시 올린 것은 한 번만
                seen.add(sig)
                self.parts.setdefault(ln.part_key, []).append(c)
            in_server = ln.group_id and ln.group.kind == 'server'
            if not in_server and ln.category in ('controller', 'item', 'os', 'oracle', 'memory', 'disk'):
                self.lines.append((norm(f'{ln.part_no} {ln.desc}'), c))
        groups = QuoteGroup.objects.select_related('quote', 'src_quote').prefetch_related('lines')
        for g in groups:
            if g.quote.merged_into_id:
                continue
            o = g.src_quote or g.quote
            d = o.price_date or o.quote_date or timezone.localdate(o.uploaded_at)
            qty = g.qty or 1
            body = [x for x in g.lines.all() if not x.head and x.category not in ('', 'note') and x.amount_supply]
            if not body:
                continue

            def each(x):   # 대당 금액
                return x.amount_supply if x.per_unit else x.amount_supply / qty
            text = norm(f'{g.label} {g.desc}')
            if g.kind == 'server':
                base = sum(each(x) for x in body if x.category in ('mainboard', 'service'))
                if base > 0:
                    self.servers.append((text, {'price': round(base, 2), 'date': d, 'vendor': o.vendor, 'quote': o.id,
                                                'desc': (g.label or g.desc)[:120], 'file': o.file_name, 'adopted': g.quote.adopted}))
            else:
                total = sum(each(x) for x in body)
                if total > 0 and text:
                    self.groups.append((text, {'price': round(total, 2), 'date': d, 'vendor': o.vendor, 'quote': o.id,
                                               'desc': (g.label or g.desc)[:120], 'file': o.file_name, 'adopted': g.quote.adopted}))

    # ------------------------------------------------------------------
    def pick(self, cands):
        """후보 목록에서 단가 기준대로 하나. {price, date, vendor, quote, desc, n, basis_note} 또는 None"""
        if not cands:
            return None
        cs = sorted(cands, key=lambda c: (c['date'], c['adopted']), reverse=True)
        if self.basis == 'avg3':
            top = cs[:3]
            price = sum(c['price'] for c in top) / len(top)
            return {**top[0], 'price': round(price, 2), 'n': len(cands), 'basis_note': f'최근 {len(top)}건 평균'}
        if self.basis == 'min':
            since = self.today - timedelta(days=365)
            pool = [c for c in cs if c['date'] >= since] or cs[:1]
            best = min(pool, key=lambda c: c['price'])
            return {**best, 'n': len(cands), 'basis_note': '1년 안 최저가' if pool is not cs[:1] else '최근 단가 (1년 안 없음)'}
        top_date = cs[0]['date']
        best = min((c for c in cs if c['date'] == top_date), key=lambda c: c['price'])
        return {**best, 'n': len(cands), 'basis_note': '최근 단가'}

    def part(self, key):
        return self.pick(self.parts.get(key) or [])

    def part_like(self, prefix):
        """정확한 열쇠가 없을 때 같은 앞부분(예: disk:1920GB)의 부품"""
        cands = [c for k, cs in self.parts.items() if k.startswith(prefix) for c in cs]
        return self.pick(cands)

    def search(self, pool, keys):
        for k in keys:
            hit = [c for text, c in pool if k and k in text]
            if hit:
                return self.pick(hit), k
        return None, ''

    def age_state(self, found):
        if not found:
            return 'none'
        return 'old' if (self.today - found['date']).days > OLD_DAYS else 'ok'


# ---------------------------------------------------------------------------
def _num(v):
    from reviews.spec import num
    return num(v)


def _comp(book, name, qty, found, how=''):
    qty = qty or 0
    unit = found['price'] if found else None
    return {'name': name, 'qty': qty, 'unit': unit, 'amount': round(unit * qty) if unit is not None else None,
            'state': book.age_state(found), 'how': how,
            'src': ({'date': found['date'].isoformat(), 'vendor': found['vendor'], 'quote': found['quote'],
                     'desc': found['desc'], 'file': found.get('file', ''), 'n': found.get('n', 1),
                     'basis': found.get('basis_note', '')} if found else None)}


def _server_parts(book, it):
    from receiving.spec_keys import _PARSERS
    from reviews.spec import server_parts
    d = it.get('data') or {}
    out = []
    keys = model_keys(it.get('model'))
    found, k = book.search(book.servers, keys)
    out.append(_comp(book, f"본체 {it.get('model') or '(모델 없음)'}", 1, found,
                     how=f'서버 묶음 "{k}" Mainboard·Service 대당 합' if found else '같은 모델 서버 견적 없음'))
    cpu = str(d.get('cpu') or '').strip()
    if cpu:
        ck = _PARSERS['CPU'](cpu)
        out.append(_comp(book, f'CPU {cpu}', _num(d.get('cpu_qty')) or 1, book.part(f'cpu:{ck}') if ck else None,
                         how=f'cpu:{ck}' if ck else 'CPU 이름을 읽지 못함'))
    mem = str(d.get('mem') or '').strip()
    if mem:
        mtext = mem if re.search(r'[A-Za-z]', mem) else f'{mem}GB'
        mk = _PARSERS['메모리'](mtext)
        out.append(_comp(book, f'메모리 {mtext}', _num(d.get('mem_qty')) or 1, book.part(f'memory:{mk}') if mk else None,
                         how=f'memory:{mk}' if mk else '메모리 용량을 읽지 못함'))
    parts = server_parts(d)
    for dk in parts.get('disks') or []:
        txt = ' '.join(str(dk.get(f) or '') for f in ('size', 'unit', 'type')).strip()
        if not txt:
            continue
        key = _PARSERS['디스크'](txt)
        f = book.part(f'disk:{key}') if key else None
        how = f'disk:{key}' if key else '디스크 규격을 읽지 못함'
        if key and not f:
            size = key.split(' ')[0]
            f = book.part_like(f'disk:{size}')
            how = f'disk:{size} (종류 다름 — 비슷한 디스크)' if f else how
        out.append(_comp(book, f'디스크 {txt}', _num(dk.get('qty')) or 1, f, how=how))
    for g in parts.get('gpus') or []:
        m = str(g.get('model') or '').strip()
        if not m:
            continue
        gk = _PARSERS['GPU'](m)
        out.append(_comp(book, f'GPU {m}', _num(g.get('qty')) or 1, book.part(f'gpu:{gk}') if gk else None,
                         how=f'gpu:{gk}' if gk else 'GPU 이름을 읽지 못함'))
    return out


def _item_parts(book, it, groups_first):
    keys = model_keys(it.get('model')) or model_keys(it.get('name'))
    label = ' '.join(x for x in (str(it.get('maker') or ''), str(it.get('model') or it.get('name') or '')) if x).strip()
    order = [(book.groups, '견적 묶음 대당 합계'), (book.lines, '견적 줄')]
    if not groups_first:
        order.reverse()
    for pool, how in order:
        found, k = book.search(pool, keys)
        if found:
            return [_comp(book, label or '(모델 없음)', 1, found, how=f'{how} "{k}"')]
    return [_comp(book, label or '(모델 없음)', 1, None, how='모델이 들어간 견적 없음' if keys else '모델을 넣어 주세요')]


def _license_parts(book, it):
    from catalog.models import DirectPrice
    from reviews import spec
    d = it.get('data') or {}
    key = spec.basis_of(it) or spec.basis_for(it.get('model'), d.get('edition'))
    label = ' '.join(x for x in (str(it.get('model') or ''), str(d.get('version') or ''), str(d.get('edition') or '')) if x)
    if key:
        dp = DirectPrice.objects.filter(key=key, unit_price__gt=0).first()
        if dp:
            day = dp.base_date or timezone.localdate(dp.updated_at)
            f = {'price': dp.unit_price, 'date': day, 'vendor': '직접 구매 단가', 'quote': None, 'desc': dp.unit_note or key,
                 'n': 1, 'basis_note': '직접 구매 단가'}
            return [_comp(book, label or key, 1, f, how=f'직접 구매 단가 {key}')]
    found, k = book.search(book.lines, model_keys(it.get('model')) or [norm(it.get('model'))])
    return [_comp(book, label or '(제품 없음)', 1, found, how=f'견적 줄 "{k}"' if found else '견적·직접 구매 단가 없음')]


def estimate(lines, basis='latest', contingency=10, today=None, books=None):
    """가SPEC 줄 → {rows:[…], totals:{…}, coverage:{…}, basis, made_at}
    books: {단가 기준: PriceBook} 목록 화면처럼 여러 건을 계산할 때 단가 표를 한 번만 읽으려고 넘김"""
    from reviews import spec
    if books is not None:
        book = books.get(basis) or books.setdefault(basis, PriceBook(basis, today))
    else:
        book = PriceBook(basis, today)
    items = [dict(it, id=i + 1) for i, it in enumerate(lines)]
    calc = spec.compute(items)['rows'] if items else []
    rows, sub = [], {b: 0 for b in spec.BLOCKS}
    n_need = n_found = n_old = 0
    for it, c in zip(items, calc):
        block = it.get('block')
        qty = _num(it.get('qty'))
        row = {'index': it['id'] - 1, 'block': block, 'name': it.get('name') or it.get('kind') or '', 'model': it.get('model') or '',
               'maker': it.get('maker') or '', 'qty': qty, 'parts': [], 'unit': None, 'amount': 0, 'state': 'ok', 'note': ''}
        if spec.origin_of(it) == 'existing':
            row.update(state='existing', note='기존 장비 — 구매하지 않음')
            rows.append(row)
            continue
        if block == 'license':
            if spec.is_own_sw(it):
                row.update(state='own', note='자사 SW — 업체 견적 대상 아님')
                rows.append(row)
                continue
            qty = _num(c.get('qty'))
            row['qty'] = qty
            if not qty:
                row['note'] = '수량 0 (SW 수량 산정에 해당 서버 없음 · 수량을 넣어 주세요)'
            parts = _license_parts(book, it)
        elif block == 'server':
            parts = _server_parts(book, it)
        else:
            parts = _item_parts(book, it, groups_first=(block == 'storage'))
        row['parts'] = parts
        unit_auto = sum(p['amount'] for p in parts if p['amount'] is not None)
        missing = [p for p in parts if p['amount'] is None]
        manual = _num(it.get('unit_price'))
        if manual is not None and manual > 0:
            row['unit'], row['state'], row['auto_unit'] = manual, 'manual', unit_auto or None
        else:
            row['unit'] = unit_auto or None
            row['state'] = 'none' if not unit_auto else ('partial' if missing else
                                                          ('old' if any(p['state'] == 'old' for p in parts) else 'ok'))
        q = qty if qty is not None else 1
        if qty is None:
            row['note'] = row['note'] or '수량이 비어 1로 계산'
        row['amount'] = round((row['unit'] or 0) * q)
        sub[block] = sub.get(block, 0) + row['amount']
        n_need += 1
        if row['state'] in ('ok', 'old', 'manual'):
            n_found += 1
        if row['state'] == 'old':
            n_old += 1
        rows.append(row)
    hw = sum(v for k, v in sub.items() if k != 'license')
    supply = hw + sub.get('license', 0)
    cont = round(supply * (contingency or 0) / 100)
    total = supply + cont
    return {
        'rows': rows, 'basis': basis, 'contingency': contingency, 'made_at': timezone.now().isoformat(),
        'subtotals': sub, 'totals': {'hw': hw, 'sw': sub.get('license', 0), 'supply': supply, 'contingency': cont,
                                     'total': total, 'vat': round(total * VAT), 'total_vat': total + round(total * VAT)},
        'coverage': {'lines': n_need, 'found': n_found, 'old': n_old,
                     'missing': n_need - n_found, 'rate': round(n_found / n_need * 100) if n_need else 100},
        'price_sources': {'parts': len(book.parts), 'server_groups': len(book.servers), 'groups': len(book.groups)},
        'old_days': OLD_DAYS,
    }


def today_str():
    return date.today().isoformat()
