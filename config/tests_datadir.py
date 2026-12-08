import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR)


def run_settings(env_extra):
    """새 파이썬에서 settings를 읽어 DB·업로드 경로를 출력 (지금 테스트 설정에 영향 없게)"""
    code = ("import django,os;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';"
            "from django.conf import settings as s;print(s.DATABASES['default']['NAME']);print(s.MEDIA_ROOT)")
    env = {k: v for k, v in os.environ.items() if not k.startswith('ITAM_DB_')}  # DB 종류는 기본(SQLite)으로
    env.update(env_extra)
    env.pop('DJANGO_MEDIA_ROOT', None)
    return subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True)


class DataDirTest(SimpleTestCase):
    def test_uses_data_dir(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, '.itam-data').write_text('')
            r = run_settings({'ITAM_DATA_DIR': d})
            self.assertEqual(r.returncode, 0, r.stderr)
            db, media = r.stdout.split()
            self.assertEqual(db, str(Path(d, 'db.sqlite3')))
            self.assertEqual(media, str(Path(d, 'media')))

    def test_refuses_unmounted_volume(self):
        with tempfile.TemporaryDirectory() as d:  # 표시 파일 없음 = 마운트 안 된 빈 폴더
            r = run_settings({'ITAM_DATA_DIR': d})
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('.itam-data', r.stderr)


class DbEngineTest(SimpleTestCase):
    """DB 종류 설정 (2026-12-08): 기본 SQLite, ITAM_DB_ENGINE=postgresql이면 PostgreSQL"""

    def test_postgresql_from_env(self):
        code = ("import os;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';"
                "from django.conf import settings as s;d=s.DATABASES['default'];"
                "print(d['ENGINE'], d['NAME'], d['USER'], d['HOST'], d['PORT'])")
        env = {k: v for k, v in os.environ.items() if not k.startswith('ITAM_DB_')}
        env.update({'ITAM_DB_ENGINE': 'postgresql', 'ITAM_DB_NAME': 'itamdb', 'ITAM_DB_USER': 'u',
                    'ITAM_DB_HOST': 'db.local', 'ITAM_DB_PORT': '5544'})
        r = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ['django.db.backends.postgresql', 'itamdb', 'u', 'db.local', '5544'])


class PgRequiredTest(SimpleTestCase):
    """PostgreSQL로 옮긴 서버에서 DB 설정이 빠지면 옛 SQLite로 뜨지 않고 멈춘다 (2026-12-08)"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        Path(self.d, '.itam-data').write_text('')

    def tearDown(self):
        self.tmp.cleanup()

    def test_sqlite_by_default_without_marker(self):
        r = run_settings({'ITAM_DATA_DIR': self.d})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split()[0], str(Path(self.d, 'db.sqlite3')))

    def test_refuses_sqlite_after_move(self):
        Path(self.d, 'MOVED_TO_POSTGRESQL').write_text('moved')
        r = run_settings({'ITAM_DATA_DIR': self.d})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('PostgreSQL로 옮겨졌습니다', r.stderr)
        self.assertIn('/etc/itam/db.env', r.stderr)

    def test_explicit_sqlite_still_allowed(self):
        Path(self.d, 'MOVED_TO_POSTGRESQL').write_text('moved')
        r = run_settings({'ITAM_DATA_DIR': self.d, 'ITAM_DB_ENGINE': 'sqlite'})
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_postgresql_with_marker_and_health_checks(self):
        Path(self.d, 'MOVED_TO_POSTGRESQL').write_text('moved')
        code = ("import os;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';"
                "from django.conf import settings as s;d=s.DATABASES['default'];"
                "print(d['ENGINE'], d['CONN_MAX_AGE'], d['CONN_HEALTH_CHECKS'])")
        env = {k: v for k, v in os.environ.items() if not k.startswith('ITAM_DB_')}
        env.update({'ITAM_DATA_DIR': self.d, 'ITAM_DB_ENGINE': 'postgresql'})
        r = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split(), ['django.db.backends.postgresql', '60', 'True'])

    def test_backup_script_refuses_after_move(self):
        Path(self.d, 'MOVED_TO_POSTGRESQL').write_text('moved')
        Path(self.d, 'db.sqlite3').write_bytes(b'')
        env = {k: v for k, v in os.environ.items() if not k.startswith('ITAM_DB_')}
        env.update({'ITAM_DATA_DIR': self.d, 'BACKUP_DIR': str(Path(self.d, 'b'))})
        r = subprocess.run(['bash', str(Path(ROOT, 'backup-db.sh'))], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('PostgreSQL로 옮겨졌는데', r.stderr)
        self.assertFalse(Path(self.d, 'b').exists())
