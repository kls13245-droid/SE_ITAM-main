"""ADB 심의 PJT 코드 선택 (2026-12-15): 새 심의건·수정·전체 검색에서 PJT 코드(monday 끝 01)를 쓴다."""
import json
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from core.models import PjtCode
from .models import ReviewCase

TMP = tempfile.mkdtemp(prefix='review-pjts-')


@override_settings(MEDIA_ROOT=TMP)
class ReviewPjtTest(TestCase):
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

    def post_json(self, data):
        return self.client.post('/api/reviews/', data, content_type='application/json')

    def test_create_json_with_pjts(self):
        r = self.post_json({'title': 'ADC 증설', 'pjts': ['h26-sect1-dms25-01', 'H26-SEC15L-IRS40-01', 'H26-SECT1-DMS25-01']})
        self.assertEqual(r.status_code, 201, r.content)
        # monday 표기로 맞추고, 대소문자만 다른 중복은 한 번만, 순서 유지
        self.assertEqual(r.json()['pjts'], ['H26-SECT1-DMS25-01', 'H26-SEC15L-IRS40-01'])
        case = ReviewCase.objects.get(id=r.json()['id'])
        self.assertEqual(case.pjts.first().pjt.monday_item_id, '2')

    def test_create_multipart_with_pjts(self):
        # 새 심의건 창은 multipart로 보낸다 (파일 없이도). 목록은 JSON 글자
        r = self.client.post('/api/reviews/', {'title': 'ADC', 'pjts': json.dumps(['H26-SEC15L-IRS40-01'])})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['pjts'], ['H26-SEC15L-IRS40-01'])

    def test_create_without_pjts(self):
        r = self.post_json({'title': 'ADC'})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()['pjts'], [])

    def test_unknown_or_internal_code_rejected_before_save(self):
        for code in ('H26-NOPE-XXX10-01', 'H26-SECT1-DMS25-51'):   # 없는 코드 / 51 내부 코드
            r = self.post_json({'title': 'ADC', 'pjts': [code]})
            self.assertEqual(r.status_code, 400)
            self.assertIn(code, r.json()['error'])
        self.assertFalse(ReviewCase.objects.exists())

    def test_bad_format_rejected(self):
        r = self.client.post('/api/reviews/', {'title': 'ADC', 'pjts': '{not json'})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(ReviewCase.objects.exists())

    def test_excel_upload_not_saved_when_code_wrong(self):
        f = SimpleUploadedFile('spec.xlsx', b'not really excel')
        r = self.client.post('/api/reviews/', {'title': 'ADC', 'file': f, 'pjts': json.dumps(['H26-NOPE-XXX10-01'])})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(ReviewCase.objects.exists())

    def test_update_pjts_and_keep_when_missing(self):
        cid = self.post_json({'title': 'ADC', 'pjts': ['H26-SEC15L-IRS40-01']}).json()['id']
        url = f'/api/reviews/{cid}/'
        # pjts 없이 다른 칸만 고치면 PJT는 그대로
        r = self.client.put(url, {'line': 'T1'}, content_type='application/json')
        self.assertEqual(r.json()['pjts'], ['H26-SEC15L-IRS40-01'])
        # 바꾸기
        r = self.client.put(url, {'pjts': ['H26-SECT1-DMS25-01', 'H26-SEC15L-IRS40-01']}, content_type='application/json')
        self.assertEqual(r.json()['pjts'], ['H26-SECT1-DMS25-01', 'H26-SEC15L-IRS40-01'])
        # 없는 코드면 400, 전과 그대로 (다른 칸도 저장 안 됨)
        r = self.client.put(url, {'title': '바뀌면 안 됨', 'pjts': ['H26-NOPE-XXX10-01']}, content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(ReviewCase.objects.get(id=cid).title, 'ADC')
        self.assertEqual(self.client.get(url).json()['pjts'], ['H26-SECT1-DMS25-01', 'H26-SEC15L-IRS40-01'])
        # 빈 목록이면 모두 뺌
        r = self.client.put(url, {'pjts': []}, content_type='application/json')
        self.assertEqual(r.json()['pjts'], [])

    def test_list_has_pjts_and_quote_menu_sees_same_case(self):
        cid = self.post_json({'title': 'ADC', 'pjts': ['H26-SEC15L-IRS40-01']}).json()['id']
        items = self.client.get('/api/reviews/').json()['items']
        self.assertEqual(next(i for i in items if i['id'] == cid)['pjts'], ['H26-SEC15L-IRS40-01'])
        # 같은 심의건이 H/W SPEC 산정 › 견적서 목록에도 PJT로 보인다
        q = self.client.get('/api/reviews/quote-cases/?q=IRS40').json()['items']
        self.assertEqual([i['id'] for i in q], [cid])

    def test_global_search_by_pjt(self):
        cid = self.post_json({'title': 'ADC', 'pjts': ['H26-SEC15L-IRS40-01']}).json()['id']
        d = self.client.get('/api/search/?q=SEC15L').json()
        grp = next(g for g in d['groups'] if g['key'] == 'reviews')
        self.assertEqual(grp['items'][0]['id'], cid)
        self.assertEqual(grp['items'][0]['hint'], 'PJT H26-SEC15L-IRS40-01')
