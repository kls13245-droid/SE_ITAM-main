import shutil
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from .models import Quote, ReviewCase
from .quote_testdata import make_tni_wb, make_tobedone_wb
from .test_quote_service import tni_case

TMP = tempfile.mkdtemp(prefix='quote-api-')


def upload(f, name):
    f.name = name
    return f


@override_settings(QUOTE_FILES_ROOT=TMP)
class QuoteApiTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        User.objects.create_user('u', password='pw')
        self.client.login(username='u', password='pw')
        self.case, self.ids = tni_case()

    def new_round(self):
        r = self.client.post(f'/api/reviews/{self.case.id}/quote-rounds/', {'stage': 'SPEC'}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()['round']['id']

    def test_flow(self):
        rid = self.new_round()
        r = self.client.post(f'/api/reviews/quote-rounds/{rid}/sheets/', {'file': upload(make_tni_wb(True), 'tni.xlsx')})
        self.assertEqual(r.json()['sheets'], ['ATOMS', 'ATOMS+Samsung Parts'])
        r = self.client.post(f'/api/reviews/quote-rounds/{rid}/quotes/',
                             {'file': upload(make_tni_wb(True), 'tni.xlsx'), 'sheet': 'ATOMS+Samsung Parts', 'vendor': ''})
        self.assertEqual(r.status_code, 200, r.content)
        s = r.json()
        qid = s['quotes'][0]['id']
        self.assertEqual(s['quotes'][0]['vendor'], '티앤아이')
        lines = self.client.get(f'/api/reviews/quotes/{qid}/lines/').json()
        ssd = next(ln for ln in lines['lines'] if ln['desc'].startswith('PM893A'))
        ml = next(g for g in lines['groups'] if g['label'] == 'T-ATOMS-Master,Loader')
        r = self.client.put(f"/api/reviews/quote-lines/{ssd['id']}/", {'target_group': ml['id']}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.put(f"/api/reviews/quote-lines/{ssd['id']}/", {'category': 'mainboard'}, content_type='application/json')
        self.assertEqual(r.json()['line']['category'], 'mainboard')
        r = self.client.post(f'/api/reviews/quotes/{qid}/adopt/', {'adopted': True}, content_type='application/json')
        self.assertTrue(r.json()['quotes'][0]['adopted'])
        rounds = self.client.get(f'/api/reviews/{self.case.id}/quote-rounds/').json()['rounds']
        self.assertTrue(rounds[0]['adopted'])
        # 채택한 회차는 지울 수 없음
        r = self.client.delete(f'/api/reviews/quote-rounds/{rid}/')
        self.assertEqual(r.status_code, 400)

    def test_file_stored_and_download(self):
        rid = self.new_round()
        data = make_tobedone_wb().getvalue()
        import io
        r = self.client.post(f'/api/reviews/quote-rounds/{rid}/quotes/', {'file': upload(io.BytesIO(data), '견적.xlsx')})
        qid = r.json()['quotes'][0]['id']
        q = Quote.objects.get(id=qid)
        self.assertTrue(Path(q.file.path).is_relative_to(Path(TMP) / str(q.uploaded_at.year)))
        r = self.client.get(f'/api/reviews/quotes/{qid}/file/')
        self.assertEqual(b''.join(r.streaming_content), data)
        path = q.file.path
        self.client.delete(f'/api/reviews/quotes/{qid}/')
        self.assertFalse(Path(path).exists())

    def test_login_required(self):
        rid = self.new_round()
        r = self.client.post(f'/api/reviews/quote-rounds/{rid}/quotes/', {'file': upload(make_tni_wb(), 'tni.xlsx')})
        qid = r.json()['quotes'][0]['id']
        self.client.logout()
        self.assertEqual(self.client.get(f'/api/reviews/quotes/{qid}/file/').status_code, 401)
        self.assertEqual(self.client.get(f'/api/reviews/quote-rounds/{rid}/').status_code, 401)

    def test_other_case_item_rejected(self):
        rid = self.new_round()
        r = self.client.post(f'/api/reviews/quote-rounds/{rid}/quotes/', {'file': upload(make_tni_wb(), 'tni.xlsx')})
        qid = r.json()['quotes'][0]['id']
        other, other_ids = tni_case()
        line = self.client.get(f'/api/reviews/quotes/{qid}/lines/').json()['lines'][1]
        r = self.client.put(f"/api/reviews/quote-lines/{line['id']}/", {'spec_item': other_ids['kvm']},
                            content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_unknown_file(self):
        rid = self.new_round()
        import io
        r = self.client.post(f'/api/reviews/quote-rounds/{rid}/quotes/', {'file': upload(io.BytesIO(b'not excel'), 'x.xlsx')})
        self.assertEqual(r.status_code, 400)
        self.assertIn('엑셀', r.json()['error'])

    def test_direct_prices(self):
        r = self.client.get('/api/catalog/direct-prices/')
        keys = [x['key'] for x in r.json()['prices']]
        self.assertEqual(keys, ['win_vl', 'win_dsp', 'rhel', 'oracle_ee', 'oracle_se', 'mssql'])
        r = self.client.put('/api/catalog/direct-prices/', {'prices': [{'key': 'win_dsp', 'unit_price': 1500000,
                                                                        'unit_note': '16Core', 'base_date': '2026-12-01'}]},
                            content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        got = {x['key']: x for x in r.json()['prices']}
        self.assertEqual(got['win_dsp']['unit_price'], 1500000)
        r = self.client.put('/api/catalog/direct-prices/', {'prices': [{'key': 'nope', 'unit_price': 1}]},
                            content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_price_rows_excel(self):
        rid = self.new_round()
        self.client.post(f'/api/reviews/quote-rounds/{rid}/quotes/', {'file': upload(make_tni_wb(), 'tni.xlsx')})
        self.client.post(f'/api/reviews/quote-rounds/{rid}/quotes/', {'file': upload(make_tobedone_wb(), 'tbd.xlsx')})
        r = self.client.get('/api/reviews/quote-prices/?part_key=cpu:6511P')
        rows = r.json()['rows']
        self.assertEqual(sorted((x['vendor'], x['unit_part_price']) for x in rows),
                         [('투비던아이티', 700_000), ('티앤아이', 1_000_000)])
        r = self.client.get('/api/reviews/quote-prices/excel/?part_key=cpu:6511P')
        self.assertIn('spreadsheetml', r['Content-Type'])
        from openpyxl import load_workbook
        import io
        ws = load_workbook(io.BytesIO(b''.join(r.streaming_content))).active
        self.assertEqual(ws['A1'].value, '부품')
