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
        self.case = ReviewCase.objects.create(title='T')
        SpecItem.objects.create(case=self.case, block='server', model=R760, qty=2)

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
