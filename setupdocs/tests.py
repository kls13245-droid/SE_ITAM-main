import io

from django.contrib.auth.models import User
from django.test import Client, TestCase
from openpyxl import load_workbook

from catalog.models import CpuSpec
from core.models import PjtCode
from reviews.models import ReviewCase, ReviewDiagram, SpecItem

from . import services as sv
from .models import HostnameChange, SetupDoc, SetupUnit

PJT = 'H26-SECS5L-DMS25-01'


class SetupDocTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('jaegyu', password='pw')
        self.c = Client()
        self.c.login(username='jaegyu', password='pw')
        PjtCode.objects.create(monday_item_id='1', code=PJT, customer='SEC', line='S5L', product='DMS', version='25', suffix='01')
        CpuSpec.objects.create(name='Xeon Gold 6430', clock='2.1', cores='16')
        self.case = ReviewCase.objects.create(title='테일러 DM25 신규', product='DM', line='T1', status='DONE')
        srv = dict(cpu='Xeon Gold 6430', cpu_qty=1, mem=32, mem_qty=4, os='RHEL 9.2')
        self.db = SpecItem.objects.create(case=self.case, block='server', order=1, name='T1-DM25-DB-A/S', qty=2,
                                          maker='Dell', model='R760', data=srv)
        self.vm = SpecItem.objects.create(case=self.case, block='server', order=2, name='T1-DM25-SVR-01~02', qty=2,
                                          maker='Dell', model='R760', data=dict(srv, os='vSphere 8'))
        SpecItem.objects.create(case=self.case, block='server', order=3, name='OLD-DB', qty=1, origin='existing', data=srv)
        SpecItem.objects.create(case=self.case, block='storage', order=4, name='DM25-PURESTORAGE', qty=1, maker='Pure', model='X20')
        SpecItem.objects.create(case=self.case, block='etc', order=5, kind='Rack', name='RACK', qty=1)
        SpecItem.objects.create(case=self.case, block='etc', order=6, kind='SAN', name='DM25-SAN', qty=1)
        SpecItem.objects.create(case=self.case, block='nw', order=7, name='DM25-DCS-7050SX3', qty=1)
        ReviewDiagram.objects.create(case=self.case, kind='res', data={'rows': {str(self.vm.id): {'guests': [
            {'E': 'T1-DM25-IFR-01', 'S': 16, 'AA': 32}, {'E': 'T1-DM25-IFR-02', 'S': 16, 'AA': 32}, {'E': 'T1-vCenter', 'S': 4}]}}})

    def j(self, method, url, data=None, code=200):
        r = getattr(self.c, method)(url, data or {}, content_type='application/json')
        self.assertEqual(r.status_code, code, r.content.decode())
        return r.json()

    def make(self, **kw):
        return self.j('post', '/api/setup-docs/', {'source': 'review', 'case': self.case.id, **kw})['doc']

    def test_from_review_expands_units_and_guests(self):
        d = self.make()
        names = [u['hostname'] for u in d['unit_rows']]
        self.assertEqual(names, ['T1-DM25-DB-A', 'T1-DM25-DB-S', 'T1-DM25-SVR-01', 'T1-DM25-SVR-02',
                                 'DM25-PURESTORAGE', 'DM25-SAN', 'DM25-DCS-7050SX3'])   # 기존 장비·Rack 제외
        kinds = [u['kind'] for u in d['unit_rows']]
        self.assertEqual(kinds[4:], ['storage', 'san', 'switch'])
        db = d['unit_rows'][0]
        self.assertEqual((db['core'], db['mem'], db['os']), ('16', '128', 'RHEL 9.2'))
        svr1, svr2 = d['unit_rows'][2], d['unit_rows'][3]
        self.assertEqual([g['hostname'] for g in svr1['guests']], ['T1-DM25-IFR-01', 'T1-vCenter'])   # 번호 없는 VM은 첫 대
        self.assertEqual([g['hostname'] for g in svr2['guests']], ['T1-DM25-IFR-02'])
        self.assertEqual(d['product'], 'DM')
        self.assertTrue(d['pjt_missing'])
        self.assertEqual(db['key'], 'PJT 코드 대기 + T1-DM25-DB-A')
        self.assertTrue(any(c['level'] == 'warn' and 'PJT 코드 없음' in c['text'] for c in d['checks']))

    def test_pjt_code_only_issued(self):
        self.j('post', '/api/setup-docs/', {'source': 'review', 'case': self.case.id, 'pjt_code': 'TMP-2612-0001'}, 400)
        d = self.make(pjt_code=PJT.lower())
        self.assertEqual(d['pjt_code'], PJT)
        self.assertEqual(d['unit_rows'][0]['key'], f'{PJT} + T1-DM25-DB-A')

    def test_hostname_unique_in_pjt_and_change_history(self):
        d = self.make(pjt_code=PJT)
        u0, u1 = d['unit_rows'][0], d['unit_rows'][1]
        r = self.j('put', f"/api/setup-docs/units/{u1['id']}/", {'hostname': 'T1-DM25-DB-A'}, 400)
        self.assertIn('이미 있습니다', r['error'])
        d = self.j('put', f"/api/setup-docs/units/{u1['id']}/", {'hostname': 'T1-DM25-WEB-01', 'reason': '고객 요청'})['doc']
        self.assertEqual(d['changes'][0]['old'], 'T1-DM25-DB-S')
        self.assertEqual(d['changes'][0]['reason'], '고객 요청')
        self.assertTrue(any(x['field'] == 'hostname' for x in d['diffs']))
        # 같은 PJT 코드의 다른 문서와도 겹치면 막음
        self.j('post', '/api/setup-docs/', {'source': 'review', 'case': self.case.id, 'pjt_code': PJT}, 400)

    def test_hand_over_without_pjt_warns_but_passes(self):
        d = self.make()
        d = self.j('post', f"/api/setup-docs/{d['id']}/hand-over/")['doc']
        self.assertEqual(d['status'], 'HANDED')
        self.assertEqual(d['next_step'], 'po')
        self.assertTrue(all(u['locked'] for u in d['unit_rows']))
        r = self.j('put', f"/api/setup-docs/units/{d['unit_rows'][0]['id']}/", {'hostname': 'X'}, 400)
        self.assertIn('잠겨', r['error'])
        # 잠근 뒤에도 IP 등은 고칠 수 있음
        self.j('put', f"/api/setup-docs/units/{d['unit_rows'][0]['id']}/", {'mgmt_ip': '100.100.110.2'})

    def test_hand_over_blocks_empty_hostname(self):
        d = self.j('post', '/api/setup-docs/', {'source': 'none', 'title': '평택 DEMO', 'product': 'IRIS',
                                                'counts': {'server': 2}})['doc']
        self.assertEqual(d['next_step'], 'intake')   # 심의 없음 = 사내 입고로
        r = self.j('post', f"/api/setup-docs/{d['id']}/hand-over/", code=400)
        self.assertIn('hostname 빈', r['error'])
        for i, u in enumerate(d['unit_rows']):
            self.j('put', f"/api/setup-docs/units/{u['id']}/", {'hostname': f'T1-IRIS-LDR-0{i + 1}'})
        d = self.j('post', f"/api/setup-docs/{d['id']}/hand-over/")['doc']
        self.assertEqual(d['status'], 'HANDED')

    def test_sn_fill_switches_key_and_status(self):
        d = self.make(pjt_code=PJT)
        self.j('post', f"/api/setup-docs/units/{d['unit_rows'][0]['id']}/sn/", {'serial_number': 'SN1'}, 400)   # 넘기기 전
        d = self.j('post', f"/api/setup-docs/{d['id']}/hand-over/")['doc']
        ids = [u['id'] for u in d['unit_rows']]
        d = self.j('post', f'/api/setup-docs/units/{ids[0]}/sn/', {'serial_number': '5SSKCH4'})['doc']
        self.assertEqual(d['status'], 'RECEIVING')
        self.assertEqual(d['unit_rows'][0]['key'], 'S/N 5SSKCH4')
        self.assertEqual(d['unit_rows'][0]['id'], ids[0])   # 줄 id 그대로
        self.j('post', f'/api/setup-docs/units/{ids[1]}/sn/', {'serial_number': '5sskch4'}, 400)   # 겹침
        for i, uid in enumerate(ids[1:]):
            d = self.j('post', f'/api/setup-docs/units/{uid}/sn/', {'serial_number': f'SN{i}'})['doc']
        self.assertEqual(d['status'], 'DONE')

    def test_ip_band_warning_only(self):
        d = self.make()
        u = d['unit_rows'][0]
        d = self.j('put', f"/api/setup-docs/units/{u['id']}/", {'mgmt_ip': '100.100.120.7', 'private_ip': '100.100.100.101(100)'})['doc']
        self.assertEqual(len(d['unit_rows'][0]['ip_warnings']), 1)
        self.assertEqual(d['bands']['mgmt'], '100.100.110.x')

    def test_guests_and_excel(self):
        d = self.make(pjt_code=PJT)
        svr = d['unit_rows'][2]
        guests = svr['guests'] + [{'hostname': 'T1-DM25-MGR-01', 'core': '16', 'mem': '20', 'os': 'RHEL 9.2',
                                   'local_volume': '/ : 100GB · /home : 140GB', 'private_ip': '100.100.100.106'}]
        d = self.j('put', f"/api/setup-docs/units/{svr['id']}/", {'guests': guests, 'hypervisor_ip': '192.168.90.102'})['doc']
        self.assertEqual(len(d['unit_rows'][2]['guests']), 3)
        self.j('put', f"/api/setup-docs/units/{d['unit_rows'][0]['id']}/",
               {'storage_volume': '/appdata/inspdb : 18TB', 'ha_volume': '10', 'local_volume': '/ : 50GB · /home : 나머지'})
        r = self.c.get(f"/api/setup-docs/{d['id']}/excel/")
        self.assertEqual(r.status_code, 200)
        ws = load_workbook(io.BytesIO(r.content)).active
        self.assertEqual(ws['C3'].value, 'Hostname')
        self.assertEqual(ws['O4'].value, 'Storage Volume')
        self.assertEqual(ws['C5'].value, 'T1-DM25-DB-A')
        self.assertEqual(ws['R5'].value, '10')
        self.assertEqual(ws['M5'].value, '/ : 50GB')
        col_i = [ws.cell(r_, 9).value for r_ in range(5, 20)]
        self.assertIn('T1-DM25-MGR-01', col_i)
        col_c = [ws.cell(r_, 3).value for r_ in range(5, 25)]
        self.assertIn('DM25-PURESTORAGE', col_c)
        # 사내 입고의 셋업 자료 읽기로 다시 읽힘
        from intake.setup_read import read_setup_xlsx
        got = read_setup_xlsx(r.content)
        hosts = [x['hostname'] for x in got['devices']]
        self.assertIn('T1-DM25-SVR-01', hosts)

    def test_list_and_delete(self):
        d = self.make()
        lst = self.j('get', '/api/setup-docs/')
        self.assertEqual(lst['docs'][0]['units'], 7)
        self.assertTrue(lst['docs'][0]['pjt_missing'])
        self.assertIn('DM', lst['products'])
        src = self.j('get', '/api/setup-docs/sources/')
        self.assertEqual(src['cases'][0]['template'], 'DM')
        self.j('delete', f"/api/setup-docs/{d['id']}/")
        self.assertFalse(SetupDoc.objects.exists())
        self.assertFalse(SetupUnit.objects.exists())

    def test_set_pjt_later(self):
        d = self.make()
        d = self.j('post', f"/api/setup-docs/{d['id']}/hand-over/")['doc']
        d = self.j('put', f"/api/setup-docs/{d['id']}/", {'pjt_code': PJT})['doc']   # 넘긴 뒤에도 코드 넣기
        self.assertFalse(d['pjt_missing'])
        self.assertEqual(HostnameChange.objects.count(), 0)

    def test_guess_product(self):
        self.assertEqual(sv.guess_product('MiDEWS IPS'), 'MiDEWS')
        self.assertEqual(sv.guess_product('ADMS27'), '')
        self.assertEqual(sv.guess_product('', 'IRIS 15L 교체'), 'IRIS')
