import re

from django.db import migrations

# 2차 규칙 (2026-12-16): 호스트명에도 스토리지 제품 낱말(PURESTORAGE·UNITY·SRD-PURE-AGS 등), Pure 모델명(FA X20 R4·X20R3)
# 서버 → 스토리지 쪽으로만 다시 분류 (이미 스토리지인 장비·화면에서 고친 값을 서버로 되돌리지 않음)
_RE = re.compile(
    r"UNITY|STORAGE|스토리지|PURE|FLASH\s*ARRAY|FLASHBLADE|NETAPP|\bFAS\s?\d|\bAFF\b|POWER\s*STORE|POWER\s*VAULT|POWER\s*SCALE|"
    r"ISILON|\bME[45]\d*\b|\bNAS\b|\bSAN\b|\bVNX|\bVMAX|POWERMAX|NIMBLE|ALLETRA|3PAR|PRIMERA|\bMSA\s?\d|\bEVA\b|"
    r"\bVSP\b|OCEANSTOR|COMPELLENT|EQUALLOGIC|DATA\s*DOMAIN|STOREONCE|STORWIZE|FLASHSYSTEM|SYNOLOGY|QNAP|"
    r"\bFA\s?-?X\d|\bX\d{2,3}\s?R\d\b", re.I)
_HOST = re.compile(r"(^|[^A-Z0-9])(STG|NAS)([^A-Z0-9]|$)", re.I)


def reclassify(apps, schema_editor):
    FieldAsset = apps.get_model("assets", "FieldAsset")
    ids = [a.id for a in FieldAsset.objects.filter(hw_type="server").only("id", "model_name", "product", "hostname")
           if _RE.search(f"{a.model_name or ''} {a.product or ''} {a.hostname or ''}") or _HOST.search(a.hostname or "")]
    FieldAsset.objects.filter(id__in=ids).update(hw_type="storage")


class Migration(migrations.Migration):
    dependencies = [("assets", "0010_fieldasset_hw_type")]
    operations = [migrations.RunPython(reclassify, migrations.RunPython.noop)]
