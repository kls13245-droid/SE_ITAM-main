import datetime as dt
import io

from django.contrib.auth.models import User
from django.test import Client, TestCase
from openpyxl import Workbook, load_workbook

from assets.services import ValidationError
from intake.models import IntakeRack, IntakeServer

from . import services as sv
from .models import CorpAsset, CorpEvent, CorpLocation, CorpPM, CorpRack

D = dt.date


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('js', password='pw', first_name='정식', last_name='박')
        User.objects.create_user('boss', password='pw', is_staff=True)
        L = CorpLocation.objects.create
        self.wh = L(name='본사 창고', kind='WAREHOUSE')
        self.wh2 = L(name='2층 창고', kind='WAREHOUSE')
        self.office = L(name='본사 3층', kind='OFFICE')
        self.room = L(name='사내 전산실', kind='ROOM')
        self.idc = L(name='KT IDC', kind='IDC')
        self.rack = CorpRack.objects.create(location=self.room, name='R01', total_u=10)

    def make(self, **kw):
        data = dict(kind='desktop', serial_number='SN-001', team='전산팀', manager_main='박정식',
                    location=self.wh.id, purchased_on='2026-12-01', date='2026-12-01')
        data.update(kw)
        return sv.create_asset(data, self.user)

    def ev(self, a, **kw):
        kw.setdefault('date', '2026-12-21')
        return sv.add_event(a, kw, self.user)


class AssetRuleTest(Base):
    def test_create_stock_with_event(self):
        a = self.make()
        self.assertEqual(a.status, 'STOCK')
        self.assertEqual(a.location, self.wh)
        self.assertEqual(list(a.events.values_list('kind', flat=True)), ['IN_PURCHASE'])

    def test_mgmt_no_sequence(self):
        a = self.make()
        b = self.make(serial_number='SN-002')
        c = self.make(serial_number='SN-003', kind='server')
        self.assertEqual(a.mgmt_no, 'MR-PC-2612-0001')
        self.assertEqual(b.mgmt_no, 'MR-PC-2612-0002')
        self.assertEqual(c.mgmt_no, 'MR-SV-2612-0001')

    def test_mgmt_no_skips_manual_and_blocks_duplicate(self):
        self.make(mgmt_no='MR-PC-2612-0001')
        b = self.make(serial_number='SN-002')
        self.assertEqual(b.mgmt_no, 'MR-PC-2612-0002')
        with self.assertRaises(ValidationError):
            self.make(serial_number='SN-003', mgmt_no='MR-PC-2612-0002')

    def test_sn_required_and_strip_duplicate(self):
        with self.assertRaises(ValidationError):
            self.make(serial_number='  ')
        self.make(serial_number='ABC1')
        with self.assertRaises(ValidationError):
            self.make(serial_number=' abc1 ')

    def test_team_and_main_manager_required(self):
        with self.assertRaises(ValidationError):
            self.make(team='')
        with self.assertRaises(ValidationError):
            self.make(manager_main='')
        a = self.make(manager_sub='')
        self.assertEqual(a.manager_sub, '')

    def test_stock_must_be_in_warehouse(self):
        with self.assertRaises(ValidationError):
            self.make(location=self.office.id)

    def test_assign_and_return(self):
        a = self.make()
        self.ev(a, kind='OUT_ASSIGN', location=self.office.id, user_name='홍길동', dept='영업팀')
        a.refresh_from_db()
        self.assertEqual((a.status, a.location, a.user_name, a.dept), ('ASSIGNED', self.office, '홍길동', '영업팀'))
        with self.assertRaises(ValidationError):        # 지급 중 → 바로 고객사 공급 불가
            self.ev(a, kind='OUT_SUPPLY', party='SEC')
        self.ev(a, kind='IN_RETURN', location=self.wh2.id)
        a.refresh_from_db()
        self.assertEqual((a.status, a.location, a.user_name), ('STOCK', self.wh2, ''))

    def test_assign_needs_office(self):
        a = self.make()
        with self.assertRaises(ValidationError):
            self.ev(a, kind='OUT_ASSIGN', location=self.wh.id, user_name='홍길동')
        with self.assertRaises(ValidationError):
            self.ev(a, kind='OUT_ASSIGN', location=self.office.id, user_name='')

    def test_stock_cannot_return(self):
        a = self.make()
        with self.assertRaises(ValidationError):
            self.ev(a, kind='IN_RETURN', location=self.wh.id)

    def test_server_rack_and_overlap(self):
        a = self.make(kind='server')
        self.ev(a, kind='OUT_SERVER', location=self.room.id, rack=self.rack.id, start_u=1, size_u=2, purpose='AD')
        a.refresh_from_db()
        self.assertEqual((a.status, a.rack, a.start_u, a.size_u), ('INSERVICE', self.rack, 1, 2))
        b = self.make(kind='server', serial_number='SN-002')
        with self.assertRaises(ValidationError):        # U2 겹침
            self.ev(b, kind='OUT_SERVER', location=self.room.id, rack=self.rack.id, start_u=2, size_u=1)
        with self.assertRaises(ValidationError):        # 총 U 초과
            self.ev(b, kind='OUT_SERVER', location=self.room.id, rack=self.rack.id, start_u=10, size_u=2)
        with self.assertRaises(ValidationError):        # 다른 위치의 랙
            self.ev(b, kind='OUT_SERVER', location=self.idc.id, rack=self.rack.id, start_u=5)
        self.ev(b, kind='OUT_SERVER', location=self.idc.id)   # 랙 없이 위치만
        b.refresh_from_db()
        self.assertEqual((b.status, b.rack), ('INSERVICE', None))

    def test_return_clears_rack(self):
        a = self.make(kind='server')
        self.ev(a, kind='OUT_SERVER', location=self.room.id, rack=self.rack.id, start_u=3)
        self.ev(a, kind='IN_RETURN', location=self.wh.id)
        a.refresh_from_db()
        self.assertEqual((a.rack, a.start_u, a.purpose), (None, None, ''))

    def test_move_in_service(self):
        a = self.make(kind='server')
        self.ev(a, kind='OUT_SERVER', location=self.room.id, rack=self.rack.id, start_u=3)
        self.ev(a, kind='MOVE', location=self.room.id, rack=self.rack.id, start_u=5)
        a.refresh_from_db()
        self.assertEqual(a.start_u, 5)      # 제 자리와 겹친다고 막지 않음
        with self.assertRaises(ValidationError):
            self.ev(a, kind='MOVE', location=self.office.id)

    def test_supply_and_dispose_end(self):
        a = self.make()
        self.ev(a, kind='OUT_SUPPLY', party='SEC 화성')
        a.refresh_from_db()
        self.assertEqual((a.status, a.location), ('SUPPLIED', None))
        with self.assertRaises(ValidationError):
            self.ev(a, kind='OUT_ASSIGN', location=self.office.id, user_name='x')
        b = self.make(serial_number='SN-2')
        self.ev(b, kind='OUT_DISPOSE')
        b.refresh_from_db()
        self.assertEqual(b.status, 'DISPOSED')

    def test_update_with_stale_object_keeps_status(self):
        a = self.make()
        stale = CorpAsset.objects.get(id=a.id)
        self.ev(a, kind='OUT_ASSIGN', location=self.office.id, user_name='홍')
        sv.update_asset(stale, {'memory': '64GB'}, self.user)
        a.refresh_from_db()
        self.assertEqual((a.status, a.location, a.user_name, a.memory), ('ASSIGNED', self.office, '홍', '64GB'))

    def test_update_does_not_touch_status(self):
        a = self.make()
        sv.update_asset(a, {'status': 'DISPOSED', 'team': '인프라팀', 'manager_sub': '강민수', 'memory': '32GB'}, self.user)
        a.refresh_from_db()
        self.assertEqual((a.status, a.team, a.manager_sub, a.memory), ('STOCK', '인프라팀', '강민수', '32GB'))
        with self.assertRaises(ValidationError):
            sv.update_asset(a, {'manager_main': ''}, self.user)

    def test_location_and_rack_delete_protected(self):
        a = self.make(kind='server')
        with self.assertRaises(ValidationError):
            sv.delete_location(self.wh)
        self.ev(a, kind='OUT_SERVER', location=self.room.id, rack=self.rack.id, start_u=1)
        with self.assertRaises(ValidationError):
            sv.delete_rack(self.rack)
        sv.delete_location(self.office)
        self.assertFalse(CorpLocation.objects.filter(id=self.office.id).exists())

    def test_rack_only_in_room_or_idc(self):
        with self.assertRaises(ValidationError):
            sv.save_rack(None, {'location': self.office.id, 'name': 'X'})
        r = sv.save_rack(None, {'location': self.idc.id, 'name': 'IDC-01', 'total_u': 42})
        self.assertEqual(r.total_u, 42)


class PMTest(Base):
    def test_next_pm_and_state(self):
        a = self.make(pm_cycle_months=6)
        self.assertIsNone(sv.next_pm_date(a))           # 재고는 PM 대상 아님
        self.ev(a, kind='OUT_ASSIGN', location=self.office.id, user_name='홍길동', date='2026-06-10')
        a.refresh_from_db()
        self.assertEqual(sv.next_pm_date(a), D(2026, 12, 10))
        self.assertEqual(sv.pm_state(a, D(2026, 11, 1)), 'ok')
        self.assertEqual(sv.pm_state(a, D(2026, 11, 20)), 'due')
        self.assertEqual(sv.pm_state(a, D(2026, 12, 21)), 'over')
        sv.add_pm(a, {'date': '2026-12-15', 'items': ['백신', 'OS 패치'], 'result': 'ok', 'worker': '박정식'})
        self.assertEqual(sv.next_pm_date(a), D(2027, 6, 15))
        self.assertEqual(sv.pm_state(a, D(2026, 12, 21)), 'ok')

    def test_month_end(self):
        a = self.make(pm_cycle_months=1)
        self.ev(a, kind='OUT_ASSIGN', location=self.office.id, user_name='홍', date='2026-01-31')
        a.refresh_from_db()
        self.assertEqual(sv.next_pm_date(a), D(2026, 2, 28))

    def test_no_cycle(self):
        a = self.make()
        self.ev(a, kind='OUT_ASSIGN', location=self.office.id, user_name='홍')
        a.refresh_from_db()
        self.assertIsNone(sv.pm_state(a, D(2026, 12, 21)))


class FromIntakeTest(Base):
    def setUp(self):
        super().setUp()
        self.irack = IntakeRack.objects.create(name='셋업 R1', pjt_code='H26-SECS5L-DMS25-01')
        self.isrv = IntakeServer.objects.create(rack=self.irack, start_u=5, size_u=2, hostname='T1-DB-A',
                                                maker='Dell', model_name='R760', serial_number='DL123')

    def test_to_stock(self):
        a = sv.from_intake(self.isrv, {'location': self.wh.id, 'team': '전산팀', 'manager_main': '박정식'}, self.user)
        self.assertEqual((a.kind, a.serial_number, a.hostname, a.model_name, a.source, a.status),
                         ('server', 'DL123', 'T1-DB-A', 'R760', 'undelivered', 'STOCK'))
        self.assertTrue(a.mgmt_no.startswith('MR-SV-'))
        e = a.events.get()
        self.assertEqual(e.kind, 'IN_UNDELIVERED')
        self.assertIn('H26-SECS5L-DMS25-01', e.note)
        self.isrv.refresh_from_db()
        self.assertIsNone(self.isrv.rack)
        self.assertEqual(self.isrv.origin_rack, self.irack)
        self.assertIn('사내 전산', self.isrv.transferred_where)
        with self.assertRaises(ValidationError):
            sv.from_intake(self.isrv, {'location': self.wh.id, 'team': '전산팀', 'manager_main': '박정식'}, self.user)

    def test_needs_sn(self):
        self.isrv.serial_number = None
        self.isrv.save()
        with self.assertRaises(ValidationError):
            sv.from_intake(self.isrv, {'location': self.wh.id, 'team': '전산팀', 'manager_main': '박정식'}, self.user)
        self.isrv.refresh_from_db()
        self.assertEqual(self.isrv.rack, self.irack)     # 실패하면 그대로


class ApiTest(Base):
    def setUp(self):
        super().setUp()
        self.c = Client()

    def test_login_required(self):
        self.assertEqual(self.c.get('/api/corpit/').status_code, 401)

    def test_flow(self):
        self.c.login(username='js', password='pw')
        r = self.c.post('/api/corpit/assets/', {'kind': 'notebook', 'serial_number': 'NB1', 'team': '전산팀',
                                                'manager_main': '박정식', 'location': self.wh.id, 'date': '2026-12-01'},
                   content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        aid = r.json()['asset']['id']
        r = self.c.post(f'/api/corpit/assets/{aid}/events/', {'kind': 'OUT_ASSIGN', 'location': self.office.id,
                        'user_name': '홍길동', 'date': '2026-12-21'}, content_type='application/json')
        self.assertEqual(r.json()['asset']['status'], 'ASSIGNED')
        r = self.c.get('/api/corpit/assets/?status=ASSIGNED&q=홍길동')
        self.assertEqual(len(r.json()['assets']), 1)
        r = self.c.get('/api/corpit/')
        d = r.json()
        self.assertEqual(d['counts']['ASSIGNED'], 1)
        self.assertIn('전산팀', d['teams'])
        self.assertTrue(any(p == '박정식' for p in d['people']))
        r = self.c.post(f'/api/corpit/assets/{aid}/events/', {'kind': 'OUT_SUPPLY'}, content_type='application/json')
        self.assertEqual(r.status_code, 400)
        r = self.c.get(f'/api/corpit/assets/{aid}/')
        self.assertEqual([e['kind'] for e in r.json()['asset']['events']], ['OUT_ASSIGN', 'IN_PURCHASE'])

    def test_delete_needs_admin_and_single_event(self):
        self.c.login(username='js', password='pw')
        a = self.make()
        url = f'/api/corpit/assets/{a.id}/'
        self.assertEqual(self.c.delete(url, {}, content_type='application/json').status_code, 403)
        r = self.c.delete(url, {'admin_username': 'boss', 'admin_password': 'pw'}, content_type='application/json')
        self.assertEqual(r.status_code, 200)
        b = self.make(serial_number='SN-9')
        self.ev(b, kind='OUT_DISPOSE')
        r = self.c.delete(f'/api/corpit/assets/{b.id}/', {'admin_username': 'boss', 'admin_password': 'pw'},
                          content_type='application/json')
        self.assertEqual(r.status_code, 400)

    def test_import_partial(self):
        self.c.login(username='js', password='pw')
        r = self.c.get('/api/corpit/import/template/')
        ws = load_workbook(io.BytesIO(r.content)).active
        headers = [c.value for c in ws[1]]
        self.assertEqual(headers[:3], ['구분', '관리코드', 'S/N'])
        wb = Workbook()
        ws = wb.active
        ws.append(headers)
        row = {h: '' for h in headers}
        good = dict(row, **{'구분': '노트북', 'S/N': 'X1', '운영 팀': '전산팀', '관리 담당(정)': '박정식', '창고': '본사 창고',
                            '구매일': dt.datetime(2026, 12, 2)})
        bad = dict(good, **{'S/N': 'X2', '창고': '없는 창고'})
        dup = dict(good)
        for d in (good, bad, dup):
            ws.append([d[h] for h in headers])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        buf.name = 'in.xlsx'
        r = self.c.post('/api/corpit/import/', {'file': buf})
        d = r.json()
        self.assertEqual(d['created'], 1)
        self.assertEqual([e['row'] for e in d['errors']], [3, 4])
        self.assertEqual(CorpAsset.objects.get().purchased_on, D(2026, 12, 2))

    def test_from_intake_api_and_racks(self):
        self.c.login(username='js', password='pw')
        irack = IntakeRack.objects.create(name='셋업 R1')
        isrv = IntakeServer.objects.create(rack=irack, start_u=1, serial_number='Z9', model_name='R650')
        r = self.c.post(f'/api/corpit/from-intake/{isrv.id}/', {'location': self.wh.id, 'team': '전산팀',
                        'manager_main': '박정식'}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        r = self.c.get(f'/api/corpit/racks/?location={self.room.id}')
        self.assertEqual([x['name'] for x in r.json()['racks']], ['R01'])
        a = CorpAsset.objects.get()
        self.ev(a, kind='OUT_SERVER', location=self.room.id, rack=self.rack.id, start_u=4)
        r = self.c.get(f'/api/corpit/racks/?location={self.room.id}')
        self.assertEqual(r.json()['racks'][0]['assets'][0]['start_u'], 4)
        r = self.c.get('/api/corpit/pm/due/')
        self.assertEqual(r.status_code, 200)


class HomeVendorTest(Base):
    """사내 전산 현황 (2026-12-29)"""
    def setUp(self):
        super().setUp()
        self.c = Client()
        self.c.login(username='js', password='pw')

    def test_default_vendor_rows(self):
        from .models import CorpVendor
        self.assertEqual(list(CorpVendor.objects.values_list('category', flat=True)), ['서버', 'NETWORK', 'GW'])

    def test_vendor_crud_and_move(self):
        url = '/api/corpit/vendors/'
        r = self.c.post(url, {'category': '보안', 'company': 'A사', 'sales_name': '김영업', 'sales_phone': '010-1111-2222',
                              'maint_name': '이유지', 'maint_phone': '02-123-4567 (내선 3)'}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        rows = r.json()['vendors']
        self.assertEqual([v['category'] for v in rows], ['서버', 'NETWORK', 'GW', '보안'])
        vid = rows[-1]['id']
        self.assertEqual(rows[-1]['maint_phone'], '02-123-4567 (내선 3)')
        r = self.c.post(f'{url}{vid}/move/', {'dir': 'up'}, content_type='application/json')
        self.assertEqual([v['category'] for v in r.json()['vendors']], ['서버', 'NETWORK', '보안', 'GW'])
        r = self.c.post(f'/api/corpit/vendors/{rows[0]["id"]}/move/', {'dir': 'up'}, content_type='application/json')
        self.assertEqual(r.json()['vendors'][0]['category'], '서버')       # 맨 위는 그대로
        r = self.c.put(f'{url}{vid}/', {'company': 'B사', 'note': '24시간'}, content_type='application/json')
        v = [x for x in r.json()['vendors'] if x['id'] == vid][0]
        self.assertEqual((v['company'], v['note'], v['sales_name']), ('B사', '24시간', '김영업'))
        self.assertEqual(self.c.put(f'{url}{vid}/', {'category': ' '}, content_type='application/json').status_code, 400)
        self.assertEqual(self.c.post(url, {'category': 'network'}, content_type='application/json').status_code, 400)
        r = self.c.delete(f'{url}{vid}/')
        self.assertEqual(len(r.json()['vendors']), 3)

    def test_home_counts(self):
        a = self.make()
        self.ev(a, kind='OUT_ASSIGN', location=self.office.id, user_name='홍', date='2026-01-01')
        sv.update_asset(a, {'pm_cycle_months': 3}, self.user)
        s = self.make(kind='server', serial_number='S1')
        self.ev(s, kind='OUT_SERVER', location=self.room.id, rack=self.rack.id, start_u=1)
        s2 = self.make(kind='server', serial_number='S2')
        self.ev(s2, kind='OUT_SERVER', location=self.room.id)
        self.make(serial_number='X9')
        d = self.c.get('/api/corpit/home/').json()
        self.assertEqual(d['counts']['INSERVICE'], 2)
        self.assertEqual(d['counts']['ASSIGNED'], 1)
        self.assertEqual(d['counts']['STOCK'], 1)
        self.assertEqual(d['pm']['over'], 1)
        room = [x for x in d['places'] if x['id'] == self.room.id][0]
        self.assertEqual((room['servers'], room['racked']), (2, 1))
        office = [x for x in d['places'] if x['id'] == self.office.id][0]
        self.assertEqual(office['pcs'], 1)
        wh = [x for x in d['places'] if x['id'] == self.wh.id][0]
        self.assertEqual(wh['stock'], 1)
        self.assertEqual(len(d['vendors']), 3)
        self.assertEqual(d['alerts'], [])          # 수집 준비 중 — 자리만

    def test_login_required(self):
        c = Client()
        self.assertEqual(c.get('/api/corpit/home/').status_code, 401)
        self.assertEqual(c.get('/api/corpit/vendors/').status_code, 401)
