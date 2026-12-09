"""License 유형 '자사SW'(미래로 제품)용 선택 목록 (2026-12-09).

제조사 목록 '제조사_자사SW'에 '미래로시스템'을 넣고, 제품 목록 'SW_미래로시스템'은 빈 목록으로 만든다.
제품 이름은 화면 '＋ 목록에 추가'로 넣는다 (이미 있는 목록·값은 건드리지 않음).
"""
from django.db import migrations

MAKER = '미래로시스템'


def add(apps, schema_editor):
    MasterList = apps.get_model('catalog', 'MasterList')
    lst, _ = MasterList.objects.get_or_create(name='제조사_자사SW', defaults={'group': '제조사', 'values': [], 'source': '화면에서 추가'})
    if MAKER not in (lst.values or []):
        lst.values = [*(lst.values or []), MAKER]
        lst.save()
    MasterList.objects.get_or_create(name=f'SW_{MAKER}', defaults={'group': 'SW 제품', 'values': [], 'source': '화면에서 추가'})


class Migration(migrations.Migration):
    dependencies = [('catalog', '0002_move_content_types')]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
