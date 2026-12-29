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
from . import sizing as sz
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
        self.assertEqual(wb.sheetnames, ['가견적 산출서', '단가 근거', '설비 capa', '랙·전력 확인'])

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


STO = {'block': 'storage', 'name': 'DM-STO', 'maker': 'Pure', 'model': 'X20', 'qty': 1,
       'data': {'disks': [{'type': 'NVMe', 'size': 3.84, 'unit': 'TB', 'count': 10}]}}
WK = {'block': 'server', 'name': 'WK', 'maker': 'DELL', 'model': 'R470', 'qty': 2, 'per_equip': 50, 'base_qty': 2,
      'data': {'cpu': 'Xeon 6511P', 'cpu_qty': 1}}
ROWS = [{'name': '계측기 A', 'count': 120, 'daily': 2, 'days': 365},   # 120 × 730GB = 87,600GB
        {'name': '검사기 B', 'count': 80, 'gb': 100}]                    # 80 × 100GB = 8,000GB


class SizingTest(TestCase):
    def test_totals(self):
        t = sz.totals(ROWS)
        self.assertEqual(t['equip'], 200)
        self.assertEqual(t['gb'], 95600)

    def test_suggest_servers_and_disks(self):
        res = sz.suggest([WK, {**WK, 'name': 'DB-A/S', 'per_equip': 300, 'per_equip_even': True}, STO, DB], ROWS, margin=20)
        items = {x['name']: x for x in res['items']}
        self.assertEqual(items['WK']['suggest'], 4)          # ⌈200 ÷ 50⌉
        self.assertEqual(items['DB-A/S']['suggest'], 2)      # ⌈200 ÷ 300⌉=1 < 표준 2 → 2
        # usable = 95.6TB ÷ 0.8 = 119.5TB → 3.84TB × 0.7 = 2.688TB → 45개
        self.assertEqual(res['need_usable_tb'], 119.5)
        self.assertEqual(items['DM-STO']['suggest'], 45)
        self.assertEqual(items['DM-STO']['patch']['data']['disks'][0]['count'], 45)

    def test_even_and_existing_and_ratio(self):
        res = sz.suggest([{**WK, 'per_equip': 30, 'per_equip_even': True}, {**WK, 'name': 'OLD', 'origin': 'existing'},
                          {**STO, 'qty': 2, 'data': {'disks': [{'type': 'SSD', 'size': 7680, 'unit': 'GB', 'count': 4, 'ratio': 80}]}}], ROWS, 0)
        items = {x['name']: x for x in res['items']}
        self.assertEqual(items['WK']['suggest'], 8)          # ⌈200/30⌉=7 → 짝수 8
        self.assertNotIn('OLD', items)
        self.assertEqual(items['DM-STO']['suggest'], 8)      # 95.6 ÷ (7.68 × 0.8) = 15.6 → 16개 ÷ 2대 = 8

    def test_no_capa_or_storage(self):
        self.assertEqual(sz.suggest([WK], [])['items'], [])
        res = sz.suggest([WK], ROWS)
        self.assertTrue(any('스토리지 줄이 없습니다' in n for n in res['notes']))


class EquipCapaApiTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('u', password='p')
        self.client.force_login(self.user)

    def test_flow(self):
        r = self.client.post('/api/presales/equip-capa/', json.dumps({'title': '테일러 T1 DM 설비', 'site': 'T', 'building': 'T1',
                                                                      'product': 'DM', 'rows': ROWS + [{'name': '', 'count': ''}]}),
                             content_type='application/json')
        self.assertEqual(r.status_code, 201, r.content)
        e = r.json()['equip_capa']
        self.assertEqual(len(e['rows']), 2)                  # 빈 줄은 뺌
        self.assertEqual(e['totals']['equip'], 200)
        self.assertEqual(e['rows'][0]['gb_each'], 730)
        bad = self.client.put(f"/api/presales/equip-capa/{e['id']}/", json.dumps({'rows': [{'name': 'x', 'count': -1}]}),
                              content_type='application/json')
        self.assertEqual(bad.status_code, 400)
        # 가SPEC에 연결 → 제안 + 사양 줄의 설비 N대당 값은 넘길 때 빠짐
        p = sv.create_ps({'title': '가', 'equip_capa': e['id'], 'lines': [WK, STO]})
        self.assertEqual(p.lines[0]['per_equip'], 50)
        d = self.client.get(f'/api/presales/{p.id}/').json()['prespec']
        self.assertEqual(d['equip_capa_title'], '테일러 T1 DM 설비')
        self.assertEqual({x['name']: x['suggest'] for x in d['sizing']['items']}, {'WK': 4, 'DM-STO': 45})
        r = self.client.post(f'/api/presales/{p.id}/estimate/', json.dumps({'margin': 0}), content_type='application/json')
        self.assertEqual(r.json()['sizing']['need_usable_tb'], 95.6)
        r = self.client.post(f'/api/presales/{p.id}/hand-over/', '{}', content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        p.refresh_from_db()
        item = p.case.spec_items.get(block='server')
        self.assertEqual(item.qty, 2)
        # 지우기는 관리자 확인
        self.assertEqual(self.client.delete(f"/api/presales/equip-capa/{e['id']}/", '{}', content_type='application/json').status_code, 403)


class EquipStatsTest(TestCase):
    """설비 × STEP 실적 → 설비 줄 (12/29 샘플 데이터)"""
    def setUp(self):
        self.client.force_login(User.objects.create_user('s', password='p'))

    def test_derive_formula(self):
        rows, summ = sz.derive([{'equip': 'MDFS01', 'step': 'STP100', 'lots': 5, 'wafers': 105, 'defects': 5691},
                                {'equip': 'MDFS01', 'step': 'STP200', 'lots': 4, 'wafers': 84, 'defects': 6518}],
                               {'period_days': 1, 'days': 365, 'types': {'MDFS': {'mb_wafer': 50, 'kb_defect': 200, 'mb_lot': 10}}})
        r = rows[0]
        self.assertEqual((r['name'], r['type'], r['steps'], r['wafers'], r['defects']), ('MDFS01', 'MDFS', 2, 189, 12209))
        # (189×50 + 9×10 + 12209×200/1000) MB = 11,981.8MB → 11.982GB/일
        self.assertAlmostEqual(r['daily'], 11.982, places=3)
        self.assertEqual(sz.row_gb(r), r['daily'] * 365)
        self.assertEqual(sz.equip_type('MRVW04'), 'MRVW')
        self.assertEqual(sz.equip_type('EQ-12'), 'EQ')

    def test_sample_and_basis_change(self):
        r = self.client.post('/api/presales/equip-capa/', json.dumps({'sample': True}), content_type='application/json')
        self.assertEqual(r.status_code, 201, r.content)
        e = r.json()['equip_capa']
        self.assertTrue(e['title'].startswith('[샘플]'))
        self.assertEqual(len(e['stats']), 80)
        self.assertEqual(e['stat_summary']['equip'], 20)
        self.assertEqual(e['totals']['equip'], 20)
        self.assertEqual(sorted(t['type'] for t in e['stat_summary']['types']), ['MDFS', 'MRVW', 'MSBF', 'MSPC'])
        mdfs = next(t for t in e['stat_summary']['types'] if t['type'] == 'MDFS')
        self.assertEqual((mdfs['equip'], mdfs['wafers'], mdfs['defects']), (8, 2820, 185891))
        before = e['totals']['gb']
        # 직접 넣은 줄은 남고, 기준을 바꾸면 실적 줄만 다시 계산
        rows = e['rows'] + [{'name': '수동 설비', 'count': 2, 'gb': 100}]
        r = self.client.put(f"/api/presales/equip-capa/{e['id']}/", json.dumps({'rows': rows, 'basis': {'days': 730, 'types': {'MDFS': {'mb_wafer': 100}}}}),
                            content_type='application/json')
        e2 = r.json()['equip_capa']
        self.assertEqual(e2['totals']['equip'], 22)
        self.assertGreater(e2['totals']['gb'], before * 2)
        self.assertEqual(e2['basis']['types']['MDFS']['mb_wafer'], 100)
        self.assertEqual(e2['basis']['types']['MRVW']['mb_wafer'], 50)     # 바꾸지 않은 종류는 기본값
        self.assertEqual(len([x for x in e2['rows'] if x.get('src') == 'data']), 20)
        # 실적 지우기 → 직접 넣은 줄만
        r = self.client.put(f"/api/presales/equip-capa/{e['id']}/", json.dumps({'stats': []}), content_type='application/json')
        self.assertEqual(r.json()['equip_capa']['totals']['equip'], 2)

    def test_clean_stats(self):
        st = sv.clean_stats([['A01', 'S1', '1', '2', '3,000'], {'equip': 'A01', 'step': 'S1', 'lots': 1, 'wafers': 1, 'defects': 1}])
        self.assertEqual(st, [{'equip': 'A01', 'step': 'S1', 'lots': 2, 'wafers': 3, 'defects': 3001}])
        with self.assertRaises(ValidationError):
            sv.clean_stats([['', 'S1', 1, 1, 1]])
        with self.assertRaises(ValidationError):
            sv.clean_stats([['A', 'S1', -1, 1, 1]])


class HistoryTest(TestCase):
    def test_history_groups_and_counts(self):
        case = ReviewCase.objects.create(title='심의 A')
        for _ in range(2):
            SpecItem.objects.create(case=case, block='nw', kind='L2', name='SW', maker='Arista', model='DCS-7010TX-48', qty=1, data={'spec': '1G 48P'})
        SpecItem.objects.create(case=case, block='license', kind='OS', maker='RedHat', model='RHEL', qty=2, data={'version': '9.5', 'edition': 'Premium'})
        SpecItem.objects.create(case=case, block='storage', name='STO', maker='Pure', model='X20', qty=1,
                                data={'disks': [{'type': 'NVMe', 'size': 3.84, 'unit': 'TB', 'count': 10}]})
        StandardSpec.objects.create(product='DM', name='기본', lines=[KVM])
        h = sv.history()
        nw = h['nw']
        self.assertEqual(len(nw), 1)
        self.assertEqual((nw[0]['maker'], nw[0]['model'], nw[0]['data']['spec'], nw[0]['count']), ('Arista', 'DCS-7010TX-48', '1G 48P', 2))
        self.assertEqual(h['license'][0]['data']['version'], '9.5')
        self.assertEqual(h['storage'][0]['data']['disks'][0]['count'], 10)
        self.assertTrue(h['etc'][0]['src'].startswith('표준사양서'))


@override_settings(QUOTE_FILES_ROOT=TMP)
class QuoteLinkTest(TestCase):
    """가SPEC ↔ 넘긴 심의건 견적 (12/29)"""
    def setUp(self):
        self.user = User.objects.create_user('q', password='p')
        self.client.force_login(self.user)

    def test_diff(self):
        self.assertEqual(sv.diff(100, 110, 108), {'amount': 8, 'pct': 8.0, 'within': True})
        self.assertEqual(sv.diff(100, 110, 120)['within'], False)
        self.assertIsNone(sv.diff(0, 0, 10))

    def test_case_shows_prespec_and_prespec_shows_quotes(self):
        p = sv.create_ps({'title': '가', 'lines': [DB, KVM]})
        sv.hand_over(p, {}, user=self.user)
        p.refresh_from_db()
        c = self.client.get(f'/api/reviews/{p.case_id}/').json()
        self.assertEqual(c['prespec']['no'], p.no)
        self.assertEqual(c['prespec']['supply'], p.estimate['totals']['supply'])
        d = sv.ps_detail(p)
        self.assertEqual(d['actual']['quotes'], [])
        rnd = qs.create_round(p.case, user=self.user)
        qs.add_quote(rnd, make_tni_wb(), 'tni.xlsx', user=self.user)
        d = sv.ps_detail(PreSpec.objects.get(id=p.id))
        self.assertEqual(len(d['actual']['quotes']), 1)
        q = d['actual']['quotes'][0]
        self.assertEqual(q['vendor'], '티앤아이')
        if p.estimate['totals']['supply']:
            self.assertIn('pct', q['diff'])
        # 넘기지 않은 심의건은 prespec 없음
        other = ReviewCase.objects.create(title='직접')
        self.assertIsNone(self.client.get(f'/api/reviews/{other.id}/').json()['prespec'])


@override_settings(QUOTE_FILES_ROOT=TMP)
class CalibrationTest(TestCase):
    """구역별 차이 + 실적 보정 (12/29)"""
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.user = User.objects.create_user('c', password='p')
        qs.add_price_quotes(make_tni_wb(), 'TNI_견적_20260616.xlsx')   # 가견적 단가
        # 테스트 견적서는 사양(DB·KVM 2줄)보다 줄이 훨씬 많아 짝 없는 줄 제외 기준·비율 범위를 풀어 둠
        from unittest import mock
        for name, val in (('CAL_UNMAPPED', 1.0), ('CAL_RANGE', (0, 99)), ('CAL_BLOCK_RANGE', (0, 99))):
            patcher = mock.patch.object(sv, name, val)
            patcher.start()
            self.addCleanup(patcher.stop)

    def handed(self, title):
        p = sv.create_ps({'title': title, 'lines': [DB, KVM], 'contingency': 10})
        sv.hand_over(p, {}, user=self.user)
        p.refresh_from_db()
        rnd = qs.create_round(p.case, user=self.user)
        q = qs.add_quote(rnd, make_tni_wb(), 'tni.xlsx', user=self.user)
        qs.adopt(q)
        return p

    def test_block_split_and_rows(self):
        p = self.handed('A')
        a = sv.actual_quotes(p)
        blocks = {r['block']: r for r in a['quotes'][0]['blocks']}
        self.assertIn('server', blocks)
        self.assertEqual(blocks['server']['est'], round(p.estimate['subtotals']['server']))
        self.assertIsNotNone(blocks['server']['pct'])
        self.assertEqual(sv.block_rows({'server': 100}, {'server': 120, 'unmapped': 5})[1]['label'], '짝 없는 줄')

    def test_calibration_and_default_contingency(self):
        from django.core.cache import cache
        self.assertEqual(sv.calibration()['n'], 0)
        self.handed('A')
        cache.clear()
        c1 = sv.calibration()
        self.assertEqual(c1["n"], 1, c1)
        self.assertIsNone(c1['suggest_contingency'])         # 2건 미만이면 추천 안 함
        self.assertIn('server', c1['blocks'])
        self.handed('B')
        cache.clear()
        c2 = sv.calibration()
        self.assertEqual(c2['n'], 2)
        self.assertTrue(5 <= c2['suggest_contingency'] <= 30)
        # 새 가SPEC은 추천 예비율이 기본값, 직접 넣으면 그 값
        self.assertEqual(sv.create_ps({'title': 'C'}).contingency, c2['suggest_contingency'])
        self.assertEqual(sv.create_ps({'title': 'D', 'contingency': 7}).contingency, 7)
        # 보정 가견적 = 소계 × 구역 비율
        est = {'subtotals': {'server': 1000, 'etc': 0}, 'contingency': 10}
        cal = {'n': 2, 'overall': 1.1, 'blocks': {'server': {'ratio': 0.8}}}
        self.assertEqual(sv.calibrated(est, cal), {'supply': 800, 'total': 880, 'by_block': {'server': {'ratio': 0.8, 'amount': 800}}, 'n': 2})
        self.assertIsNone(sv.calibrated(est, {'n': 0}))
        # 자기 자신은 표본에서 뺌
        p = PreSpec.objects.get(title='A')
        cache.clear()
        self.assertEqual(sv.ps_detail(p)['calibration']['n'], 1)


class CalibrationGuardTest(TestCase):
    def test_skip_unreliable(self):
        from unittest import mock
        from django.core.cache import cache
        cache.clear()
        case = ReviewCase.objects.create(title='x')
        PreSpec.objects.create(no='PS-26-901', title='a', case=case, estimate={'subtotals': {'server': 100}, 'totals': {}})
        from reviews.models import Quote
        fake_q = mock.Mock(vendor='V', id=1, round=None)
        with mock.patch.object(Quote.objects, 'filter') as f, mock.patch('reviews.quote_service.round_summary', return_value={}), \
                mock.patch.object(sv, 'block_split', return_value={1: {'server': 100, 'unmapped': 50}}):
            f.return_value.select_related.return_value.first.return_value = fake_q
            c = sv._calibration()
        self.assertEqual(c['n'], 0)
        self.assertTrue(c['skipped'][0]['reason'].startswith('짝 없는 줄'))
