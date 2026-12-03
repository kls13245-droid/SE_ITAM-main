"""서버 시계가 틀렸던 동안 남은 시각을 한 번에 고친다 (기본은 미리 보기만).

이력은 원칙적으로 고치지 않는다. 서버 시계 오류처럼 '기록된 시각 자체가 틀린' 경우에만 쓰고,
고친 내역(누가·언제·어느 구간·얼마나·어떤 기록)은 '시각 정정 기록'(ClockFix) 표에 남는다.
'만든 자료'(심의 산출물)는 실행 기록 끝에도 정정 내용을 한 줄 덧붙인다.

예) 2026-12-03 오전, 서버 시계가 8시간 50분 빨랐을 때 (구간은 '잘못 기록된 시각' 기준, 한국 시간)
  python3 manage.py fix_clock_skew --start "2026-12-03 09:00" --end "2026-12-03 23:59" --shift=-8:50
  → 대상 목록·고친 시각을 확인한 뒤 같은 명령에 --apply 를 붙여 실행
  시계를 맞춘 뒤 정상으로 남은 기록이 같은 시간대에 섞여 있으면 --only ReviewOutput --ids 31,32 처럼 골라서 고친다.
"""
import re
from datetime import datetime, timedelta

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import models, transaction
from django.utils import timezone

from reviews.models import ClockFix, ReviewOutput


def parse_dt(s, label):
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M'):
        try:
            return timezone.make_aware(datetime.strptime(s.strip(), fmt))
        except ValueError:
            pass
    raise CommandError(f'{label} 형식이 올바르지 않습니다: {s} (예: "2026-12-03 09:00")')


def parse_shift(s):
    m = re.fullmatch(r'([+-]?)(\d{1,2}):(\d{2})', s.strip())
    if not m:
        raise CommandError(f'--shift 형식이 올바르지 않습니다: {s} (예: -8:50 = 8시간 50분 앞당김)')
    sec = int(m.group(2)) * 3600 + int(m.group(3)) * 60
    return -sec if m.group(1) == '-' else sec


def fmt(dt):
    return timezone.localtime(dt).strftime('%Y-%m-%d %H:%M:%S')


class Command(BaseCommand):
    help = '서버 시계 오류로 잘못 남은 시각을 고칩니다 (기본은 미리 보기, --apply 로 실제 반영).'

    def add_arguments(self, parser):
        parser.add_argument('--start', required=True, help='잘못 기록된 구간 시작 (기록된 시각 기준, 한국 시간)')
        parser.add_argument('--end', required=True, help='잘못 기록된 구간 끝 (기록된 시각 기준, 한국 시간)')
        parser.add_argument('--shift', required=True, help='옮길 시간 hh:mm. 시계가 빨랐으면 음수 (예: -8:50)')
        parser.add_argument('--apps', default='reviews',
                            help='고칠 앱 (쉼표로 여러 개). 기본 reviews(ADB 심의)만. 서버 장비 이력까지 고치려면 reviews,assets')
        parser.add_argument('--only', default='', help='이 표만 (모델 이름, 쉼표로. 예: ReviewOutput)')
        parser.add_argument('--ids', default='',
                            help='이 번호(id)만 (쉼표로). --only 와 같이 쓴다. 예: --only ReviewOutput --ids 31,32,33')
        parser.add_argument('--reason', default='서버 시계 오류 정정', help='사유 (기록에 남음)')
        parser.add_argument('--operator', default='', help='정정한 사람 (기록에 남음)')
        parser.add_argument('--apply', action='store_true', help='실제로 고친다 (없으면 미리 보기만)')

    def handle(self, *args, **o):
        start, end = parse_dt(o['start'], '--start'), parse_dt(o['end'], '--end')
        if end <= start:
            raise CommandError('--end 가 --start 보다 뒤여야 합니다.')
        shift = parse_shift(o['shift'])
        if not shift:
            raise CommandError('--shift 가 0입니다.')
        delta = timedelta(seconds=shift)
        only = {x.strip().lower() for x in o['only'].split(',') if x.strip()}
        try:
            ids = {int(x) for x in o['ids'].split(',') if x.strip()}
        except ValueError:
            raise CommandError('--ids 는 숫자를 쉼표로 이어 적어 주세요.')
        if ids and len(only) != 1:
            raise CommandError('--ids 는 --only 로 표 하나를 정해서 같이 써 주세요.')
        now = timezone.now()

        targets = []   # (model, pk, field, old, new)
        for label in [a.strip() for a in o['apps'].split(',') if a.strip()]:
            try:
                cfg = apps.get_app_config(label)
            except LookupError:
                raise CommandError(f'앱 {label} 이(가) 없습니다.')
            for model in cfg.get_models():
                if model is ClockFix or (only and model.__name__.lower() not in only):
                    continue
                fields = [f.attname for f in model._meta.concrete_fields if isinstance(f, models.DateTimeField)]
                for f in fields:
                    qs = model.objects.filter(**{f'{f}__gte': start, f'{f}__lte': end})
                    if ids:
                        qs = qs.filter(pk__in=ids)
                    for pk, old in qs.values_list('pk', f):
                        targets.append((model, pk, f, old, old + delta))

        if not targets:
            self.stdout.write('구간 안에 고칠 기록이 없습니다.')
            return
        self.stdout.write(f'구간 {fmt(start)} ~ {fmt(end)} (기록된 시각) / {o["shift"]} 옮김 / {len(targets)}건\n')
        for model, pk, f, old, new in sorted(targets, key=lambda t: (t[0].__name__, t[1], t[2])):
            mark = '  ← 고쳐도 아직 미래 시각' if new > now else ''
            self.stdout.write(f'  {model.__name__:<28} id={pk:<6} {f:<20} {fmt(old)} → {fmt(new)}{mark}')

        # 만든 자료는 번호 순서와 시각 순서가 맞는지 보여 준다 (구간을 잘못 잡았는지 알아보기 쉽게)
        fixed = {pk: new for model, pk, f, old, new in targets if model is ReviewOutput and f == 'created_at'}
        seq = [(oid, fixed.get(oid, t)) for oid, t in ReviewOutput.objects.order_by('id').values_list('id', 'created_at')]
        bad = [f'#{a[0]}({fmt(a[1])}) > #{b[0]}({fmt(b[1])})' for a, b in zip(seq, seq[1:]) if a[1] > b[1]]
        if bad:
            self.stdout.write(self.style.WARNING('\n만든 자료 번호 순서와 시각 순서가 어긋납니다 (구간·시간을 다시 확인해 주세요):'))
            for b in bad[:10]:
                self.stdout.write(f'  {b}')

        if not o['apply']:
            self.stdout.write(self.style.NOTICE('\n미리 보기입니다. 맞으면 같은 명령에 --apply 를 붙여 실행해 주세요.'))
            return

        with transaction.atomic():
            fix = ClockFix.objects.create(operator=o['operator'][:150], start=start, end=end, shift_seconds=shift,
                                          count=len(targets), reason=o['reason'][:255])
            detail = []
            for model, pk, f, old, new in targets:
                model.objects.filter(pk=pk).update(**{f: new})
                detail.append({'table': model.__name__, 'id': pk, 'field': f, 'old': fmt(old), 'new': fmt(new)})
                if model is ReviewOutput and f == 'created_at':
                    out = ReviewOutput.objects.get(pk=pk)
                    note = f'[시각 정정 #{fix.id}] {fmt(old)} → {fmt(new)} ({o["reason"]})'
                    ReviewOutput.objects.filter(pk=pk).update(log=(out.log.rstrip() + '\n' + note).lstrip())
            fix.detail = detail
            fix.save(update_fields=['detail'])
        self.stdout.write(self.style.SUCCESS(f'\n{len(targets)}건을 고쳤습니다. 정정 기록 #{fix.id} 에 남겼습니다.'))
