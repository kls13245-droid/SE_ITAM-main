"""SQLite(db.sqlite3) → PostgreSQL 데이터 옮기기 (2026-12-08)

쓰는 법 (ITAM을 멈춘 뒤, 코드 폴더에서):
    python scripts/sqlite_to_postgres.py            # 점검만 (옮기지 않음)
    python scripts/sqlite_to_postgres.py --apply    # 점검 → 표 만들기 → 옮기기 → 행 수 비교

PostgreSQL 접속 정보는 settings와 같은 곳에서 읽는다: 환경변수 ITAM_DB_* 또는 /etc/itam/db.env
(ITAM_DB_ENGINE=postgresql, ITAM_DB_NAME, ITAM_DB_USER, ITAM_DB_PASSWORD, ITAM_DB_HOST, ITAM_DB_PORT)
원본 SQLite 파일은 지우지도 고치지도 않는다. 옮길 PostgreSQL DB는 비어 있어야 한다.
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

# 원본은 항상 SQLite, 대상은 PostgreSQL ('pg' 연결)
_pg_env = {k: v for k, v in os.environ.items() if k.startswith('ITAM_DB_')}
for k in _pg_env:
    os.environ.pop(k)
os.environ['ITAM_DB_ENGINE'] = 'sqlite'

import config.settings as conf  # noqa: E402


def _pg_conf():
    file_conf = {}
    try:
        for line in Path('/etc/itam/db.env').read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                file_conf[k.strip()] = v.strip().strip('"\'')
    except OSError:
        pass
    get = lambda k, d='': _pg_env.get(k, file_conf.get(k, d)).strip()  # noqa: E731
    return {'ENGINE': 'django.db.backends.postgresql', 'NAME': get('ITAM_DB_NAME', 'itam'),
            'USER': get('ITAM_DB_USER', 'itam'), 'PASSWORD': get('ITAM_DB_PASSWORD'),
            'HOST': get('ITAM_DB_HOST', '127.0.0.1'), 'PORT': get('ITAM_DB_PORT', '5432')}


conf.DATABASES['pg'] = _pg_conf()

import django  # noqa: E402
django.setup()

from django.apps import apps  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connections, models  # noqa: E402

SKIP = {'contenttypes', 'sessions'}          # PostgreSQL에서 migrate가 새로 만든다 (세션은 다시 로그인)
SKIP_MODELS = {'auth.permission'}


def data_models():
    for m in apps.get_models():
        if m._meta.app_label in SKIP or m._meta.label_lower in SKIP_MODELS or not m._meta.managed:
            continue
        yield m


def precheck():
    """SQLite는 그냥 받아 주지만 PostgreSQL은 거부하는 값을 찾는다."""
    from django.contrib.auth.models import Group, User
    problems = []
    for m in data_models():
        fields = [f for f in m._meta.concrete_fields if isinstance(f, (models.CharField, models.TextField))]
        if not fields:
            continue
        for row in m.objects.using('default').values_list('pk', *[f.attname for f in fields]).iterator():
            pk = row[0]
            for f, v in zip(fields, row[1:]):
                if not isinstance(v, str):
                    continue
                if isinstance(f, models.CharField) and f.max_length and len(v) > f.max_length:
                    problems.append(f'{m._meta.label} #{pk} {f.name}: {len(v)}자 (최대 {f.max_length})')
                if '\x00' in v:
                    problems.append(f'{m._meta.label} #{pk} {f.name}: 글자 안에 NUL(\\0) 문자')
    # 사용자·그룹 권한이 이제 없는 표(옛 앱 이름)를 가리키면 PostgreSQL로 옮길 수 없다
    live = {(m._meta.app_label, m._meta.model_name) for m in apps.get_models()}
    for owner, perms in [(f'사용자 {u.username}', u.user_permissions.all()) for u in User.objects.using('default')] + \
                        [(f'그룹 {g.name}', g.permissions.all()) for g in Group.objects.using('default')]:
        for perm in perms.select_related('content_type'):
            ct = perm.content_type
            if (ct.app_label, ct.model) not in live:
                problems.append(f'{owner}: 없어진 표의 권한 {ct.app_label}.{perm.codename} → 관리자 화면에서 빼 주세요')
    return problems[:200]


def counts(alias):
    return {m._meta.label: m.objects.using(alias).count() for m in data_models()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true', help='실제로 옮긴다 (없으면 점검만)')
    args = ap.parse_args()

    src = conf.DATABASES['default']['NAME']
    pg = conf.DATABASES['pg']
    print(f'원본 SQLite : {src}')
    print(f"대상 PostgreSQL : {pg['USER']}@{pg['HOST']}:{pg['PORT']}/{pg['NAME']}")
    if not Path(src).is_file():
        sys.exit('SQLite 파일이 없습니다.')
    connections['pg'].ensure_connection()
    print('PostgreSQL 접속 OK')

    pending = [m for m in call_command_capture('showmigrations', '--plan', database='default') if m.startswith('[ ]')]
    if pending:
        sys.exit('SQLite에 아직 적용 안 된 마이그레이션이 있습니다. 먼저 python manage.py migrate 해 주세요.\n'
                 + '\n'.join(pending[:10]))

    problems = precheck()
    if problems:
        print('PostgreSQL이 받지 않는 값이 있습니다. 고친 뒤 다시 실행해 주세요:')
        print('\n'.join('  - ' + p for p in problems))
        sys.exit(1)
    print('값 점검 OK (글자 길이, NUL 문자)')
    before = counts('default')
    print(f'옮길 행: 표 {len(before)}개, {sum(before.values())}행')
    if not args.apply:
        print('점검만 했습니다. 옮기려면 --apply 를 붙여 다시 실행하세요.')
        return

    call_command('migrate', database='pg', interactive=False, verbosity=0)
    if any(m.objects.using('pg').exists() for m in data_models()):
        sys.exit('PostgreSQL DB가 비어 있지 않습니다. 새 DB에만 옮깁니다.')

    dump = Path(src).with_name('sqlite-to-pg.json')
    call_command('dumpdata', '--natural-foreign', '--natural-primary', '-e', 'contenttypes', '-e', 'auth.permission',
                 '-e', 'sessions', database='default', output=str(dump), indent=None, verbosity=0)
    print(f'원본 내보냄: {dump} ({dump.stat().st_size // 1024} KB)')
    call_command('loaddata', str(dump), database='pg', verbosity=0)   # 한 번에 (실패하면 아무것도 안 들어감)

    after = counts('pg')
    diff = {k: (before[k], after.get(k)) for k in before if before[k] != after.get(k)}
    if diff:
        print('행 수가 다른 표:')
        for k, (a, b) in diff.items():
            print(f'  - {k}: SQLite {a} / PostgreSQL {b}')
        sys.exit(1)
    print(f'옮기기 완료: 표 {len(after)}개 행 수가 모두 같습니다 ({sum(after.values())}행).')
    write_marker(src, pg)
    print('다음: /etc/itam/db.env 에 ITAM_DB_ENGINE=postgresql 을 넣고 ITAM을 다시 시작하세요.')


def write_marker(src, pg):
    """SQLite 옆에 '옮겨졌음' 표시를 남긴다 → 이후 DB 설정이 빠지면 ITAM이 옛 SQLite로 뜨지 않고 멈춤"""
    from datetime import datetime
    marker = Path(src).with_name(conf.PG_MOVED_MARKER)
    marker.write_text(f"{datetime.now():%Y-%m-%d %H:%M} PostgreSQL {pg['USER']}@{pg['HOST']}:{pg['PORT']}/{pg['NAME']} 로 옮김\n"
                      '이 파일이 있으면 ITAM_DB_ENGINE 설정 없이는 시작하지 않습니다 (옛 SQLite로 뜨는 것 방지).\n',
                      encoding='utf-8')
    print(f'표시 파일 남김: {marker}')


def call_command_capture(*a, **kw):
    import io
    out = io.StringIO()
    call_command(*a, stdout=out, **kw)
    return [ln.strip() for ln in out.getvalue().splitlines() if ln.strip()]


if __name__ == '__main__':
    main()
