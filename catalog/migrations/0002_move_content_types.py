# 2026-12-08: 기준정보 표의 Django 콘텐츠 형식(권한·관리자 기록이 가리키는 것)을 reviews → catalog로 옮긴다.
#   이미 catalog 쪽이 있으면 건드리지 않는다. 새 DB에서는 옮길 것이 없어 아무 일도 하지 않는다.
from django.db import migrations

MODELS = ['partcode', 'valuealias', 'masterlist', 'cpuspec', 'serverslotspec', 'modelspeclink',
          'historicalpartcode', 'historicalvaluealias', 'historicalmasterlist', 'historicalcpuspec',
          'historicalserverslotspec', 'historicalmodelspeclink']


def move(apps, schema_editor, src='reviews', dst='catalog'):
    ContentType = apps.get_model('contenttypes', 'ContentType')
    for name in MODELS:
        old = ContentType.objects.filter(app_label=src, model=name).first()
        if old and not ContentType.objects.filter(app_label=dst, model=name).exists():
            old.app_label = dst
            old.save(update_fields=['app_label'])


def back(apps, schema_editor):
    move(apps, schema_editor, src='catalog', dst='reviews')


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0001_initial'),
        ('contenttypes', '0002_remove_content_type_name'),
    ]

    operations = [migrations.RunPython(move, back)]
