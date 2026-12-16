"""지금 있는 랙을 사이트 기준표(화성·평택·기흥 …)에 맞춰 임시로 옮긴다. 규칙은 assets/site_arrange.py.

    python manage.py arrange_sites                 # 어떻게 옮길지 확인만 (저장 안 함)
    python manage.py arrange_sites --apply         # 실제로 옮기고 백업 파일을 남김
    python manage.py arrange_sites --undo <백업파일>  # 되돌리기
"""
import json
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from assets.site_arrange import arrange, undo


class Command(BaseCommand):
    help = "랙을 사이트 기준표(사이트·건물)에 맞춰 임시로 옮깁니다. 기본은 확인만."

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='실제로 옮김 (백업 파일을 남김)')
        parser.add_argument('--undo', metavar='백업파일', help='--apply 때 남긴 백업으로 되돌림')

    def handle(self, apply=False, undo=None, **opts):
        if undo:
            path = Path(undo)
            if not path.exists():
                raise CommandError(f"백업 파일이 없습니다: {path}")
            n = undo_backup(json.loads(path.read_text(encoding='utf-8')))
            self.stdout.write(self.style.SUCCESS(f"되돌림: 랙 {n}개를 원래 자리로 옮겼습니다."))
            return
        r = arrange(apply=apply)
        w = self.stdout.write
        w(self.style.SUCCESS(f"{'' if apply else '[확인만] '}옮김 {len(r['moved'])}개 · 그대로 {len(r['kept'])}개 · "
                             f"같은 호스트명 {len(r['skipped'])}개 · 빈 건물 옮김 {len(r['buildings_moved'])}개 · 지움 {len(r['deleted'])}개"))
        for title, key in (("옮길 랙" if not apply else "옮긴 랙", 'moved'), ("빈 건물", 'buildings_moved'),
                           ("그대로 둔 랙 (화면의 미분류)", 'kept'), ("같은 호스트명이 있는 랙 (옮김)", 'skipped'), ("지운 것", 'deleted')):
            if r[key]:
                w(self.style.WARNING(f"\n{title} {len(r[key])}:") if key in ('kept', 'skipped') else f"\n{title} {len(r[key])}:")
                for x in r[key]:
                    w(f"  {x}")
        if apply and (r['moved'] or r['buildings_moved'] or r['deleted']):
            folder = Path(getattr(settings, 'DATA_DIR', None) or settings.BASE_DIR) / 'backups'
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"site-arrange-{datetime.now():%Y%m%d-%H%M%S}.json"
            path.write_text(json.dumps(r['backup'], ensure_ascii=False, indent=1), encoding='utf-8')
            w(self.style.SUCCESS(f"\n백업: {path}\n되돌리기: python manage.py arrange_sites --undo {path}"))
        elif not apply:
            w("\n실제로 옮기려면: python manage.py arrange_sites --apply")


def undo_backup(data):
    return undo(data)
