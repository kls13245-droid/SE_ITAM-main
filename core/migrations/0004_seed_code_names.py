import json
from pathlib import Path

from django.db import migrations


def seed(apps, schema_editor):
    CodeName = apps.get_model('core', 'CodeName')
    names = json.loads((Path(__file__).resolve().parent.parent / 'code_names.json').read_text(encoding='utf-8'))
    CodeName.objects.bulk_create([CodeName(code=k, name=v) for k, v in names.items()], ignore_conflicts=True)


class Migration(migrations.Migration):
    dependencies = [('core', '0003_code_name')]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
