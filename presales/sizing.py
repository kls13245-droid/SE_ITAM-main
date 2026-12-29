"""설비 capa → 서버 대수·스토리지 디스크 개수 제안 (2026-12-28 박동인)

설비 capa 합계
  설비 대수 E = Σ 대수
  필요 용량 R = Σ 대수 × 1대당 필요 용량(GB)   (1대당 = 1일 데이터 × 보관일을 넣었으면 그 값)
서버   : 서버 줄에 '설비 N대당 1대'(per_equip)가 있으면 제안 대수 = max(표준 대수, ⌈E ÷ N⌉)
         A/S(이중화) 줄처럼 짝수로 둘 줄은 per_equip_even = true → 짝수로 올림
스토리지: 필요 usable = R ÷ (1 − 여유율)   (매크로 엑셀 V2.1 스토리지 산정 근거와 같은 여유율 20% 기본)
         디스크 개수 = ⌈필요 usable ÷ (디스크 1개 크기 × 가용율)⌉ ÷ 스토리지 대수 (대당, 올림)
         가용율 = 디스크 줄의 가용율(ratio) → 없으면 DEFAULT_RATIO (RAID-6 + overhead)
         디스크가 여러 줄이면 마지막 줄(데이터 디스크)을 늘린다. 신규 스토리지 줄이 여러 개면 첫 줄에 몰아 제안
"""
import math
import re

DEFAULT_RATIO = 0.7
# 실적 → 용량 기본값 (임시: 설비 종류별 실제 파일 크기가 정해지면 화면에서 고침)
DEFAULT_TYPE = {'mb_wafer': 50.0, 'kb_defect': 200.0, 'mb_lot': 0.0}
DEFAULT_BASIS = {'period_days': 1, 'days': 365}


def _num(v):
    from reviews.spec import num
    return num(v)


def row_gb(r):
    """설비 줄 1대당 필요 용량(GB): 1일 데이터 × 보관일이 있으면 그 값, 없으면 gb"""
    daily, days = _num(r.get('daily')), _num(r.get('days'))
    if daily and days:
        return daily * days
    return _num(r.get('gb')) or 0


def totals(rows):
    equip = sum(int(_num(r.get('count')) or 0) for r in rows or [])
    gb = sum((int(_num(r.get('count')) or 0)) * row_gb(r) for r in rows or [])
    return {'equip': equip, 'gb': round(gb, 1), 'tb': round(gb / 1000, 2), 'kinds': len([r for r in rows or [] if r.get('name')])}


def _tb(size, unit):
    s = _num(size) or 0
    return s if str(unit or '').upper().startswith('T') else s / 1000


def suggest(lines, rows, margin=20):
    """[{index, kind: server|storage, field, current, suggest, text, patch}] + 합계. patch = 적용할 때 줄에 덮어쓸 값"""
    from reviews.spec import origin_of
    t = totals(rows)
    out, notes = [], []
    if not t['equip']:
        return {'totals': t, 'items': [], 'notes': ['설비 capa를 고르면 서버 대수·디스크 개수를 제안합니다.'], 'need_usable_tb': 0}
    # 서버
    for i, it in enumerate(lines):
        if it.get('block') != 'server' or origin_of(it) == 'existing':
            continue
        per = _num(it.get('per_equip'))
        if not per or per <= 0:
            continue
        cur = int(_num(it.get('qty')) or 1)
        base = int(_num(it.get('base_qty')) or cur)
        want = max(base, math.ceil(t['equip'] / per))
        if it.get('per_equip_even') and want % 2:
            want += 1
        out.append({'index': i, 'kind': 'server', 'name': it.get('name') or it.get('model') or '서버', 'field': 'qty',
                    'current': cur, 'suggest': want, 'patch': {'qty': want},
                    'text': f"설비 {t['equip']}대 ÷ {per:g}대당 1대 = {math.ceil(t['equip'] / per)}대"
                            + (f" (표준 {base}대 이상)" if want == base and base > math.ceil(t['equip'] / per) else '')
                            + (' → 짝수' if it.get('per_equip_even') else '')})
    # 스토리지
    m = min(max(_num(margin) or 0, 0), 90) / 100
    need = t['tb'] / (1 - m) if t['tb'] else 0
    sto = [(i, it) for i, it in enumerate(lines) if it.get('block') == 'storage' and origin_of(it) != 'existing']
    if need and not sto:
        notes.append(f"신규 스토리지 줄이 없습니다. 필요 usable {need:,.1f}TB (여유율 {margin:g}%)")
    elif need:
        i, it = sto[0]
        disks = list((it.get('data') or {}).get('disks') or [])
        qty = max(1, int(_num(it.get('qty')) or 1))
        if not disks:
            notes.append(f"스토리지 '{it.get('name') or it.get('model')}'에 디스크 줄이 없어 개수를 제안하지 못했습니다. 필요 usable {need:,.1f}TB")
        else:
            d = disks[-1]
            size_tb = _tb(d.get('size'), d.get('unit'))
            ratio = _num(d.get('ratio'))
            ratio = ratio / 100 if ratio and ratio > 1 else (ratio or DEFAULT_RATIO)
            if not size_tb:
                notes.append('스토리지 디스크 크기가 비어 개수를 제안하지 못했습니다.')
            else:
                total_n = math.ceil(need / (size_tb * ratio))
                per_unit = math.ceil(total_n / qty)
                cur = int(_num(d.get('count')) or 0)
                new_disks = disks[:-1] + [{**d, 'count': per_unit}]
                out.append({'index': i, 'kind': 'storage', 'name': it.get('name') or it.get('model') or '스토리지',
                            'field': 'disks', 'current': cur, 'suggest': per_unit,
                            'patch': {'data': {**(it.get('data') or {}), 'disks': new_disks}},
                            'text': f"필요 {t['tb']:,.1f}TB ÷ (1−여유율 {margin:g}%) = usable {need:,.1f}TB → "
                                    f"{d.get('size')}{d.get('unit') or ''} × 가용율 {ratio:.0%} = {total_n}개"
                                    + (f" ÷ {qty}대 = 대당 {per_unit}개" if qty > 1 else '')})
                if len(sto) > 1:
                    notes.append('신규 스토리지 줄이 여러 개라 첫 줄에 몰아 제안했습니다.')
    if not any(x['kind'] == 'server' for x in out):
        notes.append("서버 대수를 제안하려면 서버 줄에 '설비 N대당 1대'를 넣어 주세요 (표준사양서에 넣어 두면 계속 씀).")
    return {'totals': t, 'items': out, 'notes': notes, 'need_usable_tb': round(need, 2), 'margin': margin}


# ---------------------------------------------------------------------------
# 설비 × STEP 실적 → 설비 줄 (12/29)
# ---------------------------------------------------------------------------
def equip_type(eid):
    """EQUIP ID의 끝 숫자를 뗀 앞 글자 = 설비 종류 (MDFS01 → MDFS)"""
    t = re.sub(r'[-_]?\d+$', '', str(eid or '').strip())
    return t or str(eid or '').strip()


def full_basis(basis, stats=()):
    b = {**DEFAULT_BASIS, **{k: v for k, v in (basis or {}).items() if k != 'types'}}
    types = {}
    for t in sorted({equip_type(s['equip']) for s in stats}):
        types[t] = {**DEFAULT_TYPE, **((basis or {}).get('types') or {}).get(t, {})}
    b['types'] = types
    return b


def derive(stats, basis):
    """실적 → (설비 줄, 종류별 요약). 설비 줄 1대당 1일 데이터(GB) = (WAFER×MB/wafer + LOT×MB/lot + DEFECT×KB/defect÷1000)
    ÷ 1000 ÷ 집계 기간(일), 보관일은 기준의 days"""
    b = full_basis(basis, stats)
    period = max(_num(b.get('period_days')) or 1, 1e-9)
    days = int(_num(b.get('days')) or 0)
    by_eq = {}
    for s in stats:
        e = by_eq.setdefault(s['equip'], {'steps': set(), 'lots': 0, 'wafers': 0, 'defects': 0})
        e['steps'].add(s['step'])
        e['lots'] += s['lots']
        e['wafers'] += s['wafers']
        e['defects'] += s['defects']
    rows, summ = [], {}
    for eid, e in by_eq.items():
        t = equip_type(eid)
        p = b['types'][t]
        mb = e['wafers'] * (_num(p['mb_wafer']) or 0) + e['lots'] * (_num(p['mb_lot']) or 0) + e['defects'] * (_num(p['kb_defect']) or 0) / 1000
        daily = round(mb / 1000 / period, 3)
        rows.append({'name': eid, 'type': t, 'count': 1, 'daily': daily, 'days': days, 'src': 'data',
                     'steps': len(e['steps']), 'lots': e['lots'], 'wafers': e['wafers'], 'defects': e['defects'],
                     'note': f"{t} · STEP {len(e['steps'])} · LOT {e['lots']:,} · WAFER {e['wafers']:,} · DEFECT {e['defects']:,}"})
        x = summ.setdefault(t, {'type': t, 'equip': 0, 'lots': 0, 'wafers': 0, 'defects': 0, 'daily_gb': 0.0, **p})
        x['equip'] += 1
        for k in ('lots', 'wafers', 'defects'):
            x[k] += e[k]
        x['daily_gb'] = round(x['daily_gb'] + daily, 3)
    for x in summ.values():
        x['total_gb'] = round(x['daily_gb'] * days, 1)
    steps = sorted({s['step'] for s in stats})
    return rows, {'types': list(summ.values()), 'basis': b, 'steps': steps, 'combos': len(stats), 'equip': len(by_eq)}
