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
        User.objects.create_user('boss', password='pw', is_staff=True)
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
        self.assertEqual(d['next_step'], 'intake')   # 심의 기반도 사내 입고로 (12/16 수정, 발주 거치지 않음)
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
        r = self.j('delete', f"/api/setup-docs/{d['id']}/", code=403)   # 확인 없이 바로 지워지지 않음
        self.assertTrue(r['admin_required'])
        self.assertTrue(SetupDoc.objects.exists())
        self.j('delete', f"/api/setup-docs/{d['id']}/", {'admin_username': 'jaegyu', 'admin_password': 'pw'}, 403)   # 관리자 아님
        self.j('delete', f"/api/setup-docs/{d['id']}/", {'admin_username': 'boss', 'admin_password': 'pw'})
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

    ADMIN = {'admin_username': 'boss', 'admin_password': 'pw'}

    def test_units_add_delete_need_admin_but_vm_free(self):
        """장비 줄 더하기·지우기 = 추가 구매 → 관리자 확인. VM(Guest) 줄은 자유 (12/16 수정 요청)"""
        d = self.make()
        n = len(d['unit_rows'])
        self.j('post', f"/api/setup-docs/{d['id']}/units/", {'kind': 'server'}, 403)
        self.j('delete', f"/api/setup-docs/units/{d['unit_rows'][0]['id']}/", None, 403)
        self.assertEqual(SetupUnit.objects.count(), n)
        d = self.j('post', f"/api/setup-docs/{d['id']}/units/", {'kind': 'server', **self.ADMIN})['doc']
        self.assertEqual(len(d['unit_rows']), n + 1)
        d = self.j('delete', f"/api/setup-docs/units/{d['unit_rows'][0]['id']}/", self.ADMIN)['doc']
        self.assertEqual(len(d['unit_rows']), n)
        svr = next(u for u in d['unit_rows'] if u['hostname'] == 'T1-DM25-SVR-02')
        d = self.j('put', f"/api/setup-docs/units/{svr['id']}/", {'guests': svr['guests'] + [{'hostname': 'NEW-VM'}]})['doc']
        self.assertIn('NEW-VM', [g['hostname'] for u in d['unit_rows'] for g in u['guests']])


class SetupDocReviewValuesTest(TestCase):
    """심의 값이 셋업 문서로 넘어오는지 (12/16 수정 요청: VM OS·메모리·스토리지 용량이 비어 있던 것)"""

    def setUp(self):
        User.objects.create_user('u', password='pw')
        self.c = Client()
        self.c.login(username='u', password='pw')
        CpuSpec.objects.create(name='Xeon Gold 6430', clock='2.1', cores='16')
        self.case = ReviewCase.objects.create(title='test', product='DM', line='ALL', status='DONE')
        # 실제 화면 값처럼 글로 된 메모리('64GB'), VM 수는 SW 수량 산정 칸(Windows 2 · Linux 2), 리소스 산정은 안 채움
        self.vm = SpecItem.objects.create(case=self.case, block='server', order=1, name='abc-A/S', qty=2, maker='Dell', model='R760',
                                          data=dict(cpu='Xeon Gold 6430', cpu_qty='2', mem='DDR5 64', mem_qty='8', os='vSphere 8.0',
                                                    vm_win='2', vm_linux='2'))
        SpecItem.objects.create(case=self.case, block='server', order=2, name='gpu', qty=1, maker='Dell', model='R760',
                                data=dict(cpu='Xeon Gold 6430', cpu_qty='1', mem='DDR5 32', mem_qty='4', os='Ubuntu 22.04'))
        SpecItem.objects.create(case=self.case, block='storage', order=3, name='aaaaa', qty=1, maker='PURESTORAGE', model='X20',
                                data={'disks': [{'type': 'SSD', 'size': '3.84', 'unit': 'TB', 'count': '12', 'usable_in': '30.2'},
                                                {'type': 'SSD', 'size': '1.92', 'unit': 'TB', 'count': '8', 'usable_in': '10.2'}]})

    def make(self):
        r = self.c.post('/api/setup-docs/', {'source': 'review', 'case': self.case.id}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content.decode())
        return r.json()['doc']

    def test_vm_os_mem_and_storage_usable(self):
        d = self.make()
        a, s, gpu, sto = d['unit_rows']
        self.assertEqual((a['core'], a['mem'], a['os']), ('32', '512', 'vSphere 8.0'))   # 메모리 DDR5 64 × 8
        self.assertEqual(gpu['mem'], '128')                                              # 'DDR5 32' × 4 (예전엔 앞 숫자만 읽어 빈 칸)
        self.assertEqual([g['os'] for g in a['guests']], ['Windows Server', 'Windows Server', 'RHEL', 'RHEL'])
        self.assertEqual(s['guests'], [])                                                 # 번호 없는 VM은 첫 대(A)에
        self.assertEqual(a['guests'][0]['review']['os'], 'Windows Server')
        self.assertEqual((sto['usable'], sto['used_by']), ('40.4TB', 'DM'))
        self.assertEqual(sto['review']['usable'], '40.4TB')
        self.assertEqual(d['next_step'], 'intake')
        self.assertEqual(d['storage_colors'], {'AAAAA': 0})

    def test_resource_vm_rows_keep_names_and_get_os(self):
        ReviewDiagram.objects.create(case=self.case, kind='res', data={'rows': {str(self.vm.id): {'guests': [
            {'E': 'abc-WEB', 'S': 8, 'AA': 16}, {'E': 'abc-APP', 'S': 8, 'AA': 32}, {'E': 'abc-DB1', 'S': 16, 'AA': 64},
            {'E': 'abc-DB2', 'S': 16, 'AA': 64}]}}})
        a = self.make()['unit_rows'][0]
        self.assertEqual([(g['hostname'], g['core'], g['mem'], g['os']) for g in a['guests']],
                         [('abc-WEB', '8', '16', 'Windows Server'), ('abc-APP', '8', '32', 'Windows Server'),
                          ('abc-DB1', '16', '64', 'RHEL'), ('abc-DB2', '16', '64', 'RHEL')])

    def test_excel_print_layout_and_storage_color(self):
        d = self.make()
        a = d['unit_rows'][0]
        self.c.put(f"/api/setup-docs/units/{a['id']}/", {'storage_group': 'aaaaa', 'local_volume': '/ : 50GB\n/home : 나머지\n/data : 1TB',
                                                        'storage_volume': '/appdata : 18TB'}, content_type='application/json')
        r = self.c.get(f"/api/setup-docs/{d['id']}/excel/")
        ws = load_workbook(io.BytesIO(r.content)).active
        self.assertEqual(ws.page_setup.orientation, 'landscape')
        self.assertEqual(ws.print_title_rows, '$2:$4')
        self.assertEqual((ws['M5'].value, ws['N5'].value), ('/ : 50GB', '/home : 나머지\n/data : 1TB'))
        self.assertEqual(ws['O5'].fill.fgColor.rgb[-6:], sv.STORAGE_COLORS[0])
        sto_row = next(r_ for r_ in range(5, 30) if ws.cell(r_, 3).value == 'aaaaa')
        self.assertEqual(ws.cell(sto_row, 3).fill.fgColor.rgb[-6:], sv.STORAGE_COLORS[0])


class SetupGuestMoveTest(SetupDocReviewValuesTest):
    def test_move_vm_to_other_host(self):
        """VM 4개가 첫 대(abc-A)에 붙음 → 호스트 칸에서 abc-S로 옮김 (관리자 확인 없음)"""
        d = self.make()
        a, s = d['unit_rows'][0], d['unit_rows'][1]
        g = a['guests'][2]
        r = self.c.post(f"/api/setup-docs/guests/{g['id']}/move/", {'unit': s['id']}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content.decode())
        rows = r.json()['doc']['unit_rows']
        self.assertEqual(len(rows[0]['guests']), 3)
        self.assertEqual([(x['id'], x['os']) for x in rows[1]['guests']], [(g['id'], 'RHEL')])
        sto = rows[3]
        r = self.c.post(f"/api/setup-docs/guests/{g['id']}/move/", {'unit': sto['id']}, content_type='application/json')
        self.assertEqual(r.status_code, 400)   # 스토리지로는 못 옮김


class SetupVmSourceTest(TestCase):
    """VM 호스트인데 리소스 산정 VM 줄이 없을 때 (12/16: 'DM Server' 문서에서 VM이 미리 안 만들어짐)"""

    def setUp(self):
        User.objects.create_user('u', password='pw')
        self.c = Client()
        self.c.login(username='u', password='pw')
        CpuSpec.objects.create(name='Xeon Gold 6430', clock='2.1', cores='16')
        self.case = ReviewCase.objects.create(title='DM Server', product='DM', line='S1L', status='DONE')
        vm = dict(cpu='Xeon Gold 6430', cpu_qty='2', mem='DDR5 32', mem_qty='4', os='vSphere 8.0')
        self.items = [SpecItem.objects.create(case=self.case, block='server', order=i, name=f'T1-DM25-SVR-0{i}', qty=1,
                                              maker='Dell', model='R760', data=dict(vm)) for i in (1, 2, 3)]

    def post(self, url, data=None):
        r = self.c.post(url, data or {}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content.decode())
        return r.json()

    def make(self):
        return self.post('/api/setup-docs/', {'source': 'review', 'case': self.case.id})['doc']

    def test_vms_from_sw_architecture(self):
        from reviews import swarch
        from reviews.services import case_items
        box = swarch.layout(case_items(self.case))['boxes'][0]
        self.assertEqual(len(box['members']), 3)   # SVR-01~03 한 박스
        ReviewDiagram.objects.create(case=self.case, kind='sw', data={'boxes': {box['key']: {'vms': [
            {'name': 'T1-DM25-IFR-01'}, {'name': 'T1-DM25-IFR-02'}, {'name': 'T1-DM25-IFR-03'}, {'name': 'T1-DM25-MGR'}]}}})
        rows = self.make()['unit_rows']
        self.assertEqual([[g['hostname'] for g in u['guests']] for u in rows],
                         [['T1-DM25-IFR-01', 'T1-DM25-MGR'], ['T1-DM25-IFR-02'], ['T1-DM25-IFR-03']])
        self.assertTrue(rows[0]['vm_host'])

    def test_blank_vms_from_counts_and_hint(self):
        for it in self.items:
            it.data = dict(it.data, vm_win='1', vm_linux='2')
            it.save()
        rows = self.make()['unit_rows']
        self.assertEqual([g['os'] for g in rows[1]['guests']], ['Windows Server', 'RHEL', 'RHEL'])

    def test_refill_after_review_filled(self):
        d = self.make()
        self.assertEqual([len(u['guests']) for u in d['unit_rows']], [0, 0, 0])   # 심의에 VM 정보 없음
        self.assertTrue(all(u['vm_host'] for u in d['unit_rows']))
        ReviewDiagram.objects.create(case=self.case, kind='res', data={'rows': {
            str(self.items[0].id): {'guests': [{'E': 'WEB', 'S': 8, 'AA': 16}]},
            str(self.items[2].id): {'guests': [{'E': 'DB', 'S': 16, 'AA': 64}]}}})
        keep = d['unit_rows'][2]
        self.c.put(f"/api/setup-docs/units/{keep['id']}/", {'guests': [{'hostname': '손으로 넣은 VM'}]}, content_type='application/json')
        r = self.post(f"/api/setup-docs/{d['id']}/refill-vms/")
        self.assertEqual(r['added'], 1)
        self.assertEqual([[g['hostname'] for g in u['guests']] for u in r['doc']['unit_rows']],
                         [['WEB'], [], ['손으로 넣은 VM']])   # VM 줄이 있는 서버는 그대로
        self.assertEqual(r['doc']['unit_rows'][0]['guests'][0]['core'], '8')


class SetupDocRackTest(TestCase):
    """셋업 문서 랙 실장도 (2026-12-21): 심의 '[별첨] Rack 실장도' 배치 + 셋업 hostname·S/N, 요약표 없음"""
    setUp, j, make = SetupDocTest.setUp, SetupDocTest.j, SetupDocTest.make

    def test_rack_view_uses_review_layout_and_setup_names(self):
        from reviews import rack as rk
        from reviews.services import diagram_data
        d = self.make()
        db_a = d['unit_rows'][0]
        # 심의 랙 편집에서 DB-A를 U30으로 옮겨 둔 값이 셋업 문서에도 그대로
        ReviewDiagram.objects.create(case=self.case, kind='rack', data={'units': {f'{self.db.id}#0': {'u': 30, 'rack': 1}}})
        # 셋업에서 hostname을 바꾸면 랙 그림 이름도 바뀜 (심의 이름은 review_host로)
        self.j('put', f"/api/setup-docs/units/{db_a['id']}/", {'hostname': 'T1-DM25-DBA', 'reason': '고객 요청'})
        rack = self.j('get', f"/api/setup-docs/{d['id']}/rack/")['rack']
        self.assertTrue(rack['available'], rack['reason'])
        self.assertEqual(len(rack['racks']), 1)
        rows = {r['review_host']: r for r in rack['rows']}
        a = rows['T1-DM25-DB-A']
        self.assertEqual((a['host'], a['u'], a['rack'], a['unit'], a['mine']), ('T1-DM25-DBA', 30, 1, db_a['id'], True))
        self.assertEqual(a['position'], 'U30~U31')   # R760 = 2U
        # 기존 장비(OLD-DB)는 같은 랙에 있지만 이 문서 장비가 아님
        self.assertFalse(rows['OLD-DB']['mine'])
        self.assertTrue(rows['OLD-DB']['existing'])
        # 배치는 심의 랙 계산과 같음 (U 위치·크기)
        lay = rk.layout(sv._review_items(self.case), diagram_data(self.case, 'rack'))
        self.assertEqual(sorted((x['key'], x['u'], x['size']) for x in lay['devices'] if x['u'] is not None),
                         sorted((x['key'], x['u'], x['size']) for x in rack['rows']))
        # 요약표·전기·LAN 값은 넘기지 않음 (장착 위치만)
        self.assertNotIn('summary', rack)
        # 실장 표 값 (심의 PPT와 같은 계산) + 벤더 (Dell R760)
        self.assertEqual((a['w'], a['priv'], a['vendor'], a['vendor_label']), (660, 2, 'dell', 'DELL'))
        self.assertEqual(rack['racks'][0]['total']['w'], sum(x['w'] for x in rack['rows']))
        # 모든 장비 줄이 랙에 있음
        self.assertEqual(rack['unplaced'], [])

    def test_rack_shows_sn_and_unplaced(self):
        d = self.make()
        self.j('post', f"/api/setup-docs/{d['id']}/hand-over/")
        self.j('post', f"/api/setup-docs/units/{d['unit_rows'][2]['id']}/sn/", {'serial_number': 'SN-RACK-1'})
        rack = self.j('get', f"/api/setup-docs/{d['id']}/rack/")['rack']
        svr = next(r for r in rack['rows'] if r['host'] == 'T1-DM25-SVR-01')
        self.assertEqual(svr['sn'], 'SN-RACK-1')
        SetupUnit.objects.create(doc_id=d['id'], kind='server', hostname='EXTRA-01', order=99)   # 심의에 없는 줄
        rack = self.j('get', f"/api/setup-docs/{d['id']}/rack/")['rack']
        self.assertEqual([x['host'] for x in rack['unplaced']], ['EXTRA-01'])

    def test_excel_has_rack_sheet_without_summary(self):
        d = self.make()
        r = self.c.get(f"/api/setup-docs/{d['id']}/excel/")
        wb = load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames[1], 'Rack 실장도')
        ws = wb['Rack 실장도']
        texts = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
        self.assertTrue(any(t.startswith('Rack 1') for t in texts))
        self.assertTrue(any('T1-DM25-DB-A' in t for t in texts))
        self.assertTrue(any('(기존)' in t for t in texts))
        self.assertIn('OLD-DB', texts)
        for word in ('PDU', 'Rack Size', '총 합계', '서버수', 'Public LAN'):   # 오른쪽 요약표·SPEC 표 없음
            self.assertFalse(any(word in t for t in texts), word)
        # 실장 표 머리글과 합계 줄은 있음 (심의 PPT 실장도와 같은 칸)
        self.assertEqual([ws.cell(5, c).value for c in range(2, 11)],
                         ['No', None, 'Product', 'HOST', '전기', 'LAN', 'P.IP', 'V.IP', 'Private'])
        self.assertIn('합계', texts)
        # U 번호 42 → 1
        self.assertEqual(ws.cell(6, 2).value, 42)
        self.assertEqual(ws.cell(47, 2).value, 1)
        # 벤더 모양: Dell R760 → 'DELL' 글자 + Dell 색 귀(왼쪽 굵은 선)
        dell = next(row for row in range(6, 48) if 'DELL' in str(ws.cell(row, 3).value or ''))
        self.assertEqual(ws.cell(dell, 3).border.left.color.rgb[-6:], '0076CE')
        # 사내 입고의 셋업 자료 읽기는 첫 시트만 읽으므로 그대로
        from intake.setup_read import read_setup_xlsx
        got = read_setup_xlsx(r.content)
        self.assertEqual(got['sheet'], wb.sheetnames[0])
        self.assertIn('T1-DM25-DB-A', [x.get('hostname') for x in got['devices']])

    def test_no_review_doc_has_reason(self):
        d = self.j('post', '/api/setup-docs/', {'source': 'none', 'title': '기타 사이트', 'counts': {'server': 1}})['doc']
        rack = self.j('get', f"/api/setup-docs/{d['id']}/rack/")['rack']
        self.assertFalse(rack['available'])
        from reviews.engine.make_ppt import vendor_of
        self.assertEqual([vendor_of(m, mo) for m, mo in (('HPE', 'DL360 Gen11'), ('', 'DL380 Gen11'), ('', 'FlashArray//X20'),
                          ('Pure', 'X20'), ('', 'DCS-7050SX3'), ('', 'Unity XT 380'), ('', 'SN3600B'), ('Dell', 'R360'), ('', '???'))],
                         ['hpe', 'hpe', 'pure', 'pure', 'arista', 'dell', 'brocade', 'dell', ''])
        self.assertIn('심의 없는', rack['reason'])
        r = self.c.get(f"/api/setup-docs/{d['id']}/excel/")
        self.assertIn('Rack 실장도', load_workbook(io.BytesIO(r.content)).sheetnames)


class SetupDocRackFaceTest(TestCase):
    """랙 장비 앞면 그림 (2026-12-21): 심의 PPT·셋업 문서도 유지보수 랙 실장도와 같은 스텐실 그림을 먼저 쓰고, 없으면 벤더 도형"""
    setUp0, j, make = SetupDocTest.setUp, SetupDocTest.j, SetupDocTest.make

    def setUp(self):
        import json
        import tempfile
        from pathlib import Path
        from django.test import override_settings
        from PIL import Image
        from assets import rack_faces
        self.setUp0()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        o = override_settings(DATA_DIR=Path(tmp.name))
        o.enable()
        self.addCleanup(o.disable)
        rack_faces._cache.update(mtime=None, faces=[])
        self.addCleanup(rack_faces._cache.update, mtime=None, faces=[])
        root = rack_faces.root()
        (root / 'Dell').mkdir(parents=True)
        Image.new('RGB', (480, 88), (40, 60, 90)).save(root / 'Dell' / 'r760.webp', 'WEBP')
        (root / 'index.json').write_text(json.dumps([
            {'vendor': 'Dell', 'name': 'R760 8D 2.5 Front', 'kind': 'front', 'u': 2, 'ratio': 5.5, 'file': 'Dell/r760.webp',
             'group': 'server', 'family': ''}]), encoding='utf-8')

    def test_setup_rack_uses_stencil_then_vendor_shape(self):
        d = self.make()
        rack = self.j('get', f"/api/setup-docs/{d['id']}/rack/")['rack']
        rows = {r['review_host']: r for r in rack['rows']}
        self.assertEqual(rows['T1-DM25-DB-A']['face']['file'], 'Dell/r760.webp')   # Dell R760 → 스텐실
        self.assertIsNone(rows['DM25-PURESTORAGE']['face'])                         # 그림 없음 → 벤더 도형
        r = self.c.get(f"/api/setup-docs/{d['id']}/excel/")
        ws = load_workbook(io.BytesIO(r.content))['Rack 실장도']
        self.assertEqual(len(ws._images), 4)   # R760 4대(DB-A/S, SVR-01·02)에 그림
        texts = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
        self.assertFalse(any('R760' in t for t in texts))   # 그림을 얹은 칸은 글 없음 (HOST 칸에 이름)

    def test_ppt_rack_uses_stencil(self):
        from openpyxl import Workbook
        from pptx import Presentation
        from reviews import rack
        from reviews.engine import make_ppt
        from reviews.services import diagram_data
        lay = rack.layout(sv._review_items(self.case), diagram_data(self.case, 'rack'))
        wb = Workbook()
        rack.write_sheet(wb.create_sheet(rack.SHEET), lay)
        prs, log = Presentation(), []
        make_ppt.fill_rack(prs, wb, log, 'DM25')
        grp = next(sh for sh in prs.slides[0].shapes if sh.shape_type == 6)
        pics = [sh for sh in grp.shapes if sh.shape_type == 13]
        self.assertEqual(len(pics), 4)   # R760 4대만 (기존 OLD-DB는 모델이 없어 도형)
        self.assertIn('스텐실 그림 4대', log[0])
        self.assertRegex(log[0], r'^\[완료\] 랙 실장도: 랙 1 .*슬라이드 1')   # 바탕 PPT 합치기가 읽는 문구 그대로
