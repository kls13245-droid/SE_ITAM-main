"""장비·부품 표기 통일 (2026-12-21). 기본은 미리 보기, --apply 로 반영

  python manage.py unify_specs            # 바꿀 것만 보여 줌
  python manage.py unify_specs --apply    # 반영 (먼저 ./backup-db.sh 로 백업)
"""
from django.core.management.base import BaseCommand

from catalog.spec_unify import run


class Command(BaseCommand):
    help = '장비 모델명·Spec 표기를 표준으로 통일 (기본 미리 보기, --apply 반영)'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='DB에 반영')

    def handle(self, *args, **opts):
        report = run(apply=opts['apply'])
        titles = {'assets': '장비 모델명', 'lists': '선택 목록·별칭', 'items': '구매 사양 줄', 'model_specs': '모델별 Spec'}
        for key, rows in report.items():
            self.stdout.write(f'== {titles[key]}: {len(rows)}건')
            for r in rows:
                note = f"  ({r['note']})" if r['note'] else ''
                self.stdout.write(f"  [{r['table']} {r['id']}] {r['old']} → {r['new']}{note}")
        self.stdout.write(self.style.SUCCESS('반영했습니다.' if opts['apply'] else '미리 보기입니다. 반영하려면 --apply'))
