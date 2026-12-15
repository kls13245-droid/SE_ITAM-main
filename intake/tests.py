import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from core.models import PjtCode
from receiving.models import Project, SourceDoc

from .models import IntakeFile, IntakeMac, IntakeRack, IntakeServer, normalize_mac
from .services import parse_mac_paste

TMP = tempfile.mkdtemp(prefix='intake-test-')
PJT = 'H26-SECS5L-ADC60-01'


@override_settings(INTAKE_FILES_ROOT=TMP)
class IntakeTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user('dongin', password='pw')
        self.c = Client()
        self.c.login(username='dongin', password='pw')
        PjtCode.objects.create(monday_item_id='9', code=PJT, sales_year='2026', customer='SEC', line='S5L',
                               product='ADC', version='60', suffix='01')

    def j(self, method, url, data=None, code=200):
        r = getattr(self.c, method)(url, data or {}, content_type='application/json')
        self.assertEqual(r.status_code, code, r.content.decode())
        return r.json()

    def make_rack(self, **kw):
        data = {'name': 'IN-01', 'purpose': 'ADC60 셋업', 'pjt_code': PJT.lower(), **kw}
        return self.j('post', '/api/intake/racks/', data)['rack']

    def add(self, rack_id, code=200, **kw):
        data = {'start_u': 10, 'size_u': 2, 'hostname': 'T1-ADC-AP-01', 'serial_number': 'SN001', **kw}
        return self.j('post', f'/api/intake/racks/{rack_id}/servers/', data, code)

    # ---------- 랙·장비 ----------

    def test_login_required(self):
        self.c.logout()
        self.assertEqual(self.c.get('/api/intake/').status_code, 401)

    def test_rack_pjt_from_master(self):
        rack = self.make_rack()
        self.assertEqual(rack['pjt_code'], PJT)   # 기준정보 표기대로
        self.assertEqual(rack['project']['customer'], 'SEC')
        self.assertIn('PJT 코드에 없는', self.j('post', '/api/intake/racks/', {'name': 'IN-02', 'pjt_code': 'NOPE'}, 400)['error'])
        self.assertIn('같은 이름', self.j('post', '/api/intake/racks/', {'name': 'in-01'}, 400)['error'])
        self.assertEqual(self.j('get', '/api/intake/')['racks'][0]['server_count'], 0)

    def test_server_place_and_rules(self):
        rack = self.make_rack()
        d = self.add(rack['id'])
        self.assertEqual(len(d['rack']['servers']), 1)
        self.assertIn('이미', self.add(rack['id'], 400, start_u=11, serial_number='SN002')['error'])   # U 겹침
        self.assertIn('S/N', self.add(rack['id'], 400, start_u=20, serial_number='sn001')['error'])     # S/N 겹침
        self.assertIn('범위', self.add(rack['id'], 400, start_u=42, size_u=2, serial_number='')['error'])
        d = self.add(rack['id'], start_u=20, serial_number='', hostname='t1-adc-ap-01')
        self.assertTrue(d['warnings'])   # 호스트명 겹침은 경고만
        # 랙 높이를 장비보다 낮게 줄이지 못함
        self.assertIn('줄일 수 없습니다', self.j('put', f"/api/intake/racks/{rack['id']}/", {'name': 'IN-01', 'total_u': 15}, 400)['error'])
        # 장비가 있으면 랙을 지울 수 없음
        self.assertIn('장비가 있어', self.j('delete', f"/api/intake/racks/{rack['id']}/", code=400)['error'])

    def test_move_server_to_other_rack(self):
        a, b = self.make_rack(), self.make_rack(name='IN-02')
        sid = self.add(a['id'])['selected']
        d = self.j('put', f'/api/intake/servers/{sid}/', {'rack': b['id'], 'start_u': 1, 'size_u': 1, 'hostname': 'x'})
        self.assertEqual(d['rack']['id'], b['id'])
        self.assertEqual(IntakeServer.objects.get(id=sid).rack_id, b['id'])

    # ---------- MAC ----------

    def test_normalize_mac(self):
        for v in ('aa:bb:cc:dd:ee:0f', 'AA-BB-CC-DD-EE-0F', 'aabb.ccdd.ee0f', 'AABBCCDDEE0F'):
            self.assertEqual(normalize_mac(v), 'AA:BB:CC:DD:EE:0F')
        for v in ('AA:BB:CC:DD:EE', 'ZZ:BB:CC:DD:EE:FF', '', 'AABBCCDDEE0FF'):
            self.assertIsNone(normalize_mac(v))

    def test_server_macs_replace(self):
        rack = self.make_rack()
        sid = self.add(rack['id'])['selected']
        d = self.j('put', f'/api/intake/servers/{sid}/macs/',
                   {'macs': [{'port': 'iLO', 'mac': 'aabbccddee01'}, {'port': 'NIC1-1', 'mac': 'aa-bb-cc-dd-ee-02'}, {}]})
        self.assertEqual([m['mac'] for m in d['rack']['servers'][0]['macs']], ['AA:BB:CC:DD:EE:01', 'AA:BB:CC:DD:EE:02'])
        self.assertIn('모양', self.j('put', f'/api/intake/servers/{sid}/macs/', {'macs': [{'mac': 'xx'}]}, 400)['error'])
        self.assertIn('두 번', self.j('put', f'/api/intake/servers/{sid}/macs/', {'macs': [{'mac': 'aabbccddee01'}] * 2}, 400)['error'])
        # 다른 장비에 같은 MAC → 경고만
        sid2 = self.add(rack['id'], start_u=20, serial_number='SN2', hostname='b')['selected']
        d = self.j('put', f'/api/intake/servers/{sid2}/macs/', {'macs': [{'mac': 'aabbccddee01'}]})
        self.assertTrue(d['warnings'])

    def test_mac_paste_formats(self):
        rack = IntakeRack.objects.create(name='R')
        a = IntakeServer.objects.create(rack=rack, start_u=1, hostname='T1-ADC-DB-A', serial_number='SGH111')
        b = IntakeServer.objects.create(rack=rack, start_u=3, hostname='T1-ADC-DB-S', serial_number='SGH222')
        text = ('호스트명\t포트\tMAC\n'                       # 머리글 → 건너뜀
                'T1-ADC-DB-A\tiLO\taa:bb:cc:00:00:01\n'
                '\tNIC1-1\taa-bb-cc-00-00-02\n'               # 장비 칸 비움 → 위 줄 장비
                'sgh222, NIC1-1, aabb.cc00.0003\n'            # S/N·쉼표
                'SGH222  NIC1-2  AABBCC000004\n'              # 공백 두 칸
                'NOPE01\tNIC1\taa:bb:cc:00:00:05\n')          # 모르는 장비 → 오류
        rows = parse_mac_paste(rack, text)
        self.assertEqual([(r['server_id'], r['port'], r['mac']) for r in rows[:4]],
                         [(a.id, 'iLO', 'AA:BB:CC:00:00:01'), (a.id, 'NIC1-1', 'AA:BB:CC:00:00:02'),
                          (b.id, 'NIC1-1', 'AA:BB:CC:00:00:03'), (b.id, 'NIC1-2', 'AA:BB:CC:00:00:04')])
        self.assertIn('NOPE01', rows[4]['error'])
        # 오류 줄이 있으면 저장하지 않음
        self.assertIn('NOPE01', self.j('post', f'/api/intake/racks/{rack.id}/macs/paste/', {'text': text, 'apply': True}, 400)['error'])
        self.assertEqual(IntakeMac.objects.count(), 0)
        ok = text.rsplit('\n', 2)[0]
        d = self.j('post', f'/api/intake/racks/{rack.id}/macs/paste/', {'text': ok, 'apply': True})
        self.assertEqual(d['result'], {'added': 4, 'skipped': 0, 'servers': 2})
        d = self.j('post', f'/api/intake/racks/{rack.id}/macs/paste/', {'text': ok, 'apply': True})
        self.assertEqual(d['result']['skipped'], 4)   # 같은 MAC 다시 → 건너뜀
        d = self.j('post', f'/api/intake/racks/{rack.id}/macs/paste/',
                   {'text': 'T1-ADC-DB-A\tiLO\taa:bb:cc:00:00:09', 'apply': True, 'replace': True})
        self.assertEqual(list(a.macs.values_list('mac', flat=True)), ['AA:BB:CC:00:00:09'])
        self.assertEqual(b.macs.count(), 2)   # 붙여 넣지 않은 장비는 그대로

    def test_mac_paste_needs_server(self):
        rack = IntakeRack.objects.create(name='R')
        IntakeServer.objects.create(rack=rack, start_u=1, hostname='h1')
        rows = parse_mac_paste(rack, 'iLO\taa:bb:cc:00:00:01')
        self.assertIn('어느 장비', rows[0]['error'])

    # ---------- 파일 ----------

    def upload(self, kind, target, name='setup.xlsx', code=200, **extra):
        r = self.c.post('/api/intake/files/', {'kind': kind, 'target': target,
                                               'file': SimpleUploadedFile(name, b'data-' + name.encode()), **extra})
        self.assertEqual(r.status_code, code, r.content.decode())
        return r.json()

    def test_files_by_kind(self):
        rack = self.make_rack()
        sid = self.add(rack['id'])['selected']
        d = self.upload('RACK_SETUP', rack['id'])
        self.assertEqual(d['rack']['files'][0]['file_name'], 'setup.xlsx')
        d = self.upload('PARTS', sid, 'parts.pdf')
        self.assertEqual(d['rack']['servers'][0]['files'][0]['kind'], 'PARTS')
        d = self.upload('STD_SETUP', PJT, 'std.xlsx', rack=rack['id'])
        d = self.upload('DELIVERY', PJT, 'delivery.pdf', rack=rack['id'])
        self.assertEqual(sorted(f['kind'] for f in d['rack']['project']['files']), ['DELIVERY', 'STD_SETUP'])
        self.assertIn('형식', self.upload('PARTS', sid, 'bad.exe', 400)['error'])
        self.assertIn('PJT', self.upload('STD_SETUP', '', 'x.xlsx', 400)['error'])
        # 내려받기·지우기 (저장 파일도 지움)
        f = IntakeFile.objects.get(kind='PARTS')
        r = self.c.get(f'/api/intake/files/{f.id}/')
        self.assertEqual(b''.join(r.streaming_content), b'data-parts.pdf')
        path = f.file.path
        self.j('delete', f"/api/intake/files/{f.id}/?rack={rack['id']}")
        import os
        self.assertFalse(os.path.exists(path))
        # 장비를 지우면 Parts 파일·MAC도 함께
        self.upload('PARTS', sid, 'p2.pdf')
        self.j('delete', f'/api/intake/servers/{sid}/')
        self.assertFalse(IntakeFile.objects.filter(kind='PARTS').exists())

    def test_delivery_doc_from_receiving(self):
        """발주·납품 비교에 같은 PJT로 올린 납품확인서를 끌어와 보여 준다"""
        proj = Project.objects.create(project_code=PJT, name='ADC60')
        doc = SourceDoc.objects.create(project=proj, kind='DELIVERY', doc_no='D-1', vendor='투비던', file_name='납품.pdf')
        doc.file.save('납품.pdf', SimpleUploadedFile('납품.pdf', b'pdf'), save=True)
        SourceDoc.objects.create(project=proj, kind='PO', doc_no='PO-1')   # 심의 자료는 안 나옴
        rack = self.make_rack()
        docs = rack['project']['receiving_docs']
        self.assertEqual([d['doc_no'] for d in docs], ['D-1'])
        r = self.c.get(docs[0]['url'])
        self.assertEqual(b''.join(r.streaming_content), b'pdf')
        doc.file.delete()
