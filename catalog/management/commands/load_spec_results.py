from django.core.management.base import BaseCommand, CommandError

from catalog import spec_score


class Command(BaseCommand):
    help = ('SPEC CPU 결과 파일을 넣는다 (CPU 점수 계산용). 파일을 안 주면 저장소 보관본(catalog/data/spec)을 넣는다. '
            "새 파일: spec.org 결과 검색의 'Dump All Records As CSV'로 받은 CSV")

    def add_arguments(self, parser):
        parser.add_argument('files', nargs='*', help='spec.org CSV (또는 .csv.gz) 경로')
        parser.add_argument('--note', default='', help='메모')

    def handle(self, *args, **opts):
        files = opts['files'] or spec_score.bundled_files()
        if not files:
            raise CommandError('넣을 파일이 없습니다')
        for f in files:
            try:
                snap = spec_score.import_file(f, note=opts['note'])
            except (OSError, ValueError) as e:
                raise CommandError(f'{f}: {e}')
            self.stdout.write(f"{snap.get_suite_display()} {snap.file_name}: {snap.row_count}건"
                              f"{' (점수 계산에 사용)' if snap.is_active else ''}")
