"""monday '[납품] 서버 현황' 보드의 장소·위치 → MiSM 랙 위치(층·실·X·Y·메모) (2026-12-22 강민수)

monday 항목 이름 'P3R | DAQ' = 현장 | 제품  →  MiSM 건물 'P3R' 안의 'DAQ-RACK-NN' 랙.
  장소 'EUV 8층'  → 층 8F, 실·구역 'EUV 8층'
  위치 'X13, Y55' → X 13, Y 55   ('x:s23 y:s31' → s23, s31)
  좌표가 아니거나 좌표 앞뒤에 설명이 붙은 값('H06 기둥', '16L 안쪽 X11, Y11') → 상세 위치 메모
기본은 확인만, apply=True 일 때만 저장. 이미 값이 있는 칸은 overwrite=True 가 아니면 그대로 둔다.
"""
import re
from collections import defaultdict

DEFAULT_BOARD_ID = '5404074863'
PLACE_COL, POS_COL, DATE_COL = 'text4', 'text2', 'date4'  # 장소, 위치, 반입일
UNKNOWN = {'', '??', '?', '-', '재확인 예정', '확인 필요', '미정'}
PRODUCT_ALIAS = {'AGEIS': 'AEGIS'}
XY_RE = re.compile(r'X\s*:?\s*(s?\d{1,6})\s*[,/ ]?\s*Y\s*:?\s*(s?\d{1,6})', re.I)


def key(s):
    k = re.sub(r'[^0-9A-Z가-힣]', '', (s or '').upper())
    return PRODUCT_ALIAS.get(k, k)


def parse_floor(place):
    m = re.search(r'(B?\d+(?:\.\d+)?)\s*(?:층|F\b)', place or '', re.I)
    return f"{m.group(1).upper()}F" if m else ''


def parse_pos(pos):
    """위치 글자 → (x, y, 메모, 문제)"""
    raw = re.sub(r'\s+', ' ', (pos or '').strip())
    if raw in UNKNOWN:
        return '', '', '', ('위치 미기재' if not raw else f'위치 미정("{raw}")')
    hits = XY_RE.findall(raw)
    if hits:
        x, y = (v.lower() for v in hits[0])
        rest = XY_RE.sub('', raw).strip(' ,/')
        memo = raw if (rest or len(hits) > 1) else ''
        return x, y, memo, ('랙 여러 개에 걸친 위치 — 첫 좌표만 X·Y에' if len(hits) > 1 else '')
    issue = ''
    if re.fullmatch(r'X\s*:?\s*\d+\s*,\s*X\s*:?\s*\d+', raw, re.I):
        issue = 'Y가 X로 적힌 오타 의심 — 메모에만 남김'
    elif re.search(r'X\s*\d', raw, re.I):
        issue = '좌표 형식이 달라 메모에만 남김'
    return '', '', raw, issue


def split_name(name):
    if '|' not in (name or ''):
        return (name or '').strip(), ''
    site, product = name.split('|', 1)
    return site.strip(), product.strip()


def site_keys(site):
    """'P2(분석실)' → ['P2(분석실)', 'P2'], 'SRD (D-ARC)' → [.., 'SRD'], 'AVP 2차' → [.., 'AVP']"""
    out = [site]
    base = re.sub(r'\s*\(.*?\)\s*', ' ', site).strip()
    base = re.sub(r'\s*\d+\s*차$', '', base).strip()
    if base and base != site:
        out.append(base)
    return out


def plan(items, overwrite=False):
    """items: [{name, place, pos}] → (변경 계획, 못 맞춘 항목, 문제)"""
    from .models import Building, Rack
    buildings = defaultdict(list)
    for b in Building.objects.select_related('campus'):
        buildings[key(b.name)].append(b)
    racks_by_b = defaultdict(list)
    for r in Rack.objects.all():
        racks_by_b[r.building_id].append(r)

    changes, misses, notes = [], [], []
    # 같은 현장|제품이 여러 건이면 반입일이 가장 늦은 것만 (예: SRD | DAQ 2023년·2025년)
    latest = {}
    for it in items:
        if not ((it.get('place') or '').strip() or (it.get('pos') or '').strip()):
            continue
        k = tuple(key(x) for x in split_name(it['name']))
        if k not in latest or (it.get('date') or '') >= (latest[k].get('date') or ''):
            if k in latest:
                old = latest[k]
                notes.append(f"{it['name']}: monday에 같은 현장·제품이 여러 건 — 반입일이 늦은 것"
                             f"({it.get('date') or '날짜 없음'}: {it.get('place')} {it.get('pos')})을 쓰고 "
                             f"{old.get('date') or '날짜 없음'}: {old.get('place')} {old.get('pos')} 은 뺌")
            latest[k] = it
        else:
            notes.append(f"{it['name']}: monday에 같은 현장·제품이 여러 건 — 반입일이 이른 "
                         f"{it.get('date') or '날짜 없음'}: {it.get('place')} {it.get('pos')} 은 뺌")
    items = list(latest.values())
    for it in items:
        name, place = it['name'], (it.get('place') or '').strip()
        pos = it.get('pos') or ''
        if not place and not pos.strip():
            continue
        site, product = split_name(name)
        x, y, memo, issue = parse_pos(pos)
        if issue:
            notes.append(f"{name}: {issue} ({pos.strip() or '빈칸'})")
        cand, used = [], ''
        for s in site_keys(site):
            cand = buildings.get(key(s), [])
            if cand:
                used = s
                break
        if not cand:
            misses.append(f"{name}: MiSM에 '{site}' 건물이 없음")
            continue
        if len(cand) > 1:
            misses.append(f"{name}: '{used}' 건물이 여러 단지에 있음 ({', '.join(b.campus.name for b in cand)}) — 화면에서 직접 입력")
            continue
        b = cand[0]
        pk = key(product)
        racks = [r for r in racks_by_b[b.id] if key(r.name.split('-RACK')[0]) == pk] if pk else []
        if not racks:
            have = sorted({r.name.split('-RACK')[0] for r in racks_by_b[b.id]})
            misses.append(f"{name}: {b.campus.name} > {b.name} 에 '{product}' 랙이 없음 (있는 랙: {', '.join(have) or '없음'})")
            continue
        new = {'floor': parse_floor(place)[:20], 'room': place[:50], 'x': x, 'y': y, 'location': memo[:100]}
        for r in racks:
            diff = {}
            for f, v in new.items():
                old = getattr(r, f) or ''
                if v and v != old and (overwrite or not old):
                    diff[f] = (old, v)
            # X·Y는 짝으로: 하나라도 이미 있으면(덮어쓰기 아닐 때) 둘 다 그대로
            if not overwrite and (r.x or r.y):
                diff.pop('x', None)
                diff.pop('y', None)
            changes.append({'item': name, 'rack': r, 'path': f"{b.campus.name} > {b.name} > {r.name}",
                            'diff': diff, 'site_rule': used if used != site else '', 'shared': len(racks)})
    return changes, misses, notes


def apply(changes):
    n = 0
    for c in changes:
        if not c['diff']:
            continue
        r = c['rack']
        for f, (_, v) in c['diff'].items():
            setattr(r, f, v)
        r._change_reason = f"monday 납품 서버 현황 장소·위치 가져오기 ({c['item']})"
        r.save()
        n += 1
    return n


def fetch_board(board_id=None):
    from core.monday import fetch_items, get_setting
    board_id = board_id or get_setting('MONDAY_DELIVERY_BOARD_ID', DEFAULT_BOARD_ID)
    out = []
    for it in fetch_items(board_id, [PLACE_COL, POS_COL, DATE_COL]):
        cols = {c['id']: c.get('text') or '' for c in it.get('column_values') or []}
        out.append({'name': it.get('name') or '', 'place': cols.get(PLACE_COL, ''), 'pos': cols.get(POS_COL, ''),
                    'date': cols.get(DATE_COL, '')})
    return out
