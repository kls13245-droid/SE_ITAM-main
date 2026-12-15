"""후면 포트 (2026-12-15): 서버 Riser·카드, 같은 랙 양쪽 연결, 사이트 현황·사내 입고 공통"""
from django.contrib.auth.models import User
from django.test import Client, TestCase

from assets.models import Building, Campus, Rack, ServerAsset
from intake.models import IntakeRack, IntakeServer


class RearTest(TestCase):
    def setUp(self):
        User.objects.create_user('se', password='pw')
        self.c = Client()
        self.c.login(username='se', password='pw')
        self.ir = IntakeRack.objects.create(name='IN-1')
        self.srv = IntakeServer.objects.create(rack=self.ir, start_u=10, hostname='T1-AP-01')
        self.sw = IntakeServer.objects.create(rack=self.ir, start_u=42, hostname='L2-SW', asset_type='switch')

    def get(self, scope, i):
        r = self.c.get(f'/api/rear/{scope}/{i}/')
        self.assertEqual(r.status_code, 200, r.content.decode())
        return r.json()

    def put(self, scope, i, data, code=200):
        r = self.c.put(f'/api/rear/{scope}/{i}/', data, content_type='application/json')
        self.assertEqual(r.status_code, code, r.content.decode())
        return r.json()

    def test_login_required(self):
        self.c.logout()
        self.assertEqual(self.c.get(f'/api/rear/intake/{self.srv.id}/').status_code, 401)

    def test_server_starts_with_mgmt_only_and_cards_add_ports(self):
        d = self.get('intake', self.srv.id)['device']
        self.assertEqual([p['id'] for p in d['ports']], ['mgmt'])
        self.assertEqual((d['free'], d['total']), (1, 1))
        lay = {'risers': [{'id': 'r1', 'kind': 'riser3', 'cards': ['nic10g2', None, 'hba2']},
                          {'id': 'r2', 'kind': 'riser2', 'cards': ['nic1g4']}]}
        d = self.put('intake', self.srv.id, {'layout': lay})['device']
        self.assertEqual([p['label'] for p in d['ports']],
                         ['MGMT', 'S1-1', 'S1-2', 'S3-1', 'S3-2', 'S4-1', 'S4-2', 'S4-3', 'S4-4'])
        self.assertEqual(d['layout']['risers'][1]['cards'], ['nic1g4', None])   # 빈 슬롯 채움
        self.assertIn('Riser는', self.put('intake', self.srv.id, {'layout': {'risers': [
            {'id': f'r{i}', 'kind': 'riser2', 'cards': []} for i in range(1, 5)]}}, 400)['error'])
        self.assertIn('카드', self.put('intake', self.srv.id, {'layout': {'risers': [
            {'id': 'r1', 'kind': 'riser2', 'cards': ['nope']}]}}, 400)['error'])

    def test_link_both_sides_and_free_count(self):
        self.put('intake', self.srv.id, {'layout': {'risers': [{'id': 'r1', 'kind': 'riser2', 'cards': ['nic10g2']}]}})
        sw = self.get('intake', self.sw.id)
        self.assertEqual((sw['device']['total'], sw['device']['free']), (53, 53))   # 48 + 업링크 4 + MGMT
        d = self.put('intake', self.srv.id, {'links': {'r1s1p1': {'dev': self.sw.id, 'port': 'u1', 'cable': 'DAC'},
                                                       'mgmt': {'dev': self.sw.id, 'port': 'p48', 'cable': 'UTP (Cat6)'}}})
        self.assertEqual(d['device']['links']['r1s1p1']['peer'], 'L2-SW · U1')
        self.assertEqual(d['device']['free'], 1)
        sw = self.get('intake', self.sw.id)['device']
        self.assertEqual(sw['links']['u1']['peer'], 'T1-AP-01 · S1-1')   # 반대쪽도 이어짐
        self.assertEqual(sw['links']['u1']['cable'], 'DAC')
        self.assertEqual(sw['free'], 51)
        # 이미 이어진 상대 포트에는 못 이음
        other = IntakeServer.objects.create(rack=self.ir, start_u=12, hostname='T1-AP-02')
        self.assertIn('이미', self.put('intake', other.id, {'links': {'mgmt': {'dev': self.sw.id, 'port': 'u1'}}}, 400)['error'])
        # 스위치 쪽에서 끊으면 서버 쪽도 끊김
        self.put('intake', self.sw.id, {'links': {'u1': None}})
        self.assertNotIn('r1s1p1', self.get('intake', self.srv.id)['device']['links'])
        # 카드를 빼면 그 포트의 연결도 양쪽 다 지움
        self.put('intake', self.srv.id, {'links': {'r1s1p2': {'dev': self.sw.id, 'port': 'u2'}}})
        self.put('intake', self.srv.id, {'layout': {'risers': [{'id': 'r1', 'kind': 'riser2', 'cards': [None]}]}})
        self.assertNotIn('u2', self.get('intake', self.sw.id)['device']['links'])
        self.assertIn('p48', self.get('intake', self.sw.id)['device']['links'])   # MGMT 연결은 그대로

    def test_text_link_and_other_rack_blocked(self):
        d = self.put('intake', self.srv.id, {'links': {'mgmt': {'text': 'Core-SW 1/0/23', 'cable': 'UTP (Cat6)'}}})
        self.assertEqual(d['device']['links']['mgmt']['peer'], 'Core-SW 1/0/23')
        far = IntakeServer.objects.create(rack=IntakeRack.objects.create(name='IN-2'), start_u=1, hostname='x', asset_type='switch')
        self.assertIn('같은 랙', self.put('intake', self.srv.id, {'links': {'mgmt': {'dev': far.id, 'port': 'p1'}}}, 400)['error'])
        self.assertIn('없는 포트', self.put('intake', self.srv.id, {'links': {'zz': None}}, 400)['error'])

    def test_site_scope_and_legacy_switch_ports(self):
        rack = Rack.objects.create(building=Building.objects.create(campus=Campus.objects.create(name='C'), name='B'), name='R')
        sw = ServerAsset.objects.create(rack=rack, start_u=42, hostname='SW1',
                                        specs={'asset_type': 'switch', 'switch_ports': {'3': 'old-host'}})
        sv = ServerAsset.objects.create(rack=rack, start_u=10, hostname='SV1', specs={'asset_type': 'server'})
        d = self.get('site', sw.id)['device']
        self.assertEqual(d['links']['p3']['peer'], 'old-host')   # 예전 포트 메모가 보임
        self.put('site', sv.id, {'links': {'mgmt': {'dev': sw.id, 'port': 'p5', 'cable': 'UTP (Cat6)'}}})
        sw.refresh_from_db()
        self.assertEqual(sw.specs['switch_ports'], {'3': 'old-host', '5': 'SV1 MGMT'})   # 예전 그림도 같은 값
        # 장비 수정 창(옛 specs)으로 저장해도 후면 정보가 지워지지 않음
        r = self.c.put(f'/api/server/update/{sv.id}/', {'hostname': 'SV1', 'specs': {'asset_type': 'server'}}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content.decode())
        sv.refresh_from_db()
        self.assertIn('mgmt', sv.specs['rear']['links'])
