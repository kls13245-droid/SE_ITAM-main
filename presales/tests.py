import io
import json
import shutil
import tempfile
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from openpyxl import load_workbook

from assets.models import Building, Campus, Rack, ServerAsset
from assets.services import ValidationError
from catalog.models import DirectPrice
from core.models import CodeName
from reviews import quote_service as qs
from reviews.models import ReviewCase, SpecItem
from reviews.quote_testdata import make_tni_wb

from . import capa as cp
from . import pricing
from . import services as sv
from .models import PreSpec, StandardSpec

TMP = tempfile.mkdtemp(prefix='presales-test-')

# 테일러 DM25 같은 구성 (가SPEC 줄 = 구매 사양 줄 모양)
DB = {'block': 'server', 'name': 'T1-DM25-DB-A/S', 'maker': 'DELL', 'model': 'PowerEdge R470', 'qty': 2,
      'data': {'cpu': 'Xeon 6511P', 'cpu_qty': 1, 'mem': '16', 'mem_qty': 8, 'os': 'RHEL 9.2',
               'disks': [{'type': 'SSD', 'size': 960, 'unit': 'GB', 'qty': 4}]}}
KVM = {'block': 'etc', 'kind': 'KVM', 'name': 'KVM', 'maker': 'ATEN', 'model': 'CL5716M', 'qty': 1, 'data': {}}
SW = {'block': 'nw', 'kind': 'L2', 'name': '1G L2', 'maker': 'Arista', 'model': 'DCS-7010TX-48', 'qty': 1, 'data': {}}
WIN = {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server DSP', 'qty': 4,
       'data': {'version': '2025', 'basis': ''}}
OWN = {'block': 'license', 'kind': 'SW', 'maker': '미래로시스템', 'model': 'DM', 'qty': 1, 'data': {}}


@override_settings(QUOTE_FILES_ROOT=TMP)
class PricingTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        qs.add_price_quotes(make_tni_wb(), 'TNI_견적_20260616.xlsx')

    def test_model_keys(self):
        self.assertEqual(pricing.model_keys('ProLiant DL380 Gen11'), ['DL380GEN11', 'DL380'])
        self.assertEqual(pricing.model_keys('PowerEdge R470'), ['R470'])
        self.assertEqual(pricing.model_keys('CL5716M'), ['CL5716M'])

    def test_server_from_parts(self):
        """서버 = 본체(서버 묶음 Mainboard·Service 대당) + CPU·메모리·디스크 부품 단가"""
        est = pricing.estimate([DB], today=date(2026, 7, 1))
        row = est['rows'][0]
        names = {p['name'].split(' ')[0]: p for p in row['parts']}
        self.assertEqual(names['본체']['unit'], 3_000_000)      # (Base·NIC·PERC + Warranty) / 대수
        self.assertEqual(names['CPU']['unit'], 1_000_000)
        self.assertEqual(names['메모리']['amount'], 4_000_000)  # 16GB 500,000 × 8
        self.assertEqual(names['디스크']['amount'], 1_600_000)  # 960GB SSD 400,000 × 4
        self.assertEqual(row['unit'], 3_000_000 + 1_000_000 + 4_000_000 + 1_600_000)
        self.assertEqual(row['amount'], row['unit'] * 2)
        self.assertEqual(row['state'], 'ok')

    def test_items_and_totals(self):
        est = pricing.estimate([DB, KVM, SW, OWN], contingency=10, today=date(2026, 7, 1))
        kvm, sw, own = est['rows'][1], est['rows'][2], est['rows'][3]
        self.assertEqual(kvm['unit'], 1_000_000)
        self.assertEqual(sw['unit'], 2_000_000)
        self.assertEqual(own['state'], 'own')
        t = est['totals']
        self.assertEqual(t['supply'], est['rows'][0]['amount'] + 3_000_000)
        self.assertEqual(t['contingency'], round(t['supply'] * 0.1))
        self.assertEqual(t['vat'], round(t['total'] * 0.1))
        self.assertEqual(est['coverage']['rate'], 100)

    def test_old_and_missing(self):
        est = pricing.estimate([DB, {**KVM, 'model': 'XYZ-없음'}], today=date(2027, 6, 1))
        self.assertEqual(est['rows'][0]['state'], 'old')          # 180일 넘음
        self.assertEqual(est['rows'][1]['state'], 'none')
        self.assertEqual(est['coverage']['missing'], 1)

    def test_manual_price_and_existing(self):
        est = pricing.estimate([{**KVM, 'model': 'XYZ', 'unit_price': 777}, {**DB, 'origin': 'existing'}])
        self.assertEqual(est['rows'][0]['state'], 'manual')
        self.assertEqual(est['rows'][0]['amount'], 777)
        self.assertEqual(est['rows'][1]['state'], 'existing')
        self.assertEqual(est['rows'][1]['amount'], 0)

    def test_direct_price_license(self):
        DirectPrice.objects.create(key='win_dsp', unit_price=1_234_000, base_date=date(2026, 6, 1))
        est = pricing.estimate([{**WIN, 'data': {'version': '2025', 'basis': ''}}], today=date(2026, 7, 1))
        self.assertEqual(est['rows'][0]['unit'], 1_234_000)
        self.assertEqual(est['rows'][0]['amount'], 1_234_000 * 4)

    def test_basis(self):
        qs.add_price_quotes(make_tni_wb(samsung=True), 'TNI_견적_20260901.xlsx')
        latest = pricing.estimate([DB], basis='latest', today=date(2026, 10, 1))
        avg = pricing.estimate([DB], basis='avg3', today=date(2026, 10, 1))
        self.assertTrue(latest['rows'][0]['unit'] and avg['rows'][0]['unit'])
        self.assertEqual(latest['rows'][0]['parts'][0]['src']['date'], '2026-09-01')


class CapaTest(TestCase):
    def test_auto_free_u_and_check(self):
        c = Campus.objects.create(name='테일러')
        b = Building.objects.create(campus=c, name='T1')
        r = Rack.objects.create(building=b, name='R1', total_u_space=42)
        ServerAsset.objects.create(rack=r, model_name='R470', start_u=1, size_u=2)
        ServerAsset.objects.create(model_name='R470', size_u=2)   # 랙에 없는 장비는 세지 않음
        a = cp.auto_capa('T', 'T1')
        self.assertEqual((a['racks'], a['total_u'], a['used_u'], a['free_u']), (1, 42, 2, 40))
        res = cp.check([DB, KVM], 'T', 'T1')
        u = next(x for x in res['rows'] if x['key'] == 'u')
        self.assertEqual(u['need'], 3)          # R470 1U ×2 + KVM 1U
        self.assertEqual(u['state'], 'ok')
        self.assertEqual(res['state'], 'unknown')   # 전력·포트·IP 미입력
        sv.save_capa({'site': 'T', 'building': 'T1', 'free_u': 2, 'free_power_w': 100000, 'free_ports': 100, 'free_ips': 100})
        res = cp.check([DB, KVM], 'T', 'T1')
        self.assertEqual(res['state'], 'short')     # 직접 넣은 남은 U 2 < 3
        with self.assertRaises(ValidationError):
            sv.save_capa({'site': 'T', 'building': 'P1'})


@override_settings(QUOTE_FILES_ROOT=TMP)
class FlowTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        self.client.force_login(self.user)
        CodeName.objects.create(code='SECT1X', name='테일러 T1')

    def post(self, url, data):
        return self.client.post(url, json.dumps(data), content_type='application/json')

    def test_standard_from_case_to_prespec_to_handover(self):
        case = ReviewCase.objects.create(title='DM25 테일러 심의', product='DM')
        SpecItem.objects.create(case=case, block='server', name='DB', maker='DELL', model='R470', qty=2, data=DB['data'])
        SpecItem.objects.create(case=case, block='etc', kind='KVM', name='KVM', model='CL5716M', qty=1, data={})
        r = self.post('/api/presales/standards/', {'product': 'DM', 'name': 'DM 기본', 'from_case': case.id})
        self.assertEqual(r.status_code, 201, r.content)
        std = StandardSpec.objects.get()
        self.assertEqual(len(std.lines), 2)
        self.assertNotIn('id', std.lines[0])
        # 같은 이름을 다시 만들면 버전이 오름
        self.post('/api/presales/standards/', {'product': 'DM', 'name': 'DM 기본', 'from_std': std.id})
        self.assertEqual(StandardSpec.objects.order_by('-version').first().version, 2)

        r = self.post('/api/presales/', {'title': '테일러 DM 증설', 'line_code': 'SECT1X', 'site': 'T', 'building': 'T1',
                                         'standard': std.id, 'kind': '증설'})
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()['prespec']
        self.assertTrue(d['no'].startswith('PS-'))
        self.assertEqual(d['line_name'], '테일러 T1')
        self.assertEqual(d['product'], 'DM')
        self.assertIn('estimate', d)
        self.assertIn('capa', d)
        p = PreSpec.objects.get()

        # 사양 고치기 + 직접 단가
        lines = d['lines']
        lines[1]['unit_price'] = 900000
        r = self.client.put(f'/api/presales/{p.id}/', json.dumps({'lines': lines}), content_type='application/json')
        self.assertEqual(r.json()['prespec']['estimate']['rows'][1]['state'], 'manual')

        # 저장 없이 계산
        r = self.post(f'/api/presales/{p.id}/estimate/', {'lines': lines, 'contingency': 0})
        self.assertEqual(r.json()['estimate']['totals']['contingency'], 0)

        # 확정 → 사양을 고치면 확정이 풀림
        r = self.post(f'/api/presales/{p.id}/confirm/', {})
        self.assertEqual(r.json()['prespec']['status'], 'DONE')
        self.client.put(f'/api/presales/{p.id}/', json.dumps({'contingency': 5}), content_type='application/json')
        p.refresh_from_db()
        self.assertEqual(p.status, 'DRAFT')

        # 엑셀
        r = self.client.get(f'/api/presales/{p.id}/excel/')
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(io.BytesIO(r.content))
        self.assertEqual(wb.sheetnames, ['가견적 산출서', '단가 근거', 'capa 확인'])

        # 없는 PJT 코드면 아무것도 만들지 않음
        n = ReviewCase.objects.count()
        r = self.post(f'/api/presales/{p.id}/hand-over/', {'pjts': ['H26-NOPE-00-01']})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(ReviewCase.objects.count(), n)

        # PJT 코드 없이 넘기기 → 심의건 + 구매 사양 (직접 단가 칸은 넘기지 않음)
        r = self.post(f'/api/presales/{p.id}/hand-over/', {})
        self.assertEqual(r.status_code, 200, r.content)
        p.refresh_from_db()
        self.assertEqual(p.status, 'HANDED')
        self.assertEqual(p.case.spec_items.count(), 2)
        self.assertEqual(p.case.status, 'DRAFT')
        self.assertIn(p.no, p.case.note)
        self.assertTrue(p.estimate)
        # 넘긴 뒤에는 사양을 못 고치고, 지울 수 없음
        r = self.client.put(f'/api/presales/{p.id}/', json.dumps({'lines': []}), content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.delete(f'/api/presales/{p.id}/').status_code, 400)
        # 넘기기 전 가SPEC 지우기는 관리자 확인
        q = sv.create_ps({'title': '지울 것'})
        self.assertEqual(self.client.delete(f'/api/presales/{q.id}/', '{}', content_type='application/json').status_code, 403)
        User.objects.create_user('adm', password='pw', is_staff=True)
        r = self.client.delete(f'/api/presales/{q.id}/', json.dumps({'admin_username': 'adm', 'admin_password': 'pw'}),
                               content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.post(f'/api/presales/{p.id}/hand-over/', {}).status_code, 400)

    def test_numbering_and_validation(self):
        self.assertEqual(sv.next_no(date(2026, 12, 28)), 'PS-26-001')
        sv.create_ps({'title': 'a'})
        sv.create_ps({'title': 'b'})
        self.assertEqual(sv.next_no(), f"PS-{date.today():%y}-003")
        with self.assertRaises(ValidationError):
            sv.create_ps({'title': ''})
        with self.assertRaises(ValidationError):
            sv.create_ps({'title': 'x', 'site': 'Z'})
        with self.assertRaises(ValidationError):
            sv.create_ps({'title': 'x', 'contingency': 200})
        with self.assertRaises(ValidationError):
            sv.clean_lines([{'block': 'nope'}])

    def test_meta_and_capa_api(self):
        r = self.client.get('/api/presales/meta/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()['sites']), 8)
        r = self.client.put('/api/presales/capa/', json.dumps({'site': 'P', 'building': 'P1', 'free_power_w': 7040}),
                            content_type='application/json')
        self.assertEqual(r.json()['row']['free_power_w'], 7040)
        sv.create_ps({'title': '목록 금액', 'lines': [KVM]})
        r = self.client.get('/api/presales/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['items'][0]['total'], 0)   # 단가 없음 → 0 (계산은 됨)

    def test_login_required(self):
        self.client.logout()
        self.assertEqual(self.client.get('/api/presales/').status_code, 401)
