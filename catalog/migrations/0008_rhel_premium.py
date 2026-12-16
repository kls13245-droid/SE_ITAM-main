"""RHEL 에디션 'Enterprise' → 'Premium' (2026-12-16, 강재규 요청).

'Enterprise'는 RHEL 에디션이 아니라 제품명(Red Hat Enterprise Linux)의 일부입니다.
RHEL 구독 에디션은 Self-support / Standard / Premium(지원 수준)이고, DELL OEM은 Premium입니다.
- CIS 코드 품목 'RedHatLinux 구독 9.5 Enterprise'(이름 관리자 code_RedHatLinux_구독_9_5_Enterprise) →
  '… Premium'으로 이름을 바꿉니다. CIS 코드는 그대로 옮깁니다. 같은 이름의 Premium 품목이 이미 있으면
  Enterprise 품목을 지우고, Premium 품목의 CIS 코드가 비어 있을 때만 코드를 옮겨 줍니다.
- 에디션 목록(RedHatLinux_구독_Edition, RedHatLinux_Edition): Enterprise를 빼고 Premium·Standard를 둡니다
  (HPE OEM·고객사 계약은 Standard일 수 있어 남겨 둠).
- 별칭: PPT에 'Enterprise'로 적혀 있어도 Premium으로 들어오게 합니다.
- 심의건 License 줄의 에디션은 reviews 0028에서 바꿉니다.
되돌리기는 하지 않습니다 (Enterprise는 잘못된 표기라 다시 만들지 않음).
"""
import re

from django.db import migrations

PRODUCTS = ('RedHatLinux 구독', 'RedHatLinux')
EDITION_LISTS = [p.replace(' ', '_') + '_Edition' for p in PRODUCTS]
OLD, NEW = 'Enterprise', 'Premium'
NAME_RE = re.compile(r'^(RedHatLinux[ _]*(?:구독)?\b.*?)[ _]Enterprise$', re.I)
KEY_RE = re.compile(r'^(code_RedHatLinux.*?)_Enterprise$', re.I)


def forward(apps, schema_editor):
    PartCode = apps.get_model('catalog', 'PartCode')
    MasterList = apps.get_model('catalog', 'MasterList')
    ValueAlias = apps.get_model('catalog', 'ValueAlias')

    for p in list(PartCode.objects.filter(name__iregex=r'^RedHatLinux.*Enterprise$')):
        m = NAME_RE.match(p.name)
        if not m:
            continue
        new_name = f'{m.group(1)} {NEW}'
        km = KEY_RE.match(p.key or '')
        new_key = f'{km.group(1)}_{NEW}' if km else p.key
        same = PartCode.objects.filter(name__iexact=new_name, vendor=p.vendor).exclude(pk=p.pk).first()
        if same:
            if not same.cis_code and p.cis_code:
                same.cis_code = p.cis_code
                same.save()
            p.delete()
            continue
        p.name, p.key = new_name, new_key
        p.save()

    for name in EDITION_LISTS:
        lst = MasterList.objects.filter(name=name).first()
        if not lst:
            continue
        vals = [v for v in (lst.values or []) if str(v).strip().upper() != OLD.upper()]
        for v in (NEW, 'Standard'):
            if v not in vals:
                vals.append(v)
        vals = [NEW] + [v for v in vals if v != NEW]   # Premium을 맨 앞에
        if vals != lst.values:
            lst.values = vals
            lst.save()
        ValueAlias.objects.update_or_create(list_name=name, alias=OLD, defaults={'value': NEW})


class Migration(migrations.Migration):
    dependencies = [('catalog', '0007_sw_kind_mirero')]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
