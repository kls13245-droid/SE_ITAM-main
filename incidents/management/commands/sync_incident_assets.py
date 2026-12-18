"""기존 장애·유지보수 건을 H/W 현황 상태에 한 번에 맞춤 (2026-12-18 강민수, B)

H/W 현황 장비와 연결된 진행 중·대기·보류 건이 대상.
- 유지보수(MAINT)가 아닌 건의 빈 원인은 제목에 F/W·펌웨어가 있으면 'F/W(펌웨어)', 아니면 '기타'로 채움 → 장비 '확인 필요'
- 원인이 있는 건은 그 원인대로 (H/W Parts 불량 → 'Parts 교체 필요' + 부품 Fault)
같은 규칙을 두 번 돌려도 이미 맞춘 장비는 그대로 (바뀔 것 0건).

  python3 manage.py sync_incident_assets          # 확인만 (아무것도 안 바꿈)
  python3 manage.py sync_incident_assets --apply  # 반영
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from incidents.models import Incident
from incidents.sync import OPEN, apply_incident


class Command(BaseCommand):
    help = '장비와 연결된 진행 중 장애·유지보수 건을 H/W 현황 상태에 맞춤 (기본: 확인만, --apply 로 반영)'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='실제로 반영')

    def handle(self, *args, **opts):
        apply = opts['apply']
        incs = (Incident.objects.filter(status__in=OPEN, field_asset__isnull=False)
                .select_related('field_asset').order_by('occurred_on', 'id'))
        rows, skipped = [], 0
        with transaction.atomic():
            for inc in incs:
                if inc.kind == 'MAINT' and not inc.cause:
                    skipped += 1
                    continue
                a = inc.field_asset
                before = a.status or '-'
                filled = not inc.cause
                text = apply_incident(inc)
                filled = inc.get_cause_display() if filled else ''
                if text:
                    a.refresh_from_db()
                    rows.append((inc, a, before, filled, text))
            if not apply:
                transaction.set_rollback(True)

        hw = {'server': '서버', 'storage': '스토리지'}
        for inc, a, before, filled, text in rows:
            self.stdout.write(f"#{inc.id} [{inc.get_kind_display()}] {inc.title}\n"
                              f"    {hw.get(a.hw_type, a.hw_type)} {a.hostname}: {before} → {a.status}"
                              f"{f'  (빈 원인 → {filled})' if filled else ''}  | {text.replace('H/W 현황 자동 반영: ', '')}")
        self.stdout.write('')
        self.stdout.write(f"바뀔 장비 {len(rows)}건, 원인 없는 유지보수 건 {skipped}건은 건너뜀")
        if apply:
            self.stdout.write(self.style.SUCCESS('반영했습니다.'))
        else:
            self.stdout.write(self.style.WARNING('확인만 했습니다. 반영하려면 --apply 를 붙여 다시 실행하세요.'))
