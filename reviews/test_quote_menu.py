import io
import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from openpyxl import load_workbook

from core.models import PjtCode
from .models import ReviewCase, SpecItem
from . import quote_service as qs
from .quote_testdata import TNI_TOTAL, make_tni_wb, make_tobedone_wb
from .test_quote_service import tni_case

TMP = tempfile.mkdtemp(prefix='quote-menu-')


def upload(f, name):
    f.name = name
    return f


@override_settings(QUOTE_FILES_ROOT=TMP)
class QuoteMenuTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        User.objects.create_user('u', password='pw')
        self.client.login(username='u', password='pw')
        PjtCode.objects.create(monday_item_id='1', code='H26-SEC15L-IRS40-01', sales_year='2026', customer='SEC',
                               line='15L', product='IRS', version='40', suffix='01')
        PjtCode.objects.create(monday_item_id='2', code='H26-SECT1-DMS25-01', sales_year='2026', customer='SEC',
                               line='T1', product='DMS', version='25', suffix='01')
        PjtCode.objects.create(monday_item_id='3', code='H26-SECT1-DMS25-51', suffix='51')

    def create(self, **kw):
        data = {'title': 'ATOMS', 'line': 'T1', 'product': 'DM25', 'year': '2026',
                'pjts': ['H26-SECT1-DMS25-01', 'H26-SEC15L-IRS40-01'], **kw}
        return self.client.post('/api/reviews/quote-cases/', data, content_type='application/json')

    # Task 1 ---------------------------------------------------------------
    def test_create_with_pjts(self):
        r = self.create()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['pjts'], ['H26-SECT1-DMS25-01', 'H26-SEC15L-IRS40-01'])
        case = ReviewCase.objects.get(id=r.json()['id'])
        self.assertEqual(case.pjts.first().pjt.code, 'H26-SECT1-DMS25-01')

    def test_create_dedup_codes(self):
        r = self.create(pjts=['H26-SECT1-DMS25-01', 'h26-sect1-dms25-01'])
        self.assertEqual(r.json()['pjts'], ['H26-SECT1-DMS25-01'])

    def test_unknown_pjt_400(self):
        r = self.create(pjts=['H26-SECT1-DMS25-51'])
        self.assertEqual(r.status_code, 400)
        self.assertIn('monday PJT 코드 목록에 없는 코드입니다', r.json()['error'])
        self.assertEqual(self.create(title='').status_code, 400)

    def test_list_all_cases(self):   # 2026-12-22: PJT 코드·견적이 없는 심의건도 모두
        plain = ReviewCase.objects.create(title='그냥 심의건')
        made = self.create().json()['id']
        case, _ = tni_case()           # PJT 없이 회차만 있는 건
        qs.create_round(case)
        items = self.client.get('/api/reviews/quote-cases/').json()['items']
        self.assertEqual(sorted(x['id'] for x in items), sorted([plain.id, made, case.id]))
        row = next(x for x in items if x['id'] == plain.id)
        self.assertEqual((row['pjts'], row['round'], row['status_label'], row['passed']), ([], None, '작성중', False))
        self.assertEqual([x['id'] for x in self.client.get('/api/reviews/quote-cases/?q=IRS40').json()['items']], [made])

    def test_list_adopted(self):
        case, _ = tni_case()
        rnd = qs.create_round(case)
        q = qs.add_quote(rnd, make_tni_wb(), 'tni.xlsx')
        qs.adopt(q)
        row = next(x for x in self.client.get('/api/reviews/quote-cases/').json()['items'] if x['id'] == case.id)
        self.assertEqual(row['adopted'], {'vendor': '티앤아이', 'total': TNI_TOTAL, 'round': 1})
        self.assertEqual(row['round']['no'], 1)
        self.assertEqual(row['quotes'], ['티앤아이'])

    def test_update_pjts(self):
        cid = self.create().json()['id']
        r = self.client.put(f'/api/reviews/{cid}/pjts/', {'pjts': ['H26-SEC15L-IRS40-01']}, content_type='application/json')
        self.assertEqual(r.json()['pjts'], ['H26-SEC15L-IRS40-01'])

    # Task 2 ---------------------------------------------------------------
    def test_import_requires_spec(self):
        cid = self.create().json()['id']
        r = self.client.post(f'/api/reviews/{cid}/quotes/import/', {'file': upload(make_tni_wb(), 'tni.xlsx')})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['error'], '요청 사양(구매 사양)을 먼저 입력해 주세요.')

    def test_import_auto_round(self):
        case, _ = tni_case()
        r = self.client.post(f'/api/reviews/{case.id}/quotes/import/', {'file': upload(make_tni_wb(), 'tni.xlsx')})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['round']['no'], 1)
        self.client.post(f'/api/reviews/{case.id}/quotes/import/', {'file': upload(make_tobedone_wb(), 'tbd.xlsx')})
        self.assertEqual(case.quote_rounds.count(), 1)
        self.assertEqual(case.quote_rounds.first().quotes.count(), 2)

    def test_export_sheets(self):
        case, _ = tni_case()
        rnd = qs.create_round(case)
        qs.add_quote(rnd, make_tni_wb(), 'tni.xlsx')
        qs.add_quote(rnd, make_tobedone_wb(), 'tbd.xlsx')
        r = self.client.get(f'/api/reviews/quote-rounds/{rnd.id}/export/')
        self.assertIn('spreadsheetml', r['Content-Type'])
        wb = load_workbook(io.BytesIO(b''.join(r.streaming_content)))
        self.assertEqual(wb.sheetnames, ['비교', '줄-티앤아이', '줄-투비던아이티'])
        ws = wb['비교']
        self.assertEqual([c.value for c in ws[1]][:4], ['요청 장비', '모델', '수량', '항목'])
        total = next(row for row in ws.iter_rows(values_only=True) if row[0] == '합계 (공급가, VAT 별도)')
        s = qs.round_summary(rnd)
        self.assertEqual(list(total[4:6]), [q['total'] for q in s['quotes']])

    def test_export_empty_round(self):
        case, _ = tni_case()
        rnd = qs.create_round(case)
        r = self.client.get(f'/api/reviews/quote-rounds/{rnd.id}/export/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(load_workbook(io.BytesIO(b''.join(r.streaming_content))).sheetnames, ['비교'])

    def test_sheets_without_round(self):
        r = self.client.post('/api/reviews/quote-sheets/', {'file': upload(make_tni_wb(True), 'tni.xlsx')})
        self.assertEqual(r.json()['sheets'], ['ATOMS', 'ATOMS+Samsung Parts'])

    def test_spec_item_needed_helper(self):
        case = ReviewCase.objects.create(title='빈 건')
        with self.assertRaises(Exception):
            qs.ensure_round(case)
        SpecItem.objects.create(case=case, block='etc', kind='KVM', name='KVM', model='CL5716M', qty=1, data={})
        self.assertEqual(qs.ensure_round(case).no, 1)
