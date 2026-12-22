"""견적 ↔ 심의 연결 점검 수정 + 파츠별 최신 단가 (2026-12-22 강재규)"""
import io
import shutil
import tempfile
from datetime import date, datetime

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from openpyxl import load_workbook

from . import quote_service as qs
from .models import Quote, ReviewCase, SpecItem
from .quote_date import date_from_file, date_from_name, price_date
from .quote_testdata import make_tni_wb, make_tobedone_wb
from .test_quote_service import tni_case
from .tests import PptMergeTest, _cost_deck

TMP = tempfile.mkdtemp(prefix='quote-sync-')
LIMIT = date(2026, 12, 22)


def book(f, created=None, name='tni.xlsx'):
    """가짜 견적서: 문서 만든 날짜·이름을 바꿈."""
    wb = load_workbook(f)
    if created:
        wb.properties.created = created
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    out.name = name
    return out


class FileDateTest(SimpleTestCase):
    def test_name(self):
        for name, want in (('260807_삼성전자_천안S-PKG연구소_DM25.xlsx', date(2026, 8, 7)),
                           ('TNI26_0616_미래로시스템_ATOMS_프로젝트_1.xlsx', date(2026, 6, 16)),
                           ('견적서_2026-08-07.xlsx', date(2026, 8, 7)), ('견적 20260807 v2.xlsx', date(2026, 8, 7)),
                           ('견적 2026년 8월 7일.xlsx', date(2026, 8, 7)), ('견적_2026.8.7.xlsx', date(2026, 8, 7)),
                           ('260807_ATOMS_수정260810.xlsx', date(2026, 8, 10)),
                           ('DL360 Gen12 견적 42U_1.xlsx', None), ('견적_269999.xlsx', None), ('견적_271231.xlsx', None),
                           ('H26-SECT1-DMS25-01.xlsx', None), ('', None)):
            self.assertEqual(date_from_name(name, LIMIT), want, name)

    def test_file_created_kst(self):
        # 문서 속성은 UTC: 8/6 20:00Z = 한국 8/7
        self.assertEqual(date_from_file(book(make_tni_wb(), datetime(2026, 8, 6, 20)), LIMIT), date(2026, 8, 7))
        self.assertIsNone(date_from_file(io.BytesIO(b'x'), LIMIT))

    def test_priority(self):
        f = book(make_tni_wb(), datetime(2026, 5, 1, 3))
        self.assertEqual(price_date('260807_a.xlsx', f, date(2026, 1, 1), LIMIT), (date(2026, 8, 7), 'name'))
        self.assertEqual(price_date('a.xlsx', f, date(2026, 1, 1), LIMIT), (date(2026, 5, 1), 'file'))
        self.assertEqual(price_date('a.xlsx', io.BytesIO(b''), date(2026, 1, 1), LIMIT), (date(2026, 1, 1), 'quote'))
        self.assertEqual(price_date('a.xlsx', None, None, LIMIT), (LIMIT, 'upload'))


class CostSubtotalTest(TestCase):
    merge = PptMergeTest.merge

    def rows(self, res):
        t = next(sh for sh in res.slides[0].shapes if sh.has_table).table
        return [[c.text for c in r.cells] for r in t.rows][1:]

    def test_new_quote_amount_redoes_subtotal(self):
        orig = _cost_deck([['HW', 'DB', 'DELL', 'R470 - Mainboard', 'x', '1', '₩1,000', '₩1,000'], ['', '', '', 'R470 - CPU', 'y', '1', '₩500', '₩500'],
                           ['HW 소계', '', '', '', '', '', '', '₩1,500'],
                           ['SW', 'License', 'RedHat', 'RHEL', 'z', '1', '₩10', '₩10'], ['SW 소계', '', '', '', '', '', '', '₩99'],
                           ['합 계', '', '', '', '', '', '', '₩1,599']])
        gen = _cost_deck([['HW', 'DB', 'DELL', 'R470 - Mainboard', 'x', '1', '2,000', '2,000'], ['', '', '', 'R470 - CPU', 'y', '1', '700', '700'],
                          ['HW 소계'], ['SW', 'License', 'RedHat', 'RHEL', 'z', '1'], ['SW 소계'], ['합계']])
        rows = self.rows(self.merge(orig, gen)[0])
        self.assertEqual(rows[2][7], '₩2,700')
        self.assertEqual(rows[4][7], '₩99')      # 바뀌지 않은 구분은 손으로 맞춘 값 그대로
        self.assertEqual(rows[5][7], '₩2,799')

    def test_same_amount_keeps_manual_subtotal(self):
        orig = _cost_deck([['HW', 'DB', 'DELL', 'R470', 'x', '1', '₩1,000', '₩1,000'], ['HW 소계', '', '', '', '', '', '', '₩990']])
        gen = _cost_deck([['HW', 'DB', 'DELL', 'R470', 'x', '1', '1,000', '1,000'], ['HW 소계']])
        self.assertEqual(self.rows(self.merge(orig, gen)[0])[1][7], '₩990')


@override_settings(QUOTE_FILES_ROOT=TMP, MEDIA_ROOT=TMP)
class QuoteSyncTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        User.objects.create_user('u', password='pw')
        User.objects.create_user('boss', password='pw', is_staff=True)
        self.client.login(username='u', password='pw')
        self.case, self.ids = tni_case()

    def send(self, method, url, data=None):
        return getattr(self.client, method)(url, data, content_type='application/json')

    def imp(self, f=None, case=None):
        r = self.client.post(f'/api/reviews/{(case or self.case).id}/quotes/import/', {'file': f or book(make_tni_wb())})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def adopted(self):
        s = self.imp()
        self.send('post', f"/api/reviews/quotes/{s['quotes'][0]['id']}/adopt/", {'adopted': True})
        return s

    def detail(self):
        return self.client.get(f'/api/reviews/{self.case.id}/').json()

    def test_review_shows_quote(self):
        self.assertEqual(self.detail()['quote'], {'round': None, 'quotes': [], 'adopted': None, 'missing': [], 'unmapped': []})
        self.adopted()
        q = self.detail()['quote']
        self.assertEqual((q['round']['no'], q['quotes'], q['adopted']['vendor'], q['adopted']['round']), (1, ['티앤아이'], '티앤아이', 1))
        row = next(x for x in self.client.get('/api/reviews/').json()['items'] if x['id'] == self.case.id)
        self.assertEqual(row['quote']['adopted'], q['adopted'])

    def test_missing_prices(self):
        SpecItem.objects.filter(id=self.ids['win']).delete()   # 직접 구매 단가 없음 경고와 섞이지 않게
        self.adopted()
        self.assertEqual(self.detail()['quote']['missing'], [])
        SpecItem.objects.create(case=self.case, block='server', name='NEW-01', maker='DELL', model='R470', qty=1, order=40, data={})
        SpecItem.objects.create(case=self.case, block='server', name='OLD-01', model='R470', qty=1, order=41, origin='existing', data={})
        SpecItem.objects.create(case=self.case, block='license', kind='SW', maker='미래로시스템', model='ADC', qty=1, order=42, data={})
        self.assertEqual([(m['name'], m['reason']) for m in self.detail()['quote']['missing']], [('NEW-01', '견적 회차 뒤에 추가한 줄')])

    def test_updated_at(self):
        old = timezone.make_aware(datetime(2026, 1, 1))
        reset = lambda: ReviewCase.objects.filter(id=self.case.id).update(updated_at=old)  # noqa: E731
        fresh = lambda: ReviewCase.objects.get(id=self.case.id).updated_at > old  # noqa: E731
        reset()
        qid = self.imp()['quotes'][0]['id']
        self.assertTrue(fresh())
        reset()
        self.send('post', f'/api/reviews/quotes/{qid}/adopt/', {'adopted': True})
        self.assertTrue(fresh())

    def test_done_case_needs_admin(self):
        s = self.adopted()
        rid, qid = s['round']['id'], s['quotes'][0]['id']
        lines = self.client.get(f'/api/reviews/quotes/{qid}/lines/').json()
        ReviewCase.objects.filter(id=self.case.id).update(status='DONE')
        cid = self.case.id
        blocked = [('post', f'/api/reviews/{cid}/quote-rounds/', {'stage': 'SPEC'}), ('delete', f'/api/reviews/quote-rounds/{rid}/', None),
                   ('post', f'/api/reviews/quotes/{qid}/adopt/', {'adopted': False}), ('post', f'/api/reviews/quotes/{qid}/merge/', {'quotes': [1]}),
                   ('post', f'/api/reviews/quotes/{qid}/unmerge/', {}), ('delete', f'/api/reviews/quotes/{qid}/', None),
                   ('put', f"/api/reviews/quote-lines/{lines['lines'][1]['id']}/", {'category': 'item'}),
                   ('put', f"/api/reviews/quote-groups/{lines['groups'][0]['id']}/", {'spec_items': []})]
        for m, url, data in blocked:
            r = self.send(m, url, data)
            self.assertEqual((r.status_code, r.json().get('admin_required')), (403, True), url)
        for url in (f'/api/reviews/{cid}/quotes/import/', f'/api/reviews/quote-rounds/{rid}/quotes/'):
            self.assertEqual(self.client.post(url, {'file': book(make_tni_wb())}).status_code, 403)
        self.assertEqual(self.client.get(f'/api/reviews/quote-rounds/{rid}/').status_code, 200)   # 보기는 됨
        self.assertTrue(Quote.objects.get(id=qid).adopted)
        # 일반 계정·틀린 비밀번호로는 안 풀림
        unlock = f'/api/reviews/{cid}/quote-unlock/'
        for cred in (('u', 'pw'), ('boss', 'no')):
            self.assertEqual(self.send('post', unlock, {'admin_username': cred[0], 'admin_password': cred[1]}).status_code, 403)
        self.assertEqual(self.send('post', unlock, {'admin_username': 'boss', 'admin_password': 'pw'}).status_code, 200)
        self.assertIn('요청: u', LogEntry.objects.get().change_message)
        self.assertEqual(self.send('post', f'/api/reviews/quotes/{qid}/adopt/', {'adopted': False}).status_code, 200)
        # 다른 심의건은 그대로 잠김
        other = ReviewCase.objects.create(title='다른 건', status='DONE')
        self.assertEqual(self.send('post', f'/api/reviews/{other.id}/quote-rounds/', {}).status_code, 403)
        # 10분이 지나면 다시 잠김
        ses = self.client.session
        ses['quote_unlock'] = {str(cid): 1}
        ses.save()
        self.assertEqual(self.send('post', f'/api/reviews/quotes/{qid}/adopt/', {'adopted': True}).status_code, 403)

    # VAT·차이 설명 --------------------------------------------------------
    def test_vat_included_total_is_not_a_mismatch(self):
        s = self.imp()
        q = Quote.objects.get()
        read = q.read_total
        for stated, vat, warned in ((read, 'excl', False), (round(read * 1.1), 'incl', False), (read + 5000, '', True)):
            Quote.objects.filter(id=q.id).update(total_supply=stated)
            got = self.client.get(f"/api/reviews/quote-rounds/{s['round']['id']}/").json()['quotes'][0]
            self.assertEqual(got['stated_vat'], vat)
            self.assertEqual(any('견적서 합계와 다름' in w for w in got['warnings']), warned, got['warnings'])
            if not warned:
                self.assertEqual(got['stated_supply'], read)
        self.assertIn('차이 +5,000', ' '.join(got['warnings']))
        self.assertEqual(got['total_vat'], round(got['total'] * 1.1))

    def test_vat_merged_parts_judged_each(self):
        self.imp()
        s = self.imp(book(make_tobedone_wb(), name='b.xlsx'))
        a, b = [x['id'] for x in s['quotes']]
        qa, qb = Quote.objects.get(id=a), Quote.objects.get(id=b)
        Quote.objects.filter(id=b).update(total_supply=round(qb.read_total * 1.1))
        Quote.objects.filter(id=a).update(total_supply=qa.read_total)
        got = self.send('post', f'/api/reviews/quotes/{a}/merge/', {'quotes': [b]}).json()['quotes'][0]
        self.assertEqual((got['stated_vat'], got['stated_supply']), ('mixed', qa.read_total + qb.read_total))
        self.assertFalse(any('견적서 합계와 다름' in w for w in got['warnings']))
        self.assertEqual([p['stated_vat'] for p in got['parts']], ['excl', 'incl'])

    def test_spec_diff_text(self):
        d = qs.spec_diff
        self.assertEqual(d('디스크', 'SSD 3.84TB × 4, M.2 480GB × 2', '3.84TB NVMe × 6, M.2 480GB × 2'),
                         ['3.84TB 디스크 종류 다름: 요청 SSD × 4 / 견적 NVMe × 6'])
        self.assertEqual(d('디스크', 'M.2 480GB × 2', '480GB SSD × 2'), ['480GB 디스크 종류 다름: 요청 M.2 × 2 / 견적 SSD × 2'])
        self.assertEqual(d('메모리', 'DDR5 64 × 8', '64GB × 4'), ['DDR5 64 수량 다름: 요청 8개 / 견적 4개'])
        self.assertEqual(d('메모리', 'DDR5 64 × 8', '32GB × 16'), ['부품 다름: 요청 DDR5 64 × 8 / 견적 32GB × 16'])
        self.assertEqual(d('디스크', 'SSD 960GB × 2, HDD 2.4TB × 2', '960GB SSD × 2'), ['견적에 없음: 요청 HDD 2.4TB × 2'])

    def test_row_diffs_and_unmapped_reason(self):
        o = SpecItem.objects.get(id=self.ids['S2-DB-A'])
        o.data = {**o.data, 'disks': [o.data['disks'][0], {'type': 'NVMe', 'size': 960, 'unit': 'GB', 'qty': 2}]}
        o.save()
        SpecItem.objects.filter(id=self.ids['sw']).delete()
        s = self.adopted()
        s = self.client.get(f"/api/reviews/quote-rounds/{s['round']['id']}/").json()
        qid = str(s['quotes'][0]['id'])
        row = next(r for r in s['rows'] if r['spec_item'] == o.id and r['category'] == 'disk')
        self.assertEqual(row['diffs'][qid]['items'], ['960GB 디스크 종류 다름: 요청 NVMe × 2 / 견적 SSD × 2'])
        self.assertTrue(any('960GB SSD' in x['name'] and x['row'] for x in row['diffs'][qid]['lines']))
        um = s['unmapped_lines'][qid]
        self.assertTrue(um)
        self.assertEqual({x['reason'] for x in um}, {'구매 사양에서 같은 모델·품목을 찾지 못함'})
        self.assertEqual(sum(x['amount'] for x in um), next(r for r in s['rows'] if r['category'] == 'unmapped')['amounts'][qid])
        self.assertEqual(self.detail()['quote']['unmapped'][0]['desc'], um[0]['desc'])

    # 파츠별 최신 단가 ------------------------------------------------------
    def parts(self, **kw):
        return self.client.get('/api/reviews/part-prices/', kw).json()['items']

    def test_latest_by_file_date_not_upload_order(self):
        self.imp(book(make_tni_wb(), name='TNI26_0901_ATOMS.xlsx'))
        self.imp(book(make_tni_wb(), name='TNI26_0616_ATOMS.xlsx'))   # 나중에 올렸지만 더 옛날 파일
        old = Quote.objects.get(file_name__contains='0616')
        old.lines.filter(part_key='cpu:6511P').update(unit_part_price=900_000)
        cpu = next(p for p in self.parts(q='6511P') if p['category'] == 'cpu')
        self.assertEqual((cpu['latest']['date'], cpu['latest']['date_src'], cpu['latest']['price']), ('2026-09-01', '파일 이름', 1_000_000))
        self.assertEqual((cpu['prev'], cpu['diff']), ({'date': '2026-06-16', 'price': 900_000}, 100_000))
        self.assertEqual(len(cpu['history']), 2)

    def test_vendor_not_mixed_and_dedup(self):
        self.imp(book(make_tni_wb(), name='TNI26_0616_A.xlsx'))
        self.imp(book(make_tni_wb(), name='TNI26_0616_A.xlsx'))       # 같은 파일을 다시 올림
        self.imp(book(make_tobedone_wb(), name='260807_B.xlsx'))
        cpu = next(p for p in self.parts(category='cpu') if p['part_key'] == 'cpu:6511P')
        self.assertEqual((cpu['latest']['vendor'], cpu['latest']['price'], cpu['prev']), ('투비던아이티', 700_000, None))
        self.assertEqual([(v['vendor'], v['price']) for v in cpu['vendors']], [('투비던아이티', 700_000), ('티앤아이', 1_000_000)])
        self.assertEqual(len(cpu['history']), 2)
        self.assertEqual(self.parts(q='없는부품'), [])

    def test_fix_date(self):
        self.imp(book(make_tni_wb(), name='TNI26_0616_A.xlsx'))
        url = f'/api/reviews/quotes/{Quote.objects.get().id}/price-date/'
        self.assertEqual(self.send('put', url, {'date': '2026-07-01'}).json(), {'date': '2026-07-01', 'date_src': '직접 입력'})
        self.assertEqual(self.send('put', url, {'date': '7월'}).status_code, 400)
        self.assertEqual(self.send('put', url, {'date': ''}).json(), {'date': '2026-06-16', 'date_src': '파일 이름'})

    def test_merged_keeps_own_date(self):
        s = self.imp(book(make_tni_wb(), name='TNI26_0616_A.xlsx'))
        s = self.imp(book(make_tobedone_wb(), name='260807_B.xlsx'))
        a, b = [q['id'] for q in s['quotes']]
        self.send('post', f'/api/reviews/quotes/{a}/merge/', {'quotes': [b]})
        cpu = next(p for p in self.parts(category='cpu') if p['part_key'] == 'cpu:6511P')
        self.assertEqual((cpu['latest']['vendor'], cpu['latest']['date']), ('투비던아이티', '2026-08-07'))

    def test_excel_latest_sheet_first(self):
        self.imp(book(make_tni_wb(), name='TNI26_0616_A.xlsx'))
        r = self.client.get('/api/reviews/quote-prices/excel/?view=latest')
        wb = load_workbook(io.BytesIO(b''.join(r.streaming_content)))
        self.assertEqual(wb.sheetnames, ['파츠별 최신 단가', '부품 단가'])
        self.assertEqual(wb.active.max_row - 1, len(self.parts()))

    def test_fill_migration(self):
        from importlib import import_module
        from django.apps import apps
        self.imp(book(make_tni_wb(), name='TNI26_0616_A.xlsx'))
        self.imp(book(make_tobedone_wb(), datetime(2026, 5, 1, 3), name='견적.xlsx'))
        Quote.objects.update(price_date=None, price_date_src='')
        import_module('reviews.migrations.0032_fill_quote_price_date').fill(apps, None)
        self.assertEqual(list(Quote.objects.order_by('id').values_list('price_date', 'price_date_src')),
                         [(date(2026, 6, 16), 'name'), (date(2026, 5, 1), 'file')])
