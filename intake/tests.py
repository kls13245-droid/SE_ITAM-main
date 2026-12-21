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
        d = self.upload('STD_SETUP', PJT, 'std.xlsx', rack=rack['id'])
        d = self.upload('DELIVERY', PJT, 'delivery.pdf', rack=rack['id'])
        self.assertEqual(sorted(f['kind'] for f in d['rack']['project']['files']), ['DELIVERY', 'STD_SETUP'])
        self.assertIn('형식', self.upload('RACK_SETUP', rack['id'], 'bad.exe', 400)['error'])
        self.assertIn('PJT', self.upload('STD_SETUP', '', 'x.xlsx', 400)['error'])
        self.assertIn('Parts 정보 올리기', self.upload('PARTS', rack['id'], 'p.xlsx', 400)['error'])   # Parts는 읽기 화면으로
        # 내려받기·지우기 (저장 파일도 지움)
        f = IntakeFile.objects.get(kind='RACK_SETUP')
        r = self.c.get(f'/api/intake/files/{f.id}/')
        self.assertEqual(b''.join(r.streaming_content), b'data-setup.xlsx')
        path = f.file.path
        self.j('delete', f"/api/intake/files/{f.id}/?rack={rack['id']}")
        import os
        self.assertFalse(os.path.exists(path))
        self.j('delete', f'/api/intake/servers/{sid}/')
        self.assertFalse(IntakeServer.objects.exists())

    # ---------- Parts 정보 (랙에 올려 읽기·짝짓기) ----------

    @staticmethod
    def parts_xlsx():
        """공급사 Parts 정보 양식과 같은 모양 (가짜 값): 묶음 머리글 병합, 장비 1대 = '제품' 칸 병합 여러 줄"""
        import io
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws['B2'] = '□ 과제명 : 테스트 DM25'
        ws['B6'], ws['C6'], ws['D6'], ws['H6'], ws['L6'] = '고객사', '제품', 'Server, Storage, L2, SAN, Rack', 'SSD/HDD', 'Memory'
        for c0 in (4, 8, 12):
            ws.merge_cells(start_row=6, start_column=c0, end_row=6, end_column=c0 + 3)
            for i, h in enumerate(('제조사', 'Part_No', 'Model', 'S/N')):
                ws.cell(7, c0 + i, h)

        def dev(r, n, name, dev_vals, disk=None, mem=None):
            ws.cell(r, 2, 'Samsung')
            ws.cell(r, 3, name)
            for i, v in enumerate(dev_vals):
                ws.cell(r, 4 + i, v)
            for c0, part in ((8, disk), (12, mem)):
                if part:
                    for i, v in enumerate(part[0]):
                        ws.cell(r, c0 + i, v)
                    for k, sn in enumerate(part[1]):
                        ws.cell(r + k, c0 + 3, sn)
            if n > 1:
                for c in list(range(2, 7)) + [8, 9, 10, 12, 13, 14]:   # S/N 칸(11·15)은 줄마다
                    ws.merge_cells(start_row=r, start_column=c, end_row=r + n - 1, end_column=c)
        dev(8, 2, 'DB-A', ('HPE', 'P71437-B21', 'DL320 Gen12', 'SGHTEST01'),
            (('SAMSUNG', 'MZXL93', '3.84TB NVMe'), ['D1', 'D2']), (('SAMSUNG', 'P80763', '64GB'), ['M1', 'M2']))
        dev(10, 2, 'Service01', ('HPE', 'P71437-B21', 'DL320 Gen12', 'SGHTEST02'),
            (('SAMSUNG', 'MZXL93', '3.84TB NVMe'), ['D3', 'D4']), (('SAMSUNG', 'P80764', '96GB'), ['M3']))
        dev(12, 1, 'Storage', ('NetApp', '', 'AFF-A30', '7226001\n7226002'), (('Samsung', 'PM1733a', '1.92TB'), ['S1']))
        dev(13, 1, 'Rack', ('HPE', 'P9K07A', '42U', 'RACKSN'))
        b = io.BytesIO()
        wb.save(b)
        return b.getvalue()

    def test_parts_read_sample_layout(self):
        from .parts_read import read_parts_xlsx
        r = read_parts_xlsx(self.parts_xlsx())
        self.assertEqual(r['meta']['과제명'], '테스트 DM25')
        names = [d['name'] for d in r['devices']]
        self.assertEqual(names, ['DB-A', 'Service01', 'Storage', 'Rack'])
        a = r['devices'][0]
        self.assertEqual((a['maker'], a['part_no'], a['serials']), ('HPE', 'P71437-B21', ['SGHTEST01']))
        self.assertEqual([(p['category'], p['qty'], p['serials']) for p in a['parts']],
                         [('SSD/HDD', 2, ['D1', 'D2']), ('Memory', 2, ['M1', 'M2'])])
        st = r['devices'][2]
        self.assertEqual((st['maker'], st['model'], st['serials']), ('NetApp', 'AFF-A30', ['7226001', '7226002']))

    def parts_post(self, rack_id, code=200, **extra):
        r = self.c.post(f'/api/intake/racks/{rack_id}/parts/',
                        {'file': SimpleUploadedFile('parts.xlsx', self.parts_xlsx()), **extra})
        self.assertEqual(r.status_code, code, r.content.decode())
        return r.json()

    def test_parts_match_and_apply(self):
        rack = self.make_rack()
        a = self.add(rack['id'], start_u=30, hostname='T1-DM25-DB-A', serial_number='')['selected']       # 이름으로
        b = self.add(rack['id'], start_u=20, hostname='엉뚱한이름', serial_number='SGHTEST02')['selected']  # S/N으로
        st = self.add(rack['id'], start_u=1, size_u=2, hostname='NAS', serial_number='', asset_type='storage')['selected']
        p = self.parts_post(rack['id'])
        self.assertEqual(p['kind'], 'table')
        got = {d['name']: (d['server_id'], d['match']) for d in p['devices']}
        self.assertEqual(got['DB-A'], (a, '이름'))
        self.assertEqual(got['Service01'], (b, 'S/N'))
        self.assertEqual(got['Storage'], (None, ''))   # 못 찾음 → 화면에서 고름
        self.assertTrue(p['devices'][3]['is_rack'])
        self.assertFalse(IntakeFile.objects.exists())   # 미리 보기는 저장 안 함
        # 저장: Storage는 직접 고름
        import json
        d = self.parts_post(rack['id'], apply='1', mapping=json.dumps({'2': st}))
        self.assertEqual(d['result'], {'servers': 3, 'parts': 5, 'rear_cards': 0})   # NIC·HBA 없음 → 후면 그대로
        srv = {s['id']: s for s in d['rack']['servers']}
        self.assertEqual(srv[a]['serial_number'], 'SGHTEST01')   # 빈 S/N은 파일 값으로
        self.assertEqual(srv[a]['maker'], 'HPE')
        self.assertEqual([(x['category'], x['qty']) for x in srv[a]['parts']], [('SSD/HDD', 2), ('Memory', 2)])
        self.assertEqual(srv[st]['serial_number'], '')   # S/N이 2개면 채우지 않음
        self.assertEqual(len(srv[a]['files']), 1)        # 장비 탭에 짝지어진 파일
        self.assertEqual(sorted(d['rack']['parts_files'][0]['matched']), sorted([a, b, st]))
        # 같은 장비에 다시 반영하면 부품이 통째로 바뀜 (늘어나지 않음)
        self.parts_post(rack['id'], apply='1', mapping=json.dumps({'2': st}))
        self.assertEqual(IntakeServer.objects.get(id=a).parts.count(), 2)
        # 한 장비에 두 개 짝지으면 막음
        self.assertIn('두 개', self.parts_post(rack['id'], 400, apply='1', mapping=json.dumps({'0': a, '1': a}))['error'])

    def test_parts_pdf_text_match(self):
        rack = self.make_rack()
        a = self.add(rack['id'], start_u=30, hostname='T1-DM25-DB-A', serial_number='SGHX1')['selected']
        self.add(rack['id'], start_u=20, hostname='OTHER', serial_number='ZZZ')
        r = self.c.post(f"/api/intake/racks/{rack['id']}/parts/",
                        {'file': SimpleUploadedFile('parts.csv', 'host,sn\nT1-DM25-DB-A,SGHX1\n'.encode())})
        p = r.json()
        self.assertEqual((p['kind'], p['matched']), ('text', [a]))
        import json
        r = self.c.post(f"/api/intake/racks/{rack['id']}/parts/",
                        {'file': SimpleUploadedFile('parts.csv', b'x'), 'apply': '1', 'mapping': json.dumps([a])})
        self.assertEqual(r.json()['rack']['parts_files'][0]['matched'], [a])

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


@override_settings(INTAKE_FILES_ROOT=TMP)
class IntakeSetupTest(TestCase):
    """셋업 자료(랙 셋업 정보 엑셀)로 랙 채우기 · 엑셀 팝업 보기 · 같은 PJT 심의건 (2026-12-15)"""

    def setUp(self):
        self.user = User.objects.create_user('dongin', password='pw')
        self.c = Client()
        self.c.login(username='dongin', password='pw')
        PjtCode.objects.create(monday_item_id='9', code=PJT, sales_year='2026', customer='SEC', line='S5L',
                               product='ADC', version='60', suffix='01')
        self.rack = IntakeRack.objects.create(name='R1', pjt_code=PJT, total_u=42)

    @staticmethod
    def setup_xlsx():
        """셋업 자료 양식과 같은 모양 (가짜 값): HOSTNAME 병합 여러 줄 = VM, 아래 '계정' 표는 읽지 않음"""
        import io
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'IRIS'
        heads = ['PJT', 'HOSTNAME', '서비스태그', '미래로 IP', 'iDRAC', 'HOST-NAME', 'Core', 'MEM.', 'OS',
                 'volume\nSize', None, 'PraviteIP', 'Network\n(Pubilc)', '비고']
        for i, h in enumerate(heads, 2):
            ws.cell(4, i, h)
        ws.merge_cells('K4:L4')
        ws['K5'], ws['L5'] = 'C', 'D'

        def host(r, n, name, ip, bmc, vms, sn=''):
            ws.cell(r, 3, name)
            ws.cell(r, 4, sn)
            ws.cell(r, 5, ip)
            ws.cell(r, 6, bmc)
            for k, vm in enumerate(vms):
                for j, v in enumerate(vm):
                    ws.cell(r + k, 7 + j, v)
            if n > 1:
                for c in (3, 4, 5, 6):
                    ws.merge_cells(start_row=r, start_column=c, end_row=r + n - 1, end_column=c)
        ws['B6'] = 'IRIS'
        host(6, 2, 'T-MST-A', '10.0.0.1', '10.1.0.1',
             [('DB-A', 12, 85, 'Windows Server 2022', 500, 500, '10.2.0.1', '10.3.0.1'), ('LDR-01', 12, 20, 'Windows Server 2022', 300)],
             sn='SVCTAG1')
        host(8, 1, 'T-TRAIN', '10.0.0.2', '10.1.0.2', [('T-TRAIN', 64, 192, 'RHEL 9.5', None, None, '', '', 'NVIDIA L40S')])
        host(9, 1, 'T-CLIENT', '10.0.0.3', '10.1.0.3', [('T-CLIENT', 8, 32, 'Windows Server 2022')])
        host(10, 1, 'DELL UNITY 380H', '', '10.1.0.9', [('DELL UNITY 380H',)])
        host(11, 1, 'L2 Switch', '', '10.1.0.254', [('L2 Switch',)])
        host(12, 1, 'KVM', '', '', [('KVM',)])
        ws['B14'], ws['E14'], ws['F15'] = '설치항목', '계정', 'root/secret'
        b = io.BytesIO()
        wb.save(b)
        return b.getvalue()

    def upload_setup(self):
        r = self.c.post('/api/intake/files/', {'kind': 'RACK_SETUP', 'target': self.rack.id,
                                               'file': SimpleUploadedFile('setup.xlsx', self.setup_xlsx())})
        self.assertEqual(r.status_code, 200, r.content.decode())
        return r.json()['file']['id']

    def test_read_and_place(self):
        from .setup_read import place, read_setup_xlsx
        devs = read_setup_xlsx(self.setup_xlsx())['devices']
        self.assertEqual([(d['hostname'], d['asset_type'], d['size_u']) for d in devs],
                         [('T-MST-A', 'server', 1), ('T-TRAIN', 'server', 2), ('T-CLIENT', 'server', 1),
                          ('DELL UNITY 380H', 'storage', 2), ('L2 Switch', 'switch', 1), ('KVM', 'kvm', 1)])
        a = devs[0]
        self.assertEqual((a['ip'], a['bmc'], a['sn']), ('10.0.0.1', '10.1.0.1', 'SVCTAG1'))
        self.assertEqual([v['name'] for v in a['vms']], ['DB-A', 'LDR-01'])
        self.assertEqual(a['vms'][0]['volumes'], {'C': '500', 'D': '500'})
        self.assertEqual(devs[1]['gpu'], 'NVIDIA L40S')
        self.assertEqual(devs[3]['vms'], [])   # 스토리지 줄의 같은 이름은 VM 아님
        self.assertNotIn('secret', str(devs))  # 계정 표는 읽지 않음
        # 스위치 맨 위 · 그 아래 KVM, 스토리지 맨 아래, 서버는 스토리지 위에 문서 순서대로 (첫 서버가 맨 위)
        self.assertEqual(place(devs, 42, set()), {4: 42, 5: 41, 3: 1, 0: 6, 1: 4, 2: 3})
        # 이미 찬 자리는 피함
        self.assertEqual(place(devs, 42, {42, 1, 2})[4], 41)

    def test_plan_and_apply(self):
        IntakeServer.objects.create(rack=self.rack, start_u=20, hostname='t-client')   # 이미 있는 장비 → 정보만 고침
        fid = self.upload_setup()
        r = self.c.post(f'/api/intake/racks/{self.rack.id}/setup/', {'file_id': fid}, content_type='application/json')
        plan = r.json()
        acts = {d['hostname']: (d['action'], d['start_u']) for d in plan['devices']}
        self.assertEqual(acts['T-CLIENT'], ('update', 20))
        self.assertEqual(acts['L2 Switch'], ('new', 42))
        self.assertEqual(IntakeServer.objects.count(), 1)   # 계획만, 저장 안 함
        r = self.c.post(f'/api/intake/racks/{self.rack.id}/setup/', {'file_id': fid, 'apply': True, 'skip': [1]},
                        content_type='application/json')
        d = r.json()
        self.assertEqual(d['result'], {'made': 4, 'updated': 1})   # T-TRAIN 건너뜀
        srv = {s['hostname']: s for s in d['rack']['servers']}
        self.assertNotIn('T-TRAIN', srv)
        self.assertEqual(srv['T-MST-A']['serial_number'], 'SVCTAG1')
        self.assertEqual(srv['T-MST-A']['setup']['vms'][0]['private_ip'], '10.2.0.1')
        self.assertEqual(srv['t-client']['setup']['ip'], '10.0.0.3')
        self.assertEqual(srv['DELL UNITY 380H']['asset_type'], 'storage')
        # 다시 반영해도 장비가 늘지 않음 (호스트명이 같으면 고침)
        self.c.post(f'/api/intake/racks/{self.rack.id}/setup/', {'file_id': fid, 'apply': True}, content_type='application/json')
        self.assertEqual(IntakeServer.objects.count(), 6)
        self.assertEqual(IntakeServer.objects.get(hostname='KVM').asset_type, 'kvm')

    def test_xlsx_preview(self):
        fid = self.upload_setup()
        d = self.c.get(f'/api/intake/files/{fid}/preview/').json()
        rows = d['sheets'][0]['rows']
        self.assertEqual(d['sheets'][0]['name'], 'IRIS')
        self.assertEqual({k: rows[5][2][k] for k in ('v', 'rs', 'cs')}, {'v': 'T-MST-A', 'rs': 2, 'cs': 1})   # C6:C7 병합
        self.assertIsNone(rows[6][2])
        self.assertEqual(rows[3][10]['cs'], 2)                          # K4:L4 병합

    def test_xlsx_preview_styles(self):
        """엑셀 원본 모양(배경·테마 색·굵게·정렬·테두리)을 그대로 넘긴다."""
        import io

        import openpyxl
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.styles.colors import Color
        wb = openpyxl.Workbook()
        ws = wb.active
        ws['A1'] = 'HOSTNAME'
        ws['A1'].fill = PatternFill('solid', fgColor='DAE3F3')
        ws['A1'].font = Font(bold=True)
        ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
        ws['A1'].border = Border(top=Side('thin'), bottom=Side('medium'))
        ws['B1'] = 'Storage'
        ws['B1'].fill = PatternFill('solid', fgColor=Color(theme=7, tint=0.8))
        ws['A2'] = 12
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        from intake.services import xlsx_preview
        sh = xlsx_preview(buf)['sheets'][0]
        a1, b1, a2 = sh['rows'][0][0], sh['rows'][0][1], sh['rows'][1][0]
        self.assertEqual(sh['styles'][a1['s']], {'bg': '#DAE3F3', 'b': 1, 'h': 'center', 'bd': [1, 0, 2, 0]})
        self.assertTrue(sh['styles'][b1['s']]['bg'].startswith('#'))
        self.assertNotEqual(sh['styles'][b1['s']]['bg'], '#FFFFFF')
        self.assertNotIn('s', a2)
        self.assertEqual(a2['n'], 1)

    def test_linked_reviews(self):
        from reviews.models import ReviewCase, ReviewCasePjt, SpecItem
        case = ReviewCase.objects.create(title='S5L ADC60 신규', status='DONE', year='2026')
        ReviewCasePjt.objects.create(case=case, code=PJT)
        SpecItem.objects.create(case=case, order=0, block='server', name='AP', qty=2)
        ReviewCase.objects.create(title='다른 건', year='2026')
        d = self.c.get(f'/api/intake/racks/{self.rack.id}/').json()
        revs = d['rack']['project']['reviews']
        self.assertEqual([(r['title'], r['status_label'], r['counts']['server']) for r in revs], [('S5L ADC60 신규', '완료', 1)])
