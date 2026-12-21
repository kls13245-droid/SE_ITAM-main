"""Parts 정보 → 서버 후면 카드 자동 넣기 (2026-12-21 박동인)"""
import io
import json
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from assets.rear_parts import card_of, cards_from_parts, plan_layout
from intake.models import IntakeRack, IntakeServer

TMP = tempfile.mkdtemp(prefix='rear-parts-')


class CardOfTest(TestCase):
    def test_model_names(self):
        cases = {
            ('NIC', 'Broadcom BCM57414 Ethernet 10/25Gb 2-port SFP28 OCP3 Adapter for HPE'): ('nic25g2', True),
            ('NIC', 'Intel I350 Ethernet 1Gb 4-port BASE-T Adapter'): ('nic1g4', False),
            ('NIC', 'Broadcom 5720 Dual Port 1GbE LOM'): ('nic1g2', True),
            ('NIC', 'Intel X710-DA2 10GbE SFP+ Dual Port Adapter'): ('nic10g2', False),
            ('NIC', 'Intel X710 Quad Port 10GbE SFP+'): ('nic10g4', False),
            ('NIC', 'Broadcom 57416 Dual Port 10GbE BASE-T Adapter'): ('nic10gt2', False),
            ('NIC', 'Mellanox ConnectX-6 Dx 100GbE QSFP56 2-port'): ('nic100g2', False),
            ('HBA', 'Emulex LPe35002 32Gb 2-port Fibre Channel HBA'): ('hba2', False),
            ('', 'QLogic QLE2770 32Gb Single Port FC HBA'): ('hba1', False),
            ('', 'HPE SN1610Q 32Gb 2-port Fibre Channel Host Bus Adapter'): ('hba2', False),
        }
        for (cat, model), want in cases.items():
            self.assertEqual(card_of(cat, model), want, model)
        for cat, model in (('Controller', 'HPE MR416i-o Gen11 x16 Lanes 8GB Cache OCP SPDM Storage Controller'),
                           ('RAID', 'Dell PERC H755 RAID Controller'), ('Memory', '64GB DDR5 RDIMM'),
                           ('SSD/HDD', '3.84TB NVMe Gen4 SSD'), ('CPU', 'Intel Xeon 6511P 16-core'),
                           ('GPU', 'NVIDIA L40S 48GB'), ('', 'HPE 12Gb SAS HBA E208e-p')):
            self.assertIsNone(card_of(cat, model), model)

    def test_qty_and_layout(self):
        cards = cards_from_parts([
            {'category': 'NIC', 'model': 'BCM57414 10/25Gb 2-port SFP28 OCP3', 'qty': 1},
            {'category': 'HBA', 'model': 'LPe35002 32Gb 2-port FC', 'qty': 2},
            {'category': 'Memory', 'model': '64GB', 'qty': 8},
        ])
        self.assertEqual([c[0] for c in cards], ['nic25g2', 'hba2', 'hba2'])
        layout, left = plan_layout(cards)
        self.assertEqual([r['cards'] for r in layout['risers']], [['hba2', 'hba2', None], [None, None, None], ['nic25g2', None]])
        self.assertEqual(left, [])
        _, left = plan_layout([('nic1g2', False, 'x')] * 10)   # 슬롯 8개
        self.assertEqual(len(left), 2)


@override_settings(INTAKE_FILES_ROOT=TMP)
class PartsToRearTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        User.objects.create_user('se', password='pw')
        self.c = Client()
        self.c.login(username='se', password='pw')
        self.rack = IntakeRack.objects.create(name='R-01', total_u=42)
        self.a = IntakeServer.objects.create(rack=self.rack, start_u=30, hostname='DB-A', asset_type='server')
        self.b = IntakeServer.objects.create(rack=self.rack, start_u=20, hostname='SVC-01', asset_type='server',
                                             rear={'layout': {'risers': [{'id': 'r1', 'kind': 'riser2', 'cards': ['nic1g2', None]}]},
                                                   'links': {}})

    @staticmethod
    def xlsx():
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws['B6'], ws['C6'] = '고객사', '제품'
        for c0, name in ((4, 'Server'), (8, 'NIC'), (12, 'HBA'), (16, 'Memory')):
            ws.cell(6, c0, name)
            ws.merge_cells(start_row=6, start_column=c0, end_row=6, end_column=c0 + 3)
            for i, h in enumerate(('제조사', 'Part_No', 'Model', 'S/N')):
                ws.cell(7, c0 + i, h)

        def dev(r, name, sn, nics, hba_sns, mem_sns):
            n = max(len(nics), len(hba_sns), len(mem_sns), 1)
            ws.cell(r, 2, 'SEC')
            ws.cell(r, 3, name)
            for i, v in enumerate(('HPE', 'P71437-B21', 'DL380 Gen11', sn)):
                ws.cell(r, 4 + i, v)
            for k, (pn, model, s) in enumerate(nics):
                ws.cell(r + k, 8, 'Broadcom'); ws.cell(r + k, 9, pn); ws.cell(r + k, 10, model); ws.cell(r + k, 11, s)  # noqa: E702
            for i, v in enumerate(('Emulex', 'R2E09A', 'HPE SN1610E 32Gb 2-port Fibre Channel HBA')):
                ws.cell(r, 12 + i, v)
            for k, s in enumerate(hba_sns):
                ws.cell(r + k, 15, s)
            for i, v in enumerate(('SAMSUNG', 'P80763', '64GB DDR5')):
                ws.cell(r, 16 + i, v)
            for k, s in enumerate(mem_sns):
                ws.cell(r + k, 19, s)
            if n > 1:
                for c in list(range(2, 8)) + [12, 13, 14, 16, 17, 18]:
                    ws.merge_cells(start_row=r, start_column=c, end_row=r + n - 1, end_column=c)
            return r + n
        r = dev(8, 'DB-A', 'SGH001', [('P26259-B21', 'Broadcom BCM57414 Ethernet 10/25Gb 2-port SFP28 OCP3 Adapter', 'N1'),
                                      ('P21106-B21', 'Intel I350 Ethernet 1Gb 4-port BASE-T Adapter', 'N2')],
                ['H1', 'H2'], ['M1', 'M2', 'M3'])
        dev(r, 'SVC-01', 'SGH002', [('P21106-B21', 'Intel I350 Ethernet 1Gb 4-port BASE-T Adapter', 'N3')], ['H3'], ['M4'])
        b = io.BytesIO()
        wb.save(b)
        return b.getvalue()

    def test_apply_parts_fills_empty_rear(self):
        r = self.c.post(f'/api/intake/racks/{self.rack.id}/parts/',
                        {'file': SimpleUploadedFile('parts.xlsx', self.xlsx()), 'apply': '1', 'mapping': json.dumps({})})
        self.assertEqual(r.status_code, 200, r.content.decode())
        d = r.json()
        self.assertEqual(d['result']['rear_cards'], 4)   # DB-A: OCP 25G + 1G 4포트 + HBA ×2
        self.assertTrue(any('후면 구성이 이미 있는 장비' in w and 'SVC-01' in w for w in d['warnings']))
        self.a.refresh_from_db()
        self.assertEqual([x['cards'] for x in self.a.rear['layout']['risers']],
                         [['nic1g4', 'hba2', 'hba2'], [None, None, None], ['nic25g2', None]])
        self.b.refresh_from_db()
        self.assertEqual(self.b.rear['layout']['risers'][0]['cards'], ['nic1g2', None])   # 사람이 만든 구성 그대로
        # 후면 화면: 사용할 수 있는 Parts 카드 표시 → 「Parts에서 카드 넣기」로 바꿈
        g = self.c.get(f'/api/rear/intake/{self.b.id}/').json()
        self.assertEqual([x['label'] for x in g['parts_cards']], ['1G NIC 4포트', 'HBA 2포트'])
        p = self.c.post(f'/api/rear/intake/{self.b.id}/from-parts/', content_type='application/json').json()
        self.assertEqual(p['result'], {'made': 2, 'left': []})
        self.b.refresh_from_db()
        self.assertEqual([x['cards'] for x in self.b.rear['layout']['risers']],
                         [['nic1g4', 'hba2', None], [None, None, None], [None, None]])
        self.assertEqual(p['device']['total'], 1 + 4 + 2)

    def test_card_change_unlinks_slot(self):
        """슬롯의 카드가 바뀌면(1G NIC 2포트 → 1G NIC 4포트) 그 슬롯 포트의 연결은 양쪽 다 끊김"""
        sw = IntakeServer.objects.create(rack=self.rack, start_u=42, hostname='SW', asset_type='switch')
        r = self.c.put(f'/api/rear/intake/{self.b.id}/', {'links': {'r1s1p1': {'dev': sw.id, 'port': 'p1', 'cable': 'UTP (Cat6)'},
                                                                     'mgmt': {'dev': sw.id, 'port': 'p2'}}},
                       content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content.decode())
        self.b.refresh_from_db()
        self.c.put(f'/api/rear/intake/{self.b.id}/', {'layout': {'risers': [{'id': 'r1', 'kind': 'riser2', 'cards': ['nic1g4', None]}]}},
                   content_type='application/json')
        self.b.refresh_from_db()
        sw.refresh_from_db()
        self.assertEqual(sorted(self.b.rear['links']), ['mgmt'])
        self.assertEqual(sorted(sw.rear['links']), ['p2'])

    def test_from_parts_without_nic(self):
        r = self.c.post(f'/api/rear/intake/{self.a.id}/from-parts/', content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('NIC·HBA', r.json()['error'])
