"""심의건 구매 사양 License 줄: 유형 '자사SW' → 'SW', 미래로 제조사 표기 → '미래로시스템' (2026-12-15).
목록 쪽은 catalog 0006. 되돌리면 제조사가 미래로시스템인 SW 줄을 '자사SW'로 돌린다."""
import re

from django.db import migrations

MAKER = '미래로시스템'
KEYS = {'미래로시스템', '미래로', 'MIRERO', 'MIREROSYSTEM', 'MIREROSYSTEMS', '미래로시스템즈'}


def _mirero(m):
    s = re.sub(r'\(주\)|주식회사|㈜', '', str(m or ''))
    return re.sub(r'[^0-9A-Z가-힣]', '', s.upper()) in KEYS


def forward(apps, schema_editor):
    SpecItem = apps.get_model('reviews', 'SpecItem')
    for it in SpecItem.objects.filter(block='license'):
        kind, maker = it.kind, it.maker
        if (it.kind or '').replace(' ', '').upper() == '자사SW':
            it.kind = 'SW'
        if _mirero(it.maker):
            it.maker = MAKER
        if (kind, maker) != (it.kind, it.maker):
            it.save(update_fields=['kind', 'maker'])


def backward(apps, schema_editor):
    SpecItem = apps.get_model('reviews', 'SpecItem')
    SpecItem.objects.filter(block='license', kind='SW', maker=MAKER).update(kind='자사SW')


class Migration(migrations.Migration):
    dependencies = [('reviews', '0026_diagram_ppt_dbms_kind'), ('catalog', '0007_sw_kind_mirero')]
    operations = [migrations.RunPython(forward, backward)]
