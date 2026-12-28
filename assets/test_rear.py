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

    def test_riser4_and_five_risers_for_model_faces(self):
        """2026-12-22: 모델별 후면 그림 — Dell R750·R760 Riser 2(4슬롯), 아래 OCP 슬롯까지 Riser 5개"""
        self.srv.model_name = 'PowerEdge R760 Server'
        self.srv.save()
        lay = {'risers': [{'id': 'r1', 'kind': 'riser2', 'cards': [None, None]},
                          {'id': 'r2', 'kind': 'riser4', 'cards': [None, 'nic25g2', None, 'hba2']},
                          {'id': 'r3', 'kind': 'riser2', 'cards': [None, None]},
                          {'id': 'r4', 'kind': 'riser2', 'cards': ['nic10g2']},
                          {'id': 'r5', 'kind': 'riser2', 'cards': []}]}
        d = self.put('intake', self.srv.id, {'layout': lay})['device']
        self.srv.refresh_from_db()
        self.assertEqual(d['model'], self.srv.model_name)   # 저장 때 정리된 모델명 그대로 (R760)
        self.assertEqual([p['label'] for p in d['ports']], ['MGMT', 'S4-1', 'S4-2', 'S6-1', 'S6-2', 'S9-1', 'S9-2'])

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
            {'id': f'r{i}', 'kind': 'riser2', 'cards': []} for i in range(1, 7)]}}, 400)['error'])   # (2026-12-22) 5개까지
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


class RearFacePhotoTest(TestCase):
    """2026-12-21: 서버 후면 사진 — 서버 데이터 폴더에만 저장, 로그인한 사람만 받음, PNG·JPG·WEBP만"""

    PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64

    def setUp(self):
        import tempfile
        from django.contrib.auth.models import User
        from django.test import override_settings
        User.objects.create_user('rf', password='pw')
        self.c = Client()
        self.c.login(username='rf', password='pw')
        self.tmp = tempfile.TemporaryDirectory()
        self.ov = override_settings(DATA_DIR=__import__('pathlib').Path(self.tmp.name))
        self.ov.enable()

    def tearDown(self):
        self.ov.disable()
        self.tmp.cleanup()

    def test_upload_and_get(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        m = self.c.get('/api/rear-face/').json()
        self.assertFalse(m['photo'])
        self.assertEqual([r['id'] for r in m['layout']['risers']], ['r1', 'r2', 'r3'])
        self.assertEqual([len(r['slots']) for r in m['layout']['risers']], [3, 3, 2])
        self.assertEqual(self.c.get('/api/rear-face/img/').status_code, 404)
        r = self.c.post('/api/rear-face/', {'photo': SimpleUploadedFile('x.txt', b'hello')})
        self.assertEqual(r.status_code, 400)
        r = self.c.post('/api/rear-face/', {'photo': SimpleUploadedFile('rear.png', self.PNG)})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['photo'])
        img = self.c.get('/api/rear-face/img/')
        self.assertEqual((img.status_code, img['Content-Type']), (200, 'image/png'))
        self.assertEqual(b''.join(img.streaming_content), self.PNG)
        # 다시 올리면 바뀜 (JPG)
        jpg = b'\xff\xd8\xff\xe0' + b'\x00' * 32
        self.c.post('/api/rear-face/', {'photo': SimpleUploadedFile('rear.jpg', jpg)})
        img = self.c.get('/api/rear-face/img/')
        self.assertEqual(img['Content-Type'], 'image/jpeg')
        # 로그인 안 하면 못 받음
        self.assertEqual(Client().get('/api/rear-face/img/').status_code, 401)

    def test_model_faces(self):
        """2026-12-22: 모델별 후면 그림 — 장비 모델명으로 그림·슬롯 위치를 고르고, 없으면 공용 사진"""
        import json as _json
        from assets import rear_face
        base = rear_face.folder() / 'models'
        (base / 'HPE').mkdir(parents=True)
        (base / 'Dell').mkdir()
        (base / 'HPE' / 'dl360g10.webp').write_bytes(b'RIFF0000WEBPVP8 ')
        (base / 'HPE' / 'dl360g10p.webp').write_bytes(b'RIFF0000WEBPVP8 ')
        (base / 'Dell' / 'r650.webp').write_bytes(b'RIFF0000WEBPVP8 ')
        lay = lambda n: {'risers': [{'id': 'r1', 'kind': 'riser3', 'label': 'PCIe', 'slots': [[1, 1, 10, 10]] * n},
                                    {'id': 'r2', 'kind': 'riser2', 'label': 'OCP', 'slots': [[50, 50, 10, 10]], 'nums': ['OCP']}],
                         'mgmt': [40, 60, 4, 30]}
        (base / 'index.json').write_text(_json.dumps([
            {'name': 'DL360 Gen10', 'file': 'HPE/dl360g10.webp', 'stencil': 'DL360 Gen10 rear', 'layout': lay(3)},
            {'name': 'DL360 Gen10 Plus', 'file': 'HPE/dl360g10p.webp', 'layout': lay(3)},
            {'name': 'R650', 'file': 'Dell/r650.webp', 'layout': lay(3)},
            {'name': 'R760', 'file': 'Dell/없음.webp', 'layout': lay(3)},   # 그림 파일이 없으면 안 씀
        ]), encoding='utf-8')
        get = lambda m: self.c.get('/api/rear-face/', {'model': m}).json()
        self.assertEqual(get('ProLiant DL360 Gen10 8SFF CTO Svr')['model_face'], 'DL360 Gen10')
        self.assertEqual(get('ProLiant DL360 Gen10 Plus 8SFF NC CTO Svr')['model_face'], 'DL360 Gen10 Plus')
        m = get('PowerEdge R650 Server')
        self.assertEqual((m['model_face'], m['file'], m['layout']['risers'][1]['nums']), ('R650', 'Dell/r650.webp', ['OCP']))
        for none in ('PowerEdge R760', 'R660xs', '', '조립 PC'):
            self.assertNotIn('model_face', get(none), none)        # 없으면 공용 사진 정보
        img = self.c.get('/api/rear-face/img/', {'file': 'Dell/r650.webp'})
        self.assertEqual((img.status_code, img['Content-Type']), (200, 'image/webp'))
        self.assertEqual(self.c.get('/api/rear-face/img/', {'file': '../models/index.json'}).status_code, 404)
        self.assertEqual(self.c.get('/api/rear-face/img/', {'file': '../../etc/passwd'}).status_code, 404)
        self.assertEqual(Client().get('/api/rear-face/', {'model': 'R650'}).status_code, 401)
        # 2026-12-24: 덧붙인 목록 index-*.json — 새 모델 추가, 있는 그림을 비슷한 모델 이름으로 다시 쓰기
        (base / 'Dell' / 'r470.webp').write_bytes(b'RIFF0000WEBPVP8 ')
        (base / 'index-2026-12-24.json').write_text(_json.dumps([
            {'name': 'R470', 'file': 'Dell/r470.webp', 'stencil': 'R470 2xPCI FH Rear', 'layout': lay(2)},
            {'name': 'R360', 'file': 'Dell/r650.webp', 'stencil': 'R650 (R360 대신)', 'layout': lay(1)},
        ]), encoding='utf-8')
        self.assertEqual(get('PowerEdge R470')['file'], 'Dell/r470.webp')
        self.assertEqual((get('R360')['file'], len(get('R360')['layout']['risers'][0]['slots'])), ('Dell/r650.webp', 1))
        self.assertEqual(get('R650')['model_face'], 'R650')              # 원래 목록은 그대로

    def test_stencil_cards(self):
        """2026-12-28 강민수: 카드 실물 그림 — 데이터 폴더 rear_faces/cards 에 있을 때만, 그림 파일·포트 위치가 맞는 것만"""
        import json as _json
        from assets import rear_face
        self.assertEqual(self.c.get('/api/rear-face/cards/').json(), {'items': [], 'ports': {}, 'version': 0})
        base = rear_face.folder() / 'cards'
        (base / 'HPE').mkdir(parents=True)
        (base / 'ports').mkdir()
        webp = b'RIFF0000WEBPVP8 '
        (base / 'HPE' / '366FLR.webp').write_bytes(webp)
        (base / 'ports' / 'rj45.webp').write_bytes(webp)
        (base / 'index.json').write_text(_json.dumps([
            {'vendor': 'HPE', 'form': 'flr', 'card': 'nic1g4', 'name': '366FLR', 'file': 'HPE/366FLR.webp',
             'ports': [[1, 5, 20, 75], [27, 5, 20, 75], [52, 5, 20, 75], [78, 5, 20, 75]]},
            {'vendor': 'HPE', 'form': 'flr', 'card': 'nic10g2', 'name': '560FLR', 'file': 'HPE/없음.webp', 'ports': [[1, 1, 1, 1]]},
            {'vendor': 'HPE', 'form': 'riser', 'card': 'nic1g4', 'name': '이상한 종류', 'file': 'HPE/366FLR.webp', 'ports': [[1, 1, 1, 1]]},
            {'vendor': 'HPE', 'form': 'pcie', 'card': 'nic1g4', 'name': 'NC365T', 'file': 'HPE/366FLR.webp', 'ratio': 7.5, 'ports': [[1, 1, 1, 1]] * 4},
            {'vendor': 'HPE', 'form': 'flr', 'card': 'nic1g2', 'name': '포트 없음', 'file': 'HPE/366FLR.webp', 'ports': []},
        ]), encoding='utf-8')
        m = self.c.get('/api/rear-face/cards/').json()
        self.assertEqual([e['name'] for e in m['items']], ['366FLR', 'NC365T'])
        self.assertEqual(m['items'][1]['ratio'], 7.5)
        self.assertEqual(m['ports'], {'rj45': 'ports/rj45.webp'})
        self.assertGreater(m['version'], 0)
        img = self.c.get('/api/rear-face/img/', {'card': 'HPE/366FLR.webp'})
        self.assertEqual((img.status_code, img['Content-Type']), (200, 'image/webp'))
        # 카드 폴더 밖은 못 받음
        (rear_face.folder() / 'secret.webp').write_bytes(webp)
        self.assertEqual(self.c.get('/api/rear-face/img/', {'card': '../secret.webp'}).status_code, 404)
        self.assertEqual(Client().get('/api/rear-face/cards/').status_code, 401)
