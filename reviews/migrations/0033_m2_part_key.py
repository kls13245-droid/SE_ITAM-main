"""견적 줄의 부품 열쇠(part_key)에서 M.2를 SSD와 나눈다 (2026-12-22 강재규).

예전 기준은 'M.2 480GB (BOSS-N1 …)'도 'disk:480GB SSD'로 적었다. 부품별 가격 추이에서 M.2와 SSD가 섞이므로
품명에 M.2·BOSS·NS204i가 있는 줄만 'disk:480GB M.2'로 고친다. 금액·품명은 바꾸지 않는다.
"""
import re

from django.db import migrations

M2 = re.compile(r'(?<![A-Z0-9])M\.?2(?![0-9A-Z])|\bBOSS\b|\bNS204', re.I)


def _swap(apps, pick):
    Line = apps.get_model('reviews', 'QuoteLine')
    for ln in Line.objects.filter(category='disk', part_key__startswith='disk:').only('id', 'desc', 'part_key').iterator():
        new = pick(ln)
        if new and new != ln.part_key:
            Line.objects.filter(pk=ln.pk).update(part_key=new)


def forward(apps, schema_editor):
    _swap(apps, lambda ln: re.sub(r'(GB) (?:SSD|NVME)$', r'\1 M.2', ln.part_key) if M2.search(ln.desc or '') else '')


def backward(apps, schema_editor):
    _swap(apps, lambda ln: re.sub(r'(GB) M\.2$', r'\1 ' + ('NVME' if 'NVME' in (ln.desc or '').upper() else 'SSD'), ln.part_key))


class Migration(migrations.Migration):
    dependencies = [('reviews', '0032_fill_quote_price_date')]
    operations = [migrations.RunPython(forward, backward)]
