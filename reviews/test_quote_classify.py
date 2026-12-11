from django.test import SimpleTestCase

from .quote_classify import classify, is_oem, part_key


def L(desc, label='', part_no='', amount=1000):
    return {'desc': desc, 'label': label, 'part_no': part_no or label, 'amount_supply': amount}


CASES = [
    # (줄, 묶음 종류, 묶음 머리 글자, 기대)
    (L('Intel Xeon 6511P 2.3GHz 16-core 150W Processor for HPE', 'P74505-B21'), 'server', '', 'cpu'),
    (L('Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE', 'P80763-B21'), 'server', '', 'memory'),
    (L('HPE 3.84TB NVMe Gen4 High Performance Read Intensive SFF BC U.3 Static PM1753 SSD', 'P78806-B21'), 'server', '', 'disk'),
    (L('HPE MR216i-o Gen11 x16 Lanes without Cache OCP SPDM Storage Controller', 'P47789-B21'), 'server', '', 'mainboard'),
    (L('HPE ProLiant Compute DL3XX Gen12 1U 8SFF x1 Tri-Mode U.3 L-Shaped Backplane Kit', 'P75084-B21'), 'server', '', 'mainboard'),
    (L('Intel E810-XXVDA2 Ethernet 10/25Gb 2-port SFP28 OCP3 Adapter for HPE', 'P10106-B21'), 'server', '', 'mainboard'),
    (L('HPE SN1620E 32Gb 2p FC SecureHBA', 'S4S01A'), 'server', '', 'mainboard'),
    (L('HPE 5 Year Tech Care Basic wDMR DL320 Gen12 SP HW Service', 'H44TKE'), 'server', '', 'service'),
    (L('HPE iLO Advanced 1-server License with 1yr Support on iLO Licensed Features', '512485-B21'), 'server', '', 'mainboard'),
    (L('HPE 1.2TB SAS 12G Mission Critical 10K SFF BC 3-year Warranty Multi Vendor HDD', 'P28586-B21'), 'server', '', 'disk'),
    (L('HPE ProLiant Compute DL320 Gen12 SFF Configure-to-order Server', 'P71437-B21'), 'server', '', 'mainboard'),
    (L('ProSupport Plus 및 4시간 미션 크리티컬 Initial, 60 개월', 'Warranty'), 'server', '', 'service'),
    (L('M.2 480GB (BOSS-N1 컨트롤러 카드 포함, RAID 1)', 'SSD'), 'server', '', 'disk'),
    (L('PERC H365i Controller, Front, DCMHS', 'PERC'), 'server', '', 'mainboard'),
    (L('2.5" Chassis with up to 8 Hard Drives (SAS/SATA), Smart Flow,', 'Base'), 'server', '', 'mainboard'),
    (L('Broadcom 57414 Dual Port 10/25GbE SFP28 (10G GBIC 포함)', 'NIC'), 'server', '', 'mainboard'),
    (L('16GB RDIMM 6400Mt/s, Single Rank (Samsung)', 'Parts'), 'item', 'Parts', 'memory'),
    (L('PM893A Samsung 960GB SATA RI SSD'), 'item', 'Parts', 'disk'),
    (L('Windows 2025 Standard server 16 Core (Dell OEM)', 'OS'), None, '', 'os'),
    (L('NetApp A30'), 'item', 'Storage', 'controller'),
    (L('Cisco MDS 9148T 32G FC switch, w/ 24 active ports', '24포트'), 'section', '', 'item'),
    (L('RoseHA for (Linux) Server Edition', 'SAN 세트'), 'section', '', 'item'),
    (L('Red Hat Enterprise Linux Server 2 Sockets or 2 Guests 5 Year Subscription 9x5 Support E-LTU', 'G3J33AAE'), 'section', '', 'os'),
    (L('Oracle Database Enterprise Edition Processor Perpetual'), None, '', 'oracle'),
    (L('RoseMirrorHA v6.1 for Windows', 'HA'), 'item', 'SW', 'item'),
    (L('ATEN 17 inch Single Rail 16-Port PS/2-USB LCD KVMP #CL5716M', 'KVM'), 'item', 'Rack', 'item'),
    (L('- 25GbE  x 8port', amount=0), 'item', 'Storage', 'note'),
]


class QuoteClassifyTest(SimpleTestCase):
    def test_cases(self):
        for line, kind, head, want in CASES:
            with self.subTest(desc=line['desc']):
                self.assertEqual(classify(line, kind, head), want)

    def test_part_key(self):
        a = L('Intel Xeon 6511P 2.3GHz 16-core 150W Processor for HPE', 'P74505-B21')
        b = L('Intel Xeon 6 Performance 6511P 2.3G, 16C/32T, 72M Cache, Turbo, (150W) DDR5-6400', 'CPU')
        self.assertEqual(part_key('cpu', a), 'cpu:6511P')
        self.assertEqual(part_key('cpu', b), 'cpu:6511P')
        self.assertEqual(part_key('memory', L('Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE')), 'memory:64GB')
        self.assertEqual(part_key('mainboard', L('HPE MR216i-o …', ' P47789-B21 ')), 'pn:P47789-B21')
        self.assertTrue(part_key('item', L('Aten 8포트 17" 모니터 일체형 KVM스위치', 'KVM')).startswith('desc:'))

    def test_is_oem(self):
        self.assertTrue(is_oem(L('Windows 2025 Standard server 16 Core (Dell OEM)')))
        self.assertFalse(is_oem(L('Windows Server 2025 Standard 2Core VL')))
