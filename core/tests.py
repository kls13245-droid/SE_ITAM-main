import os
from datetime import date
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from . import monday
from .models import CustomerCode, MondaySync, PjtCode, ProductVersion, SiteOffice
from .monday import (DUP_ISSUE, MondayError, parse_code, site_map, sync_all, sync_customer_codes,
                     sync_pjt_codes)

G26 = '2026년 매출'


def item(mid, name, label='매출', status='사용 중', year='', group=G26, updated='2026-12-01T07:42:41Z'):
    return {'id': str(mid), 'name': name, 'updated_at': updated, 'group': {'title': group},
            'column_values': [{'id': 'label', 'text': label}, {'id': 'status', 'text': status},
                              {'id': 'color', 'text': year}]}


def cust(mid, name, customer, line, site, group='SSE', desc=''):
    return {'id': str(mid), 'name': name, 'updated_at': '2024-01-15T00:07:31Z', 'group': {'title': '고객사'},
            'column_values': [{'id': 'board_relation7', 'text': customer}, {'id': 'board_relation9', 'text': line},
                              {'id': 'board_relation6', 'text': site}, {'id': 'board_relation5', 'text': group},
                              {'id': 'long_text', 'text': desc}]}


SAMPLE = [
    item(1, 'H26-SEC15L-IRS40-01'),
    item(2, 'H26-SEC15L-IRS40-51'),
    item(3, 'H25-SECSPK-ADC25-01﻿﻿'),
    item(4, 'H26-EPSAll-DMM60-01'),
    item(5, 'New item', group='전체 리스트 (2023년 이전)'),
    item(6, 'H23-SASS2L-OSS99-01'),
    item(7, 'H23-SASS2L-OSS99-01'),
]
CUSTOMERS = [
    cust(11, 'SEC15L', 'SEC', '15L', 'MEM'),
    cust(12, 'SASS2L', 'SAS', 'S2L', 'SAS'),
    cust(13, 'EPSALL', 'EPS', 'ALL', 'ETC'),
    cust(14, 'SECALL', 'SEC', 'ALL', 'FOU'),
    cust(15, 'SECALL', 'SEC', 'ALL', 'MEM'),
    cust(16, 'BOE', 'BOE', '', 'BOE'),
]


def prod(mid, code, name='', family='', status='', base='', desc=''):
    # 연결 열(제품군)은 monday API처럼 text가 비고 display_value에 값이 온다
    return {'id': str(mid), 'name': code, 'updated_at': '2024-01-15T00:07:31Z', 'group': {'title': '제품(버전)'},
            'column_values': [{'id': 'text', 'text': name}, {'id': 'board_relation', 'text': None, 'display_value': family},
                              {'id': 'color', 'text': status}, {'id': 'base___', 'text': base}, {'id': 'long_text', 'text': desc}]}


PRODUCTS = [
    prod(31, 'IRS30', 'Review Image', 'DMS', '종료', 'IRS30'),
    prod(32, 'IRS40', 'Review Image', 'DMS', '진행', 'IRS40', '설명'),
    prod(33, 'X-ABC10', 'Sample', 'PCC'),
    prod(34, 'EMS'),
]


class ParseCodeTests(TestCase):
    def test_normal(self):
        code, p, issues = parse_code('H26-SEC15L-IRS40-01')
        self.assertEqual(code, 'H26-SEC15L-IRS40-01')
        self.assertEqual((p['sales_year'], p['customer'], p['line'], p['product'], p['version'], p['suffix']),
                         ('2026', 'SEC', '15L', 'IRS', '40', '01'))
        self.assertEqual(issues, [])

    def test_letters_in_suffix(self):
        _, p, issues = parse_code('H26-MIRERO-ROS99-RD')
        self.assertEqual((p['customer'], p['line'], p['suffix']), ('MIR', 'ERO', 'RD'))
        self.assertEqual(issues, [])

    def test_invisible_chars_removed_but_reported(self):
        code, p, issues = parse_code('H25-SECSPK-ADC25-01﻿﻿')
        self.assertEqual(code, 'H25-SECSPK-ADC25-01')
        self.assertEqual(p['product'], 'ADC')
        self.assertIn('보이지 않는 글자·앞뒤 공백 있음', issues)

    def test_lowercase_kept_in_code(self):
        code, p, issues = parse_code('H26-EPSAll-DMM60-01')
        self.assertEqual(code, 'H26-EPSAll-DMM60-01')   # 원래 표기 그대로
        self.assertEqual(p['line'], 'ALL')               # 나눈 값은 대문자
        self.assertIn('소문자 포함', issues)

    def test_bad_format(self):
        for name in ('New item', 'H24-SECCELL-ROS20-01', '[H24-SEMPSN-ADC40-01', 'H19-SKHALL-CBS99-0'):
            code, p, issues = parse_code(name)
            self.assertEqual(p['customer'], '', name)
            self.assertTrue(any(i.startswith('형식 불일치') for i in issues), name)


class PjtSyncTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('admin', password='pw', is_staff=True)

    @mock.patch.object(monday, 'CONF_FILE', monday.Path('/nonexistent/monday.env'))
    def test_default_group_is_this_years_sales(self):
        with mock.patch.dict('os.environ'):
            os.environ.pop('MONDAY_PJT_GROUPS', None)
            self.assertEqual(monday.pjt_groups(date(2026, 12, 9)), [G26, '2027년 매출'])
            self.assertEqual(monday.pjt_groups(date(2027, 1, 2)), ['2027년 매출', '2028년 매출'])

    def test_year_template_with_fixed_group(self):
        with mock.patch.dict('os.environ', {'MONDAY_PJT_GROUPS': '{year}년 매출, 2025년 매출'}):
            self.assertEqual(monday.pjt_groups(date(2027, 3, 1)), ['2027년 매출', '2025년 매출'])
        with mock.patch.dict('os.environ', {'MONDAY_PJT_GROUPS': ''}):
            self.assertEqual(monday.pjt_groups(date(2027, 3, 1)), [])

    def test_new_year_keeps_last_years_codes(self):
        """2026년에 '2026년 매출'을 가져온 뒤, 2027년에 '2027년 매출'만 가져와도 2026년 코드는 그대로 남는다."""
        sync_pjt_codes(self.user, fetch=lambda b: SAMPLE, groups=[G26])
        board_2027 = SAMPLE[1:] + [item(20, 'H27-SEC15L-IRS40-01', group='2027년 매출')]   # 1번은 monday에서 지움
        log = sync_pjt_codes(self.user, fetch=lambda b: board_2027, groups=['2027년 매출'])
        self.assertEqual((log.total, log.created, log.updated, log.deactivated), (1, 1, 0, 1))
        self.assertTrue(PjtCode.objects.get(monday_item_id='2').is_active)       # 지난해 코드는 그대로
        self.assertEqual(PjtCode.objects.get(monday_item_id='2').monday_group, G26)
        self.assertFalse(PjtCode.objects.get(monday_item_id='1').is_active)      # 보드에서 지운 것만 사라짐
        self.assertEqual(PjtCode.objects.filter(is_active=True).count(), 6 - 1 + 1)

    def test_only_selected_group(self):
        log = sync_pjt_codes(self.user, fetch=lambda b: SAMPLE, groups=[G26])
        self.assertEqual(log.total, 6)
        self.assertFalse(PjtCode.objects.filter(monday_item_id='5').exists())
        self.assertIn(G26, log.message)

    def test_all_groups(self):
        log = sync_pjt_codes(self.user, fetch=lambda b: SAMPLE, groups=[])
        self.assertTrue(log.ok)
        self.assertEqual((log.total, log.created, log.updated, log.deactivated), (7, 7, 0, 0))
        p = PjtCode.objects.get(monday_item_id='1')
        self.assertEqual((p.code_type, p.monday_status, p.monday_group), ('매출', '사용 중', G26))
        self.assertEqual(p.customer_line, 'SEC15L')
        self.assertEqual(log.started_by, self.user)

    def test_duplicates_marked(self):
        sync_pjt_codes(self.user, fetch=lambda b: SAMPLE, groups=[])
        dups = PjtCode.objects.filter(code='H23-SASS2L-OSS99-01')
        self.assertEqual(dups.count(), 2)
        self.assertTrue(all(DUP_ISSUE in p.issues for p in dups))
        self.assertNotIn(DUP_ISSUE, PjtCode.objects.get(monday_item_id='1').issues)

    def test_resync_updates_and_deactivates(self):
        sync_pjt_codes(self.user, fetch=lambda b: SAMPLE, groups=[])
        changed = [item(1, 'H26-SEC15L-IRS40-01', status='사용 중단')] + SAMPLE[1:5] + [item(8, 'H27-STST1L-ADC60-01')]
        log = sync_pjt_codes(self.user, fetch=lambda b: changed, groups=[])
        self.assertEqual((log.total, log.created, log.updated, log.deactivated), (6, 1, 1, 2))
        self.assertEqual(PjtCode.objects.get(monday_item_id='1').monday_status, '사용 중단')
        self.assertTrue(all(not p.is_active for p in PjtCode.objects.filter(monday_item_id__in=['6', '7'])))
        log2 = sync_pjt_codes(self.user, fetch=lambda b: changed, groups=[])
        self.assertEqual((log2.created, log2.updated, log2.deactivated), (0, 0, 0))

    def test_reappearing_item_reactivated(self):
        sync_pjt_codes(self.user, fetch=lambda b: SAMPLE, groups=[])
        sync_pjt_codes(self.user, fetch=lambda b: SAMPLE[:1], groups=[])
        self.assertFalse(PjtCode.objects.get(monday_item_id='2').is_active)
        sync_pjt_codes(self.user, fetch=lambda b: SAMPLE[:2], groups=[])
        self.assertTrue(PjtCode.objects.get(monday_item_id='2').is_active)

    def test_failure_is_logged_and_keeps_data(self):
        sync_pjt_codes(self.user, fetch=lambda b: SAMPLE, groups=[])

        def boom(board_id):
            raise MondayError('monday에 접속할 수 없습니다.')
        log = sync_pjt_codes(self.user, fetch=boom, groups=[])
        self.assertFalse(log.ok)
        self.assertIn('접속할 수 없습니다', log.message)
        self.assertEqual(PjtCode.objects.filter(is_active=True).count(), 7)

    @mock.patch.dict('os.environ', {'MONDAY_API_TOKEN': ''})
    def test_no_token_message(self):
        log = sync_pjt_codes(self.user)
        self.assertFalse(log.ok)
        self.assertIn('MONDAY_API_TOKEN', log.message)

    @mock.patch.dict('os.environ', {'MONDAY_API_TOKEN': 'x'})
    def test_fetch_follows_cursor(self):
        pages = [
            {'boards': [{'name': '프로젝트 코드', 'items_page': {'cursor': 'c1', 'items': SAMPLE[:3]}}]},
            {'next_items_page': {'cursor': 'c2', 'items': SAMPLE[3:5]}},
            {'next_items_page': {'cursor': None, 'items': SAMPLE[5:]}},
        ]
        with mock.patch.object(monday, '_post', side_effect=pages) as post:
            items = monday.fetch_pjt_items('123')
        self.assertEqual(len(items), 7)
        self.assertEqual(post.call_count, 3)
        self.assertEqual(post.call_args_list[1].args[1], {'c': 'c1'})

    @mock.patch.dict('os.environ', {'MONDAY_API_TOKEN': 'x'})
    def test_missing_board(self):
        with mock.patch.object(monday, '_post', return_value={'boards': []}):
            with self.assertRaises(MondayError):
                monday.fetch_pjt_items('123')


class CustomerSyncTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('admin', password='pw', is_staff=True)

    def test_customer_codes_saved(self):
        log = sync_customer_codes(self.user, fetch=lambda b: CUSTOMERS)
        self.assertTrue(log.ok)
        self.assertEqual((log.kind, log.total, log.created), ('cust', 6, 6))
        c = CustomerCode.objects.get(monday_item_id='11')
        self.assertEqual((c.code, c.customer, c.line, c.site, c.customer_group), ('SEC15L', 'SEC', '15L', 'MEM', 'SSE'))
        self.assertIn('고객사3+라인3 (6자리)이 아님', CustomerCode.objects.get(code='BOE').issues)
        self.assertTrue(all(DUP_ISSUE in c.issues for c in CustomerCode.objects.filter(code='SECALL')))

    def test_site_map(self):
        sync_customer_codes(self.user, fetch=lambda b: CUSTOMERS)
        m = site_map()
        self.assertEqual(m['SEC15L'], ['MEM'])
        self.assertEqual(m['SECALL'], ['FOU', 'MEM'])

    def test_sync_all_continues_when_one_fails(self):
        def boom(board_id):
            raise MondayError('보드 없음')
        with mock.patch.object(monday, 'pjt_groups', return_value=[]):
            cust_log, pjt_log, prod_log = sync_all(self.user, fetch_pjt=lambda b: SAMPLE, fetch_customer=boom,
                                                    fetch_product=lambda b: PRODUCTS)
        self.assertFalse(cust_log.ok)
        self.assertTrue(pjt_log.ok)
        self.assertTrue(prod_log.ok)
        self.assertEqual(PjtCode.objects.count(), 7)


class ApiTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='pw', is_staff=True)
        self.member = User.objects.create_user('member', password='pw')

    def _load(self):
        sync_customer_codes(self.admin, fetch=lambda b: CUSTOMERS)
        sync_pjt_codes(self.admin, fetch=lambda b: SAMPLE + [item(9, 'H26-SECALL-CBS99-01')], groups=[G26])

    def test_login_required(self):
        self.assertEqual(self.client.get('/api/core/pjt-codes/').status_code, 401)
        self.assertEqual(self.client.get('/api/core/customer-codes/').status_code, 401)

    def test_pjt_list_shows_site(self):
        self._load()
        self.client.force_login(self.member)
        d = self.client.get('/api/core/pjt-codes/').json()
        by_code = {c['code']: c for c in d['codes']}
        one = by_code['H26-SEC15L-IRS40-01']
        self.assertEqual((one['customer'], one['site'], one['line'], one['site_status']), ('SEC', 'MEM', '15L', 'ok'))
        lower = by_code['H26-EPSAll-DMM60-01']                      # 소문자 코드도 대문자로 찾는다
        self.assertEqual(lower['site'], 'ETC')
        multi = by_code['H26-SECALL-CBS99-01']
        self.assertEqual((multi['site'], multi['sites'], multi['site_status']), ('', ['FOU', 'MEM'], 'multi'))
        none = by_code['H25-SECSPK-ADC25-01']
        self.assertEqual((none['sites'], none['site_status']), ([], 'none'))
        self.assertEqual(d['groups'], monday.pjt_groups())

    def test_customer_list_counts_pjt(self):
        self._load()
        self.client.force_login(self.member)
        codes = self.client.get('/api/core/customer-codes/').json()['codes']
        sec15l = next(c for c in codes if c['code'] == 'SEC15L')
        self.assertEqual((sec15l['site'], sec15l['pjt_count']), ('MEM', 2))

    def test_member_can_list_but_not_sync(self):
        self._load()
        self.client.force_login(self.member)
        d = self.client.get('/api/core/pjt-codes/').json()
        self.assertFalse(d['can_sync'])
        self.assertEqual(d['last_ok_sync']['cust']['total'], 6)
        self.assertEqual(self.client.post('/api/core/pjt-codes/sync/').status_code, 403)

    def test_admin_sync_both_boards(self):
        self.client.force_login(self.admin)
        with mock.patch.object(monday, 'fetch_pjt_items', return_value=SAMPLE), \
                mock.patch.object(monday, 'fetch_customer_items', return_value=CUSTOMERS), \
                mock.patch.object(monday, 'fetch_product_items', return_value=PRODUCTS), \
                mock.patch.object(monday, 'pjt_groups', return_value=[G26]):
            res = self.client.post('/api/core/pjt-codes/sync/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['sync']['pjt']['created'], 6)
        self.assertEqual(res.json()['sync']['cust']['created'], 6)
        self.assertEqual(MondaySync.objects.filter(started_by=self.admin).count(), 3)

    def test_admin_sync_all_failed(self):
        self.client.force_login(self.admin)
        with mock.patch.object(monday, 'fetch_pjt_items', side_effect=MondayError('토큰 거부')), \
                mock.patch.object(monday, 'fetch_customer_items', side_effect=MondayError('토큰 거부')), \
                mock.patch.object(monday, 'fetch_product_items', side_effect=MondayError('토큰 거부')):
            res = self.client.post('/api/core/pjt-codes/sync/')
        self.assertEqual(res.status_code, 502)
        self.assertEqual(res.json()['error'], '토큰 거부')

    def test_inactive_hidden_by_default(self):
        sync_pjt_codes(self.admin, fetch=lambda b: SAMPLE, groups=[])
        sync_pjt_codes(self.admin, fetch=lambda b: SAMPLE[:5], groups=[])
        self.client.force_login(self.member)
        self.assertEqual(len(self.client.get('/api/core/pjt-codes/').json()['codes']), 5)
        self.assertEqual(len(self.client.get('/api/core/pjt-codes/?active=0').json()['codes']), 7)


# ---------------------------------------------------------------------------
# 엑셀·CSV로 넣기
# ---------------------------------------------------------------------------
import io  # noqa: E402

import openpyxl  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from . import fileimport  # noqa: E402
from assets.services import ValidationError  # noqa: E402

PJT_HEADER = ['Name', '하위 아이템', '설명', '영업 담당자', '코드 구분', '상태', '매출 년도', '라인']


def xlsx(rows):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def monday_pjt_export():
    """monday '엑셀로 내보내기' 모양: 보드 이름 → (그룹 제목 → 머리글 → 항목들 → 빈 줄) 반복, 하위 아이템 포함."""
    return xlsx([
        ['프로젝트 코드'], [],
        ['2026년 매출'], PJT_HEADER,
        ['H26-SEC15L-IRS40-01', '', '', '홍길동', '매출', '사용 중', '', '15L'],
        [None, 'Subitems', 'Owner', 'Status', 'Date'],
        [None, '하위 작업', '김', 'Done', '2026-01-01'],
        ['H26-SEC15L-IRS40-51', '', '', '', '매출', '사용 중', '', ''],
        ['H26-EPSAll-DMM60-01', '', '', '', '매출', '사용 중', '', ''],
        [],
        ['2025년 매출'], PJT_HEADER,
        ['H25-SECS5L-DAQ25-01', '', '', '', '매출', '사용 중', '2025', ''],
        [],
        ['2026년 관리코드'], PJT_HEADER,
        ['H26-MATATT-MGT99-TL', '', '', '', '관리', '사용 중', '', ''],
    ])


def monday_customer_export():
    header = ['Name', '하위 아이템', '고객사 그룹', '고객사', '라인', '사이트', 'Area', '설명']
    return xlsx([
        ['고객사 코드'], [], ['고객사'], header,
        ['SEC15L', '', 'SSE', 'SEC', '15L', 'MEM', 'SEC_MEM', ''],
        ['EPSALL', '', 'ETC', 'EPS', 'ALL', 'ETC', 'EPS_ETC', ''],
        ['SECALL', '', 'SSE', 'SEC', 'ALL', 'FOU', '', ''],
        ['SECALL', '', 'SSE', 'SEC', 'ALL', 'MEM', '', ''],
        ['BOE', '', 'ETC', 'BOE', 'ALL', 'BOE', '', ''],
    ])


class FileParseTests(TestCase):
    def test_monday_export_groups_and_subitems(self):
        items, info = fileimport.parse_rows(fileimport.read_rows(monday_pjt_export(), 'a.xlsx'), 'pjt')
        self.assertEqual([i['name'] for i in items],
                         ['H26-SEC15L-IRS40-01', 'H26-SEC15L-IRS40-51', 'H26-EPSAll-DMM60-01', 'H25-SECS5L-DAQ25-01', 'H26-MATATT-MGT99-TL'])
        self.assertEqual([i['group']['title'] for i in items],
                         [G26, G26, G26, '2025년 매출', '2026년 관리코드'])
        first = {c['id']: c['text'] for c in items[0]['column_values']}
        self.assertEqual((first['label'], first['status']), ('매출', '사용 중'))
        self.assertEqual(info['missing_columns'], [])
        self.assertFalse(info['has_item_id'])

    def test_plain_csv_with_group_column(self):
        csv_bytes = 'PJT 코드,코드 구분,상태,그룹\nH26-SEC15L-IRS40-01,매출,사용 중,2026년 매출\n'.encode('utf-8-sig')
        items, info = fileimport.parse_rows(fileimport.read_rows(csv_bytes, 'a.csv'), 'pjt')
        self.assertEqual((items[0]['name'], items[0]['group']['title']), ('H26-SEC15L-IRS40-01', G26))
        self.assertEqual(info['missing_columns'], ['매출 년도'])

    def test_no_header(self):
        with self.assertRaises(ValidationError):
            fileimport.parse_rows([['그냥', '표'], ['a', 'b']], 'pjt')

    def test_xls_rejected(self):
        with self.assertRaises(ValidationError):
            fileimport.read_rows(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'0' * 10, 'a.xls')


class FileImportTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='pw', is_staff=True)

    def test_preview_does_not_save(self):
        r = fileimport.import_file('pjt', monday_pjt_export(), 'a.xlsx', groups=[G26])
        self.assertFalse(r['applied'])
        self.assertEqual((r['read'], r['importing'], r['created']), (5, 3, 3))
        self.assertEqual(PjtCode.objects.count(), 0)
        self.assertEqual([g['name'] for g in r['groups']], [G26, '2025년 매출', '2026년 관리코드'])

    def test_default_group_this_year_if_in_file(self):
        with mock.patch.object(fileimport, 'pjt_groups', return_value=[G26]):
            r = fileimport.import_file('pjt', monday_pjt_export(), 'a.xlsx')
        self.assertEqual((r['selected_groups'], r['importing']), ([G26], 3))
        with mock.patch.object(fileimport, 'pjt_groups', return_value=['2030년 매출']):
            r = fileimport.import_file('pjt', monday_pjt_export(), 'a.xlsx')
        self.assertEqual((r['selected_groups'], r['importing']), ([], 5))   # 파일에 없으면 전체

    def test_apply_and_reapply(self):
        r = fileimport.import_file('pjt', monday_pjt_export(), 'a.xlsx', user=self.admin, groups=[G26], apply=True)
        self.assertTrue(r['applied'])
        self.assertEqual(PjtCode.objects.count(), 3)
        p = PjtCode.objects.get(code='H26-SEC15L-IRS40-01')
        self.assertEqual((p.customer, p.line, p.code_type, p.monday_group), ('SEC', '15L', '매출', G26))
        self.assertTrue(p.monday_item_id.startswith('file:'))
        log = MondaySync.objects.get()
        self.assertEqual((log.board_id, log.total, log.created, log.started_by), ('file', 3, 3, self.admin))
        r2 = fileimport.import_file('pjt', monday_pjt_export(), 'a.xlsx', groups=[G26], apply=True)
        self.assertEqual((r2['created'], r2['updated']), (0, 0))
        self.assertEqual(PjtCode.objects.count(), 3)

    def test_file_continues_rows_from_api_snapshot(self):
        """스냅샷·API로 들어온 줄(진짜 monday ID)과 같은 코드면 그 줄을 갱신한다 (중복으로 쌓이지 않음)."""
        sync_pjt_codes(self.admin, fetch=lambda b: SAMPLE[:2], groups=[])
        r = fileimport.import_file('pjt', monday_pjt_export(), 'a.xlsx', groups=[G26], apply=True)
        self.assertEqual((r['created'], r['updated'], r['unchanged']), (1, 0, 2))
        self.assertEqual(PjtCode.objects.count(), 3)
        self.assertTrue(PjtCode.objects.filter(monday_item_id='1', code='H26-SEC15L-IRS40-01').exists())

    def test_missing_rows_kept_unless_asked(self):
        sync_pjt_codes(self.admin, fetch=lambda b: [item(99, 'H26-SKSALL-PCC30-01')], groups=[])
        fileimport.import_file('pjt', monday_pjt_export(), 'a.xlsx', groups=[G26], apply=True)
        self.assertTrue(PjtCode.objects.get(monday_item_id='99').is_active)
        r = fileimport.import_file('pjt', monday_pjt_export(), 'a.xlsx', groups=[G26], deactivate_missing=True, apply=True)
        self.assertEqual(r['deactivated'], 1)
        self.assertFalse(PjtCode.objects.get(monday_item_id='99').is_active)

    def test_customer_codes_with_duplicates(self):
        r = fileimport.import_file('cust', monday_customer_export(), 'c.xlsx', apply=True)
        self.assertEqual((r['importing'], r['created']), (5, 5))
        self.assertEqual(sorted(CustomerCode.objects.filter(code='SECALL').values_list('site', flat=True)), ['FOU', 'MEM'])
        self.assertEqual(site_map()['SEC15L'], ['MEM'])
        r2 = fileimport.import_file('cust', monday_customer_export(), 'c.xlsx', apply=True)
        self.assertEqual((r2['created'], r2['updated']), (0, 0))   # 같은 코드 2줄도 순서대로 이어받음

    def test_template_roundtrip(self):
        for kind in ('pjt', 'cust'):
            r = fileimport.import_file(kind, fileimport.template_xlsx(kind), 't.xlsx', groups=[])
            self.assertEqual(r['importing'], 1, kind)
            self.assertEqual(r['missing_columns'], [], kind)


class FileImportApiTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='pw', is_staff=True)
        self.member = User.objects.create_user('member', password='pw')

    def _post(self, kind, data, name='a.xlsx', **fields):
        return self.client.post(f'/api/core/import/{kind}/', {'file': SimpleUploadedFile(name, data), **fields})

    def test_member_forbidden(self):
        self.client.force_login(self.member)
        self.assertEqual(self._post('pjt', monday_pjt_export()).status_code, 403)

    def test_preview_then_apply(self):
        self.client.force_login(self.admin)
        res = self._post('pjt', monday_pjt_export(), groups='["2026년 매출"]')
        self.assertEqual(res.status_code, 200)
        self.assertEqual((res.json()['importing'], res.json()['applied']), (3, False))
        res = self._post('pjt', monday_pjt_export(), groups='["2026년 매출"]', apply='1')
        self.assertTrue(res.json()['applied'])
        self.assertEqual(PjtCode.objects.count(), 3)

    def test_bad_file_message(self):
        self.client.force_login(self.admin)
        res = self._post('cust', b'not,a\nreal,file\n', name='a.csv')
        self.assertEqual(res.status_code, 400)
        self.assertIn('머리글', res.json()['error'])

    def test_template_download(self):
        self.client.force_login(self.member)
        res = self.client.get('/api/core/import/cust/template/')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.content.startswith(b'PK'))


def monday_site_export():
    """monday '사업장' 보드 내보내기 모양."""
    return xlsx([
        ['사업장'], ['전체 사업장'], ['Name', '사이트 (사업부)', '설명'],
        ['삼성전자 Memory', 'MEM', '메모리'],
        ['삼성전자 Foundry 12인치', 'FOU', 'S라인'],
        ['삼성전자 Foundry 8인치', 'FOU', '6L, 7L'],
        ['나노솔텍', None, None],
    ])


class SiteOfficeTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('admin', password='pw', is_staff=True)

    def test_import_site_offices(self):
        r = fileimport.import_file('site', monday_site_export(), '사업장.xlsx', apply=True)
        self.assertEqual((r['read'], r['created'], r['with_issues']), (4, 4, 1))
        self.assertEqual(sorted(SiteOffice.objects.filter(site='FOU').values_list('code', flat=True)),
                         ['삼성전자 Foundry 12인치', '삼성전자 Foundry 8인치'])
        self.assertIn('사이트 코드 없음', SiteOffice.objects.get(code='나노솔텍').issues)
        r2 = fileimport.import_file('site', monday_site_export(), '사업장.xlsx', apply=True)
        self.assertEqual((r2['created'], r2['updated']), (0, 0))

    def test_pjt_list_joins_customer_code_and_site_office(self):
        fileimport.import_file('pjt', monday_pjt_export(), 'p.xlsx', groups=[G26], apply=True)
        fileimport.import_file('cust', monday_customer_export(), 'c.xlsx', apply=True)
        fileimport.import_file('site', monday_site_export(), 's.xlsx', apply=True)
        self.client.force_login(self.admin)
        codes = {c['code']: c for c in self.client.get('/api/core/pjt-codes/').json()['codes']}
        one = codes['H26-SEC15L-IRS40-01']
        self.assertEqual((one['customer'], one['site'], one['line']), ('SEC', 'MEM', '15L'))
        self.assertEqual(one['site_offices'], [{'name': '삼성전자 Memory', 'description': '메모리'}])
        offices = self.client.get('/api/core/site-offices/').json()['offices']
        mem = next(o for o in offices if o['site'] == 'MEM')
        self.assertEqual(mem['pjt_count'], 2)   # SEC15L 두 코드


class GlobalSearchTests(TestCase):
    """상단 전체 검색 (2026-12-09): 장애·유지보수 · ADB 심의 · 발주·납품 · 기준정보"""

    def setUp(self):
        import datetime
        from django.contrib.auth.models import User
        from catalog.models import PartCode
        from incidents.models import Incident, IncidentLog
        from receiving.models import Project, ReceivingUnit
        from reviews.models import ReviewCase, ReviewProject, SpecItem
        User.objects.create_user('kms', password='pw')
        self.client.login(username='kms', password='pw')
        inc = Incident.objects.create(title='P2 DB 서버 PSU 불량', occurred_on=datetime.date(2026, 12, 1), asset_name='KR-P2-DB01')
        IncidentLog.objects.create(incident=inc, text='벤더 RMA 접수 (케이스 7788)')
        Incident.objects.create(title='스위치 점검', kind='MAINT', status='DONE', occurred_on=datetime.date(2026, 11, 1))
        case = ReviewCase.objects.create(title='P2F MMS 서버 교체', line='P2', product='MMS', year='2026')
        ReviewProject.objects.create(case=case, name='AMADEUS 가상화')
        SpecItem.objects.create(case=case, block='server', model='PowerEdge R760', qty=2)
        p = Project.objects.create(project_code='H26-SEC15L-IRS40-01', name='P1 IRS 증설', customer='SEC P1')
        ReceivingUnit.objects.create(project=p, block='server', model='R760', serial_number='3C8QCF4')
        PjtCode.objects.create(monday_item_id='1', code='H26-SEC15L-IRS40-01', customer='SEC', line='15L', suffix='01')
        CustomerCode.objects.create(monday_item_id='2', code='SEC15L', customer='SEC', line='15L', site='P1')
        PartCode.objects.create(name='PowerEdge R760', cis_code='CIS-R760-01')

    def find(self, q):
        r = self.client.get('/api/search/', {'q': q})
        self.assertEqual(r.status_code, 200, r.content)
        return {g['key']: g for g in r.json()['groups']}

    def test_each_area(self):
        g = self.find('psu')
        self.assertEqual([i['title'] for i in g['incidents']['items']], ['P2 DB 서버 PSU 불량'])
        self.assertEqual(g['incidents']['items'][0]['open'], {'view': 'incidents', 'id': g['incidents']['items'][0]['id']})
        g = self.find('7788')                       # 진행 기록 글에서도
        self.assertIn('7788', g['incidents']['items'][0]['hint'])
        g = self.find('amadeus')                    # 심의 과제명
        self.assertEqual(g['reviews']['items'][0]['title'], 'P2F MMS 서버 교체')
        g = self.find('3c8qcf4')                    # 입고 장비 S/N
        self.assertEqual(g['receiving']['items'][0]['open'], {'view': 'receiving', 'code': 'H26-SEC15L-IRS40-01'})
        self.assertIn('3C8QCF4', g['receiving']['items'][0]['hint'])
        g = self.find('sec15l')                     # 기준정보 PJT·고객사 코드 + 발주·납품 프로젝트
        kinds = [i['open'].get('sub') for i in g['master']['items']]
        self.assertIn('pjt', kinds)
        self.assertIn('cust', kinds)
        self.assertIn('receiving', g)
        g = self.find('r760')                       # 심의 구매 사양 모델 + 부품 코드
        self.assertIn('reviews', g)
        self.assertEqual([i['open'] for i in g['master']['items']], [{'view': 'master', 'tab': 'codes', 'q': 'PowerEdge R760'}])

    def test_short_or_empty(self):
        self.assertEqual(self.find('p'), {})
        self.assertEqual(self.find(''), {})

    def test_login_required(self):
        from django.test import Client
        self.assertEqual(Client().get('/api/search/', {'q': 'psu'}).status_code, 401)


class ProductVersionTests(TestCase):
    """기준정보 › 미래로 제품 (2026-12-22)"""

    def setUp(self):
        self.admin = User.objects.create_user('admin', password='pw', is_staff=True)
        self.member = User.objects.create_user('member', password='pw')

    def test_split_product(self):
        self.assertEqual(monday.split_product('ADC60'), ('ADC', '60'))
        self.assertEqual(monday.split_product('X-Abc10'), ('X-ABC', '10'))
        self.assertEqual(monday.split_product('EMS'), ('EMS', ''))

    def test_sync(self):
        log = monday.sync_products(self.admin, fetch=lambda b: PRODUCTS)
        self.assertEqual((log.kind, log.ok, log.total, log.created, log.with_issues), ('prod', True, 4, 4, 1))
        p = ProductVersion.objects.get(code='IRS40')
        self.assertEqual((p.product, p.version, p.name, p.family, p.status, p.base_version, p.description),
                         ('IRS', '40', 'Review Image', 'DMS', '진행', 'IRS40', '설명'))
        self.assertEqual(ProductVersion.objects.get(code='EMS').issues, [monday.NO_VERSION_ISSUE])
        log = monday.sync_products(self.admin, fetch=lambda b: PRODUCTS[1:])
        self.assertEqual((log.created, log.updated, log.deactivated), (0, 0, 1))

    @mock.patch.dict('os.environ', {'MONDAY_API_TOKEN': 'x'})
    def test_relation_display_value_requested(self):
        with mock.patch.object(monday, '_post', return_value={'boards': [{'items_page': {'cursor': None, 'items': []}}]}) as post:
            monday.fetch_product_items('1')
        self.assertIn('BoardRelationValue { display_value }', post.call_args.args[0])

    def test_list_with_pjt_counts_and_pjt_only(self):
        self.assertEqual(self.client.get('/api/core/products/').status_code, 401)
        monday.sync_products(self.admin, fetch=lambda b: PRODUCTS)
        sync_pjt_codes(self.admin, fetch=lambda b: SAMPLE, groups=[G26])
        self.client.force_login(self.member)
        d = self.client.get('/api/core/products/').json()
        by = {p['code']: p for p in d['products']}
        self.assertEqual((by['IRS40']['source'], by['IRS40']['pjt_count']), ('monday', 2))
        self.assertEqual(by['IRS30']['pjt_count'], 0)
        self.assertEqual((by['DMM60']['source'], by['DMM60']['pjt_count']), ('pjt', 1))   # 보드에 없고 PJT 코드에만
        self.assertEqual(ProductVersion.objects.count(), 4)                               # 저장하지 않음
        self.assertFalse(d['can_sync'])

    def test_removed_from_board_but_used(self):
        monday.sync_products(self.admin, fetch=lambda b: PRODUCTS)
        monday.sync_products(self.admin, fetch=lambda b: PRODUCTS[:1])
        sync_pjt_codes(self.admin, fetch=lambda b: SAMPLE, groups=[G26])
        self.client.force_login(self.member)
        by = [(p['code'], p['source'], p['is_active']) for p in self.client.get('/api/core/products/').json()['products']]
        self.assertIn(('IRS40', 'pjt', True), by)
        self.assertNotIn(('IRS40', 'monday', False), by)

    def test_excel_import(self):
        data = xlsx([
            ['제품 버전'], ['제품(버전)'], ['Name', '상태', '제품군', 'BASE 버전', '맵핑 RD코드', '제품명', '제품 설명', '생성 로그'],
            ['IRS40', '진행', 'DMS', 'IRS40', None, 'Review Image', '설명', 'x'],
            ['EMS', None, None, None, None, None, None, 'x'],
        ])
        r = fileimport.import_file('prod', data, 'p.xlsx', apply=True)
        self.assertEqual((r['read'], r['created'], r['with_issues'], r['missing_columns']), (2, 2, 1, []))
        p = ProductVersion.objects.get(code='IRS40')
        self.assertEqual((p.product, p.version, p.family, p.status, p.name), ('IRS', '40', 'DMS', '진행', 'Review Image'))
        r = fileimport.import_file('prod', data, 'p.xlsx', apply=True)
        self.assertEqual((r['created'], r['updated']), (0, 0))
        r = fileimport.import_file('prod', fileimport.template_xlsx('prod'), 't.xlsx')
        self.assertEqual((r['importing'], r['missing_columns']), (1, []))

    def test_global_search(self):
        monday.sync_products(self.admin, fetch=lambda b: PRODUCTS)
        self.client.force_login(self.member)
        g = {x['key']: x for x in self.client.get('/api/search/', {'q': 'irs4'}).json()['groups']}
        self.assertEqual([i['open'] for i in g['master']['items']], [{'view': 'master', 'tab': 'products', 'q': 'IRS40'}])
