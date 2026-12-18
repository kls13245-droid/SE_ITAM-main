"""팀 작업 보드(Claude 아티팩트) DB 목록 → team_board.json (2026-12-16).

Claude 예약 작업이 아티팩트 DB의 tasks·logs 컬렉션을 파일로 받아(db_list as_file) 이 스크립트로 한 파일로 묶고,
GitHub team-board 브랜치에 올린다. MiSM 서버(workboard/team_sync.py)가 그 파일을 받아 「팀 작업 보드」 탭에 보여 준다.

  python tools/team_board_snapshot.py <tasks 목록 파일> <logs 목록 파일> <출력 team_board.json>

입력 파일: 한 줄에 문서 하나 ({"id", "data": {...}, ...}). 계정·비밀번호 같은 칸은 원래 없고, 정해진 칸만 옮긴다.
"""
import json
import sys
from datetime import datetime, timedelta, timezone

MEMBERS = ['박정식', '강재규', '강민수', '박동인']
TASK_KEYS = ('title', 'who', 'status', 'due', 'link', 'note', 'blocked', 'why', 'createdAt', 'updatedAt')
LOG_KEYS = ('taskId', 'who', 'text', 'at', 'date')


def read(path):
    out = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            doc = json.loads(line)
            data = doc.get('data')
            if isinstance(data, dict) and doc.get('id'):
                out.append((str(doc['id']), data))
    return out


def to_ms(v):
    """시각 → 밀리초 숫자 (숫자·숫자 글자·ISO 글자 모두). workboard/team_sync.to_ms 와 같은 규칙 (2026-12-18)"""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip()
    if s.lstrip('-').isdigit():
        return int(s)
    try:
        dt = datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone(timedelta(hours=9)))
    return int(dt.timestamp() * 1000)


def build(tasks_path, logs_path):
    tasks = [{'id': i, **{k: d.get(k) for k in TASK_KEYS if k in d}} for i, d in read(tasks_path)]
    for t in tasks:
        for k in ('createdAt', 'updatedAt'):
            if k in t:
                t[k] = to_ms(t[k])
    tasks.sort(key=lambda t: (t.get('createdAt') or 0))
    logs = [{'id': i, **{k: d.get(k) for k in LOG_KEYS if k in d}} for i, d in read(logs_path) if d.get('text')]
    for lg in logs:
        if 'at' in lg:
            lg['at'] = to_ms(lg['at'])
    logs.sort(key=lambda l: (l.get('at') or 0), reverse=True)
    kst = timezone(timedelta(hours=9))
    return {'source': 'team-board', 'snapshot_at': datetime.now(kst).isoformat(timespec='seconds'),
            'members': MEMBERS, 'tasks': tasks, 'logs': logs}


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    data = build(sys.argv[1], sys.argv[2])
    if not data['tasks']:
        sys.exit('작업 카드가 하나도 없습니다 — 올리지 않습니다.')
    with open(sys.argv[3], 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"tasks {len(data['tasks'])} · logs {len(data['logs'])} · {data['snapshot_at']}")
