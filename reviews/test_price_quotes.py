"""단가용 견적서: 심의·유지보수 건 없이 파츠 단가 화면에서 올리기 (2026-12-22 강재규)"""
import io
import shutil
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from openpyxl import Workbook, load_workbook

from . import quote_service as qs
from .models import Quote, QuoteLine, ReviewCase
from .quote_testdata import make_tni_wb, make_tobedone_wb
from .test_quote_service import tni_case

TMP = tempfile.mkdtemp(prefix='price-quotes-')


def named(f, name):
    f.seek(0)
    out = io.BytesIO(f.read())
    out.name = name
    return out


@override_settings(ADDFILES_ROOT=TMP)
class PriceQuoteTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        User.objects.create_user('u', password='pw')
        self.client.login(username='u', password='pw')

    def up(self, f, name, status=201):
        r = self.client.post('/api/reviews/price-quotes/', {'file': named(f, name)})
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def files(self):
        return [p for p in Path(TMP).rglob('*') if p.is_file()]

    def test_upload_list_delete(self):
        a = self.up(make_tni_wb(), '260807_단가문의.xlsx')['added']
        self.assertEqual([(x['vendor'], x['date'], x['date_src'], x['uploaded_by']) for x in a], [('티앤아이', '2026-08-07', '파일 이름', 'u')])
        self.assertGreater(a[0]['parts'], 5)
        self.up(make_tobedone_wb(), '260901_단가문의.xlsx')
        # 심의건·견적 목록에는 아무것도 생기지 않음
        self.assertEqual(ReviewCase.objects.count(), 0)
        self.assertEqual(self.client.get('/api/reviews/quote-cases/').json()['items'], [])
        items = self.client.get('/api/reviews/part-prices/').json()['items']
        self.assertEqual({h['vendor'] for p in items for h in p['history']}, {x['vendor'] for x in self.client.get('/api/reviews/price-quotes/').json()['items']})
        h = items[0]['latest']
        self.assertEqual((h['case'], h['case_id'], h['round']), ('단가용', None, None))
        # 엑셀, 원본, 기준일 고치기
        wb = load_workbook(io.BytesIO(b''.join(self.client.get('/api/reviews/quote-prices/excel/?view=latest').streaming_content)))
        self.assertEqual(wb['파츠별 최신 단가']['L2'].value, '단가용')
        self.assertEqual(self.client.get(f"/api/reviews/quotes/{a[0]['id']}/file/").status_code, 200)
        r = self.client.put(f"/api/reviews/quotes/{a[0]['id']}/price-date/", {'date': '2026-08-01'}, content_type='application/json')
        self.assertEqual(r.json()['date'], '2026-08-01')
        # 같은 파일은 한 번만, 지우면 단가·원본 파일도 없어짐
        n = len(self.files())
        self.assertIn('이미 올린', self.up(make_tni_wb(), '260807_단가문의.xlsx', 400)['error'])
        self.assertEqual((Quote.objects.count(), len(self.files())), (2, n))
        for x in self.client.get('/api/reviews/price-quotes/').json()['items']:
            self.assertEqual(self.client.delete(f"/api/reviews/quotes/{x['id']}/").status_code, 200)
        self.assertEqual((Quote.objects.count(), QuoteLine.objects.count(), self.files()), (0, 0, []))

    def test_all_sheets(self):
        wb = load_workbook(make_tni_wb())
        ws = wb.copy_worksheet(wb.worksheets[0])
        ws.title = '2안'
        wb.create_sheet('메모')['A1'] = '설명'
        f = io.BytesIO()
        wb.save(f)
        self.assertEqual([x['sheet'] for x in self.up(f, 'a.xlsx')['added']][-1], '2안')
        self.assertEqual(Quote.objects.filter(round=None).count(), 2)

    def test_bad_file(self):
        f = io.BytesIO()
        Workbook().save(f)
        self.up(f, 'b.xlsx', 400)
        self.up(io.BytesIO(b'x'), 'b.pdf', 400)
        self.assertEqual((Quote.objects.count(), self.files()), (0, []))

    def test_case_only_actions(self):
        q = Quote.objects.get(id=self.up(make_tni_wb(), 'a.xlsx')['added'][0]['id'])
        ln, g = q.lines.first(), q.groups.first()
        for m, url in (('post', f'quotes/{q.id}/adopt/'), ('post', f'quotes/{q.id}/merge/'), ('post', f'quotes/{q.id}/unmerge/'),
                       ('get', f'quotes/{q.id}/lines/'), ('put', f'quote-lines/{ln.id}/'), ('put', f'quote-groups/{g.id}/')):
            r = getattr(self.client, m)(f'/api/reviews/{url}', {} if m == 'get' else '{}', content_type='application/json')
            self.assertEqual(r.status_code, 400, url)
        self.assertIn('단가용', str(q))

    def test_same_price_shows_case(self):
        """같은 날·공급사·단가가 심의건에도 있으면 심의건 쪽을 보여 줌"""
        case = tni_case()[0]
        f = named(make_tni_wb(), '260807_a.xlsx')
        qs.add_quote(qs.create_round(case), f, f.name)
        n = len(qs.part_prices())
        self.up(make_tni_wb(), '260807_b.xlsx')
        got = qs.part_prices()
        self.assertEqual((len(got), {h['case_id'] for p in got for h in p['history']}), (n, {case.id}))
