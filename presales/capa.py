"""사이트 capa — 남은 자리(사이트 현황 자동 + 직접 입력)와 가SPEC이 필요로 하는 양을 비교 (2026-12-28)

남은 랙 U: 사이트 현황(assets Campus·Building·Rack·ServerAsset)에서 랙 총 U − 실장 장비 U 합. SiteCapa.free_u를 넣으면 그 값.
필요한 양: 심의 랙 실장도와 같은 규칙(reviews.rack.devices)으로 장비 U·전력·LAN·IP를 센다 (기존 장비 줄은 뺌).
"""
from assets.site_standard import SITE_STANDARD, match_building, match_site

from .models import SiteCapa

RACK_U = 42   # 새 랙 한 개 U (랙 자리로 받을 수 있는 U)


def auto_capa(site, building=''):
    """사이트 현황에서 랙 수·총 U·쓴 U·남은 U"""
    from assets.models import Campus
    out = {'racks': 0, 'total_u': 0, 'used_u': 0, 'free_u': 0, 'buildings': []}
    for campus in Campus.objects.prefetch_related('buildings__racks__servers'):
        s = match_site(campus.name)
        if not s or s['code'] != site:
            continue
        for b in campus.buildings.all():
            m = match_building(s, b.name)
            code = m[0] if m else b.name
            if building and code != building:
                continue
            for r in b.racks.all():
                used = sum(x.size_u or 0 for x in r.servers.all() if x.start_u)
                total = r.total_u_space or RACK_U
                out['racks'] += 1
                out['total_u'] += total
                out['used_u'] += min(used, total)
            if code not in out['buildings']:
                out['buildings'].append(code)
    out['free_u'] = out['total_u'] - out['used_u']
    return out


def capa_dict(site, building=''):
    """자동값 + 직접 입력값 합친 capa"""
    row = SiteCapa.objects.filter(site=site, building=building).first()
    auto = auto_capa(site, building)
    free_u = row.free_u if row and row.free_u is not None else (auto['free_u'] if auto['racks'] else None)
    return {
        'site': site, 'building': building, 'auto': auto,
        'free_u': free_u, 'free_u_src': 'manual' if row and row.free_u is not None else ('auto' if auto['racks'] else None),
        'new_racks': row.new_racks if row else None,
        'free_power_w': row.free_power_w if row else None, 'free_ports': row.free_ports if row else None,
        'free_ips': row.free_ips if row else None, 'note': row.note if row else '',
        'checked_on': row.checked_on.isoformat() if row and row.checked_on else None,
        'updated_at': row.updated_at.isoformat() if row else None, 'id': row.id if row else None,
    }


def all_capa():
    """사이트 기준표 전체 (사이트 전체 줄 + 입력한 건물 줄)"""
    saved = {(c.site, c.building) for c in SiteCapa.objects.all()}
    out = []
    for s in SITE_STANDARD:
        rows = [capa_dict(s['code'], '')]
        for b in s['buildings']:
            if (s['code'], b) in saved or auto_capa(s['code'], b)['racks']:
                rows.append(capa_dict(s['code'], b))
        out.append({'code': s['code'], 'name': s['name'], 'region': s['region'], 'buildings': s['buildings'], 'rows': rows})
    return out


def need(lines):
    """가SPEC 줄 → 필요한 U·전력·LAN·IP·장비 대수 (기존 장비 줄 제외)"""
    from reviews.rack import _power, devices
    items = [dict(it, id=i + 1) for i, it in enumerate(lines)]
    devs, warnings = devices(items) if items else ([], [])
    new = [d for d in devs if not d['existing']]
    u = sum(d['auto_size'] for d in new)
    return {
        'devices': len(new), 'u': u, 'racks': -(-u // RACK_U) if u else 0,
        'power_w': sum(_power(d['kind'], d['auto_size'], d.get('ctrl')) for d in new),
        'ports': sum(d['auto']['lan'] + d['auto']['priv'] for d in new),
        'ips': sum(d['auto']['pip'] + d['auto']['priv'] + d['auto']['vm'] for d in new),
        'warnings': warnings,
    }


def check(lines, site, building=''):
    """[{key, label, need, free, unit, state: ok|short|unknown, text}] + 요약"""
    n = need(lines)
    if not site:
        return {'need': n, 'capa': None, 'rows': [], 'state': 'unknown', 'text': '사이트를 고르면 capa와 비교합니다.'}
    c = capa_dict(site, building)
    free_u = c['free_u']
    if c['new_racks']:
        free_u = (free_u or 0) + c['new_racks'] * RACK_U
    rows = []
    for key, label, unit, want, have in (
            ('u', '랙 U', 'U', n['u'], free_u), ('power_w', '전력', 'W', n['power_w'], c['free_power_w']),
            ('ports', '스위치 포트', '포트', n['ports'], c['free_ports']), ('ips', 'IP', '개', n['ips'], c['free_ips'])):
        if have is None:
            state, text = 'unknown', 'capa 미입력'
        elif want <= have:
            state, text = 'ok', f'남음 {have - want:,}{unit}'
        else:
            state, text = 'short', f'{want - have:,}{unit} 부족'
        rows.append({'key': key, 'label': label, 'unit': unit, 'need': want, 'free': have, 'state': state, 'text': text})
    states = {r['state'] for r in rows}
    overall = 'short' if 'short' in states else ('unknown' if 'unknown' in states else 'ok')
    return {'need': n, 'capa': c, 'rows': rows, 'state': overall,
            'text': {'short': 'capa 부족 항목이 있습니다.', 'unknown': '일부 capa가 입력되지 않았습니다.', 'ok': 'capa 안에 들어갑니다.'}[overall]}
