"""유지보수 파츠 견적 건 (2026-12-22): 심의·구매 사양 없이 견적서만 올려 비교·채택하고 장애 건과 잇는다"""
import io
import shutil
import tempfile
from datetime import date

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from core.models import CodeName, PjtCode
from incidents.models import Incident

from .models import Quote, ReviewCase, ReviewCasePjt
from .quote_testdata import make_tni_wb
from .services import doc_name

TMP = tempfile.mkdtemp(prefix='parts-quote-')


def parts_wb(name='261214_견적_5L_메인보드.xlsx', board=1_000_000, lic=2_000_000):
    """투비던아이티 양식, 서버 묶음 없이 파츠 두 줄 (금액은 가짜). 합계는 VAT 포함"""
    wb = Workbook()
    ws = wb.active
    ws.title = 'sheet'
    total = board + lic
    for cell, v in {'E3': '상    호 : 투비던아이티㈜', 'A8': 'QUOTATION', 'A10': '수       신:', 'E10': 'Date : ', 'F10': date(2026, 12, 14),
                    'A12': '합계 금액:', 'B12': total * 1.1, 'A13': '납품 기한:', 'B13': '발주후 3주', 'A18': 'P/N', 'B18': '내 역', 'C18': '수량',
                    'D18': '소비자가', 'F18': '공급가', 'D19': '단가', 'E19': '합계', 'F19': '단가', 'G19': '합계',
                    'C20': 1, 'F20': total, 'G20': total, 'B21': 'HPE DL380gen9 메인보드 (중고)', 'C21': 1, 'F21': board, 'G21': board,
                    'B22': '-교체기술지원 포함', 'F22': 0, 'G22': 0, 'B24': 'Rose HA  라이선스 업그레이드', 'C24': 1, 'F24': lic, 'G24': lic,
                    'A28': '소 계', 'G28': total, 'A29': '총   공  급  가 (VAT별도)', 'G29': total,
                    'A30': '총   공  급  가 (VAT포함)', 'G30': total * 1.1}.items():
        ws[cell] = v
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    out.name = name
    return out


@override_settings(QUOTE_FILES_ROOT=TMP, MEDIA_ROOT=TMP)
class PartsQuoteTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        User.objects.create_user('u', password='pw')
        self.client.login(username='u', password='pw')
        self.inc = Incident.objects.create(title='5L DM 메인보드 불량', occurred_on=date(2026, 12, 10), cause='HW')

    def send(self, method, url, data=None, code=200):
        r = getattr(self.client, method)(url, data, content_type='application/json')
        self.assertEqual(r.status_code, code, r.content)
        return r.json()

    def new(self, **kw):
        return self.send('post', '/api/reviews/quote-cases/', {'title': 'DM 파츠 교체', 'kind': 'PARTS', **kw}, 201)

    def imp(self, cid, f=None, code=200):
        r = self.client.post(f'/api/reviews/{cid}/quotes/import/', {'file': f or parts_wb()})
        self.assertEqual(r.status_code, code, r.content)
        return r.json()

    def listed(self, **kw):
        return self.client.get('/api/reviews/quote-cases/', kw).json()['items']

    def test_import_without_spec(self):
        c = self.new(incident=self.inc.id)
        self.assertEqual((c['kind'], c['parts_state']['label'], c['incident']['id']), ('PARTS', '견적 대기', self.inc.id))
        s = self.imp(c['id'])
        self.assertEqual([(r['name'], r['qty'], r['category'], list(r['amounts'].values())) for r in s['rows']],
                         [('HPE DL380gen9 메인보드 (중고)', 1, 'item', [1_000_000]), ('Rose HA 라이선스 업그레이드', 1, 'item', [2_000_000])])
        q = s['quotes'][0]
        self.assertEqual((q['total'], q['warnings'], s['unmapped_lines'][str(q['id'])], s['round']['stage_label']), (3_000_000, [], [], '견적요청'))
        # 상태: 견적 받음 → 채택 → 완료
        self.assertEqual(self.listed()[0]['parts_state']['key'], 'QUOTED')
        self.send('post', f"/api/reviews/quotes/{q['id']}/adopt/", {'adopted': True})
        it = self.listed(kind='PARTS')[0]
        self.assertEqual((it['parts_state']['key'], it['adopted']['total']), ('ADOPTED', 3_000_000))
        d = self.client.get(f"/api/reviews/{c['id']}/").json()
        self.assertEqual((d['quote']['unmapped'], d['quote']['missing']), ([], []))
        d = self.send('put', f"/api/reviews/{c['id']}/parts/", {'done': True})
        self.assertEqual((d['parts_state']['key'], d['passed']), ('DONE', False))
        self.assertEqual(self.listed(kind='REVIEW'), [])
        # 장애 건에서도 보임
        self.assertEqual([(p['id'], p['adopted']['vendor']) for p in self.client.get(f'/api/incidents/{self.inc.id}/').json()['part_quotes']],
                         [(c['id'], '투비던아이티')])
        # 파츠 단가에도 모임, EXPORT도 됨
        self.assertEqual(self.client.get('/api/reviews/part-prices/', {'q': 'DL380gen9'}).json()['items'][0]['latest']['price'], 1_000_000)
        r = self.client.get(f"/api/reviews/quote-rounds/{s['round']['id']}/export/")
        self.assertEqual(load_workbook(io.BytesIO(b''.join(r.streaming_content)))['비교']['A2'].value, 'HPE DL380gen9 메인보드 (중고)')

    def test_two_quotes_same_part_one_row(self):
        c = self.new()
        self.imp(c['id'])
        s = self.imp(c['id'], parts_wb('261215_B.xlsx', board=900_000))
        self.assertEqual([list(r['amounts'].values()) for r in s['rows']], [[1_000_000, 900_000], [2_000_000, 2_000_000]])
        self.assertEqual([q['total'] for q in s['quotes']], [3_000_000, 2_900_000])

    def test_server_quote_total_kept(self):
        s = self.imp(self.new()['id'], make_named(make_tni_wb()))
        q = s['quotes'][0]
        self.assertEqual(q['total'], q['read_total'])

    def test_hidden_from_review_side(self):
        c = self.new(title='파츠만')
        self.send('put', f"/api/reviews/{c['id']}/parts/", {'done': True})
        r = self.client.get('/api/reviews/').json()
        self.assertEqual((r['items'], r['board']['all']['total']), ([], 0))
        self.assertEqual([t for t in self.client.get('/api/workboard/').json()['tasks'] if t['type'] == 'review'], [])
        from setupdocs.services import sources
        self.assertEqual(sources(), [])
        self.assertEqual([(g['key'], g['items'][0]['open']) for g in self.client.get('/api/search/', {'q': '파츠만'}).json()['groups']],
                         [('quotes', {'view': 'quotes', 'id': c['id']})])

    def test_review_case_still_needs_spec(self):
        """심의건은 그대로: 사양이 없으면 IMPORT도 '새 회차'도 막힘. 구분은 등록할 때만"""
        c = self.send('post', '/api/reviews/quote-cases/', {'title': '테스트', 'incident': self.inc.id}, 201)
        self.assertEqual((c['kind'], c['incident']), ('REVIEW', None))
        self.imp(c['id'], code=400)
        self.send('post', f"/api/reviews/{c['id']}/quote-rounds/", {}, 400)
        self.send('put', f"/api/reviews/{c['id']}/parts/", {'done': True}, 400)
        self.send('post', '/api/reviews/quote-cases/', {'title': 'x', 'kind': 'X'}, 400)

    def test_maintenance_pjt_code(self):
        """유지보수 파츠 건은 51 등 모든 PJT 코드, 심의건은 끝 01만"""
        for i, code in enumerate(('H26-SEC05L-DMS25-01', 'H26-SEC05L-DMS25-51')):
            PjtCode.objects.create(monday_item_id=str(i), code=code, suffix=code[-2:])
        c = self.new(pjts=['h26-sec05l-dms25-51'])
        self.assertEqual(c['pjts'], ['H26-SEC05L-DMS25-51'])
        both = ['H26-SEC05L-DMS25-01', 'H26-SEC05L-DMS25-51']
        self.assertEqual(self.send('put', f"/api/reviews/{c['id']}/pjts/", {'pjts': both})['pjts'], both)
        self.assertEqual(len(self.listed(q='DMS25-51')), 1)
        self.send('post', '/api/reviews/quote-cases/', {'title': '심의', 'pjts': both}, 400)
        self.send('put', f"/api/reviews/{c['id']}/pjts/", {'pjts': ['H26-NONE-51']}, 400)

    def test_list_date(self):
        """목록의 월·분기 기준 = 견적일(없으면 등록일)"""
        a, b = self.new(), self.new()
        self.imp(a['id'])
        got = {x['id']: (x['date'], x['date_src']) for x in self.listed()}
        self.assertEqual(got, {a['id']: ('2026-12-14', 'quote'), b['id']: (timezone.localdate().isoformat(), 'created')})

    def _codes(self):
        for i, (cust, line, tail) in enumerate((('SEC', 'MSK', '01'), ('SEC', 'ZZ9', '51'), ('LBS', 'ZZ9', '01'))):
            PjtCode.objects.create(monday_item_id=str(i), code=f'H26-{cust}{line}-ADC25-{tail}', customer=cust, line=line, suffix=tail)

    def test_line_from_pjt(self):
        """라인 = PJT 코드 둘째 구간. 코드(파일 이름)와 라인명(화면·심의)을 따로 둠. 이름이 없는 코드는 3자리 그대로"""
        self._codes()
        name = CodeName.objects.get(code='SECMSK').name
        self.assertEqual(self.client.get('/api/reviews/lines/').json()['lines'],
                         [{'code': 'LBSZZ9', 'name': 'ZZ9'}, {'code': 'SECMSK', 'name': name}, {'code': 'SECZZ9', 'name': 'ZZ9'}])
        c = self.new(line='5', pjts=['H26-SECZZ9-ADC25-51'])
        d = self.client.get(f"/api/reviews/{c['id']}/").json()
        self.assertEqual((d['line'], d['line_code']), ('ZZ9', 'SECZZ9'))
        self.assertEqual(self.send('put', f"/api/reviews/{c['id']}/pjts/", {'pjts': ['H26-SECMSK-ADC25-01']}),
                         {'pjts': ['H26-SECMSK-ADC25-01'], 'line': name, 'line_code': 'SECMSK'})
        # PJT 없이 고르기, 목록에 없는 코드는 거절
        c = self.new(line_code='LBSZZ9')
        self.assertEqual(c['line_code'], 'LBSZZ9')
        self.send('post', '/api/reviews/quote-cases/', {'title': 'x', 'line_code': 'AAABBB'}, 400)
        got = self.client.get('/api/reviews/quote-cases/').json()
        self.assertEqual((sorted(x['line_code'] for x in got['items']), got['sites']['LBS']), (['LBSZZ9', 'SECMSK'], '엘비세미콘'))
        # ADB 심의에서 라인명을 손으로 적어도 PJT 코드가 있으면 코드의 이름으로, 파일 이름은 3자리
        r = self.send('post', '/api/reviews/', {'title': 'ARGUS', 'line': '마스크개발', 'product': 'ARGUS', 'pjts': ['H26-SECMSK-ADC25-01']}, 201)
        self.assertEqual((r['line'], r['line_code']), (name, 'SECMSK'))
        self.assertEqual(doc_name(ReviewCase.objects.get(id=r['id']), '20261222', '0.1'), 'MSK_ARGUS_v0.1_20261222')

    def test_fill_case_lines(self):
        self._codes()
        a = ReviewCase.objects.create(title='A', line='마스크개발팀')
        ReviewCasePjt.objects.create(case=a, code='H26-SECMSK-ADC25-01', pjt=PjtCode.objects.get(line='MSK'))
        b = ReviewCase.objects.create(title='B', line='메모리분석실')
        out = io.StringIO()
        call_command('fill_case_lines', stdout=out)
        a.refresh_from_db()
        self.assertEqual((a.line, '1건 바뀔 예정' in out.getvalue(), 'PJT 코드 없는 건 1건' in out.getvalue()), ('마스크개발팀', True, True))
        before = a.updated_at
        call_command('fill_case_lines', '--apply', stdout=out)
        a.refresh_from_db(), b.refresh_from_db()
        self.assertEqual((a.line, a.line_code, a.updated_at, b.line), (CodeName.objects.get(code='SECMSK').name, 'SECMSK', before, '메모리분석실'))

    def test_long_hostname_warns(self):
        from setupdocs.models import SetupDoc
        from setupdocs.services import checks
        doc = SetupDoc.objects.create(title='t', source='none')
        doc.units.create(hostname='MSK-ARG-DB-0001', order=1)    # 15자
        doc.units.create(hostname='MSK-ARG-DB-001', order=2)     # 14자
        got = [c for c in checks(doc) if '14자 초과' in c['text']]
        self.assertEqual([(c['level'], 'MSK-ARG-DB-0001(15자)' in c['text'], 'DB-001(' in c['text']) for c in got], [('warn', True, False)])

    def test_delete_with_file(self):
        """견적서 화면에서 지우기: 관리자 확인, 견적서 원본 파일까지"""
        User.objects.create_user('boss', password='pw', is_staff=True)
        c = self.new()
        self.imp(c['id'])
        f = Quote.objects.get().file
        url = f"/api/reviews/{c['id']}/"
        self.send('delete', url, {}, 403)
        self.assertTrue(f.storage.exists(f.name))
        self.send('delete', url, {'admin_username': 'boss', 'admin_password': 'pw'})
        self.assertEqual((self.listed(), f.storage.exists(f.name)), ([], False))

    def test_incident_deleted_keeps_quote(self):
        c = self.new(incident=self.inc.id)
        self.inc.delete()
        self.assertIsNone(self.client.get(f"/api/reviews/{c['id']}/").json()['incident'])
        self.send('post', '/api/reviews/quote-cases/', {'title': 'x', 'kind': 'PARTS', 'incident': 99999}, 400)


def make_named(f):
    f.name = '261201_tni.xlsx'
    return f
