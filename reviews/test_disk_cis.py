"""디스크 분류·CIS 용도·견적 디스크 확인 (2026-12-22)"""
import json

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from assets.services import ValidationError
from catalog import disk_types
from catalog.models import MasterList, PartCode

from . import master_edit, spec
from .quote_disks import check_line, head_disks
from .services import add_list_value


class DiskTypeTest(SimpleTestCase):
    def test_classify(self):
        for text, want in (
                ('HPE 3.84TB NVMe Gen4 High Performance Read Intensive SFF BC U.3 Static PM1753 SSD', 'NVMe'),
                ('M.2 480GB (BOSS-N1 컨트롤러 카드 포함, RAID 1)', 'M.2'), ('M.2 NVMe 480GB', 'M.2'),
                ('HPE NS204i-u Gen11 NVMe Hot Plug Boot Optimized Storage Device', 'M.2'),
                ('960GB SSD SATA Read Intensive 6Gbps 512 2.5in Hot-plug AG Drive, 1 DWPD', 'SSD'),
                ('HPE 800GB SAS 12G Mixed Use SFF BC PM1645a SSD', 'SSD'), ('D4 1.6TB SAS FLASH 25X2.5 SSD', 'SSD'),
                ('D4  4TB NLSAS 15X3.5 DRIVE', 'HDD'), ('HDD 8TB Disk', 'HDD'), ('SATA', ''), ('SAS', ''), ('480GB', '')):
            self.assertEqual(disk_types.classify(text), want, text)

    def test_size(self):
        self.assertEqual(disk_types.size_gb('1.92', 'TB'), disk_types.size_gb('1920'))
        self.assertEqual(disk_types.part_type_size('NVMe 1.92'), ('NVMe', 1920))
        self.assertEqual(disk_types.part_type_size('M.2 480'), ('M.2', 480))
        self.assertEqual(disk_types.part_type_size('SATA 4'), ('SATA', 4000))

    def test_samsung(self):
        for t in ('Samsung 32GB 2Rx4 PC5-6400B-R Kit HPE', 'HPE 3.2TB NVMe U.3 Static PM1755 SSD', 'MZVL6960HFLB 960GB M.2 SSD'):
            self.assertTrue(disk_types.samsung_mark(t), t)
        for t in ('32GB RDIMM, 5600MT/s, Dual Rank', 'M.2 480GB (BOSS-N1 컨트롤러 카드 포함, RAID 1)',
                  'HPE 64GB (1x64GB) Dual Rank x4 DDR5-6400 CAS-52-52-52 EC8 Registered Smart FIO Memory Kit'):
            self.assertEqual(disk_types.samsung_mark(t), '', t)


class QuoteDiskCheckTest(SimpleTestCase):
    def test_head(self):
        self.assertEqual(head_disks('R660 8core 2CPU, 128GB(32GB*4) RAM, M.2 480GB *2, HBA*2, 25G 2P*2'), [(480, 'M.2', 'M.2 480GB *2')])
        self.assertEqual([h[:2] for h in head_disks('DL360 256GB ram, 800GB SSD*2, 3.84TB SSD*2, 10G 2p NIC')], [(800, 'SSD'), (3840, 'SSD')])
        self.assertEqual([h[:2] for h in head_disks('DL320 64GB RAM, 3.2TB Nvme*2, arraycard')], [(3200, 'NVMe')])

    def test_line(self):
        r = check_line('disk', 'M.2 480GB (BOSS-N1 컨트롤러 카드 포함, RAID 1)', head_disks('480GB SSD*2'))
        self.assertEqual((r['type'], r['differs'], r['need_maker']), ('M.2', True, True))
        r = check_line('disk', 'HPE 800GB SAS 12G Mixed Use SFF BC PM1645a SSD', head_disks('800GB SSD*2, 3.84TB SSD*2'))
        self.assertEqual((r['type'], r['differs'], r['need_maker'], r['samsung']), ('SSD', False, False, 'PM1645a'))
        self.assertFalse(check_line('disk', 'HDD 8TB Disk', [])['need_maker'])   # HDD는 제조사 제한 없음
        self.assertTrue(check_line('memory', '32GB RDIMM, 5600MT/s', [])['need_maker'])


def server(dtype, size, unit, maker='HPE'):
    return {'block': 'server', 'name': 'A', 'maker': maker, 'model': '', 'qty': 1, 'origin': 'new',
            'data': {'disks': [{'type': dtype, 'size': size, 'unit': unit, 'qty': 2}]}}


def storage(dtype, size, unit, maker='DELL'):
    return {'block': 'storage', 'name': 'S', 'maker': maker, 'model': '', 'qty': 1, 'origin': 'new',
            'data': {'disks': [{'type': dtype, 'size': size, 'unit': unit, 'count': 9}]}}


class DiskCisTest(TestCase):
    def part(self, name, cis='', **kw):
        return PartCode.objects.create(name=name, key=spec._code_key(name, ' .-('), cis_code=cis, category='disk', **kw)

    def disk(self, item):
        return spec.compute([item], spec.Master.from_db())['rows'][0]['disks'][0]

    def test_common_code_still_works(self):
        self.part('SSD 960', 'Q430-108305')
        self.part('SSD 960', 'Q430-101242', vendor='DELL')
        self.assertEqual(self.disk(server('SSD', 960, 'GB'))['code'], 'Q430-108305')
        self.assertEqual(self.disk(server('SSD', 960, 'GB', 'DELL'))['code'], 'Q430-101242')
        self.assertEqual(self.disk(storage('SSD', 960, 'GB'))['code'], 'Q430-101242')

    def test_usage_split(self):
        self.part('SSD 800', 'Q430-111111', vendor='DELL', usage='server', verify='ok')
        self.part('SSD 800', 'Q430-222222', vendor='DELL', usage='storage')
        a, b = self.disk(server('SSD', 800, 'GB', 'DELL')), self.disk(storage('SSD', 800, 'GB'))
        self.assertEqual((a['code'], a['state'], b['code'], b['state']), ('Q430-111111', 'ok', 'Q430-222222', ''))

    def test_other_usage_not_used(self):
        self.part('SSD 800', 'Q430-222222', vendor='DELL', usage='storage')
        d = self.disk(server('SSD', 800, 'GB', 'DELL'))
        self.assertEqual((d['code'], d['cands']), ('확인필요', []))

    def test_candidates(self):
        self.part('SSD 3.84', 'Q430-333333', vendor='HPE')
        self.part('SSD 3.84', 'Q430-444444', vendor='DELL')
        d = self.disk(server('NVMe', 3.84, 'TB'))
        self.assertEqual((d['code'], [(c['name'], c['cis_code']) for c in d['cands']]), ('확인필요', [('SSD 3.84', 'Q430-333333')]))

    def test_legacy_sata(self):
        self.part('SATA 4', 'Q430-108721')
        self.assertEqual(self.disk(storage('SATA', 4, 'TB'))['code'], 'Q430-108721')    # 예전 심의 그대로
        d = self.disk(storage('HDD', 4, 'TB'))                                          # 이름을 바꾸기 전에는 후보로만
        self.assertEqual((d['code'], d['cands'][0]['name']), ('확인필요', 'SATA 4'))
        PartCode.objects.update(name='HDD 4', key='code_HDD_4')
        self.assertEqual(self.disk(storage('SATA', 4, 'TB'))['code'], 'Q430-108721')    # 이름을 바꿔도 예전 심의가 깨지지 않음
        self.assertEqual(self.disk(storage('HDD', 4, 'TB'))['code'], 'Q430-108721')

    def test_save_code(self):
        p = master_edit.save_code({'name': 'SSD 800', 'cis_code': 'Q430-143801', 'category': 'disk', 'usage': 'server', 'verify': 'ok'})
        master_edit.save_code({'name': 'SSD 800', 'category': 'disk', 'usage': 'storage'})
        with self.assertRaises(ValidationError):
            master_edit.save_code({'name': 'SSD 800', 'usage': 'storage'})
        with self.assertRaises(ValidationError):
            master_edit.save_code({'name': 'SSD 1.6', 'verify': 'ok'})   # 코드 없이 확정 불가
        p = master_edit.save_code({'cis_code': 'Q430-999999'}, p)
        self.assertEqual(p.verify, '')   # 코드가 바뀌면 다시 확인

    def test_list_fixed(self):
        with self.assertRaises(ValidationError):
            add_list_value('DiskType', 'SATA')

    def test_monday_unclear_usage(self):
        from .cis_sync import compare_board
        self.part('SSD 800', '', usage='server')
        self.part('SSD 800', '', usage='storage')
        r = compare_board([{'name': 'SSD 800', 'cis': 'Q430-143801', 'group': 'DISK'}])['rows'][0]
        self.assertEqual((r['action'], r['checked']), ('conflict', False))

    def test_api(self):
        self.client.force_login(User.objects.create_user('kjk', password='x', is_staff=True))
        MasterList.objects.create(name='제조사_서버', values=['DELL', 'HPE'])   # 등록된 벤더만 고를 수 있음 (PR #218)
        r = self.client.post('/api/reviews/master/codes/', json.dumps({'name': 'NVMe 3.84', 'vendor': 'HPE', 'category': 'disk', 'usage': 'server',
                             'customer_name': 'SSD 3.84TB'}), content_type='application/json')
        self.assertEqual((r.status_code, r.json()['usage'], r.json()['customer_name']), (201, 'server', 'SSD 3.84TB'))


class MergedWithCisTabTest(TestCase):
    """CIS 코드 관리 탭(PR #218)과 용도·확인 상태(PR #216)를 합치며 맞춘 곳"""
    def test_unify_keeps_usage_apart(self):
        from .vendors import unify
        PartCode.objects.create(name='SSD 960', key='code_SSD_960', vendor='DELL', usage='storage', cis_code='Q430-111111', category='disk')
        PartCode.objects.create(name='SSD 960', key='code_SSD_960', vendor='델', usage='server', cis_code='Q430-222222', category='disk')
        self.assertEqual(unify('DELL', ['델'])['changed'], 1)
        self.assertEqual(sorted(PartCode.objects.filter(vendor='DELL').values_list('usage', flat=True)), ['server', 'storage'])

    def test_missing_when_only_vendor_usage_rows(self):
        m = spec.Master(codes={'code_SSD_960': ''}, usage_codes={('code_SSD_960', 'DELL', 'server'): 'Q430-222222'})
        self.assertEqual(m.code('code_SSD_960', 'SSD 960', 'DELL', 'disk', 'server'), 'Q430-222222')
        self.assertEqual(m.missing, {})
        m.code('code_SSD_960', 'SSD 960', 'HPE', 'disk', 'server')
        self.assertEqual(list(m.missing), [('CODE_SSD_960', 'HPE')])
