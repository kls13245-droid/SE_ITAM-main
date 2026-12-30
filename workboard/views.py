"""작업 보드.

출처 두 가지
  itam   (기본, 2026-12-09) MiSM 현황 — MiSM 안의 장애·유지보수 / 셋업 / 심의건을 상태별로 모아 카드로 보여 준다.
  sample 팀 작업 보드 — Claude 팀 작업 보드 사본. 2026-12-16부터 몇 시간마다 자동으로 새 사본을 받는다
         (team_sync.py, ?source=sample&refresh=1 은 지금 받기). 못 받으면 마지막 사본 → 저장소 12/9 사본

응답 모양 (두 출처 공통, 화면 WorkBoard.jsx가 그대로 그린다)
  {source, source_label, readonly, columns:[{key,label}], types:[{key,label}], members:[이름],
   summary:{타입:{칸:건수}},
   tasks:[{id,type,type_label,sub,title,who,status,due,date,link,note,blocked,why,place,open,createdAt,updatedAt}],
   logs:[{id,taskId,who,text,at}]}   (logs는 최신순)

MiSM 상태 → 칸
  장애·유지보수 Incident.status   RECEIVED·WAIT→대기, IN_PROGRESS→진행, HOLD→보류, DONE→완료(올해 완료일만), CANCELED는 뺀다
  셋업          ServerAsset.status WAIT(입고 대기)→대기, SETUP(셋업 진행)→진행, HOLD(셋업 보류)→보류,
                OPER(납품/운영)→완료 — 단 올해 셋업을 마친 장비(setup_done_on)만. 운영 장비 전체·장애·유휴는 뺀다
  심의          ReviewCase.STATUS_STAGE  WAIT→대기, PROGRESS→진행, DONE→완료

끌어 놓기로 상태 바꾸기 (2026-12-11, POST /api/workboard/move/ {id, status})
  카드마다 옮길 수 있는 칸(moves)을 같이 보낸다. 옮기면 원래 메뉴의 상태가 바뀐다.
  장애·유지보수  대기·진행·보류·완료 모두 (완료로 옮기면 완료일 = 오늘, 완료에서 빼면 완료일 지움 — 장애 화면과 같은 규칙)
  셋업          대기·진행·보류·완료 모두 (2026-12-11 박동인 요청). 완료 = 납품/운영 + 셋업 완료일 오늘, 다시 빼면 지움
  심의          진행(작성중) ↔ 완료(완료)만 — 심의 화면의 '완료'·'다시 작성' 버튼과 같음. 대기 상태는 아직 없음
"""
import json
from datetime import datetime, time

from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone

from assets.models import ServerAsset
from assets.views import api, body
from assets.services import ValidationError
from incidents.models import Incident, IncidentLog, user_name
from incidents.views import clean_incident
from reviews.models import ReviewCase

from . import team_sync



def _ms(v):
    """날짜·시각 → 밀리초 (화면에서 '몇 분 전' 계산용)"""
    if not v:
        return None
    if not isinstance(v, datetime):
        v = timezone.make_aware(datetime.combine(v, time(9, 0)))
    return int(v.timestamp() * 1000)


def _d(v):
    return v.isoformat() if v else ''


# ---------------------------------------------------------------------------
# MiSM 실데이터
# ---------------------------------------------------------------------------
ITAM_COLUMNS = [
    {'key': 'wait', 'label': '대기'},
    {'key': 'doing', 'label': '진행'},
    {'key': 'hold', 'label': '보류'},
    {'key': 'done', 'label': '완료'},
]
ITAM_TYPES = [
    {'key': 'incident', 'label': '장애·유지보수'},
    {'key': 'setup', 'label': '셋업'},
    {'key': 'review', 'label': '심의'},
]
INCIDENT_COL = {'RECEIVED': 'wait', 'WAIT': 'wait', 'IN_PROGRESS': 'doing', 'HOLD': 'hold', 'DONE': 'done'}
SETUP_COL = {'WAIT': 'wait', 'SETUP': 'doing', 'HOLD': 'hold', 'OPER': 'done'}
REVIEW_COL = {'WAIT': 'wait', 'PROGRESS': 'doing', 'DONE': 'done'}
# 끌어 놓기: 칸 → 원래 메뉴의 상태 값. 여기 없는 칸으로는 옮길 수 없다.
MOVE_TO = {
    'incident': {'wait': 'WAIT', 'doing': 'IN_PROGRESS', 'hold': 'HOLD', 'done': 'DONE'},
    'setup': {'wait': 'WAIT', 'doing': 'SETUP', 'hold': 'HOLD', 'done': 'OPER'},
    'review': {'doing': 'DRAFT', 'done': 'DONE'},
}
MOVES = {k: list(v) for k, v in MOVE_TO.items()}


def _incidents(today):
    kinds = dict(Incident.KIND_CHOICES)
    statuses = dict(Incident.STATUS_CHOICES)
    qs = Incident.objects.select_related('created_by', 'field_asset').exclude(
        status='DONE', done_on__lt=today.replace(month=1, day=1)).exclude(status='DONE', done_on__isnull=True).exclude(status='CANCELED')
    tasks, logs = [], []
    for inc in qs:
        tid = f'inc-{inc.id}'
        asset = inc.field_asset.hostname if inc.field_asset_id else inc.asset_name
        tasks.append({
            'id': tid, 'type': 'incident', 'type_label': '장애·유지보수',
            'sub': kinds.get(inc.kind, inc.kind), 'state_label': statuses.get(inc.status, inc.status),
            'title': inc.title, 'who': inc.created_by.username if inc.created_by else '',
            'status': INCIDENT_COL.get(inc.status, 'doing'),
            'date': f"{inc.date_labels[0][:2]} {_d(inc.occurred_on)}" + (f" · 완료 {_d(inc.done_on)}" if inc.done_on else ''),
            'place': asset or '', 'note': '', 'link': '', 'due': inc.due_on.isoformat() if inc.due_on else '', 'blocked': False,
            'why': '', 'open': {'view': 'incidents', 'id': inc.id}, 'moves': MOVES['incident'],
            'createdAt': _ms(inc.created_at), 'updatedAt': _ms(inc.updated_at),
        })
    ids = [int(t['id'][4:]) for t in tasks]
    # 진행 기록은 적힌 날짜(date) 기준 최신순. 날짜가 없으면 입력 시각
    rows = IncidentLog.objects.filter(incident_id__in=ids).select_related('created_by')
    rows = sorted(rows, key=lambda l: (l.date or timezone.localdate(l.created_at), l.created_at), reverse=True)[:300]
    for log in rows:
        logs.append({'id': f'incl-{log.id}', 'taskId': f'inc-{log.incident_id}',
                     'who': log.assignee or user_name(log.created_by),
                     'text': log.text, 'at': _ms(log.created_at),
                     'date': _d(log.date)})
    return tasks, logs


def _setup(today):
    statuses = dict(ServerAsset.STATUS_CHOICES)
    qs = ServerAsset.objects.filter(
        Q(status__in=ServerAsset.SETUP_STAGE) | Q(status='OPER', setup_done_on__gte=today.replace(month=1, day=1))
    ).select_related('rack__building__campus')
    tasks = []
    for s in qs:
        r = s.rack
        place = ' › '.join(x for x in ([r.building.campus.name, r.building.name, r.name] if r else []) if x)
        if r and s.start_u:
            place += f' {s.start_u}U'
        tasks.append({
            'id': f'srv-{s.id}', 'type': 'setup', 'type_label': '셋업',
            'sub': statuses.get(s.status, s.status), 'state_label': statuses.get(s.status, s.status),
            'title': s.hostname or s.model_name or f'장비 #{s.id}',
            'who': '', 'status': SETUP_COL[s.status],
            'date': ' · '.join(x for x in [f'도입 {s.setup_year}' if s.setup_year else '',
                                           f'셋업 완료 {_d(s.setup_done_on)}' if s.status == 'OPER' and s.setup_done_on else ''] if x),
            'place': place or '랙 미지정', 'note': ' · '.join(x for x in [s.model_name if s.hostname else '', s.description] if x),
            'link': '', 'due': '', 'blocked': False, 'why': '', 'moves': MOVES['setup'],
            'open': ({'view': 'rack', 'campus_id': r.building.campus_id, 'building_id': r.building_id,
                      'rack_id': r.id, 'server_id': s.id} if r else None),
            'createdAt': None, 'updatedAt': None,
        })
    return tasks


def _reviews():
    labels = dict(ReviewCase.STATUS_CHOICES)
    tasks = []
    for c in ReviewCase.objects.reviews().select_related('created_by'):
        stage = ReviewCase.STATUS_STAGE.get(c.status, 'PROGRESS')
        tasks.append({
            'id': f'rev-{c.id}', 'type': 'review', 'type_label': '심의',
            'sub': labels.get(c.status, c.status), 'state_label': labels.get(c.status, c.status),
            'title': c.title, 'who': c.created_by.username if c.created_by else '',
            'status': REVIEW_COL[stage],
            'date': f'{c.year}년 심의' if c.year else '',
            'place': ' · '.join(x for x in [c.line, c.product] if x),
            'note': c.note, 'link': '', 'due': '', 'blocked': False, 'why': '', 'moves': MOVES['review'],
            'open': {'view': 'reviews', 'id': c.id, 'year': c.year, 'stage': stage},
            'createdAt': _ms(c.created_at), 'updatedAt': _ms(c.updated_at),
        })
    return tasks


def _itam():
    today = timezone.localdate()
    inc, logs = _incidents(today)
    tasks = inc + _setup(today) + _reviews()
    summary = {t['key']: {c['key']: 0 for c in ITAM_COLUMNS} for t in ITAM_TYPES}
    for t in tasks:
        summary[t['type']][t['status']] += 1
    return {
        'source': 'itam', 'source_label': f'MiSM 실데이터 · 완료는 {today.year}년 건만', 'readonly': False,
        'columns': ITAM_COLUMNS, 'types': ITAM_TYPES, 'members': [],
        'summary': summary, 'tasks': tasks, 'logs': logs,
    }


# ---------------------------------------------------------------------------
# 테스트용 사본 (팀 작업 보드)
# ---------------------------------------------------------------------------
SAMPLE_COLUMNS = [
    {'key': 'todo', 'label': '할 일'},
    {'key': 'doing', 'label': '진행 중'},
    {'key': 'review', 'label': '리뷰'},
    {'key': 'done', 'label': '완료'},
]


def _snap_label(data, info):
    at = data.get('snapshot_at') or ''
    try:
        dt = timezone.localtime(datetime.fromisoformat(at)) if at else None
    except ValueError:
        dt = None
    if dt is None and info.get('fetched_at'):
        dt = timezone.localtime(datetime.fromtimestamp(info['fetched_at'], tz=timezone.get_current_timezone()))
    return f"팀 작업 보드 · {dt:%m/%d %H:%M} 기준" if dt else data.get('source_label', '팀 작업 보드')


def _sample(refresh=False):
    data, info = team_sync.load(force=refresh)
    data = team_sync.normalize(data)   # 시각이 글자로 섞여 들어와도 정렬·표시가 되게 (2026-12-18)
    keys = {c['key'] for c in SAMPLE_COLUMNS}
    tasks = []
    for t in data.get('tasks', []):
        tasks.append({
            'id': str(t.get('id', '')), 'type': 'team', 'type_label': '팀 작업', 'sub': '', 'state_label': '',
            'title': t.get('title', ''), 'who': t.get('who', ''),
            'status': t.get('status') if t.get('status') in keys else 'todo', 'due': t.get('due', ''),
            'date': '', 'place': '', 'link': t.get('link', ''), 'note': t.get('note', ''),
            'blocked': bool(t.get('blocked')), 'why': t.get('why', ''), 'open': None,
            'createdAt': t.get('createdAt'), 'updatedAt': t.get('updatedAt'),
        })
    logs = sorted((l for l in data.get('logs', []) if l.get('text')), key=lambda l: l.get('at') or 0, reverse=True)
    summary = {'team': {c['key']: sum(1 for t in tasks if t['status'] == c['key']) for c in SAMPLE_COLUMNS}}
    return {
        'source': 'sample', 'source_label': _snap_label(data, info), 'readonly': True,
        'sync': {'origin': info['origin'], 'error': info['error'], 'snapshot_at': data.get('snapshot_at', '')},
        'columns': SAMPLE_COLUMNS, 'types': [{'key': 'team', 'label': '팀 작업'}],
        'members': data.get('members', []), 'summary': summary, 'tasks': tasks,
        'logs': [{'id': str(l.get('id', '')), 'taskId': l.get('taskId', ''), 'who': l.get('who', ''),
                  'text': l['text'], 'at': l.get('at')} for l in logs],
    }


SOURCES = {'itam': _itam, 'sample': _sample}
DEFAULT_SOURCE = 'itam'


@api('GET')
def board(request):
    src = request.GET.get('source') or DEFAULT_SOURCE
    if src not in SOURCES:
        raise ValidationError('알 수 없는 출처입니다.')
    if src == 'sample':
        return JsonResponse(_sample(refresh=request.GET.get('refresh') == '1'))
    return JsonResponse(SOURCES[src]())


@api('POST')
def move(request):
    """카드를 다른 칸으로 옮김 → 원래 메뉴(장애·유지보수 / 랙 장비 / 심의)의 상태를 바꾸고 보드를 다시 돌려준다."""
    data = body(request)
    tid, col = str(data.get('id') or ''), str(data.get('status') or '')
    kind, _, pk = tid.partition('-')
    kind = {'inc': 'incident', 'srv': 'setup', 'rev': 'review'}.get(kind)
    if not kind or not pk.isdigit():
        raise ValidationError('옮길 카드를 찾을 수 없습니다.')
    target = MOVE_TO[kind].get(col)
    if not target:
        label = dict((c['key'], c['label']) for c in ITAM_COLUMNS).get(col, col)
        type_label = dict((t['key'], t['label']) for t in ITAM_TYPES)[kind]
        raise ValidationError(f"{type_label} 카드는 '{label}' 칸으로 옮길 수 없습니다.")
    with transaction.atomic():
        if kind == 'incident':
            inc = Incident.objects.select_for_update().get(id=int(pk))
            if INCIDENT_COL.get(inc.status) != col:   # 같은 칸 안(예: 접수 → 대기)은 그대로 둔다
                for k, v in clean_incident({'status': target}, partial=True, current=inc).items():
                    setattr(inc, k, v)
                inc.save()
        elif kind == 'setup':
            srv = ServerAsset.objects.select_for_update().get(id=int(pk))
            on_board = srv.status in ServerAsset.SETUP_STAGE or (srv.status == 'OPER' and srv.setup_done_on)
            if not on_board:
                raise ValidationError('이미 셋업 대상이 아닌 장비입니다. 새로고침해 주세요.')
            if srv.status != target:
                srv.status = target
                srv.save()
        else:
            case = ReviewCase.objects.reviews().select_for_update().get(id=int(pk))
            stage = ReviewCase.STATUS_STAGE.get(case.status, 'PROGRESS')
            if REVIEW_COL.get(stage) != col:   # 같은 칸 안(예: 검토중 → 진행)은 그대로 둔다
                case.status = target
                case.save()
    return JsonResponse(_itam())
