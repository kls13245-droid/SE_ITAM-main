"""메모리 규격 (2026-12-22): 읽기 · 견적 예정 값 · 납품 비교 · 사내 입고 확정"""
import datetime
import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from assets.services import ValidationError
from intake.models import IntakeMemory, IntakePart, IntakeRack, IntakeServer
from receiving import services as rs
from receiving.models import Project
from reviews import quote_service as qs
from reviews.quote_testdata import make_tni_wb
from reviews.test_quote_service import tni_case

from . import mem_spec as ms

TMP = tempfile.mkdtemp(prefix='mem-test-')


def t(s):
    p = ms.parse(s)
    return tuple(p[k] for k in ms.KEYS)


class ParseTest(SimpleTestCase):
    def test_formats(self):
        for text, want in [
            ('16GB RDIMM 6400Mt/s, Single Rank', ('DDR5', 16, 6400, 1, None, 'RDIMM')),
            ('32GB RDIMM, 6400MT/s, Dual Rank\xa0 (Samsung)', ('DDR5', 32, 6400, 2, None, 'RDIMM')),
            ('32GB RDIMM, 5600MT/s', ('DDR5', 32, 5600, None, None, 'RDIMM')),
            ('Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE', ('DDR5', 64, 6400, 2, 4, 'RDIMM')),
            ('Samsung 32GB 2Rx8 PCS-6400B-R Kit HPE', ('DDR5', 32, 6400, 2, 8, 'RDIMM')),
            ('HPE 32GB (1x32GB) Dual Rank x8 DDR5-4800 CAS-40-39-39 Unbuffered Standard FIO Memory Kit',
             ('DDR5', 32, 4800, 2, 8, 'UDIMM')),
            ('HPE 32GB (1x32GB) Dual Rank x4 DDR4-3200 CAS-22-22-22 Registered Smart Memory Kit',
             ('DDR4', 32, 3200, 2, 4, 'RDIMM')),
            ('32GB 2Rx4 PC4-25600 RDIMM', ('DDR4', 32, 3200, 2, 4, 'RDIMM')),
            ('DDR5 32', ('DDR5', 32, None, None, None, None)), ('DDR5_32GB', ('DDR5', 32, None, None, None, None)),
            ('', (None,) * 6),
        ]:
            self.assertEqual(t(text), want, text)

    def test_compare(self):
        r = lambda s, q=4: [{**ms.parse(s), 'qty': q}]
        a = r('32GB RDIMM 6400MT/s Dual Rank')
        self.assertEqual(ms.compare(a, r('32GB 2Rx8 PC5-6400B-R')), 'same')       # 견적에 없는 칩 폭은 묻지 않음
        self.assertEqual(ms.compare(a, r('32GB RDIMM 5600MT/s Dual Rank')), 'changed')
        self.assertEqual(ms.compare(a, r('32GB RDIMM 6400MT/s Single Rank')), 'changed')
        self.assertEqual(ms.compare(a, r('32GB RDIMM 6400MT/s')), 'unsure')       # 랭크 안 적힘
        self.assertEqual(ms.compare(a, r('32GB RDIMM 6400MT/s Dual Rank', 2)), 'changed')
        self.assertEqual(ms.compare(a, []), 'unsure')

    def test_clean(self):
        self.assertEqual(ms.clean({'gen': 'ddr5', 'gb': '32', 'mts': 6400, 'rank': '2'})['gen'], 'DDR5')
        for bad in ({'gb': 'x'}, {'rank': 9}, {'gen': 'DDR9'}, {'mts': 5}):
            with self.assertRaises(ValidationError):
                ms.clean(bad)


@override_settings(QUOTE_FILES_ROOT=TMP, INTAKE_FILES_ROOT=TMP)
class FlowTest(TestCase):
    """견적(예정) → 납품 비교 → 입고 확정"""
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_superuser('m', password='x')
        self.c = Client()
        self.c.force_login(self.user)
        self.case, self.ids = tni_case()
        self.sid = self.ids['S2-DB-A']

    def quote(self, samsung=False, adopt=True):
        q = qs.add_quote(qs.create_round(self.case, self.user), make_tni_wb(samsung), 'tni.xlsx',
                         sheet='ATOMS+Samsung Parts' if samsung else 'ATOMS', user=self.user)
        if adopt:
            qs.adopt(q)
        return q

    def check(self, mem, qty=4, specs='16GB × 4'):
        p = Project.objects.create(project_code='P-MEM', name='x', case=self.case)
        self.case.spec_items.exclude(id=self.sid).delete()
        po = rs.make_po(p)
        doc = rs.add_doc(p, 'DELIVERY', [{'block': 'server', 'name': 'S2-DB-A', 'model': 'R470', 'qty': 1, 'serial_number': 'SN1',
                                          'specs': {'메모리': specs}, 'parts': [{'name': mem, 'qty': qty}]}])
        rnd = rs.compare(p, po, doc)
        return rnd, {ln.field: ln for ln in rnd.lines.filter(level='ITEM')}

    def test_quote_memory(self):
        q = self.quote(adopt=False)
        self.assertEqual(qs.quote_memory(self.sid), [])            # 채택해야 예정 값
        qs.adopt(q)
        self.assertEqual(ms.rows_label(qs.quote_memory(self.sid)), 'DDR5 16GB 6400 1R RDIMM × 4')
        self.assertEqual(ms.rows_label(qs.quote_memory(self.ids['S2-LDR-01'])), 'DDR5 32GB 6400 2R RDIMM × 1')

    def test_quote_memory_swapped_parts(self):
        self.quote(samsung=True)
        self.assertEqual(ms.rows_label(qs.quote_memory(self.sid)), 'DDR5 16GB 6400 1R RDIMM × 4')
        self.assertEqual(ms.rows_label(qs.quote_memory(self.ids['S2-LDR-01'])), 'DDR5 32GB 6400 2R RDIMM × 1')

    def test_edit_line_api(self):
        q = self.quote()
        ln = q.lines.filter(category='memory', head=False).first()
        url = f'/api/reviews/quote-lines/{ln.id}/'
        put = lambda d: self.c.put(url, d, content_type='application/json')
        r = put({'mem': {'gen': 'DDR5', 'gb': 16, 'mts': 5600, 'rank': 1, 'width': 8, 'type': 'RDIMM'}}).json()['line']
        self.assertTrue(r['mem_edited'])
        self.assertIn('5600 1Rx8', ms.rows_label(qs.quote_memory(self.sid)))
        self.assertFalse(put({'mem': {}}).json()['line']['mem_edited'])     # 자동값으로 되돌림
        self.assertEqual(put({'mem': {'rank': 77}}).status_code, 400)
        cpu = q.lines.filter(category='cpu').first()
        self.assertEqual(self.c.put(f'/api/reviews/quote-lines/{cpu.id}/', {'mem': {'gb': 1}},
                                    content_type='application/json').status_code, 400)

    def test_same(self):
        self.quote()
        _, f = self.check('16GB RDIMM 6400MT/s, Single Rank')
        self.assertEqual((f['메모리'].result, f[rs.MEM_DETAIL].result), ('same', 'same'))

    def test_speed_differs_needs_reason_then_confirm(self):
        self.quote()
        rnd, f = self.check('16GB RDIMM 5600MT/s, Single Rank')
        self.assertEqual((f['메모리'].result, f[rs.MEM_DETAIL].result), ('same', 'changed'))
        for ln in rs.missing_reasons(rnd):
            if ln.field != rs.MEM_DETAIL:
                rs.set_reason(ln, '확인', self.user)
        with self.assertRaises(ValidationError):
            rs.confirm(rnd, self.user)
        rs.set_reason(f[rs.MEM_DETAIL], '6400 단종, 5600 대체', self.user)
        rnd = type(rnd).objects.get(id=rnd.id)
        self.assertEqual(len(rs.confirm(rnd, self.user)), 1)       # 사유가 있으면 확정됨

    def test_ddr_generation_differs(self):
        _, f = self.check('16GB 2Rx8 PC4-3200AA-R')                  # 견적 없음: 속도·랭크 줄은 안 생김
        self.assertEqual(f['메모리'].result, 'changed')
        self.assertNotIn(rs.MEM_DETAIL, f)

    def test_rank_not_written_is_unsure(self):
        self.quote()
        _, f = self.check('16GB RDIMM, 6400MT/s')
        self.assertEqual(f[rs.MEM_DETAIL].result, 'unsure')

    def intake(self, mem='16GB RDIMM, 6400MT/s'):
        self.quote()
        rnd, _ = self.check(mem)
        for ln in rs.missing_reasons(rnd):
            rs.set_reason(ln, '확인', self.user)
        rack = IntakeRack.objects.create(name='IN-1', pjt_code='P-MEM')
        rs.confirm(type(rnd).objects.get(id=rnd.id), self.user)
        return rack, rack.servers.get()

    def api(self, s, rows, code=200):
        r = self.c.put(f'/api/intake/servers/{s.id}/memory/', {'rows': rows}, content_type='application/json')
        self.assertEqual(r.status_code, code, r.content.decode())
        return r.json()['rack']['servers'][0]['memory'] if code == 200 else r.json()

    def test_intake_prefill_and_confirm(self):
        rack, s = self.intake()
        m = self.c.get(f'/api/intake/racks/{rack.id}/').json()['rack']['servers'][0]['memory']
        self.assertEqual((m['confirmed'], m['required'], m['source']), (False, True, '납품확인서 + 채택 견적'))
        self.assertEqual(m['label'], 'DDR5 16GB 6400 1R RDIMM × 4')   # 랭크는 견적에서 채움
        self.assertEqual(IntakeMemory.objects.count(), 0)             # 확정 전에는 저장하지 않음
        self.api(s, [{**m['rows'][0], 'rank': None}], 400)
        done = self.api(s, m['rows'])
        self.assertEqual((done['confirmed'], done['by']), (True, 'm'))
        IntakePart.objects.filter(server=s).delete()                  # Parts 를 다시 올려도 그대로
        self.assertEqual(s.memories.count(), 1)
        self.api(s, [{**m['rows'][0], 'mts': 5600}])                  # 교체 → 이전 값은 이력에
        self.assertTrue(IntakeMemory.history.filter(mts=6400, history_type='-').exists())
        self.assertFalse(self.api(s, [])['confirmed'])

    def test_delivery_value_wins_over_quote(self):
        rack, s = self.intake('16GB RDIMM 5600MT/s, Single Rank')
        m = self.c.get(f'/api/intake/racks/{rack.id}/').json()['rack']['servers'][0]['memory']
        self.assertEqual(m['label'], 'DDR5 16GB 5600 1R RDIMM × 4')

    def test_old_server_not_required(self):
        rack = IntakeRack.objects.create(name='OLD')
        s = IntakeServer.objects.create(rack=rack, start_u=1, hostname='old')
        old = timezone.make_aware(datetime.datetime(2026, 12, 1))
        IntakeServer.objects.filter(id=s.id).update(created_at=old)
        m = self.c.get(f'/api/intake/racks/{rack.id}/').json()['rack']['servers'][0]['memory']
        self.assertEqual((m['required'], m['rows']), (False, []))

    def test_transfer_copies_ram(self):
        from assets.models import Building, Campus, ServerAsset
        rack, s = self.intake()
        IntakeServer.objects.filter(id=s.id).update(hostname='DB-A')
        self.api(s, [{'gen': 'DDR5', 'gb': 16, 'mts': 6400, 'rank': 1, 'type': 'RDIMM', 'qty': 4}])
        b = Building.objects.create(campus=Campus.objects.create(name='평택', region='국내'), name='P3')
        from intake.flow import transfer
        res = transfer(rack, {'server_ids': [s.id], 'building_id': b.id, 'target': {'mode': 'new', 'name': 'R1'}}, self.user)
        self.assertTrue(res['done'], res)
        self.assertEqual(ServerAsset.objects.get().specs['ram'], 'DDR5 16GB 6400 1R RDIMM × 4')
