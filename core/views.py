from django.http import JsonResponse

from assets.views import api, error
from .models import CustomerCode, MondaySync, PjtCode
from .monday import customer_board_id, is_configured, pjt_board_id, pjt_groups, site_map, sync_all


def _dt(v):
    return v.isoformat() if v else None


def pjt_dict(p, sites_by_code):
    """sites_by_code: 고객사+라인 → 사이트 목록 (고객사 코드 표에서). 하나면 그 사이트, 여러 개면 모두 보여 준다."""
    sites = sites_by_code.get(p.customer_line.upper(), []) if p.customer else []
    return {
        'id': p.id, 'monday_item_id': p.monday_item_id, 'code': p.code, 'raw_name': p.raw_name,
        'sales_year': p.sales_year, 'customer': p.customer, 'line': p.line, 'customer_line': p.customer_line,
        'site': sites[0] if len(sites) == 1 else '', 'sites': sites,
        'site_status': 'none' if not sites else ('ok' if len(sites) == 1 else 'multi'),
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
    sites = site_map()
    return JsonResponse({
        'codes': [pjt_dict(p, sites) for p in _active(request, PjtCode.objects.all())],
        'last_sync': {'pjt': _last('pjt'), 'cust': _last('cust')},
        'last_ok_sync': {'pjt': _last('pjt', ok=True), 'cust': _last('cust', ok=True)},
        'board_id': pjt_board_id(), 'customer_board_id': customer_board_id(), 'groups': pjt_groups(),
        'configured': is_configured(), 'can_sync': _is_admin(request.user),
    })


@api('GET')
def customer_codes(request):
    """고객사 코드 목록 (monday '고객사 코드' 보드) + 이 코드를 쓰는 PJT 코드 수."""
    used = {}
    for cl in PjtCode.objects.filter(is_active=True).exclude(customer='').values_list('customer', 'line'):
        used[''.join(cl)] = used.get(''.join(cl), 0) + 1
    return JsonResponse({'codes': [customer_dict(c, used) for c in _active(request, CustomerCode.objects.all())]})


@api('POST')
def pjt_codes_sync(request):
    """관리자만: monday '고객사 코드'·'프로젝트 코드' 보드에서 지금 가져온다."""
    if not _is_admin(request.user):
        return error('관리자만 monday에서 가져올 수 있습니다.', 403)
    logs = sync_all(user=request.user)
    result = {log.kind: sync_dict(log) for log in logs}
    failed = [log for log in logs if not log.ok]
    if len(failed) == len(logs):
        return error(failed[0].message, 502, sync=result)
    return JsonResponse({'sync': result})
