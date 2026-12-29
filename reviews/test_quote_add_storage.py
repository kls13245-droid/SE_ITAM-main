"""견적서 스토리지 줄 → 구매 사양에 추가, 모델이 다를 때 확인 (2026-12-29 강재규)"""
import json

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from catalog.models import MasterList

from . import quote_service as qs
from .models import Quote, QuoteGroup, QuoteLine, ReviewCase, SpecItem
from .quote_add_storage import model_text, same_storage


class SameStorageTest(SimpleTestCase):
    def test_same(self):
        for m in ('Unity380', 'Unity 380', 'Unity XT 380', 'Dell Unity XT 380'):
            self.assertTrue(same_storage(m, 'Dell Unity380'), m)
        for m in ('PowerStore 500T', 'Unity XT 480', 'MSA 2060'):
            self.assertFalse(same_storage(m, 'Dell Unity380'), m)
        self.assertTrue(model_text('Dell Unity380'))
        for t in ('컨트롤러 본체', 'Storage Controller', 'Drive 800GB'):
            self.assertFalse(model_text(t), t)


class AddStorageTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('kjg', password='pw')
        self.client.login(username='kjg', password='pw')
        MasterList.objects.create(name='제조사_스토리지', values=['HPE', 'DELL'])
        MasterList.objects.create(name='스토리지모델_DELL', values=['PowerStore 500T', 'Unity XT 380'])
        self.case = ReviewCase.objects.create(title='스토리지')
        for i, (b, n) in enumerate((('server', 'DB'), ('etc', 'Rack'), ('license', 'RHEL'))):
            SpecItem.objects.create(case=self.case, block=b, name=n, model=n, qty=1, order=i)
        self.rnd = qs.create_round(self.case)
        self.q, self.line = self.quote()

    def quote(self, desc='Dell Unity380', rnd=None, count=12):
        q = Quote.objects.create(round=rnd or self.rnd, vendor='투비던아이티')
        g = QuoteGroup.objects.create(quote=q, order=0, desc='델 스토리지', qty=1, kind='section')
        ln = QuoteLine.objects.create(quote=q, group=g, order=1, row=85, desc=desc, qty=1, amount_supply=196_737_000, category='controller')
        for i, (t, n) in enumerate((('- 16G FC * 8port, 10G OPT * 4port', None),
                                    ('800GB SSD(삼성)  (R6(8+2), HS * 1ea 포함)  Usable 5TB', count), ('5year warranty (디스크미반납)', 1)), 2):
            QuoteLine.objects.create(quote=q, order=i, row=84 + i, desc=t, qty=n, amount_supply=0, category='note')   # 실제 파일처럼 묶음 없음
        sw = QuoteGroup.objects.create(quote=q, order=1, desc='소프트웨어', qty=1, kind='section')
        QuoteLine.objects.create(quote=q, group=sw, order=5, row=90, desc='소프트웨어', qty=1, amount_supply=100, head=True)
        QuoteLine.objects.create(quote=q, order=6, row=99, desc='Drive 1.92TB SSD', qty=9, amount_supply=0, category='note')   # 다른 묶음 뒤
        return q, ln

    def url(self, ln=None):
        return f'/api/reviews/quote-lines/{(ln or self.line).id}/add-spec/'

    def post(self, ln=None, **kw):
        v = {'name': 'ADMS-STG', 'maker': 'DELL', 'model': 'Unity XT 380', 'qty': 1,
             'disks': [{'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 12, 'usable_in': 5, 'usable_unit': 'TB'}], **kw}
        return self.client.post(self.url(ln), json.dumps(v), content_type='application/json')

    def test_draft(self):
        d = self.client.get(self.url()).json()
        self.assertEqual((d['maker'], d['model'], d['qty']), ('DELL', 'Unity XT 380', 1))
        self.assertEqual(d['disks'], [{'type': 'SSD', 'size': 800, 'unit': 'GB', 'count': 12, 'usable_in': 5, 'usable_unit': 'TB'}])
        self.assertEqual(d['checks'], ['디스크 수량 확인: RAID 8+2에 Hot Spare 1개면 11개인데 견적은 12개입니다'])
        self.assertEqual(len(d['notes']), 3)
        self.assertFalse(SpecItem.objects.filter(block='storage').exists())      # 초안만으로는 아무것도 바뀌지 않음
        _, ok = self.quote(count=11)
        self.assertEqual(self.client.get(self.url(ok)).json()['checks'], [])

    def test_add(self):
        q2, l2 = self.quote()                              # 같은 회차의 다른 견적
        q3, l3 = self.quote('HPE MSA 2060')
        s = self.post().json()
        o = SpecItem.objects.get(block='storage')
        self.assertEqual([i.block for i in self.case.spec_items.order_by('order')], ['server', 'storage', 'etc', 'license'])
        self.assertEqual(o.data['disks'][0]['count'], 12)
        for ln, want in ((self.line, o), (l2, o), (l3, None)):
            ln.refresh_from_db()
            self.assertEqual(ln.spec_item, want)
        row = next(r for r in s['rows'] if r['spec_item'] == o.id and r['category'] == 'controller')
        self.assertEqual(row['amounts'][str(self.q.id)], 196_737_000)            # 새 회차 없이 표에 들어감
        self.assertEqual(s['unmapped_lines'][str(self.q.id)], [])
        self.assertFalse(s['spec_changed'])
        self.assertEqual((s['round']['added'][0]['by'], s['round']['added'][0]['row']), ('kjg', 85))
        self.assertIn('Unity XT 380', LogEntry.objects.get(object_id=str(self.case.id)).change_message)
        self.assertEqual(self.post().status_code, 400)                            # 두 번 누르기
        self.assertEqual(SpecItem.objects.filter(block='storage').count(), 1)

    def test_cost_table(self):
        """채택하면 PPT 비용 표 금액에 들어감"""
        self.post()
        qs.adopt(self.q)
        self.assertEqual(qs.cost_prices(self.case)[SpecItem.objects.get(block='storage').id]['sto'], 196_737_000)

    def test_bad_values(self):
        self.assertEqual(self.post(model=' ').status_code, 400)
        self.assertEqual(self.post(qty=0).status_code, 400)
        self.assertEqual(self.post(qty='많이').status_code, 400)
        rnd_line = self.q.lines.filter(category='note').first()
        self.assertEqual(self.post(rnd_line).status_code, 400)
        self.assertEqual(self.case.spec_items.count(), 3)
        self.assertEqual(len(qs.QuoteRound.objects.get(pk=self.rnd.pk).spec_snapshot), 3)

    def test_passed_case_needs_admin(self):
        done = next(k for k, _ in ReviewCase._meta.get_field('status').choices if ReviewCase(status=k).passed)
        ReviewCase.objects.filter(pk=self.case.pk).update(status=done)
        self.assertNotEqual(self.post().status_code, 200)
        self.assertEqual(self.case.spec_items.count(), 3)

    def test_model_doubt(self):
        for model, want in (('PowerStore 500T', 1), ('Unity XT 380', 0)):
            case = ReviewCase.objects.create(title=model)
            SpecItem.objects.create(case=case, block='storage', name='S', model=model, qty=1)
            q, _ = self.quote(rnd=qs.create_round(case))
            qs.auto_map(q)
            w = [x for x in qs.round_summary(q.round)['quotes'][0]['warnings'] if x.startswith('스토리지 모델 확인')]
            self.assertEqual(len(w), want, model)
