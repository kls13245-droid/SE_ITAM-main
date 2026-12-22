import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from catalog.models import DirectPrice
from .models import Quote, ReviewCase, SpecItem
from . import quote_service as qs
from .quote_testdata import make_tni_wb, make_tobedone_wb

TMP = tempfile.mkdtemp(prefix='quote-test-')


def srv(case, name, cpu, mem, mem_qty, disks, order):
    return SpecItem.objects.create(case=case, block='server', name=name, maker='DELL', model='R470', qty=1, order=order,
                                   data={'cpu': cpu, 'cpu_qty': 1, 'mem': mem, 'mem_qty': mem_qty, 'os': 'Win2022',
                                         'disks': disks})


def tni_case():
    case = ReviewCase.objects.create(title='ATOMS 테스트')
    m2, ssd = {'type': 'M.2', 'size': 480, 'unit': 'GB', 'qty': 2}, {'type': 'SSD', 'size': 960, 'unit': 'GB', 'qty': 2}
    ids = {}
    for i, n in enumerate(('S2-DB-A', 'S2-DB-S')):
        ids[n] = srv(case, n, 'Xeon 6511P', 'DDR5 16', 4, [m2, ssd], i).id
    for i, n in enumerate(('S2-MST-A', 'S2-MST-S', 'S2-LDR-01', 'S2-LDR-02')):
        ids[n] = srv(case, n, 'Xeon 6507P', 'DDR5 32', 1, [ssd], 10 + i).id
    mk = lambda **kw: SpecItem.objects.create(case=case, **kw).id
    ids['rack'] = mk(block='etc', kind='Rack', name='Rack', model='42U Rack', qty=1, order=20, data={})
    ids['kvm'] = mk(block='etc', kind='KVM', name='KVM', model='CL5716M', qty=1, order=21, data={})
    ids['sw'] = mk(block='nw', kind='L2', name='1G L2', maker='Arista', model='DCS-7010TX-48', qty=1, order=22, data={})
    ids['ha'] = mk(block='license', kind='HA', maker='RoseDataSystems', model='RoseHA Mirror', qty=3, order=30,
                   data={'edition': 'Windows', 'basis': 'rose_mirror'})
    ids['win'] = mk(block='license', kind='OS', maker='MicroSoft', model='Windows Server DSP', qty=7, order=31,
                    data={'version': '2025', 'basis': 'win_dsp'})
    return case, ids


def row(summary, sid, cat):
    return next(r for r in summary['rows'] if r['spec_item'] == sid and r['category'] == cat)


@override_settings(QUOTE_FILES_ROOT=TMP)
class QuoteServiceTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user('q', password='x')
        self.case, self.ids = tni_case()
        self.round = qs.create_round(self.case, self.user)

    def add_tni(self, samsung=False, rnd=None):
        sheet = 'ATOMS+Samsung Parts' if samsung else 'ATOMS'
        return qs.add_quote(rnd or self.round, make_tni_wb(samsung), 'tni.xlsx', sheet=sheet, user=self.user)

    def test_round_snapshot(self):
        r2 = qs.create_round(self.case, self.user)
        self.assertEqual((self.round.no, r2.no), (1, 2))
        self.assertEqual(len(self.round.spec_snapshot), self.case.spec_items.count())

    def test_auto_map_servers(self):
        q = self.add_tni()
        db = q.groups.get(label='T-ATOMS-DB')
        ml = q.groups.get(label='T-ATOMS-Master,Loader')
        self.assertEqual(sorted(db.spec_items.values_list('id', flat=True)), sorted([self.ids['S2-DB-A'], self.ids['S2-DB-S']]))
        self.assertEqual(ml.spec_items.count(), 4)

    def test_summary_tni_db(self):
        q = self.add_tni()
        s = qs.round_summary(self.round)
        sid = self.ids['S2-DB-A']
        got = {c: row(s, sid, c)['amounts'][q.id] for c in ('mainboard', 'cpu', 'memory', 'disk', 'service')}
        self.assertEqual(got, {'mainboard': 1_500_000, 'cpu': 1_000_000, 'memory': 2_000_000, 'disk': 1_400_000,
                               'service': 1_500_000})
        self.assertEqual(row(s, self.ids['rack'], 'item')['amounts'][q.id], 2_000_000)
        self.assertEqual(row(s, self.ids['kvm'], 'item')['amounts'][q.id], 1_000_000)
        self.assertEqual(row(s, self.ids['sw'], 'item')['amounts'][q.id], 2_000_000)
        self.assertEqual(row(s, self.ids['ha'], 'item')['amounts'][q.id], 3_000_000)
        quote = s['quotes'][0]
        self.assertEqual(quote['total'], 45_700_000)
        self.assertEqual(s['unmapped'][q.id], [])

    def test_group_to_many_rows(self):
        q = self.add_tni()
        db = q.groups.get(label='T-ATOMS-DB')
        qs.set_group(db, [self.ids['S2-DB-A'], self.ids['S2-DB-S'], self.ids['S2-MST-A']])
        s = qs.round_summary(self.round)
        self.assertTrue(any('견적은 2대인데 구매 사양 서버는 3대가 짝지어짐' in w for w in s['quotes'][0]['warnings']))

    def test_tobedone_storage_lump(self):
        sto = SpecItem.objects.create(case=self.case, block='storage', name='DM Storage', maker='NetApp', model='AFF A30',
                                      qty=1, order=25, data={'disks': [{'type': 'NVMe', 'size': 1.92, 'count': 20}]})
        rnd = qs.create_round(self.case, self.user)
        q = qs.add_quote(rnd, make_tobedone_wb(), 'tbd.xlsx', user=self.user)
        s = qs.round_summary(rnd)
        self.assertEqual(row(s, sto.id, 'controller')['amounts'][q.id], 20_000_000)
        self.assertEqual(row(s, sto.id, 'disk')['amounts'][q.id], 0)
        self.assertEqual(row(s, sto.id, 'service')['amounts'][q.id], 0)
        self.assertTrue(any('스토리지 금액이 나뉘지 않음 — 업체에 분리 요청' in w for w in s['quotes'][0]['warnings']))

    def test_parts_target_group(self):
        q = self.add_tni(samsung=True)
        ml = q.groups.get(label='T-ATOMS-Master,Loader')
        parts32 = q.lines.get(desc__startswith='32GB RDIMM', group__label='Parts', head=False)
        self.assertEqual(parts32.target_group_id, ml.id)
        s = qs.round_summary(self.round)
        self.assertEqual(row(s, self.ids['S2-MST-A'], 'memory')['amounts'][q.id], 900_000 + 900_000)
        self.assertEqual(row(s, self.ids['S2-DB-A'], 'memory')['amounts'][q.id], 2_000_000 + 2_000_000)
        ssd = q.lines.get(desc__startswith='PM893A')
        self.assertIsNone(ssd.target_group_id)   # 960GB SSD는 두 서버 묶음에 다 있어 사용자가 고름
        self.assertIn('교체 대상', ssd.warn)

    def test_direct_price(self):
        q = self.add_tni()
        s = qs.round_summary(self.round)
        r = row(s, self.ids['win'], 'os')
        self.assertEqual((r['amounts'][q.id], r['source'][q.id]), (900_000, 'quote'))
        # OEM 없는 견적 + 직접 구매 단가
        DirectPrice.objects.create(key='win_dsp', unit_price=1_500_000)
        ora = SpecItem.objects.create(case=self.case, block='license', kind='DBMS', maker='Oracle', model='Oracle', qty=1,
                                      order=32, data={'version': '19C', 'edition': 'Enterprise', 'basis': 'oracle_ee'})
        rnd = qs.create_round(self.case, self.user)
        q2 = qs.add_quote(rnd, make_tobedone_wb(), 'tbd.xlsx', user=self.user)
        s2 = qs.round_summary(rnd)
        r = row(s2, self.ids['win'], 'os')
        self.assertEqual((r['amounts'][q2.id], r['source'][q2.id]), (10_500_000, 'direct'))
        self.assertIn('사양서는 DSP(OEM)인데 견적에 OEM 없음 — 직접 구매 단가로 넣음', r['check'][q2.id])
        r = row(s2, ora.id, 'oracle')
        self.assertIsNone(r['amounts'][q2.id])
        self.assertIn('직접 구매 단가 미등록', r['check'][q2.id])

    def test_adopt_and_cost_prices(self):
        a = self.add_tni()
        qs.adopt(a)
        r2 = qs.create_round(self.case, self.user)
        b = self.add_tni(samsung=True, rnd=r2)
        qs.adopt(b)
        p = qs.cost_prices(self.case)
        self.assertEqual(p[self.ids['S2-DB-A']]['ram'], 4_000_000)          # 2차(삼성 부품 포함)
        self.assertEqual(p[self.ids['S2-DB-A']]['disks'], [600_000, 800_000])
        qs.unadopt(b)
        p = qs.cost_prices(self.case)
        self.assertEqual(p[self.ids['S2-DB-A']]['ram'], 2_000_000)          # 1차로 돌아감
        self.assertEqual(p[self.ids['S2-DB-A']]['svr'], 1_500_000)
        self.assertEqual(p[self.ids['win']]['sw'], 900_000)
        self.assertEqual(p[self.ids['rack']]['etc'], 2_000_000)

    def test_spec_changed_flag(self):
        self.add_tni()
        self.assertFalse(qs.round_summary(self.round)['spec_changed'])
        it = SpecItem.objects.get(id=self.ids['S2-DB-A'])
        it.data = {**it.data, 'mem_qty': 8}
        it.save()
        s = qs.round_summary(self.round)
        self.assertTrue(s['spec_changed'])
        self.assertEqual(row(s, self.ids['S2-DB-A'], 'memory')['amounts'][s['quotes'][0]['id']], 2_000_000)
        SpecItem.objects.filter(id=self.ids['kvm']).delete()
        s = qs.round_summary(self.round)
        r = next(r for r in s['rows'] if r['name'] == 'KVM')
        self.assertIsNone(r['spec_item'])
        self.assertIn('구매 사양 줄이 지워짐', r['check'][s['quotes'][0]['id']])

    def test_totals_warning(self):
        q = self.add_tni()
        Quote.objects.filter(id=q.id).update(total_supply=46_000_000)
        s = qs.round_summary(self.round)
        self.assertTrue(any('견적서 합계와 다름' in w for w in s['quotes'][0]['warnings']))

    def test_spec_check(self):
        q = self.add_tni()
        it = SpecItem.objects.get(id=self.ids['S2-DB-A'])
        it.data = {**it.data, 'mem': 'DDR5 32'}
        it.save()
        s = qs.round_summary(self.round)
        self.assertTrue(any(c.startswith('메모리: 요청') for c in row(s, self.ids['S2-DB-A'], 'memory')['check'][q.id]))

    def test_file_saved_by_year(self):
        q = self.add_tni()
        self.assertTrue(q.file.name.startswith(f'{q.uploaded_at.year}/'))
        self.assertTrue(q.file.path.startswith(TMP))


@override_settings(QUOTE_FILES_ROOT=TMP)
class QuoteToWorkbookTest(TestCase):
    def test_adopted_quote_reaches_engine_workbook(self):
        import openpyxl
        from .services import build_spec_excel
        case, ids = tni_case()
        rnd = qs.create_round(case)
        q = qs.add_quote(rnd, make_tni_wb(), 'tni.xlsx')
        path = f'{TMP}/engine.xlsx'
        build_spec_excel(case, path)
        self.assertIsNone(openpyxl.load_workbook(path)['구매 사양']['AU1'].value)   # 채택 전: 열 없음
        qs.adopt(q)
        build_spec_excel(case, path)
        ws = openpyxl.load_workbook(path)['구매 사양']
        self.assertEqual(ws['AU1'].value, 'Server 견적금액')
        self.assertIn(1_500_000, [ws.cell(r, 47).value for r in range(3, 12)])
