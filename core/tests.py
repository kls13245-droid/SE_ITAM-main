import os
from datetime import date
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from . import monday
from .models import CustomerCode, MondaySync, PjtCode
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
            self.assertEqual(monday.pjt_groups(date(2026, 12, 9)), [G26])
            self.assertEqual(monday.pjt_groups(date(2027, 1, 2)), ['2027년 매출'])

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
            cust_log, pjt_log = sync_all(self.user, fetch_pjt=lambda b: SAMPLE, fetch_customer=boom)
        self.assertFalse(cust_log.ok)
        self.assertTrue(pjt_log.ok)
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
                mock.patch.object(monday, 'pjt_groups', return_value=[G26]):
            res = self.client.post('/api/core/pjt-codes/sync/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['sync']['pjt']['created'], 6)
        self.assertEqual(res.json()['sync']['cust']['created'], 6)
        self.assertEqual(MondaySync.objects.filter(started_by=self.admin).count(), 2)

    def test_admin_sync_all_failed(self):
        self.client.force_login(self.admin)
        with mock.patch.object(monday, 'fetch_pjt_items', side_effect=MondayError('토큰 거부')), \
                mock.patch.object(monday, 'fetch_customer_items', side_effect=MondayError('토큰 거부')):
            res = self.client.post('/api/core/pjt-codes/sync/')
        self.assertEqual(res.status_code, 502)
        self.assertEqual(res.json()['error'], '토큰 거부')

    def test_inactive_hidden_by_default(self):
        sync_pjt_codes(self.admin, fetch=lambda b: SAMPLE, groups=[])
        sync_pjt_codes(self.admin, fetch=lambda b: SAMPLE[:5], groups=[])
        self.client.force_login(self.member)
        self.assertEqual(len(self.client.get('/api/core/pjt-codes/').json()['codes']), 5)
        self.assertEqual(len(self.client.get('/api/core/pjt-codes/?active=0').json()['codes']), 7)
