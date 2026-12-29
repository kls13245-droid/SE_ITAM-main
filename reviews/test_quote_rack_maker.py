"""랙 전원 품목(PDU·리셉터클) 짝짓기, 빈 짝 다시 찾기, 삼성 제조 확인 결과 (2026-12-29 강재규)"""
import json
import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings

from assets.services import ValidationError

from . import quote_service as qs
from .models import QuoteLine, ReviewCase, SpecItem
from .quote_testdata import make_tobedone_wb

TMP = tempfile.mkdtemp(prefix='quote-rack-')


class RackPowerTest(SimpleTestCase):
    def test_is_rack_power(self):
        for t in ('HPE G2 Basic 7.3kVA/(20) C13 INTL PDU', 'Power Receptacle (32A) Female', '32A 리셉터클', 'RACK PDU 2G, METERED, ZEROU, 32A'):
            self.assertTrue(qs.is_rack_power(t), t)
        for t in ('HPE 42U 600x1075mm Adv G2 Kit Pllt Rack', '42U Rack (PDU, KVM 포함)', 'HPE 800W Hot Plug Power Supply Kit', ''):
            self.assertFalse(qs.is_rack_power(t), t)


@override_settings(QUOTE_FILES_ROOT=TMP)
class RackMakerTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user('u', password='pw')
        self.client.login(username='u', password='pw')
        self.case = ReviewCase.objects.create(title='랙')
        self.kvm = self.item('KVM', 'CL5716M', 1)

    def item(self, kind, model, order, **data):
        return SpecItem.objects.create(case=self.case, block='etc', kind=kind, name=model, model=model, qty=1, order=order, data=data)

    def rack(self, pdu_qty=4):
        return self.item('Rack', 'Adv G2 Kit Pllt Rack', 2, spec='42U/600mm x 1075mm', pdu_amp=32, pdu_qty=pdu_qty)

    def quote(self, rnd=None):
        return qs.add_quote(rnd or qs.create_round(self.case, self.user), make_tobedone_wb(), 'tbd.xlsx', user=self.user)

    def ln(self, q, word):
        return q.lines.get(desc__contains=word, group__desc='랙 옵션')

    def rack_row(self, q, rack):
        return next(r for r in qs.round_summary(q.round)['rows'] if r['spec_item'] == rack.id)

    def test_import(self):
        rack = self.rack()
        q = self.quote()
        for w in ('Pllt Rack', 'INTL PDU', 'Receptacle'):
            self.assertEqual(self.ln(q, w).spec_item, rack, w)
        self.assertEqual(self.ln(q, 'KVM').spec_item, self.kvm)
        r = self.rack_row(q, rack)
        self.assertEqual(r['amounts'][q.id], 700_000)
        self.assertEqual(len(r['includes'][q.id]), 3)
        self.assertEqual(r['check'][q.id], [])

    def test_pdu_qty_differs(self):
        rack = self.rack(pdu_qty=2)
        q = self.quote()
        self.assertEqual(self.rack_row(q, rack)['check'][q.id], ['PDU 수량: 요청 2개 / 견적 4개'])

    def test_separate_pdu_item(self):
        rack = self.rack()
        pdu = self.item('PDU', 'AP6009A', 3)
        q = self.quote()
        self.assertEqual(self.ln(q, 'Pllt Rack').spec_item, rack)
        self.assertEqual(self.ln(q, 'INTL PDU').spec_item, pdu)
        self.assertEqual(self.ln(q, 'Receptacle').spec_item, pdu)

    def _blank_rack(self):
        """예전 규칙으로 올려 짝이 빈 견적"""
        rack = self.rack()
        q = self.quote()
        q.lines.filter(spec_item=rack).update(spec_item=None)
        return rack, q

    def test_follow_rack(self):
        """Rack 본체 줄에 짝을 고르면 PDU·리셉터클이 따라간다. 이미 다른 짝이 있으면 그대로"""
        rack, q = self._blank_rack()
        pdu = self.ln(q, 'INTL PDU')
        QuoteLine.objects.filter(pk=pdu.pk).update(spec_item=self.kvm)
        r = self.client.put(f"/api/reviews/quote-lines/{self.ln(q, 'Pllt Rack').id}/", json.dumps({'spec_item': rack.id}), content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.ln(q, 'Receptacle').spec_item, rack)
        self.assertEqual(self.ln(q, 'INTL PDU').spec_item, self.kvm)

    def test_refill(self):
        rack, q = self._blank_rack()
        k = self.ln(q, 'KVM')
        QuoteLine.objects.filter(pk=k.pk).update(spec_item=rack)     # 사람이 고른 짝
        r = self.client.post(f'/api/reviews/quotes/{q.id}/refill/', '{}', content_type='application/json').json()
        self.assertEqual(r['filled'], 3)
        self.assertEqual(self.ln(q, 'Receptacle').spec_item, rack)
        self.assertEqual(self.ln(q, 'KVM').spec_item, rack)
        self.assertEqual(self.client.post(f'/api/reviews/quotes/{q.id}/refill/', '{}', content_type='application/json').json()['filled'], 0)

    def test_item_added_after_round(self):
        """회차를 만든 뒤 추가한 사양과 짝지으면 표에 안 들어감 → 경고"""
        q = self.quote()
        rack = self.rack()
        qs.set_line(self.ln(q, 'Pllt Rack'), spec_item_id=rack.id)
        w = qs.round_summary(q.round)['quotes'][0]['warnings']
        self.assertTrue(any('회차를 만든 뒤 추가한 구매 사양과 짝지은 줄' in x for x in w), w)

    def test_maker_check(self):
        rnd = qs.create_round(self.case, self.user)
        a, b = self.quote(rnd), self.quote(rnd)
        chk = lambda q: next(x for s in qs.round_summary(rnd)['quotes'] if s['id'] == q.id for x in s['disk_check'] if x['line'] == ids[q.id])  # noqa: E731
        ids = {}
        for q in (a, b):
            ln = q.lines.filter(category='memory', head=False).first()
            QuoteLine.objects.filter(pk=ln.pk).update(desc='HPE 32GB DDR5-4800 Unbuffered Standard FIO Memory Kit', part_no='P64339-F21')
            ids[q.id] = ln.pk
        self.assertTrue(chk(a)['open'] and chk(a)['udimm'])
        url = f'/api/reviews/quote-lines/{ids[a.id]}/maker/'
        put = lambda **d: self.client.put(url, json.dumps(d), content_type='application/json')  # noqa: E731
        self.assertEqual(put(status='exempt').status_code, 400)          # 근거 필수
        self.assertEqual(put(status='x', note='y').status_code, 400)
        self.assertEqual(put(status='exempt', note='삼성 표기 제품 없음').status_code, 200)
        self.assertFalse(chk(a)['open'])
        self.assertFalse(chk(b)['open'])                                  # 같은 회차 같은 부품
        self.assertEqual(chk(b)['maker_check']['by'], 'u')
        put(status='replace')
        self.assertTrue(chk(a)['open'])                                   # 교체 요청은 아직 남음
        put(status='')
        self.assertEqual(chk(a)['maker_check'], {})
        with self.assertRaises(ValidationError):
            qs.set_maker_check(self.ln(a, 'KVM'), 'samsung', 'x')
