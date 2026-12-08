# 2026-12-08 DB 재설계: ServerAsset의 S/N·IP·현장 장비 연결을 specs JSON에서 칸으로 꺼낸다.
#   1) 칸 추가 (S/N은 아직 고유 제약 없이)
#   2) specs에서 값 복사. 같은 S/N이 여러 대면 가장 먼저 등록된 장비만 S/N을 갖고,
#      나머지는 S/N을 비우고 specs['serial_number_dup']·설명에 원래 값을 남긴다 (데이터는 지우지 않음)
#   3) S/N 고유 제약 추가
# specs 안의 값은 그대로 둔다 (화면 호환용 사본).
import django.db.models.deletion
from django.db import migrations, models

IP_KEYS = ('mgmt_ip', 'public_ip', 'private_ip', 'virtual_ip')


def copy_from_specs(apps, schema_editor):
    ServerAsset = apps.get_model('assets', 'ServerAsset')
    FieldAsset = apps.get_model('assets', 'FieldAsset')
    field_ids = set(FieldAsset.objects.values_list('id', flat=True))
    seen = {}
    for s in ServerAsset.objects.order_by('id'):
        specs = dict(s.specs) if isinstance(s.specs, dict) else {}
        sn = str(specs.get('serial_number') or '').strip()
        if sn:
            key = sn.upper()
            if key in seen:
                specs['serial_number_dup'] = sn
                specs['serial_number'] = ''
                note = f"[DB 재설계 2026-12-08] S/N {sn}이(가) 장비 #{seen[key]}와 겹쳐 비웠습니다. 확인 후 다시 넣어 주세요."
                s.description = (s.description + '\n' + note).strip() if s.description else note
                sn = ''
            else:
                seen[key] = s.id
        s.serial_number = sn or None
        for k in IP_KEYS:
            setattr(s, k, str(specs.get(k) or '').strip())
        fid = specs.get('field_asset_id')
        try:
            fid = int(fid) if fid not in (None, '') else None
        except (TypeError, ValueError):
            fid = None
        s.field_asset_id = fid if fid in field_ids else None
        s.specs = specs
        s.save(update_fields=['serial_number', *IP_KEYS, 'field_asset', 'specs', 'description'])


class Migration(migrations.Migration):

    dependencies = [
        ('assets', '0007_user_setting'),
    ]

    operations = [
        migrations.AddField('serverasset', 'serial_number',
                            models.CharField(blank=True, max_length=100, null=True, verbose_name='S/N')),
        migrations.AddField('serverasset', 'mgmt_ip',
                            models.CharField(blank=True, max_length=200, verbose_name='관리 IP (iDRAC/iLO)')),
        migrations.AddField('serverasset', 'public_ip',
                            models.CharField(blank=True, max_length=200, verbose_name='Public IP')),
        migrations.AddField('serverasset', 'private_ip',
                            models.CharField(blank=True, max_length=200, verbose_name='Private IP')),
        migrations.AddField('serverasset', 'virtual_ip',
                            models.CharField(blank=True, max_length=200, verbose_name='Virtual IP')),
        migrations.AddField('serverasset', 'field_asset',
                            models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                              related_name='rack_servers', to='assets.fieldasset',
                                              verbose_name='연결된 현장 장비')),
        migrations.AddField('historicalserverasset', 'serial_number',
                            models.CharField(blank=True, db_index=True, max_length=100, null=True, verbose_name='S/N')),
        migrations.AddField('historicalserverasset', 'mgmt_ip',
                            models.CharField(blank=True, max_length=200, verbose_name='관리 IP (iDRAC/iLO)')),
        migrations.AddField('historicalserverasset', 'public_ip',
                            models.CharField(blank=True, max_length=200, verbose_name='Public IP')),
        migrations.AddField('historicalserverasset', 'private_ip',
                            models.CharField(blank=True, max_length=200, verbose_name='Private IP')),
        migrations.AddField('historicalserverasset', 'virtual_ip',
                            models.CharField(blank=True, max_length=200, verbose_name='Virtual IP')),
        migrations.AddField('historicalserverasset', 'field_asset',
                            models.ForeignKey(blank=True, db_constraint=False, null=True,
                                              on_delete=django.db.models.deletion.DO_NOTHING, related_name='+',
                                              to='assets.fieldasset', verbose_name='연결된 현장 장비')),
        migrations.RunPython(copy_from_specs, migrations.RunPython.noop),
        migrations.AlterField('serverasset', 'serial_number',
                              models.CharField(blank=True, max_length=100, null=True, unique=True, verbose_name='S/N')),
    ]
