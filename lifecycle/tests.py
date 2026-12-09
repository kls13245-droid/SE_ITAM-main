"""수명 주기·S/W 관리대장 (2026-12-09)"""
import datetime
import io
import json

import openpyxl
from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from assets.models import FieldAsset
from catalog.models import ModelLifecycle, PartCode
from core.models import PjtCode

from . import crypto, importer, services
from .models import License, LicenseAllocation, LicenseKey, LicenseKeyAccess, LicensePeriod, WarrantyPeriod

SECRET = Fernet.generate_key().decode()
TODAY = datetime.date.today()


def d(days):
    return (TODAY + datetime.timedelta(days=days)).isoformat()


def monday_xlsx(board, groups, header):
    """monday '엑셀로 내보내기'와 같은 모양: 보드 이름 → (그룹 제목 → 머리글 → 항목 → 하위 아이템 머리글) 반복."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([board])
    ws.append([])
    for title, items in groups:
        ws.append([title])
        ws.append(header)
        for it in items:
            ws.append(it)
        ws.append(['', 'Subitems', 'Owner', '상태', 'Date'])
        ws.append([])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


EOL_HEADER = ['Name', 'Subitems', 'EOL(단종)', 'EOSL(서비스만료)', '대체품', '비고']
EOL_FILE = lambda: monday_xlsx('SE파트 - H/W EOL 및 EOSL', [  # noqa: E731
    ('HPE Server', [
        ['HPE DL20 GEN10', '', '2024-06-24', '2026-01-08', '', ''],
        ['HPE DL360 GEN11', '', '2026-05-01', '2031-05-01', '', '2024-10-30 연장 업데이트'],
    ]),
    ('DELL SERVER', [
        ['R350', '', '2024-08-01', '', '', ''],
        ['R760', '', '', '', '', 'N/A'],
    ]),
    ('Storage', [
        ['PURESTRAOGE FA-420', '', '2016-08-01', '2021-08-01', '', ''],
        ['NETAPP AFF250A', '', '2025-11-07', '2030-11-30', 'A30', 'N/A'],
        ['NETAPP A30', '', '', '', '', ''],
    ]),
    ('GPU', [
        ['A30', '', '2024-05-31', '2028-06-30', 'L40', 'DAQ7.0 , ADC6.0,MIDEWS,AMADEUS'],
        ['L40', '', '2025-12-31', '', 'L40S', ''],
        ['L40S', '', '', '', '', ''],
    ]),
    ('Switch', [
        ['L2 Switch Aruba Instatnt On 1830 48G', '', '', '', '', 'N/A'],
        ['L2 10G Switch Dell Switch S4148F-ON', '', '2028-05-31', '', '', 'N/A'],
        ['SAN Switch MDS-9148T', '', '', '', '', 'N/A'],
    ]),
], EOL_HEADER)

SUB_HEADER = ['Name', 'Subitems', '사람', '제품', '라이센스 키', '만료일', '수량(Core)', '상태', 'VER']
VS8 = 'VMware vSphere 8 Standard Subscription (Supports vCenter Server 8.0.0a and above)'
SUB_FILE = lambda: monday_xlsx('[라이센스]구독 라이센스 관리', [  # noqa: E731
    ('VM 구독 라이센스', [
        ['NRD-V', '', '', '', 'AAAAA-BBBBB-CCCCC-DDDDD-11111', '2029-12-23', '224', '', VS8],
        ['NRD-K', '', '', '', 'AAAAA-BBBBB-CCCCC-DDDDD-22222', '2030-02-28', '640', '', VS8],
        ['온양 검사', '', '', '', '', '2030-02-14', '64', '', VS8],
    ]),
    ('레드헷 구독 라이센스', [['아이템 4', '', '', '', '', '', '', '', '']]),
], SUB_HEADER)


@override_settings(LICENSE_KEY_SECRET=SECRET)
class Base(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('pjs', password='pw', is_staff=True)
        self.user = User.objects.create_user('kjg', password='pw')
        self.c = Client()
        self.c.force_login(self.admin)

    def post(self, url, data, client=None):
        return (client or self.c).post(url, json.dumps(data), content_type='application/json')

    def put(self, url, data):
        return self.c.put(url, json.dumps(data), content_type='application/json')

    def upload(self, kind, data, apply=False, client=None):
        f = SimpleUploadedFile('board.xlsx', data)
        return (client or self.c).post(f'/api/lifecycle/import/{kind}/', {'file': f, **({'apply': '1'} if apply else {})})


class EolImportTest(Base):
    def test_preview_then_apply(self):
        r = self.upload('eol', EOL_FILE())
        self.assertEqual(r.status_code, 200, r.content)
        res = r.json()
        self.assertFalse(res['applied'])
        self.assertEqual(res['read'], 13)
        self.assertEqual(ModelLifecycle.objects.count(), 0)
        rows = {x['source_name']: x for x in res['rows']}
        self.assertEqual((rows['HPE DL20 GEN10']['maker'], rows['HPE DL20 GEN10']['model']), ('HPE', 'DL20 GEN10'))
        self.assertEqual((rows['R350']['maker'], rows['R350']['category']), ('Dell', 'server'))
        self.assertEqual((rows['PURESTRAOGE FA-420']['maker'], rows['PURESTRAOGE FA-420']['model']), ('Pure Storage', 'FA-420'))
        self.assertEqual(rows['L2 Switch Aruba Instatnt On 1830 48G']['model'], 'Instant On 1830 48G')
        self.assertEqual((rows['SAN Switch MDS-9148T']['maker'], rows['SAN Switch MDS-9148T']['model']), ('Cisco', 'MDS-9148T'))
        self.assertEqual(rows['L2 10G Switch Dell Switch S4148F-ON']['model'], 'S4148F-ON')
        self.assertEqual(rows['R760']['announce'], 'none')           # N/A + 날짜 없음 = 미발표
        self.assertEqual(rows['NETAPP A30']['announce'], 'unknown')  # 빈칸 = 미확인
        self.assertEqual(rows['NETAPP AFF250A']['announce'], 'announced')

        r = self.upload('eol', EOL_FILE(), apply=True)
        self.assertTrue(r.json()['applied'])
        self.assertEqual(ModelLifecycle.objects.count(), 13)
        # 'A30'은 GPU(NVIDIA)와 NetApp 두 개 → 대체품은 같은 분류에서 찾는다
        gpu_a30 = ModelLifecycle.objects.get(category='gpu', model='A30')
        self.assertEqual(gpu_a30.maker, 'NVIDIA')
        self.assertEqual(gpu_a30.successor.model, 'L40')
        self.assertEqual(gpu_a30.successor.successor.model, 'L40S')
        aff = ModelLifecycle.objects.get(model='AFF250A')
        self.assertEqual((aff.successor.category, aff.successor.maker), ('storage', 'NetApp'))
        self.assertIn('DAQ7.0', gpu_a30.note)
        dl360 = ModelLifecycle.objects.get(model='DL360 GEN11')
        self.assertIn('연장', dl360.history.first().history_change_reason)

    def test_reimport_is_idempotent(self):
        self.upload('eol', EOL_FILE(), apply=True)
        res = self.upload('eol', EOL_FILE()).json()
        self.assertEqual((res['created'], res['updated'], res['unchanged']), (0, 0, 13))
        self.upload('eol', EOL_FILE(), apply=True)
        self.assertEqual(ModelLifecycle.objects.count(), 13)

    def test_admin_only(self):
        c = Client()
        c.force_login(self.user)
        self.assertEqual(self.upload('eol', EOL_FILE(), client=c).status_code, 403)

    def test_not_a_monday_file(self):
        wb = openpyxl.Workbook()
        wb.active.append(['아무', '표'])
        out = io.BytesIO()
        wb.save(out)
        r = self.upload('eol', out.getvalue())
        self.assertEqual(r.status_code, 400)
        self.assertIn('머리글', r.json()['error'])


class SubImportTest(Base):
    def test_preview_hides_keys_and_apply_encrypts(self):
        res = self.upload('sub', SUB_FILE()).json()
        self.assertEqual((res['created'], res['skipped'], res['keys']), (3, 1, 2))
        self.assertNotIn('BBBBB', json.dumps(res))
        nrd = next(x for x in res['rows'] if x['name'] == 'NRD-V')
        self.assertEqual((nrd['maker'], nrd['product_name'], nrd['version'], nrd['edition']),
                         ('VMware', 'VMware vSphere', '8', 'Standard'))
        self.assertTrue(nrd['has_key'])

        self.upload('sub', SUB_FILE(), apply=True)
        self.assertEqual(License.objects.count(), 3)
        lic = License.objects.get(name='NRD-K')
        self.assertEqual((lic.kind, lic.quantity, lic.basis), ('subscription', 640, 'core'))
        self.assertEqual(lic.periods.get().end, datetime.date(2030, 2, 28))
        key = lic.keys.get()
        self.assertNotIn('BBBBB', key.secret)
        self.assertEqual(crypto.decrypt(key.secret), 'AAAAA-BBBBB-CCCCC-DDDDD-22222')
        self.assertEqual(key.hint, '2222')
        self.assertEqual(LicenseKeyAccess.objects.filter(action='import').count(), 2)
        # 두 번 넣어도 줄·기간·키가 늘지 않음
        self.upload('sub', SUB_FILE(), apply=True)
        self.assertEqual((License.objects.count(), LicensePeriod.objects.count(), LicenseKey.objects.count()), (3, 3, 2))

    @override_settings(LICENSE_KEY_SECRET='')
    def test_refuse_keys_without_crypto(self):
        r = self.upload('sub', SUB_FILE(), apply=True)
        self.assertEqual(r.status_code, 400)
        self.assertIn('ITAM_LICENSE_KEY', r.json()['error'])
        self.assertEqual(License.objects.count(), 0)


class LicenseStateTest(Base):
    def make(self, kind='subscription', **kw):
        return License.objects.create(kind=kind, product_name='Windows Server', quantity=kw.pop('quantity', 16), **kw)

    def test_subscription_status(self):
        lic = self.make()
        st = lambda: services.license_state(lic, list(lic.periods.all()), [])  # noqa: E731
        self.assertEqual(st()['status'], 'no_period')
        LicensePeriod.objects.create(license=lic, kind='use', end=TODAY - datetime.timedelta(days=1))
        self.assertEqual(st()['status'], 'expired')
        LicensePeriod.objects.create(license=lic, kind='use', end=TODAY + datetime.timedelta(days=30), reason='renew')
        self.assertEqual(st()['status'], 'soon')       # 기간을 쌓으면 가장 늦은 종료일이 지금 값
        LicensePeriod.objects.create(license=lic, kind='use', end=TODAY + datetime.timedelta(days=400), reason='renew')
        self.assertEqual(st()['status'], 'active')

    def test_perpetual_support_end_keeps_use(self):
        lic = self.make('perpetual', form='vl')
        st = lambda: services.license_state(lic, list(lic.periods.all()), [])  # noqa: E731
        self.assertEqual(st()['status'], 'no_support')
        LicensePeriod.objects.create(license=lic, kind='support', end=TODAY - datetime.timedelta(days=5))
        self.assertEqual(st()['status_label'], '지원 종료 (사용 가능)')

    def test_api_create_with_first_period_and_over_allocation(self):
        r = self.post('/api/lifecycle/licenses/', {
            'kind': 'perpetual', 'product_name': 'Windows Server', 'version': '2022', 'edition': 'Standard',
            'basis': 'core', 'quantity': 16, 'form': 'oem', 'period': {'end': d(500), 'reason': 'new'}})
        self.assertEqual(r.status_code, 201, r.content)
        lic = r.json()['license']
        self.assertEqual((lic['status'], lic['bound']), ('supported', True))
        # OEM은 S/N 필수
        r = self.post(f"/api/lifecycle/licenses/{lic['id']}/allocations/", {'hostname': 'T1-DB-A', 'quantity': 16})
        self.assertEqual(r.status_code, 400)
        r = self.post(f"/api/lifecycle/licenses/{lic['id']}/allocations/",
                      {'serial_number': 'SN1', 'quantity': 16, 'installed_version': '2019'})
        self.assertIn('다운그레이드', r.json()['warnings'][0])
        r = self.post(f"/api/lifecycle/licenses/{lic['id']}/allocations/", {'serial_number': 'SN2', 'quantity': 4})
        warns = ' '.join(r.json()['warnings'])
        self.assertIn('보유 수량 16보다 많이', warns)
        self.assertIn('귀속', warns)
        self.assertTrue(r.json()['license']['over'])

    def test_pjt_must_be_registered(self):
        r = self.post('/api/lifecycle/licenses/', {'kind': 'subscription', 'product_name': 'RHEL', 'pjt_code': 'H26-XXX'})
        self.assertEqual(r.status_code, 400)
        p = PjtCode.objects.create(monday_item_id='1', code='H26-SECS5L-ADC60-51', customer='SEC', line='S5L')
        r = self.post('/api/lifecycle/licenses/', {'kind': 'subscription', 'product_name': 'RHEL', 'pjt_code': p.code})
        self.assertEqual(r.json()['license']['pjt_code'], p.code)

    def test_pjt_search_all_suffixes(self):
        PjtCode.objects.create(monday_item_id='a', code='H26-SECS5L-ADC60-01', suffix='01')
        PjtCode.objects.create(monday_item_id='b', code='H26-SECS5L-ADC60-51', suffix='51')
        main = [c['code'] for c in self.c.get('/api/core/pjt-codes/search/?q=SECS5L').json()['codes']]
        every = [c['code'] for c in self.c.get('/api/core/pjt-codes/search/?all=1&q=SECS5L').json()['codes']]
        self.assertEqual(main, ['H26-SECS5L-ADC60-01'])
        self.assertEqual(sorted(every), ['H26-SECS5L-ADC60-01', 'H26-SECS5L-ADC60-51'])

    def test_alerts_persist(self):
        lic = self.make('perpetual', form='oem', quantity=8)
        LicenseAllocation.objects.create(license=lic, serial_number='A', quantity=8)
        LicenseAllocation.objects.create(license=lic, serial_number='B', quantity=8, end=TODAY - datetime.timedelta(days=1))
        alerts = self.c.get(f'/api/lifecycle/licenses/{lic.id}/').json()['license']['alerts']
        self.assertEqual(len(alerts), 1)       # 수량은 해제된 줄을 빼면 8/8, 귀속 경고만
        self.assertIn('귀속', alerts[0])

    def test_delete_needs_admin_confirm(self):
        lic = self.make()
        r = self.c.delete(f'/api/lifecycle/licenses/{lic.id}/', json.dumps({}), content_type='application/json')
        self.assertEqual(r.status_code, 403)
        r = self.c.delete(f'/api/lifecycle/licenses/{lic.id}/',
                          json.dumps({'admin_username': 'pjs', 'admin_password': 'pw'}), content_type='application/json')
        self.assertEqual(r.status_code, 200)


class KeyTest(Base):
    def test_key_masked_reveal_logged_any_user(self):
        lic = License.objects.create(kind='subscription', product_name='vSphere')
        r = self.post(f'/api/lifecycle/licenses/{lic.id}/keys/', {'label': 'vCenter', 'key': 'ZZZZZ-YYYYY-12345'})
        self.assertEqual(r.status_code, 201)
        detail = self.c.get(f'/api/lifecycle/licenses/{lic.id}/').json()['license']
        self.assertNotIn('ZZZZZ', json.dumps(detail))
        self.assertEqual(detail['keys'][0]['masked'], '••••-2345')
        # 로그인한 일반 사용자도 볼 수 있고 (12/9 결정), 볼 때마다 기록
        c = Client()
        c.force_login(self.user)
        r = self.post(f"/api/lifecycle/keys/{detail['keys'][0]['id']}/reveal/", {'action': 'copy'}, client=c)
        self.assertEqual(r.json()['key'], 'ZZZZZ-YYYYY-12345')
        log = self.c.get(f'/api/lifecycle/licenses/{lic.id}/key-log/').json()['log']
        self.assertEqual([x['action'] for x in log], ['copy', 'create'])
        self.assertEqual(log[0]['user'], 'kjg')
        # 지워도 기록은 남음
        self.c.delete(f"/api/lifecycle/keys/{detail['keys'][0]['id']}/")
        self.assertEqual(LicenseKeyAccess.objects.filter(license=lic).count(), 3)

    def test_anonymous_cannot_reveal(self):
        lic = License.objects.create(kind='subscription', product_name='vSphere')
        k = LicenseKey.objects.create(license=lic, secret=crypto.encrypt('SECRET-1'), hint='T-1')
        r = Client().post(f'/api/lifecycle/keys/{k.id}/reveal/', '{}', content_type='application/json')
        self.assertEqual(r.status_code, 401)


class ModelLifecycleTest(Base):
    def test_date_change_needs_reason_and_history(self):
        r = self.post('/api/lifecycle/models/', {'category': 'server', 'maker': 'Dell', 'model': 'R760'})
        m = r.json()['model']
        self.assertEqual(m['announce'], 'unknown')
        url = f"/api/lifecycle/models/{m['id']}/"
        body = {'category': 'server', 'maker': 'Dell', 'model': 'R760', 'eosl_date': '2032-01-31'}
        self.assertEqual(self.put(url, body).status_code, 400)
        r = self.put(url, {**body, 'reason': '제조사 공지'})
        self.assertEqual(r.json()['model']['announce'], 'announced')
        hist = self.c.get(url + 'history/').json()['history']
        self.assertEqual(hist[0]['reason'], '제조사 공지')
        self.assertEqual(hist[0]['changes'][0]['field'], 'EOSL')

    def test_duplicate_and_self_successor(self):
        m = ModelLifecycle.objects.create(category='gpu', maker='NVIDIA', model='L40')
        r = self.post('/api/lifecycle/models/', {'category': 'gpu', 'maker': 'nvidia', 'model': 'l40'})
        self.assertEqual(r.status_code, 400)
        r = self.put(f'/api/lifecycle/models/{m.id}/', {'category': 'gpu', 'maker': 'NVIDIA', 'model': 'L40',
                                                         'successor_id': m.id})
        self.assertEqual(r.status_code, 400)

    def test_impact_counts_devices(self):
        m = ModelLifecycle.objects.create(category='server', maker='HPE', model='DL360 GEN10',
                                          eosl_date=TODAY - datetime.timedelta(days=10), announce='announced')
        FieldAsset.objects.create(hostname='T1-DB-A', model_name='HPE ProLiant DL360 Gen10', serial_number='S1')
        FieldAsset.objects.create(hostname='T1-DB-S', model_name='DL380 Gen10', serial_number='S2')
        self.assertEqual(services.impact_counts([m])[m.id], 1)
        r650 = ModelLifecycle.objects.create(category='server', maker='Dell', model='R650')
        a30 = ModelLifecycle.objects.create(category='gpu', maker='NVIDIA', model='A30')
        FieldAsset.objects.create(hostname='T1-AP-01', model_name='Dell PowerEdge R650', serial_number='S3')
        counts = services.impact_counts([r650, a30])
        self.assertEqual((counts[r650.id], counts[a30.id]), (1, 0))   # 짧은 이름은 낱말로만
        items = self.c.get('/api/lifecycle/expiries/?days=90').json()['items']
        self.assertTrue(any(i['type'] == 'model' and i['step'] == 'over' for i in items))


class WarrantyAndExpiryTest(Base):
    def test_warranty_periods_stack(self):
        self.post('/api/lifecycle/warranties/', {'serial_number': 'CN123', 'hostname': 'T1-DB-A', 'end': d(20)})
        self.post('/api/lifecycle/warranties/', {'serial_number': 'cn123', 'end': d(400), 'reason': 'extend'})
        rows = self.c.get('/api/lifecycle/warranties/').json()['warranties']
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['end'], rows[0]['status'], len(rows[0]['periods'])), (d(400), 'active', 2))

    def test_expiry_list_mixes_types(self):
        lic = License.objects.create(kind='subscription', product_name='vSphere', name='NRD-V', quantity=224)
        LicensePeriod.objects.create(license=lic, kind='use', end=TODAY + datetime.timedelta(days=25))
        WarrantyPeriod.objects.create(serial_number='SN9', end=TODAY + datetime.timedelta(days=55))
        ModelLifecycle.objects.create(category='gpu', maker='NVIDIA', model='L40',
                                      eol_date=TODAY + datetime.timedelta(days=80), announce='announced')
        res = self.c.get('/api/lifecycle/expiries/?days=90').json()
        self.assertEqual([i['type'] for i in res['items']], ['license', 'warranty', 'model'])
        self.assertEqual([i['step'] for i in res['items']], [30, 60, 90])
        self.assertEqual(res['counts'], {'over': 0, '30': 1, '60': 1, '90': 1})

    def test_seed_from_field_assets(self):
        FieldAsset.objects.create(hostname='A', serial_number='S1', warranty_end=TODAY)
        FieldAsset.objects.create(hostname='B', serial_number='', warranty_end=TODAY)
        FieldAsset.objects.create(hostname='C', serial_number='S3')
        r = self.post('/api/lifecycle/import/field-warranty/', {}).json()
        self.assertEqual((r['count'], r['no_serial'], r['applied']), (1, 1, False))
        self.post('/api/lifecycle/import/field-warranty/', {'apply': True})
        self.post('/api/lifecycle/import/field-warranty/', {'apply': True})
        self.assertEqual(WarrantyPeriod.objects.count(), 1)


class SplitNameTest(TestCase):
    def test_product_split(self):
        self.assertEqual(importer.split_product('Red Hat Enterprise Linux 9 Standard'),
                         ('Red Hat', 'Red Hat Enterprise Linux', '9', 'Standard'))
