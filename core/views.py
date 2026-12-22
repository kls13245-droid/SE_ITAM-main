import json
from urllib.parse import quote

from django.http import HttpResponse, JsonResponse

from assets.views import api, error
from .models import CustomerCode, MondaySync, PjtCode, ProductVersion, SiteOffice
from .fileimport import KINDS, import_file, template_xlsx
from .monday import customer_board_id, is_configured, pjt_board_id, pjt_groups, product_board_id, site_map, sync_all


def _dt(v):
    return v.isoformat() if v else None


def office_map():
    """사이트 코드(대문자) → [{name, description}] (사업장 표에서)."""
    m = {}
    for name, site, desc in SiteOffice.objects.filter(is_active=True).exclude(site='').values_list('code', 'site', 'description'):
        m.setdefault(site.upper(), []).append({'name': name, 'description': desc})
    return m


def pjt_dict(p, sites_by_code, offices=None):
    """sites_by_code: 고객사+라인 → 사이트 목록 (고객사 코드 표에서). 하나면 그 사이트, 여러 개면 모두 보여 준다.
    offices: 사이트 코드 → 사업장 목록 (사업장 표에서). 찾은 사이트의 사업장 이름·설명을 붙인다."""
    sites = sites_by_code.get(p.customer_line.upper(), []) if p.customer else []
    offices = offices or {}
    return {
        'id': p.id, 'monday_item_id': p.monday_item_id, 'code': p.code, 'raw_name': p.raw_name,
        'sales_year': p.sales_year, 'customer': p.customer, 'line': p.line, 'customer_line': p.customer_line,
        'site': sites[0] if len(sites) == 1 else '', 'sites': sites,
        'site_status': 'none' if not sites else ('ok' if len(sites) == 1 else 'multi'),
        'site_offices': [o for s in sites for o in offices.get(s.upper(), [])],
        'product': p.product, 'version': p.version, 'suffix': p.suffix,
        'monday_group': p.monday_group, 'code_type': p.code_type, 'monday_status': p.monday_status,
        'monday_year': p.monday_year, 'monday_updated_at': _dt(p.monday_updated_at),
        'issues': p.issues, 'is_active': p.is_active, 'synced_at': _dt(p.synced_at),
    }


def customer_dict(c, used):
    return {
        'id': c.id, 'monday_item_id': c.monday_item_id, 'code': c.code, 'raw_name': c.raw_name,
        'customer': c.customer, 'line': c.line, 'site': c.site, 'customer_group': c.customer_group,
        'description': c.description, 'issues': c.issues, 'is_active': c.is_active,
        'pjt_count': used.get(c.code.upper(), 0), 'synced_at': _dt(c.synced_at),
    }


def sync_dict(s):
    if not s:
        return None
    return {
        'id': s.id, 'kind': s.kind, 'started_at': _dt(s.started_at), 'started_by': s.started_by.username if s.started_by else '',
        'ok': s.ok, 'total': s.total, 'created': s.created, 'updated': s.updated,
        'deactivated': s.deactivated, 'with_issues': s.with_issues, 'message': s.message,
    }


def _last(kind, ok=None):
    qs = MondaySync.objects.filter(kind=kind).select_related('started_by')
    return sync_dict((qs.filter(ok=True) if ok else qs).first())


def _is_admin(user):
    return user.is_staff or user.is_superuser


def _active(request, qs):
    return qs.filter(is_active=True) if request.GET.get('active', '1') == '1' else qs


@api('GET')
def pjt_codes(request):
    """PJT 코드 목록 (사이트는 고객사 코드 표에서 찾아 붙임) + 보드별 마지막 가져오기 기록."""
    sites, offices = site_map(), office_map()
    return JsonResponse({
        'codes': [pjt_dict(p, sites, offices) for p in _active(request, PjtCode.objects.all())],
        'last_sync': {k: _last(k) for k in ('pjt', 'cust', 'site')},
        'last_ok_sync': {k: _last(k, ok=True) for k in ('pjt', 'cust', 'site')},
        'board_id': pjt_board_id(), 'customer_board_id': customer_board_id(), 'groups': pjt_groups(),
        'configured': is_configured(), 'can_sync': _is_admin(request.user),
    })


@api('GET')
def global_search(request):
    """상단 전체 검색 (2026-12-09): 장애·유지보수 · ADB 심의 · 발주·납품 · 기준정보. 랙 장비·서버 현황은 화면에서 찾는다."""
    from .search import search
    return JsonResponse({'groups': search(request.GET.get('q'))})


@api('GET')
def pjt_search(request):
    """PJT 코드 자동 완성 (2026-12-09, 발주·납품 비교 새 프로젝트): ?q= 가 들어간 코드 20개.
    끝이 01 인 코드만 (51 등 내부 구분 빼고), monday에서 지워진 것도 빼고, 같은 코드는 한 번만.
    앞부분이 맞는 것 → 최근 연도 순.
    ?all=1 이면 끝자리와 관계없이 (51 유지보수 등 포함) — S/W 라이선스 PJT 연결용 (2026-12-09)."""
    q = (request.GET.get('q') or '').strip()
    if not q:
        return JsonResponse({'codes': []})
    from django.db.models import Q
    base = PjtCode.objects.filter(is_active=True) if request.GET.get('all') == '1' else PjtCode.main_codes()
    qs = base.filter(Q(code__icontains=q) | Q(raw_name__icontains=q))
    sites, seen, out = site_map(), set(), []
    for p in sorted(qs[:500], key=lambda p: (not p.code.upper().startswith(q.upper()), -int(p.sales_year or 0), p.code)):
        key = p.code.upper()
        if key in seen:
            continue
        seen.add(key)
        found = sites.get(p.customer_line.upper(), []) if p.customer else []
        out.append({'code': p.code, 'sales_year': p.sales_year, 'customer': p.customer, 'line': p.line,
                    'product': p.product, 'site': ', '.join(found), 'monday_status': p.monday_status,
                    'monday_group': p.monday_group})
        if len(out) >= 20:
            break
    return JsonResponse({'codes': out})


@api('GET')
def customer_codes(request):
    """고객사 코드 목록 (monday '고객사 코드' 보드) + 이 코드를 쓰는 PJT 코드 수."""
    used = {}
    for cl in PjtCode.objects.filter(is_active=True).exclude(customer='').values_list('customer', 'line'):
        used[''.join(cl)] = used.get(''.join(cl), 0) + 1
    return JsonResponse({'codes': [customer_dict(c, used) for c in _active(request, CustomerCode.objects.all())]})


@api('GET')
def site_offices(request):
    """사업장 목록 (monday '사업장' 보드) + 그 사이트를 쓰는 PJT 코드 수."""
    sites = site_map()
    per_site = {}
    for p in PjtCode.objects.filter(is_active=True).exclude(customer=''):
        for s in sites.get(p.customer_line.upper(), []):
            per_site[s.upper()] = per_site.get(s.upper(), 0) + 1
    return JsonResponse({'offices': [{
        'id': o.id, 'monday_item_id': o.monday_item_id, 'name': o.code, 'site': o.site, 'description': o.description,
        'issues': o.issues, 'is_active': o.is_active, 'pjt_count': per_site.get(o.site.upper(), 0) if o.site else 0,
        'synced_at': _dt(o.synced_at),
    } for o in sorted(_active(request, SiteOffice.objects.all()), key=lambda o: (not o.site, o.site, o.code))]})


@api('GET')
def products(request):
    """미래로 제품·버전 목록 (monday '제품 버전' 보드) + 그 버전을 쓰는 PJT 코드 수.

    PJT 코드에는 있는데 제품 버전 보드에 없는 버전도 source='pjt' 줄로 더한다 (저장하지 않음).
    보드에서 사라진 제품이라도 같은 버전이면 'PJT 코드에만 있음'으로 보여 준다.
    """
    used = {}
    for key in PjtCode.objects.filter(is_active=True).exclude(product='').values_list('product', 'version'):
        used[key] = used.get(key, 0) + 1
    rows = [{
        'id': p.id, 'source': 'monday', 'code': p.code, 'product': p.product, 'version': p.version, 'name': p.name,
        'family': p.family, 'status': p.status, 'base_version': p.base_version, 'description': p.description,
        'issues': p.issues, 'is_active': p.is_active, 'pjt_count': used.get((p.product, p.version), 0),
    } for p in _active(request, ProductVersion.objects.all())]
    known = set(ProductVersion.objects.filter(is_active=True).values_list('product', 'version'))
    rows += [{
        'id': f'pjt:{product}{version}', 'source': 'pjt', 'code': f'{product}{version}', 'product': product,
        'version': version, 'name': '', 'family': '', 'status': '', 'base_version': '', 'description': '',
        'issues': [], 'is_active': True, 'pjt_count': n,
    } for (product, version), n in used.items() if (product, version) not in known]
    rows.sort(key=lambda r: (r['product'], r['version'], r['code']))
    return JsonResponse({'products': rows, 'board_id': product_board_id(), 'last_sync': _last('prod'),
                         'last_ok_sync': _last('prod', ok=True), 'configured': is_configured(),
                         'can_sync': _is_admin(request.user)})


@api('POST')
def pjt_codes_sync(request):
    """관리자만: monday '고객사 코드'·'프로젝트 코드'·'제품 버전' 보드에서 지금 가져온다."""
    if not _is_admin(request.user):
        return error('관리자만 monday에서 가져올 수 있습니다.', 403)
    logs = sync_all(user=request.user)
    result = {log.kind: sync_dict(log) for log in logs}
    failed = [log for log in logs if not log.ok]
    if len(failed) == len(logs):
        return error(failed[0].message, 502, sync=result)
    return JsonResponse({'sync': result})


@api('POST')
def import_codes(request, kind):
    """관리자만: monday에서 내보낸 엑셀(또는 CSV)로 PJT 코드·고객사 코드 넣기.

    form: file, apply(0/1, 0이면 검사 결과만), groups(JSON 목록, PJT만), deactivate(0/1: 파일에 없는 코드 사라짐 처리)
    """
    if not _is_admin(request.user):
        return error('관리자만 엑셀로 넣을 수 있습니다.', 403)
    if kind not in KINDS:
        return error('대상이 올바르지 않습니다.', 404)
    upload = request.FILES.get('file')
    if not upload:
        return error('파일을 골라 주세요.')
    groups = request.POST.get('groups')
    groups = json.loads(groups) if groups else None
    if groups is not None and not (isinstance(groups, list) and all(isinstance(g, str) for g in groups)):
        return error('그룹 목록 형식이 올바르지 않습니다.')
    result = import_file(kind, upload.read(), upload.name, user=request.user, groups=groups,
                         deactivate_missing=request.POST.get('deactivate') == '1', apply=request.POST.get('apply') == '1')
    return JsonResponse(result)


@api('GET')
def import_template(request, kind):
    """직접 작성용 엑셀 양식."""
    if kind not in KINDS:
        return error('대상이 올바르지 않습니다.', 404)
    res = HttpResponse(template_xlsx(kind), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    res['Content-Disposition'] = f"attachment; filename*=UTF-8''{quote(KINDS[kind]['label'] + '_양식.xlsx')}"
    return res
