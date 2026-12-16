"""전체 문서 검토 PDF를 요청 밖(백그라운드)에서 만든다 (2026-12-16)

원인: 운영 서버에서 PPT 만들기 + LibreOffice PDF 변환이 gunicorn 제한(120초)을 넘기면 일꾼이 강제 종료돼 nginx 502.
요청은 작업 번호만 바로 돌려주고, 화면이 몇 초마다 물어 끝나면 PDF를 받는다. 작업 상태는 임시 폴더 파일이라
gunicorn 일꾼 어느 쪽이 받아도 같이 본다.
"""
import contextvars
import json
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from django.db import close_old_connections, connection

from assets.services import ValidationError

PDF_RUN = 240       # 백그라운드 변환 한 번의 최대 초 (요청 제한과 무관)
PDF_WAIT = 300      # 다른 변환이 끝나길 기다리는 최대 초
KEEP = 3600         # 끝난 작업 파일을 지우기까지 초


def _root():
    d = Path(tempfile.gettempdir()) / 'mism_preview_jobs'
    d.mkdir(exist_ok=True)
    return d


def _write(d, **st):
    tmp = d / 'status.json.tmp'
    tmp.write_text(json.dumps(st, ensure_ascii=False))
    tmp.replace(d / 'status.json')


def _cleanup():
    now = time.time()
    for d in _root().iterdir():
        try:
            if now - d.stat().st_mtime > KEEP:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def start(case, user, drafts_ctx, only=None):
    """작업 시작 → 작업 번호. drafts_ctx: 저장 전 편집값을 끼우는 with 문 (views의 use_drafts)"""
    from .services import preview_pdf
    _cleanup()
    job = uuid.uuid4().hex
    d = _root() / job
    d.mkdir()
    started = time.time()
    base = dict(case=case.id, user=user.id, started=started)
    _write(d, state='running', **base)
    ctx = contextvars.copy_context()

    def work():
        own = threading.current_thread() is not threading.main_thread()   # 테스트는 같은 스레드에서 바로 돌림
        if own:
            close_old_connections()
        try:
            meta = {}
            with drafts_ctx():
                data = preview_pdf(case, meta, wait=PDF_WAIT, run=PDF_RUN, only=only,
                                   cancelled=lambda: (d / 'cancel').exists())
            (d / 'out.pdf').write_bytes(data)
            _write(d, state='done', meta=meta, seconds=round(time.time() - started, 1), **base)
        except ValidationError as e:
            _write(d, state='error', error=str(e), **base)
        except Exception as e:   # 예상 못 한 오류도 화면에 남긴다
            _write(d, state='error', error=f'PDF를 만들다 오류가 났습니다 ({type(e).__name__}).', **base)
        finally:
            if own:
                connection.close()

    threading.Thread(target=lambda: ctx.run(work), daemon=True, name=f'preview-pdf-{job[:8]}').start()
    return job


def status(case, user, job):
    """(상태 dict, PDF 경로 또는 None). 없는 작업·다른 사람 작업이면 ValidationError"""
    d = _root() / job
    if not job.isalnum() or not (d / 'status.json').exists():
        raise ValidationError('미리 보기 작업을 찾을 수 없습니다. 다시 눌러 주세요.')
    st = json.loads((d / 'status.json').read_text())
    if st.get('case') != case.id or st.get('user') != user.id:
        raise ValidationError('미리 보기 작업을 찾을 수 없습니다. 다시 눌러 주세요.')
    st['elapsed'] = round(time.time() - st['started'], 1)
    pdf = d / 'out.pdf'
    return st, (pdf if st['state'] == 'done' and pdf.exists() else None)


def cancel(case, user, job):
    """화면이 닫히거나 다시 눌러 필요 없어진 작업: 아직 변환 전이면 변환하지 않게 표시"""
    status(case, user, job)
    (_root() / job / 'cancel').touch()
