"""서버 묶음 ↔ 구매 사양 서버: 이름이 맞는 서버부터 (2026-12-29 강재규)"""
from django.test import TestCase

from . import quote_service as qs
from .models import Quote, QuoteGroup, QuoteLine, ReviewCase, SpecItem


class ServerPairTest(TestCase):
    def setUp(self):
        self.case = ReviewCase.objects.create(title='짝')

    def servers(self, *names):
        for i, n in enumerate(names):
            SpecItem.objects.create(case=self.case, block='server', name=n, model='DL320 Gen12', qty=1, order=i, data={'cpu': 'Xeon 6511P'})

    def quote(self, *groups):
        q = Quote.objects.create(round=qs.create_round(self.case), vendor='v')
        for i, (label, qty) in enumerate(groups):
            g = QuoteGroup.objects.create(quote=q, order=i, label=label, desc='DL320gen12 16core', qty=qty, kind='server')
            QuoteLine.objects.create(quote=q, group=g, order=i, desc='Intel Xeon 6511P', qty=1, amount_supply=100, per_unit=True,
                                     category='cpu', part_key='cpu:' + qs._cpu('Xeon 6511P'))
        qs.auto_map(q)
        return q

    def pairs(self, q):
        return {g.label: [o.name for o in g.spec_items.order_by('order')] for g in q.groups.all()}

    def warns(self, q):
        return [w for w in qs.round_summary(q.round)['quotes'][0]['warnings'] if '이름이 맞는 서버' in w]

    def test_name_with_space(self):
        self.servers('ADMS DB-A', 'ADMS DB-S', 'ADMS Service-1', 'ADMS Service-2')
        q = self.quote(('ADMS DB', 1), ('ADMS Service', 1))
        self.assertEqual(self.pairs(q), {'ADMS DB': ['ADMS DB-A'], 'ADMS Service': ['ADMS Service-1']})
        self.assertEqual(self.warns(q), [])

    def test_first_group_does_not_take_others(self):
        """앞 묶음 수량이 더 많아도 뒤 묶음 이름의 서버를 가져가지 않음. 남는 서버로만 채움"""
        self.servers('ADMS Service-1', 'ADMS DB-A', 'SPARE')
        q = self.quote(('ADMS DB', 2), ('ADMS Service', 1))
        self.assertEqual(self.pairs(q), {'ADMS DB': ['ADMS DB-A', 'SPARE'], 'ADMS Service': ['ADMS Service-1']})

    def test_longer_name_first(self):
        self.servers('ADMS DB', 'ADMS')
        q = self.quote(('ADMS', 1), ('ADMS DB', 1))
        self.assertEqual(self.pairs(q), {'ADMS': ['ADMS'], 'ADMS DB': ['ADMS DB']})

    def test_unrelated_names_keep_order(self):
        self.servers('S2-A', 'S2-B', 'S2-C')
        q = self.quote(('T-ONE', 2), ('T-TWO', 1))
        self.assertEqual(self.pairs(q), {'T-ONE': ['S2-A', 'S2-B'], 'T-TWO': ['S2-C']})
        self.assertEqual(self.warns(q), [])

    def test_warn_old_wrong_pair(self):
        """예전에 잘못 짝지어진 견적은 자동으로 바꾸지 않고 알려 줌"""
        self.servers('ADMS DB-A', 'ADMS DB-S', 'ADMS Service-1')
        q = self.quote(('ADMS DB', 1), ('ADMS Service', 1))
        g = q.groups.get(label='ADMS Service')
        g.spec_items.set(SpecItem.objects.filter(name='ADMS DB-S'))
        qs.refill(q)
        self.assertEqual(self.pairs(q)['ADMS Service'], ['ADMS DB-S'])
        w = self.warns(q)
        self.assertEqual(len(w), 1)
        self.assertIn('ADMS Service-1', w[0])
