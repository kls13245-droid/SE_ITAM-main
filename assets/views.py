import re
import json
from functools import wraps

from django.utils import timezone
from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.csrf import ensure_csrf_cookie

from catalog.spec_norm import check_note
from .pm import pm_info, set_target
from .models import Building, Campus, FieldAsset, PMRecord, Rack, ServerAsset, UserSetting
from .services import (
    ValidationError, clean_field_asset, clean_health, field_template_csv, import_field_assets, parse_csv,
    place_field_assets, rack_link, rack_servers_by_field_asset, refresh_asset_pm, sync_rack_server, undo_asset_pm,
    template_csv, to_int, validate_import, validate_server_payload, _parse_date, ip_warnings,
    move_check, rack_label, guess_size_u, linked_field_asset, linked_rack_servers, delete_with_reason,
    ensure_field_asset,
)
from .services import move_server as move_server_to

SERVER_FIELDS = ('id', 'hostname', 'start_u', 'size_u', 'status', 'model_name',
                 'setup_year', 'description', 'specs', 'os_version', 'serial_number', 'field_asset_id')


def error(message, status=400, **extra):
    return JsonResponse({'error': message, **extra}, status=status)


def api(*methods, auth=True):
    """API 공통 처리: 로그인 확인, HTTP 메서드 확인, 흔한 예외를 JSON 오류로 변환.

    CSRF는 Django 미들웨어가 검사한다 (프론트는 X-CSRFToken 헤더로 토큰을 보냄).
    """
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if auth and not request.user.is_authenticated:
                return error('로그인이 필요합니다.', 401)
            if methods and request.method not in methods:
                return error('잘못된 요청입니다.', 405)
            try:
                return view(request, *args, **kwargs)
            except ObjectDoesNotExist:
                return error('대상을 찾을 수 없습니다. 다른 사용자가 먼저 삭제했을 수 있습니다. 새로고침해 주세요.', 404)
            except ValidationError as e:
                return error(str(e), 400)
            except AdminConfirmError as e:
                return error(str(e), 403, admin_required=True)
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
                return error(f'요청 형식이 올바르지 않습니다: {e}', 400)
        return wrapped
    return decorator


def body(request):
    return json.loads(request.body or b'{}')


class AdminConfirmError(Exception):
    pass


ADMIN_FAIL_LIMIT = 5        # 연속 실패 허용 횟수
ADMIN_LOCK_SECONDS = 300    # 초과 시 잠금 시간


def require_admin_confirm(request, action='삭제'):
    """삭제 전에 관리자(staff) 아이디/비밀번호를 다시 확인한다. 실패하면 AdminConfirmError.

    로그인한 사람이 관리자가 아니어도, 관리자가 옆에서 자기 계정으로 입력하면 삭제할 수 있다.
    비밀번호를 연속으로 틀리면 잠시 막는다.
    action: 안내 문구의 동작 이름 (삭제가 아닌 관리자 확인, 예: '변경')
    """
    from django.core.cache import cache
    data = body(request)
    username = (data.get('admin_username') or '').strip()
    password = data.get('admin_password') or ''
    if not username or not password:
        raise AdminConfirmError(f'{action}하려면 관리자 아이디와 비밀번호를 입력해 주세요.')
    key = f'admin-confirm-fail:{request.user.id}'
    if cache.get(key, 0) >= ADMIN_FAIL_LIMIT:
        raise AdminConfirmError(f'비밀번호를 여러 번 틀려 5분 동안 {action}할 수 없습니다.')
    admin = authenticate(request, username=username, password=password)
    if admin is None:
        cache.set(key, cache.get(key, 0) + 1, ADMIN_LOCK_SECONDS)
        raise AdminConfirmError('관리자 아이디 또는 비밀번호가 틀렸습니다.')
    if not (admin.is_staff or admin.is_superuser):
        raise AdminConfirmError(f'{admin.username} 계정은 관리자 권한이 없습니다.')
    cache.delete(key)
    return admin


def server_dict(server):
    return {f: getattr(server, f) for f in SERVER_FIELDS}


# ---------------------------------------------------------------------------
# 인증
# ---------------------------------------------------------------------------
@ensure_csrf_cookie
@api('GET', auth=False)
def api_csrf(request):
    """프론트가 처음 뜰 때 CSRF 토큰을 받아 가는 용도."""
    return JsonResponse({'csrf_token': get_token(request)})


@api('POST', auth=False)
def api_login(request):
    data = body(request)
    user = authenticate(username=data.get('username'), password=data.get('password'))
    if user is None:
        return error('아이디 또는 비밀번호가 틀렸습니다.', 401)
    login(request, user)
    # 로그인하면 CSRF 토큰이 새로 바뀌므로 새 토큰을 함께 돌려준다
    return JsonResponse({'success': True, 'username': user.username, 'is_admin': user.is_staff or user.is_superuser,
                         'csrf_token': get_token(request)})


@api('POST', auth=False)
def api_logout(request):
    logout(request)
    return JsonResponse({'success': True})


@api('GET', auth=False)
def api_me(request):
    if request.user.is_authenticated:
        u = request.user
        return JsonResponse({'authenticated': True, 'username': u.username, 'is_admin': u.is_staff or u.is_superuser})
    return JsonResponse({'authenticated': False}, status=401)


SIDEBAR_MAX_GROUPS = 30
SIDEBAR_MAX_ITEMS = 50


def clean_sidebar(value):
    """사이드바 배치: {'groups': [{'name': '그룹명', 'items': ['field', ...]}, ...]}"""
    groups = (value or {}).get('groups')
    if not isinstance(groups, list) or len(groups) > SIDEBAR_MAX_GROUPS:
        raise ValidationError(f'그룹은 {SIDEBAR_MAX_GROUPS}개까지 만들 수 있습니다.')
    out, seen = [], set()
    for g in groups:
        name = str((g or {}).get('name') or '').strip()[:40]
        items = []
        for i in (g or {}).get('items') or []:
            i = str(i)[:30]
            if i and i not in seen:
                seen.add(i)
                items.append(i)
        out.append({'name': name, 'items': items})
    if len(seen) > SIDEBAR_MAX_ITEMS:
        raise ValidationError('메뉴가 너무 많습니다.')
    return {'groups': out}


@api('GET', 'PUT', 'DELETE')
def my_sidebar(request):
    """내 사이드바 메뉴 배치. 저장한 적이 없으면 layout=None (화면이 기본 배치를 씀)"""
    from django.db.utils import OperationalError, ProgrammingError
    try:
        if request.method == 'PUT':
            value = clean_sidebar(body(request).get('layout'))
            UserSetting.objects.update_or_create(user=request.user, key='sidebar', defaults={'value': value})
            return JsonResponse({'layout': value})
        if request.method == 'DELETE':
            UserSetting.objects.filter(user=request.user, key='sidebar').delete()
            return JsonResponse({'layout': None})
        s = UserSetting.objects.filter(user=request.user, key='sidebar').first()
        return JsonResponse({'layout': s.value if s else None})
    except (OperationalError, ProgrammingError):
        # 업데이트 후 migrate를 안 한 서버: 저장할 표가 없다
        return error('사이드바 설정을 저장할 표가 아직 없습니다. 서버에서 python manage.py migrate 를 실행한 뒤 다시 시도해 주세요.', 503)


# ---------------------------------------------------------------------------
# 조회
# ---------------------------------------------------------------------------
@api('GET')
def api_site_data(request):
    # 예전에는 랙마다 쿼리를 따로 보내 장비가 많아지면 느려졌다. 4개 쿼리로 한 번에 읽는다.
    campuses = Campus.objects.prefetch_related(
        Prefetch('buildings', queryset=Building.objects.order_by('id')),
        Prefetch('buildings__racks', queryset=Rack.objects.order_by('id')),
        Prefetch('buildings__racks__servers', queryset=ServerAsset.objects.order_by('id')),
    ).order_by('id')
    data = [{
        'id': c.id, 'name': c.name, 'region': c.region,
        'buildings': [{
            'id': b.id, 'name': b.name,
            'racks': [{
                'id': r.id, 'name': r.name, 'location': r.location, 'total_u_space': r.total_u_space,
                'floor': r.floor, 'room': r.room, 'x': r.x, 'y': r.y,
                'servers': [server_dict(s) for s in r.servers.all()],
            } for r in b.racks.all()],
        } for b in c.buildings.all()],
    } for c in campuses]
    return JsonResponse(data, safe=False)


# ---------------------------------------------------------------------------
# 캠퍼스 / 건물 / 랙
# ---------------------------------------------------------------------------
def _name(data):
    name = (data.get('name') or '').strip()
    if not name:
        raise ValidationError('이름을 입력해 주세요.')
    return name


def _region(data, required=False):
    """캠퍼스 지역: 국내·미국·중국 (없으면 None — 바꾸지 않음)"""
    if 'region' not in data:
        return None
    v = str(data.get('region') or '').strip()
    if v and v not in dict(Campus.REGIONS):
        raise ValidationError('지역은 국내·미국·중국 중에서 골라 주세요.')
    return v


@api('POST')
def add_campus(request):
    """캠퍼스 추가 {name, region} — 기준표에 없는 캠퍼스는 지역(국내·미국·중국)을 골라야 사이트 현황 그 지역 아래에 보임"""
    data = body(request)
    campus = Campus.objects.create(name=_name(data), region=_region(data) or '')
    return JsonResponse({'id': campus.id, 'name': campus.name, 'region': campus.region, 'buildings': []})


@api('PUT')
def update_campus(request, campus_id):
    """캠퍼스 이름·지역 수정 {name?, region?} — 미분류 캠퍼스에 지역만 정할 때는 region 만 보냄"""
    campus = Campus.objects.get(id=campus_id)
    data = body(request)
    if 'name' in data or 'region' not in data:
        campus.name = _name(data)
    region = _region(data)
    if region is not None:
        campus.region = region
    campus.save()
    return JsonResponse({'id': campus.id, 'name': campus.name, 'region': campus.region})


@api('DELETE')
def delete_campus(request, campus_id):
    campus = Campus.objects.get(id=campus_id)
    admin = require_admin_confirm(request)
    with transaction.atomic():
        servers = ServerAsset.objects.filter(rack__building__campus=campus)
        count = servers.count()
        servers.delete()  # 랙 FK가 SET_NULL이라 장비는 따로 지워야 함
        campus.delete()
    return JsonResponse({'message': 'Deleted', 'deleted_servers': count, 'approved_by': admin.username})


@api('POST')
def add_building(request):
    data = body(request)
    campus = Campus.objects.get(id=data['campus_id'])
    building = Building.objects.create(campus=campus, name=_name(data))
    return JsonResponse({'id': building.id, 'name': building.name, 'racks': []})


@api('PUT')
def update_building(request, building_id):
    building = Building.objects.get(id=building_id)
    building.name = _name(body(request))
    building.save()
    return JsonResponse({'id': building.id, 'name': building.name})


@api('DELETE')
def delete_building(request, building_id):
    building = Building.objects.get(id=building_id)
    admin = require_admin_confirm(request)
    with transaction.atomic():
        servers = ServerAsset.objects.filter(rack__building=building)
        count = servers.count()
        servers.delete()
        building.delete()
    return JsonResponse({'message': 'Deleted', 'deleted_servers': count, 'approved_by': admin.username})


def _rack_height(value, rack=None):
    total = to_int(value, '랙 높이(U)', required=True, minimum=1)
    if total > 60:
        raise ValidationError('랙 높이는 60U 이하로 입력해 주세요.')
    if rack:
        top = max((s.start_u + (s.size_u or 1) - 1 for s in rack.servers.all() if s.start_u), default=0)
        if top > total:
            raise ValidationError(f'U{top}까지 장비가 실장되어 있어 {total}U로 줄일 수 없습니다.')
    return total


RACK_PLACE = (('floor', 20, '층'), ('room', 50, '실·구역'), ('x', 10, 'X'), ('y', 10, 'Y'), ('location', 100, '상세 위치 메모'))
COORD_RE = re.compile(r'^[sS]?\d{1,6}$')


def clean_coord(v, label):
    """좌표 X·Y: 숫자(12) 또는 s숫자(s12). 띄어쓰기 빼고 s 는 소문자로"""
    v = re.sub(r'\s+', '', str(v or ''))
    if v and not COORD_RE.match(v):
        raise ValidationError(f'{label} 좌표는 숫자 또는 s숫자로 입력해 주세요. (예: 12, s12)')
    return v.lower()


def _rack_place(rack, data):
    """데이터센터 안 실제 위치 (2026-12-18 강민수): 보낸 칸만 바꿈"""
    for k, n, label in RACK_PLACE:
        if k in data:
            v = clean_coord(data.get(k), label) if k in ('x', 'y') else str(data.get(k) or '').strip()
            if len(v) > n:
                raise ValidationError(f'{label}은(는) {n}자까지 입력할 수 있습니다.')
            setattr(rack, k, v)


def _place_warnings(rack):
    """같은 건물·층·실·열·번호에 다른 랙이 있으면 알림 (저장은 됨)"""
    if not (rack.x and rack.y):
        return []
    dup = Rack.objects.filter(building_id=rack.building_id, floor__iexact=rack.floor, room__iexact=rack.room,
                              x__iexact=rack.x, y__iexact=rack.y).exclude(id=rack.id).first()
    return [f"같은 위치({rack_place_text(rack)})에 {dup.name} 랙이 이미 있습니다."] if dup else []


def rack_place_text(r):
    xy = ', '.join(b for b in (f"X : {r.x}" if r.x else '', f"Y : {r.y}" if r.y else '') if b)
    return ' · '.join(b for b in (r.floor, r.room, xy) if b)


def _rack_json(rack, **extra):
    return JsonResponse({'id': rack.id, 'name': rack.name, 'location': rack.location, 'total_u_space': rack.total_u_space,
                         'floor': rack.floor, 'room': rack.room, 'x': rack.x, 'y': rack.y,
                         'warnings': _place_warnings(rack), **extra})


@api('POST')
def add_rack(request):
    data = body(request)
    building = Building.objects.get(id=data['building_id'])
    rack = Rack(building=building, name=_name(data), total_u_space=_rack_height(data.get('total_u_space', 42)))
    _rack_place(rack, data)
    rack.save()
    return _rack_json(rack, servers=[])


@api('PUT')
def update_rack(request, rack_id):
    rack = Rack.objects.get(id=rack_id)
    data = body(request)
    if 'name' in data:
        rack.name = _name(data)
    _rack_place(rack, data)
    if 'total_u_space' in data:
        rack.total_u_space = _rack_height(data['total_u_space'], rack)
    rack.save()
    return _rack_json(rack)


@api('DELETE')
def delete_rack(request, rack_id):
    rack = Rack.objects.get(id=rack_id)
    admin = require_admin_confirm(request)
    with transaction.atomic():
        count = rack.servers.count()
        rack.servers.all().delete()
        rack.delete()
    return JsonResponse({'message': 'Deleted', 'deleted_servers': count, 'approved_by': admin.username})


# ---------------------------------------------------------------------------
# 장비
# ---------------------------------------------------------------------------
@api('POST')
def add_server(request):
    data = body(request)
    rack = Rack.objects.get(id=data['rack_id'])
    with transaction.atomic():
        Rack.objects.select_for_update().filter(id=rack.id).first()  # 동시에 같은 U에 넣는 것 방지
        clean = validate_server_payload(rack, data)
        server = ServerAsset.objects.create(
            rack=rack, model_name=data.get('model_name', ''),
            setup_year=data.get('setup_year', ''), description=data.get('description', ''),
            **clean,
        )
        how, fa = ensure_field_asset(server)  # H/W 현황에도 (2026-12-24)
    return JsonResponse({**server_dict(server), 'message': 'Success', 'warnings': ip_warnings(server.specs, server.id),
                         'field_asset': how and {'how': how, 'id': fa.id, 'hostname': fa.hostname, 'site_group': fa.site_group}})


@api('PUT')
def update_server(request, server_id):
    server = ServerAsset.objects.get(id=server_id)
    data = body(request)
    merged = {
        'hostname': data.get('hostname', server.hostname),
        'start_u': data.get('start_u', server.start_u),
        'size_u': data.get('size_u', server.size_u),
        'status': data.get('status', server.status),
        'model_name': data.get('model_name', server.model_name),
        'specs': data.get('specs', server.specs),
        'os_version': data.get('os_version', server.os_version),
    }
    # 화면은 OS 버전을 specs에 넣어 보내므로 specs 값이 있으면 그걸 우선한다
    if isinstance(merged['specs'], dict) and merged['specs'].get('os_version'):
        merged['os_version'] = merged['specs']['os_version']
    with transaction.atomic():
        Rack.objects.select_for_update().filter(id=server.rack_id).first()
        clean = validate_server_payload(server.rack, merged, exclude_id=server.id)
        # 후면 포트(specs.rear)는 후면 편집기만 고친다 — 장비 수정 창의 옛 specs로 덮이지 않게 (2026-12-15)
        if isinstance(clean.get('specs'), dict):
            if (server.specs or {}).get('rear') is not None:
                clean['specs']['rear'] = server.specs['rear']
                if (server.specs or {}).get('switch_ports') is not None:
                    clean['specs']['switch_ports'] = server.specs['switch_ports']
            else:
                clean['specs'].pop('rear', None)
        for k, v in clean.items():
            setattr(server, k, v)
        server.model_name = merged['model_name']
        server.setup_year = data.get('setup_year', server.setup_year)
        server.description = data.get('description', server.description)
        server.save()
        how, fa = ensure_field_asset(server)  # 예전에 연결 없이 추가된 장비도 수정할 때 H/W 현황에 (2026-12-24)
    return JsonResponse({**server_dict(server), 'message': 'Updated successfully',
                         'warnings': ip_warnings(server.specs, server.id),
                         'field_asset': how and {'how': how, 'id': fa.id, 'hostname': fa.hostname, 'site_group': fa.site_group}})


@api('POST')
def move_server(request, server_id):
    """랙 현황판 끌어 놓기 · 다른 곳으로 옮기기. {rack_id, start_u, dry_run}
    dry_run이면 검사 결과만 (problems, cross_building, field_asset: 지금·바뀔 단지·현장).
    다른 건물로 옮기면 연결된 서버 현황 기록의 단지·현장도 바뀐다."""
    server = ServerAsset.objects.select_related('rack__building__campus', 'field_asset').get(id=server_id)
    data = body(request)
    rack = Rack.objects.select_related('building__campus').get(id=data.get('rack_id'))
    start_u = to_int(data.get('start_u'), '시작 U', required=True, minimum=1)
    new_hostname = data.get('new_hostname')   # 중복이면 화면에서 새 이름을 받아 옮긴다 (랙 장비·서버 현황 이름 함께)
    new_hostname = None if new_hostname is None else str(new_hostname)
    if data.get('dry_run'):
        check = move_check(server, rack, start_u, new_hostname)
        check.pop('_plan', None)
        return JsonResponse(check)
    server, before, after, changed, renamed = move_server_to(server, rack, start_u, new_hostname)
    swapped = getattr(server, '_swapped', [])
    msg = f'{server.hostname}을(를) 옮겼습니다.'
    if swapped:
        msg += ' 자리 바꾸기: ' + ', '.join(f"{o['hostname']} → {o['to_u']}U" for o in swapped)
    return JsonResponse({'server': server_dict(server), 'from': before, 'to': after, 'renamed': renamed,
                         'field_asset_changed': changed, 'swapped': swapped, 'message': msg})


@api('POST')
def move_rack(request, rack_id):
    """사이트 현황 '옮기기' 창: 랙을 통째로 다른 건물로. {building_id, new_name, dry_run}
    new_name: 옮길 건물에 같은 이름 랙이 있으면 화면에서 받는 새 랙 이름 (없으면 이름 그대로)
    dry_run이면 검사 결과만 (problems, warnings, name_clash, name, servers, from, to, field_changes)."""
    from .services import move_rack as do_move, rack_move_check
    rack = Rack.objects.select_related('building__campus').get(id=rack_id)
    data = body(request)
    building = Building.objects.select_related('campus').get(id=to_int(data.get('building_id'), '건물', required=True, minimum=1))
    new_name = data.get('new_name')
    new_name = None if new_name is None else str(new_name)
    if data.get('dry_run'):
        check = rack_move_check(rack, building, new_name)
        check['field_changes'] = [{k: c[k] for k in ('hostname', 'from', 'to')} for c in check['field_changes']]
        return JsonResponse(check)
    old_name = rack.name
    rack, before, after, check = do_move(rack, building, new_name)
    renamed = f"{old_name} → {rack.name}" if rack.name != old_name else ''
    return JsonResponse({'rack': {'id': rack.id, 'name': rack.name, 'building_id': building.id},
                         'from': before, 'to': after, 'servers': check['servers'], 'renamed': renamed,
                         'field_changed': len(check['field_changes']),
                         'message': f"랙 {rack.name}을(를) {building.name}(으)로 옮겼습니다." + (f" (이름 {renamed})" if renamed else '')})


def _field_brief(a):
    return a and {'id': a.id, 'hostname': a.hostname, 'site_group': a.site_group, 'complex': a.complex}


@api('GET')
def server_delete_check(request, server_id):
    """랙 장비를 지우면 H/W 현황에서 함께 지워질 장비 (삭제 창 안내용) (2026-12-21)"""
    return JsonResponse({'field_asset': _field_brief(linked_field_asset(ServerAsset.objects.get(id=server_id)))})


@api('DELETE')
def delete_server(request, server_id):
    """랙 장비 삭제(자산 폐기). 연결된 H/W 현황 장비도 함께 지운다 (2026-12-21 강민수: 한쪽에서 지우면 다른 쪽에도 안 남게)"""
    server = ServerAsset.objects.get(id=server_id)
    admin = require_admin_confirm(request)
    with transaction.atomic():
        asset = linked_field_asset(server)
        brief = _field_brief(asset)
        delete_with_reason([server], f'사이트 현황에서 삭제 (승인: {admin.username})')
        if asset:
            delete_with_reason([asset], f'사이트 현황 랙에서 {server.hostname} 삭제 → 함께 삭제 (승인: {admin.username})')
    msg = '장비를 삭제했습니다.' + (f" H/W 현황의 {brief['hostname']}도 함께 삭제했습니다." if brief else '')
    return JsonResponse({'message': msg, 'approved_by': admin.username, 'field_asset_deleted': brief})


# ---------------------------------------------------------------------------
# CSV 가져오기
# ---------------------------------------------------------------------------
@api('GET')
def import_template(request):
    resp = HttpResponse(template_csv(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = 'attachment; filename="rack_import_template.csv"'
    return resp


@api('POST')
def import_servers(request):
    """multipart: file, rack_id, mode=preview|commit

    preview: 검증 결과만 돌려준다 (저장 안 함)
    commit : 다시 검증한 뒤 오류 없는 행만 한 번에 저장한다
    """
    rack = Rack.objects.get(id=request.POST['rack_id'])
    upload = request.FILES.get('file')
    if not upload:
        raise ValidationError('CSV 파일을 선택해 주세요.')
    if upload.size > 2 * 1024 * 1024:
        raise ValidationError('파일이 너무 큽니다. (최대 2MB)')
    parsed, unknown = parse_csv(upload.read())
    mode = request.POST.get('mode', 'preview')

    with transaction.atomic():
        Rack.objects.select_for_update().filter(id=rack.id).first()
        results = validate_import(rack, parsed)
        valid = [r for r in results if not r['errors']]
        created = 0
        if mode == 'commit':
            for r in valid:
                ServerAsset.objects.create(rack=rack, **r['data'])
                created += 1

    return JsonResponse({
        'mode': mode,
        'rack': {'id': rack.id, 'name': rack.name, 'total_u_space': rack.total_u_space},
        'total': len(results),
        'valid': len(valid),
        'invalid': len(results) - len(valid),
        'created': created,
        'unknown_columns': unknown,
        'rows': [{k: v for k, v in r.items() if k != 'data'} for r in results],
    })


# ---------------------------------------------------------------------------
# 현장 장비 (PM) - 랙 실장도와 별도
# ---------------------------------------------------------------------------
FIELD_ASSET_FIELDS = ('id', 'monday_item_id', 'hostname', 'hw_type', 'site_group', 'complex', 'product', 'status',
                      'model_name', 'serial_number', 'ipmi_ip', 'public_ip', 'private_ip', 'ipmi_status',
                      'pm_date', 'pm_status', 'pm_basis', 'pm_cycle', 'pm_plan_date', 'warranty_end', 'health', 'note', 'imported_at',
                      'locally_modified')


def _open_incidents(ids=None):
    """장비별 진행 중 장애·유지보수 건 [{id, title, kind}] (2026-12-17: H/W 현황에 표시)"""
    from incidents.models import Incident
    qs = Incident.objects.filter(status__in=('IN_PROGRESS', 'WAIT', 'HOLD'), field_asset__isnull=False)
    if ids is not None:
        qs = qs.filter(field_asset_id__in=ids)
    out = {}
    for i in qs.order_by('-id').values('id', 'title', 'kind', 'field_asset_id'):
        out.setdefault(i.pop('field_asset_id'), []).append(i)
    return out


@api('GET')
def field_assets(request):
    items = list(FieldAsset.objects.values(*FIELD_ASSET_FIELDS))
    placed = rack_servers_by_field_asset()
    open_incs = _open_incidents()
    for i in items:
        i['rack'] = rack_link(placed.get(i['id']))
        i['open_incidents'] = open_incs.get(i['id'], [])
        i['pm'] = pm_info(i['pm_basis'], i['pm_cycle'], i['pm_date'], i['pm_plan_date'])
        i['size_u_guess'] = guess_size_u(i['model_name'])   # 직접 배치 창에서 차지할 높이 (2026-12-16)
        i['model_check'] = check_note(i['model_name'], i['hw_type'])   # 표준으로 못 맞춘 모델명 (2026-12-21)
    last = max((i['imported_at'] for i in items if i['imported_at']), default=None)
    unplaced = sum(1 for i in items if not i['rack'])
    return JsonResponse({'items': items, 'last_imported_at': last, 'unplaced': unplaced})


def field_asset_dict(asset):
    d = {f: getattr(asset, f) for f in FIELD_ASSET_FIELDS}
    d['rack'] = rack_link(rack_servers_by_field_asset({asset.id}).get(asset.id))
    d['open_incidents'] = _open_incidents({asset.id}).get(asset.id, [])
    d['pm'] = pm_info(asset.pm_basis, asset.pm_cycle, asset.pm_date, asset.pm_plan_date)
    d['size_u_guess'] = guess_size_u(asset.model_name)   # 직접 배치 창에서 차지할 높이 (2026-12-16)
    d['model_check'] = check_note(asset.model_name, asset.hw_type)
    return d


@api('POST')
def add_field_asset(request):
    asset = FieldAsset.objects.create(**clean_field_asset(body(request)))
    return JsonResponse(field_asset_dict(asset))


def pm_needs_check(*args):
    from incidents.sync import pm_needs_check as run
    return run(*args)


def _incident_sync():
    from incidents.sync import asset_changed, snapshot
    return asset_changed, snapshot


@api('PUT')
def update_field_asset(request, asset_id):
    asset_changed, snapshot = _incident_sync()
    asset = FieldAsset.objects.get(id=asset_id)
    before = snapshot(asset)
    for k, v in clean_field_asset(body(request), asset).items():
        setattr(asset, k, v)
    with transaction.atomic():
        asset.save()
        sync_rack_server(asset)  # 랙에 배치된 장비면 랙 쪽 값도 같이 바꾼다
        linked = asset_changed(asset, before, 'edit', request.user)   # 장애·유지보수 보고에 자동 등록/완료 (2026-12-17)
    return JsonResponse({**field_asset_dict(asset), 'incident_sync': linked})


# 여러 대를 한 번에 바꿀 수 있는 항목 (호스트명·S/N·IP처럼 장비마다 다른 값은 제외)
BULK_FIELDS = ('status', 'ipmi_status', 'warranty_end', 'site_group', 'complex', 'product', 'model_name', 'note', 'hw_type')
BULK_LIMIT = 500
# 장비별 표에서 줄마다 바꿀 수 있는 항목 (호스트명·IP 는 2026-12-24 강민수)
PER_ASSET_FIELDS = ('hostname', 'ipmi_ip', 'public_ip', 'private_ip', 'status', 'ipmi_status')


@api('POST')
def bulk_update_field_assets(request):
    """고른 장비 여러 대에 PM 점검 기록을 한꺼번에 넣고/넣거나 정보를 한꺼번에 바꾼다.

    body: {ids: [..], fields: {status: '가동', ...}, per_asset: {id: {hostname, ipmi_ip, public_ip, private_ip, status, ipmi_status, health: {disk: 'Fault'}}},
           pm: {pm_date, pm_status, worker, note, health: {cpu: '정상', ...}}}
      - fields: 보낸 항목만 고른 장비 모두 같은 값으로
      - per_asset: 장비마다 다른 상태·IPMI·부품 상태 (2026-12-17 강민수: 고른 장비마다 상태가 다를 수 있음)
      - pm.health: 보낸 부품만 그 값으로, 안 보낸 부품은 장비마다 지금 값(per_asset 로 바꾼 값 포함)
    부품이 Fault 가 되거나 상태가 문제 상태가 되면 장애·유지보수 보고에 자동 등록 (incidents/sync.py)
    전부 성공하거나 전부 취소된다.
    """
    asset_changed, snapshot = _incident_sync()
    data = body(request)
    ids = sorted({int(i) for i in data.get('ids') or []})
    if not ids:
        raise ValidationError('장비를 하나 이상 골라 주세요.')
    if len(ids) > BULK_LIMIT:
        raise ValidationError(f'한 번에 {BULK_LIMIT}대까지 바꿀 수 있습니다.')
    fields = data.get('fields') or {}
    bad = [k for k in fields if k not in BULK_FIELDS]
    if bad:
        raise ValidationError(f"한꺼번에 바꿀 수 없는 항목입니다: {', '.join(bad)}")
    pm = data.get('pm') or None
    per_asset = {}
    for k, v in (data.get('per_asset') or {}).items():
        try:
            per_asset[int(k)] = v or {}
        except (TypeError, ValueError):
            raise ValidationError('장비별 값이 올바르지 않습니다.')
    if any(set(v) - set(PER_ASSET_FIELDS) - {'health'} for v in per_asset.values()):
        raise ValidationError('장비별로는 호스트명·IP·상태·IPMI 상태·부품 상태만 바꿀 수 있습니다.')
    # 호스트명도 줄마다 고칠 수 있음 (2026-12-24 강민수). 빈 이름·한 번에 같은 이름 두 번은 막는다.
    new_names = {}
    for aid, v in per_asset.items():
        if 'hostname' in v:
            name = str(v['hostname'] or '').strip()
            if not name:
                raise ValidationError('호스트명은 비워 둘 수 없습니다.')
            v['hostname'] = name
            new_names.setdefault(name.upper(), []).append(aid)
    twice = [n for n, a in new_names.items() if len(a) > 1]
    if twice:
        raise ValidationError(f"같은 호스트명을 두 대에 넣을 수 없습니다: {', '.join(twice)}")
    if not fields and not pm and not per_asset:
        raise ValidationError('바꿀 내용이 없습니다.')

    assets = list(FieldAsset.objects.filter(id__in=ids))
    if len(assets) != len(ids):
        raise ValidationError('고른 장비 중 일부가 없어졌습니다. 새로고침 후 다시 골라 주세요.')

    if pm:
        pm_date = _parse_date(pm.get('pm_date'), '점검일')
        if not pm_date:
            raise ValidationError('점검일을 입력해 주세요.')
        pm_status = (pm.get('pm_status') or '완료').strip()
        if pm_status not in PMRecord.PM_STATUSES:
            raise ValidationError(f"점검 결과 값이 올바르지 않습니다: '{pm_status}'")
        part_values = {k: v for k, v in (pm.get('health') or {}).items() if v}
        unknown = [k for k in part_values if k not in FieldAsset.HEALTH_PARTS]
        if unknown:
            raise ValidationError(f"알 수 없는 부품: {', '.join(unknown)}")
        clean_health(part_values, FieldAsset.HEALTH_PARTS)  # 값 검사
        worker = (pm.get('worker') or request.user.username).strip()
        note = (pm.get('note') or '').strip()

    created, logged, closed = [], [], []
    with transaction.atomic():
        for asset in assets:
            before = snapshot(asset)
            mine = per_asset.get(asset.id, {})
            row_fields = {**fields, **{k: mine[k] for k in PER_ASSET_FIELDS if k in mine}}
            row_health = {k: v for k, v in (mine.get('health') or {}).items() if v}
            if any(k not in FieldAsset.HEALTH_PARTS for k in row_health):
                raise ValidationError(f"{asset.hostname}: 알 수 없는 부품")
            clean_health(row_health, FieldAsset.HEALTH_PARTS)
            if row_fields:
                for k, v in clean_field_asset(row_fields, asset).items():
                    setattr(asset, k, v)
            if row_health and not pm:   # PM 기록 없이 부품 상태만 바꿈
                asset.health = {**(asset.health or {}), **row_health}
                asset.locally_modified = True
            if row_fields or (row_health and not pm):
                asset.save()
                sync_rack_server(asset)
            if pm:
                health = {**(asset.health or {}), **part_values, **row_health}  # 고른 부품만 바꾸고 나머지는 그대로
                PMRecord.objects.create(asset=asset, pm_date=pm_date, pm_status=pm_status, health=health,
                                        worker=worker, note=note, created_by=request.user)
                refresh_asset_pm(asset)
            r = asset_changed(asset, before, 'pm' if pm else 'bulk', request.user)
            if pm:
                r = pm_needs_check(asset, pm_date, pm_status, note, r, request.user)
            created += [r['created']] if r['created'] else []
            logged += [r['logged']] if r['logged'] else []
            closed += r['closed']
    return JsonResponse({'updated': len(assets), 'items': [field_asset_dict(a) for a in assets],
                         'incident_sync': {'created': created, 'logged': logged, 'closed': closed}})


@api('POST')
def set_field_asset_pm_target(request):
    """PM 현황: 고른 장비의 PM 대상·일정 지정 (2026-12-29 박정식).
    body: {ids, basis: 'CONTRACT'|'SALES'|'' (비대상), cycle: MONTH|QUARTER|HALF|YEAR, plan_date} — 보낸 항목만 바꿈. 전부 되거나 전부 취소"""
    data = body(request)
    try:
        ids = sorted({int(i) for i in data.get('ids') or []})
    except (TypeError, ValueError):
        raise ValidationError('장비 목록이 올바르지 않습니다.')
    if not ids:
        raise ValidationError('장비를 하나 이상 골라 주세요.')
    if len(ids) > BULK_LIMIT:
        raise ValidationError(f'한 번에 {BULK_LIMIT}대까지 지정할 수 있습니다.')
    assets = list(FieldAsset.objects.filter(id__in=ids))
    if len(assets) != len(ids):
        raise ValidationError('고른 장비 중 일부가 없어졌습니다. 새로고침 후 다시 골라 주세요.')
    with transaction.atomic():
        set_target(assets, data, _parse_date)
    return JsonResponse({'updated': len(assets), 'items': [field_asset_dict(a) for a in assets]})


@api('POST')
def place_field_assets_view(request):
    """아직 랙에 없는 현장 장비를 랙에 임시 배치. mode=preview 이면 결과만 돌려준다."""
    preview = body(request).get('mode') == 'preview'
    return JsonResponse(place_field_assets(dry_run=preview))


@api('POST')
def bulk_delete_field_assets(request):
    """서버 현황에서 고른 장비 여러 대를 한꺼번에 삭제 (2026-12-16 강민수 요청).

    body: {ids: [..], dry_run, admin_username, admin_password}
      - dry_run: 지우지 않고 함께 영향받는 것만 센다 (관리자 확인 없이) — 삭제 창 경고 문구용
      - 실제 삭제는 장비 하나 지울 때와 같은 관리자 확인. 전부 지워지거나 전부 취소된다.
    함께: PM 점검 기록은 같이 삭제, 랙 장비(사이트 현황)·장애 보고·입고 장비는 남고 연결만 끊긴다.
    """
    from incidents.models import Incident
    data = body(request)
    try:
        ids = sorted({int(i) for i in data.get('ids') or []})
    except (TypeError, ValueError):
        raise ValidationError('장비 목록이 올바르지 않습니다.')
    if not ids:
        raise ValidationError('지울 장비를 하나 이상 골라 주세요.')
    if len(ids) > BULK_LIMIT:
        raise ValidationError(f'한 번에 {BULK_LIMIT}대까지 지울 수 있습니다.')
    assets = FieldAsset.objects.filter(id__in=ids)
    if assets.count() != len(ids):
        raise ValidationError('고른 장비 중 일부가 없어졌습니다. 새로고침 후 다시 골라 주세요.')
    racked = linked_rack_servers(assets)
    summary = {
        'count': len(ids),
        'pm_records': PMRecord.objects.filter(asset_id__in=ids).count(),
        'rack_servers': len(racked),
        'rack_server_names': [s.hostname for s in racked][:20],
        'incidents': Incident.objects.filter(field_asset_id__in=ids).count(),
    }
    if data.get('dry_run'):
        return JsonResponse(summary)
    admin = require_admin_confirm(request)
    with transaction.atomic():
        # 사이트 현황 랙의 같은 장비도 함께 삭제 (2026-12-21), PM 점검 기록은 함께 삭제, 장애 보고 연결은 비워짐
        delete_with_reason(racked, f'H/W 현황에서 삭제 → 함께 삭제 (승인: {admin.username})')
        delete_with_reason(list(assets), f'H/W 현황에서 삭제 (승인: {admin.username})')
    extra = f' 사이트 현황 랙의 장비 {len(racked)}대도 함께 삭제했습니다.' if racked else ''
    return JsonResponse({**summary, 'deleted': len(ids), 'approved_by': admin.username,
                         'message': f'서버 {len(ids)}대를 삭제했습니다.{extra}'})


@api('POST')
def place_field_assets_manual_view(request):
    """H/W 현황 장비를 고른 랙·U 에 직접 배치. body: {items: [{id, rack_id, start_u, size_u}], dry_run}
    dry_run 이면 검사만 (problems, items: 들어갈 이름·자리·메모). 문제가 있으면 하나도 넣지 않음."""
    from .services import place_field_assets_manual
    data = body(request)
    r = place_field_assets_manual(data.get('items') or [], dry_run=bool(data.get('dry_run')))
    if r['problems'] and not data.get('dry_run'):
        raise ValidationError(r['problems'][0] + (f" 외 {len(r['problems']) - 1}건" if len(r['problems']) > 1 else ''))
    return JsonResponse(r)


@api('DELETE')
def delete_field_asset(request, asset_id):
    """H/W 현황 장비 삭제. PM 점검 기록, 사이트 현황 랙의 같은 장비도 함께 삭제 (2026-12-21)"""
    asset = FieldAsset.objects.get(id=asset_id)
    admin = require_admin_confirm(request)
    with transaction.atomic():
        racked = linked_rack_servers([asset])
        delete_with_reason(racked, f'H/W 현황에서 {asset.hostname} 삭제 → 함께 삭제 (승인: {admin.username})')
        delete_with_reason([asset], f'H/W 현황에서 삭제 (승인: {admin.username})')
    extra = f' 사이트 현황 랙의 {", ".join(s.hostname for s in racked)}도 함께 삭제했습니다.' if racked else ''
    return JsonResponse({'message': '장비를 삭제했습니다.' + extra, 'approved_by': admin.username,
                         'rack_servers_deleted': len(racked)})


def pm_record_dict(r):
    return {'id': r.id, 'pm_date': r.pm_date, 'pm_status': r.pm_status, 'health': r.health,
            'worker': r.worker, 'note': r.note, 'created_at': r.created_at,
            'created_by': r.created_by.username if r.created_by else ''}


@api('GET', 'POST')
def field_asset_pm_records(request, asset_id):
    asset = FieldAsset.objects.get(id=asset_id)
    if request.method == 'POST':
        data = body(request)
        pm_date = _parse_date(data.get('pm_date'), '점검일')
        if not pm_date:
            raise ValidationError('점검일을 입력해 주세요.')
        status = (data.get('pm_status') or '완료').strip()
        if status not in PMRecord.PM_STATUSES:
            raise ValidationError(f"점검 결과 값이 올바르지 않습니다: '{status}'")
        asset_changed, snapshot = _incident_sync()
        before = snapshot(asset)
        with transaction.atomic():
            PMRecord.objects.create(
                asset=asset, pm_date=pm_date, pm_status=status,
                health=clean_health(data.get('health'), FieldAsset.HEALTH_PARTS),
                worker=(data.get('worker') or request.user.username).strip(),
                note=(data.get('note') or '').strip(), created_by=request.user,
            )
            refresh_asset_pm(asset)
            r = asset_changed(asset, before, 'pm', request.user)   # PM 후 불량이면 장애·유지보수 보고에 자동 등록
            pm_needs_check(asset, pm_date, status, (data.get('note') or '').strip(), r, request.user)
    return JsonResponse({
        'asset': field_asset_dict(asset),
        'records': [pm_record_dict(r) for r in asset.pm_records.select_related('created_by')],
    })


@api('DELETE')
def delete_pm_record(request, record_id):
    record = PMRecord.objects.select_related('asset').get(id=record_id)
    asset = record.asset
    with transaction.atomic():
        undo_asset_pm(asset, record)
        record.delete()
        refresh_asset_pm(asset)  # 남은 기록 중 최신 것을 다시 반영
    return JsonResponse({'asset': field_asset_dict(asset)})


@api('GET')
def field_assets_template(request):
    resp = HttpResponse(field_template_csv(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = 'attachment; filename="field_assets_template.csv"'
    return resp


@api('POST')
def import_field_assets_view(request):
    upload = request.FILES.get('file')
    if not upload:
        raise ValidationError('CSV 파일을 선택해 주세요.')
    if upload.size > 5 * 1024 * 1024:
        raise ValidationError('파일이 너무 큽니다. (최대 5MB)')
    return JsonResponse(import_field_assets(upload.read(), dry_run=request.POST.get('mode') == 'preview'))


@api('GET')
def get_server_history(request, server_id):
    try:
        server = ServerAsset.objects.get(id=server_id)
        
        # 1. DB 마이그레이션이 꼬여있으면 여기서 잡힙니다.
        try:
            histories = list(server.history.select_related('history_user').order_by('-history_date'))
        except Exception as db_err:
            return JsonResponse({'error': f"DB 구조 오류(마이그레이션 필요): {str(db_err)}"}, status=500)
        # 랙 이름은 이력에 나온 랙을 한 번에 읽어 둔다 (랙이 바뀐 줄마다 조회하지 않도록)
        rack_names = {r.id: rack_label(r) for r in Rack.objects.select_related('building__campus')
                      .filter(id__in={h.rack_id for h in histories if h.rack_id})}

        history_data = []
        for i in range(len(histories)):
            h = histories[i]
            changes = []

            if i + 1 < len(histories):
                prev_h = histories[i + 1]
                try:
                    # 2. JSON 비교 시 오류가 나면 통째로 갱신된 것으로 처리합니다.
                    delta = h.diff_against(prev_h)
                    for change in delta.changes:
                        if change.field == 'rack':
                            changes.append({'field': '랙', 'old': rack_names.get(change.old, str(change.old or '')),
                                            'new': rack_names.get(change.new, str(change.new or ''))})
                            continue
                        changes.append({
                            'field': change.field,
                            'old': str(change.old) if change.old else '',
                            'new': str(change.new) if change.new else ''
                        })
                except Exception:
                    changes.append({'field': '데이터 갱신', 'old': '이전 제원', 'new': '새로운 제원으로 변경됨'})
            else:
                changes.append({'field': '최초 등록', 'old': '', 'new': '신규 자산 생성'})

            user_name = 'System'
            try:
                if h.history_user:
                    user_name = h.history_user.username
            except:
                pass

            history_data.append({
                'date': timezone.localtime(h.history_date).strftime('%Y-%m-%d %H:%M:%S'),
                'user': user_name,
                'type': 'Created' if h.history_type == '+' else 'Updated' if h.history_type == '~' else 'Deleted',
                'changes': changes
            })
            
        return JsonResponse(history_data, safe=False)
    except ServerAsset.DoesNotExist:
        return JsonResponse({'error': '해당 장비를 찾을 수 없습니다.'}, status=404)
    except Exception as e:
        return JsonResponse({'error': f"서버 내부 오류: {str(e)}"}, status=500)
