"""25G 스위치 유형 L2 기본 (2026-12-28)"""
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from . import revision, spec
from .models import ReviewCase, SpecItem


def sw(kind='25G L3 Switch', **kw):
    return {'block': 'nw', 'kind': kind, 'name': '', 'usage': '', 'maker': 'DELL', 'model': 'S5248F-ON', 'qty': 1,
            'origin': 'new', 'note': '', 'data': {'spec': ''}, **kw}


class SwitchL2Test(TestCase):
    def test_default(self):
        self.assertIn('25G L2 Switch', spec.NW_KINDS)
        self.assertIn('25G L3 Switch', spec.NW_KINDS)
        self.assertEqual(spec.default_name(sw('25G L2 Switch'))[0], '25G L2 스위치')
        self.assertEqual(spec.default_name(sw())[0], '25G L3 스위치')
        self.assertEqual(spec._host_name(sw('25G L2 Switch')), '25G L2 스위치')
        self.assertEqual(spec._legacy_switch({'block': 'etc', 'kind': '25G스위치'})['kind'], '25G L2 Switch')

    def test_old_document_matches(self):
        """L2로 바꾼 뒤 예전 문서(L3)를 올려도 같은 장비, 유형이 L3로 되돌아가지 않음"""
        old, cur = sw(id=1), sw('25G L2 Switch', id=1)
        self.assertEqual(revision._diff_items([old], [dict(old)], [], [cur], 'xlsx'), [])
        out = revision._diff_items([old], [dict(old, qty=2)], [], [cur], 'xlsx')
        self.assertEqual([(c['path'], c['item_id'], c['can_apply']) for c in out], [('qty', 1, True)])
        # 문서에서 직접 L2로 고친 것도 삭제·추가로 보이지 않음
        self.assertEqual(revision._diff_items([old], [dict(cur)], [], [cur], 'xlsx'), [])

    def test_document_l3_to_l2(self):
        """ITAM은 L3인데 수정본에서 L2로 고침 → 같은 줄의 유형 변경"""
        old = sw(id=1)
        out = revision._diff_items([old], [sw('25G L2 Switch')], [], [old], 'xlsx')
        self.assertEqual([(c['type'], c['path'], c['after'], c['item_id']) for c in out], [('field', 'kind', '25G L2 Switch', 1)])

    def test_command(self):
        a = ReviewCase.objects.create(title='진행', product='A', line='L')
        b = ReviewCase.objects.create(title='완료', product='A', line='L', status='DONE')
        mk = lambda c, **k: SpecItem.objects.create(case=c, **{x: v for x, v in sw(**k).items()})
        one, two, fin = mk(a, name='25G L3 Switch'), mk(a), mk(b)
        kinds = lambda: [SpecItem.objects.get(pk=x.pk).kind[4:6] for x in (one, two, fin)]
        call_command('switch_l2', stdout=StringIO())
        self.assertEqual(kinds(), ['L3', 'L3', 'L3'])
        with self.assertRaises(CommandError):
            call_command('switch_l2', apply=[str(one.id), str(fin.id)], stdout=StringIO())
        self.assertEqual(kinds(), ['L3', 'L3', 'L3'])
        call_command('switch_l2', apply=[str(one.id)], stdout=StringIO())
        self.assertEqual(kinds(), ['L2', 'L3', 'L3'])
        self.assertEqual(SpecItem.objects.get(pk=one.pk).name, '25G L2 Switch')
        call_command('switch_l2', apply=['all'], stdout=StringIO())
        self.assertEqual(kinds(), ['L2', 'L2', 'L3'])
