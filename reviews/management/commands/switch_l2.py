"""25G 스위치 유형 L3 → L2 (2026-12-28). 기본은 목록만, --apply 로 고른 줄만 반영

  python manage.py switch_l2                  # 25G L3로 적힌 구매 사양 줄 목록
  python manage.py switch_l2 --apply 219 233  # 그 줄만 L2로 (먼저 ./backup-db.sh 로 백업)
  python manage.py switch_l2 --apply all      # 진행 중인 심의건의 줄 모두
완료된 심의건은 제출한 자료와 맞도록 바꾸지 않는다. 실제로 L3(라우팅)로 쓰는 장비는 고르지 않으면 된다.
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from reviews.models import ReviewCase, SpecItem

L3 = re.compile(r'(25\s*G\s*)L3', re.I)
REASON = '25G 스위치 L3 → L2'


class Command(BaseCommand):
    help = '25G L3 Switch로 적힌 구매 사양 줄을 25G L2 Switch로 (기본 목록만)'

    def add_arguments(self, parser):
        parser.add_argument('--apply', nargs='+', metavar='줄번호', help="바꿀 줄 번호들 또는 all")

    def handle(self, *args, **opts):
        rows = [it for it in SpecItem.objects.filter(block='nw').select_related('case').order_by('case_id', 'id')
                if L3.search(it.kind or '') or L3.search(it.name or '')]
        done = [it for it in rows if ReviewCase.STATUS_STAGE.get(it.case.status) == 'DONE']
        todo = [it for it in rows if it not in done]
        for title, group in (('바꿀 수 있는 줄 (진행 중)', todo), ('그대로 두는 줄 (완료된 심의건)', done)):
            self.stdout.write(f'== {title}: {len(group)}건')
            for it in group:
                self.stdout.write(f'  [{it.id}] #{it.case_id} {it.case.title} · {it.kind} · {it.name or "(자동 이름)"} · {it.maker} {it.model}')
        pick = opts['apply']
        if not pick:
            self.stdout.write(self.style.SUCCESS('목록만 보여 줬습니다. 바꾸려면 --apply 줄번호 … 또는 --apply all'))
            return
        if pick != ['all']:
            ids = {str(it.id) for it in todo}
            bad = [p for p in pick if p not in ids]
            if bad:
                raise CommandError(f"바꿀 수 있는 줄이 아닙니다: {', '.join(bad)} (아무것도 바꾸지 않았습니다)")
            todo = [it for it in todo if str(it.id) in pick]
        with transaction.atomic():
            for it in todo:
                it.kind, it.name = L3.sub(r'\1L2', it.kind or ''), L3.sub(r'\1L2', it.name or '')
                it._change_reason = REASON
                it.save()
        self.stdout.write(self.style.SUCCESS(f'{len(todo)}건을 L2로 바꿨습니다.'))
