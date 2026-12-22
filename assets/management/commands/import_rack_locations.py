"""monday '[납품] 서버 현황' 보드의 장소·위치를 MiSM 랙 위치(층·실·X·Y·메모)로 가져온다 (2026-12-22)

    python3 manage.py import_rack_locations                 # 확인만 (아무것도 안 바꿈)
    python3 manage.py import_rack_locations --apply         # 빈 칸만 채움
    python3 manage.py import_rack_locations --apply --overwrite   # 이미 있는 값도 monday 값으로
    python3 manage.py import_rack_locations --file items.json     # monday 대신 파일 [{name, place, pos}]

monday 토큰은 /etc/itam/monday.env 의 MONDAY_API_TOKEN (PJT 코드 가져오기와 같음). monday에는 읽기만 한다.
"""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from assets import rack_locations as rl

LABEL = {'floor': '층', 'room': '실·구역', 'x': 'X', 'y': 'Y', 'location': '메모'}


class Command(BaseCommand):
    help = 'monday 납품 서버 현황의 장소·위치를 MiSM 랙 위치로 가져옵니다 (기본 확인만).'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='실제로 저장')
        parser.add_argument('--overwrite', action='store_true', help='이미 값이 있는 칸도 바꿈')
        parser.add_argument('--file', help='monday 대신 읽을 JSON 파일')
        parser.add_argument('--board', help='monday 보드 ID (기본 5404074863)')

    def handle(self, apply=False, overwrite=False, file=None, board=None, **o):
        if file:
            with open(file, encoding='utf-8') as fh:
                items = json.load(fh)
        else:
            from core.monday import MondayError
            try:
                items = rl.fetch_board(board)
            except MondayError as e:
                raise CommandError(str(e))
        changes, misses, notes = rl.plan(items, overwrite=overwrite)
        w = self.stdout.write
        todo = [c for c in changes if c['diff']]
        w(f"monday 항목 {len(items)}건 중 장소·위치가 있는 항목을 MiSM 랙과 맞춰 봤습니다.")
        w(self.style.SUCCESS(f"\n■ 바뀔 랙 {len(todo)}개") if todo else "\n■ 바뀔 랙 없음")
        for c in todo:
            extra = []
            if c['site_rule']:
                extra.append(f"건물 이름 '{c['site_rule']}'로 맞춤")
            if c['shared'] > 1:
                extra.append(f"같은 제품 랙 {c['shared']}개에 같은 위치")
            w(f"  {c['path']}  ← {c['item']}" + (f"  ({', '.join(extra)})" if extra else ''))
            for f, (old, new) in c['diff'].items():
                w(f"      {LABEL[f]}: {old or '(빈칸)'} → {new}")
        same = len(changes) - len(todo)
        if same:
            w(f"\n■ 이미 같은 값이거나 값이 있어 건너뛴 랙 {same}개" + ('' if overwrite else ' (--overwrite 로 덮어쓰기)'))
        w(self.style.WARNING(f"\n■ MiSM 랙을 못 찾은 항목 {len(misses)}건") if misses else "\n■ 못 찾은 항목 없음")
        for m in misses:
            w(f"  {m}")
        if notes:
            w(self.style.WARNING(f"\n■ 위치 값 확인 필요 {len(notes)}건"))
            for n in notes:
                w(f"  {n}")
        if apply:
            with transaction.atomic():
                n = rl.apply(changes)
            w(self.style.SUCCESS(f"\n저장했습니다: 랙 {n}개"))
        else:
            w("\n(확인만 했습니다. 저장하려면 --apply)")
