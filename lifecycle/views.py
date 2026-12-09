"""수명 주기·S/W 관리대장 API (/api/lifecycle/...)

- 모델 수명 주기(EOL·EOSL): 목록·추가·수정(날짜를 바꾸면 사유 필수)·삭제(관리자 확인)·변경 이력·영향 장비
- S/W 라이선스: 목록·추가·수정·삭제(관리자 확인), 기간·할당 줄 추가·수정·삭제, 키 등록·보기(열람 기록)·삭제
- 워런티: S/N별 요약, 기간 줄 추가·수정·삭제
- 만료 관리: 앞으로 N일 안에 끝나는 것 + 이미 끝난 것
- monday 이관: 엑셀 검사·반영 (관리자), 서버 현황 워런티 종료 칸 옮기기 (관리자)
"""
import datetime
import json

from django.db.models import Q
from django.http import JsonResponse

from assets.services import ValidationError
from assets.views import api, body, error, require_admin_confirm
from catalog.models import ModelLifecycle, PartCode
from core.models import PjtCode

from . import crypto, importer
from .models import License, LicenseAllocation, LicenseKey, LicenseKeyAccess, LicensePeriod, WarrantyPeriod
from .services import (SOON_DAYS, device_models, expiries, impact_counts, license_dict, licenses_with_rows, model_dict,
                       model_matches, norm_model, warranty_summary)


def _is_admin(user):
    return user.is_staff or user.is_superuser


def _user(request):
    return request.user if request.user.is_authenticated else None


def _text(data, key, max_len, required=False, label=''):
    v = data.get(key)
    v = '' if v is None else str(v).strip()
    if required and not v:
        raise ValidationError(f'{label or key}을(를) 입력해 주세요.')
    if len(v) > max_len:
        raise ValidationError(f'{label or key}이(가) 너무 깁니다 ({max_len}자까지).')
    return v


def _date(data, key, required=False, label=''):
    v = data.get(key)
    if v in (None, ''):
        if required:
            raise ValidationError(f'{label or key}을(를) 입력해 주세요.')
        return None
    try:
        return datetime.date.fromisoformat(str(v)[:10])
    except ValueError:
        raise ValidationError(f'{label or key} 날짜 형식이 올바르지 않습니다 (YYYY-MM-DD).')


def _int(data, key, default=0, label=''):
    v = data.get(key, default)
    if v in (None, ''):
        return default
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValidationError(f'{label or key}은(는) 숫자로 입력해 주세요.')
    if n < 0:
        raise ValidationError(f'{label or key}은(는) 0 이상이어야 합니다.')
    return n


def _choice(data, key, choices, default=None, label=''):
    v = data.get(key, default)
    if v in (None, '') and default is not None:
        v = default
    keys = [c[0] for c in choices]
    if v not in keys:
        raise ValidationError(f'{label or key} 값이 올바르지 않습니다.')
    return v


def _range(start, end, start_label='시작일', end_label='종료일'):
    if start and end and start > end:
        raise ValidationError(f'{start_label}이 {end_label}보다 늦습니다.')


# ---------------------------------------------------------------------------
# 선택지
# ---------------------------------------------------------------------------
@api('GET')
def options(request):
    sw = PartCode.objects.filter(category='software').order_by('name', 'vendor')
    return JsonResponse({
        'model_categories': ModelLifecycle.CATEGORY_CHOICES, 'announce': ModelLifecycle.ANNOUNCE_CHOICES,
        'license_kinds': License.KIND_CHOICES, 'basis': License.BASIS_CHOICES, 'forms': License.FORM_CHOICES,
        'bound_forms': License.BOUND_FORMS, 'period_kinds': LicensePeriod.KIND_CHOICES,
        'period_reasons': LicensePeriod.REASON_CHOICES, 'alloc_targets': LicenseAllocation.TARGET_CHOICES,
        'warranty_reasons': WarrantyPeriod.REASON_CHOICES,
        'software_parts': [{'id': p.id, 'name': p.name, 'vendor': p.vendor, 'cis_code': p.cis_code} for p in sw],
        'warranty_parts': [{'id': p.id, 'name': p.name, 'vendor': p.vendor, 'cis_code': p.cis_code}
                           for p in PartCode.objects.filter(category='warranty').order_by('name', 'vendor')],
        'crypto_ready': crypto.is_configured(), 'is_admin': _is_admin(request.user), 'soon_days': SOON_DAYS,
    })


# ---------------------------------------------------------------------------
# 모델 수명 주기 (EOL·EOSL)
# ---------------------------------------------------------------------------
DATE_FIELDS = ('eol_date', 'eosl_date')


def _model_from(data, obj=None):
    obj = obj or ModelLifecycle()
    obj.category = _choice(data, 'category', ModelLifecycle.CATEGORY_CHOICES, label='분류')
    obj.maker = _text(data, 'maker', 50, True, '제조사')
    obj.model = _text(data, 'model', 150, True, '모델')
    obj.eol_date = _date(data, 'eol_date', label='EOL')
    obj.eosl_date = _date(data, 'eosl_date', label='EOSL')
    _range(obj.eol_date, obj.eosl_date, 'EOL', 'EOSL')
    obj.announce = _choice(data, 'announce', ModelLifecycle.ANNOUNCE_CHOICES,
                           default='announced' if (obj.eol_date or obj.eosl_date) else 'unknown', label='발표 상태')
    if (obj.eol_date or obj.eosl_date) and obj.announce != 'announced':
        obj.announce = 'announced'
    succ = data.get('successor_id')
    if succ in (None, ''):
        obj.successor = None
    else:
        target = ModelLifecycle.objects.get(pk=int(succ))
        if obj.pk and target.pk == obj.pk:
            raise ValidationError('자기 자신을 대체 모델로 고를 수 없습니다.')
        obj.successor = target
    obj.source = _text(data, 'source', 255, label='출처')
    obj.checked_on = _date(data, 'checked_on', label='확인일')
    obj.note = _text(data, 'note', 5000, label='메모')
    dup = ModelLifecycle.objects.filter(category=obj.category, maker__iexact=obj.maker, model__iexact=obj.model)
    if obj.pk:
        dup = dup.exclude(pk=obj.pk)
    if dup.exists():
        raise ValidationError(f'이미 있는 모델입니다: {obj.maker} {obj.model}')
    return obj


@api('GET', 'POST')
def models_(request):
    if request.method == 'POST':
        data = body(request)
        obj = _model_from(data)
        obj._change_reason = _text(data, 'reason', 200) or '새로 등록'
        obj.save()
        return JsonResponse({'model': model_dict(obj, impact_counts([obj])[obj.id])}, status=201)
    qs = ModelLifecycle.objects.select_related('successor')
    cat = request.GET.get('category')
    if cat:
        qs = qs.filter(category=cat)
    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(Q(maker__icontains=q) | Q(model__icontains=q) | Q(note__icontains=q))
    items = list(qs)
    impact = impact_counts(items)
    return JsonResponse({'models': [model_dict(m, impact[m.id]) for m in items],
                         'all': [{'id': m.id, 'label': f'{m.maker} {m.model}', 'category': m.category}
                                 for m in ModelLifecycle.objects.all()]})


@api('PUT', 'DELETE')
def model_detail(request, pk):
    obj = ModelLifecycle.objects.get(pk=pk)
    if request.method == 'DELETE':
        require_admin_confirm(request)
        obj.delete()
        return JsonResponse({'success': True})
    data = body(request)
    before = {f: getattr(obj, f) for f in DATE_FIELDS}
    _model_from(data, obj)
    reason = _text(data, 'reason', 200, label='변경 사유')
    if any(getattr(obj, f) != before[f] for f in DATE_FIELDS) and not reason:
        raise ValidationError('EOL·EOSL 날짜를 바꿀 때는 변경 사유를 적어 주세요 (예: 제조사 EOSL 연장 공지).')
    obj._change_reason = reason or '정보 수정'
    obj.save()
    return JsonResponse({'model': model_dict(obj, impact_counts([obj])[obj.id])})


@api('GET')
def model_history(request, pk):
    obj = ModelLifecycle.objects.get(pk=pk)
    out, prev = [], None
    hist = list(obj.history.select_related('history_user').order_by('history_date', 'history_id'))
    labels = {'eol_date': 'EOL', 'eosl_date': 'EOSL', 'announce': '발표 상태', 'successor_id': '대체 모델',
              'maker': '제조사', 'model': '모델', 'source': '출처', 'note': '메모'}
    for h in hist:
        changes = []
        if prev is not None:
            for f, label in labels.items():
                a, b = getattr(prev, f), getattr(h, f)
                if a != b:
                    if f == 'successor_id':
                        a = str(ModelLifecycle.objects.filter(pk=a).first() or '') if a else ''
                        b = str(ModelLifecycle.objects.filter(pk=b).first() or '') if b else ''
                    changes.append({'field': label, 'before': str(a or ''), 'after': str(b or '')})
        out.append({'at': h.history_date.isoformat(), 'type': h.history_type,
                    'user': h.history_user.username if h.history_user else '',
                    'reason': h.history_change_reason or '', 'changes': changes,
                    'eol_date': h.eol_date.isoformat() if h.eol_date else None,
                    'eosl_date': h.eosl_date.isoformat() if h.eosl_date else None})
        prev = h
    out.reverse()
    return JsonResponse({'history': out})


@api('GET')
def model_devices(request, pk):
    obj = ModelLifecycle.objects.get(pk=pk)
    key = norm_model(obj.model)
    rows = [{'hostname': h, 'serial_number': sn, 'where': w} for n, h, sn, w, tk in device_models() if model_matches(key, n, tk)]
    return JsonResponse({'devices': rows[:500], 'count': len(rows)})


# ---------------------------------------------------------------------------
# S/W 라이선스
# ---------------------------------------------------------------------------
def _license_from(data, obj=None):
    obj = obj or License()
    obj.kind = _choice(data, 'kind', License.KIND_CHOICES, label='유형')
    obj.name = _text(data, 'name', 150, label='관리 이름')
    pid = data.get('product_id')
    obj.product = PartCode.objects.get(pk=int(pid)) if pid not in (None, '') else None
    obj.product_name = _text(data, 'product_name', 200, label='제품명') or (obj.product.name if obj.product else '')
    if not obj.product_name:
        raise ValidationError('제품명을 입력하거나 CIS 품목을 골라 주세요.')
    obj.maker = _text(data, 'maker', 50, label='제조사')
    obj.version = _text(data, 'version', 50, label='버전')
    obj.edition = _text(data, 'edition', 80, label='에디션')
    obj.basis = _choice(data, 'basis', License.BASIS_CHOICES, default='core', label='수량 기준')
    obj.quantity = _int(data, 'quantity', 0, '수량')
    pjt = data.get('pjt_id')
    obj.pjt = PjtCode.objects.get(pk=int(pjt)) if pjt not in (None, '') else None
    code = _text(data, 'pjt_code', 60)
    if not obj.pjt and code:
        obj.pjt = PjtCode.objects.filter(is_active=True, code__iexact=code).first()
        if not obj.pjt:
            raise ValidationError(f'{code}은(는) 기준정보 PJT 코드에 없습니다. 목록에서 골라 주세요.')
    obj.customer = _text(data, 'customer', 100, label='고객사·현장')
    obj.supplier = _text(data, 'supplier', 100, label='공급사')
    if obj.kind == 'perpetual':
        obj.form = _choice(data, 'form', [('', '')] + License.FORM_CHOICES, default='', label='라이선스 형태')
        obj.certificate_no = _text(data, 'certificate_no', 150, label='증서 번호')
        obj.account_no = _text(data, 'account_no', 150, label='계약·계정 번호')
        obj.evidence = _text(data, 'evidence', 255, label='증빙 보관 위치')
        obj.purchased_on = _date(data, 'purchased_on', label='구매일')
    else:
        obj.form, obj.certificate_no, obj.purchased_on = '', '', None
        obj.account_no = _text(data, 'account_no', 150, label='계약·계정 번호')
        obj.evidence = _text(data, 'evidence', 255, label='증빙 보관 위치')
    obj.retired = bool(data.get('retired'))
    obj.note = _text(data, 'note', 5000, label='메모')
    return obj


def _license_full(lic):
    lic = License.objects.select_related('product', 'pjt').get(pk=lic.pk)
    return license_dict(lic, list(lic.periods.select_related('created_by')), list(lic.allocations.all()),
                        list(lic.keys.select_related('created_by')), detail=True)


def _period_from(data, lic, obj=None):
    obj = obj or LicensePeriod(license=lic)
    default_kind = 'use' if lic.kind == 'subscription' else 'support'
    obj.kind = _choice(data, 'kind', LicensePeriod.KIND_CHOICES, default=default_kind, label='구분')
    obj.start = _date(data, 'start', label='시작일')
    obj.end = _date(data, 'end', True, '종료일')
    _range(obj.start, obj.end)
    obj.contract_no = _text(data, 'contract_no', 150, label='계약 번호')
    obj.reason = _choice(data, 'reason', LicensePeriod.REASON_CHOICES, default='new', label='사유')
    obj.note = _text(data, 'note', 255, label='메모')
    return obj


@api('GET', 'POST')
def licenses(request):
    if request.method == 'POST':
        data = body(request)
        lic = _license_from(data)
        lic.created_by = _user(request)
        lic._change_reason = '새로 등록'
        lic.save()
        first = data.get('period')
        if isinstance(first, dict) and first.get('end'):
            p = _period_from(first, lic)
            p.created_by = _user(request)
            p.save()
        return JsonResponse({'license': _license_full(lic)}, status=201)
    qs = License.objects.all()
    kind = request.GET.get('kind')
    if kind in ('subscription', 'perpetual'):
        qs = qs.filter(kind=kind)
    if request.GET.get('retired') != '1':
        qs = qs.filter(retired=False)
    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(product_name__icontains=q) | Q(customer__icontains=q)
                       | Q(pjt__code__icontains=q) | Q(note__icontains=q) | Q(allocations__hostname__icontains=q)
                       | Q(allocations__serial_number__icontains=q)).distinct()
    return JsonResponse({'licenses': licenses_with_rows(qs)})


@api('GET', 'PUT', 'DELETE')
def license_detail(request, pk):
    lic = License.objects.get(pk=pk)
    if request.method == 'GET':
        return JsonResponse({'license': _license_full(lic)})
    if request.method == 'DELETE':
        require_admin_confirm(request)
        lic.delete()
        return JsonResponse({'success': True})
    data = body(request)
    _license_from(data, lic)
    lic._change_reason = _text(data, 'reason', 200) or '정보 수정'
    lic.save()
    return JsonResponse({'license': _license_full(lic)})


@api('POST')
def license_periods(request, pk):
    lic = License.objects.get(pk=pk)
    p = _period_from(body(request), lic)
    p.created_by = _user(request)
    p.save()
    return JsonResponse({'license': _license_full(lic)}, status=201)


@api('PUT', 'DELETE')
def period_detail(request, pk):
    p = LicensePeriod.objects.select_related('license').get(pk=pk)
    lic = p.license
    if request.method == 'DELETE':
        p.delete()
    else:
        _period_from(body(request), lic, p).save()
    return JsonResponse({'license': _license_full(lic)})


def _allocation_from(data, lic, obj=None):
    obj = obj or LicenseAllocation(license=lic)
    obj.target = _choice(data, 'target', LicenseAllocation.TARGET_CHOICES, default='device', label='대상')
    obj.serial_number = _text(data, 'serial_number', 100, label='S/N')
    obj.hostname = _text(data, 'hostname', 150, label='호스트명')
    if not (obj.serial_number or obj.hostname):
        raise ValidationError('장비 S/N이나 호스트명(VM 이름)을 입력해 주세요.')
    if lic.bound_to_device and not obj.serial_number:
        raise ValidationError(f'{lic.get_form_display()} 라이선스는 장비에 귀속되므로 장비 S/N이 꼭 있어야 합니다.')
    obj.quantity = _int(data, 'quantity', 1, '사용 수량')
    obj.installed_version = _text(data, 'installed_version', 50, label='설치 버전')
    obj.start = _date(data, 'start', label='설치일')
    obj.end = _date(data, 'end', label='해제일')
    _range(obj.start, obj.end, '설치일', '해제일')
    obj.note = _text(data, 'note', 255, label='메모')
    return obj


def _allocation_warnings(lic, alloc):
    """저장은 하되 알려 줄 것: 수량 초과, 장비 귀속 라이선스를 다른 장비로 옮김, 낮은 버전 설치."""
    warns = []
    allocs = list(lic.allocations.all())
    from .services import license_state
    st = license_state(lic, list(lic.periods.all()), allocs)
    if st['over']:
        warns.append(f"보유 수량 {lic.quantity}보다 많이 쓰고 있습니다 (사용 {st['used']}).")
    if lic.bound_to_device and alloc.serial_number:
        others = {a.serial_number.upper() for a in allocs if a.serial_number and a.pk != alloc.pk}
        if others - {alloc.serial_number.upper()}:
            warns.append(f'{lic.get_form_display()} 라이선스는 처음 설치한 장비에 귀속됩니다. '
                         f'다른 장비({", ".join(sorted(others))})에 쓴 기록이 있습니다 — 이동이 허용되는지 확인해 주세요.')
    if alloc.installed_version and lic.version and alloc.installed_version != lic.version:
        warns.append(f'설치 버전({alloc.installed_version})이 보유 버전({lic.version})과 다릅니다 '
                     '(다운그레이드 권리가 있는 제품인지 확인).')
    return warns


@api('POST')
def license_allocations(request, pk):
    lic = License.objects.get(pk=pk)
    a = _allocation_from(body(request), lic)
    a.save()
    return JsonResponse({'license': _license_full(lic), 'warnings': _allocation_warnings(lic, a)}, status=201)


@api('PUT', 'DELETE')
def allocation_detail(request, pk):
    a = LicenseAllocation.objects.select_related('license').get(pk=pk)
    lic = a.license
    if request.method == 'DELETE':
        a.delete()
        return JsonResponse({'license': _license_full(lic), 'warnings': []})
    _allocation_from(body(request), lic, a).save()
    return JsonResponse({'license': _license_full(lic), 'warnings': _allocation_warnings(lic, a)})


@api('POST')
def license_keys(request, pk):
    lic = License.objects.get(pk=pk)
    data = body(request)
    value = _text(data, 'key', 2000, True, '라이선스 키')
    label = _text(data, 'label', 100, label='구분')
    k = LicenseKey.objects.create(license=lic, label=label, secret=crypto.encrypt(value), hint=crypto.hint(value),
                                  created_by=_user(request))
    LicenseKeyAccess.objects.create(key=k, license=lic, key_label=f'{lic} · {label}'.strip(' ·'), action='create',
                                    user=_user(request))
    return JsonResponse({'license': _license_full(lic)}, status=201)


@api('POST')
def key_reveal(request, pk):
    """키 보기·복사 (로그인한 사용자 모두, 2026-12-09 결정). 누를 때마다 열람 기록을 남긴다."""
    k = LicenseKey.objects.select_related('license').get(pk=pk)
    action = body(request).get('action', 'view')
    if action not in ('view', 'copy'):
        raise ValidationError('동작이 올바르지 않습니다.')
    value = crypto.decrypt(k.secret)
    LicenseKeyAccess.objects.create(key=k, license=k.license, key_label=f'{k.license} · {k.label}'.strip(' ·'),
                                    action=action, user=_user(request))
    return JsonResponse({'key': value})


@api('DELETE')
def key_detail(request, pk):
    k = LicenseKey.objects.select_related('license').get(pk=pk)
    lic = k.license
    LicenseKeyAccess.objects.create(key=None, license=lic, key_label=f'{lic} · {k.label} (끝 {k.hint})'.strip(' ·'),
                                    action='delete', user=_user(request))
    k.delete()
    return JsonResponse({'license': _license_full(lic)})


@api('GET')
def key_log(request, pk):
    lic = License.objects.get(pk=pk)
    rows = LicenseKeyAccess.objects.filter(license=lic).select_related('user')[:200]
    return JsonResponse({'log': [{'at': r.at.isoformat(), 'action': r.action, 'action_label': r.get_action_display(),
                                  'user': r.user.username if r.user else '', 'key': r.key_label} for r in rows]})


# ---------------------------------------------------------------------------
# 워런티
# ---------------------------------------------------------------------------
def _warranty_from(data, obj=None):
    obj = obj or WarrantyPeriod()
    obj.serial_number = _text(data, 'serial_number', 100, True, '장비 S/N')
    obj.hostname = _text(data, 'hostname', 150, label='호스트명')
    obj.maker = _text(data, 'maker', 50, label='제조사')
    obj.model_name = _text(data, 'model_name', 150, label='모델')
    obj.start = _date(data, 'start', label='시작일')
    obj.end = _date(data, 'end', True, '종료일')
    _range(obj.start, obj.end)
    obj.grade = _text(data, 'grade', 100, label='등급')
    part = data.get('part_id')
    obj.part = PartCode.objects.get(pk=int(part)) if part not in (None, '') else None
    obj.contract_no = _text(data, 'contract_no', 150, label='계약 번호')
    obj.reason = _choice(data, 'reason', WarrantyPeriod.REASON_CHOICES, default='initial', label='사유')
    obj.note = _text(data, 'note', 255, label='메모')
    return obj


@api('GET', 'POST')
def warranties(request):
    if request.method == 'POST':
        w = _warranty_from(body(request))
        w.created_by = _user(request)
        w.save()
        return JsonResponse({'warranty': [s for s in warranty_summary(
            WarrantyPeriod.objects.filter(serial_number__iexact=w.serial_number).select_related('created_by'))][0]},
            status=201)
    qs = WarrantyPeriod.objects.select_related('created_by')
    q = (request.GET.get('q') or '').strip()
    if q:
        sns = WarrantyPeriod.objects.filter(Q(serial_number__icontains=q) | Q(hostname__icontains=q)
                                            | Q(model_name__icontains=q)).values_list('serial_number', flat=True)
        qs = qs.filter(serial_number__in=list(sns))
    return JsonResponse({'warranties': warranty_summary(qs)})


@api('PUT', 'DELETE')
def warranty_detail(request, pk):
    w = WarrantyPeriod.objects.get(pk=pk)
    if request.method == 'DELETE':
        w.delete()
        return JsonResponse({'success': True})
    _warranty_from(body(request), w).save()
    return JsonResponse({'success': True})


# ---------------------------------------------------------------------------
# 만료 관리
# ---------------------------------------------------------------------------
@api('GET')
def expiry_list(request):
    try:
        days = max(0, min(int(request.GET.get('days', SOON_DAYS)), 3650))
    except ValueError:
        days = SOON_DAYS
    items = expiries(days)
    counts = {'over': 0, 30: 0, 60: 0, 90: 0}
    for it in items:
        if it['step'] in counts:
            counts[it['step']] += 1
    return JsonResponse({'items': items, 'days': days, 'counts': {str(k): v for k, v in counts.items()}})


# ---------------------------------------------------------------------------
# monday 이관 (관리자)
# ---------------------------------------------------------------------------
@api('POST')
def import_file(request, kind):
    if not _is_admin(request.user):
        return error('관리자만 엑셀로 넣을 수 있습니다.', 403)
    if kind not in importer.LABEL:
        return error('대상이 올바르지 않습니다.', 404)
    upload = request.FILES.get('file')
    if not upload:
        return error('파일을 골라 주세요.')
    return JsonResponse(importer.import_file(kind, upload.read(), upload.name, apply=request.POST.get('apply') == '1',
                                             user=_user(request)))


@api('POST')
def import_field_warranty(request):
    if not _is_admin(request.user):
        return error('관리자만 옮길 수 있습니다.', 403)
    data = json.loads(request.body or b'{}')
    return JsonResponse(importer.seed_field_warranty(apply=bool(data.get('apply')), user=_user(request)))
