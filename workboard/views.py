"""작업 보드 (2026-12-09, 읽기 전용).

지금은 테스트로 팀 작업 보드(Claude 아티팩트)의 사본 sample_board.json을 그대로 보여 준다.
나중에는 ITAM 안의 유지보수(incidents)·심의건(reviews) 등을 세어 같은 모양으로 돌려줄 예정이다.
그때는 SOURCES에 함수를 하나 더하고 기본 출처를 바꾸면 되고, 화면(WorkBoard.jsx)은 그대로 쓴다.

응답 모양:
  {source, source_label, snapshot_at, readonly, columns:[{key,label}], members:[이름],
   tasks:[{id,title,who,status,due,link,note,blocked,why,createdAt,updatedAt}],
   logs:[{id,taskId,who,text,at}]}   (logs는 최신순)
"""
import json
from pathlib import Path

from assets.views import api
from django.http import JsonResponse

COLUMNS = [
    {'key': 'todo', 'label': '할 일'},
    {'key': 'doing', 'label': '진행 중'},
    {'key': 'review', 'label': '리뷰'},
    {'key': 'done', 'label': '완료'},
]
STATUS_KEYS = {c['key'] for c in COLUMNS}
SAMPLE_FILE = Path(__file__).resolve().parent / 'sample_board.json'


def _sample():
    data = json.loads(SAMPLE_FILE.read_text(encoding='utf-8'))
    tasks = []
    for t in data.get('tasks', []):
        status = t.get('status') if t.get('status') in STATUS_KEYS else 'todo'
        tasks.append({
            'id': str(t.get('id', '')), 'title': t.get('title', ''), 'who': t.get('who', ''),
            'status': status, 'due': t.get('due', ''), 'link': t.get('link', ''), 'note': t.get('note', ''),
            'blocked': bool(t.get('blocked')), 'why': t.get('why', ''),
            'createdAt': t.get('createdAt'), 'updatedAt': t.get('updatedAt'),
        })
    logs = sorted((l for l in data.get('logs', []) if l.get('text')), key=lambda l: l.get('at') or 0, reverse=True)
    return {
        'source': data.get('source', 'sample'),
        'source_label': data.get('source_label', '테스트 데이터'),
        'snapshot_at': data.get('snapshot_at'),
        'members': data.get('members', []),
        'tasks': tasks,
        'logs': [{'id': str(l.get('id', '')), 'taskId': l.get('taskId', ''), 'who': l.get('who', ''),
                  'text': l['text'], 'at': l.get('at')} for l in logs],
    }


# 출처 이름 → 보드 만드는 함수. 나중에 'itam': ITAM 유지보수·심의건 집계 를 더한다.
SOURCES = {'sample': _sample}
DEFAULT_SOURCE = 'sample'


@api('GET')
def board(request):
    out = SOURCES[DEFAULT_SOURCE]()
    out['columns'] = COLUMNS
    out['readonly'] = True
    return JsonResponse(out)
