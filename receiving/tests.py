"""발주·납품 비교·입고 장비 (2026-12-08 DB 재설계)"""
import json

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase

from assets.models import Building, Campus, Rack, ServerAsset
from reviews.models import ReviewCase, SpecItem

from . import services, spec_keys
from .models import CheckLine, Project, ReceivingUnit

R760 = 'Dell PowerEdge R760'


class Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('kms', password='pw')
        self.case = ReviewCase.objects.create(title='P2F MMS 서버 교체')
        SpecItem.objects.create(case=self.case, block='server', order=0, maker='Dell', model=R760, qty=6,
                                data={'cpu': 'Xeon Gold 6430', 'cpu_qty': 2, 'mem': '32GB', 'mem_qty': 16,
                                      'nics': [{'model': '10G 2P', 'qty': 1}], 'os': 'Windows Server 2022'})
        SpecItem.objects.create(case=self.case, block='storage', order=1, maker='Dell', model='ME5024', qty=1)
        SpecItem.objects.create(case=self.case, block='nw', order=2, maker='Cisco', model='N9K-C93180YC-FX3', qty=2)
        self.project = Project.objects.create(project_code='P-2026-0412', case=self.case, name='평택 P2')
        self.po = services.make_po(self.project, self.user)

    def delivery(self, **over):
        rows = [
            {'block': 'server', 'maker': 'Dell', 'model': R760, 'qty': 6,
             'specs': {'CPU': 'Xeon Gold 6438Y+ × 2', '메모리': '32GB × 16', 'OS': 'Windows Server 2022'}},
            {'block': 'storage', 'maker': 'Dell', 'model': 'ME5012', 'qty': 1},
            {'block': 'nw', 'maker': 'Cisco', 'model': 'N9K-C93180YC-FX3', 'qty': 2, 'serial_number': 'NW-1, NW-2'},
            {'block': 'etc', 'maker': 'Dell', 'model': 'ReadyRails', 'qty': 6},
        ]
        return services.add_doc(self.project, 'DELIVERY', over.get('rows', rows), self.user, doc_no='DL-1203')


class PoTest(Base):
    def test_po_is_snapshot_of_review(self):
        items = list(self.po.items.all())
        self.assertEqual([i.model for i in items], [R760, 'ME5024', 'N9K-C93180YC-FX3'])
        self.assertEqual(items[0].specs['CPU'], 'Xeon Gold 6430 × 2')
        self.assertEqual(items[0].specs['NIC'], '10G 2P × 1')
        self.assertEqual(items[0].spec_item.case, self.case)
        self.assertEqual(services.po_changes(self.po), [])

    def test_review_change_after_po_is_reported(self):
        it = SpecItem.objects.get(case=self.case, block='server')
        it.qty = 8
        it.save()
        changes = services.po_changes(self.po)
        self.assertEqual(len(changes), 1)
        self.assertIn(R760, changes[0]['what'])

    def test_po_cannot_be_uploaded(self):
        with self.assertRaises(services.ValidationError):
            services.add_doc(self.project, 'PO', [{'model': 'x'}])


class CompareTest(Base):
    def test_auto_compare(self):
        rnd = services.compare(self.project, self.po, self.delivery())
        prod = {ln.base_value or ln.target_value: ln.result for ln in rnd.lines.filter(level='PRODUCT')}
        self.assertEqual(prod[f'{R760} × 6'], 'same')
        self.assertEqual(prod['ME5024 × 1'], 'product')        # 다른 제품 (같은 구역 순서로 짝지음)
        self.assertEqual(prod['N9K-C93180YC-FX3 × 2'], 'same')
        self.assertEqual(prod['ReadyRails × 6'], 'added')
        items = {ln.field: ln.result for ln in rnd.lines.filter(level='ITEM', base_item__model=R760)}
        self.assertEqual(items['CPU'], 'changed')
        self.assertEqual(items['메모리'], 'same')
        self.assertEqual(items['NIC'], 'missing')

    def test_qty_difference(self):
        rows = [{'block': 'server', 'model': R760, 'qty': 4}]
        rnd = services.compare(self.project, self.po, self.delivery(rows=rows))
        self.assertEqual(rnd.lines.get(level='PRODUCT', base_item__model=R760).result, 'qty')
        self.assertEqual(rnd.lines.get(level='PRODUCT', base_item__model='ME5024').result, 'missing')

    def test_confirm_needs_reasons_then_creates_units(self):
        rnd = services.compare(self.project, self.po, self.delivery())
        with self.assertRaises(services.ValidationError):
            services.confirm(rnd, self.user)
        for ln in services.missing_reasons(rnd):
            services.set_reason(ln, '대체 모델', self.user)
        units = services.confirm(rnd, self.user)
        # 서버 6 + 스토리지 1 + 스위치 2 = 9대 (ETC 레일은 입고 장비 아님)
        self.assertEqual(len(units), 9)
        nw = ReceivingUnit.objects.filter(block='nw').order_by('seq')
        self.assertEqual([u.serial_number for u in nw], ['NW-1', 'NW-2'])
        self.assertEqual(ReceivingUnit.objects.filter(block='server').first().spec_item.block, 'server')
        # 두 번 확정해도 늘지 않음
        self.assertEqual(services.confirm(rnd, self.user), [])
        with self.assertRaises(services.ValidationError):
            services.set_reason(rnd.lines.first(), 'x')

    def test_confirm_blocked_when_review_changed(self):
        rnd = services.compare(self.project, self.po, self.delivery())
        for ln in services.missing_reasons(rnd):
            services.set_reason(ln, '사유', self.user)
        it = SpecItem.objects.get(case=self.case, block='storage')
        it.model = 'ME5012'
        it.save()
        with self.assertRaises(services.ValidationError) as e:
            services.confirm(rnd, self.user)
        self.assertIn('ADB 심의', str(e.exception))


class UnitTest(Base):
    def setUp(self):
        super().setUp()
        rnd = services.compare(self.project, self.po, self.delivery())
        for ln in services.missing_reasons(rnd):
            services.set_reason(ln, '사유')
        services.confirm(rnd)
        self.a, self.b = ReceivingUnit.objects.filter(block='server')[:2]

    def test_serial_unique(self):
        services.save_unit(self.a, {'serial_number': 'SN-1'})
        with self.assertRaises(services.ValidationError):
            services.save_unit(self.b, {'serial_number': 'sn-1'})
        # 빈 값은 여러 대 허용
        services.save_unit(self.b, {'serial_number': ''})
        self.assertIsNone(ReceivingUnit.objects.get(id=self.b.id).serial_number)

    def test_hostname_ip_port_warn_only(self):
        services.save_unit(self.a, {'hostname': 'DB01', 'ipmi_ip': '10.0.0.1', 'switch_port': 'SW1-1'})
        w = services.save_unit(self.b, {'hostname': 'db01', 'ipmi_ip': '10.0.0.1', 'switch_port': 'sw1-1'})
        self.assertEqual(len(w), 3)
        self.assertEqual(ReceivingUnit.objects.get(id=self.b.id).hostname, 'db01')

    def test_serial_seen_on_rack_server_warns(self):
        rack = Rack.objects.create(building=Building.objects.create(campus=Campus.objects.create(name='C'), name='B'), name='R')
        ServerAsset.objects.create(rack=rack, hostname='old', model_name='R660', start_u=1, specs={'serial_number': 'SN-X'})
        w = services.save_unit(self.a, {'serial_number': 'SN-X'})
        self.assertTrue(any('랙 장비' in x for x in w))


class ApiTest(TestCase):
    def setUp(self):
        User.objects.create_user('kms', password='pw')
        self.c = Client(enforce_csrf_checks=True)
        token = self.c.get('/api/csrf/').json()['csrf_token']
        r = self.c.post('/api/login/', json.dumps({'username': 'kms', 'password': 'pw'}),
                        content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.token = r.json()['csrf_token']
        self.case = ReviewCase.objects.create(title='T', status='DONE')   # 발주는 심의가 완료된 건만 (2026-12-18)
        SpecItem.objects.create(case=self.case, block='server', model=R760, qty=2)
        # 새 프로젝트 코드는 심의가 완료된 심의건에 정해 둔 PJT 코드에서 고른다 (2026-12-18)
        from core.models import PjtCode
        from reviews.models import ReviewCasePjt
        for i, code in enumerate(('P-1', 'P-9', 'D-1')):
            p = PjtCode.objects.create(monday_item_id=f't{i}', code=code, suffix='01')
            ReviewCasePjt.objects.create(case=self.case, order=i, code=code, pjt=p)

    def call(self, method, url, data=None):
        if method == 'get':
            return self.c.get(url)
        return getattr(self.c, method)(url, json.dumps(data or {}), content_type='application/json',
                                       HTTP_X_CSRFTOKEN=self.token)

    def test_flow(self):
        r = self.call('post', '/api/receiving/projects/', {'project_code': 'P-1', 'case_id': self.case.id})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.call('post', '/api/receiving/projects/', {'project_code': 'p-1'}).status_code, 400)
        po = self.call('post', '/api/receiving/projects/P-1/po/').json()
        self.assertFalse(po['stale'])
        dl = self.call('post', '/api/receiving/projects/P-1/docs/', {
            'kind': 'DELIVERY', 'received_on': '2026-12-03',
            'items': [{'block': 'server', 'model': R760, 'qty': 1}]}).json()
        rnd = self.call('post', '/api/receiving/projects/P-1/compare/',
                        {'base_doc_id': po['id'], 'target_doc_id': dl['id']}).json()
        self.assertEqual(rnd['missing_reasons'], 1)
        self.assertEqual(self.call('post', f"/api/receiving/rounds/{rnd['id']}/confirm/").status_code, 400)
        line = next(ln for ln in rnd['lines'] if ln['needs_reason'])
        self.assertEqual(self.call('put', f"/api/receiving/lines/{line['id']}/", {'reason': '1대 추후 납품'}).status_code, 200)
        ok = self.call('post', f"/api/receiving/rounds/{rnd['id']}/confirm/").json()
        self.assertEqual((ok['status'], ok['units_created']), ('CONFIRMED', 1))
        unit = self.call('get', '/api/receiving/projects/P-1/').json()['units'][0]
        r = self.call('put', f"/api/receiving/units/{unit['id']}/", {'serial_number': 'SN-1', 'hostname': 'DB01'})
        self.assertEqual(r.json()['serial_number'], 'SN-1')
        self.assertEqual(CheckLine.objects.filter(reason='1대 추후 납품').count(), 1)

    def test_login_required(self):
        self.assertEqual(Client().get('/api/receiving/projects/').status_code, 401)


class SpecKeyTest(SimpleTestCase):
    """항목 글자 → 비교용 열쇠 (입고 1-1)"""

    def test_cpu(self):
        k = spec_keys.field_key
        self.assertEqual(k('CPU', 'Xeon Gold 6430 × 2'), '6430×2')
        self.assertEqual(k('CPU', 'Intel Xeon 6511P 2.3GHz 16-core 150W Processor for HPE × 1'), '6511P×1')
        self.assertEqual(k('CPU', 'Xeon 6511P'), '6511P×1')
        self.assertEqual(k('CPU', 'Xeon Gold 6438Y+ × 2'), '6438Y+×2')

    def test_memory(self):
        k = spec_keys.field_key
        self.assertEqual(k('메모리', 'DDR5 32 × 4'), '32GB×4')
        self.assertEqual(k('메모리', '32GB × 16'), '32GB×16')
        self.assertEqual(k('메모리', 'Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE × 2'), '64GB×2')

    def test_disk_list(self):
        k = spec_keys.field_key
        self.assertEqual(k('디스크', '3.84 TB NVMe × 2'), '3840GB NVME×2')
        self.assertEqual(k('디스크', '960 GB SSD × 2, 1.2TB HDD × 2'), '1200GB HDD×2, 960GB SSD×2')

    def test_nic_hba_psu(self):
        k = spec_keys.field_key
        self.assertEqual(k('NIC', '10/25G 2p × 2'), '25G 2P×2')
        self.assertEqual(k('NIC', '10G 2Port × 1'), '10G 2P×1')
        self.assertEqual(k('NIC', '25G 2P × 1, 25G 2P × 1'), '25G 2P×2')
        self.assertEqual(k('HBA', '32G 2p FC × 1'), '32G 2P×1')
        self.assertEqual(k('전원', '800W × 2'), '800W×2')

    def test_unparsable_is_none(self):
        self.assertIsNone(spec_keys.field_key('CPU', '고객 지정'))
        self.assertIsNone(spec_keys.field_key('전원', '이중화'))

    def test_same_by_key(self):
        s = spec_keys.same_by_key
        self.assertEqual(s('CPU', 'Xeon 6511P × 1', 'Intel Xeon 6511P 2.3GHz 16-core × 1'), 'same')
        self.assertEqual(s('메모리', '32GB × 4', '64GB × 2'), 'changed')
        self.assertEqual(s('전원', '이중화', '800W × 2'), 'unsure')
        self.assertEqual(s('NIC', '10G 2P × 1', ''), 'missing')
        self.assertEqual(s('NIC', '', '10G 2P × 1'), 'added')
        self.assertEqual(s('OS', 'Windows Server 2022', 'windows server 2022'), 'same')
        self.assertEqual(s('OS', 'Windows Server 2022', 'Rocky 9'), 'changed')


def _parts(rows):
    return [{'part_no': no, 'name': name, 'qty': float(q), 'serial': ''} for no, name, q in rows]


DB_PARTS = _parts([
    ('P71437-B21', 'HPE ProLiant Compute DL320 Gen12 SFF Configure-to-order Server', 2),
    ('P74505-B21', 'Intel Xeon 6511P 2.3GHz 16-core 150W Processor for HPE', 1),
    ('P71956-B21', 'HPE ProLiant Compute DL320 Gen12 Performance Heat Sink Kit', 1),
    ('P80763-B21', 'Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE', 2),
    ('P75084-B21', 'HPE ProLiant Compute DL3XX Gen12 1U 8SFF x1 Tri-Mode U.3 L-Shaped Backplane Kit', 1),
    ('P75090-B21', 'HPE ProLiant Compute DL320 Gen12 8SFF x1 U.3 OROC Cable Kit', 1),
    ('P78806-B21', 'HPE 3.84TB NVMe Gen4 High Performance Read Intensive SFF BC U.3 Static PM1753 SSD', 2),
    ('P47789-B21', 'HPE MR216i-o Gen11 x16 Lanes without Cache OCP SPDM Storage Controller', 1),
    ('P71430-B21', 'HPE ProLiant Compute DL3X0 Gen12 x16 PCIe Primary Riser Kit', 1),
    ('P72152-B21', 'HPE ProLiant Compute DL320 Gen12 SP x16 PCIe Secondary Riser Kit', 1),
    ('P71426-B21', 'HPE ProLiant Compute DL3X0 Gen12 OCP SlotB MCIO Cable Kit', 1),
    ('P10106-B21', 'Intel E810-XXVDA2 Ethernet 10/25Gb 2-port SFP28 OCP3 Adapter for HPE', 1),
    ('P08443-B21', 'Intel E810-XXVDA2 Ethernet 10/25Gb 2-port SFP28 Adapter for HPE', 1),
    ('455883-B21', 'HPE BladeSystem c-Class 10Gb SFP+ SR Transceiver', 2),
    ('845398-B21', 'HPE 25Gb SFP28 SR 100m Transceiver', 2),
    ('S4S01A', 'HPE SN1620E 32Gb 2p FC SecureHBA', 1),
    ('P76981-B21', 'HPE ProLiant Compute iLO7 DC-SCM FIO Management Module Kit', 1),
    ('P71958-B21', 'HPE ProLiant Compute Gen12 1U High Performance Fan Kit', 7),
    ('P73190-B21', 'HPE 800W M-CRPS Platinum Hot Plug Power Supply Kit', 2),
    ('P52349-B21', 'HPE Easy Install Rail 1 Kit', 1),
    ('P50450-B21', 'HPE ProLiant Gen11 1U Common Bezel Kit', 1),
    ('512485-B21', 'HPE iLO Advanced 1-server License with 1yr Support on iLO Licensed Features', 1),
    ('H44TKE', 'HPE 5 Year Tech Care Basic wDMR DL320 Gen12 SP HW Service', 1),
])

CTRL_PARTS = _parts([
    ('P65392-B21', 'HPE ProLiant DL20 Gen11 4SFF Hot Plug Configure-to-order Server', 1),
    ('P77166-B21', 'Intel Xeon 6349P 3.6GHz 6-core 65W FIO Processor for HPE', 1),
    ('P64339-F21', 'HPE 32GB (1x32GB) Dual Rank x8 DDR5-4800 CAS-40-39-39 Unbuffered Standard FIO Memory Kit', 1),
    ('P28586-B21', 'HPE 1.2TB SAS 12G Mission Critical 10K SFF BC 3-year Warranty Multi Vendor HDD', 2),
    ('P47789-B21', 'HPE MR216i-o Gen11 x16 Lanes without Cache OCP SPDM Storage Controller', 1),
    ('P52753-B21', 'HPE ProLiant DL320 Gen11 x16 FHHL Riser Kit', 1),
    ('P10106-B21', 'Intel E810-XXVDA2 Ethernet 10/25Gb 2-port SFP28 OCP3 Adapter for HPE', 1),
    ('P08443-B21', 'Intel E810-XXVDA2 Ethernet 10/25Gb 2-port SFP28 Adapter for HPE', 1),
    ('865408-B21', 'HPE 500W Flex Slot Platinum Hot Plug Low Halogen Power Supply Kit', 2),
    ('H42PJE', 'HPE 5 Year Tech Care Basic wDMR DL20 Gen11 HW Service', 1),
])


class DeliveryPartsTest(SimpleTestCase):
    """납품확인서 부품 줄 → 사양 항목 (입고 1-1)"""

    def test_db_server(self):
        from .delivery_pdf import specs_from_parts
        self.assertEqual(specs_from_parts(DB_PARTS), {
            'CPU': 'Xeon 6511P × 1', '메모리': '64GB × 2', '디스크': '3.84TB NVMe × 2',
            'NIC': '25G 2P × 2', 'HBA': '32G 2P × 1', '전원': '800W × 2'})

    def test_control_server(self):
        from .delivery_pdf import specs_from_parts
        sp = specs_from_parts(CTRL_PARTS)
        self.assertEqual(sp['CPU'], 'Xeon 6349P × 1')
        self.assertEqual(sp['메모리'], '32GB × 1')
        self.assertEqual(sp['디스크'], '1.2TB HDD × 2')
        self.assertEqual(sp['전원'], '500W × 2')
        self.assertNotIn('HBA', sp)

    def test_display_rekeys_like_review(self):
        from .delivery_pdf import specs_from_parts
        sp = specs_from_parts(DB_PARTS)
        same = spec_keys.same_by_key
        self.assertEqual(same('CPU', 'Xeon 6511P × 1', sp['CPU']), 'same')
        self.assertEqual(same('메모리', 'DDR5 64 × 2', sp['메모리']), 'same')
        self.assertEqual(same('디스크', '3.84 TB NVMe × 2', sp['디스크']), 'same')
        self.assertEqual(same('NIC', '10/25G 2p × 2', sp['NIC']), 'same')
        self.assertEqual(same('HBA', '32G 2p × 1', sp['HBA']), 'same')

    def test_server_model(self):
        from .delivery_pdf import server_model
        self.assertEqual(server_model('HPE ProLiant Compute DL320 Gen12 SFF Configure-to-order Server'), 'DL320 Gen12')
        self.assertEqual(server_model('HPE ProLiant DL20 Gen11 4SFF Hot Plug Configure-to-order Server'), 'DL20 Gen11')
        self.assertEqual(server_model('Dell PowerEdge R760 Server'), 'R760')


TESTDATA = __import__('pathlib').Path(__file__).resolve().parent / 'testdata'


class DeliveryParseTest(SimpleTestCase):
    """납품확인서 글자 줄 → 묶음 목록 (입고 1-1)"""

    def lines(self):
        return (TESTDATA / 'tobedone_sample.txt').read_text(encoding='utf-8').splitlines()

    def test_meta_and_groups(self):
        from .delivery_pdf import parse_lines
        p = parse_lines(self.lines())
        self.assertEqual(p['meta']['received_on'], '2026-12-03')
        self.assertEqual(p['meta']['vendor'], '투비던아이티')
        self.assertEqual(p['meta']['title'], '천안S-PKG연구소 DM25')
        names = [(g['name'], g['block'], g['model'], g['qty']) for g in p['groups']]
        self.assertEqual(names[:3], [('DB 서버', 'server', 'DL320 Gen12', 2), ('Service 서버', 'server', 'DL320 Gen12', 3),
                                     ('Control 서버', 'server', 'DL20 Gen11', 1)])
        self.assertIn(('넷앱 스토리지', 'storage', 'NetApp A30', 1), names)
        self.assertIn(('SAN Switch', 'nw', 'Cisco MDS 9148T 32G FC switch, w/ 24 active ports', 2), names)
        self.assertIn(('25G Switch', 'nw', 'Dell EMC 스위치 S5224F-ON 스위치, 24x 25GbE SFP28, 2x PSU', 1), names)
        self.assertEqual(len([n for n in names if n[0] == '랙 옵션' and n[1] == 'etc']), 4)

    def test_server_group_details(self):
        from .delivery_pdf import parse_lines
        g = parse_lines(self.lines())['groups']
        svc = g[1]
        self.assertTrue(svc['summary'].startswith('DL320gen12 16core'))
        self.assertEqual(len(svc['parts']), 23)
        self.assertEqual(svc['specs']['메모리'], '96GB × 1')
        self.assertEqual(svc['parts'][0]['part_no'], 'P71437-B21')
        self.assertEqual(g[0]['specs']['NIC'], '25G 2P × 2')

    def test_serials_and_continuation(self):
        from .delivery_pdf import parse_lines
        g = {x['model']: x for x in parse_lines(self.lines())['groups']}
        self.assertEqual(g['Cisco MDS 9148T 32G FC switch, w/ 24 active ports']['serials'], ['FLM30123SWG', 'FLM30123ULY'])
        netapp = g['NetApp A30']
        self.assertEqual(netapp['serials'], [])
        self.assertEqual(netapp['specs'], {'디스크': '1.92TB NVMe × 20'})
        self.assertIn('Usable 26TB', ' '.join(p['name'] for p in netapp['parts']))

    def test_page_header_inside_group(self):
        from .delivery_pdf import parse_lines
        lines = self.lines()
        i = next(n for n, ln in enumerate(lines) if ln.startswith('P78806-B21'))   # DB 서버 중간
        cut = lines[:i] + ['1 / 2', lines[0], '물품납품(설치) 인수 확인서', 'PRODUCT ID MODEL NAME Q\'TY REMARK'] + lines[i:]
        db = parse_lines(cut)['groups'][0]
        self.assertEqual(len(db['parts']), 23)
        self.assertEqual(db['specs']['디스크'], '3.84TB NVMe × 2')

    def test_unknown_format(self):
        from .delivery_pdf import UnknownFormat, parse_lines
        with self.assertRaises(UnknownFormat):
            parse_lines(['견적서', '품목 수량 단가', 'A 1 100'])
        with self.assertRaises(UnknownFormat):
            parse_lines([])

    def test_to_items(self):
        from .delivery_pdf import parse_lines, to_items
        items = to_items(parse_lines(self.lines()))
        db = items[0]
        self.assertEqual((db['block'], db['name'], db['model'], db['qty'], db['part_no']),
                         ('server', 'DB 서버', 'DL320 Gen12', 2, 'P71437-B21'))
        self.assertEqual(db['maker'], 'HPE')
        self.assertEqual(len(db['parts']), 23)
        san = next(i for i in items if i['model'].startswith('Cisco MDS'))
        self.assertEqual(san['serial_number'], 'FLM30123SWG, FLM30123ULY')
        self.assertEqual(san['maker'], 'Cisco')


class DeliveryQtyColumnTest(SimpleTestCase):
    """이름이 길어 수량 칸까지 넘친 줄 (실제 샘플: 'FIO Memo1ry Kit') — 수량은 Q'TY 칸 위치로 가른다"""

    def test_control_server_all_parts(self):
        from .delivery_pdf import parse_lines
        lines = (TESTDATA / 'tobedone_sample.txt').read_text(encoding='utf-8').splitlines()
        ctrl = parse_lines(lines)['groups'][2]
        self.assertEqual(ctrl['name'], 'Control 서버')
        self.assertEqual(len(ctrl['parts']), 17)
        self.assertEqual(ctrl['specs'], {'CPU': 'Xeon 6349P × 1', '메모리': '32GB × 1', '디스크': '1.2TB HDD × 2',
                                         'NIC': '25G 2P × 2', '전원': '500W × 2'})

    def test_qty_chars_taken_from_column(self):
        from .delivery_pdf import _line_with_qty
        def ch(t, x):
            return {'text': t, 'x0': x, 'x1': x + 5, 'top': 100.0}
        chars = [ch(c, 300 + i * 6) for i, c in enumerate('Memo')] + [ch('1', 410)] + \
                [ch(c, 430 + i * 6) for i, c in enumerate('ry')]
        text, qty = _line_with_qty(chars, (403, 432))
        self.assertEqual((text.replace(' ', ''), qty), ('Memory', '1'))


class DeliveryCompareTest(TestCase):
    """심의(심의 자료) ↔ 읽은 납품확인서 대조 (입고 1-1)"""

    def setUp(self):
        self.user = User.objects.create_user('kms2', password='pw')
        self.case = ReviewCase.objects.create(title='천안 S-PKG DM25')
        srv = dict(case=self.case, block='server', maker='HPE')
        base = {'cpu': 'Xeon 6511P', 'cpu_qty': 1, 'disks': [{'type': 'NVMe', 'size': 3.84, 'unit': 'TB', 'qty': 2}],
                'nics': [{'model': '10/25G 2p', 'qty': 2}], 'hbas': [{'model': '32G 2p', 'qty': 1}], 'os': 'Rocky 9'}
        SpecItem.objects.create(order=0, name='DB 서버', model='DL320 Gen12', qty=2,
                                data={**base, 'mem': '64GB', 'mem_qty': 2}, **srv)
        SpecItem.objects.create(order=1, name='Service 서버', model='DL320 Gen12', qty=3,
                                data={**base, 'mem': '96GB', 'mem_qty': 1}, **srv)
        SpecItem.objects.create(order=2, name='Control', model='HPE ProLiant DL20 Gen11', qty=1,
                                data={'cpu': 'Xeon 6349P', 'cpu_qty': 1, 'mem': 'DDR5 32', 'mem_qty': 1,
                                      'disks': [{'type': 'HDD', 'size': 1.2, 'unit': 'TB', 'qty': 2}],
                                      'nics': [{'model': '25G 2Port', 'qty': 2}]}, **srv)
        SpecItem.objects.create(case=self.case, block='storage', order=3, maker='NetApp', model='A30', qty=1,
                                data={'disks': [{'type': 'NVMe', 'size': 1.92, 'unit': 'TB', 'qty': 20}]})
        self.project = Project.objects.create(project_code='DM25', case=self.case, name='천안')
        self.po = services.make_po(self.project, self.user)

    def delivery(self, edit=None):
        from .delivery_pdf import parse_lines, to_items
        items = to_items(parse_lines((TESTDATA / 'tobedone_sample.txt').read_text(encoding='utf-8').splitlines()))
        if edit:
            edit(items)
        return services.add_doc(self.project, 'DELIVERY', items, self.user)

    def lines(self, rnd):
        prod = {(ln.base_item.name if ln.base_item else ln.target_item.name): ln.result
                for ln in rnd.lines.filter(level='PRODUCT') if (ln.base_item and ln.base_item.block != 'etc')}
        items = {(ln.base_item.name, ln.field): ln.result for ln in rnd.lines.filter(level='ITEM')}
        return prod, items

    def test_names_and_parts_saved(self):
        doc = self.delivery()
        db = doc.items.get(order=0)
        self.assertEqual((db.name, db.summary[:10], len(db.parts)), ('DB 서버', 'DL320gen12', 23))
        self.assertEqual(self.po.items.get(order=0).name, 'DB 서버')

    def test_sample_matches_review(self):
        prod, items = self.lines(services.compare(self.project, self.po, self.delivery()))
        self.assertEqual(prod['DB 서버'], 'same')
        self.assertEqual(prod['Service 서버'], 'same')
        self.assertEqual(prod['Control'], 'same')                 # 'Control' ↔ 'Control 서버', 모델 표기 달라도
        self.assertEqual(items[('Service 서버', '메모리')], 'same')   # DB·Service 엇갈리지 않음
        self.assertNotIn(('DB 서버', 'OS'), items)                 # 납품확인서엔 OS 없음
        self.assertNotIn(('Control', '전원'), items)               # 심의에 없는 항목은 대조 안 함
        self.assertNotIn(('Control', 'HBA'), items)
        self.assertTrue(all(r == 'same' for r in items.values()), items)

    def test_maker_in_model_name_is_same_product(self):
        rnd = services.compare(self.project, self.po, self.delivery())
        st = rnd.lines.get(level='PRODUCT', base_item__model='A30')
        self.assertEqual((st.target_item.model, st.result), ('NetApp A30', 'same'))
        self.assertEqual(rnd.lines.get(parent=st, field='디스크').result, 'same')
        self.assertEqual(services.norm_model('Cisco MDS 9148T'), services.norm_model('MDS 9148T'))

    def test_switch_model_inside_description(self):
        SpecItem.objects.create(case=self.case, block='nw', order=4, maker='Dell', model='S5224F-ON', qty=1)
        SpecItem.objects.create(case=self.case, block='nw', order=5, maker='Cisco', model='MDS 9148T', qty=2)
        SpecItem.objects.create(case=self.case, block='nw', order=6, maker='Aruba', model='1960 48G', qty=1)
        self.po = services.make_po(self.project, self.user)
        rnd = services.compare(self.project, self.po, self.delivery())
        res = {ln.base_item.model: (ln.target_item.model if ln.target_item else None, ln.result)
               for ln in rnd.lines.filter(level='PRODUCT', base_item__block='nw')}
        self.assertEqual(res['MDS 9148T'], ('Cisco MDS 9148T 32G FC switch, w/ 24 active ports', 'same'))
        self.assertEqual(res['S5224F-ON'][1], 'same')
        self.assertEqual(res['1960 48G'], ('Aruba Instant On 1830 48G 4SFP Switch', 'product'))   # 진짜 다른 모델

    def test_memory_layout_change_and_unsure(self):
        def edit(items):
            items[0]['specs']['메모리'] = '32GB × 4'               # 총용량 같아도 구성이 다름
        SpecItem.objects.filter(name='Service 서버').update(data={'cpu': '고객 지정', 'mem': '96GB', 'mem_qty': 1})
        self.po = services.make_po(self.project, self.user)
        prod, items = self.lines(services.compare(self.project, self.po, self.delivery(edit)))
        self.assertEqual(items[('DB 서버', '메모리')], 'changed')
        self.assertEqual(items[('Service 서버', 'CPU')], 'unsure')
        rnd = self.project.rounds.order_by('-id').first()
        self.assertTrue(rnd.lines.get(level='ITEM', base_item__name='Service 서버', field='CPU').needs_reason)


class DeliveryApiTest(ApiTest):
    """납품확인서 읽기(저장 안 함)·원본 첨부 API (입고 1-1)"""

    def setUp(self):
        super().setUp()
        self.call('post', '/api/receiving/projects/', {'project_code': 'P-9', 'case_id': self.case.id})

    def upload(self, url, **fields):
        return self.c.post(url, fields, HTTP_X_CSRFTOKEN=self.token)

    def test_parse_text_does_not_save(self):
        from .models import SourceDoc
        text = (TESTDATA / 'tobedone_sample.txt').read_text(encoding='utf-8')
        r = self.upload('/api/receiving/projects/P-9/delivery/parse/', text=text)
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertEqual(data['meta']['received_on'], '2026-12-03')
        self.assertEqual((data['items'][0]['name'], data['items'][0]['model'], data['items'][0]['qty']),
                         ('DB 서버', 'DL320 Gen12', 2))
        self.assertEqual(SourceDoc.objects.filter(kind='DELIVERY').count(), 0)

    def test_parse_rejects_unknown_and_scan(self):
        msg = '이 양식은 아직 못 읽습니다'
        r = self.upload('/api/receiving/projects/P-9/delivery/parse/', text='견적서\n품목 1')
        self.assertEqual(r.status_code, 400)
        self.assertIn(msg, r.json()['error'])
        f = SimpleUploadedFile('scan.pdf', b'%PDF-1.4\n%%EOF', content_type='application/pdf')
        r = self.upload('/api/receiving/projects/P-9/delivery/parse/', file=f)
        self.assertEqual(r.status_code, 400)
        self.assertIn(msg, r.json()['error'])
        r = self.upload('/api/receiving/projects/P-9/delivery/parse/')
        self.assertEqual(r.status_code, 400)

    def test_parse_size_limit(self):
        f = SimpleUploadedFile('big.pdf', b'%PDF' + b'0' * (10 * 1024 * 1024 + 1), content_type='application/pdf')
        r = self.upload('/api/receiving/projects/P-9/delivery/parse/', file=f)
        self.assertEqual(r.status_code, 400)
        self.assertIn('10MB', r.json()['error'])

    def test_save_parsed_items_and_attach_file(self):
        text = (TESTDATA / 'tobedone_sample.txt').read_text(encoding='utf-8')
        items = self.upload('/api/receiving/projects/P-9/delivery/parse/', text=text).json()['items']
        doc = self.call('post', '/api/receiving/projects/P-9/docs/', {'kind': 'DELIVERY', 'items': items}).json()
        self.assertEqual(doc['items'][0]['name'], 'DB 서버')
        self.assertEqual(len(doc['items'][0]['parts']), 23)
        self.assertTrue(doc['items'][0]['summary'].startswith('DL320gen12'))
        f = SimpleUploadedFile('납품확인서_스캔.pdf', b'%PDF-1.4 scan', content_type='application/pdf')
        r = self.upload(f"/api/receiving/docs/{doc['id']}/file/", file=f)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['file_name'], '납품확인서_스캔.pdf')
        big = SimpleUploadedFile('b.pdf', b'0' * (10 * 1024 * 1024 + 1))
        self.assertEqual(self.upload(f"/api/receiving/docs/{doc['id']}/file/", file=big).status_code, 400)

    def test_compare_lines_carry_product_name(self):
        text = (TESTDATA / 'tobedone_sample.txt').read_text(encoding='utf-8')
        SpecItem.objects.filter(case=self.case).update(name='DB 서버', model='DL320 Gen12')
        po = self.call('post', '/api/receiving/projects/P-9/po/').json()
        items = self.upload('/api/receiving/projects/P-9/delivery/parse/', text=text).json()['items']
        dl = self.call('post', '/api/receiving/projects/P-9/docs/', {'kind': 'DELIVERY', 'items': items}).json()
        rnd = self.call('post', '/api/receiving/projects/P-9/compare/',
                        {'base_doc_id': po['id'], 'target_doc_id': dl['id']}).json()
        first = rnd['lines'][0]
        self.assertEqual((first['name'], first['block'], first['base_model'], first['target_model']),
                         ('DB 서버', 'server', 'DL320 Gen12', 'DL320 Gen12'))
        added = [ln for ln in rnd['lines'] if ln['result'] == 'added']
        self.assertTrue(all(ln['name'] for ln in added))        # 심의에 없는 줄은 납품 쪽 장비명

    def test_parse_login_required(self):
        self.assertEqual(Client().post('/api/receiving/projects/P-9/delivery/parse/', {'text': 'x'}).status_code, 401)


class DeleteTest(Base):
    """지우기 (2026-12-09): 프로젝트·비교 자료·비교표. 확정했거나 입고 장비에 정보를 넣었으면 막는다."""

    def confirmed_round(self):
        rnd = services.compare(self.project, self.po, self.delivery())
        for ln in services.missing_reasons(rnd):
            services.set_reason(ln, '사유')
        services.confirm(rnd)
        return rnd

    def test_round_checking_can_be_deleted(self):
        rnd = services.compare(self.project, self.po, self.delivery())
        plan = services.delete_plan(rnd)
        self.assertEqual(plan['blockers'], [])
        services.delete_target(rnd)
        self.assertFalse(self.project.rounds.exists())
        self.assertFalse(CheckLine.objects.exists())
        self.assertEqual(self.project.docs.count(), 2)  # 자료는 그대로

    def test_confirmed_round_is_blocked(self):
        rnd = self.confirmed_round()
        plan = services.delete_plan(rnd)
        self.assertTrue(any('확정 풀기' in b for b in plan['blockers']))
        with self.assertRaises(services.ValidationError):
            services.delete_target(rnd)

    def test_doc_takes_its_rounds_along(self):
        dl = self.delivery()
        services.compare(self.project, self.po, dl)
        services.compare(self.project, self.po, dl)
        plan = services.delete_plan(dl)
        self.assertEqual(plan['blockers'], [])
        self.assertIn('비교표 2개', ' '.join(plan['along']))
        services.delete_target(dl)
        self.assertEqual(list(self.project.docs.values_list('kind', flat=True)), ['PO'])
        self.assertFalse(self.project.rounds.exists())

    def test_po_takes_rounds_along(self):
        services.compare(self.project, self.po, self.delivery())
        services.delete_target(self.po)
        self.assertEqual(list(self.project.docs.values_list('kind', flat=True)), ['DELIVERY'])
        self.assertFalse(self.project.rounds.exists())

    def test_doc_of_confirmed_round_is_blocked(self):
        rnd = self.confirmed_round()
        self.assertTrue(services.delete_plan(rnd.target_doc)['blockers'])
        self.assertTrue(services.delete_plan(self.po)['blockers'])

    def test_reopened_round_empty_units_go_along(self):
        rnd = self.confirmed_round()
        services.reopen(rnd)
        plan = services.delete_plan(rnd.target_doc)
        self.assertEqual(plan['blockers'], [])
        self.assertIn('입고 장비 9대', ' '.join(plan['along']))
        services.delete_target(rnd.target_doc)
        self.assertFalse(ReceivingUnit.objects.exists())

    def test_units_with_data_block(self):
        rnd = self.confirmed_round()
        services.reopen(rnd)
        u = ReceivingUnit.objects.filter(block='server').first()
        services.save_unit(u, {'serial_number': 'SN-1'})
        plan = services.delete_plan(rnd.target_doc)
        self.assertTrue(any('입고 장비 1대' in b for b in plan['blockers']))
        with self.assertRaises(services.ValidationError):
            services.delete_target(rnd.target_doc)
        with self.assertRaises(services.ValidationError):
            services.delete_target(self.project)
        self.assertEqual(ReceivingUnit.objects.count(), 9)

    def test_project_deletes_everything(self):
        rnd = self.confirmed_round()
        services.reopen(rnd)
        plan = services.delete_plan(self.project)
        self.assertEqual(plan['blockers'], [])
        joined = ' '.join(plan['along'])
        for w in ('심의 자료 1건', '납품확인서 1건', '비교표 1개', '입고 장비 9대'):
            self.assertIn(w, joined)
        services.delete_target(self.project)
        self.assertFalse(Project.objects.exists())
        self.assertFalse(ReceivingUnit.objects.exists())
        # 지운 기록이 남는다
        self.assertTrue(Project.history.filter(history_type='-', project_code='P-2026-0412').exists())

    def test_confirmed_project_is_blocked(self):
        self.confirmed_round()
        self.assertTrue(services.delete_plan(self.project)['blockers'])


class DeleteApiTest(ApiTest):
    def setUp(self):
        super().setUp()
        User.objects.create_user('boss', password='bpw', is_staff=True)
        self.call('post', '/api/receiving/projects/', {'project_code': 'D-1', 'case_id': self.case.id})
        self.po = self.call('post', '/api/receiving/projects/D-1/po/').json()
        self.dl = self.call('post', '/api/receiving/projects/D-1/docs/', {
            'kind': 'DELIVERY', 'items': [{'block': 'server', 'model': R760, 'qty': 2}]}).json()
        self.rnd = self.call('post', '/api/receiving/projects/D-1/compare/',
                             {'base_doc_id': self.po['id'], 'target_doc_id': self.dl['id']}).json()
    ADMIN = {'admin_username': 'boss', 'admin_password': 'bpw'}

    def test_check_then_delete(self):
        r = self.call('get', f"/api/receiving/delete-check/doc/{self.dl['id']}/").json()
        self.assertEqual(r['blockers'], [])
        self.assertIn('비교표 1개', ' '.join(r['along']))
        self.assertIn('납품확인서', r['target'])
        # 관리자 확인 없이는 안 됨
        self.assertEqual(self.call('delete', f"/api/receiving/docs/{self.dl['id']}/").status_code, 403)
        self.assertEqual(self.call('delete', f"/api/receiving/docs/{self.dl['id']}/", self.ADMIN).status_code, 200)
        detail = self.call('get', '/api/receiving/projects/D-1/').json()
        self.assertEqual((len(detail['docs']), len(detail['rounds'])), (1, 0))

    def test_round_and_project(self):
        self.assertEqual(self.call('delete', f"/api/receiving/rounds/{self.rnd['id']}/", self.ADMIN).status_code, 200)
        self.assertEqual(self.call('get', '/api/receiving/delete-check/project/D-1/').json()['blockers'], [])
        self.assertEqual(self.call('delete', '/api/receiving/projects/D-1/', self.ADMIN).status_code, 200)
        self.assertEqual(self.call('get', '/api/receiving/projects/').json()['projects'], [])

    def test_blocked_returns_400(self):
        line = next(ln for ln in self.rnd['lines'] if ln['needs_reason']) if any(ln['needs_reason'] for ln in self.rnd['lines']) else None
        if line:
            self.call('put', f"/api/receiving/lines/{line['id']}/", {'reason': 'x'})
        self.assertEqual(self.call('post', f"/api/receiving/rounds/{self.rnd['id']}/confirm/").status_code, 200)
        r = self.call('delete', f"/api/receiving/rounds/{self.rnd['id']}/", self.ADMIN)
        self.assertEqual(r.status_code, 400)
        self.assertIn('확정 풀기', r.json()['error'])

    def test_bad_kind(self):
        self.assertEqual(self.call('get', '/api/receiving/delete-check/foo/1/').status_code, 400)


# ---------------------------------------------------------------------------
# 엑셀·PDF 양식 (2026-12-09): 받은 양식 3개와 같은 모양의 가짜 자료로 시험한다 (연락처 등 실제 값은 넣지 않음)
# ---------------------------------------------------------------------------
def _xlsx(sheets):
    """{시트 이름: {'A1': 값, ...}} → 엑셀 파일 (BytesIO)"""
    import io
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, cells in sheets.items():
        ws = wb.create_sheet(name)
        for ref, v in cells.items():
            ws[ref] = v
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def dell_install_cells():
    c = {'D2': '장비 납품 및 설치 확인서', 'H2': '납 품 일 자', 'I2': '2025. 11. 26. ',
         'A6': '품     명', 'C6': '세   부   내   용', 'F6': '수량', 'G6': 'Services Tag', 'I6': '비   고'}
    rows = [
        ('PowerEdge \nR660 Server \nDM', 'PowerEdge R660 Server - DM', 1, '3C8QCF4', [
            ('2.5" Chassis with up to 10 Hard Drives (SAS/SATA)', 1), ('ReadyRails Sliding ', None),
            ('Dual Port 1GbE Optional LOM', None), ('iDRAC9, Enterprise 16G', None),
            ('Dual, Hot-plug, Power Supply Redundant (1+1), 800W', None),
            ('Intel Xeon Silver 4509Y 2.6G, 8C/16T', 2), ('32GB RDIMM, 5600MT/s, Dual Rank', 4),
            ('M.2 480GB (BOSS-N1 컨트롤러 카드 포함, RAID 1)', 2), ('QLogic 2772 Dual Port 32Gb Fibre Channel HBA', 2),
            ('Broadcom 57414 Dual Port 10/25GbE SFP28 Adapter', 2)]),
        ('PowerEdge \nR760 Server \nDAQ [GPU]', 'PowerEdge R760 Server - DAQ [GPU]', 2, 'CS8QCF4\n298QCF4', [
            ('Intel Xeon Silver 4509Y 2.6G', 2), ('32GB RDIMM, 5600MT/s', 4), ('NVIDIA Ampere A16, PCIe, 64GB', 2),
            ('Intel i350 Quad Port 1GbE Base-T Adapter', 2)]),
        ('OS', 'Red Hat Enterprise Linux Server, Standard', 11, '-', [('Red Hat Enterprise Linux Server', 1)]),
    ]
    r = 7
    for name, head, qty, tag, parts in rows:
        c.update({f'A{r}': name, f'C{r}': head, f'F{r}': qty, f'G{r}': tag})
        r += 1
        for text, q in parts:
            c.update({f'C{r}': '▶', f'D{r}': text})
            if q is not None:
                c[f'E{r}'] = q
            r += 1
    return c


def quote_cells():
    c = {'E3': '상    호 : 투비던아이티㈜', 'A8': 'QUOTATION', 'E10': 'Date : ', 'F10': '2026-08-11',
         'A18': 'P/N', 'B18': '내 역', 'C18': '수량', 'D18': '소비자가', 'F18': '공급가', 'D19': '단가', 'F19': '단가'}
    rows = [
        ('LLM', 'DL380gen12 16core 2.3Ghz 2CPU(32core), 512GB', 1),
        (' P73282-B21 ', ' HPE ProLiant Compute DL380 Gen12 SFF NC Configure-to-order Server', 1),
        (' P74506-B21', 'Intel Xeon 6515P 2.3GHz 16-core 150W Processor for HPE', 2),
        ('P80763-B21', 'Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE', 8),
        (' P78806-B21', 'HPE 3.84TB NVMe Gen4 High Performance Read Intensive SFF SSD', 2),
        (' P10106-B21', 'Intel E810-XXVDA2 Ethernet 10/25Gb 2-port SFP28 Adapter for HPE', 1),
        ('S6A73C', 'NVIDIA RTX PRO 6000 96G PCIe', 2),
        (' P44712-B21', 'HPE 1800W-2200W Flex Slot Titanium Hot Plug Power Supply Kit', 2),
        ('소 계', None, None),
        (None, 'SW', 1),
        (None, '** Redhat HP OEM', None),
        ('G3J33AAE', 'Red Hat Enterprise Linux Server 2 Socket 3yr', 1),
        ('SAN 세트', 'RoseHA for (Linux) Server Edition', None),
        ('소 계', None, None),
        ('총   공  급  가 (VAT별도)', None, None),
    ]
    for i, (a, b, q) in enumerate(rows, start=20):
        for col, v in (('A', a), ('B', b), ('C', q)):
            if v is not None:
                c[f'{col}{i}'] = v
    return c


class DeliveryXlsxTest(SimpleTestCase):
    def test_dell_install_form(self):
        from . import delivery_forms
        parsed = delivery_forms.read_xlsx(_xlsx({'상세스펙': dell_install_cells(),
                                                 'Summary': {'B4': 'No', 'C4': '구분', 'D4': '모델', 'E4': '수량', 'G4': 'Service tag',
                                                             'B5': 1, 'C5': 'DM', 'D5': 'PowerEdge R660 Server', 'E5': 1}}))
        self.assertEqual(parsed['format'], 'Dell 장비 납품 및 설치 확인서 (엑셀)')
        self.assertEqual(parsed['meta']['received_on'], '2025-11-26')
        g = parsed['groups']
        self.assertEqual([(x['block'], x['name'], x['model'], x['qty']) for x in g], [
            ('server', 'DM', 'PowerEdge R660', 1), ('server', 'DAQ [GPU]', 'PowerEdge R760', 2),
            ('license', 'OS', 'Red Hat Enterprise Linux Server, Standard', 11)])   # 2026-12-18: License 구역
        self.assertEqual(g[1]['serials'], ['CS8QCF4', '298QCF4'])
        self.assertEqual(g[2]['serials'], [])
        s = g[0]['specs']
        self.assertEqual(s['CPU'], 'Xeon 4509Y × 2')
        self.assertEqual(s['메모리'], '32GB × 4')
        self.assertEqual(s['HBA'], '32G 2P × 2')
        self.assertEqual(s['NIC'], '25G 2P × 2')      # LOM 은 빼고
        self.assertEqual(s['디스크'], '480GB M.2 × 2')
        self.assertEqual(s['전원'], '800W × 2')   # 2026-12-18: Redundant (1+1) = 전원 2개
        self.assertEqual(g[1]['specs']['NIC'], '1G 4P × 2')
        items = delivery_forms.to_items(parsed)
        self.assertEqual((items[0]['maker'], items[1]['serial_number']), ('Dell', 'CS8QCF4, 298QCF4'))

    def test_quote_form(self):
        from . import delivery_forms
        parsed = delivery_forms.read_xlsx(_xlsx({'AMD LLM': quote_cells()}))
        self.assertEqual(parsed['format'], '견적서 (P/N · 내역 · 수량)')
        self.assertEqual(parsed['meta']['vendor'], '투비던아이티')
        self.assertEqual(parsed['meta']['received_on'], '2026-08-11')
        g = parsed['groups']
        self.assertEqual(g[0]['block'], 'server')
        self.assertEqual((g[0]['name'], g[0]['model'], g[0]['qty'], g[0]['part_no']), ('LLM', 'DL380 Gen12', 1, 'P73282-B21'))
        self.assertEqual(g[0]['summary'], 'DL380gen12 16core 2.3Ghz 2CPU(32core), 512GB')
        s = g[0]['specs']
        self.assertEqual((s['CPU'], s['메모리'], s['디스크'], s['NIC'], s['전원']),
                         ('Xeon 6515P × 2', '64GB × 8', '3.84TB NVMe × 2', '25G 2P × 1', '1800W × 2'))
        self.assertEqual(s['GPU'], 'NVIDIA RTX PRO 6000 × 2')   # 2026-12-18: GPU 는 모델 이름만
        self.assertEqual([(x['block'], x['model'], x['qty']) for x in g[1:]],
                         [('etc', 'Red Hat Enterprise Linux Server 2 Socket 3yr', 1)])
        self.assertEqual(delivery_forms.to_items(parsed)[0]['maker'], 'HPE')

    def test_generic_flat_table(self):
        from . import delivery_forms
        parsed = delivery_forms.read_xlsx(_xlsx({'목록': {
            'A3': 'No', 'B3': '품명', 'C3': '모델명', 'D3': '수량', 'E3': 'S/N',
            'A4': 1, 'B4': 'DB 서버', 'C4': 'PowerEdge R760', 'D4': 2, 'E4': 'AAA1, AAA2',
            'A5': 2, 'B5': '코어 스위치', 'C5': 'N9K-C93180YC-FX3', 'D5': 1,
            'A6': 3, 'B6': '비고 줄', 'C6': '', 'D6': None}}))
        self.assertEqual(parsed['format'], '일반 표 (품명·모델·수량)')
        self.assertEqual([(x['block'], x['name'], x['model'], x['qty'], x['serials']) for x in parsed['groups']], [
            ('server', 'DB 서버', 'PowerEdge R760', 2, ['AAA1', 'AAA2']), ('nw', '코어 스위치', 'N9K-C93180YC-FX3', 1, [])])

    def test_unknown_xlsx(self):
        from . import delivery_forms
        with self.assertRaises(delivery_forms.UnknownFormat):
            delivery_forms.read_xlsx(_xlsx({'x': {'A1': '안녕하세요'}}))
        with self.assertRaises(delivery_forms.UnknownFormat):
            delivery_forms.read_xlsx(SimpleUploadedFile('a.xlsx', b'not a zip'))


def _w(text, x, top):
    return {'text': text, 'x0': x, 'x1': x + 6 * len(text), 'top': top}


def dell_pdf_words():
    """Dell 납품·설치 확인서 PDF의 글자 위치 (받은 PDF에서 잰 위치를 줄임)"""
    w = [_w('납', 448, 69), _w('품', 455, 69), _w('일', 462, 69), _w('자', 470, 69), _w('2026.', 489, 69), _w('02.', 505, 69), _w('09.', 514, 69),
         _w('장비', 213, 72), _w('납품', 245, 72), _w('확인서', 326, 72),
         _w('품', 82, 114), _w('명', 100, 114), _w('세', 232, 114), _w('부', 246, 114), _w('수량', 388, 114),
         _w('Services', 421, 114), _w('Tag', 449, 114), _w('비', 495, 114), _w('고', 509, 114)]
    lines = [
        (126, [('PowerEdge', 127), ('R660', 160), ('Server', 176), ('-', 195), ('Marster', 199)]),
        (138, [('▶', 127), ('ReadyRails', 135), ('Sliding', 160)]),
        (156, [('1', 377)]),
        (159, [('▶', 127), ('Dual', 135), ('Port', 147), ('1GbE', 158), ('Optional', 171), ('LOM', 191)]),
        (165, [('PowerEdge', 76), ('BZLJHG4', 425)]),
        (171, [('2', 393)]),
        (174, [('▶', 127), ('Dual,', 135), ('Hot-plug,', 148), ('Power', 171), ('Supply', 186), ('Redundant', 202), ('800W,', 242)]),
        (177, [('R660', 75), ('Server', 93), ('CZLJHG4', 425)]),
        (183, [('▶', 127), ('Intel', 135), ('Xeon', 147), ('Silver', 159), ('4509Y', 172), ('2.6G,', 187), ('2', 377)]),
        (189, [('▶', 127), ('32GB', 135), ('RDIMM,', 148), ('5600MT/s,', 168), ('4', 377)]),
        (219, [('▶', 127), ('ProSupport', 135), ('60', 360), ('개월1', 367)]),
        (429, [('Unity', 127), ('380', 144), ('SCS', 487), ('DAQ25', 501)]),
        (441, [('▶', 127), ('Unity', 135), ('XT', 148), ('380', 156), ('DPE', 165), ('1', 377)]),
        (486, [('Storage', 82), ('▶', 127), ('Pair', 135), ('of', 145), ('cables', 171), ('1', 377), ('1', 393), ('BFJZKG4', 425)]),
        (516, [('▶', 127), ('D4', 135), ('6TB', 145), ('NLSAS', 154), ('15X3.5', 171), ('DRIVE', 187), ('7', 377)]),
        (600, [('Aruba', 127), ('JL814A', 146), ('48포트', 167), ('스위칭허브', 188)]),
        (603, [('Aruba', 86), ('1', 393), ('VN56KYF01T', 423)]),
        (612, [('▶', 127), ('Aruba', 135), ('Instatnt', 150), ('On', 168), ('1', 377)]),
        (621, [('RHEL,', 127), ('2SKT,1', 145), ('Physical', 166)]),
        (624, [('OS', 90), ('4', 393), ('-', 440)]),
    ]
    for top, ws in lines:
        w += [_w(t, x, top) for t, x in ws]
    w2 = [_w('납', 112, 132), _w('품', 124, 132), _w('업', 137, 132), _w('체', 149, 132), _w('(주)티엔아이정보', 182, 135)]
    return [w, w2]


class DeliveryDellPdfTest(SimpleTestCase):
    def test_words(self):
        from . import delivery_forms
        parsed = delivery_forms.parse_dell_words(dell_pdf_words())
        self.assertEqual(parsed['format'], 'Dell 장비 납품 및 설치 확인서 (PDF)')
        self.assertEqual(parsed['meta'], {'vendor': '티엔아이정보', 'received_on': '2026-02-09', 'title': ''})
        g = parsed['groups']
        self.assertEqual([(x['block'], x['name'], x['model'], x['qty'], x['serials']) for x in g], [
            ('server', 'Marster', 'PowerEdge R660', 2, ['BZLJHG4', 'CZLJHG4']),
            ('storage', 'Unity 380', 'Unity XT 380', 1, ['BFJZKG4']),
            ('nw', 'Aruba JL814A 48포트 스위칭허브', 'Aruba JL814A 48포트 스위칭허브', 1, ['VN56KYF01T']),
            ('license', 'OS', 'RHEL, 2SKT,1 Physical', 4, [])])   # 2026-12-18: OS·SW 는 License 구역
        self.assertEqual(g[0]['specs'], {'CPU': 'Xeon 4509Y × 2', '메모리': '32GB × 4', '전원': '800W × 1'})
        self.assertEqual(g[1]['specs'], {'디스크': '6TB NLSAS × 7'})

    def test_not_dell(self):
        from . import delivery_forms
        with self.assertRaises(delivery_forms.UnknownFormat):
            delivery_forms.parse_dell_words([[_w('안녕', 10, 10)]])


class DeliveryParseFileApiTest(DeliveryApiTest):
    def test_xlsx_upload(self):
        f = _xlsx({'상세스펙': dell_install_cells()})
        up = SimpleUploadedFile('납품확인서.xlsx', f.read(),
                                content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        r = self.c.post('/api/receiving/projects/P-9/delivery/parse/', {'file': up}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d['format'], 'Dell 장비 납품 및 설치 확인서 (엑셀)')
        self.assertEqual(len(d['items']), 3)

    def test_xls_old_format(self):
        up = SimpleUploadedFile('old.xls', b'\xd0\xcf\x11\xe0junk')
        r = self.c.post('/api/receiving/projects/P-9/delivery/parse/', {'file': up}, HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(r.status_code, 400)
        self.assertIn('xlsx', r.json()['error'])


class PjtPickTest(ApiTest):
    """새 프로젝트 코드 = 기준정보 PJT 코드 (2026-12-09)"""

    def setUp(self):
        super().setUp()
        from core.models import CustomerCode, PjtCode
        PjtCode.objects.create(monday_item_id='a', code='H26-SEC15L-IRS40-01', sales_year='2026', customer='SEC',
                               line='15L', product='IRS', suffix='01', monday_status='사용 중')
        PjtCode.objects.create(monday_item_id='b', code='H26-SEC15L-IRS40-01', sales_year='2026', customer='SEC', line='15L', suffix='01')
        PjtCode.objects.create(monday_item_id='c', code='H25-SKH M16-DMS10-01', sales_year='2025', customer='SKH')  # 형식이 안 맞아 suffix 없음 → 코드 끝으로 판단
        PjtCode.objects.create(monday_item_id='d', code='H26-OLD999-XXX10-01', is_active=False)
        # 끝이 51 (내부 구분) 인 코드는 검색·선택하지 않는다
        PjtCode.objects.create(monday_item_id='e', code='H26-SEC15L-IRS40-51', sales_year='2026', customer='SEC',
                               line='15L', product='IRS', suffix='51')
        CustomerCode.objects.create(monday_item_id='x', code='SEC15L', customer='SEC', line='15L', site='P1')

    def test_search(self):
        r = self.call('get', '/api/core/pjt-codes/search/?q=sec15').json()
        self.assertEqual([x['code'] for x in r['codes']], ['H26-SEC15L-IRS40-01'])   # 같은 코드는 한 번만
        self.assertEqual(r['codes'][0]['site'], 'P1')
        self.assertEqual(self.call('get', '/api/core/pjt-codes/search/?q=old999').json()['codes'], [])  # monday에서 지워진 것 빼고
        self.assertEqual(len(self.call('get', '/api/core/pjt-codes/search/?q=').json()['codes']), 0)
        # 앞부분이 맞는 것이 먼저
        r = self.call('get', '/api/core/pjt-codes/search/?q=h2').json()
        self.assertEqual(r['codes'][0]['code'], 'H26-SEC15L-IRS40-01')
        self.assertEqual([x['code'] for x in r['codes']], ['H26-SEC15L-IRS40-01', 'H25-SKH M16-DMS10-01'])  # 51 은 빠짐
        self.assertEqual(self.call('get', '/api/core/pjt-codes/search/?q=40-51').json()['codes'], [])

    def test_create_needs_pjt_code(self):
        from reviews.models import ReviewCasePjt
        ReviewCasePjt.objects.create(case=self.case, order=9, code='H26-SEC15L-IRS40-01')
        # 심의건에 없는 코드 / 심의건 없이 → 막음
        r = self.call('post', '/api/receiving/projects/', {'project_code': 'P-2026-0412', 'case_id': self.case.id})
        self.assertEqual(r.status_code, 400)
        self.assertIn('견적서', r.json()['error'])
        self.assertEqual(self.call('post', '/api/receiving/projects/', {'project_code': 'P-1'}).status_code, 400)
        # 대소문자가 달라도 심의건 PJT 표기로 저장
        r = self.call('post', '/api/receiving/projects/', {'project_code': 'h26-sec15l-irs40-01', 'case_id': self.case.id})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['project_code'], 'H26-SEC15L-IRS40-01')


class PjtFromReviewTest(ApiTest):
    """새 프로젝트 PJT = 심의가 완료된 심의건의 PJT 코드 (2026-12-18 강민수)"""

    def test_choices_only_done_cases_with_pjt(self):
        from reviews.models import ReviewCasePjt, ReviewProject
        ReviewProject.objects.create(case=self.case, name='과제 A')
        for st in ('DRAFT', 'REVIEW', 'REJECTED'):   # 작성중·심의중·반려는 빠짐
            c = ReviewCase.objects.create(title=f'심의 {st}', status=st)
            ReviewCasePjt.objects.create(case=c, code=f'X-{st}')
        old = ReviewCase.objects.create(title='예전 승인', status='APPROVED')   # 예전 상태값 승인은 포함
        ReviewCasePjt.objects.create(case=old, code='X-APPROVED')
        ReviewCase.objects.create(title='PJT 없는 심의', status='DONE')
        items = self.call('get', '/api/receiving/pjt-choices/').json()['items']
        self.assertEqual(sorted(i['code'] for i in items), ['D-1', 'P-1', 'P-9', 'X-APPROVED'])
        self.assertEqual({i['case_title'] for i in items}, {'T', '예전 승인'})
        items = [i for i in items if i['case_title'] == 'T']
        self.assertEqual(items[0]['review_projects'][0]['name'], '과제 A')
        self.assertFalse(any(i['used'] for i in items))
        self.call('post', '/api/receiving/projects/', {'project_code': 'P-1', 'case_id': self.case.id})
        items = self.call('get', '/api/receiving/pjt-choices/').json()['items']
        self.assertEqual([i['code'] for i in items if i['used']], ['P-1'])   # 만든 PJT 는 used

    def test_unfinished_case_rejected(self):
        self.case.status = 'DRAFT'
        self.case.save()
        r = self.call('post', '/api/receiving/projects/', {'project_code': 'P-1', 'case_id': self.case.id})
        self.assertEqual(r.status_code, 400)
        self.assertIn('심의가 완료된 심의건만', r.json()['error'])

    def test_code_from_other_case_rejected(self):
        other = ReviewCase.objects.create(title='다른 심의', status='DONE')
        r = self.call('post', '/api/receiving/projects/', {'project_code': 'P-1', 'case_id': other.id})
        self.assertEqual(r.status_code, 400)


# ---------------------------------------------------------------------------
# 2026-12-18 강민수: 티엔아이(Dell)·투비던아이티(스캔본) 납품확인서 정확도 + 심의 기준 비교
# (실제 납품확인서에는 고객·S/N 이 있어 저장소에 넣지 않고, 같은 모양의 가짜 줄로 시험)
# ---------------------------------------------------------------------------
class DeliveryAccuracyTest(SimpleTestCase):
    def test_part_classify(self):
        from .delivery_pdf import _classify, gpu_name, specs_from_parts
        self.assertEqual(_classify('Intel Xeon 6 Performance 6333P 3.1G, 6C/12T, 18M Cache, Turbo, (65W) DDR5-4800'), ('CPU', 'Xeon 6333P'))
        self.assertEqual(_classify('Intel Xeon 6505P 2.2GHz 12-core 150W Processor for HPE'), ('CPU', 'Xeon 6505P'))
        self.assertEqual(_classify('Samsung 32GB 2Rx8 PCS-6400B-R Kit HPE'), ('메모리', '32GB'))   # OCR 이 PC5 를 PCS 로
        self.assertEqual(_classify('듀얼, 핫플러그, 중복 전원 공급 장치 (1+1), 600W'), ('전원', '600W'))
        self.assertEqual(gpu_name('NVIDIA RTX PRO 6000 Blackwell Server Edition 96GB PCIe Accelerator for HPE'), 'NVIDIA RTX PRO 6000')
        self.assertEqual(gpu_name('NVIDIA L40S, PCIe, 350W, 48GB Passive, Double Wide, Full Height GPU'), 'NVIDIA L40S')
        s = specs_from_parts([{'name': 'Dual, Hot-plug, Power Supply Redundant (1+1), 800W, Mixed Mode, NAF', 'qty': 1},
                              {'name': 'HPE 25Gb SFP28 SR 100m Transceiver', 'qty': 1}])
        self.assertEqual(s, {'전원': '800W × 2'})   # (1+1) = 2개, 트랜시버는 사양 아님

    def test_dell_head_and_storage(self):
        from .delivery_forms import _dell_group, _drive_specs, _full_storage_model, _split_dell_head
        self.assertEqual(_split_dell_head('PowerEdge R660 Server [T1-DAQ25-M]'), ('T1-DAQ25-M', 'PowerEdge R660'))
        self.assertEqual(_split_dell_head('PowerEdge R660 Server - DM'), ('DM', 'PowerEdge R660'))
        g = _dell_group('PowerEdge R660xs Server', 'PowerEdge R660 Server [X-CLIP]', 2, [], [])
        self.assertEqual((g['name'], g['model']), ('X-CLIP', 'PowerEdge R660xs'))   # 품명 칸이 더 자세하면 그 모델
        parts = [{'name': 'Unity 380 Hybrid DPE - APJ', 'qty': 1}, {'name': 'Unity XT 380 DPE 25x2.5 Customer Supplied Rack', 'qty': 1},
                 {'name': 'D4 SYSPACK 4X400GB FLASH SSD 25X2.5', 'qty': 1}, {'name': 'Unity 400GB FAST CACHE 25X2.5 SSD', 'qty': 3},
                 {'name': 'D4 4TB NLSAS 15X3.5 DRIVE', 'qty': 27}]
        self.assertEqual(_full_storage_model('Unity 380 * 1ea', parts), 'Unity XT 380')
        self.assertEqual(_drive_specs(parts), {'디스크': '400GB SSD × 7, 4TB NLSAS × 27'})
        self.assertEqual(_drive_specs([{'name': '디스크 4.5TB NVMe SSD', 'qty': 14}]), {'디스크': '4.5TB NVMe × 14'})
        self.assertEqual(_dell_group('OS', 'RHEL, 2SKT', 8, [], [])['block'], 'license')
        self.assertEqual(_dell_group('T1-DAQ25-SAN', 'MDS-9148T', 2, [], [])['block'], 'nw')
        self.assertEqual(_dell_group('T1-DAQ25-SAN', 'MDS-9148T', 2, [], [])['name'], 'T1-DAQ25-SAN')

    def test_scanned_lines_groups(self):
        """스캔본을 글자로 읽은 줄 모양 (호스트명 요약 머리 + CTO 줄, 한글 묶음 머리, '-' 설명 줄, 액세서리)"""
        from .delivery_pdf import parse_lines, to_items
        lines = """PRODUCT ID MODEL NAME Q'TY REMARK
H-TEST-MST-A, S DL340gen12 12core 2.2Ghz 1CPU, 256GB RAM, 300GB HDD*2
P71452-B21 HPE ProLiant Compute DL340 Gen12 SFF Configure-to-order Server 2
P74503-B21 Intel Xeon 6505P 2.2GHz 12-core 150W Processor for HPE 1
P80762-B21 Samsung 32GB 2Rx8 PC5-6400B-R Kit HPE 8
P40430-B21 HPE 300GB SAS 10K SFF BC HDD 2
P10115-B21 Broadcom BCM57414 Ethernet 10/25Gb 2-port SFP28 OCP3 Adapter for HPE 1
845398-B21 HPE 25Gb SFP28 SR 100m Transceiver 1
R2E09A HPE SN1610Q 32Gb 2-port Fibre Channel Host Bus Adapter 1
512485-B21 HPE iLO Advanced 1-server License with 1yr Support on iLO Licensed Features 1
기존 장비 GPU추가
S6A73C NVIDIA RTX PRO 6000 Blackwell Server Edition 96GB PCIe Accelerator for HPE 2
P56072-B21 HPE ProLiant DL380/DL560 Gen11 2U GPU Power Cable Kit 2
넷앱스토리지
NetApp EF300 1
- 32G FC x 8port
- NVMe 1.92TBx20EA(Usable 24TB)
HA 소프트웨어
RoseHA for (Linux) Server Edition 1
OS
Red Hat Enterprise Linux Server 2 Sockets or 2 Guests 5 Year Subscription 2
25G Switch
Dell EMC S5224F-ON 24x 25GbE SFP28, 4x 100GbE QSFP28, 2x PSU 1
DELL 25GbE SFP28 12""".splitlines()
        items = to_items(parse_lines(lines))
        got = [(i['block'], i['name'], i['model'], i['qty']) for i in items]
        self.assertEqual(got, [
            ('server', 'H-TEST-MST-A, S', 'DL340 Gen12', 2),
            ('etc', '기존 장비 GPU추가', 'NVIDIA RTX PRO 6000 Blackwell Server Edition 96GB PCIe Accelerator for HPE', 2),
            ('storage', '넷앱스토리지', 'NetApp EF300', 1),
            ('license', 'HA 소프트웨어', 'RoseHA for (Linux) Server Edition', 1),
            ('license', 'OS', 'Red Hat Enterprise Linux Server 2 Sockets or 2 Guests 5 Year Subscription', 2),
            ('nw', '25G Switch', 'Dell EMC S5224F-ON 24x 25GbE SFP28, 4x 100GbE QSFP28, 2x PSU', 1)])
        self.assertEqual(items[0]['specs'], {'CPU': 'Xeon 6505P × 1', '메모리': '32GB × 8', '디스크': '300GB HDD × 2',
                                             'NIC': '25G 2P × 1', 'HBA': '32G 2P × 1'})
        self.assertEqual(items[2]['specs'], {'디스크': '1.92TB NVMe × 20'})
        self.assertEqual(len(items[1]['parts']), 2)   # GPU 전원 케이블은 GPU 의 부품으로
        self.assertEqual(len(items[5]['parts']), 2)   # SFP28 12개는 스위치의 부품으로

    def test_ocr_fix_and_meta(self):
        from .delivery_forms import _ocr_meta
        from .delivery_ocr import _fix
        self.assertEqual(_fix('PS0400-B21 HPE Gen11 2U Bezel Kit'), 'P50400-B21 HPE Gen11 2U Bezel Kit')
        self.assertEqual(_fix('$12485-B21 HPE iLO Advanced'), '512485-B21 HPE iLO Advanced')
        self.assertEqual(_fix('7 P76451-B21 HPE ProLiant'), 'P76451-B21 HPE ProLiant')
        self.assertEqual(_fix('— 32G FC x 8port'), '- 32G FC x 8port')
        self.assertEqual(_fix('256 Switch'), '25G Switch')
        self.assertEqual(_fix('05'), 'OS')
        m = _ocr_meta(['투비던아이티 서울시', '납 = 일: 20264 052 06일( 수요일 )', '건명: 화성 TEST'])
        self.assertEqual(m, {'vendor': '투비던아이티', 'received_on': '2026-05-06', 'title': '화성 TEST'})

    def test_keys(self):
        self.assertEqual(spec_keys.same_by_key('GPU', 'RTX PRO 6000 × 3', 'NVIDIA RTX PRO 6000 × 3'), 'same')
        self.assertEqual(spec_keys.same_by_key('디스크', '300GB SAS × 2', '300GB HDD × 2'), 'same')
        # 2026-12-22: M.2와 SSD는 CIS 코드가 달라 다른 디스크로 본다 (12-18에는 같게 봄)
        self.assertEqual(spec_keys.same_by_key('디스크', '480GB M.2 × 2', '480GB SSD × 2'), 'changed')
        self.assertEqual(spec_keys.same_by_key('디스크', '480GB M.2 × 2', 'M.2 NVMe 480GB × 2'), 'same')
        self.assertTrue(spec_keys.disk_upgrade('960GB SSD × 2', '960GB NVMe × 2'))
        self.assertTrue(spec_keys.disk_upgrade('4TB SATA × 2', '7.68TB SSD × 2'))
        self.assertFalse(spec_keys.disk_upgrade('960GB SSD × 2', '960GB NVMe × 1'))   # 개수가 다름
        self.assertFalse(spec_keys.disk_upgrade('960GB SSD × 2', '480GB NVMe × 2'))   # 용량이 작음
        self.assertFalse(spec_keys.disk_upgrade('480GB M.2 × 2', '480GB NVMe × 2'))   # M.2는 모양이 다름
        self.assertEqual(spec_keys.same_by_key('디스크', '480GB SSD × 2', '480GB HDD × 2'), 'changed')
        self.assertEqual(services.license_family('RHEL, 2SKT,1 Physical OR 2Guest'), services.license_family('Red Hat Enterprise Linux'))
        self.assertEqual(services.license_family('RoseHA for (windows) Server Edition'), 'ROSEHA')
        self.assertEqual(services.spec_numbers_result('24Port 32G FC', 'MDS 9148T / 24Ports / 32Gbps'), 'same')
        self.assertTrue(services.same_model('FlashArray X50R5', 'PureStorage FA//X50R5-63TB (4.5TB*14ea)'))
        self.assertFalse(services.same_model('FlashArray X50R5', 'PureStorage FA//X70R4'))
        self.assertEqual(services.spec_numbers_result('48Port 32G FC', 'MDS 9148T / 24Ports / 32Gbps'), 'unsure')


class ReviewBasedCompareTest(TestCase):
    """심의 기준 비교 (2026-12-18): 기존 장비 제외, 라이선스 제품군 짝, 사양 못 찾으면 확인 필요, 심의에 없는 품목은 참고"""

    def setUp(self):
        self.user = User.objects.create_user('kms3', password='pw')
        self.case = ReviewCase.objects.create(title='T-PJT', status='DONE')
        mk = lambda **k: SpecItem.objects.create(case=self.case, **k)
        mk(block='server', order=0, name='M', maker='Dell', model='PowerEdge R660', qty=2,
           data={'cpu': 'Xeon Silver 4509Y', 'cpu_qty': 2, 'mem': 'DDR5 32', 'mem_qty': 4,
                 'disks': [{'type': 'M.2', 'size': 480, 'unit': 'GB', 'qty': 2}], 'nics': [{'model': '10/25G 2p', 'qty': 2}]})
        mk(block='server', order=1, name='OLD', maker='Dell', model='PowerEdge R650', qty=3, origin='existing', data={})
        mk(block='nw', order=2, name='SAN', maker='Cisco', model='MDS 9148T', qty=2, data={'spec': '24Port 32G FC'})
        mk(block='license', order=3, model='RHEL Server 2Socket 5Y', qty=8, data={})
        self.project = Project.objects.create(project_code='TPJT', case=self.case)
        self.po = services.make_po(self.project, self.user)

    def test_flow(self):
        self.assertEqual([i.name or i.model for i in self.po.items.all()], ['M', 'SAN', 'RHEL Server 2Socket 5Y'])
        self.assertIn('OLD', self.po.note)   # 기존 장비는 빼고 메모에
        dl = services.add_doc(self.project, 'DELIVERY', [
            {'block': 'server', 'name': 'T1-M', 'model': 'PowerEdge R660', 'qty': 2,
             'specs': {'CPU': 'Xeon 4509Y × 2', '메모리': '32GB × 4', '디스크': '480GB M.2 × 2', 'NIC': '25G 2P × 2'}},
            {'block': 'nw', 'name': 'T1-SAN', 'model': 'MDS-9148T', 'qty': 2, 'summary': '- MDS 9148T / 24Ports / 32Gbps'},
            {'block': 'license', 'name': 'OS', 'model': 'RHEL, 2SKT,1 Physical OR 2Guest,5Yr PREMIUM SUB', 'qty': 8},
            {'block': 'etc', 'name': 'KVM', 'model': 'ATEN CL5716M', 'qty': 1},
        ], self.user)
        rnd = services.compare(self.project, self.po, dl, self.user)
        prod = {(ln.base_item or ln.target_item).model: ln.result for ln in rnd.lines.filter(level='PRODUCT')}
        self.assertEqual(prod, {'PowerEdge R660': 'same', 'MDS 9148T': 'same', 'RHEL Server 2Socket 5Y': 'same', 'ATEN CL5716M': 'added'})
        items = {(ln.base_item.model, ln.field): ln.result for ln in rnd.lines.filter(level='ITEM')}
        self.assertEqual(items[('PowerEdge R660', 'CPU')], 'same')
        self.assertEqual(items[('PowerEdge R660', '디스크')], 'same')
        self.assertEqual(items[('MDS 9148T', 'Spec')], 'same')   # 24·32 가 요약 글에 있음
        # 심의에 없는 KVM(추가)은 사유 없이 확정
        self.assertEqual(services.missing_reasons(rnd), [])

    def test_no_specs_is_unsure(self):
        dl = services.add_doc(self.project, 'DELIVERY', [
            {'block': 'server', 'name': 'T1-M', 'model': 'PowerEdge R660', 'qty': 2}], self.user)
        rnd = services.compare(self.project, self.po, dl, self.user)
        res = {ln.field: ln.result for ln in rnd.lines.filter(level='ITEM')}
        self.assertEqual(res, {'CPU': 'unsure', '메모리': 'unsure', '디스크': 'unsure', 'NIC': 'unsure'})
        self.assertTrue(services.missing_reasons(rnd))   # 확인 필요는 사유를 받아야 확정


class OcrUnavailableTest(SimpleTestCase):
    def test_message_when_tesseract_missing(self):
        from unittest import mock
        from . import delivery_ocr
        with mock.patch('shutil.which', return_value=None):
            self.assertEqual(delivery_ocr.available(), (False, False))
            with self.assertRaises(delivery_ocr.OcrUnavailable) as e:
                delivery_ocr.pdf_lines(b'%PDF-1.4')
        self.assertIn('tesseract', str(e.exception))


class PlaceUnitsTest(UnitTest):
    """납품 › 확정된 입고 장비를 사이트 현황 랙에 배치 (2026-12-28 강민수)"""

    def setUp(self):
        super().setUp()
        b = Building.objects.create(campus=Campus.objects.create(name='평택'), name='P2 D/C')
        self.rack = Rack.objects.create(building=b, name='P2-R01')

    def test_place_server_storage_switch(self):
        from assets.models import FieldAsset
        from .place import place_units
        services.save_unit(self.a, {'hostname': 'MMS-DB01', 'serial_number': 'SN-A', 'ipmi_ip': '10.0.0.5', 'service_ip': '12.1.1.5, 12.1.1.6'})
        st = ReceivingUnit.objects.get(block='storage')
        sw = ReceivingUnit.objects.filter(block='nw').first()
        items = [{'id': self.a.id, 'rack_id': self.rack.id, 'start_u': 10, 'size_u': 2},
                 {'id': self.b.id, 'rack_id': self.rack.id, 'start_u': 12},
                 {'id': st.id, 'rack_id': self.rack.id, 'start_u': 1, 'size_u': 2},
                 {'id': sw.id, 'rack_id': self.rack.id, 'start_u': 42, 'size_u': 1}]
        dry = place_units(self.project, items, dry_run=True)
        self.assertEqual((dry['problems'], dry['placed'], len(dry['items'])), ([], 0, 4))
        self.assertFalse(ServerAsset.objects.filter(rack=self.rack).exists())   # 검사만
        r = place_units(self.project, items)
        self.assertEqual(r['placed'], 4)
        self.a.refresh_from_db(); self.b.refresh_from_db(); st.refresh_from_db(); sw.refresh_from_db()
        # 서버: H/W 현황 장비 + 랙 장비 연결, 단계 고객사 셋업
        self.assertEqual((self.a.server_asset.hostname, self.a.server_asset.start_u, self.a.stage), ('MMS-DB01', 10, 'ONSITE'))
        fa = self.a.field_asset
        self.assertEqual((fa.hostname, fa.hw_type, fa.serial_number, fa.ipmi_ip, fa.public_ip, fa.status),
                         ('MMS-DB01', 'server', 'SN-A', '10.0.0.5', '12.1.1.5', 'Setup 전'))
        self.assertEqual(self.a.server_asset.field_asset_id, fa.id)
        self.assertEqual(fa.complex, '평택')   # 빈 단지는 랙 위치로
        # 호스트명 없는 장비는 '모델 #순번'
        self.assertEqual(self.b.server_asset.hostname, f"{R760} #{self.b.seq}")
        self.assertTrue(any('호스트명이 아직 없어' in n for i in r['items'] if i['id'] == self.b.id for n in i['notes']))
        self.assertEqual(st.field_asset.hw_type, 'storage')
        self.assertEqual(st.server_asset.specs['asset_type'], 'storage')   # 이름으로 못 알아봐도 납품 구역대로
        # 스위치: 랙에만
        self.assertIsNone(sw.field_asset)
        self.assertEqual(sw.server_asset.specs['asset_type'], 'switch')
        self.assertEqual(FieldAsset.objects.count(), 3)

    def test_problems_cancel_all(self):
        from .place import place_units
        items = [{'id': self.a.id, 'rack_id': self.rack.id, 'start_u': 10, 'size_u': 2},
                 {'id': self.b.id, 'rack_id': self.rack.id, 'start_u': 11, 'size_u': 1}]     # 겹침
        r = place_units(self.project, items)
        self.assertEqual(r['placed'], 0)
        self.assertTrue(any('겹' in p for p in r['problems']), r['problems'])
        self.assertFalse(ServerAsset.objects.filter(rack=self.rack).exists())
        place_units(self.project, items[:1])
        again = place_units(self.project, [{'id': self.a.id, 'rack_id': self.rack.id, 'start_u': 30}])
        self.assertIn('이미', again['problems'][0])
        other = Project.objects.create(project_code='P-OTHER')
        self.assertIn('찾을 수 없습니다', place_units(other, [{'id': self.b.id, 'rack_id': self.rack.id, 'start_u': 30}])['problems'][0])

    def test_intake_server_marked_transferred(self):
        from intake.models import IntakeRack, IntakeServer
        from .place import place_units
        ir = IntakeRack.objects.create(name='셋업랙-1')
        s = IntakeServer.objects.create(rack=ir, hostname='x', model_name=R760, start_u=5, receiving_unit=self.a)
        r = place_units(self.project, [{'id': self.a.id, 'rack_id': self.rack.id, 'start_u': 10, 'size_u': 2}])
        self.assertEqual(r['placed'], 1)
        s.refresh_from_db()
        self.assertIsNone(s.rack)
        self.assertEqual((s.origin_rack_id, s.transferred_to_id), (ir.id, self.a.__class__.objects.get(id=self.a.id).server_asset_id))
        self.assertIn('P2-R01 U10', s.transferred_where)


class RackDeliveryDocsTest(ApiTest):
    """랙 화면 납품확인서 보기·첨부 (2026-12-28 강민수)"""
    test_flow = test_login_required = None      # ApiTest 의 흐름 테스트는 여기서 다시 돌리지 않음

    def setUp(self):
        super().setUp()
        import tempfile
        from django.test import override_settings
        self._media = tempfile.mkdtemp()
        self._ov = override_settings(MEDIA_ROOT=self._media)
        self._ov.enable()
        b = Building.objects.create(campus=Campus.objects.create(name='화성'), name='15L')
        self.rack = Rack.objects.create(building=b, name='ADC-RACK-01')
        self.other_rack = Rack.objects.create(building=b, name='ADC-RACK-02')
        self.p = Project.objects.create(project_code='P-1', name='15L ADC 증설', case=self.case)
        sv = ServerAsset.objects.create(rack=self.rack, hostname='MLS-NODE01', model_name='DL360', start_u=1)
        sv2 = ServerAsset.objects.create(rack=self.other_rack, hostname='MLS-NODE02', model_name='DL360', start_u=1)
        ReceivingUnit.objects.create(project=self.p, block='server', model='DL360', seq=1, server_asset=sv)
        ReceivingUnit.objects.create(project=self.p, block='server', model='DL360', seq=2, server_asset=sv2)
        self.doc = services.add_doc(self.p, 'DELIVERY', [{'block': 'server', 'model': 'DL360', 'qty': 2}], doc_no='DLV-1')

    def tearDown(self):
        import shutil
        self._ov.disable()
        shutil.rmtree(self._media, ignore_errors=True)

    def upload(self, rack, name, data=b'%PDF-1.4 test', **extra):
        return self.c.post(f'/api/racks/{rack.id}/delivery-docs/', {'file': SimpleUploadedFile(name, data), **extra},
                           HTTP_X_CSRFTOKEN=self.token)

    def test_find_by_project_and_attach(self):
        r = self.call('get', f'/api/racks/{self.rack.id}/delivery-docs/').json()
        self.assertEqual([p['project_code'] for p in r['projects']], ['P-1'])
        self.assertEqual(r['files'], [])       # 비교 자료에 원본 파일이 없으면 안 보임
        self.doc.file.save('dl.pdf', SimpleUploadedFile('dl.pdf', b'%PDF-1.4 doc'))
        self.doc.file_name = '납품확인서.pdf'; self.doc.save()
        # 이 랙에 프로젝트 골라 첨부 → 같은 프로젝트의 다른 랙에도 보임
        r = self.upload(self.rack, '스캔.pdf', project_code='P-1', note='고객 서명본')
        self.assertEqual(r.status_code, 200, r.content)
        keys = [f['key'] for f in r.json()['files']]
        self.assertEqual(len(keys), 2)
        other = self.call('get', f'/api/racks/{self.other_rack.id}/delivery-docs/').json()['files']
        self.assertEqual({f['source'] for f in other}, {'발주·납품 비교', '같은 프로젝트의 다른 랙에 첨부'})
        # 프로젝트 없이 첨부하면 그 랙에서만
        lone = Rack.objects.create(building=self.rack.building, name='OLD-RACK')
        self.assertEqual(self.upload(lone, 'old.pdf').status_code, 200)
        self.assertEqual(len(self.call('get', f'/api/racks/{lone.id}/delivery-docs/').json()['files']), 1)
        self.assertEqual(len(self.call('get', f'/api/racks/{self.other_rack.id}/delivery-docs/').json()['files']), 2)

    def test_view_download_delete(self):
        from .models import DeliveryAttachment
        self.upload(self.rack, '납품.pdf', project_code='P-1')
        a = DeliveryAttachment.objects.get()
        r = self.c.get(f'/api/receiving/files/att/{a.id}/')
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'application/pdf'))
        self.assertIn('inline', r['Content-Disposition'])
        r = self.c.get(f'/api/receiving/files/att/{a.id}/?download=1')
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertEqual(r.content, b'%PDF-1.4 test')
        # 지우기는 관리자 확인
        self.assertEqual(self.call('delete', f'/api/receiving/attachments/{a.id}/').status_code, 403)
        User.objects.create_user('boss', password='bpw', is_staff=True)
        r = self.call('delete', f'/api/receiving/attachments/{a.id}/', {'admin_username': 'boss', 'admin_password': 'bpw'})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(DeliveryAttachment.objects.exists())

    def test_reject_bad_file(self):
        self.assertEqual(self.upload(self.rack, 'run.exe', b'MZ').status_code, 400)
        self.assertEqual(self.c.get('/api/receiving/files/zzz/1/').status_code, 400)

    def test_excel_shown_as_pdf(self):
        import io, shutil as sh
        if not sh.which('soffice'):
            self.skipTest('LibreOffice 없음')
        from openpyxl import Workbook
        from .models import DeliveryAttachment
        wb = Workbook(); wb.active['A1'] = '납품확인서'; buf = io.BytesIO(); wb.save(buf)
        self.upload(self.rack, '납품.xlsx', buf.getvalue())
        a = DeliveryAttachment.objects.get()
        r = self.c.get(f'/api/receiving/files/att/{a.id}/')
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertTrue(r.content.startswith(b'%PDF'))

    def test_place_api(self):
        u = ReceivingUnit.objects.create(project=self.p, block='server', model='DL380 Gen10', seq=3, hostname='NEW-01')
        d = self.call('get', '/api/receiving/projects/P-1/').json()
        info = next(x for x in d['units'] if x['id'] == u.id)
        self.assertEqual((info['placed_at'], info['size_u_guess'], info['kind']), ('', 2, 'server'))
        self.assertIn('ADC-RACK-01 U1', next(x for x in d['units'] if x['seq'] == 1)['placed_at'])
        body = {'items': [{'id': u.id, 'rack_id': self.rack.id, 'start_u': 1}]}
        self.assertEqual(self.call('post', '/api/receiving/projects/P-1/place/', body).status_code, 400)   # U1 에 이미 장비
        body['items'][0]['start_u'] = 20
        r = self.call('post', '/api/receiving/projects/P-1/place/', body)
        self.assertEqual((r.status_code, r.json()['placed']), (200, 1))
        self.assertEqual(ServerAsset.objects.get(hostname='NEW-01').start_u, 20)
