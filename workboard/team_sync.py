"""팀 작업 보드 사본 자동 갱신 (2026-12-16 박동인).

팀 작업 보드(Claude 아티팩트)는 Claude 로그인 안에 있어 MiSM 서버가 직접 읽을 수 없다.
→ Claude 예약 작업이 몇 시간마다 보드를 읽어 GitHub(공개 저장소)의 team-board 브랜치에
  team_board.json 한 파일로 올리고, MiSM 서버는 그 파일을 인터넷으로 받아 온다 (토큰 필요 없음).

  받는 주소   settings.TEAM_BOARD_URL (환경 변수 ITAM_TEAM_BOARD_URL, 비우면 받지 않음)
  보관       DATA_DIR/team_board.json  — 받은 마지막 사본. 못 받으면 이것을, 이것도 없으면 저장소의 12/9 사본
  주기       화면을 열 때 보관본이 REFRESH 보다 오래됐으면 새로 받음 (실패해도 RETRY 동안은 다시 시도 안 함)
             「지금 받기」(?refresh=1)는 1분에 한 번까지
"""
import json
import time
import urllib.request
from pathlib import Path

from django.conf import settings

REFRESH = 3 * 3600
RETRY = 10 * 60
FORCE_GAP = 60
TIMEOUT = 6
BUNDLED = Path(__file__).resolve().parent / 'sample_board.json'

_last_try = {'at': 0.0, 'error': ''}


def to_ms(v):
    """보드 시각 → 밀리초 숫자 (2026-12-18 강민수: 일부 카드·기록이 '2026-12-17T17:35:00+09:00' 글자로 들어와
    숫자와 섞여 정렬이 깨짐 → 숫자·숫자 글자·ISO 시각 글자 모두 밀리초로. 못 읽으면 None)"""
    from datetime import datetime, timedelta, timezone
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip()
    if not s:
        return None
    if s.lstrip('-').isdigit():
        return int(s)
    try:
        dt = datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return None
    if dt.tzinfo is None:   # 시간대 없으면 한국 시각으로 본다
        dt = dt.replace(tzinfo=timezone(timedelta(hours=9)))
    return int(dt.timestamp() * 1000)


def normalize(data):
    """tasks·logs 의 시각 칸(at·createdAt·updatedAt·order)을 밀리초 숫자로 맞춘다 (제자리에서 바꾸고 돌려줌)"""
    for t in data.get('tasks', []):
        if isinstance(t, dict):
            for k in ('createdAt', 'updatedAt', 'order'):
                if k in t:
                    t[k] = to_ms(t[k])
    for lg in data.get('logs', []):
        if isinstance(lg, dict) and 'at' in lg:
            lg['at'] = to_ms(lg['at'])
    return data


def cache_path():
    return Path(getattr(settings, 'TEAM_BOARD_CACHE', None) or ((settings.DATA_DIR or settings.BASE_DIR) / 'team_board.json'))


def _valid(data):
    return isinstance(data, dict) and isinstance(data.get('tasks'), list) and isinstance(data.get('logs', []), list)


def _fetch(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'MiSM-workboard', 'Cache-Control': 'no-cache'})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:   # noqa: S310 (설정된 https 주소만)
        data = json.loads(r.read(5 * 1024 * 1024).decode('utf-8'))
    if not _valid(data):
        raise ValueError('형식이 맞지 않습니다')
    return data


def load(force=False):
    """(data, info) — info: {origin: 'remote'|'cache'|'bundled', fetched_at(초), error}"""
    url = (getattr(settings, 'TEAM_BOARD_URL', '') or '').strip()
    path = cache_path()
    age = time.time() - path.stat().st_mtime if path.exists() else None
    now = time.time()
    gap = FORCE_GAP if force else RETRY
    stale = age is None or age > REFRESH or force
    if url and stale and now - _last_try['at'] > gap:
        _last_try['at'] = now
        try:
            data = _fetch(url)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix('.tmp')
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            tmp.replace(path)
            _last_try['error'] = ''
            return data, {'origin': 'remote', 'fetched_at': now, 'error': ''}
        except Exception as e:   # 인터넷·GitHub 문제 — 보관본으로
            _last_try['error'] = f'최신 사본을 받지 못했습니다 ({type(e).__name__})'
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if _valid(data):
                return data, {'origin': 'cache', 'fetched_at': path.stat().st_mtime, 'error': _last_try['error']}
        except ValueError:
            pass
    return json.loads(BUNDLED.read_text(encoding='utf-8')), {'origin': 'bundled', 'fetched_at': None,
                                                             'error': _last_try['error']}
