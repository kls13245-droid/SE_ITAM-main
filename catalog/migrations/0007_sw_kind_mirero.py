"""License 유형 '자사SW'를 'SW'로 합치고, 미래로 제조사 표기를 '미래로시스템'으로 맞춘다 (2026-12-15).

- 제조사 목록 '제조사_자사SW'의 값을 '제조사_SW'로 옮긴다 (없으면 만든다). '제조사_자사SW'는 지운다.
- 제품 목록 'SW_미래로'(예전 표기)가 있으면 값을 'SW_미래로시스템'으로 합친다 (예전 목록은 그대로 둔다).
- '제조사_SW' 별칭: 미래로·(주)미래로시스템·mirero 등 → 미래로시스템 (PPT·화면 어디서 적어도 같은 값)
- 심의건 구매 사양 줄(유형·제조사)은 reviews 0026에서 바꾼다.
되돌리면 '제조사_자사SW' 목록만 다시 만든다 (별칭·합친 값은 남김).
"""
from django.db import migrations

MAKER = '미래로시스템'
ALIASES = ['미래로', '(주)미래로시스템', '㈜미래로시스템', '미래로 시스템', '주식회사 미래로시스템', 'mirero', 'MIRERO', 'Mirero']


def _merge(lst, values):
    cur = list(lst.values or [])
    for v in values or []:
        if v not in cur:
            cur.append(v)
    if cur != (lst.values or []):
        lst.values = cur
        lst.save()


def forward(apps, schema_editor):
    MasterList = apps.get_model('catalog', 'MasterList')
    ValueAlias = apps.get_model('catalog', 'ValueAlias')
    sw, _ = MasterList.objects.get_or_create(name='제조사_SW', defaults={'group': '제조사', 'values': [], 'source': '화면에서 추가'})
    old = MasterList.objects.filter(name='제조사_자사SW').first()
    if old:
        _merge(sw, old.values)
        old.delete()
    vals = [MAKER if v in ALIASES or v.replace(' ', '') == MAKER else v for v in (sw.values or [])]
    _merge(sw, [MAKER])
    if vals != sw.values:   # 목록 안의 '미래로' 같은 표기도 '미래로시스템' 하나로
        sw.values = list(dict.fromkeys([MAKER, *[v for v in vals if v != MAKER]]))
        sw.save()
    prod, _ = MasterList.objects.get_or_create(name=f'SW_{MAKER}', defaults={'group': 'SW 제품', 'values': [], 'source': '화면에서 추가'})
    for name in ('SW_미래로', 'SW_mirero', 'SW_MIRERO'):
        o = MasterList.objects.filter(name=name).first()
        if o:
            _merge(prod, o.values)
    for a in ALIASES:
        ValueAlias.objects.update_or_create(list_name='제조사_SW', alias=a, defaults={'value': MAKER})


def backward(apps, schema_editor):
    MasterList = apps.get_model('catalog', 'MasterList')
    MasterList.objects.get_or_create(name='제조사_자사SW', defaults={'group': '제조사', 'values': [MAKER], 'source': '화면에서 추가'})


class Migration(migrations.Migration):
    dependencies = [('catalog', '0006_spec_results')]
    operations = [migrations.RunPython(forward, backward)]
