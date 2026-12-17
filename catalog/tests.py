"""CPU 성능 점수 (SPEC CPU) 테스트 (2026-12-15)"""
import gzip
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase

from . import spec_score
from .models import SpecResult, SpecSnapshot

# spec.org 'Dump All Records As CSV'와 같은 머리글 (칸 이름 뒤 공백·탭, Disclosure는 HTML 링크)
HEAD = ('Benchmark,"Hardware Vendor\t",System,"Peak Result","Base Result","Energy Peak Result","Energy Base Result",'
        '"# Cores","# Chips ","# Enabled Threads Per Core","Processor ","Processor MHz",Published,Disclosure\n')


def row(bench, proc, chips, base, cores=8, peak=0):
    return (f'{bench},"Dell Inc.","PowerEdge R760 ({proc})",{peak},{base},0,0,{cores * chips},{chips},2,"{proc}",2600,'
            f'Jan-2025,"<A HREF=""/cpu2017/results/res2025q1/cpu2017-20250101-00001.html"">HTML</A>"\n')


def write_csv(rows, name='cpu2017-results-20250119-234100.csv'):
    d = Path(tempfile.mkdtemp())
    p = d / name
    p.write_text(HEAD + ''.join(rows), encoding='utf-8')
    return p


SAMPLE = [
    # 4509Y 2칩: int rate 2건(170, 174 → 172), fp rate 1건 258, int speed 13.5, fp speed 160 → (172+258+13.5+160)/4 = 150.875
    row('CINT2017rate', 'Intel Xeon Silver 4509Y', 2, 170), row('CINT2017rate', 'Intel Xeon Silver 4509Y', 2, 174),
    row('CFP2017rate', 'Intel Xeon Silver 4509Y', 2, 258), row('CINT2017', 'Intel Xeon Silver 4509Y', 2, 13.5),
    row('CFP2017', 'Intel Xeon Silver 4509Y', 2, 160),
    row('CFP2017', 'Intel Xeon Silver 4509Y', 2, 0),          # Base 0 (무효 결과) → 뺌
    # 1칩은 따로: (86 + 134 + 13.5 + 104) / 4 = 84.375
    row('CINT2017rate', 'Intel Xeon Silver 4509Y', 1, 86), row('CFP2017rate', 'Intel Xeon Silver 4509Y', 1, 134),
    row('CINT2017', 'Intel Xeon Silver 4509Y', 1, 13.5), row('CFP2017', 'Intel Xeon Silver 4509Y', 1, 104),
    # '+'가 붙은 이름, 대소문자만 다른 이름
    row('CINT2017rate', 'Intel Xeon Gold 5515+', 2, 200), row('CINT2017rate', 'Intel Xeon gold 5515+', 2, 100),
    # 세대(v2·v4)는 다른 CPU
    row('CINT2017rate', 'Intel Xeon E5-2620 v4', 2, 60), row('CINT2017rate', 'Intel Xeon E5-2620', 2, 30),
    # 같은 번호의 다른 회사 CPU
    row('CINT2017rate', 'Intel Xeon Platinum 8180', 2, 250), row('CINT2017rate', 'Ampere eMAG 8180', 1, 90),
]


class ModelNoTest(TestCase):
    def test_model_no(self):
        cases = {
            'Intel Xeon Silver 4509Y': '4509Y', 'Xeon-Silver 4309Y': '4309Y', 'Xeon_Gold_5515  (8Core 3.2Ghz)': '5515',
            'Intel Xeon Gold 5515+': '5515+', 'Xeon E-2436': 'E-2436', 'Intel Xeon E5-2620 v4': 'E5-2620 V4',
            'AMD EPYC 72F3': '72F3', 'Intel Pentium Gold G5400': 'G5400', 'Intel Xeon 6503P-B': '6503P-B',
            'Intel Xeon 6 Performance 6511P 2.3G, 16C/32T, 72M Cache, Turbo, (150W) DDR5-6400': '6511P', 'POWER9': '',
            'Xeon-E-2436': 'E-2436', 'Xeon-Silver-4309Y': '4309Y', 'Xeon-Gold 6248R': '6248R',   # 계열 뒤 하이픈 (2026-12-17)
            'Xeon_E_2436': 'E-2436', 'Xeon-E_2436': 'E-2436', 'Intel_Xeon_E5_2620_v4': 'E5-2620 V4', 'Xeon_Silver_4309Y': '4309Y',
            'Xeon_Gold_6248R_2.4GHz': '6248R', 'AMD_EPYC_9334': '9334', 'Xeon_E-2224': 'E-2224',   # 옛 엑셀 '_' (2026-12-17)
        }
        for name, want in cases.items():
            self.assertEqual(spec_score.model_no(name), want, name)


class SpecScoreTest(TestCase):
    def setUp(self):
        spec_score.import_file(write_csv(SAMPLE))
        self.t = spec_score.table()

    def test_import(self):
        snap = SpecSnapshot.objects.get()
        self.assertEqual((snap.suite, snap.row_count, snap.is_active, str(snap.downloaded_on)),
                         ('cpu2017', len(SAMPLE), True, '2025-01-19'))
        r = SpecResult.objects.filter(processor='Intel Xeon Silver 4509Y', chips=2, benchmark='CFP2017rate').get()
        self.assertEqual((r.base, r.cores, r.vendor), (258, 16, 'Dell Inc.'))
        self.assertEqual(r.disclosure, '/cpu2017/results/res2025q1/cpu2017-20250101-00001.html')

    def test_formula_by_chips(self):
        """4종 Base 평균을 다시 평균 (파일 전체 평균이 아님), 칩 수는 따로, Base 0은 뺌"""
        r = self.t.score('Xeon 4509Y', 2)
        self.assertEqual(r['score'], 150.9)
        self.assertEqual([p[0] for p in r['parts']], ['CINT2017rate', 'CFP2017rate', 'CINT2017', 'CFP2017'])
        self.assertEqual(r['count'], 5)
        self.assertEqual(self.t.score('Xeon 4509Y', 1)['score'], 84.4)
        self.assertIn('2칩만', self.t.score('Xeon Platinum 8180', 4)['reason'])

    def test_name_matching(self):
        self.assertEqual(self.t.score('Xeon Gold 5515', 2)['processor'], 'Intel Xeon Gold 5515+')
        self.assertEqual(self.t.score('Xeon Gold 5515', 2)['score'], 150.0)   # 대소문자만 다른 이름은 합침
        self.assertTrue(self.t.score('Xeon Gold 5515', 2)['partial'])        # 4종 중 int rate만
        self.assertEqual(self.t.score('Xeon E5-2620 v4', 2)['score'], 60)
        self.assertEqual(self.t.score('Intel Xeon E5-2620', 2)['score'], 30)
        self.assertEqual(self.t.score('Xeon Platinum 8180', 2)['score'], 250)   # Xeon 글자로 Ampere와 구분
        self.assertIsNone(self.t.score('Xeon Gold 9999', 2)['score'])
        self.assertEqual(self.t.chips_scores('Xeon Silver 4509Y'), {1: 84.4, 2: 150.9})

    def test_note(self):
        txt = spec_score.note(self.t.score('Xeon 4509Y', 2))
        self.assertIn('Intel Xeon Silver 4509Y × 2칩 = 150.9', txt)
        self.assertIn('int rate 172(2건)', txt)
        self.assertIn('2025-01-19 파일', txt)
        self.assertIn('직접 입력', spec_score.note(self.t.score('Xeon Gold 9999', 2)))

    def test_newer_file_becomes_active(self):
        spec_score.import_file(write_csv([row('CINT2017rate', 'Intel Xeon Silver 4509Y', 2, 999)],
                                         'cpu2017-results-20261214-215313.csv'))
        self.assertEqual(SpecSnapshot.objects.filter(is_active=True).get().file_name, 'cpu2017-results-20261214-215313.csv')
        self.assertEqual(spec_score.table().score('Xeon 4509Y', 2)['score'], 999)
        # 같은 파일을 다시 넣으면 바꿔 넣음 (중복 없음)
        spec_score.import_file(write_csv(SAMPLE))
        self.assertEqual(SpecSnapshot.objects.count(), 2)
        self.assertEqual(SpecResult.objects.count(), len(SAMPLE) + 1)

    def test_gzip_and_bad_file(self):
        p = write_csv(SAMPLE)
        gz = p.with_name('cpu2017-results-20250120.csv.gz')
        gz.write_bytes(gzip.compress(p.read_bytes()))
        self.assertEqual(spec_score.import_file(gz).file_name, 'cpu2017-results-20250120.csv')
        bad = p.with_name('x.csv')
        bad.write_text('a,b\n1,2\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            spec_score.import_file(bad)


class BundledSpecFileTest(TestCase):
    """저장소 보관본(2026-12-14 CPU2017 최종본)으로 고객사 값 확인"""

    @classmethod
    def setUpTestData(cls):
        call_command('load_spec_results', stdout=open('/dev/null', 'w'))

    def test_customer_values(self):
        t = spec_score.table()
        self.assertEqual(t.snap.file_name, 'cpu2017-results-20261214.csv')
        # 고객사 값 (2024-12 무렵 파일): 4509Y×1 84.4 · 3408U 47.7 · 4514Y×2 224.3 · 4509Y×2 151.4 · E-2436 61.9
        want = {('Xeon Silver 4509Y', 1): 84.4, ('Xeon Bronze 3408U', 1): 47.7, ('Xeon Silver 4514Y', 2): 224.2,
                ('Xeon 4509Y', 2): 151.3, ('Xeon E-2436', 1): 61.8, ('Xeon-Silver 4114', 2): 68.3}
        for (name, chips), v in want.items():
            self.assertEqual(t.score(name, chips)['score'], v, name)
        self.assertTrue(SpecSnapshot.objects.filter(suite='cpu2026', is_active=True).exists())
