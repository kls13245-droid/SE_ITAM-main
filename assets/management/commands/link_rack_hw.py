"""사이트 현황 랙에 H/W 현황 연결 없이 들어간 서버·스토리지를 H/W 현황에 연결·등록 (2026-12-24)

    python3 manage.py link_rack_hw            # 확인만
    python3 manage.py link_rack_hw --apply    # 같은 S/N H/W 장비가 있으면 연결, 없으면 새로 만듦

스위치·KVM 은 H/W 현황에 넣지 않는다. 랙에 놓인 장비만 본다.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from assets.models import ServerAsset
from assets.services import ensure_field_asset


class Command(BaseCommand):
    help = '랙에만 있고 H/W 현황에 없는 서버·스토리지를 연결·등록합니다 (기본 확인만).'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    def handle(self, apply=False, **o):
        qs = (ServerAsset.objects.filter(field_asset__isnull=True, rack__isnull=False)
              .select_related('rack__building__campus').order_by('rack__building__name', 'rack__name', '-start_u'))
        plan = []
        for s in qs:
            how, info = ensure_field_asset(s, dry_run=True)
            if how:
                plan.append((s, how, info))
        w = self.stdout.write
        link = [p for p in plan if p[1] == 'linked']
        new = [p for p in plan if p[1] == 'created']
        w(f"랙에만 있고 H/W 현황에 연결 안 된 서버·스토리지 {len(plan)}대 (같은 S/N 연결 {len(link)} · 새로 등록 {len(new)})")
        for s, how, i in plan:
            w(f"  [{'연결' if how == 'linked' else '새로'}] {s.rack.building.campus.name} > {s.rack.building.name} > {s.rack.name} "
              f"{s.start_u}U  {s.hostname}  ({'H/W ' + i['existing'] if how == 'linked' else i['complex'] + ' · ' + i['site_group']}"
              f"{' · S/N ' + i['serial_number'] if i['serial_number'] else ' · S/N 없음'})")
        if not apply:
            w("\n(확인만 했습니다. 저장하려면 --apply)")
            return
        with transaction.atomic():
            for s, _, _ in plan:
                ensure_field_asset(s)
        w(self.style.SUCCESS(f"\n저장했습니다: {len(plan)}대"))
