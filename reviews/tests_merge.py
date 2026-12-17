"""PPT + 엑셀 함께 올리기·예전 엑셀 표기·License '기존' 줄·장비명 나누기 (2026-12-16)"""
from django.test import SimpleTestCase

from . import merge_src, spec
from .rack import unit_names


def srv(name, **data):
    return {'block': 'server', 'kind': '서버', 'name': name, 'maker': 'DELL', 'model': 'R650', 'qty': 1, 'origin': 'new', 'data': data}


class MergeTest(SimpleTestCase):
    def test_merge_fills_empty_from_excel(self):
        ppt = [srv('P4F-DAM-DB-01', cpu='Xeon-Silver 4309Y', cpu_qty=2, mem='DDR4 32GB', mem_qty=6, os='vSphere 8.0', nics=[]),
               {'block': 'storage', 'kind': '스토리지', 'name': 'X20', 'maker': 'PURE', 'model': 'X20', 'qty': 1,
                'data': {'disks': [{'type': 'NVME', 'ratio': 0.72}]}},
               {'block': 'etc', 'kind': 'Rack', 'name': 'Rack', 'maker': 'DELL', 'model': 'AR3300', 'qty': 1, 'data': {'spec': '42U'}},
               {'block': 'nw', 'kind': '1G L2 Switch', 'name': '1G L2 Switch', 'maker': 'ARUBA', 'model': 'JL815A', 'qty': 1, 'data': {}},
               {'block': 'license', 'kind': 'SW', 'maker': '미래로시스템', 'model': 'DAMS', 'qty': 10, 'data': {'version': '3.0'}},
               {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': 24,
                'data': {'version': '2022', 'edition': 'Standard', 'basis': ''}}]
        xl = [srv('P4F-DAM-DB-01', cpu='Xeon-Silver 4309Y', cpu_qty=2, mem='32', mem_qty=6, nics=[{'model': '10G 2Port', 'qty': 2}],
                  hbas=[{'model': 'FC', 'qty': 1}], core=16, vm_win=2),
              {'block': 'storage', 'kind': '스토리지', 'name': 'X20', 'maker': 'PURE', 'model': 'X20', 'qty': 1,
               'data': {'disks': [{'type': 'NVME', 'ratio': 0.575, 'usable_in': 12.65}]}},
              {'block': 'etc', 'kind': 'Rack', 'name': '', 'maker': 'DELL', 'model': 'AR3300', 'qty': 1, 'data': {'spec': '42U'}},
              {'block': 'nw', 'kind': '1G L2 Switch', 'name': '', 'maker': 'ARUBA', 'model': 'JL815A', 'qty': 1, 'data': {'spec': '1G 48Port'}},
              {'block': 'server', 'kind': '서버', 'name': 'ONLY-XL', 'model': 'R360', 'qty': 1, 'data': {}},
              {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': 24,
               'data': {'version': '2022', 'basis': 'win_vl'}},
              {'block': 'license', 'kind': 'HyperVisor', 'maker': 'VMWare', 'model': 'vSphere', 'qty': 10, 'data': {'version': '8'}}]
        items, warns = merge_src.merge(ppt, xl)
        db = items[0]
        self.assertEqual(db['data']['mem'], 'DDR4 32GB')            # 표기는 PPT
        self.assertEqual(db['data']['nics'], [{'model': '10G 2Port', 'qty': 2}])   # 빈 칸은 엑셀
        self.assertEqual((db['data']['core'], db['data']['vm_win']), (16, 2))
        self.assertEqual(items[1]['data']['disks'][0]['ratio'], 0.575)  # 스토리지 디스크는 엑셀
        self.assertEqual(items[3]['data']['spec'], '1G 48Port')
        hw = [i for i in items if i['block'] != 'license']
        self.assertEqual([i['name'] for i in hw][-1], 'ONLY-XL')     # 엑셀에만 있는 줄은 뒤에
        self.assertEqual(len(hw), 5)                                 # Rack은 이름이 달라도 모델로 맞춤
        lic = [i for i in items if i['block'] == 'license']
        self.assertEqual([i['model'] for i in lic], ['DAMS', 'Windows Server Volume', 'vSphere'])
        self.assertEqual(lic[1]['data']['basis'], 'win_vl')          # 수량 기준만 엑셀에서
        self.assertTrue(any('ONLY-XL' in w for w in warns))
        self.assertTrue(any('vSphere' in w for w in warns))


class LegacyExcelTest(SimpleTestCase):
    def test_license_kind_and_model(self):
        it = spec._legacy_license({'kind': 'SW', 'maker': 'MicroSoft', 'model': 'Windows_Server_volume'}, 'OS')
        self.assertEqual((it['kind'], it['model']), ('OS', 'Windows Server Volume'))
        it = spec._legacy_license({'kind': 'SW', 'maker': 'VMWare', 'model': 'vSphere'}, 'Hypervisor')
        self.assertEqual(it['kind'], 'HyperVisor')
        it = spec._legacy_license({'kind': 'SW', 'maker': '미래로시스템', 'model': 'DAMS'}, 'OS')
        self.assertEqual(it['kind'], 'SW')   # 자사 SW는 그대로

    def test_switch_kinds(self):
        it = spec._legacy_switch({'block': 'etc', 'kind': '1G스위치'})
        self.assertEqual((it['block'], it['kind']), ('nw', '1G L2 Switch'))
        it = spec._legacy_switch({'block': 'etc', 'kind': 'SAN스위치'})
        self.assertEqual((it['block'], it['kind']), ('etc', 'SAN'))
        it = spec._legacy_switch({'block': 'etc', 'kind': 'KVM'})
        self.assertEqual((it['block'], it['kind']), ('etc', 'KVM'))


class LicenseExistingTest(SimpleTestCase):
    srv = {'block': 'server', 'name': 'SVR', 'qty': 3, 'origin': 'new',
           'data': {'os': 'Windows Server 2022', 'cpu': 'X', 'cpu_qty': 1, 'core': 16}}
    old = {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': 24, 'origin': 'existing',
           'data': {'version': '2022', 'edition': 'Standard', 'basis': 'win_vl'}}
    auto = {'block': 'license', 'kind': 'OS', 'maker': 'MicroSoft', 'model': 'Windows Server Volume', 'qty': None, 'origin': 'auto',
            'data': {'version': '2022', 'edition': 'Standard', 'basis': 'win_vl'}}

    def test_existing_with_basis_keeps_input_as_held(self):
        rows = spec.compute([self.srv, self.old, self.auto])['rows']
        self.assertEqual((rows[1]['qty'], rows[1]['qty_existing'], rows[1]['origin']), (0, 24, 'existing'))
        self.assertTrue(rows[1]['basis_held_input'])
        self.assertEqual(rows[2]['qty'], 24)   # 신규 서버 몫은 자동 줄이 한 번만 구매

    def test_existing_alone_adds_new_server_share(self):
        rows = spec.compute([self.srv, self.old])['rows']
        self.assertEqual((rows[1]['qty'], rows[1]['qty_existing']), (24, 24))   # 보유 24 + 증설 24 (직접 입력 '기존' 줄과 같은 규칙)


class UnitNamesTest(SimpleTestCase):
    def test_space_separator(self):
        self.assertEqual(unit_names('DAMS SAN TOP/BOT', 2), ['DAMS SAN TOP', 'DAMS SAN BOT'])
        self.assertEqual(unit_names('DAMS-SAN-TOP/BOT', 2), ['DAMS-SAN-TOP', 'DAMS-SAN-BOT'])
        self.assertEqual(unit_names('DAMS AP 01~03', 3), ['DAMS AP 01', 'DAMS AP 02', 'DAMS AP 03'])
        self.assertEqual(unit_names('KVM', 2), ['KVM (1/2)', 'KVM (2/2)'])


class DbmsNodesTest(SimpleTestCase):
    """DBMS 그림: 고른 서버 대수만큼, 대마다 DB 라벨 (2026-12-16 강재규: 4대를 골라도 2대만 그려지던 것)"""
    def test_labels_by_license_and_role(self):
        from .dbms import node_labels, caption
        got = node_labels([('P4F-DAM-DB-01', 1, ['oracle_ee']), ('P4F-DAM-DB-02', 1, []),
                           ('P4F-DAM-MST-01', 1, []), ('P4F-DAM-MST-02', 1, [])], 'Oracle 19c Ent. / Postgres16')
        self.assertEqual(got, ['Oracle', 'Oracle', 'PostgreSQL', 'PostgreSQL'])
        self.assertEqual(node_labels([('DB-A/S', 2, ['oracle_ee'])], 'Oracle Enterprise 19c'), ['Oracle', 'Oracle'])
        self.assertEqual(caption('san', 4, True, 'Active/Standby'), '이중화 구성(서버 4대 + 스토리지 1대 + 스위치 2대)')

    def test_engine_draws_all_nodes(self):
        from pptx import Presentation
        from .engine import make_ppt
        prs = Presentation()
        log = []
        make_ppt.fill_dbms(prs, [{'title': 'DAMS27', 'arch': 'san', 'storage_label': 'X20', 'mode': 'Active/Standby',
                                  'nodes': ['Oracle', 'Oracle', 'PostgreSQL', 'PostgreSQL']}], log)
        texts = [sh.text_frame.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame]
        self.assertEqual(texts.count('Oracle'), 2)
        self.assertEqual(texts.count('PostgreSQL'), 2)
