"""상태 계산·목록 만들기·만료 관리 (lifecycle 앱).

상태는 표에 저장하지 않고 기간 줄에서 계산한다 (기간을 줄로 쌓는 방식이라 지금 값 = 가장 늦은 종료일).
"""
import datetime
import re

from django.utils import timezone

SOON_DAYS = 90          # 만료 임박 기준 (알림 90·60·30일 중 가장 먼 것)
ALERT_STEPS = (30, 60, 90)


def today():
    return timezone.localdate()


def _iso(d):
    return d.isoformat() if d else None


def _days_left(d, base=None):
    return (d - (base or today())).days if d else None


def _step(days):
    """남은 날 → 알림 단계: 'over'(지남) / 30 / 60 / 90 / None."""
    if days is None:
        return None
    if days < 0:
        return 'over'
    for s in ALERT_STEPS:
        if days <= s:
            return s
    return None


# ---------------------------------------------------------------------------
# 라이선스
# ---------------------------------------------------------------------------
STATUS_LABEL = {
    'active': '사용 중', 'soon': '만료 임박', 'expired': '만료', 'no_period': '기간 없음',
    'supported': '지원 중', 'support_soon': '지원 만료 임박', 'support_ended': '지원 종료 (사용 가능)',
    'no_support': '유지보수 없음', 'retired': '폐기',
}


def license_state(lic, periods, allocations, base=None):
    """라이선스 하나의 지금 상태. periods·allocations는 이 라이선스의 줄 목록."""
    base = base or today()
    period_kind = 'use' if lic.kind == 'subscription' else 'support'
    mine = [p for p in periods if p.kind == period_kind]
    current = max(mine, key=lambda p: (p.end, p.id)) if mine else None
    end = current.end if current else None
    days = _days_left(end, base)
    if lic.retired:
        status = 'retired'
    elif lic.kind == 'subscription':
        status = 'no_period' if end is None else ('expired' if days < 0 else 'soon' if days <= SOON_DAYS else 'active')
    else:
        status = 'no_support' if end is None else (
            'support_ended' if days < 0 else 'support_soon' if days <= SOON_DAYS else 'supported')
    active_alloc = [a for a in allocations if a.end is None or a.end >= base]
    used = sum(a.quantity for a in active_alloc)
    alerts = []
    if used > lic.quantity:
        alerts.append(f'보유 수량 {lic.quantity}보다 많이 쓰고 있습니다 (사용 {used}).')
    serials = {a.serial_number.upper() for a in allocations if a.serial_number}
    if lic.bound_to_device and len(serials) > 1:
        alerts.append(f'{lic.get_form_display()} 라이선스는 처음 설치한 장비에 귀속되는데 장비 {len(serials)}대에 기록이 있습니다 '
                      f'({", ".join(sorted(serials))}). 이동이 허용되는지 확인해 주세요.')
    return {
        'status': status, 'status_label': STATUS_LABEL[status], 'end': _iso(end), 'days_left': days,
        'start': _iso(current.start) if current else None,
        'used': used, 'over': used > lic.quantity, 'alloc_count': len(active_alloc), 'alerts': alerts,
    }


def period_dict(p):
    return {
        'id': p.id, 'kind': p.kind, 'kind_label': p.get_kind_display(), 'start': _iso(p.start), 'end': _iso(p.end),
        'contract_no': p.contract_no, 'reason': p.reason, 'reason_label': p.get_reason_display(), 'note': p.note,
        'created_by': p.created_by.username if p.created_by else '', 'created_at': p.created_at.isoformat(),
    }


def allocation_dict(a, base=None):
    base = base or today()
    return {
        'id': a.id, 'target': a.target, 'target_label': a.get_target_display(), 'serial_number': a.serial_number,
        'hostname': a.hostname, 'quantity': a.quantity, 'installed_version': a.installed_version,
        'start': _iso(a.start), 'end': _iso(a.end), 'active': a.end is None or a.end >= base, 'note': a.note,
    }


def key_dict(k):
    return {'id': k.id, 'label': k.label, 'masked': ('••••-' + k.hint) if k.hint else '••••',
            'created_by': k.created_by.username if k.created_by else '', 'created_at': k.created_at.isoformat()}


def license_dict(lic, periods, allocations, keys=None, detail=False):
    pjt = lic.pjt
    d = {
        'id': lic.id, 'kind': lic.kind, 'kind_label': lic.get_kind_display(), 'name': lic.name,
        'product_id': lic.product_id, 'product_cis': lic.product.cis_code if lic.product else '',
        'product_name': lic.product_name, 'maker': lic.maker, 'version': lic.version, 'edition': lic.edition,
        'basis': lic.basis, 'basis_label': lic.get_basis_display(), 'quantity': lic.quantity,
        'pjt_id': lic.pjt_id, 'pjt_code': pjt.code if pjt else '', 'customer': lic.customer or (pjt.customer_line if pjt else ''),
        'supplier': lic.supplier, 'form': lic.form, 'form_label': lic.get_form_display() if lic.form else '',
        'bound': lic.bound_to_device, 'certificate_no': lic.certificate_no, 'account_no': lic.account_no,
        'evidence': lic.evidence, 'purchased_on': _iso(lic.purchased_on), 'retired': lic.retired, 'note': lic.note,
        'source': lic.source, 'key_count': len(keys) if keys is not None else None,
        'updated_at': lic.updated_at.isoformat(),
        **license_state(lic, periods, allocations),
    }
    if detail:
        d['periods'] = [period_dict(p) for p in sorted(periods, key=lambda p: (p.end, p.id), reverse=True)]
        d['allocations'] = [allocation_dict(a) for a in allocations]
        d['keys'] = [key_dict(k) for k in (keys or [])]
    return d


def licenses_with_rows(qs):
    """라이선스 목록 + 기간·할당·키를 한 번에 읽어 dict 목록으로."""
    from .models import LicenseAllocation, LicenseKey, LicensePeriod
    lics = list(qs.select_related('product', 'pjt'))
    ids = [x.id for x in lics]
    per, alloc, keys = {}, {}, {}
    for p in LicensePeriod.objects.filter(license_id__in=ids):
        per.setdefault(p.license_id, []).append(p)
    for a in LicenseAllocation.objects.filter(license_id__in=ids):
        alloc.setdefault(a.license_id, []).append(a)
    for k in LicenseKey.objects.filter(license_id__in=ids).only('id', 'license_id'):
        keys.setdefault(k.license_id, []).append(k)
    return [license_dict(x, per.get(x.id, []), alloc.get(x.id, []), keys.get(x.id, [])) for x in lics]


# ---------------------------------------------------------------------------
# 모델 수명 주기 — 영향 범위 (이 모델을 쓰는 장비 수)
# ---------------------------------------------------------------------------
def norm_model(text):
    return re.sub(r'[\s\-_/]+', '', (text or '')).upper()


def _tokens(text):
    return {t for t in re.split(r'[^0-9A-Za-z]+', (text or '').upper()) if t}


def device_models():
    """장비 표 3개의 모델 이름 → [(정리한 모델, 호스트명, S/N, 어디, 낱말 모음)]. 장비 표 통합 전이라 셋을 모두 본다."""
    from assets.models import FieldAsset, ServerAsset
    from receiving.models import ReceivingUnit
    rows = []
    for host, sn, m in FieldAsset.objects.values_list('hostname', 'serial_number', 'model_name'):
        rows.append((norm_model(m), host, sn or '', 'H/W 현황', _tokens(m)))
    for host, sn, m in ServerAsset.objects.values_list('hostname', 'serial_number', 'model_name'):
        rows.append((norm_model(m), host, sn or '', '랙 장비', _tokens(m)))
    for host, sn, m in ReceivingUnit.objects.filter(field_asset__isnull=True, server_asset__isnull=True) \
            .values_list('hostname', 'serial_number', 'model'):
        rows.append((norm_model(m), host, sn or '', '입고 장비', _tokens(m)))
    return [r for r in rows if r[0]]


def model_matches(model_norm, device_norm, device_tokens=()):
    """모델 이름이 장비 모델 이름에 들어 있으면 같은 모델로 본다.
    4자 이하 짧은 이름(R650, A30)은 장비 모델의 낱말 하나와 같을 때만 ('Dell PowerEdge R650' → R650)."""
    if not model_norm:
        return False
    if len(model_norm) <= 4:
        return model_norm == device_norm or model_norm in device_tokens
    return model_norm in device_norm


def impact_counts(models_, devices=None):
    devices = device_models() if devices is None else devices
    out = {}
    for m in models_:
        key = norm_model(m.model)
        out[m.id] = sum(1 for d in devices if model_matches(key, d[0], d[4]))
    return out


def model_dict(m, impact=None):
    eol_days, eosl_days = _days_left(m.eol_date), _days_left(m.eosl_date)
    return {
        'id': m.id, 'category': m.category, 'category_label': m.get_category_display(), 'maker': m.maker,
        'model': m.model, 'eol_date': _iso(m.eol_date), 'eosl_date': _iso(m.eosl_date),
        'eol_days': eol_days, 'eosl_days': eosl_days, 'eosl_step': _step(eosl_days),
        'announce': m.announce, 'announce_label': m.get_announce_display(),
        'successor_id': m.successor_id, 'successor': str(m.successor) if m.successor else '',
        'source': m.source, 'checked_on': _iso(m.checked_on), 'note': m.note, 'impact': impact,
        'updated_at': m.updated_at.isoformat(),
    }


# ---------------------------------------------------------------------------
# 워런티 — S/N별 지금 값
# ---------------------------------------------------------------------------
def warranty_summary(rows):
    """워런티 기간 줄 목록 → S/N별 요약 (가장 늦은 종료일)."""
    by_sn = {}
    for w in rows:
        by_sn.setdefault(w.serial_number.upper(), []).append(w)
    out = []
    for sn, ws in by_sn.items():
        cur = max(ws, key=lambda w: (w.end, w.id))
        days = _days_left(cur.end)
        out.append({
            'serial_number': cur.serial_number, 'hostname': next((w.hostname for w in ws if w.hostname), ''),
            'maker': next((w.maker for w in ws if w.maker), ''), 'model_name': next((w.model_name for w in ws if w.model_name), ''),
            'end': _iso(cur.end), 'grade': cur.grade, 'days_left': days, 'step': _step(days),
            'status': 'expired' if days < 0 else 'soon' if days <= SOON_DAYS else 'active',
            'periods': [{
                'id': w.id, 'start': _iso(w.start), 'end': _iso(w.end), 'grade': w.grade, 'part_id': w.part_id,
                'contract_no': w.contract_no, 'reason': w.reason, 'reason_label': w.get_reason_display(), 'note': w.note,
                'hostname': w.hostname, 'maker': w.maker, 'model_name': w.model_name,
                'created_by': w.created_by.username if w.created_by else '',
            } for w in sorted(ws, key=lambda w: (w.end, w.id), reverse=True)],
        })
    out.sort(key=lambda r: (r['end'] or '', r['serial_number']))
    return out


# ---------------------------------------------------------------------------
# 만료 관리 (H/W·S/W 공통)
# ---------------------------------------------------------------------------
def expiries(days=SOON_DAYS, base=None):
    """앞으로 days일 안에 끝나는 것과 이미 끝난 것.

    - 라이선스: 구독 사용 기간 종료(만료 = 사용 불가), 영구 유지보수 종료(지원만 끝남). 폐기 제외.
    - 워런티: S/N별 가장 늦은 종료일.
    - 모델 EOL·EOSL: 발표된 날짜. 이미 지난 EOL은 빼고, 지난 EOSL은 그 모델을 쓰는 장비가 있을 때만.
    """
    from catalog.models import ModelLifecycle
    from .models import License, WarrantyPeriod
    base = base or today()
    limit = base + datetime.timedelta(days=days)
    items = []
    for d in licenses_with_rows(License.objects.filter(retired=False)):
        if not d['end']:
            continue
        end = datetime.date.fromisoformat(d['end'])
        if end > limit:
            continue
        sub = d['kind'] == 'subscription'
        items.append({
            'type': 'license', 'what': '구독 만료' if sub else '유지보수 종료',
            'severity': 'high' if sub else 'mid', 'date': d['end'], 'days_left': d['days_left'], 'step': _step(d['days_left']),
            'title': ' '.join(x for x in (d['product_name'], d['version'], d['edition']) if x),
            'target': d['name'] or d['pjt_code'] or d['customer'], 'detail': f"{d['quantity']} {d['basis_label']}",
            'id': d['id'],
        })
    for w in warranty_summary(WarrantyPeriod.objects.select_related('created_by')):
        end = datetime.date.fromisoformat(w['end'])
        if end > limit:
            continue
        items.append({
            'type': 'warranty', 'what': '워런티 종료', 'severity': 'mid', 'date': w['end'], 'days_left': w['days_left'],
            'step': w['step'], 'title': ' '.join(x for x in (w['maker'], w['model_name']) if x) or '장비',
            'target': w['hostname'] or w['serial_number'], 'detail': f"S/N {w['serial_number']}", 'id': w['serial_number'],
        })
    models_ = [m for m in ModelLifecycle.objects.select_related('successor')
               if (m.eol_date and m.eol_date <= limit) or (m.eosl_date and m.eosl_date <= limit)]
    impact = impact_counts(models_)
    for m in models_:
        for what, d, sev in (('EOSL (지원 종료)', m.eosl_date, 'high'), ('EOL (판매 종료)', m.eol_date, 'low')):
            if not d or d > limit:
                continue
            if d < base and (sev == 'low' or not impact[m.id]):
                continue      # 지난 EOL은 빼고, 지난 EOSL은 쓰는 장비가 있을 때만
            left = _days_left(d, base)
            items.append({
                'type': 'model', 'what': what, 'severity': sev, 'date': _iso(d), 'days_left': left, 'step': _step(left),
                'title': f'{m.maker} {m.model}', 'target': f'사용 장비 {impact[m.id]}대',
                'detail': f'대체: {m.successor}' if m.successor else '', 'id': m.id, 'impact': impact[m.id],
            })
    items.sort(key=lambda x: (x['date'], x['type']))
    return items
