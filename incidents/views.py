from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import FileResponse, Http404, JsonResponse
from django.utils import timezone

from assets.models import FieldAsset
from assets.services import ValidationError, _parse_date
from assets.views import api, body, error, require_admin_confirm
from . import report
from .models import Incident, IncidentFile, IncidentLog, ReportBaseline, user_name
from .storage import EXTENSIONS, MAX_MB
from .sync import apply_incident

KINDS = dict(Incident.KIND_CHOICES)
STATUSES = dict(Incident.STATUS_CHOICES)
# 한글로 보내도 받아 준다
KIND_ALIASES = {**{v: k for k, v in KINDS.items()}, '유지보수': 'MAINT', 'PM': 'PM'}
STATUS_ALIASES = {**{v: k for k, v in STATUSES.items()}, '진행중': 'IN_PROGRESS'}


def _dt(v):
    return v.isoformat() if v else None


def log_dict(log):
    return {'id': log.id, 'date': _dt(log.date), 'text': log.text, 'level': log.level, 'order': log.order,
            'assignee': log.assignee or user_name(log.created_by),
            'created_by': log.created_by.username if log.created_by else '', 'created_at': _dt(log.created_at)}


def file_dict(f):
    return {'id': f.id, 'name': f.file_name, 'size': f.size, 'created_at': _dt(f.created_at),
            'created_by': f.created_by.username if f.created_by else ''}


def incident_dict(inc, logs=True):
    d = {
        'id': inc.id, 'kind': inc.kind, 'kind_label': KINDS.get(inc.kind, inc.kind), 'title': inc.title,
        'status': inc.status, 'status_label': STATUSES.get(inc.status, inc.status),
        'occurred_on': _dt(inc.occurred_on), 'action_on': _dt(inc.action_on), 'done_on': _dt(inc.done_on),
        **{f: getattr(inc, f) for f, _ in Incident.DETAIL_FIELDS}, **{f: getattr(inc, f) for f, _, _ in Incident.INTAKE_FIELDS},
        'checks': inc.checks or [], 'charge': inc.charge, 'due_on': _dt(inc.due_on),
        'received_on': _dt(inc.occurred_on if inc.kind == 'MAINT' else inc.received_on), 'asset_name': inc.asset_name,
        'field_asset_id': inc.field_asset_id,
        'field_asset': ({'id': inc.field_asset.id, 'hostname': inc.field_asset.hostname,
                         'site_group': inc.field_asset.site_group} if inc.field_asset_id else None),
        'hide_in_report': inc.hide_in_report,
        'cause': inc.cause, 'cause_label': dict(Incident.CAUSE_CHOICES).get(inc.cause, ''), 'parts': inc.parts or [],
        'auto_created': inc.auto_created,
        'asset_status': inc.field_asset.status if inc.field_asset_id else '',
        'created_by': inc.created_by.username if inc.created_by else '',
        'created_at': _dt(inc.created_at), 'updated_at': _dt(inc.updated_at),
    }
    d['logs'] = [log_dict(l) for l in inc.logs.all()]   # 목록에서도 펼쳐 볼 수 있게 함께 보낸다 (2026-12-30)
    if logs:
        d['files'] = [file_dict(f) for f in inc.files.select_related('created_by')]
        from reviews.quote_service import parts_state, quote_brief   # 이 건으로 받은 파츠 견적 (2026-12-22)
        d['part_quotes'] = [{'id': c.id, 'title': c.title, 'state': parts_state(c), **quote_brief(c)}
                            for c in inc.part_cases.prefetch_related('quote_rounds__quotes').order_by('id')]
    else:
        d['log_count'] = getattr(inc, 'log_count', None)
        d['last_log_date'] = _dt(getattr(inc, 'last_log_date', None))
        d['file_count'] = getattr(inc, 'file_count', None)
    return d


def _report_date(data):
    return _parse_date(str(data.get('date') or ''), '보고 기준') or timezone.localdate()


def clean_incident(data, partial=False, current=None):
    out = {}
    if 'kind' in data or not partial:
        kind = str(data.get('kind') or 'FAULT').strip()
        kind = KIND_ALIASES.get(kind, kind.upper())
        if kind not in KINDS:
            raise ValidationError(f"유형은 {', '.join(KINDS.values())} 중 하나여야 합니다.")
        out['kind'] = kind
    if 'title' in data or not partial:
        title = str(data.get('title') or '').strip()
        if not title:
            raise ValidationError('제목을 입력해 주세요.')
        if len(title) > 200:
            raise ValidationError('제목은 200자까지 쓸 수 있습니다.')
        out['title'] = title
    if 'status' in data or not partial:
        status = str(data.get('status') or 'IN_PROGRESS').strip()
        status = STATUS_ALIASES.get(status, status.upper())
        if status not in STATUSES:
            raise ValidationError(f"상태는 {', '.join(STATUSES.values())} 중 하나여야 합니다.")
        out['status'] = status
    first, second, third = Incident(kind=out.get('kind') or (current.kind if current else 'FAULT')).date_labels
    if 'occurred_on' in data or not partial:
        out['occurred_on'] = _parse_date(str(data.get('occurred_on') or ''), first) or timezone.localdate()
    if 'action_on' in data:
        out['action_on'] = _parse_date(str(data.get('action_on') or ''), second)
    for f, label, size in Incident.INTAKE_FIELDS:
        if f in data:
            out[f] = ' '.join(str(data.get(f) or '').split())
            if len(out[f]) > size:
                raise ValidationError(f'{label}은(는) {size}자까지 쓸 수 있습니다.')
    if 'pjt_code' in out:
        out['pjt_code'] = out['pjt_code'].upper()
    # 프로젝트 코드는 반드시 입력. 예전 건·자동 등록 건(코드 없음)은 다른 칸만 고칠 수 있게 두고, 넣은 코드를 비우는 것은 막는다
    if not out.get('pjt_code') and (not partial or ('pjt_code' in out and current and current.pjt_code)):
        raise ValidationError('프로젝트 코드를 입력해 주세요.')
    if 'charge' in data:
        charge = str(data.get('charge') or '').strip()
        charge = {v: k for k, v in Incident.CHARGE_CHOICES}.get(charge, charge.upper())
        if charge and charge not in dict(Incident.CHARGE_CHOICES):
            raise ValidationError('유무상은 유상·무상 중에서 골라 주세요.')
        out['charge'] = charge
    if 'checks' in data:
        keys, got = [k for k, _ in Incident.CHECKS], data.get('checks') or []
        if not isinstance(got, list) or any(k not in keys for k in got):
            raise ValidationError('완료조건 값이 올바르지 않습니다.')
        out['checks'] = [k for k in keys if k in got]
    for f, label in (('received_on', '접수일'), ('due_on', '납기일')):
        if f in data:
            out[f] = _parse_date(str(data.get(f) or ''), label)
    if (out.get('kind') or (current.kind if current else 'FAULT')) == 'MAINT':
        out['received_on'] = None   # 유지보수의 접수일은 occurred_on 하나만 쓴다
    for f, _ in Incident.DETAIL_FIELDS:
        if f in data:
            out[f] = str(data.get(f) or '').strip()
    if 'done_on' in data:
        out['done_on'] = _parse_date(str(data.get('done_on') or ''), '완료일')
    if 'asset_name' in data:
        out['asset_name'] = str(data.get('asset_name') or '').strip()[:200]
    if 'hide_in_report' in data:
        out['hide_in_report'] = bool(data.get('hide_in_report'))
    if 'cause' in data:
        cause = str(data.get('cause') or '').strip().upper()
        if cause and cause not in dict(Incident.CAUSE_CHOICES):
            raise ValidationError('원인은 H/W Parts 불량·F/W(펌웨어)·OS 문제·제품·SW·네트워크·기타 중에서 골라 주세요.')
        out['cause'] = cause
    if 'parts' in data:
        parts = data.get('parts') or []
        if not isinstance(parts, list) or any(p not in FieldAsset.HEALTH_PARTS for p in parts):
            raise ValidationError('불량 부품 값이 올바르지 않습니다.')
        out['parts'] = [p for p in FieldAsset.HEALTH_PARTS if p in parts]
    cause = out.get('cause', current.cause if current else '')
    if cause != 'HW' and ('cause' in out):   # H/W 가 아니면 부품은 비움
        out['parts'] = []
    if 'field_asset_id' in data:
        fid = data.get('field_asset_id')
        if fid in (None, ''):
            out['field_asset'] = None
        else:
            try:
                out['field_asset'] = FieldAsset.objects.get(id=int(fid))
            except (FieldAsset.DoesNotExist, ValueError, TypeError):
                raise ValidationError('연결할 현장 장비를 찾지 못했습니다.')
            if not out.get('asset_name') and not (current and current.asset_name):
                out['asset_name'] = out['field_asset'].hostname
    # 완료 상태면 완료일이 있어야 하고, 완료가 아니면 완료일을 비운다
    status = out.get('status', current.status if current else 'IN_PROGRESS')
    done_on = out['done_on'] if 'done_on' in out else (current.done_on if current else None)
    if status == 'DONE' and not done_on:
        out['done_on'] = timezone.localdate()
    elif status != 'DONE' and done_on:
        out['done_on'] = None
    occurred = out.get('occurred_on', current.occurred_on if current else None)
    if out.get('done_on') and occurred and out['done_on'] < occurred:
        raise ValidationError(f'{third}이 {first}보다 빠릅니다.')
    action = out['action_on'] if 'action_on' in out else (current.action_on if current else None)
    if action and occurred and action < occurred:
        raise ValidationError(f'{second}이 {first}보다 빠릅니다.')
    end = out['done_on'] if 'done_on' in out else (current.done_on if current else None)
    if action and end and end < action:
        raise ValidationError(f'{third}이 {second}보다 빠릅니다.')
    return out


def clean_log(data, partial=False):
    out = {}
    if 'text' in data or not partial:
        text = str(data.get('text') or '').strip()
        if not text:
            raise ValidationError('후속 조치 내용을 입력해 주세요.')
        out['text'] = text
    if 'date' in data:
        out['date'] = _parse_date(str(data.get('date') or ''), '진행 기록')
    if 'assignee' in data:
        out['assignee'] = str(data.get('assignee') or '').strip()
        if len(out['assignee']) > 50:
            raise ValidationError('담당자는 50자까지 쓸 수 있습니다.')
    if 'level' in data or not partial:
        try:
            level = int(data.get('level') or 1)
        except (TypeError, ValueError):
            raise ValidationError('들여쓰기는 1~3 중 하나여야 합니다.')
        if level not in (1, 2, 3):
            raise ValidationError('들여쓰기는 1~3 중 하나여야 합니다.')
        out['level'] = level
    return out


# ---------------------------------------------------------------------------
# 건 목록·입력
# ---------------------------------------------------------------------------
@api('GET', 'POST')
def incidents(request):
    if request.method == 'POST':
        data = body(request)
        with transaction.atomic():
            inc = Incident.objects.create(created_by=request.user, **clean_incident(data))
            first = str(data.get('first_log') or '').strip()
            if first:
                IncidentLog.objects.create(incident=inc, date=inc.occurred_on, text=first, level=1, order=1,
                                           created_by=request.user)
            apply_incident(inc, request.user)   # 연결된 장비 상태를 H/W 현황에 반영 (2026-12-17)
        return JsonResponse(incident_dict(inc), status=201)

    year = request.GET.get('year') or str(timezone.localdate().year)
    if not year.isdigit():
        return error('연도는 숫자로 보내 주세요.')
    qs = (Incident.objects.select_related('field_asset', 'created_by')
          .annotate(log_count=Count('logs', distinct=True), file_count=Count('files', distinct=True), last_log_date=Max('logs__date')).prefetch_related('logs__created_by'))
    if year != '0':
        # 그 해에 생긴 건 + 그 전에 생겨 아직 안 끝난 건 (취소는 끝난 건)
        qs = qs.filter(Q(occurred_on__year=int(year)) | Q(occurred_on__year__lt=int(year), done_on__isnull=True, status__in=Incident.OPEN_STATUSES)
                       | Q(done_on__year=int(year)))
    for key in ('kind', 'status'):
        v = request.GET.get(key)
        if v:
            qs = qs.filter(**{f'{key}__in': v.split(',')})
    if request.GET.get('field_asset'):   # H/W 현황 상세에서 그 장비의 건만
        qs = qs.filter(field_asset_id=request.GET['field_asset'])
    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(asset_name__icontains=q) | Q(logs__text__icontains=q) | Q(logs__assignee__icontains=q)
                       | Q(pjt_code__icontains=q) | Q(requester__icontains=q) | Q(intake_text__icontains=q) | Q(result_text__icontains=q)
                       | Q(symptom__icontains=q) | Q(cause_text__icontains=q) | Q(action_text__icontains=q) | Q(prevention__icontains=q)).distinct()
    y = int(year) if year != '0' else timezone.localdate().year
    return JsonResponse({
        'me': user_name(request.user),   # 접수자·후속 조치 담당자 기본값
        'items': [incident_dict(i, logs=False) for i in qs],
        'counts': report.counts(y), 'year': y,
    })


@api('GET', 'PUT', 'DELETE')
def incident_detail(request, incident_id):
    inc = Incident.objects.select_related('field_asset', 'created_by').get(id=incident_id)
    if request.method == 'PUT':
        old_parts, old_asset = list(inc.parts or []), inc.field_asset
        with transaction.atomic():
            for k, v in clean_incident(body(request), partial=True, current=inc).items():
                setattr(inc, k, v)
            inc.save()
            if old_asset and old_asset != inc.field_asset:   # 연결 장비를 바꾸면 예전 장비는 완료로 보고 되돌림
                status, inc.field_asset, inc.status = inc.status, old_asset, 'DONE'
                apply_incident(inc, request.user, old_parts)
                inc.field_asset, inc.status = Incident.objects.get(id=inc.id).field_asset, status
                old_parts = []
            apply_incident(inc, request.user, old_parts)
    elif request.method == 'DELETE':
        admin = require_admin_confirm(request)
        with transaction.atomic():
            if inc.status in Incident.OPEN_STATUSES and inc.field_asset_id and inc.cause:   # 진행 중 건을 지우면 장비 상태도 되돌림
                inc.status = 'DONE'
                apply_incident(inc, request.user)
            stored = [f.file for f in inc.files.all()]
            inc.delete()
            transaction.on_commit(lambda: [f.delete(save=False) for f in stored])   # 보관소의 서비스 레포트도
        return JsonResponse({'message': 'Deleted', 'approved_by': admin.username})
    return JsonResponse(incident_dict(inc))


def _check_report(f):
    if not f:
        raise ValidationError('올릴 파일을 골라 주세요.')
    ext = f.name.rsplit('.', 1)[-1].lower() if '.' in f.name else ''
    if ext not in EXTENSIONS:
        raise ValidationError(f"서비스 레포트로 올릴 수 없는 형식입니다: {f.name} (가능: {', '.join(EXTENSIONS)})")
    if f.size > MAX_MB * 1024 * 1024:
        raise ValidationError(f'파일이 너무 큽니다: {f.name} (한 파일 {MAX_MB}MB까지)')
    if not f.size:
        raise ValidationError(f'빈 파일입니다: {f.name}')


@api('POST')
def incident_files(request, incident_id):
    """서비스 레포트 올리기 (multipart: file 하나)"""
    inc = Incident.objects.get(id=incident_id)
    f = request.FILES.get('file')
    _check_report(f)
    rec = IncidentFile(incident=inc, file_name=f.name[-255:], size=f.size, created_by=request.user)
    try:
        rec.file.save(f.name, f, save=False)
    except OSError as e:
        raise ValidationError(f'서버 보관소에 저장하지 못했습니다. 관리자에게 알려 주세요. ({e.strerror or e})')
    rec.save()
    inc.save(update_fields=['updated_at'])
    return JsonResponse(incident_dict(Incident.objects.get(id=inc.id)), status=201)


@api('GET', 'DELETE')
def incident_file_detail(request, file_id):
    """서비스 레포트 내려받기 / 지우기 (관리자 확인)"""
    rec = IncidentFile.objects.get(id=file_id)
    if request.method == 'GET':
        try:
            return FileResponse(rec.file.open('rb'), as_attachment=True, filename=rec.file_name)
        except FileNotFoundError:
            raise Http404
    admin = require_admin_confirm(request)
    inc_id, stored = rec.incident_id, rec.file
    with transaction.atomic():
        rec.delete()
        transaction.on_commit(lambda: stored.delete(save=False))
    return JsonResponse({**incident_dict(Incident.objects.get(id=inc_id)), 'approved_by': admin.username})


@api('POST')
def incident_logs(request, incident_id):
    inc = Incident.objects.get(id=incident_id)
    data = clean_log(body(request))
    data.setdefault('date', timezone.localdate())
    last = inc.logs.aggregate(m=Max('order'))['m'] or 0
    IncidentLog.objects.create(incident=inc, order=last + 1, created_by=request.user, **data)
    inc.save(update_fields=['updated_at'])
    return JsonResponse(incident_dict(Incident.objects.get(id=incident_id)), status=201)


@api('PUT', 'DELETE')
def incident_log_detail(request, log_id):
    log = IncidentLog.objects.select_related('incident').get(id=log_id)
    inc = log.incident
    if request.method == 'DELETE':
        log.delete()
    else:
        for k, v in clean_log(body(request), partial=True).items():
            setattr(log, k, v)
        log.save()
    inc.save(update_fields=['updated_at'])
    return JsonResponse(incident_dict(Incident.objects.get(id=inc.id)))


@api('POST')
def incident_logs_reorder(request, incident_id):
    inc = Incident.objects.get(id=incident_id)
    ids = [int(i) for i in body(request).get('ids') or []]
    logs = {l.id: l for l in inc.logs.all()}
    if sorted(ids) != sorted(logs):
        raise ValidationError('진행 기록 목록이 바뀌었습니다. 새로고침 후 다시 시도해 주세요.')
    for n, i in enumerate(ids, start=1):
        logs[i].order = n
    IncidentLog.objects.bulk_update(logs.values(), ['order'])
    return JsonResponse(incident_dict(inc))


@api('GET', 'PUT')
def baseline(request):
    if request.method == 'PUT':
        data = body(request)
        year = int(data.get('year') or timezone.localdate().year)
        values = data.get('values') or {}
        for kind, value in values.items():
            if kind not in KINDS:
                raise ValidationError(f'알 수 없는 유형: {kind}')
        with transaction.atomic():
            for kind, value in values.items():
                if isinstance(value, dict):
                    # 표에 보일 숫자를 직접 입력: {in_progress, done, waiting}
                    nums = []
                    for key, label in (('in_progress', '진행 중'), ('done', '완료'), ('waiting', '보류 및 대기')):
                        try:
                            n = int(value.get(key) or 0)
                        except (TypeError, ValueError):
                            raise ValidationError(f'{KINDS[kind]} {label}: 숫자를 입력해 주세요.')
                        if n < 0:
                            raise ValidationError(f'{KINDS[kind]} {label}: 0 이상이어야 합니다.')
                        nums.append(n)
                    report.set_counts(year, kind, *nums)
                else:
                    # 예전 방식: ITAM 이전 완료 건수만
                    n = int(value or 0)
                    if n < 0:
                        raise ValidationError('이전 완료 건수는 0 이상이어야 합니다.')
                    ReportBaseline.objects.update_or_create(year=year, kind=kind, defaults={'done_before': n})
    else:
        year = int(request.GET.get('year') or timezone.localdate().year)
    return JsonResponse({'year': year, 'counts': report.counts(year)})


# ---------------------------------------------------------------------------
# 주간보고 글 (복사해서 붙여 넣기용)
# ---------------------------------------------------------------------------
@api('POST')
def report_text(request):
    d = _report_date(body(request))
    return JsonResponse({'week': report.week_label(d), 'text': report.preview_text(d),
                         'incident_count': len(report.report_incidents(d))})
