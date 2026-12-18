"""사내 입고 흐름 (2026-12-18 강민수): 납품 확정 장비 자동 등록 · 사이트 현황/H/W 현황으로 넘기기 · 랙 실제 위치"""
import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from assets.models import Building, Campus, FieldAsset, Rack, ServerAsset
from core.models import PjtCode
from receiving.models import Project, ReceivingUnit

from .models import IntakeRack, IntakeServer

TMP = tempfile.mkdtemp(prefix='intake-flow-test-')
PJT = 'H26-SECS5L-ADC60-01'


@override_settings(INTAKE_FILES_ROOT=TMP)
class FlowTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        User.objects.create_user('ms', password='pw')
        self.c = Client()
        self.c.login(username='ms', password='pw')
        PjtCode.objects.create(monday_item_id='9', code=PJT, sales_year='2026', customer='SEC', line='S5L',
                               product='ADC', version='60', suffix='01')
        self.proj = Project.objects.create(project_code=PJT, name='ADC60')
        self.campus = Campus.objects.create(name='평택', region='국내')
        self.bld = Building.objects.create(campus=self.campus, name='P3 D/C')

    def j(self, method, url, data=None, code=200):
        r = getattr(self.c, method)(url, data or {}, content_type='application/json')
        self.assertEqual(r.status_code, code, r.content.decode())
        return r.json()

    def units(self):
        for i, (b, m, sn) in enumerate([('server', 'PowerEdge R660', 'SV1'), ('server', 'PowerEdge R660', 'SV2'),
                                        ('storage', 'Unity XT 380', 'ST1'), ('nw', 'S5248F switch', 'NW1'), ('nw', 'Avocent KVM', 'KV1')]):
            ReceivingUnit.objects.create(project=self.proj, block=b, model=m, seq=i + 1, serial_number=sn, maker='Dell')

    # ---------- 1) 납품 확정 → 사내 입고 자동 등록 ----------
    def test_rack_with_pjt_registers_waiting_units(self):
        self.units()
        r = self.j('post', '/api/intake/racks/', {'name': 'IN-01', 'pjt_code': PJT})
        self.assertEqual(len(r['registered']['placed']), 5)
        rack = r['rack']
        types = {s['serial_number']: (s['asset_type'], s['start_u']) for s in rack['servers']}
        self.assertEqual(types['NW1'][0], 'switch')
        self.assertEqual(types['KV1'][0], 'kvm')
        self.assertEqual(types['ST1'][0], 'storage')
        self.assertEqual(types['ST1'][1], 1)                      # 스토리지 맨 아래
        self.assertGreater(types['NW1'][1], types['SV1'][1])      # 스위치 맨 위
        self.assertEqual(ReceivingUnit.objects.filter(stage='INHOUSE').count(), 5)
        self.assertEqual(rack['receiving']['here'], 5)
        self.assertTrue(all(s['receiving_unit'] for s in rack['servers']))

    def test_confirm_hook_and_no_room_waits(self):
        rack = IntakeRack.objects.create(name='SMALL', pjt_code=PJT, total_u=3)
        self.units()
        from .flow import register_receiving
        res = register_receiving(PJT)
        self.assertEqual(len(res['placed']) + res['waiting'], 5)
        self.assertGreater(res['waiting'], 0)
        st = self.j('get', f'/api/intake/racks/{rack.id}/')['rack']['receiving']
        self.assertEqual(len(st['waiting']), res['waiting'])
        # 랙 키우고 다시 올리기
        rack.total_u = 42
        rack.save()
        r = self.j('post', f'/api/intake/racks/{rack.id}/receiving/')
        self.assertEqual(r['rack']['receiving']['waiting'], [])
        self.assertEqual(IntakeServer.objects.filter(rack=rack).count(), 5)

    def test_no_rack_keeps_waiting(self):
        self.units()
        from .flow import register_receiving
        self.assertEqual(register_receiving(PJT), {'placed': [], 'waiting': 5, 'no_rack': True, 'warnings': []})

    def test_duplicate_serial_left_blank(self):
        other = IntakeRack.objects.create(name='OTHER')
        IntakeServer.objects.create(rack=other, start_u=1, serial_number='SV1')
        self.units()
        r = self.j('post', '/api/intake/racks/', {'name': 'IN-01', 'pjt_code': PJT})
        self.assertTrue(any('SV1' in w for w in r['warnings']))
        self.assertEqual(len(r['registered']['placed']), 5)

    # ---------- 2) 사이트 현황·H/W 현황으로 넘기기 ----------
    def setup_rack(self):
        self.units()
        rack = self.j('post', '/api/intake/racks/', {'name': 'IN-01', 'pjt_code': PJT})['rack']
        for s in rack['servers']:
            host = {'SV1': 'P3-ADC-AP-01', 'SV2': 'P3-ADC-AP-02', 'ST1': 'P3-ADC-STG-01', 'NW1': '', 'KV1': ''}[s['serial_number']]
            IntakeServer.objects.filter(id=s['id']).update(hostname=host, setup={'bmc': '10.0.0.1', 'ip': '192.168.0.1'} if host.endswith('01') else {})
        return rack

    def test_transfer_new_rack_splits_server_storage(self):
        rack = self.setup_rack()
        ids = [s['id'] for s in rack['servers']]
        body = {'server_ids': ids, 'building_id': self.bld.id, 'status': 'SETUP',
                'target': {'mode': 'new', 'name': 'P3-ADC-R01', 'floor': '3F', 'room': '전산실 A', 'x': 'S12', 'y': 's 5'}}
        plan = self.j('post', f"/api/intake/racks/{rack['id']}/transfer/", {**body, 'dry_run': True})['plan']
        self.assertEqual(plan['counts'], {'server': 2, 'storage': 1, 'rack_only': 2, 'link': 0})
        self.assertFalse(plan['done'])
        self.assertEqual(Rack.objects.count(), 0)                 # 검사만
        r = self.j('post', f"/api/intake/racks/{rack['id']}/transfer/", body)
        self.assertTrue(r['plan']['done'])
        new = Rack.objects.get(name='P3-ADC-R01')
        self.assertEqual((new.building, new.floor, new.room, new.x, new.y), (self.bld, '3F', '전산실 A', 's12', 's5'))
        self.assertEqual(new.servers.count(), 5)
        self.assertEqual(ServerAsset.objects.get(serial_number='KV1').specs['asset_type'], 'switch')   # KVM → 랙에는 스위치로
        self.assertEqual(FieldAsset.objects.filter(hw_type='server').count(), 2)
        st = FieldAsset.objects.get(hw_type='storage')
        self.assertEqual((st.hostname, st.complex, st.site_group, st.status, st.product), ('P3-ADC-STG-01', '평택', 'P3 D/C ADC', 'Setup 전', 'ADC'))
        sv = ServerAsset.objects.get(hostname='P3-ADC-AP-01')
        self.assertEqual((sv.specs['asset_type'], sv.status, sv.field_asset.hw_type, sv.specs['mgmt_ip']), ('server', 'SETUP', 'server', '10.0.0.1'))
        self.assertEqual(ServerAsset.objects.get(serial_number='NW1').specs['asset_type'], 'switch')
        self.assertFalse(FieldAsset.objects.filter(serial_number='NW1').exists())   # 스위치는 H/W 현황에 안 넣음
        # 사내 입고 쪽: 랙에서 빠지고 기록으로 남음
        d = r['rack']
        self.assertEqual(d['servers'], [])
        self.assertEqual(len(d['transferred']), 5)
        self.assertIn('평택 › P3 D/C › P3-ADC-R01', d['transferred'][0]['where'])
        self.assertEqual(ReceivingUnit.objects.filter(stage='ONSITE').count(), 5)
        self.assertEqual(d['receiving']['moved'], 5)

    def test_transfer_blocks_problems(self):
        rack = self.setup_rack()
        ids = [s['id'] for s in rack['servers']]
        Rack.objects.create(building=self.bld, name='P3-ADC-R01')
        ex = Rack.objects.create(building=self.bld, name='EXIST', total_u_space=42)
        ServerAsset.objects.create(rack=ex, hostname='P3-ADC-AP-02', model_name='x', start_u=40, size_u=1)
        IntakeServer.objects.filter(serial_number='SV1').update(hostname='')
        base = {'server_ids': ids, 'building_id': self.bld.id}
        plan = self.j('post', f"/api/intake/racks/{rack['id']}/transfer/", {**base, 'target': {'mode': 'new', 'name': 'p3-adc-r01'}})['plan']
        self.assertTrue(any('같은 이름의 랙' in p for p in plan['problems']))
        probs = {r['serial_number']: r['problems'] for r in plan['rows']}
        self.assertTrue(any('호스트명이 없습니다' in p for p in probs['SV1']))
        self.assertTrue(any('같은 호스트명' in p for p in probs['SV2']))
        self.assertEqual(probs['NW1'], [])                        # 스위치는 호스트명 없어도 됨
        self.assertFalse(plan['done'])
        self.assertEqual(ServerAsset.objects.count(), 1)

    def test_transfer_existing_rack_overlap_and_link_field(self):
        rack = self.setup_rack()
        st = IntakeServer.objects.get(serial_number='ST1')
        ex = Rack.objects.create(building=self.bld, name='EXIST', total_u_space=42)
        ServerAsset.objects.create(rack=ex, hostname='OLD', model_name='x', start_u=st.start_u, size_u=1)
        old = FieldAsset.objects.create(hostname='OLD-NAME', serial_number='SV1', hw_type='server', status='확인 필요')
        sv1 = IntakeServer.objects.get(serial_number='SV1')
        body = {'server_ids': [st.id, sv1.id], 'building_id': self.bld.id, 'target': {'mode': 'existing', 'rack_id': ex.id}}
        plan = self.j('post', f"/api/intake/racks/{rack['id']}/transfer/", body)['plan']
        probs = {r['serial_number']: r for r in plan['rows']}
        self.assertTrue(any('겹칩니다' in p for p in probs['ST1']['problems']))
        self.assertEqual(probs['SV1']['field'], 'link')
        # 스토리지 빼고 서버만 → 기존 H/W 현황 장비에 연결
        r = self.j('post', f"/api/intake/racks/{rack['id']}/transfer/", {**body, 'server_ids': [sv1.id], 'status': 'OPER'})
        self.assertTrue(r['plan']['done'])
        old.refresh_from_db()
        self.assertEqual((old.hostname, old.status, old.complex), ('P3-ADC-AP-01', '가동', '평택'))
        self.assertEqual(FieldAsset.objects.filter(serial_number='SV1').count(), 1)
        self.assertEqual(ServerAsset.objects.get(serial_number='SV1').field_asset_id, old.id)

    def test_transfer_needs_building_and_servers(self):
        rack = self.setup_rack()
        self.j('post', f"/api/intake/racks/{rack['id']}/transfer/", {'server_ids': [], 'building_id': self.bld.id}, 400)
        self.j('post', f"/api/intake/racks/{rack['id']}/transfer/", {'server_ids': [rack['servers'][0]['id']]}, 400)

    def test_rack_delete_after_transfer(self):
        rack = self.setup_rack()
        ids = [s['id'] for s in rack['servers']]
        self.j('post', f"/api/intake/racks/{rack['id']}/transfer/",
               {'server_ids': ids, 'building_id': self.bld.id, 'target': {'mode': 'new', 'name': 'R1'}})
        self.j('delete', f"/api/intake/racks/{rack['id']}/")
        self.assertEqual(IntakeServer.objects.filter(rack__isnull=True).count(), 5)   # 넘긴 기록은 남음

    # ---------- 3) 랙 실제 위치 ----------
    def test_rack_place_fields(self):
        r = self.j('post', '/api/rack/add/', {'building_id': self.bld.id, 'name': 'R-01', 'floor': '3F', 'x': '12', 'y': '5'})
        self.assertEqual((r['floor'], r['x'], r['y'], r['warnings']), ('3F', '12', '5', []))
        r2 = self.j('post', '/api/rack/add/', {'building_id': self.bld.id, 'name': 'R-02', 'floor': '3f', 'x': '12', 'y': '5'})
        self.assertTrue(r2['warnings'])                            # 같은 자리 알림 (저장은 됨)
        self.assertIn('X : 12, Y : 5', r2['warnings'][0])
        u = self.j('put', f"/api/rack/update/{r2['id']}/", {'x': 'S13', 'y': 's 5'})   # s숫자 (s 는 소문자로, 띄어쓰기 뺌)
        self.assertEqual((u['x'], u['y'], u['warnings']), ('s13', 's5', []))
        site = self.j('get', '/api/site-data/')
        rk = site[0]['buildings'][0]['racks'][0]
        self.assertEqual((rk['floor'], rk['x'], rk['y']), ('3F', '12', '5'))
        for bad in ('A3', '12a', 'ss1', '-1'):
            self.j('put', f"/api/rack/update/{r2['id']}/", {'x': bad}, 400)
        self.j('put', f"/api/rack/update/{r2['id']}/", {'room': 'x' * 51}, 400)

    def test_transfer_bad_coord(self):
        rack = self.setup_rack()
        plan = self.j('post', f"/api/intake/racks/{rack['id']}/transfer/",
                      {'server_ids': [rack['servers'][0]['id']], 'building_id': self.bld.id, 'target': {'mode': 'new', 'name': 'R9', 'x': 'B'}})['plan']
        self.assertTrue(any('X 좌표' in p for p in plan['problems']))
