"""심의건 License 줄: RHEL 에디션 'Enterprise' → 'Premium' (2026-12-16). 목록·CIS 품목은 catalog 0008."""
from django.db import migrations

PRODUCTS = {'REDHATLINUX구독', 'REDHATLINUX'}


def forward(apps, schema_editor):
    SpecItem = apps.get_model('reviews', 'SpecItem')
    for it in SpecItem.objects.filter(block='license'):
        d = it.data or {}
        if str(it.model or '').replace(' ', '').replace('_', '').upper() not in PRODUCTS:
            continue
        if str(d.get('edition') or '').strip().upper() == 'ENTERPRISE':
            it.data = {**d, 'edition': 'Premium'}
            it.save(update_fields=['data'])


class Migration(migrations.Migration):
    dependencies = [('reviews', '0027_sw_kind_mirero'), ('catalog', '0008_rhel_premium')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
