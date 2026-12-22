"""심의·견적 건의 라인을 PJT 코드 기준으로 한 번에 맞춤 (2026-12-22 강재규)

라인명 '마스크개발'·'마스크개발팀'처럼 갈린 건 → PJT 코드의 라인 코드(SECMSK) + 정리한 라인명. 정리한 이름을 고친 뒤 다시 실행해도 된다.
그냥 실행하면 바뀔 내용만 보여 주고, --apply를 붙여야 저장한다 (바꾼 내용은 변경 이력에 남음).
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from reviews.models import ReviewCase
from reviews.quote_service import apply_line


class Command(BaseCommand):
    help = '심의·견적 건의 라인을 PJT 코드 기준으로 맞춤 (기본은 미리 보기)'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='실제로 저장')

    def handle(self, *args, apply=False, **kw):
        changed, no_code = 0, []
        with transaction.atomic():
            for case in ReviewCase.objects.order_by('id'):
                old = case.line
                updated = case.updated_at
                if apply_line(case, case.line_code):
                    ReviewCase.objects.filter(pk=case.pk).update(updated_at=updated)   # 목록 순서가 바뀌지 않게
                    changed += 1
                    self.stdout.write(f"  #{case.id} {case.title}: {old or '(빈칸)'} → {case.line} ({case.line_code})")
                elif not case.line_code:
                    no_code.append(case)
            if not apply:
                transaction.set_rollback(True)
        for c in no_code:
            self.stdout.write(f"  PJT 코드 없음 (그대로 둠) #{c.id} {c.title}: {c.line or '(빈칸)'}")
        self.stdout.write(f"{changed}건 {'바꿈' if apply else '바뀔 예정 (저장하려면 --apply)'}, PJT 코드 없는 건 {len(no_code)}건")
