import json

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase

from .models import Building, Campus, FieldAsset, PMRecord, Rack, ServerAsset


class BaseTest(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()  # 관리자 비밀번호 실패 횟수 초기화
        User.objects.create_user('admin', password='pw')  # 일반 사용자 (화면 로그인용)
        User.objects.create_user('boss', password='bosspw', is_staff=True)  # 삭제 승인용 관리자
        # 실제 화면처럼 CSRF 검사를 켠 클라이언트
        self.c = Client(enforce_csrf_checks=True)
        self.token = self.c.get('/api/csrf/').json()['csrf_token']
        r = self.post('/api/login/', {'username': 'admin', 'password': 'pw'})
        self.token = r.json()['csrf_token']
        self.campus = Campus.objects.create(name='기흥')
        self.building = Building.objects.create(campus=self.campus, name='S1')
        self.rack = Rack.objects.create(building=self.building, name='R01', total_u_space=42)

    def post(self, url, data):
        return self.c.post(url, json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=self.token)

    def put(self, url, data):
        return self.c.put(url, json.dumps(data), content_type='application/json', HTTP_X_CSRFTOKEN=self.token)

    def delete(self, url, admin=('boss', 'bosspw')):
        payload = {'admin_username': admin[0], 'admin_password': admin[1]} if admin else {}
        return self.c.delete(url, json.dumps(payload), content_type='application/json', HTTP_X_CSRFTOKEN=self.token)

    def add(self, hostname, start_u, size_u=1, **kw):
        return self.post('/api/server/add/', {'rack_id': self.rack.id, 'hostname': hostname,
                                              'start_u': start_u, 'size_u': size_u, **kw})

    def upload(self, text, mode='preview'):
        f = SimpleUploadedFile('a.csv', text.encode('utf-8-sig'), content_type='text/csv')
        return self.c.post('/api/server/import/', {'rack_id': self.rack.id, 'mode': mode, 'file': f},
                           HTTP_X_CSRFTOKEN=self.token)


class CsrfTest(BaseTest):
    def test_post_without_token_is_rejected(self):
        r = self.c.post('/api/campus/add/', json.dumps({'name': 'x'}), content_type='application/json')
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Campus.objects.filter(name='x').exists())

    def test_post_with_token_works(self):
        self.assertEqual(self.post('/api/campus/add/', {'name': 'x'}).status_code, 200)


class PlacementTest(BaseTest):
    def test_overlap_rejected(self):
        self.assertEqual(self.add('a', 10, 2).status_code, 200)
        r = self.add('b', 11, 1)
        self.assertEqual(r.status_code, 400)
        self.assertIn('겹칩니다', r.json()['error'])

    def test_out_of_rack_rejected(self):
        r = self.add('a', 42, 2)
        self.assertEqual(r.status_code, 400)
        self.assertIn('42U', r.json()['error'])

    def test_duplicate_hostname_rejected_case_insensitive(self):
        self.add('web01', 1)
        r = self.add('WEB01', 5)
        self.assertEqual(r.status_code, 400)

    def test_update_can_keep_own_position(self):
        sid = self.add('a', 10, 2).json()['id']
        r = self.put(f'/api/server/update/{sid}/', {'start_u': 11, 'size_u': 2})
        self.assertEqual(r.status_code, 200)

    def test_update_into_other_server_rejected(self):
        self.add('a', 10, 2)
        sid = self.add('b', 20).json()['id']
        r = self.put(f'/api/server/update/{sid}/', {'start_u': 11})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(ServerAsset.objects.get(id=sid).start_u, 20)

    def test_missing_object_returns_json_404(self):
        r = self.put('/api/server/update/9999/', {'start_u': 1})
        self.assertEqual(r.status_code, 404)
        self.assertIn('error', r.json())

    def test_invalid_ip_rejected(self):
        r = self.add('a', 1, specs={'public_ip': '999.1.1.1'})
        self.assertEqual(r.status_code, 400)

    def test_rack_cannot_shrink_below_servers(self):
        self.add('a', 40, 2)
        r = self.put(f'/api/rack/update/{self.rack.id}/', {'total_u_space': 40})
        self.assertEqual(r.status_code, 400)


class OsVersionTest(BaseTest):
    def test_os_version_from_specs_saved_to_field(self):
        sid = self.add('a', 1, specs={'os_version': 'Ubuntu 22.04'}).json()['id']
        s = ServerAsset.objects.get(id=sid)
        self.assertEqual(s.os_version, 'Ubuntu 22.04')
        self.put(f'/api/server/update/{sid}/', {'specs': {'os_version': 'RHEL 9'}})
        s.refresh_from_db()
        self.assertEqual((s.os_version, s.specs['os_version']), ('RHEL 9', 'RHEL 9'))


class AdminDeleteTest(BaseTest):
    def test_delete_requires_admin_credentials(self):
        sid = self.add('a', 1).json()['id']
        url = f'/api/server/delete/{sid}/'
        self.assertEqual(self.delete(url, admin=None).status_code, 403)
        self.assertEqual(self.delete(url, admin=('boss', 'wrong')).status_code, 403)
        r = self.delete(url, admin=('admin', 'pw'))  # 비밀번호는 맞지만 관리자 아님
        self.assertEqual(r.status_code, 403)
        self.assertIn('관리자 권한', r.json()['error'])
        self.assertTrue(ServerAsset.objects.filter(id=sid).exists())
        r = self.delete(url)
        self.assertEqual((r.status_code, r.json()['approved_by']), (200, 'boss'))
        self.assertFalse(ServerAsset.objects.filter(id=sid).exists())

    def test_rack_building_campus_delete_removes_servers(self):
        self.add('a', 1); self.add('b', 5)
        r = self.delete(f'/api/rack/delete/{self.rack.id}/')
        self.assertEqual((r.status_code, r.json()['deleted_servers']), (200, 2))
        self.assertEqual(ServerAsset.objects.count(), 0)  # 미실장으로 남지 않음
        rack2 = Rack.objects.create(building=self.building, name='R2')
        ServerAsset.objects.create(rack=rack2, hostname='c', model_name='m', start_u=1)
        self.assertEqual(self.delete(f'/api/campus/delete/{self.campus.id}/').json()['deleted_servers'], 1)
        self.assertEqual((Campus.objects.count(), Building.objects.count(), Rack.objects.count(), ServerAsset.objects.count()), (0, 0, 0, 0))

    def test_wrong_password_does_not_delete_campus(self):
        self.add('a', 1)
        self.assertEqual(self.delete(f'/api/campus/delete/{self.campus.id}/', admin=('boss', 'x')).status_code, 403)
        self.assertEqual(ServerAsset.objects.count(), 1)

    def test_lockout_after_repeated_failures(self):
        from django.core.cache import cache
        cache.clear()
        url = f'/api/rack/delete/{self.rack.id}/'
        for _ in range(5):
            self.delete(url, admin=('boss', 'x'))
        r = self.delete(url)  # 맞는 비밀번호도 잠시 막힘
        self.assertEqual(r.status_code, 403)
        self.assertIn('5분', r.json()['error'])
        cache.clear()

    def test_pm_record_delete_needs_no_password(self):
        a = FieldAsset.objects.create(hostname='x')
        rec = PMRecord.objects.create(asset=a, pm_date='2026-11-01')
        self.assertEqual(self.delete(f'/api/field-assets/pm/delete/{rec.id}/', admin=None).status_code, 200)


class CsvImportTest(BaseTest):
    HEADER = 'hostname,model_name,status,start_u,size_u,power_w,public_lan,private_lan,public_ip,virtual_ip,private_ip,mgmt_ip,os_version\n'

    def test_preview_does_not_save(self):
        r = self.upload(self.HEADER + 'a,R660,OPER,1,1,800,2,2,1.1.1.1,,10.0.0.1,10.9.0.1,Ubuntu\n')
        self.assertEqual(r.json()['valid'], 1)
        self.assertEqual(ServerAsset.objects.count(), 0)

    def test_commit_saves_all_fields(self):
        r = self.upload(self.HEADER + 'a,R660,OPER,1,1,800W,2,4,"1.1.1.1, 1.1.1.2",2.2.2.2;2.2.2.3,10.0.0.1,10.9.0.1,Ubuntu 22.04\n', 'commit')
        self.assertEqual(r.json()['created'], 1)
        s = ServerAsset.objects.get(hostname='a')
        self.assertEqual(s.specs['power_w'], '800')
        self.assertEqual(s.specs['public_lan'], '2')
        self.assertEqual(s.specs['private_lan'], '4')
        self.assertEqual(s.specs['public_ip'], '1.1.1.1, 1.1.1.2')
        self.assertEqual(s.specs['virtual_ip'], '2.2.2.2, 2.2.2.3')
        self.assertEqual(s.os_version, 'Ubuntu 22.04')

    def test_errors_reported_and_only_valid_rows_saved(self):
        csv = self.HEADER + (
            'ok1,R660,OPER,1,1,,,,,,,,\n'
            'dup,R660,OPER,1,1,,,,,,,,\n'        # ok1과 U 겹침
            'ok1,R660,OPER,5,1,,,,,,,,\n'        # 파일 안 호스트명 중복
            'bad,R660,XXX,10,1,,,,,,,,\n'        # 상태값 오류
            'tall,R660,OPER,42,2,,,,,,,,\n'      # 랙 초과
            'nou,R660,OPER,,1,,,,,,,,\n'         # start_u 없음
            'ip,R660,OPER,20,1,,,,999.0.0.1,,,,\n'  # IP 오류
            'ok2,R760,운영,30,,,,,,,,,\n'         # 한글 상태 + size 추정
        )
        r = self.upload(csv, 'commit').json()
        self.assertEqual((r['total'], r['valid'], r['created']), (8, 2, 2))
        self.assertEqual(sorted(ServerAsset.objects.values_list('hostname', flat=True)), ['ok1', 'ok2'])
        ok2 = ServerAsset.objects.get(hostname='ok2')
        self.assertEqual((ok2.status, ok2.size_u), ('OPER', 2))
        for row in r['rows'][1:7]:
            self.assertTrue(row['errors'], row)

    def test_existing_hostname_skipped(self):
        self.add('a', 30)
        r = self.upload(self.HEADER + 'a,R660,OPER,1,1,,,,,,,,\n', 'commit').json()
        self.assertEqual(r['created'], 0)

    def test_duplicate_ip_is_warning(self):
        self.add('a', 30, specs={'private_ip': '10.0.0.1'})
        r = self.upload(self.HEADER + 'b,R660,OPER,1,1,,,,,,10.0.0.1,,\n').json()
        self.assertEqual(r['valid'], 1)
        self.assertTrue(r['rows'][0]['warnings'])

    def test_old_template_and_korean_headers(self):
        old = 'hostname,model_name,status,start_u,size_u,power_w,public_ip,private_ip,mgmt_ip\nx,R660,OPER,1,1,800,,,\n'
        self.assertEqual(self.upload(old).json()['valid'], 1)
        ko = '호스트명,모델명,상태,시작U,전력\ny,R660,운영,3,500\n'
        self.assertEqual(self.upload(ko).json()['valid'], 1)

    def test_cp949_file(self):
        text = '호스트명,모델명,시작U,설명\nz,R660,1,웹서버\n'
        f = SimpleUploadedFile('a.csv', text.encode('cp949'), content_type='text/csv')
        r = self.c.post('/api/server/import/', {'rack_id': self.rack.id, 'mode': 'commit', 'file': f},
                        HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.json()['created'], 1)
        self.assertEqual(ServerAsset.objects.get(hostname='z').description, '웹서버')

    def test_template_download_can_be_imported(self):
        tpl = self.c.get('/api/server/import/template/').content.decode('utf-8-sig')
        r = self.upload(tpl).json()
        self.assertEqual(r['valid'], 1, r)


class SiteDataTest(BaseTest):
    def test_site_data_query_count_is_constant(self):
        for i in range(5):
            r = Rack.objects.create(building=self.building, name=f'R{i}')
            ServerAsset.objects.create(rack=r, hostname=f'h{i}', model_name='m', start_u=1)
        with self.assertNumQueries(6):  # 세션 + 사용자 + 4개 조회
            self.c.get('/api/site-data/')


class FieldAssetTest(BaseTest):
    CSV = ('monday ID,Hostname,그룹(현장/제품),단지,제품명,상태,Model,S/N,IPMI IP,Public IP,Private IP,IPMI 상태,'
           'PM 날짜,PM 상태,워런티 종료,CPU,Memory,Network,DISK,Fans,Cache Battery,비고\n'
           '111,ControlPC,1L DM,Foundry,DM,가동,DL20 Gen10,SN1,100.100.110.1,12.0.0.1,100.100.100.1,접속 가능,2026-03-16,완료,,정상,정상,정상,Fault,정상,정상,디스크 교체\n'
           '222,ControlPC,S5 DAQ,Memory,DAQ,확인 필요,,,,,100.100.100.1,접속 불가,,,,,,,,,,\n')

    def upload_field(self, text, mode='commit'):
        f = SimpleUploadedFile('pm.csv', text.encode('utf-8-sig'), content_type='text/csv')
        return self.c.post('/api/field-assets/import/', {'file': f, 'mode': mode}, HTTP_X_CSRFTOKEN=self.token)

    def test_import_allows_same_hostname_and_ip_across_sites(self):
        r = self.upload_field(self.CSV).json()
        self.assertEqual((r['created'], r['updated'], len(r['errors'])), (2, 0, 0))
        a = FieldAsset.objects.get(monday_item_id='111')
        self.assertEqual(a.health['disk'], 'Fault')
        self.assertEqual(str(a.pm_date), '2026-03-16')
        self.assertIsNone(a.warranty_end)

    def test_reimport_updates_by_monday_id(self):
        self.upload_field(self.CSV)
        r = self.upload_field(self.CSV.replace('확인 필요', '가동')).json()
        self.assertEqual((r['created'], r['updated']), (0, 2))
        self.assertEqual(FieldAsset.objects.count(), 2)
        self.assertEqual(FieldAsset.objects.get(monday_item_id='222').status, '가동')

    def test_preview_does_not_save(self):
        r = self.upload_field(self.CSV, mode='preview').json()
        self.assertEqual(r['created'], 2)
        self.assertEqual(FieldAsset.objects.count(), 0)

    def test_bad_date_reported(self):
        r = self.upload_field(self.CSV.replace('2026-03-16', '3월16일')).json()
        self.assertEqual(len(r['errors']), 1)
        self.assertEqual(r['created'], 1)

    def test_list_requires_login_and_returns_items(self):
        self.upload_field(self.CSV)
        data = self.c.get('/api/field-assets/').json()
        self.assertEqual(len(data['items']), 2)
        self.assertIsNotNone(data['last_imported_at'])
        self.assertEqual(Client().get('/api/field-assets/').status_code, 401)

    def test_field_assets_do_not_appear_in_rack_data(self):
        self.upload_field(self.CSV)
        self.assertNotIn('ControlPC', self.c.get('/api/site-data/').content.decode())


class FieldAssetEditTest(FieldAssetTest):
    def test_add_and_edit_asset(self):
        r = self.post('/api/field-assets/add/', {'hostname': 'NEW-01', 'site_group': 'P4 DM', 'status': '가동',
                                                 'ipmi_ip': '10.0.0.5', 'health': {'disk': '정상'}})
        self.assertEqual(r.status_code, 200, r.content)
        a = FieldAsset.objects.get(hostname='NEW-01')
        self.assertTrue(a.locally_modified)
        self.assertIsNone(a.monday_item_id)
        r = self.put(f'/api/field-assets/update/{a.id}/', {'status': 'Parts 교체 필요', 'note': '팬 교체 예정'})
        a.refresh_from_db()
        self.assertEqual((a.status, a.note, a.ipmi_ip), ('Parts 교체 필요', '팬 교체 예정', '10.0.0.5'))

    def test_edit_validation(self):
        self.upload_field(self.CSV)
        a = FieldAsset.objects.get(monday_item_id='111')
        self.assertEqual(self.put(f'/api/field-assets/update/{a.id}/', {'hostname': ''}).status_code, 400)
        self.assertEqual(self.put(f'/api/field-assets/update/{a.id}/', {'status': '아무거나'}).status_code, 400)
        self.assertEqual(self.put(f'/api/field-assets/update/{a.id}/', {'public_ip': '999.1.1.1'}).status_code, 400)
        self.assertEqual(self.put(f'/api/field-assets/update/{a.id}/', {'pm_date': '내일'}).status_code, 400)
        # monday에서 온 값을 그대로 다시 보내는 건 허용 (형식 검사는 바뀐 값만)
        self.assertEqual(self.put(f'/api/field-assets/update/{a.id}/', {'public_ip': a.public_ip, 'note': 'x'}).status_code, 200)

    def test_reimport_keeps_local_edits(self):
        self.upload_field(self.CSV)
        a = FieldAsset.objects.get(monday_item_id='111')
        self.put(f'/api/field-assets/update/{a.id}/', {'status': '폐기'})
        r = self.upload_field(self.CSV).json()
        self.assertEqual((r['updated'], r['kept']), (1, 1))
        a.refresh_from_db()
        self.assertEqual(a.status, '폐기')

    def test_pm_record_updates_asset_with_latest(self):
        self.upload_field(self.CSV)
        a = FieldAsset.objects.get(monday_item_id='111')
        url = f'/api/field-assets/{a.id}/pm/'
        r = self.post(url, {'pm_date': '2026-11-01', 'pm_status': '확인 필요',
                            'health': {'disk': 'Fault', 'fans': '정상'}, 'note': '디스크 경고'})
        self.assertEqual(r.status_code, 200, r.content)
        rec = r.json()['records'][0]
        self.assertEqual((rec['worker'], rec['created_by']), ('admin', 'admin'))
        # 더 예전 날짜의 기록을 추가해도 최신 기록 기준 유지
        self.post(url, {'pm_date': '2025-01-01', 'pm_status': '완료'})
        a.refresh_from_db()
        self.assertEqual((str(a.pm_date), a.pm_status, a.health['disk']), ('2026-11-01', '확인 필요', 'Fault'))
        self.assertTrue(a.locally_modified)
        # 최신 기록을 지우면 그다음 기록이 반영됨
        latest_id = PMRecord.objects.get(pm_date='2026-11-01').id
        self.delete(f'/api/field-assets/pm/delete/{latest_id}/')
        a.refresh_from_db()
        self.assertEqual((str(a.pm_date), a.pm_status), ('2025-01-01', '완료'))

    def test_pm_record_validation(self):
        self.upload_field(self.CSV)
        a = FieldAsset.objects.get(monday_item_id='111')
        url = f'/api/field-assets/{a.id}/pm/'
        self.assertEqual(self.post(url, {'pm_status': '완료'}).status_code, 400)
        self.assertEqual(self.post(url, {'pm_date': '2026-11-01', 'pm_status': '대충'}).status_code, 400)
        self.assertEqual(self.post(url, {'pm_date': '2026-11-01', 'health': {'cpu': '고장'}}).status_code, 400)

    def test_delete_asset_removes_records(self):
        self.upload_field(self.CSV)
        a = FieldAsset.objects.get(monday_item_id='111')
        self.post(f'/api/field-assets/{a.id}/pm/', {'pm_date': '2026-11-01'})
        self.assertEqual(self.delete(f'/api/field-assets/delete/{a.id}/').status_code, 200)
        self.assertEqual(PMRecord.objects.count(), 0)


class AutoPlaceTest(BaseTest):
    def setUp(self):
        super().setUp()
        mk = lambda **kw: FieldAsset.objects.create(**{'complex': 'Memory', 'product': 'DM', 'status': '가동', **kw})
        mk(hostname='P1D-DBA', site_group='P1D DM', model_name='DL380 Gen9', ipmi_ip='100.100.110.1', serial_number='SN1')
        mk(hostname='ControlPC', site_group='P1D DM', model_name='DL20 Gen10', public_ip='10.1.1.1(2)')
        mk(hostname='ControlPC', site_group='P2D DM', status='Parts 교체 필요')
        mk(hostname='ControlPC', site_group='P2D DM')  # 같은 현장에 같은 이름
        mk(hostname='Pure Storage', site_group='P1D MiDEWS', product='MiDEWS', status='')

    def test_site_from_group(self):
        from .services import site_from_group
        self.assertEqual(site_from_group('P1D MiDEWS'), 'P1D')
        self.assertEqual(site_from_group('1L , 2L ,6L DM'), '1L, 2L, 6L')
        self.assertEqual(site_from_group('P4  DMM 25'), 'P4')
        self.assertEqual(site_from_group('천안WP(C3) DAQ'), '천안WP(C3)')
        self.assertEqual(site_from_group('S5 MI-MCA'), 'S5')

    def test_place_creates_topology_and_servers(self):
        from .services import place_field_assets
        r = place_field_assets()
        self.assertEqual(r['placed'], 5)
        p1d = Building.objects.get(campus__name='Memory', name='P1D')
        dm = Rack.objects.get(building=p1d, name='DM-RACK-01')
        servers = list(dm.servers.order_by('start_u'))
        self.assertEqual([(s.hostname, s.start_u, s.size_u) for s in servers], [('ControlPC', 1, 1), ('P1D-DBA', 2, 2)])
        dba = servers[1]
        self.assertEqual((dba.status, dba.specs['mgmt_ip'], dba.specs['serial_number']), ('OPER', '100.100.110.1', 'SN1'))
        # 잘못된 IP는 비우고 설명에 원래 값
        self.assertEqual(servers[0].specs['public_ip'], '')
        self.assertIn('10.1.1.1(2)', servers[0].description)
        # 다른 현장의 같은 이름은 그대로, 같은 현장 중복만 번호
        p2d_names = sorted(ServerAsset.objects.filter(rack__building__name='P2D').values_list('hostname', flat=True))
        self.assertEqual(p2d_names, ['ControlPC', 'ControlPC (2)'])
        self.assertEqual(ServerAsset.objects.get(hostname='Pure Storage').specs['asset_type'], 'storage')
        self.assertEqual(ServerAsset.objects.get(hostname='Pure Storage').status, 'WAIT')

    def test_place_is_idempotent_and_dry_run(self):
        from .services import place_field_assets
        self.assertEqual(place_field_assets(dry_run=True)['placed'], 5)
        self.assertEqual(ServerAsset.objects.count(), 0)
        place_field_assets()
        r = place_field_assets()
        self.assertEqual((r['placed'], r['skipped_already']), (0, 5))
        self.assertEqual(ServerAsset.objects.count(), 5)

    def test_rack_overflow_creates_next_rack(self):
        from .services import place_field_assets
        for i in range(25):
            FieldAsset.objects.create(hostname=f'DB{i:02d}', site_group='P9 DM', complex='Memory', product='DM', model_name='DL380 Gen9')
        place_field_assets()
        racks = Rack.objects.filter(building__name='P9').order_by('name')
        self.assertEqual([r.name for r in racks], ['DM-RACK-01', 'DM-RACK-02'])
        self.assertEqual(racks[0].servers.count(), 20)  # 2U x 20 = 40U

    def test_placed_server_can_be_edited_and_moved(self):
        from .services import place_field_assets
        place_field_assets()
        s = ServerAsset.objects.get(hostname='P1D-DBA')
        r = self.put(f'/api/server/update/{s.id}/', {'start_u': 30})
        self.assertEqual(r.status_code, 200, r.content)

    def test_same_hostname_allowed_in_other_building(self):
        self.add('ControlPC', 1)
        other = Building.objects.create(campus=self.campus, name='S2')
        rack2 = Rack.objects.create(building=other, name='R02')
        r = self.post('/api/server/add/', {'rack_id': rack2.id, 'hostname': 'ControlPC', 'start_u': 1})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.add('controlpc', 5).status_code, 400)  # 같은 건물은 여전히 막음


class FieldCsvRegisterTest(FieldAssetTest):
    NO_ID = ('Hostname,그룹(현장/제품),단지,제품명,상태,PM 날짜,DISK\n'
             'NEW-DB-A,P9 DM,Memory,DM,가동,2026-11-09,정상\n'
             'ControlPC,P9 DM,Memory,DM,가동,,\n'
             'NEW-DB-A,P9 DM,Memory,DM,가동,,\n')     # 파일 안 중복

    def test_register_without_monday_id_and_dedupe(self):
        r = self.upload_field(self.NO_ID).json()
        self.assertEqual((r['created'], len(r['duplicates'])), (2, 1))
        self.assertIn('파일 안 2행', r['duplicates'][0]['reason'])
        a = FieldAsset.objects.get(hostname='NEW-DB-A')
        self.assertTrue(a.locally_modified)
        self.assertIsNone(a.monday_item_id)
        # 같은 파일을 다시 올려도 늘어나지 않음
        r = self.upload_field(self.NO_ID).json()
        self.assertEqual((r['created'], len(r['duplicates'])), (0, 3))
        self.assertEqual(FieldAsset.objects.filter(hostname='NEW-DB-A').count(), 1)

    def test_same_hostname_other_site_is_allowed(self):
        self.upload_field(self.CSV)  # ControlPC @ 1L DM, S5 DAQ
        r = self.upload_field(self.NO_ID).json()
        self.assertEqual(r['created'], 2)  # P9 DM 의 ControlPC 는 다른 현장이라 추가됨

    def test_duplicate_match_ignores_case_and_spaces(self):
        self.upload_field(self.NO_ID)
        r = self.upload_field('Hostname,그룹(현장/제품)\nnew-db-a,P9  DM\n').json()
        self.assertEqual((r['created'], len(r['duplicates'])), (0, 1))

    def test_invalid_values_reported(self):
        r = self.upload_field('Hostname,상태,IPMI 상태,PM 상태,DISK,PM 날짜\n'
                              'A,가동중,,,,\nB,,연결됨,,,\nC,,,끝,,\nD,,,,고장,\nE,,,,,어제\nF,가동,,,,\n').json()
        self.assertEqual((r['created'], len(r['errors'])), (1, 5))

    def test_template_can_be_imported(self):
        tpl = self.c.get('/api/field-assets/import/template/').content.decode('utf-8-sig')
        r = self.upload_field(tpl).json()
        self.assertEqual((r['created'], len(r['errors'])), (1, 0), r)


class FieldRackSyncTest(AutoPlaceTest):
    def test_place_via_api_preview_and_commit(self):
        r = self.post('/api/field-assets/place/', {'mode': 'preview'}).json()
        self.assertEqual(r['placed'], 5)
        self.assertEqual(ServerAsset.objects.count(), 0)
        self.assertEqual(self.c.get('/api/field-assets/').json()['unplaced'], 5)
        self.assertEqual(self.post('/api/field-assets/place/', {}).json()['placed'], 5)
        data = self.c.get('/api/field-assets/').json()
        self.assertEqual(data['unplaced'], 0)
        dba = next(i for i in data['items'] if i['hostname'] == 'P1D-DBA')
        self.assertEqual((dba['rack']['path'], dba['rack']['u']), ('Memory > P1D > DM-RACK-01', 'U2~U3'))

    def test_new_asset_then_button_places_only_new(self):
        self.post('/api/field-assets/place/', {})
        self.post('/api/field-assets/add/', {'hostname': 'P1D-NEW', 'site_group': 'P1D DM', 'complex': 'Memory', 'product': 'DM'})
        r = self.post('/api/field-assets/place/', {}).json()
        self.assertEqual((r['placed'], r['racks_created']), (1, 0))
        self.assertEqual(ServerAsset.objects.get(hostname='P1D-NEW').start_u, 4)  # 기존 장비 다음 U

    def test_edit_field_asset_syncs_rack_server(self):
        self.post('/api/field-assets/place/', {})
        a = FieldAsset.objects.get(hostname='P1D-DBA')
        s = ServerAsset.objects.get(hostname='P1D-DBA')
        self.put(f'/api/server/update/{s.id}/', {'start_u': 20, 'specs': {**s.specs, 'power_w': '800'}})
        r = self.put(f'/api/field-assets/update/{a.id}/', {
            'hostname': 'P1D-DBA-NEW', 'status': 'Parts 교체 필요', 'serial_number': 'SN9',
            'ipmi_ip': '100.100.110.9', 'model_name': 'DL360 Gen11'})
        self.assertEqual(r.status_code, 200, r.content)
        s.refresh_from_db()
        self.assertEqual((s.hostname, s.status, s.model_name), ('P1D-DBA-NEW', 'MAINT', 'DL360 Gen11'))
        self.assertEqual((s.specs['serial_number'], s.specs['mgmt_ip']), ('SN9', '100.100.110.9'))
        # 랙에서만 관리하는 값은 그대로
        self.assertEqual((s.start_u, s.specs['power_w']), (20, '800'))

    def test_renamed_duplicate_keeps_suffix(self):
        self.post('/api/field-assets/place/', {})
        dup = ServerAsset.objects.get(hostname='ControlPC (2)')
        a = FieldAsset.objects.get(id=dup.specs['field_asset_id'])
        self.put(f'/api/field-assets/update/{a.id}/', {'status': '폐기'})
        dup.refresh_from_db()
        self.assertEqual((dup.hostname, dup.status), ('ControlPC (2)', 'IDLE'))

    def test_csv_reimport_syncs_rack_server(self):
        a = FieldAsset.objects.get(hostname='P1D-DBA')
        a.monday_item_id = '999'; a.save()
        self.post('/api/field-assets/place/', {})
        csv = 'monday ID,Hostname,그룹(현장/제품),단지,제품명,상태\n999,P1D-DBA,P1D DM,Memory,DM,사용불가\n'
        f = SimpleUploadedFile('a.csv', csv.encode('utf-8-sig'), content_type='text/csv')
        self.c.post('/api/field-assets/import/', {'file': f}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(ServerAsset.objects.get(hostname='P1D-DBA').status, 'MAINT')


class FieldAssetBulkTest(BaseTest):
    def setUp(self):
        super().setUp()
        mk = lambda h, **kw: FieldAsset.objects.create(hostname=h, site_group='P1D DM', status='가동', **kw)
        self.a = mk('BULK-1', health={'cpu': '정상', 'disk': 'Fault'})
        self.b = mk('BULK-2', health={'cpu': 'Fault', 'disk': '정상'})
        self.c3 = mk('BULK-3')

    def test_bulk_pm_record(self):
        r = self.post('/api/field-assets/bulk/', {'ids': [self.a.id, self.b.id], 'pm': {
            'pm_date': '2026-11-17', 'pm_status': '완료', 'worker': '홍길동', 'note': '정기 PM',
            'health': {'cpu': '정상', 'disk': ''}}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['updated'], 2)
        for asset, disk in ((self.a, 'Fault'), (self.b, '정상')):
            asset.refresh_from_db()
            self.assertEqual(str(asset.pm_date), '2026-11-17')
            self.assertEqual(asset.health['cpu'], '정상')      # 고른 부품은 바뀌고
            self.assertEqual(asset.health['disk'], disk)       # 안 고른 부품은 장비마다 그대로
            self.assertEqual(asset.pm_records.get().worker, '홍길동')
        self.c3.refresh_from_db()
        self.assertIsNone(self.c3.pm_date)

    def test_bulk_fields(self):
        r = self.post('/api/field-assets/bulk/', {'ids': [self.a.id, self.c3.id],
                                                  'fields': {'status': 'Parts 교체 필요', 'warranty_end': '2027-12-31'}})
        self.assertEqual(r.status_code, 200, r.content)
        self.a.refresh_from_db(); self.b.refresh_from_db()
        self.assertEqual((self.a.status, str(self.a.warranty_end), self.a.locally_modified),
                         ('Parts 교체 필요', '2027-12-31', True))
        self.assertEqual(self.b.status, '가동')

    def test_bulk_validation_is_all_or_nothing(self):
        url = '/api/field-assets/bulk/'
        self.assertEqual(self.post(url, {'ids': [], 'fields': {'status': '가동'}}).status_code, 400)
        self.assertEqual(self.post(url, {'ids': [self.a.id]}).status_code, 400)
        self.assertEqual(self.post(url, {'ids': [self.a.id], 'fields': {'hostname': 'X'}}).status_code, 400)
        self.assertEqual(self.post(url, {'ids': [self.a.id], 'fields': {'status': '아무거나'}}).status_code, 400)
        self.assertEqual(self.post(url, {'ids': [self.a.id, 99999], 'fields': {'status': '폐기'}}).status_code, 400)
        self.assertEqual(self.post(url, {'ids': [self.a.id], 'pm': {'pm_date': ''}}).status_code, 400)
        self.assertEqual(self.post(url, {'ids': [self.a.id], 'pm': {'pm_date': '2026-11-17', 'health': {'cpu': '몰라'}}}).status_code, 400)
        self.a.refresh_from_db()
        self.assertEqual(self.a.status, '가동')
        self.assertFalse(PMRecord.objects.exists())


    def test_bulk_per_asset_hostname(self):
        """장비별 표에서 호스트명도 줄마다 고쳐 저장 (2026-12-24 강민수)"""
        url = '/api/field-assets/bulk/'
        r = self.post(url, {'ids': [self.a.id, self.b.id], 'per_asset': {
            str(self.a.id): {'hostname': ' NEW-1 ', 'ipmi_ip': '10.0.0.11', 'public_ip': '192.168.1.11'},
            str(self.b.id): {'hostname': 'NEW-2', 'status': '확인 필요', 'private_ip': '172.16.0.12'}}})
        self.assertEqual(r.status_code, 200, r.content)
        self.a.refresh_from_db(); self.b.refresh_from_db()
        self.assertEqual((self.a.hostname, self.b.hostname, self.b.status), ('NEW-1', 'NEW-2', '확인 필요'))
        self.assertEqual((self.a.ipmi_ip, self.a.public_ip, self.b.private_ip), ('10.0.0.11', '192.168.1.11', '172.16.0.12'))
        self.assertTrue(self.a.locally_modified)
        # 빈 이름 · 한 번에 같은 이름 두 대 → 전부 취소
        self.assertEqual(self.post(url, {'ids': [self.a.id], 'per_asset': {str(self.a.id): {'hostname': ' '}}}).status_code, 400)
        r = self.post(url, {'ids': [self.a.id, self.b.id], 'per_asset': {
            str(self.a.id): {'hostname': 'SAME'}, str(self.b.id): {'hostname': 'same'}}})
        self.assertEqual(r.status_code, 400)
        self.a.refresh_from_db()
        self.assertEqual(self.a.hostname, 'NEW-1')

    def test_bulk_hostname_follows_rack(self):
        """랙에 있는 장비면 사이트 현황 랙 장비 이름도 같이 바뀜"""
        from .services import ensure_field_asset
        c = Campus.objects.create(name='BH캠'); b = Building.objects.create(campus=c, name='BH동')
        rack = Rack.objects.create(building=b, name='BH-R1')
        srv = ServerAsset.objects.create(rack=rack, hostname='RK-OLD', start_u=1, size_u=1, status='ACTIVE')
        fa = ensure_field_asset(srv)[1]
        r = self.post('/api/field-assets/bulk/', {'ids': [fa.id], 'per_asset': {str(fa.id): {'hostname': 'RK-NEW'}}})
        self.assertEqual(r.status_code, 200, r.content)
        srv.refresh_from_db()
        self.assertEqual(srv.hostname, 'RK-NEW')


class SidebarLayoutTest(BaseTest):
    def test_save_and_reset(self):
        self.assertIsNone(self.c.get('/api/me/sidebar/').json()['layout'])
        layout = {'groups': [{'name': ' 현장 ', 'items': ['field', 'incidents', 'field']}, {'name': '문서', 'items': ['reviews']}]}
        r = self.put('/api/me/sidebar/', {'layout': layout})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['layout']['groups'][0], {'name': '현장', 'items': ['field', 'incidents']})
        self.assertEqual(self.c.get('/api/me/sidebar/').json()['layout']['groups'][1]['name'], '문서')
        self.assertEqual(self.put('/api/me/sidebar/', {'layout': {'groups': 'x'}}).status_code, 400)
        r = self.c.delete('/api/me/sidebar/', HTTP_X_CSRFTOKEN=self.token)
        self.assertIsNone(r.json()['layout'])
        self.assertEqual(Client().get('/api/me/sidebar/').status_code, 401)

    def test_missing_table_message(self):
        from unittest import mock
        from django.db.utils import OperationalError
        with mock.patch('assets.views.UserSetting.objects') as m:
            m.update_or_create.side_effect = OperationalError('no such table')
            r = self.put('/api/me/sidebar/', {'layout': {'groups': []}})
        self.assertEqual(r.status_code, 503)
        self.assertIn('migrate', r.json()['error'])


class HistoryTimeTest(BaseTest):
    """장비 변경 이력 시각은 UTC가 아니라 한국 시간으로 보여야 한다."""

    def test_history_date_is_kst(self):
        import datetime
        from django.utils import timezone
        s = ServerAsset.objects.create(rack=self.rack, hostname='h1', model_name='R660', start_u=1)
        h = s.history.first()
        h.history_date = datetime.datetime(2026, 12, 3, 3, 0, tzinfo=datetime.timezone.utc)  # = 12:00 KST
        h.save()
        r = self.c.get(f'/api/server/history/{s.id}/')
        self.assertEqual(r.json()[0]['date'], '2026-12-03 12:00:00')


class SerialIpColumnTest(BaseTest):
    """2026-12-08 DB 재설계: S/N·IP·현장 장비 연결을 specs JSON에서 칸으로"""

    def test_specs_values_go_to_columns(self):
        r = self.add('a', 1, specs={'serial_number': ' SN-1 ', 'mgmt_ip': '10.0.0.1', 'public_ip': '1.1.1.1; 1.1.1.2'})
        self.assertEqual(r.status_code, 200)
        s = ServerAsset.objects.get(hostname='a')
        self.assertEqual((s.serial_number, s.mgmt_ip, s.public_ip), ('SN-1', '10.0.0.1', '1.1.1.1, 1.1.1.2'))
        # 화면 호환: specs에도 같은 값
        self.assertEqual(s.specs['serial_number'], 'SN-1')
        self.assertEqual(r.json()['serial_number'], 'SN-1')

    def test_column_write_updates_specs(self):
        s = ServerAsset.objects.create(rack=self.rack, hostname='b', model_name='R660', start_u=2, specs={'serial_number': 'OLD'})
        s = ServerAsset.objects.get(id=s.id)
        s.serial_number = 'NEW'
        s.save()
        s.refresh_from_db()
        self.assertEqual((s.serial_number, s.specs['serial_number']), ('NEW', 'NEW'))

    def test_empty_serial_allowed_many_times(self):
        self.assertEqual(self.add('a', 1, specs={'serial_number': ''}).status_code, 200)
        self.assertEqual(self.add('b', 2, specs={}).status_code, 200)
        self.assertEqual(ServerAsset.objects.filter(serial_number__isnull=True).count(), 2)

    def test_duplicate_serial_blocked(self):
        self.assertEqual(self.add('a', 1, specs={'serial_number': 'SN-1'}).status_code, 200)
        r = self.add('b', 2, specs={'serial_number': 'sn-1'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('S/N', r.json()['error'])
        a = ServerAsset.objects.get(hostname='a')
        # 자기 자신은 그대로 저장 가능
        self.assertEqual(self.put(f'/api/server/update/{a.id}/', {'specs': {'serial_number': 'SN-1'}}).status_code, 200)

    def test_duplicate_ip_warns_but_saves(self):
        self.add('a', 1, specs={'private_ip': '10.0.0.5'})
        r = self.add('b', 2, specs={'private_ip': '10.0.0.5'})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(any('10.0.0.5' in w for w in r.json()['warnings']))

    def test_csv_duplicate_serial_is_error(self):
        self.add('a', 1, specs={'serial_number': 'SN-9'})
        head = 'hostname,model_name,start_u,size_u,serial_number\n'
        res = self.upload(head + 'x,R660,5,1,SN-9\ny,R660,6,1,SN-7\nz,R660,7,1,SN-7\n').json()['rows']
        self.assertIn('S/N', res[0]['errors'][0])
        self.assertEqual(res[1]['errors'], [])
        self.assertIn('S/N', res[2]['errors'][0])

    def test_field_asset_link_column(self):
        fa = FieldAsset.objects.create(hostname='P1-DB', site_group='P1 DM', serial_number='FSN')
        s = ServerAsset.objects.create(rack=self.rack, hostname='c', model_name='R660', start_u=3,
                                       specs={'field_asset_id': fa.id})
        self.assertEqual(s.field_asset_id, fa.id)
        # 없는 현장 장비 번호는 연결하지 않음
        s2 = ServerAsset.objects.create(rack=self.rack, hostname='d', model_name='R660', start_u=4,
                                        specs={'field_asset_id': 99999})
        self.assertIsNone(s2.field_asset_id)


class BadFileGuardTest(FieldAssetTest):
    """엑셀(.xlsx) 같은 바이너리 파일이나 깨진 글자가 장비로 들어가지 않게 막는다 (2026-10-28 쓰레기 장비 43대 재발 방지)."""

    def xlsx_bytes(self):
        import io
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(['hostname', 'model_name', 'start_u'])
        ws.append(['web01', 'R660', 1])
        b = io.BytesIO()
        wb.save(b)
        return b.getvalue()

    def post_file(self, url, raw, name='a.csv', **extra):
        f = SimpleUploadedFile(name, raw, content_type='text/csv')
        return self.c.post(url, {'file': f, 'mode': 'commit', **extra}, HTTP_X_CSRFTOKEN=self.token)

    def test_xlsx_rejected_with_clear_message(self):
        for url, extra in (('/api/server/import/', {'rack_id': self.rack.id}), ('/api/field-assets/import/', {})):
            r = self.post_file(url, self.xlsx_bytes(), name='list.xlsx', **extra)
            self.assertEqual(r.status_code, 400, url)
            self.assertIn('CSV', r.json()['error'])
            self.assertIn('엑셀', r.json()['error'])
        self.assertEqual(ServerAsset.objects.count(), 0)
        self.assertEqual(FieldAsset.objects.count(), 0)

    def test_other_binary_and_nul_rejected(self):
        for raw in (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 50,   # 옛 엑셀 .xls
                    b'%PDF-1.7\n...',
                    b'hostname,start_u\nab\x00cd,1\n'):
            r = self.post_file('/api/server/import/', raw, rack_id=self.rack.id)
            self.assertEqual(r.status_code, 400, raw[:10])
        self.assertEqual(ServerAsset.objects.count(), 0)

    def test_utf16_csv_from_excel_is_read(self):
        text = 'hostname\tmodel_name\tstart_u\r\nu16\tR660\t1\r\n'
        r = self.post_file('/api/server/import/', text.encode('utf-16'), rack_id=self.rack.id)
        self.assertEqual(r.json().get('created'), 1, r.json())
        self.assertTrue(ServerAsset.objects.filter(hostname='u16').exists())

    def test_import_row_too_long_or_control_chars(self):
        csv = ('hostname,model_name,start_u\n'
               + 'h' * 101 + ',R660,1\n'
               + 'ok,' + 'M' * 101 + ',3\n'
               + 'bad\x07name,R660,5\n'
               + 'broken�,R660,7\n'
               + 'good,R660,9\n')
        r = self.upload(csv, 'commit').json()
        self.assertEqual((r['created'], r['invalid']), (1, 4), r)
        self.assertEqual(list(ServerAsset.objects.values_list('hostname', flat=True)), ['good'])

    def test_field_import_row_too_long(self):
        r = self.upload_field('Hostname,단지\n' + 'H' * 151 + ',A\nfine,' + 'C' * 51 + '\nok,B\n').json()
        self.assertEqual((r['created'], len(r['errors'])), (1, 2), r)

    def test_screen_save_rejects_long_or_broken_hostname(self):
        self.assertEqual(self.add('x' * 101, 1).status_code, 400)
        self.assertEqual(self.add('a\x00b', 1).status_code, 400)
        self.assertEqual(self.add('fine', 1).status_code, 200)

    def test_admin_import_rejects_broken_text(self):
        from import_export.formats.base_formats import CSV
        from .admin import ServerAssetResource, RackAdmin
        import tablib
        ds = tablib.Dataset(headers=['hostname', 'model_name'])
        ds.append(['ok-host', 'R660'])
        ds.append(['0\\]F\x00\x00docProps/app.xml', ''])
        result = ServerAssetResource().import_data(ds, dry_run=False)
        self.assertTrue(result.has_errors() or result.has_validation_errors())
        self.assertEqual(ServerAsset.objects.count(), 0)  # 오류가 있으면 한 줄도 넣지 않음
        # 랙·건물·캠퍼스 가져오기도 같은 검사를 쓴다
        rack_res = RackAdmin(Rack, None).get_import_resource_classes(None)[0]()
        ds2 = tablib.Dataset(headers=['name', 'building'])
        ds2.append(['R\x00X', self.building.id])
        self.assertTrue(rack_res.import_data(ds2, dry_run=True).has_errors()
                        or rack_res.import_data(ds2, dry_run=True).has_validation_errors())


class MoveServerTest(BaseTest):
    """랙 현황판·다른 곳으로 옮기기: POST /api/server/<id>/move/ (2026-12-09)"""

    def setUp(self):
        super().setUp()
        self.r2 = Rack.objects.create(building=self.building, name='R02', total_u_space=42)
        self.other_b = Building.objects.create(campus=Campus.objects.create(name='평택'), name='P2 F동')
        self.r3 = Rack.objects.create(building=self.other_b, name='R07', total_u_space=42)
        self.svc = ServerAsset.objects.get(id=self.add('SVC01', 24, 2).json()['id'])
        self.add('DB01', 30, 2)
        ServerAsset.objects.create(rack=self.r2, hostname='APP01', start_u=10, size_u=2)

    def move(self, rack, start_u, dry_run=False, sid=None):
        return self.post(f'/api/server/{sid or self.svc.id}/move/', {'rack_id': rack.id, 'start_u': start_u, 'dry_run': dry_run})

    def test_same_building(self):
        r = self.move(self.r2, 12)
        self.assertEqual(r.status_code, 200, r.content)
        self.svc.refresh_from_db()
        self.assertEqual((self.svc.rack_id, self.svc.start_u), (self.r2.id, 12))
        self.assertEqual(r.json()['from'], '기흥 › S1 › R01 · 24U')
        self.assertEqual(r.json()['to'], '기흥 › S1 › R02 · 12U')

    def test_height_refused(self):
        self.assertEqual(self.move(self.r2, 42).status_code, 400)       # 42~43U → 높이 초과
        self.assertIn('랙 높이', self.move(self.r2, 42).json()['error'])
        self.svc.refresh_from_db()
        self.assertEqual((self.svc.rack_id, self.svc.start_u), (self.rack.id, 24))

    # ---- 자리 바꾸기 (2026-12-21 강민수: 겹치면 막지 말고 자동으로 맞바꿈) ----
    def pos(self, name):
        s = ServerAsset.objects.get(hostname=name)
        return (s.rack.name, s.start_u)

    def test_swap_same_size_other_rack(self):
        d = self.move(self.r2, 10, dry_run=True).json()                 # APP01(R02 10~11U) 자리로
        self.assertEqual(d['problems'], [])
        self.assertEqual([(x['hostname'], x['from_u'], x['to_u'], x['to_rack']) for x in d['swap']], [('APP01', 10, 24, 'R01')])
        self.assertNotIn('_plan', d)
        self.assertEqual(self.pos('APP01'), ('R02', 10))                # 확인만 하면 안 바뀜
        r = self.move(self.r2, 10)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((self.pos('SVC01'), self.pos('APP01')), (('R02', 10), ('R01', 24)))
        self.assertIn('자리 바꾸기: APP01 → 24U', r.json()['message'])
        hist = ServerAsset.objects.get(hostname='APP01').history.first()
        self.assertIn('SVC01와 맞바꿈', hist.history_change_reason)

    def test_swap_partial_overlap_same_rack(self):
        self.assertEqual(self.move(self.rack, 29).status_code, 200)      # SVC01(24~25) → 29 : DB01(30~31)과 일부 겹침
        self.assertEqual((self.pos('SVC01'), self.pos('DB01')), (('R01', 29), ('R01', 24)))

    def test_swap_bigger_goes_to_nearest_fit(self):
        one = ServerAsset.objects.create(rack=self.rack, hostname='ONE01', start_u=5, size_u=1)
        r = self.post(f'/api/server/{one.id}/move/', {'rack_id': self.rack.id, 'start_u': 24})   # 1U를 2U SVC01 자리로
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((self.pos('ONE01'), self.pos('SVC01')), (('R01', 24), ('R01', 5)))  # SVC01 5~6U
        ServerAsset.objects.create(rack=self.rack, hostname='BLK', start_u=6, size_u=1)
        r = self.post(f'/api/server/{one.id}/move/', {'rack_id': self.rack.id, 'start_u': 5})    # 다시 맞바꾸기: 24~25 비움
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((self.pos('ONE01'), self.pos('SVC01')), (('R01', 5), ('R01', 24)))

    def test_swap_neighbor_shift(self):
        a = ServerAsset.objects.create(rack=self.r2, hostname='A1', start_u=20, size_u=1)
        ServerAsset.objects.create(rack=self.r2, hostname='B2', start_u=21, size_u=2)       # 21~22
        r = self.post(f'/api/server/{a.id}/move/', {'rack_id': self.r2.id, 'start_u': 22})  # 한 칸 위로 끌기
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((self.pos('A1'), self.pos('B2')), (('R02', 22), ('R02', 20)))     # B2 20~21, A1 22

    def test_swap_refused_when_no_room_or_other_building(self):
        ServerAsset.objects.create(rack=self.rack, hostname='T23', start_u=23, size_u=1)
        ServerAsset.objects.create(rack=self.rack, hostname='T26', start_u=26, size_u=1)
        ServerAsset.objects.create(rack=self.r2, hostname='BIG', start_u=1, size_u=4)
        r = self.move(self.r2, 1)                                        # 4U를 SVC01 2U 자리(23·26 막힘)에 못 넣음
        self.assertEqual(r.status_code, 400)
        self.assertIn('바꿔 넣을 공간이 없습니다', r.json()['error'])
        ServerAsset.objects.create(rack=self.r3, hostname='FAR', start_u=10, size_u=2)
        r = self.move(self.r3, 10)
        self.assertEqual(r.status_code, 400)
        self.assertIn('다른 건물의 장비와는 자리를 바꿀 수 없', r.json()['error'])
        self.assertEqual((self.pos('SVC01'), self.pos('BIG'), self.pos('FAR')), (('R01', 24), ('R02', 1), ('R07', 10)))

    def test_other_building_hostname_clash(self):
        ServerAsset.objects.create(rack=self.r3, hostname='svc01', start_u=1, size_u=1)
        r = self.move(self.r3, 18)
        self.assertEqual(r.status_code, 400)
        self.assertIn('같은 호스트명', r.json()['error'])
        dry = self.move(self.r3, 18, dry_run=True).json()
        self.assertTrue(dry['hostname_clash'])                       # 화면이 「새 호스트명」 칸을 띄우는 신호
        self.assertFalse(self.move(self.r2, 12, dry_run=True).json()['hostname_clash'])
        ServerAsset.objects.filter(rack=self.r3).delete()
        self.assertEqual(self.move(self.r3, 18).status_code, 200)

    def move_as(self, rack, start_u, new_hostname, dry_run=False):
        return self.post(f'/api/server/{self.svc.id}/move/', {'rack_id': rack.id, 'start_u': start_u,
                                                             'new_hostname': new_hostname, 'dry_run': dry_run})

    def test_rename_on_clash(self):
        """중복이면 막는 대신 새 호스트명으로 옮긴다 — 랙 장비와 연결된 서버 현황 기록의 이름을 함께 바꿈"""
        ServerAsset.objects.create(rack=self.r3, hostname='SVC01', start_u=1, size_u=1)
        ServerAsset.objects.create(rack=self.r3, hostname='SVC01-P2', start_u=3, size_u=1)
        fa = FieldAsset.objects.create(hostname='SVC01', complex='기흥', site_group='S1 MMS')
        ServerAsset.objects.filter(id=self.svc.id).update(field_asset=fa)
        dry = self.move_as(self.r3, 18, 'svc01-p2', dry_run=True).json()    # 새 이름도 겹침
        self.assertTrue(dry['hostname_clash'])
        self.assertIn('SVC01-P2'.lower(), dry['problems'][0].lower())
        self.assertEqual(self.move_as(self.r3, 18, '  ').status_code, 400)   # 빈 이름
        self.assertEqual(self.move_as(self.r3, 18, 'x' * 101).status_code, 400)
        self.assertEqual(self.move_as(self.r3, 18, 'SVC01-P2F', dry_run=True).json()['problems'], [])
        r = self.move_as(self.r3, 18, 'SVC01-P2F')
        self.assertEqual(r.status_code, 200, r.content)
        self.svc.refresh_from_db(); fa.refresh_from_db()
        self.assertEqual((self.svc.hostname, self.svc.rack_id), ('SVC01-P2F', self.r3.id))
        self.assertEqual((fa.hostname, fa.complex, fa.site_group), ('SVC01-P2F', '평택', 'P2 F동 MMS'))
        self.assertIn('SVC01 → SVC01-P2F', r.json()['renamed'])
        self.assertIn('이름 SVC01 → SVC01-P2F', self.svc.history.first().history_change_reason)

    def test_rename_resolves_field_asset_clash(self):
        fa = FieldAsset.objects.create(hostname='SVC01', complex='기흥', site_group='S1')
        ServerAsset.objects.filter(id=self.svc.id).update(field_asset=fa)
        FieldAsset.objects.create(hostname='SVC01', complex='평택', site_group='P2 F동')
        self.assertTrue(self.move(self.r3, 18, dry_run=True).json()['hostname_clash'])
        self.assertEqual(self.move_as(self.r3, 18, 'SVC01B').status_code, 200)
        fa.refresh_from_db()
        self.assertEqual((fa.hostname, fa.site_group), ('SVC01B', 'P2 F동'))

    def test_dry_run_reports_without_saving(self):
        fa = FieldAsset.objects.create(hostname='SVC01', complex='기흥', site_group='S1 MMS')
        ServerAsset.objects.filter(id=self.svc.id).update(field_asset=fa)
        r = self.move(self.r3, 18, dry_run=True).json()
        self.assertEqual(r['problems'], [])
        self.assertTrue(r['cross_building'])
        self.assertEqual(r['field_asset'], {'id': fa.id, 'complex': '기흥', 'site_group': 'S1 MMS',
                                            'new_complex': '평택', 'new_site_group': 'P2 F동 MMS'})
        self.assertEqual(self.move(self.r2, 11, dry_run=True).json()['swap'][0]['hostname'], 'APP01')  # 겹치면 자리 바꾸기 계획 (2026-12-21)
        self.assertIsNone(self.move(self.r2, 12, dry_run=True).json()['field_asset']['new_complex'])  # 같은 건물: 안 바뀜
        self.svc.refresh_from_db()
        self.assertEqual(self.svc.rack_id, self.rack.id)                 # dry_run은 저장 안 함
        self.assertEqual(FieldAsset.objects.get(id=fa.id).complex, '기흥')

    def test_cross_building_updates_field_asset(self):
        """다른 건물로 옮기면 서버 현황의 단지·현장도 바뀐다 (현장의 제품 부분은 유지) — 2026-12-09 사용자 결정"""
        fa = FieldAsset.objects.create(hostname='SVC01', complex='기흥', site_group='S1 MMS')
        ServerAsset.objects.filter(id=self.svc.id).update(field_asset=fa)
        self.assertEqual(self.move(self.r2, 12).status_code, 200)        # 같은 건물 안: 그대로
        fa.refresh_from_db()
        self.assertEqual((fa.complex, fa.site_group), ('기흥', 'S1 MMS'))
        r = self.move(self.r3, 18)
        self.assertEqual(r.status_code, 200, r.content)
        fa.refresh_from_db()
        self.assertEqual((fa.complex, fa.site_group), ('평택', 'P2 F동 MMS'))
        self.assertEqual(r.json()['field_asset_changed'], '단지 기흥 → 평택 · 현장 S1 MMS → P2 F동 MMS')
        self.assertEqual(fa.history.first().history_change_reason, '랙 이동에 따라 위치 변경: 기흥 › S1 MMS → 평택 › P2 F동 MMS')

    def test_field_asset_without_product_and_clash(self):
        fa = FieldAsset.objects.create(hostname='SVC01', complex='기흥', site_group='S1')
        ServerAsset.objects.filter(id=self.svc.id).update(field_asset=fa)
        FieldAsset.objects.create(hostname='SVC01', complex='평택', site_group='P2 F동')   # 이미 같은 이름·현장
        r = self.move(self.r3, 18)
        self.assertEqual(r.status_code, 400)
        self.assertIn('H/W 현황', r.json()['error'])
        fa.refresh_from_db()
        self.assertEqual((fa.complex, fa.site_group), ('기흥', 'S1'))
        self.svc.refresh_from_db()
        self.assertEqual(self.svc.rack_id, self.rack.id)

    def test_same_rack_move_and_history_names(self):
        self.assertEqual(self.move(self.rack, 5).status_code, 200)
        self.move(self.r3, 18)
        hist = self.c.get(f'/api/server/history/{self.svc.id}/').json()
        moved = [c for h in hist for c in h['changes'] if c['field'] == '랙']
        self.assertEqual(moved[0], {'field': '랙', 'old': '기흥 › S1 › R01', 'new': '평택 › P2 F동 › R07'})
        last = self.svc.history.order_by('-history_date').first()
        self.assertEqual(last.history_change_reason, '이동: 기흥 › S1 › R01 · 5U → 평택 › P2 F동 › R07 · 18U')

    def test_bad_input_and_login(self):
        self.assertEqual(self.post(f'/api/server/{self.svc.id}/move/', {'rack_id': self.r2.id}).status_code, 400)
        self.assertEqual(self.post(f'/api/server/{self.svc.id}/move/', {'rack_id': 99999, 'start_u': 1}).status_code, 404)
        self.assertEqual(Client().post(f'/api/server/{self.svc.id}/move/', '{}', content_type='application/json').status_code, 401)


class QueryCountTest(FieldAssetTest):
    """2026-12-09 최적화: 줄·이력 수가 늘어도 쿼리가 줄마다 더 나가지 않아야 한다."""
    HEAD = FieldAssetTest.CSV.split('\n')[0] + '\n'

    def csv_rows(self, n, start=0, mid=True, host='h'):
        return self.HEAD + ''.join(f"{(1000 + i) if mid else ''},{host}{i},G,X,,가동,,,,,,,,,,,,,,,,\n"
                                   for i in range(start, start + n))

    def test_import_queries_per_row(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from .services import import_field_assets
        counts = {}
        for n in (10, 40):
            FieldAsset.objects.all().delete()
            with CaptureQueriesContext(connection) as q:
                r = import_field_assets(self.csv_rows(n).encode())
            self.assertEqual(r['created'], n)
            counts[n] = len(q)
        self.assertLessEqual(counts[40] - counts[10], 30 * 2)  # 새 장비 한 대 = 저장 + 변경 이력, 2개 이하

    def test_import_tracks_rows_added_or_renamed_in_same_file(self):
        """미리 읽어 둔 목록도 가져오는 동안 바뀐 것을 반영해야 한다 (예전 줄마다 조회하던 결과와 같게)"""
        text = self.HEAD + ('1,web01,G,X,,가동,,,,,,,,,,,,,,,,\n'   # monday ID로 새로 만듦
                            '1,web02,G,X,,가동,,,,,,,,,,,,,,,,\n'   # 같은 ID → 위 장비를 고침 (이름 web02)
                            ',web01,G,X,,가동,,,,,,,,,,,,,,,,\n'    # web01은 이제 없음 → 새로 추가
                            ',WEB02,g,X,,가동,,,,,,,,,,,,,,,,\n')   # 대소문자만 다른 web02 → 중복
        r = self.upload_field(text).json()
        self.assertEqual((r['created'], r['updated'], len(r['duplicates'])), (2, 1, 1))
        self.assertEqual(sorted(FieldAsset.objects.values_list('hostname', flat=True)), ['web01', 'web02'])

    def test_import_still_syncs_rack_server(self):
        self.upload_field(self.csv_rows(3))
        a = FieldAsset.objects.get(monday_item_id='1001')
        s = ServerAsset.objects.create(rack=self.rack, hostname='h1', start_u=5, field_asset=a)
        self.upload_field(self.csv_rows(3, host='new'))
        s.refresh_from_db()
        self.assertEqual(s.hostname, 'new1')

    def test_server_history_queries_constant(self):
        s = ServerAsset.objects.create(rack=self.rack, hostname='h', start_u=1)
        racks = [Rack.objects.create(building=self.building, name=f'R{i}') for i in range(3)]

        def change(k):
            from django.db import connection
            from django.test.utils import CaptureQueriesContext
            for i in range(k):
                s.rack = racks[i % 3]
                s.save()
                h = s.history.first()
                h.history_user = User.objects.first()
                h.save()
            with CaptureQueriesContext(connection) as q:
                r = self.c.get(f'/api/server/history/{s.id}/')
            self.assertEqual(r.status_code, 200)
            return len(q), r.json()

        few, _ = change(2)
        many, data = change(8)
        self.assertEqual(few, many)
        self.assertIn('랙', [c['field'] for c in data[0]['changes']])
        self.assertNotEqual(data[0]['user'], 'System')


class MoveRackTest(BaseTest):
    """랙을 통째로 다른 건물로: POST /api/rack/<id>/move/ {building_id, dry_run} (2026-12-16, 강민수 요청)
    랙 안 장비는 그대로 따라가고, 연결된 서버 현황 기록의 단지·현장은 장비 하나 옮길 때와 같은 규칙으로 바뀐다."""

    def setUp(self):
        super().setUp()
        self.other_b = Building.objects.create(campus=Campus.objects.create(name='평택'), name='P2 F동')
        self.same_campus_b = Building.objects.create(campus=self.campus, name='S2')
        self.a = ServerAsset.objects.get(id=self.add('SVC01', 24, 2).json()['id'])
        self.b = ServerAsset.objects.get(id=self.add('DB01', 30, 2).json()['id'])
        self.fa = FieldAsset.objects.create(hostname='SVC01', complex='기흥', site_group='S1 MMS')
        ServerAsset.objects.filter(id=self.a.id).update(field_asset=self.fa)

    def move(self, building, dry_run=False, rack=None, new_name=None):
        data = {'building_id': building.id, 'dry_run': dry_run}
        if new_name is not None:
            data['new_name'] = new_name
        return self.post(f'/api/rack/{(rack or self.rack).id}/move/', data)

    def test_dry_run_reports_without_saving(self):
        d = self.move(self.other_b, dry_run=True).json()
        self.assertEqual(d['problems'], [])
        self.assertEqual(d['servers'], 2)
        self.assertEqual(d['from'], '기흥 › S1')
        self.assertEqual(d['to'], '평택 › P2 F동')
        # (2026-12-24) 랙에 직접 추가한 DB01 도 H/W 현황에 자동 등록돼 있어 함께 바뀜
        self.assertIn({'hostname': 'SVC01', 'from': '기흥 › S1 MMS', 'to': '평택 › P2 F동 MMS'}, d['field_changes'])
        self.assertEqual(sorted(x['hostname'] for x in d['field_changes']), ['DB01', 'SVC01'])
        self.rack.refresh_from_db(); self.fa.refresh_from_db()
        self.assertEqual(self.rack.building_id, self.building.id)             # 저장 안 함
        self.assertEqual(self.fa.complex, '기흥')

    def test_move_rack_with_servers_and_field_assets(self):
        r = self.move(self.other_b)
        self.assertEqual(r.status_code, 200, r.content)
        self.rack.refresh_from_db(); self.a.refresh_from_db(); self.b.refresh_from_db(); self.fa.refresh_from_db()
        self.assertEqual(self.rack.building_id, self.other_b.id)
        self.assertEqual((self.a.rack_id, self.a.start_u, self.b.start_u), (self.rack.id, 24, 30))   # 자리 그대로
        self.assertEqual((self.fa.complex, self.fa.site_group), ('평택', 'P2 F동 MMS'))
        self.assertEqual(r.json()['field_changed'], 2)   # SVC01 + 랙 추가 때 자동 등록된 DB01 (2026-12-24)
        self.assertEqual(self.a.history.first().history_change_reason, '랙 이동: 기흥 › S1 › R01 → 평택 › P2 F동 › R01')
        self.assertIn('랙 R01 이동에 따라 위치 변경', self.fa.history.first().history_change_reason)

    def test_same_building_and_same_campus(self):
        self.assertEqual(self.move(self.building).status_code, 400)            # 이미 그 건물
        r = self.move(self.same_campus_b)                                       # 같은 캠퍼스 다른 건물: 현장만 바뀜
        self.assertEqual(r.status_code, 200, r.content)
        self.fa.refresh_from_db()
        self.assertEqual((self.fa.complex, self.fa.site_group), ('기흥', 'S2 MMS'))

    def test_rack_name_clash_refused_hostname_clash_warns(self):
        Rack.objects.create(building=self.other_b, name='r01', total_u_space=42)  # 같은 랙 이름 (대소문자 무시)
        d = self.move(self.other_b, dry_run=True).json()
        self.assertTrue(any('같은 이름의 랙' in p for p in d['problems']), d)
        self.assertTrue(d['name_clash'])
        # 새 랙 이름을 주면 옮길 수 있다 (2026-12-16)
        d = self.move(self.other_b, dry_run=True, new_name='R01-B').json()
        self.assertEqual((d['problems'], d['name_clash'], d['name']), ([], False, 'R01-B'))
        d = self.move(self.other_b, dry_run=True, new_name='  ').json()
        self.assertIn('새 랙 이름을 입력해 주세요.', d['problems'])
        d = self.move(self.other_b, dry_run=True, new_name='R' * 60).json()
        self.assertTrue(d['problems'])
        Rack.objects.filter(building=self.other_b).update(name='R99')
        other = Rack.objects.get(building=self.other_b)
        ServerAsset.objects.create(rack=other, hostname='db01', start_u=1, size_u=1)  # 호스트명 겹침
        # (2026-12-16) 랙을 통째로 옮길 때 같은 호스트명은 막지 않고 경고만 — 랙이 달라 구분됨
        d = self.move(self.other_b, dry_run=True).json()
        self.assertEqual(d['problems'], [])
        self.assertTrue(any('DB01' in w for w in d['warnings']), d)
        r = self.move(self.other_b)
        self.assertEqual(r.status_code, 200, r.content)
        self.rack.refresh_from_db()
        self.assertEqual(self.rack.building_id, self.other_b.id)

    def test_move_with_new_name(self):
        Rack.objects.create(building=self.other_b, name='r01', total_u_space=42)
        self.assertEqual(self.move(self.other_b).status_code, 400)              # 이름 그대로면 막힘
        r = self.move(self.other_b, new_name='R01-2F')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn('R01 → R01-2F', r.json()['renamed'])
        self.rack.refresh_from_db()
        self.assertEqual((self.rack.building_id, self.rack.name), (self.other_b.id, 'R01-2F'))

    def test_empty_rack_and_missing_building(self):
        empty = Rack.objects.create(building=self.building, name='R05', total_u_space=42)
        d = self.move(self.other_b, dry_run=True, rack=empty).json()
        self.assertEqual((d['servers'], d['field_changes'], d['problems']), (0, [], []))
        self.assertEqual(self.move(self.other_b, rack=empty).status_code, 200)
        r = self.post(f'/api/rack/{self.rack.id}/move/', {'building_id': 99999})
        self.assertIn(r.status_code, (400, 404))


class FieldAssetBulkDeleteTest(BaseTest):
    """서버 현황에서 고른 장비 여러 대 한꺼번에 삭제: POST /api/field-assets/bulk-delete/ (2026-12-16 강민수 요청)"""
    URL = '/api/field-assets/bulk-delete/'

    def setUp(self):
        super().setUp()
        from datetime import date
        self.a = FieldAsset.objects.create(hostname='a01', site_group='S1 MMS', complex='기흥')
        self.b = FieldAsset.objects.create(hostname='b01', site_group='S1 MMS', complex='기흥')
        self.keep = FieldAsset.objects.create(hostname='k01', site_group='S1 MMS', complex='기흥')
        PMRecord.objects.create(asset=self.a, pm_date=date(2026, 11, 1))
        PMRecord.objects.create(asset=self.b, pm_date=date(2026, 11, 1))
        PMRecord.objects.create(asset=self.keep, pm_date=date(2026, 11, 1))
        self.sv = ServerAsset.objects.create(rack=self.rack, hostname='a01', start_u=1, size_u=1, field_asset=self.a)

    def go(self, ids, admin=('boss', 'bosspw'), **kw):
        data = {'ids': ids, **kw}
        if admin:
            data.update(admin_username=admin[0], admin_password=admin[1])
        return self.post(self.URL, data)

    def test_dry_run_counts_without_deleting(self):
        d = self.go([self.a.id, self.b.id], admin=None, dry_run=True).json()
        self.assertEqual(d, {'count': 2, 'pm_records': 2, 'rack_servers': 1, 'rack_server_names': ['a01'], 'incidents': 0})
        self.assertEqual(FieldAsset.objects.count(), 3)

    def test_deletes_selected_only_with_admin(self):
        r = self.go([self.a.id, self.b.id])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['deleted'], 2)
        self.assertEqual(list(FieldAsset.objects.values_list('hostname', flat=True)), ['k01'])
        self.assertEqual(PMRecord.objects.count(), 1)                 # 지운 장비의 PM 기록만 같이 삭제
        self.assertFalse(ServerAsset.objects.filter(id=self.sv.id).exists())  # 랙 장비도 함께 삭제 (2026-12-21)
        self.assertIn('랙의 장비 1대도 함께 삭제', r.json()['message'])

    def test_needs_admin_and_wrong_password_deletes_nothing(self):
        self.assertEqual(self.go([self.a.id], admin=None).status_code, 403)
        self.assertEqual(self.go([self.a.id], admin=('boss', 'nope')).status_code, 403)
        self.assertEqual(self.go([self.a.id], admin=('admin', 'pw')).status_code, 403)   # 관리자 아님
        self.assertEqual(FieldAsset.objects.count(), 3)

    def test_bad_requests(self):
        self.assertEqual(self.go([]).status_code, 400)
        self.assertEqual(self.go(['x']).status_code, 400)
        r = self.go([self.a.id, 999999])                               # 일부가 없으면 하나도 안 지움
        self.assertEqual(r.status_code, 400)
        self.assertEqual(FieldAsset.objects.count(), 3)


class FieldAssetHwTypeTest(BaseTest):
    """서버 현황 종류(서버/스토리지) — 'H/W 현황'을 서버 H/W · 스토리지 H/W 로 나눔 (2026-12-16 강민수)"""

    def upload(self, text):
        f = SimpleUploadedFile('pm.csv', text.encode('utf-8-sig'), content_type='text/csv')
        return self.c.post('/api/field-assets/import/', {'file': f, 'mode': 'commit'}, HTTP_X_CSRFTOKEN=self.token).json()

    def test_guess(self):
        from .services import guess_hw_type as g
        for m in ('Dell Unity XT 380', 'Pure FlashArray X20', 'NetApp AFF A250', 'PowerVault ME5024', 'HPE MSA 2060', 'PowerStore 500T'):
            self.assertEqual(g(m), 'storage', m)
        for m in ('PowerEdge R760', 'ProLiant DL380 Gen10', 'DL20 Gen10', ''):
            self.assertEqual(g(m), 'server', m)
        self.assertEqual(g('', '', 'P1D-STG-01'), 'storage')
        self.assertEqual(g('', '', 'SANDBOX01'), 'server')

    def test_add_guesses_and_can_be_set(self):
        a = self.post('/api/field-assets/add/', {'hostname': 'S1', 'model_name': 'Unity XT 480'}).json()
        self.assertEqual(a['hw_type'], 'storage')
        b = self.post('/api/field-assets/add/', {'hostname': 'S2', 'model_name': 'R760', 'hw_type': '스토리지'}).json()
        self.assertEqual(b['hw_type'], 'storage')
        c = self.post('/api/field-assets/add/', {'hostname': 'S3', 'model_name': 'R760'}).json()
        self.assertEqual(c['hw_type'], 'server')
        r = self.put(f"/api/field-assets/update/{c['id']}/", {'hw_type': 'storage'})
        self.assertEqual(r.json()['hw_type'], 'storage')
        self.assertEqual(self.put(f"/api/field-assets/update/{c['id']}/", {'hw_type': '스위치'}).status_code, 400)

    def test_bulk_change(self):
        ids = [FieldAsset.objects.create(hostname=f'h{i}').id for i in range(3)]
        r = self.post('/api/field-assets/bulk/', {'ids': ids[:2], 'fields': {'hw_type': 'storage'}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(sorted(FieldAsset.objects.values_list('hw_type', flat=True)), ['server', 'storage', 'storage'])

    def test_import_column_or_guess(self):
        head = 'monday ID,Hostname,그룹(현장/제품),Model,종류\n'
        r = self.upload(head + '1,A,P1 DM,R760,\n2,B,P1 DM,Unity XT 380,\n3,C,P1 DM,R760,스토리지\n')
        self.assertEqual(r['created'], 3)
        got = dict(FieldAsset.objects.values_list('hostname', 'hw_type'))
        self.assertEqual(got, {'A': 'server', 'B': 'storage', 'C': 'storage'})
        # 종류 열 없이 다시 가져오면 기존 값은 그대로
        FieldAsset.objects.filter(hostname='A').update(hw_type='storage')
        self.upload('monday ID,Hostname,그룹(현장/제품),Model\n1,A,P1 DM,R760\n')
        self.assertEqual(FieldAsset.objects.get(hostname='A').hw_type, 'storage')

    def test_migration_fill(self):
        import importlib
        from django.apps import apps
        mig = importlib.import_module('assets.migrations.0010_fieldasset_hw_type')
        FieldAsset.objects.create(hostname='x', model_name='NetApp FAS2750')
        FieldAsset.objects.create(hostname='y', model_name='R650')
        FieldAsset.objects.update(hw_type='server')
        mig.fill_hw_type(apps, None)
        self.assertEqual(dict(FieldAsset.objects.values_list('hostname', 'hw_type')), {'x': 'storage', 'y': 'server'})


class FieldAssetHwTypeRules2Test(BaseTest):
    """2차 분류 규칙 (2026-12-16): 실제 서버에서 서버로 남았던 스토리지 9대 — 호스트명에 장비 이름, Pure 모델명"""
    MISSED = [('UNITY', '', ''), ('Purestorage', '', 'MiOS'), ('MSASTORAGE', '', 'DM'), ('PURESTORAGE', '', 'DM'),
              ('PURESTORAGE', 'DL360 Gen11', 'DM'), ('PURESTORAGE', 'FA X20 R4', 'MiDEWS'), ('PureStorage', '', 'DAQ'),
              ('PURESTORAGE', 'X20R3', 'MMS'), ('SRD-PURE-AGS', '', 'Aegis')]
    SERVERS = [('P1D-DB-A', 'DL360 Gen10', 'DM'), ('T1-IRIS-APP', 'PowerEdge R660 Server', 'IRIS'),
               ('CWP-DAQ-01', 'ProLiant DL360 Gen10 8SFF CTO Svr', 'DAQ'), ('OY-DM-01', 'ProLiant DL360 Gen11 8SFF NC CTO Server', 'DM'),
               ('S2-SAS-01', 'PowerEdge R650', 'DM'), ('X1L-DAQ', 'R660', 'DAQ'), ('T1-ETC', 'PowerEdge R470 Server', 'ETC')]

    def test_guess(self):
        from .services import guess_hw_type as g
        for h, m, p in self.MISSED:
            self.assertEqual(g(m, p, h), 'storage', h)
        for h, m, p in self.SERVERS:
            self.assertEqual(g(m, p, h), 'server', h)

    def test_migration_only_server_to_storage(self):
        import importlib
        from django.apps import apps
        mig = importlib.import_module('assets.migrations.0011_fieldasset_hw_type_rules2')
        for h, m, p in self.MISSED + self.SERVERS:
            FieldAsset.objects.create(hostname=h, model_name=m, product=p, hw_type='server')
        FieldAsset.objects.create(hostname='manual-stg', model_name='R650', hw_type='storage')   # 화면에서 고친 값은 그대로
        mig.reclassify(apps, None)
        got = dict(FieldAsset.objects.values_list('hostname', 'hw_type'))
        self.assertEqual(FieldAsset.objects.filter(hw_type='storage').count(), len(self.MISSED) + 1)
        self.assertEqual(got['manual-stg'], 'storage')
        self.assertTrue(all(got[h] == 'server' for h, _, _ in self.SERVERS))


class PlaceManualTest(BaseTest):
    """H/W 현황 장비를 고른 랙·U 에 직접 배치: POST /api/field-assets/place-manual/ (2026-12-16 강민수)"""
    URL = '/api/field-assets/place-manual/'

    def setUp(self):
        super().setUp()
        self.a = FieldAsset.objects.create(hostname='MAN-01', site_group='S1 DM', complex='기흥', model_name='DL360 Gen10', status='가동',
                                           serial_number='SNMAN01', ipmi_ip='100.100.110.9')
        self.b = FieldAsset.objects.create(hostname='MAN-02', site_group='S1 DM', complex='기흥', model_name='DL380 Gen10', status='가동')
        self.add('OLD-01', 10, 2)

    def test_dry_run_then_place(self):
        items = [{'id': self.a.id, 'rack_id': self.rack.id, 'start_u': 1}, {'id': self.b.id, 'rack_id': self.rack.id, 'start_u': 3}]
        d = self.post(self.URL, {'items': items, 'dry_run': True}).json()
        self.assertEqual(d['problems'], [])
        self.assertEqual([(i['hostname'], i['start_u'], i['size_u']) for i in d['items']], [('MAN-01', 1, 1), ('MAN-02', 3, 2)])
        self.assertFalse(ServerAsset.objects.filter(field_asset=self.a).exists())
        r = self.post(self.URL, {'items': items})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['placed'], 2)
        sv = ServerAsset.objects.get(field_asset=self.a)
        self.assertEqual((sv.rack_id, sv.start_u, sv.size_u, sv.specs['serial_number'], sv.specs['mgmt_ip']),
                         (self.rack.id, 1, 1, 'SNMAN01', '100.100.110.9'))
        self.assertIn('직접 배치', sv.description)
        # 목록에 랙 연결이 보임
        it = next(i for i in self.c.get('/api/field-assets/').json()['items'] if i['id'] == self.a.id)
        self.assertTrue(it['rack'])

    def test_problems_place_nothing(self):
        # 겹침(기존 장비 10~11U), 이번에 넣는 장비끼리 겹침, 높이 초과
        items = [{'id': self.a.id, 'rack_id': self.rack.id, 'start_u': 11},
                 {'id': self.b.id, 'rack_id': self.rack.id, 'start_u': 42}]
        d = self.post(self.URL, {'items': items, 'dry_run': True}).json()
        self.assertEqual(len(d['problems']), 2, d)
        self.assertEqual(self.post(self.URL, {'items': items}).status_code, 400)
        self.assertEqual(ServerAsset.objects.filter(field_asset__in=[self.a, self.b]).count(), 0)
        d = self.post(self.URL, {'items': [{'id': self.a.id, 'rack_id': self.rack.id, 'start_u': 1},
                                           {'id': self.b.id, 'rack_id': self.rack.id, 'start_u': 1}], 'dry_run': True}).json()
        self.assertTrue(any('겹칩니다' in p for p in d['problems']), d)

    def test_already_placed_and_hostname_suffix(self):
        self.assertEqual(self.post(self.URL, {'items': [{'id': self.a.id, 'rack_id': self.rack.id, 'start_u': 1}]}).status_code, 200)
        d = self.post(self.URL, {'items': [{'id': self.a.id, 'rack_id': self.rack.id, 'start_u': 5}], 'dry_run': True}).json()
        self.assertIn('이미', d['problems'][0])
        # 같은 건물에 같은 호스트명 → (2)
        c = FieldAsset.objects.create(hostname='OLD-01', model_name='R650')
        d = self.post(self.URL, {'items': [{'id': c.id, 'rack_id': self.rack.id, 'start_u': 20}], 'dry_run': True}).json()
        self.assertEqual(d['items'][0]['hostname'], 'OLD-01 (2)')

    def test_auto_place_still_works(self):
        r = self.post('/api/field-assets/place/', {})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(ServerAsset.objects.filter(field_asset__in=[self.a, self.b]).count(), 2)


class CampusRegionTest(BaseTest):
    """캠퍼스 지역(국내·미국·중국) — 기준표에 없는 캠퍼스를 고른 지역 아래 사이트로 보이기 (2026-12-17 강민수)"""

    def test_add_with_region_and_site_data(self):
        r = self.post('/api/campus/add/', {'name': '삼성기타', 'region': '국내'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['region'], '국내')
        c = next(x for x in self.c.get('/api/site-data/').json() if x['name'] == '삼성기타')
        self.assertEqual(c['region'], '국내')
        self.assertEqual(self.post('/api/campus/add/', {'name': 'X', 'region': '유럽'}).status_code, 400)
        self.assertEqual(self.post('/api/campus/add/', {'name': '지역없음'}).json()['region'], '')

    def test_update_region_only_or_name(self):
        cid = self.post('/api/campus/add/', {'name': '단지 미지정'}).json()['id']
        r = self.put(f'/api/campus/update/{cid}/', {'region': '미국'})
        self.assertEqual((r.status_code, r.json()['name'], r.json()['region']), (200, '단지 미지정', '미국'))
        r = self.put(f'/api/campus/update/{cid}/', {'name': 'Austin 기타'})
        self.assertEqual((r.json()['name'], r.json()['region']), ('Austin 기타', '미국'))


class RackFacesTest(BaseTest):
    """랙 장비 앞면 그림 (2026-12-18) — 실제 스텐실 그림 대신 같은 모양의 가짜 목록으로 시험"""
    FACES = [
        ('Dell', 'R660 0D Front', 'front', 1, 'server', ''),
        ('Dell', 'R660 10D 2.5 Front', 'front', 1, 'server', ''),
        ('Dell', 'R660xs 8D 2.5 Front', 'front', 1, 'server', ''),
        ('Dell', 'R760 8D 2.5 Front', 'front', 2, 'server', ''),
        ('Dell', 'R760 24D 2.5 Front', 'front', 2, 'server', ''),
        ('Dell', 'R760xa 6D 2.5 GPU Front', 'front', 2, 'server', ''),
        ('Dell', 'R760xa 8D 2.5 Front', 'front', 2, 'server', ''),
        ('Dell', '2U 16G Bezel w/LCD', 'bezel', 2, 'server', ''),
        ('Dell', '1U 16G Bezel', 'bezel', 1, 'server', ''),
        ('HPE', 'DL360 Gen10 8SFF front', 'front', 1, 'server', ''),
        ('HPE', 'DL360 Gen10 Plus 8SFF front', 'front', 1, 'server', ''),
        ('HPE', 'DL380 Gen10 SFF front', 'front', 2, 'server', ''),
        ('HPE', 'DL20 Gen10 4SFF front', 'front', 1, 'server', ''),
        ('HPE', 'DL20 Gen10 Plus 6SFF front', 'front', 1, 'server', ''),
        ('Dell EMC', '25x 2.5" DPE Front', 'front', 2, 'storage', 'UNITY'),
        ('Pure Storage', 'FlashArray//X Bezel', 'bezel', 3, 'storage', 'PURE'),
        ('Pure Storage', 'FlashArray//X front', 'front', 3, 'storage', 'PURE'),
        ('Pure Storage', 'FlashArray//C front', 'front', 3, 'storage', 'PURE'),
        ('NVIDIA Mellanox', 'SN2410_Front', 'front', 1, 'network', 'MELLANOX'),
        ('Brocade', 'Brocade 300', 'front', 1, 'network', 'BROCADE'),
        ('Cisco', 'DS-C9148S Front', 'front', 1, 'network', 'CISCO'),
        ('Cisco', 'DS-C9132T Front', 'front', 1, 'network', 'CISCO'),
        ('NetApp', 'AFF A400 front.20', 'front', 4, 'storage', 'NETAPP'),
        ('Pure Storage', 'FA M70 front', 'front', 3, 'storage', 'PURE'),
        ('HPE', 'DL360 Gen11 8SFF Front', 'front', 1, 'server', ''),
        ('HPE', 'Gen11 2U Bezel', 'bezel', 2, 'server', ''),
        ('Dell', 'R350 8D 2.5 Front', 'front', 1, 'server', ''),
        ('Dell', 'S4048-ON Front View', 'front', 1, 'network', 'NETWORKING'),
        ('HPE Aruba', 'Aruba Instant On 1830 48G 24p Class 4 PoE 4SFP 370W Switch', 'front', 1, 'network', 'ARUBA JL815A'),
        ('HPE Aruba', 'Aruba Instant On 1830 48G 4SFP Switch', 'front', 1, 'network', 'ARUBA JL814A'),
    ]

    def setUp(self):
        super().setUp()
        import tempfile
        from django.test import override_settings
        from . import rack_faces
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        o = override_settings(DATA_DIR=__import__('pathlib').Path(self.tmp.name))
        o.enable()
        self.addCleanup(o.disable)
        rack_faces._cache.update(mtime=None, faces=[])
        self.root = rack_faces.root()
        self.root.mkdir()
        idx = []
        for i, (v, name, kind, u, group, fam) in enumerate(self.FACES):
            f = f'{v}/f{i}.webp'
            (self.root / v).mkdir(exist_ok=True)
            (self.root / f).write_bytes(b'RIFF0000WEBP')
            idx.append({'vendor': v, 'name': name, 'kind': kind, 'u': u, 'ratio': 10, 'file': f,
                        'group': group, 'family': fam})
        (self.root / 'index.json').write_text(json.dumps(idx), encoding='utf-8')
        self.rf = rack_faces

    def name(self, model, maker='', u=None, t=''):
        e = self.rf.match(model, maker, u, t)
        return e and e['name']

    def test_dell_models(self):
        self.assertEqual(self.name('PowerEdge R660', 'Dell', 1), 'R660 10D 2.5 Front')  # 구성을 모르면 2.5인치 앞면
        self.assertEqual(self.name('R660xs'), 'R660xs 8D 2.5 Front')
        self.assertEqual(self.name('Dell R760', u=2), 'R760 8D 2.5 Front')        # R760xa 로 새지 않음
        self.assertEqual(self.name('PowerEdge R760xa GPU', u=2), 'R760xa 6D 2.5 GPU Front')

    def test_hpe_gen_and_plus(self):
        self.assertEqual(self.name('ProLiant DL360 Gen10'), 'DL360 Gen10 8SFF front')
        self.assertEqual(self.name('DL360 Gen10 Plus'), 'DL360 Gen10 Plus 8SFF front')
        self.assertEqual(self.name('ProLiant DL380 Gen10', 'HPE', 2), 'DL380 Gen10 SFF front')

    def test_storage_and_switch(self):
        self.assertEqual(self.name('Unity XT 480', 'Dell'), '25x 2.5" DPE Front')
        self.assertEqual(self.name('Pure FlashArray X20'), 'FlashArray//X front')
        self.assertEqual(self.name('X70R3', 'Pure Storage'), 'FlashArray//X front')
        self.assertEqual(self.name('X20', 'PureStorage'), 'FlashArray//X front')   # 심의 제조사 표기 (붙여 쓰기)
        self.assertEqual(self.name('MSN2410-CB2F'), 'SN2410_Front')
        self.assertEqual(self.name('AFF A400', 'NetApp'), 'AFF A400 front.20')

    def test_face_check_list_20261223(self):
        """운영 서버 '그림 점검' 목록에서 나온 표기"""
        for m in ('M10R2', 'M20R2', 'M20R4'):
            self.assertEqual(self.name(m, '', 3, 'storage'), 'FA M70 front', m)
        self.assertEqual(self.name('X20', '', 3, 'storage'), 'FlashArray//X front')
        self.assertIsNone(self.name('X20', '', 1, 'server'))
        self.assertEqual(self.name('AFF-400', '', 4, 'storage'), 'AFF A400 front.20')
        self.assertEqual(self.name('JL814A InstantON 1830', 'ARUBA', 1, 'switch'), 'Aruba Instant On 1830 48G 4SFP Switch')
        self.assertIn('24p Class 4', self.name('JL815A InstantOn 1830', 'ARUBA', 1, 'switch'))

    def test_similar_faces(self):
        """스텐실 없는 신모델은 비슷한 모델로, 크기가 다르면 쓰지 않음, 제 그림이 생기면 그것부터"""
        e = self.rf.match('DL360 Gen12', 'HPE', 1, 'server')
        self.assertEqual((e['name'], e['similar'], self.rf.public(e)['similar']), ('DL360 Gen11 8SFF Front', True, True))
        e = self.rf.match('DL360 Gen12', 'HPE', 2, 'server')   # 1U 장비를 2U로 넣은 것 → 기본 베젤
        self.assertEqual((e['name'], e.get('generic')), ('Gen11 2U Bezel', True))
        for m, k, want in (('R360', 'DELL', 'R350 8D 2.5 Front'), ('R350XE', '', 'R350 8D 2.5 Front'), ('R470', '', 'R660 10D 2.5 Front')):
            self.assertEqual(self.rf.match(m, k, 1, 'server').get('similar') and self.name(m, k, 1, 'server'), want, m)
        self.assertEqual(self.name('S4148F ON', 'DELL', 1, 'switch'), 'S4048-ON Front View')
        self.assertNotIn('similar', self.rf.match('R350', 'Dell', 1, 'server'))
        idx = json.loads((self.root / 'index.json').read_text(encoding='utf-8'))
        own = dict(idx[0], name='DL360 Gen12 8SFF front', vendor='HPE', u=1)
        self.assertEqual(self.rf.match('DL360 Gen12', 'HPE', 1, 'server', pool=[
            {**x, '_primary': self.rf.face_keys(x['name'])[0], '_words': self.rf.face_keys(x['name'])[1]} for x in idx + [own]])['name'],
            'DL360 Gen12 8SFF front')

    def test_hpe_generation_spelling(self):
        """저장 표기 'Gen10+'와 줄인 표기 G10·G11도 같은 그림. DL20 Gen11은 Gen10 Plus 그림 (2026-12-23)"""
        for m in ('DL20 Gen11', 'DL20 G11', 'DL20Gen11', 'DL20 Gen 11', 'DL20 Gen10 Plus', 'DL20 Gen10+', 'DL20 G10+', 'DL20 Gen10plus'):
            self.assertEqual(self.name(m, 'HPE', 1), 'DL20 Gen10 Plus 6SFF front', m)
        self.assertEqual(self.name('DL20 Gen10', 'HPE', 1), 'DL20 Gen10 4SFF front')
        self.assertEqual(self.name('DL360 Gen10+', 'HPE', 1), 'DL360 Gen10 Plus 8SFF front')
        self.assertEqual(self.name('DL360 G10', 'HPE', 1), 'DL360 Gen10 8SFF front')
        self.assertEqual(self.name('DL380 G10', 'HPE', 2), 'DL380 Gen10 SFF front')

    def test_cisco_mds(self):
        """장비는 MDS9148S, 그림은 DS-C9148S. 9148T는 그림이 없어 같은 1U 48포트인 9148S로 (2026-12-23)"""
        for m in ('MDS9148S', 'MDS 9148S', 'DS-C9148S-K9', 'MDS9148T', 'Cisco MDS 9148T', 'DS-C9148T-24EK9'):
            self.assertEqual(self.name(m, u=1, t='switch'), 'DS-C9148S Front', m)
        self.assertEqual(self.name('MDS 9132T', 'Cisco', 1, 'switch'), 'DS-C9132T Front')
        self.assertIsNone(self.name('MDS 9396T', 'Cisco', 2, 'switch'))

    def test_no_false_match(self):
        self.assertIsNone(self.name('Avocent KVM', 'Dell', 1, 'kvm'))
        self.assertIsNone(self.name('Synology RS3621'))
        self.assertIsNone(self.name('Cisco 300 Router'))       # 숫자만 같은 Brocade 300
        self.assertEqual(self.name('Brocade 300 SAN Switch'), 'Brocade 300')
        self.assertIsNone(self.name('Dell S5248F-ON', u=1, t='switch'))  # 스위치는 베젤로 대신하지 않음

    def test_unknown_new_server_uses_vendor_bezel(self):
        e = self.rf.match('PowerEdge R770', 'Dell', 2, 'server')
        self.assertEqual((e['name'], e.get('generic')), ('2U 16G Bezel w/LCD', True))
        self.assertIsNone(self.rf.match('PowerEdge R770', 'Dell', 4, 'server'))  # 같은 높이 베젤 없음

    def test_override(self):
        (self.root / 'overrides.json').write_text(json.dumps({'Dell R760': 'Dell/f4.webp', 'R660': ''}), encoding='utf-8')
        self.assertEqual(self.name('dell r760'), 'R760 24D 2.5 Front')
        self.assertIsNone(self.name('R660'))

    def test_api_resolve_and_image(self):
        r = self.c.get('/api/rack-faces/resolve/', {'m': ['PowerEdge R660', 'Synology'], 'u': ['1', ''], 't': ['', ''], 'k': ['Dell', '']})
        d = r.json()
        self.assertTrue(d['enabled'])
        self.assertEqual(d['faces']['PowerEdge R660|1||Dell']['name'], 'R660 10D 2.5 Front')
        self.assertIsNone(d['faces']['Synology|||'])
        f = d['faces']['PowerEdge R660|1||Dell']['file']
        img = self.c.get(f'/api/rack-faces/img/{f}')
        self.assertEqual((img.status_code, img['Content-Type']), (200, 'image/webp'))
        self.assertEqual(self.c.get('/api/rack-faces/img/../index.json').status_code, 404)
        self.assertEqual(self.c.get('/api/rack-faces/img/Dell/none.webp').status_code, 404)
        Client().get('/api/rack-faces/resolve/')
        self.assertEqual(Client().get(f'/api/rack-faces/img/{f}').status_code, 401)  # 로그인 필요

    def test_disabled_without_folder(self):
        import shutil
        shutil.rmtree(self.root)
        d = self.c.get('/api/rack-faces/resolve/', {'m': 'R660'}).json()
        self.assertEqual((d['enabled'], d['faces']), (False, {'R660|||': None}))

    def test_real_model_names(self):
        """서버에 실제로 있는 모델명 표기 (2026-12-18 목록)"""
        self.FACES  # noqa
        self.assertEqual(self.name('DL380gen9 '), None)  # 이 가짜 목록엔 Gen9 없음
        self.assertEqual(self.name('DL360 gen10'), 'DL360 Gen10 8SFF front')
        self.assertEqual(self.name('ProLiant DL360 Gen10 8SFF CTO Svr'), 'DL360 Gen10 8SFF front')
        self.assertEqual(self.name('ProLiant DL360 Gen10 Plus 8SFF NC CTO Svr'), 'DL360 Gen10 Plus 8SFF front')
        self.assertEqual(self.name('DELL PowerEdge R650'), None)
        for m in ('FA-X10R2', 'FA-X20R4', 'FA X20 R4', 'X20R4', 'X204R4', 'PURE X20', 'Pure Storage'):
            self.assertEqual(self.name(m), 'FlashArray//X front', m)
        for m in ('Unity380', 'UNITY 380H', 'Unity 380 Hybrid / Unity 3U 15x3.5 DAE'):
            self.assertEqual(self.name(m), '25x 2.5" DPE Front', m)
        for m in ('조립 PC', 'VM', 'Gen10', 'ML350 Gen10', '42U 600x1075mm Adv G2 Kit Pllt Rack', 'NETAPP Storage'):
            self.assertIsNone(self.name(m), m)
        e = self.rf.match('PowerEdge R360 Server', '', 1, 'server')   # 2026-12-23: 기본 베젤 → 비슷한 모델(R350) 그림
        self.assertEqual((e['name'], e['similar']), ('R350 8D 2.5 Front', True))
        e = self.rf.match('PowerEdge R570 Server', '', 1, 'server')
        self.assertEqual((e['name'], e['generic']), ('1U 16G Bezel', True))


    def test_check_lists_what_is_missing(self):
        """그림 점검 (2026-12-23): 없는 그림이 먼저, 유지보수·입고·심의를 모델별로 묶음"""
        from intake.models import IntakeRack, IntakeServer
        from reviews.models import ReviewCase, SpecItem
        from .models import Building, Campus, Rack, ServerAsset
        rack = Rack.objects.create(building=Building.objects.create(campus=Campus.objects.create(name='C1'), name='B1'), name='점검랙')
        def add(host, model, u, size=1, **specs):
            ServerAsset.objects.create(rack=rack, hostname=host, model_name=model, start_u=u, size_u=size, specs=specs)
        add('ok1', 'DL360 Gen10', 1); add('gen1', 'PowerEdge R770', 2, 2, maker='Dell')
        add('no1', 'Synology RS3621', 4, asset_type='storage'); add('no2', 'synology  RS3621', 5, asset_type='storage')
        add('kvm1', 'CL5716M', 6, asset_type='kvm')
        ServerAsset.objects.create(hostname='loose', model_name='Synology RS9999', size_u=1)   # 랙에 없는 장비는 빼기
        IntakeServer.objects.create(rack=IntakeRack.objects.create(name='셋업랙'), start_u=1, hostname='in1', model_name='')
        case = ReviewCase.objects.create(title='점검 심의')
        SpecItem.objects.create(case=case, block='storage', name='ST-1', maker='Pure', model='X20', qty=1)
        SpecItem.objects.create(case=case, block='nw', name='SW-1', model='ZZ9000', qty=2)
        d = self.c.get('/api/rack-faces/check/').json()
        self.assertTrue(d['enabled'])
        mine = {(r['model'], r['status']): r for r in d['rows']}
        self.assertEqual(len([r for r in d['rows'] if r['model'].upper() == 'SYNOLOGY RS3621']), 1)   # 대소문자·띄어쓰기만 다르면 한 줄
        syn = next(r for r in d['rows'] if r['model'].upper() == 'SYNOLOGY RS3621')
        self.assertEqual((syn['status'], syn['count'], syn['by']['site'], syn['places'][0]['where']), ('missing', 2, 2, 'C1 › B1 › 점검랙'))
        self.assertEqual(mine[('ZZ9000', 'missing')]['by']['review'], 2)
        self.assertEqual(next(r for r in d['rows'] if r['status'] == 'generic')['face']['name'], '2U 16G Bezel w/LCD')
        self.assertIn(('X20', 'ok'), mine)
        self.assertEqual(mine[('', 'nomodel')]['by']['intake'], 1)
        self.assertFalse([r for r in d['rows'] if r['model'] in ('CL5716M', 'Synology RS9999')])
        order = [r['status'] for r in d['rows']]
        self.assertEqual(order, sorted(order, key=['missing', 'nofile', 'nomodel', 'generic', 'similar', 'ok'].index))
        (self.root / mine[('X20', 'ok')]['face']['file']).unlink()   # 목록에는 있는데 파일이 없음
        self.assertIn(('X20', 'nofile'), {(r['model'], r['status']) for r in self.c.get('/api/rack-faces/check/').json()['rows']})
        self.assertEqual(Client().get('/api/rack-faces/check/').status_code, 401)


    def test_model_choices_more(self):
        """(2026-12-24) 지금 쓰는 모델은 models, 아직 안 쓰는 모델(기준정보·랙 그림)은 more 로 따로"""
        from catalog.models import ServerSlotSpec
        ServerSlotSpec.objects.create(model='R7715', maker='Dell')
        ServerAsset.objects.create(rack=self.rack, hostname='a1', model_name='DL360 Gen11', start_u=10)
        ServerAsset.objects.create(rack=self.rack, hostname='a2', model_name='R350', start_u=12)
        d = self.c.get('/api/models/', {'type': 'server'}).json()
        self.assertEqual({m['name'] for m in d['models']}, {'DL360 Gen11', 'R350'})
        more = {m['name']: m for m in d['more']}
        self.assertIn('R7715', more)                     # 기준정보 서버 모델
        self.assertEqual(more['R7715']['source'], '기준정보')
        self.assertIn('R660', more)                      # 그림 이름 'R660 10D 2.5 Front' → 'R660'
        self.assertEqual(more['R660']['source'], '그림')
        self.assertIn('DL360 Gen10 Plus', more)
        self.assertNotIn('DL360 Gen11', more)            # 이미 쓰는 모델은 빠짐
        self.assertNotIn('R350', more)
        self.assertNotIn('Gen11', more)                  # 덮개(bezel) 그림은 모델이 아님
        self.assertFalse([n for n in more if 'AFF' in n or 'S4048' in n])   # 다른 종류 그림은 안 섞임
        st = {m['name'] for m in self.c.get('/api/models/', {'type': 'storage'}).json()['more']}
        self.assertIn('AFF A400', st)
        sw = {m['name'] for m in self.c.get('/api/models/', {'type': 'switch'}).json()['more']}
        self.assertIn('S4048-ON', sw)

    def test_extra_index(self):
        """(2026-12-24) index-*.json 을 index.json 뒤에 이어 읽음 — 새 스텐실 그림을 원래 목록을 건드리지 않고 추가"""
        self.assertTrue(self.rf.match('R7715', '', 2, 'server').get('generic'))   # 그림 없을 땐 Dell 덮개
        (self.root / 'Dell' / 'r7715.webp').write_bytes(b'RIFF0000WEBP')
        (self.root / 'index-2026-12-24.json').write_text(json.dumps([
            {'vendor': 'Dell', 'name': 'R7715 8D 2.5 Front', 'kind': 'front', 'u': 2, 'ratio': 5.5,
             'file': 'Dell/r7715.webp', 'group': 'server', 'family': ''},
            {'vendor': 'HPE', 'name': 'DL20 Gen11 6SFF Front', 'kind': 'front', 'u': 1, 'ratio': 11,
             'file': 'Dell/r7715.webp', 'group': 'server', 'family': ''}]), encoding='utf-8')
        self.assertEqual(self.name('DL20 Gen11', u=1), 'DL20 Gen11 6SFF Front')   # 비슷한 그림(Gen10 Plus)보다 제 그림
        e = self.rf.match('PowerEdge R7715', 'Dell', 2, 'server')
        self.assertEqual((e['name'], e.get('generic')), ('R7715 8D 2.5 Front', None))
        self.assertEqual(self.name('DL360 Gen11'), 'DL360 Gen11 8SFF Front')    # 원래 목록도 그대로
        (self.root / 'index-broken.json').write_text('{깨진', encoding='utf-8')   # 깨진 파일은 건너뜀
        self.assertEqual(self.rf.match('R7715', '', 2, 'server')['name'], 'R7715 8D 2.5 Front')

    def test_face_model_name(self):
        f = self.rf.face_model_name
        for name, want in [('DL360 Gen11 8SFF Front', 'DL360 Gen11'), ('R660 8D 2.5 SF Front', 'R660'),
                           ('MSA 2050 SFF front', 'MSA 2050'), ('25x 2.5" DPE Front', ''), ('FlashArray//X front', 'FlashArray//X'),
                           ('AFF A400 front.20', 'AFF A400'), ('Gen11 2U Bezel', ''), ('PowerEdge R7715 Front', 'R7715'),
                           ('DL20 Gen10 Plus 6SFF front', 'DL20 Gen10 Plus'), ('S4048-ON Front View', 'S4048-ON')]:
            self.assertEqual(f(name), want, name)


class ModelChoicesTest(BaseTest):
    """모델 고르기 목록 (2026-12-18): 등록된 모델 많이 쓴 순, 표기만 다른 것 묶기, 종류별"""
    def test_list(self):
        for i, (m, t) in enumerate([('DL360 Gen10', 'server'), ('DL360 Gen10', 'server'), ('dl360  gen10', 'server'),
                                    ('PowerEdge R650', 'server'), ('Unity 380', 'storage'), ('', 'server')]):
            FieldAsset.objects.create(hostname=f'h{i}', model_name=m, hw_type=t)
        ServerAsset.objects.create(rack=self.rack, hostname='sw1', model_name='S5248F-ON', start_u=40, specs={'asset_type': 'switch'})
        ServerAsset.objects.create(rack=self.rack, hostname='s9', model_name='PowerEdge R650', start_u=30)
        d = self.c.get('/api/models/', {'type': 'server'}).json()['models']
        # 저장할 때 표준 표기로 바뀜 (2026-12-21 Spec 통일): PowerEdge R650 → R650, Unity 380 → Unity380H
        self.assertEqual([(m['name'], m['count']) for m in d], [('DL360 Gen10', 3), ('R650', 2)])
        self.assertEqual([m['name'] for m in self.c.get('/api/models/', {'type': 'storage'}).json()['models']], ['Unity380H'])
        self.assertEqual([m['name'] for m in self.c.get('/api/models/', {'type': 'switch'}).json()['models']], ['S5248F-ON'])
        self.assertEqual(len(self.c.get('/api/models/').json()['models']), 4)
        self.assertEqual(Client().get('/api/models/').status_code, 401)


class HwRackDeleteTogetherTest(BaseTest):
    """H/W 현황 ↔ 사이트 현황(랙): 한쪽에서 삭제·폐기하면 다른 쪽에도 안 남게 (2026-12-21 강민수)"""
    def setUp(self):
        super().setUp()
        self.fa = FieldAsset.objects.create(hostname='hw01', site_group='S1 MMS', complex='기흥', serial_number='SN-AAA1')
        self.sv = ServerAsset.objects.create(rack=self.rack, hostname='hw01', start_u=5, field_asset=self.fa)

    def test_delete_in_hw_removes_rack_server(self):
        other = ServerAsset.objects.create(rack=self.rack, hostname='keep', start_u=9)
        r = self.delete(f'/api/field-assets/delete/{self.fa.id}/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['rack_servers_deleted'], 1)
        self.assertFalse(ServerAsset.objects.filter(id=self.sv.id).exists())
        self.assertTrue(ServerAsset.objects.filter(id=other.id).exists())
        reason = ServerAsset.history.filter(id=self.sv.id, history_type='-').first().history_change_reason
        self.assertIn('H/W 현황에서 hw01 삭제 → 함께 삭제', reason)

    def test_unlinked_matched_by_same_serial_only_when_unique(self):
        self.sv.field_asset = None
        self.sv.save()
        ServerAsset.objects.filter(id=self.sv.id).update(serial_number='sn aaa1')        # 표기만 다른 같은 S/N
        self.assertEqual(self.post('/api/field-assets/bulk-delete/', {'ids': [self.fa.id], 'dry_run': True}).json()['rack_servers'], 1)
        ServerAsset.objects.create(rack=self.rack, hostname='twin', start_u=20, serial_number='SNAAA1')
        self.assertEqual(self.post('/api/field-assets/bulk-delete/', {'ids': [self.fa.id], 'dry_run': True}).json()['rack_servers'], 0)

    def test_delete_in_site_removes_hw_asset(self):
        d = self.c.get(f'/api/server/{self.sv.id}/delete-check/').json()
        self.assertEqual(d['field_asset']['hostname'], 'hw01')
        r = self.delete(f'/api/server/delete/{self.sv.id}/')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn('H/W 현황의 hw01도 함께 삭제', r.json()['message'])
        self.assertFalse(FieldAsset.objects.filter(id=self.fa.id).exists())

    def test_site_delete_keeps_hw_when_another_rack_server_uses_it(self):
        ServerAsset.objects.create(rack=self.rack, hostname='hw01-b', start_u=30, field_asset=self.fa)
        self.assertIsNone(self.c.get(f'/api/server/{self.sv.id}/delete-check/').json()['field_asset'])
        self.assertEqual(self.delete(f'/api/server/delete/{self.sv.id}/').status_code, 200)
        self.assertTrue(FieldAsset.objects.filter(id=self.fa.id).exists())

    def test_site_delete_needs_admin(self):
        self.assertEqual(self.delete(f'/api/server/delete/{self.sv.id}/', admin=None).status_code, 403)
        self.assertTrue(FieldAsset.objects.filter(id=self.fa.id).exists())
        self.assertTrue(ServerAsset.objects.filter(id=self.sv.id).exists())

    def test_status_dispose_takes_out_of_rack(self):
        r = self.put(f'/api/field-assets/update/{self.fa.id}/', {'status': '폐기'})
        self.assertEqual(r.status_code, 200, r.content)
        self.sv.refresh_from_db()
        self.assertEqual((self.sv.rack_id, self.sv.start_u, self.sv.status), (None, None, 'IDLE'))
        self.assertIn('H/W 현황에서 폐기 → 랙에서 뺌', self.sv.history.first().history_change_reason)
        self.assertFalse(self.rack.servers.filter(id=self.sv.id).exists())   # 랙 목록에 안 보임


class RackLocationImportTest(BaseTest):
    """monday 납품 서버 현황 장소·위치 → 랙 위치 (2026-12-22 강민수) — 실제 값과 같은 모양의 가짜 항목"""
    ITEMS = [
        {'name': 'P3R | DAQ', 'place': '8층 D/C', 'pos': 'x13 , y55', 'date': '2023-12-29'},
        {'name': 'P3R | MIDEWS', 'place': '8층 D/C', 'pos': 'X: 13 , Y 55', 'date': '2023-12-29'},
        {'name': 'SRD | DAQ', 'place': 'SRD 7층', 'pos': 'H06 기둥', 'date': '2023-10-19'},
        {'name': 'SRD | DAQ', 'place': 'P3 D/C 4층', 'pos': 'X32,Y12', 'date': '2025-11-25'},
        {'name': 'SRD (D-ARC) | DM', 'place': '5층 D/C', 'pos': 'x:s23 y:s31', 'date': '2024-07-15'},
        {'name': 'S1 | MMS', 'place': '16라인 D/C', 'pos': '16L 안쪽 X11, Y11'},
        {'name': 'S1 | AGEIS', 'place': 'EUV 8층', 'pos': '??'},
        {'name': 'S1 | IRIS', 'place': 'V2 8층 D/C', 'pos': 'X18 Y46 / X19 Y46'},
        {'name': 'NOPE | DM', 'place': 'C1 3층', 'pos': 'X5, Y24'},
        {'name': 'S1 | DAMS', 'place': 'P3 4층', 'pos': 'X12, Y42'},
        {'name': 'S1 | ADC', 'place': '', 'pos': ''},
    ]

    def setUp(self):
        super().setUp()
        from assets import rack_locations
        self.rl = rack_locations
        self.p3r = Building.objects.create(campus=self.campus, name='P3R')
        self.srd = Building.objects.create(campus=self.campus, name='SRD')
        self.daq = Rack.objects.create(building=self.p3r, name='DAQ-RACK-01')
        self.mid = Rack.objects.create(building=self.p3r, name='MiDEWS-RACK-01', x='99')
        self.sdaq = Rack.objects.create(building=self.srd, name='DAQ-RACK-01')
        self.sdm = Rack.objects.create(building=self.srd, name='DM-RACK-01')
        self.mms = Rack.objects.create(building=self.building, name='MMS-RACK-01')     # 건물 S1
        self.aeg = Rack.objects.create(building=self.building, name='AEGIS-RACK-01')
        self.iris = Rack.objects.create(building=self.building, name='IRIS-RACK-01')

    def run_plan(self, **kw):
        changes, misses, notes = self.rl.plan(self.ITEMS, **kw)
        return {c['rack'].id: c['diff'] for c in changes}, misses, notes

    def test_parse(self):
        self.assertEqual(self.rl.parse_pos('X: 21 , Y 12')[:2], ('21', '12'))
        self.assertEqual(self.rl.parse_pos('x:s23 y:s31')[:2], ('s23', 's31'))
        self.assertEqual(self.rl.parse_pos('H06기둥'), ('', '', 'H06기둥', ''))
        self.assertIn('오타', self.rl.parse_pos('X20, X60')[3])
        self.assertEqual(self.rl.parse_floor('P2 2.5층'), '2.5F')
        self.assertEqual(self.rl.parse_floor('X1L OFFICE 2F'), '2F')
        self.assertEqual(self.rl.parse_floor('P1L-C'), '')

    def test_plan(self):
        d, misses, notes = self.run_plan()
        self.assertEqual({k: v[1] for k, v in d[self.daq.id].items()}, {'floor': '8F', 'room': '8층 D/C', 'x': '13', 'y': '55'})
        self.assertNotIn('x', d[self.mid.id]); self.assertNotIn('y', d[self.mid.id])         # X·Y는 짝: X가 있으면 둘 다 그대로
        self.assertEqual((d[self.sdaq.id]['x'][1], d[self.sdaq.id]['room'][1]), ('32', 'P3 D/C 4층'))   # 반입일 늦은 것
        self.assertEqual((d[self.sdm.id]['x'][1], d[self.sdm.id]['y'][1]), ('s23', 's31'))   # 'SRD (D-ARC)' → SRD
        self.assertEqual((d[self.mms.id]['x'][1], d[self.mms.id]['location'][1]), ('11', '16L 안쪽 X11, Y11'))
        self.assertEqual(set(d[self.aeg.id]), {'floor', 'room'})                               # AGEIS→AEGIS, 위치 '??' 는 안 넣음
        self.assertEqual((d[self.iris.id]['x'][1], d[self.iris.id]['location'][1]), ('18', 'X18 Y46 / X19 Y46'))
        self.assertTrue(any("'NOPE' 건물이 없음" in m for m in misses))
        self.assertTrue(any("'DAMS' 랙이 없음" in m for m in misses))
        self.assertTrue(any('반입일이' in n for n in notes))

    def test_apply_and_overwrite(self):
        changes, _, _ = self.rl.plan(self.ITEMS)
        self.assertGreater(self.rl.apply(changes), 0)
        self.daq.refresh_from_db(); self.mid.refresh_from_db()
        self.assertEqual((self.daq.floor, self.daq.x, self.daq.y), ('8F', '13', '55'))
        self.assertEqual((self.mid.x, self.mid.y), ('99', ''))
        changes, _, _ = self.rl.plan(self.ITEMS, overwrite=True)
        self.rl.apply(changes)
        self.mid.refresh_from_db()
        self.assertEqual((self.mid.x, self.mid.y), ('13', '55'))

    def test_command_dry_run_changes_nothing(self):
        import tempfile
        from io import StringIO
        from django.core.management import call_command
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as fh:
            json.dump(self.ITEMS, fh)
        out = StringIO()
        call_command('import_rack_locations', file=fh.name, stdout=out)
        self.assertIn('확인만 했습니다', out.getvalue())
        self.daq.refresh_from_db()
        self.assertEqual(self.daq.x, '')
        call_command('import_rack_locations', file=fh.name, apply=True, stdout=StringIO())
        self.daq.refresh_from_db()
        self.assertEqual(self.daq.x, '13')


class KvmPlacementTest(BaseTest):
    """랙에 KVM 실장: 시작 위치와 상태(가동 중 / 사용 불가)만 (2026-12-22 강민수)"""

    def kvm(self, start_u, status='OPER', **kw):
        return self.post('/api/server/add/', {'rack_id': self.rack.id, 'start_u': start_u, 'status': status,
                                              'specs': {'asset_type': 'kvm'}, **kw})

    def test_kvm_without_hostname(self):
        r = self.kvm(20)
        self.assertEqual(r.status_code, 200, r.content)
        k = ServerAsset.objects.get(id=r.json()['id'])
        self.assertEqual((k.hostname, k.start_u, k.size_u, k.status, k.specs['asset_type']), ('', 20, 1, 'OPER', 'kvm'))

    def test_two_kvms_in_same_building_without_hostname(self):
        rack2 = Rack.objects.create(building=self.building, name='R02', total_u_space=42)
        self.assertEqual(self.kvm(20).status_code, 200)
        r = self.post('/api/server/add/', {'rack_id': rack2.id, 'start_u': 20, 'specs': {'asset_type': 'kvm'}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(ServerAsset.objects.get(id=r.json()['id']).status, 'OPER')  # 상태 없으면 가동 중

    def test_kvm_unusable_and_back(self):
        sid = self.kvm(20, 'MAINT').json()['id']
        self.assertEqual(ServerAsset.objects.get(id=sid).status, 'MAINT')
        r = self.put(f'/api/server/update/{sid}/', {'start_u': 21, 'status': 'OPER', 'specs': {'asset_type': 'kvm'}})
        self.assertEqual(r.status_code, 200, r.content)
        k = ServerAsset.objects.get(id=sid)
        self.assertEqual((k.start_u, k.status), (21, 'OPER'))

    def test_kvm_overlap_rejected(self):
        self.add('db01', 20, 2)
        r = self.kvm(21)
        self.assertEqual(r.status_code, 400)
        self.assertIn('겹칩니다', r.json()['error'])

    def test_server_still_needs_hostname(self):
        r = self.post('/api/server/add/', {'rack_id': self.rack.id, 'start_u': 5, 'specs': {'asset_type': 'server'}})
        self.assertEqual(r.status_code, 400)
        self.assertIn('Hostname', r.json()['error'])


class RackAddCreatesHwTest(BaseTest):
    """사이트 현황 랙에 직접 추가한 서버·스토리지 → H/W 현황에도 (2026-12-24 강민수)"""
    def add(self, **kw):
        data = {'rack_id': self.rack.id, 'hostname': kw.pop('hostname', 'new01'), 'start_u': kw.pop('start_u', 1),
                'size_u': 1, 'status': kw.pop('status', 'OPER'), 'model_name': kw.pop('model_name', 'PowerEdge R650'),
                'specs': {'asset_type': kw.pop('asset_type', 'server'), 'serial_number': kw.pop('sn', ''),
                          'mgmt_ip': kw.pop('mgmt_ip', ''), **kw}}
        r = self.post('/api/server/add/', data)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_server_creates_hw_with_neighbor_site_group(self):
        nb = FieldAsset.objects.create(hostname='nb', site_group='S1 MiDEWS', product='MiDEWS', complex='기흥')
        ServerAsset.objects.create(rack=self.rack, hostname='nb', start_u=30, field_asset=nb)
        d = self.add(hostname='mid-07', sn='SNNEW001', mgmt_ip='10.0.0.7', status='SETUP')
        self.assertEqual(d['field_asset']['how'], 'created')
        fa = FieldAsset.objects.get(id=d['field_asset']['id'])
        self.assertEqual((fa.hostname, fa.hw_type, fa.serial_number, fa.site_group, fa.product, fa.status, fa.ipmi_ip),
                         ('mid-07', 'server', 'SNNEW001', 'S1 MiDEWS', 'MiDEWS', 'Setup 전', '10.0.0.7'))
        self.assertEqual(fa.complex, self.rack.building.campus.name)
        sv = ServerAsset.objects.get(hostname='mid-07')
        self.assertEqual((sv.field_asset_id, sv.specs['field_asset_id']), (fa.id, fa.id))
        self.assertIn('H/W 현황에 자동 등록', fa.history.first().history_change_reason)

    def test_storage_links_existing_same_serial(self):
        old = FieldAsset.objects.create(hostname='pure01', hw_type='storage', serial_number='pf-123', site_group='S1 MMS')
        d = self.add(hostname='pure01', sn='PF123', asset_type='storage', model_name='FA-X20R4')
        self.assertEqual((d['field_asset']['how'], d['field_asset']['id']), ('linked', old.id))
        self.assertEqual(FieldAsset.objects.count(), 1)

    def test_switch_not_added_and_rack_name_fallback(self):
        d = self.add(hostname='sw01', asset_type='switch', model_name='S5248F-ON')
        self.assertIsNone(d['field_asset'])
        self.assertFalse(FieldAsset.objects.filter(hostname='sw01').exists())
        self.rack.name = 'DAQ-RACK-01'
        self.rack.save()
        d = self.add(hostname='daq01', start_u=5)
        fa = FieldAsset.objects.get(id=d['field_asset']['id'])
        self.assertEqual((fa.site_group, fa.product), (f'{self.rack.building.name} DAQ', 'DAQ'))

    def test_update_links_old_unlinked_and_backfill_command(self):
        from io import StringIO
        from django.core.management import call_command
        a = ServerAsset.objects.create(rack=self.rack, hostname='old-a', start_u=10)
        ServerAsset.objects.create(rack=self.rack, hostname='old-b', start_u=12)
        ServerAsset.objects.create(rack=self.rack, hostname='old-sw', start_u=14, specs={'asset_type': 'switch'})
        r = self.put(f'/api/server/update/{a.id}/', {'hostname': 'old-a', 'start_u': 10})
        self.assertEqual(r.json()['field_asset']['how'], 'created')
        out = StringIO()
        call_command('link_rack_hw', stdout=out)
        self.assertIn('1대', out.getvalue())                       # old-b 만 (스위치 제외, old-a 는 이미 연결)
        self.assertFalse(FieldAsset.objects.filter(hostname='old-b').exists())
        call_command('link_rack_hw', apply=True, stdout=StringIO())
        self.assertTrue(ServerAsset.objects.get(hostname='old-b').field_asset_id)
        self.assertFalse(FieldAsset.objects.filter(hostname='old-sw').exists())


class HwSiteFillFromRackTest(BaseTest):
    """랙과 연결된 H/W 장비의 빈 단지·현장·제품을 랙 위치로 (2026-12-24 강민수: 랙 정보가 있는데 H/W 현장이 빈칸)"""
    def setUp(self):
        super().setUp()
        self.rack.name = 'DAQ-RACK-01'
        self.rack.save()

    def test_link_existing_fills_empty_site(self):
        old = FieldAsset.objects.create(hostname='srd-daq-01', serial_number='SNFILL1', site_group='', complex='', product='')
        r = self.post('/api/server/add/', {'rack_id': self.rack.id, 'hostname': 'srd-daq-01', 'start_u': 3, 'size_u': 1,
                                           'status': 'OPER', 'specs': {'asset_type': 'server', 'serial_number': 'SNFILL1'}})
        self.assertEqual(r.json()['field_asset']['how'], 'linked')
        old.refresh_from_db()
        self.assertEqual((old.complex, old.site_group, old.product),
                         (self.rack.building.campus.name, f'{self.rack.building.name} DAQ', 'DAQ'))
        self.assertIn('위치로 빈 칸 채움', old.history.first().history_change_reason)

    def test_existing_values_kept_and_neighbor_used(self):
        nb = FieldAsset.objects.create(hostname='nb', site_group='SRD DAQ', product='DAQ', complex='화성')
        ServerAsset.objects.create(rack=self.rack, hostname='nb', start_u=30, field_asset=nb)
        keep = FieldAsset.objects.create(hostname='k1', serial_number='SNK1', site_group='내가 쓴 현장', complex='', product='')
        self.post('/api/server/add/', {'rack_id': self.rack.id, 'hostname': 'k1', 'start_u': 5, 'size_u': 1,
                                       'specs': {'asset_type': 'server', 'serial_number': 'SNK1'}})
        keep.refresh_from_db()
        self.assertEqual((keep.site_group, keep.product), ('내가 쓴 현장', 'DAQ'))   # 있던 현장은 그대로, 빈 제품만

    def test_manual_place_fills_and_command_backfills(self):
        from io import StringIO
        from django.core.management import call_command
        a = FieldAsset.objects.create(hostname='mp1', model_name='R650', site_group='', complex='')
        r = self.post('/api/field-assets/place-manual/', {'items': [{'id': a.id, 'rack_id': self.rack.id, 'start_u': 8}]})
        self.assertEqual(r.status_code, 200, r.content)
        a.refresh_from_db()
        self.assertEqual(a.site_group, f'{self.rack.building.name} DAQ')
        # 예전 데이터: 연결은 됐는데 현장이 빈 H/W 장비 → link_rack_hw 로 채움
        b = FieldAsset.objects.create(hostname='legacy', site_group='', complex='', product='')
        ServerAsset.objects.create(rack=self.rack, hostname='legacy', start_u=12, field_asset=b)
        out = StringIO()
        call_command('link_rack_hw', stdout=out)
        self.assertIn('legacy: 단지 →', out.getvalue())
        b.refresh_from_db()
        self.assertEqual(b.site_group, '')                                 # 확인만
        call_command('link_rack_hw', apply=True, stdout=StringIO())
        b.refresh_from_db()
        self.assertEqual(b.site_group, f'{self.rack.building.name} DAQ')


class ModelSizeTest(TestCase):
    """모델명 → 높이(U) 자동 (2026-12-24 강민수)"""

    def setUp(self):
        from django.contrib.auth.models import User
        User.objects.create_user('ms', password='pw')
        self.client.login(username='ms', password='pw')

    def test_known_sizes(self):
        from .services import known_size_u, guess_size_u
        for name, u in [('DL360 Gen10', 1), ('ProLiant DL380 Gen10 Plus 8SFF CTO Svr', 2), ('PowerEdge R750 Server', 2),
                        ('FA-X10R2', 3), ('FA-M20R2', 3), ('Pure Storage', 3), ('FA X20 R4', 3),
                        ('MSA 2060 FC', 2), ('MSA Storage', 2), ('DS212-12', 2), ('NS224NSM8E', 2), ('Unity 380H', 2)]:
            self.assertEqual(known_size_u(name), u, name)
        self.assertIsNone(known_size_u('조립 PC'))
        self.assertIsNone(known_size_u(''))
        self.assertEqual(guess_size_u('조립 PC'), 1)

    def test_api(self):
        self.assertEqual(self.client.get('/api/model-size/', {'model': 'DL380 Gen11'}).json(), {'size_u': 2})
        self.assertEqual(self.client.get('/api/model-size/', {'model': 'VM'}).json(), {'size_u': None})
