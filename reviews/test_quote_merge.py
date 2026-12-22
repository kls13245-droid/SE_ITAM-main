"""견적 합치기 (2026-12-22 강재규): 쪼개진 견적을 합치면 한 건 견적과 같은 금액·채택, 풀면 원래대로"""
import shutil
import tempfile

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from assets.services import ValidationError
from . import quote_service as qs
from .models import Quote, QuoteGroup, QuoteLine
from .quote_testdata import make_tni_wb
from .test_quote_service import tni_case

TMP = tempfile.mkdtemp(prefix='quote-merge-')


@override_settings(QUOTE_FILES_ROOT=TMP)
class QuoteMergeTest(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.user = User.objects.create_user('m', password='x')
        self.case, self.ids = tni_case()
        self.round = qs.create_round(self.case, self.user)

    def add(self):
        return qs.add_quote(self.round, make_tni_wb(False), 'tni.xlsx', sheet='ATOMS', user=self.user)

    def split(self):
        """같은 견적서를 두 번 올리고 묶음을 반씩 지워 '쪼개진 견적' 두 건을 만듦 (+ 비교용 한 건)"""
        full = self.add()
        a, b = self.add(), self.add()
        gids = list(a.groups.order_by('order').values_list('order', flat=True))
        half = set(gids[:len(gids) // 2])
        # 묶음 없는 줄(머리 밖)은 a에만 남김
        a.groups.exclude(order__in=half).delete()
        b.groups.filter(order__in=half).delete()
        b.lines.filter(group__isnull=True).delete()
        # 견적서 합계도 반씩 (읽은 합계 = 남은 줄)
        for q in (a, b):
            read = round(sum(qs._line_total(ln) for ln in q.lines.all() if qs._priced(ln)), 2)
            Quote.objects.filter(id=q.id).update(read_total=read, total_supply=read)
        Quote.objects.filter(id=full.id).update(
            read_total=round(sum(qs._line_total(ln) for ln in full.lines.all() if qs._priced(ln)), 2))
        full.refresh_from_db(), a.refresh_from_db(), b.refresh_from_db()
        Quote.objects.filter(id=full.id).update(total_supply=full.read_total)
        return full, a, b

    def amounts(self, s, qid):
        return {(r['spec_item'], r['category']): r['amounts'][qid] for r in s['rows']}

    def test_split_only_one_adopted_before(self):
        """원인 재현: 쪼개진 견적은 하나만 채택돼 PPT 비용 표에 한쪽만 들어감"""
        full, a, b = self.split()
        qs.adopt(full)
        want = qs.cost_prices(self.case)
        full.delete()
        qs.adopt(a)
        qs.adopt(b)
        a.refresh_from_db()
        self.assertFalse(a.adopted)                       # 채택은 회차당 하나
        got = qs.cost_prices(self.case)
        self.assertTrue(got)
        self.assertNotEqual(got, want)                    # 한쪽 금액만 들어감
        self.assertLess(len(got), len(want))

    def test_merge_equals_full_quote(self):
        full, a, b = self.split()
        qs.merge_quotes(a, [b.id])
        s = qs.round_summary(self.round)
        ids = [q['id'] for q in s['quotes']]
        self.assertEqual(sorted(ids), sorted([full.id, a.id]))   # b는 화면에서 빠짐
        self.assertEqual(self.amounts(s, a.id), self.amounts(s, full.id))
        qa = next(q for q in s['quotes'] if q['id'] == a.id)
        qf = next(q for q in s['quotes'] if q['id'] == full.id)
        self.assertEqual(qa['total'], qf['total'])
        self.assertAlmostEqual(qa['stated_total'], qf['stated_total'], places=1)
        self.assertEqual([p['id'] for p in qa['parts']], [a.id, b.id])
        self.assertFalse([w for w in qa['warnings'] if '견적서 합계와 다름' in w])
        self.assertEqual(s['round']['quote_count'], 2)
        # 채택하면 PPT 비용 표가 한 건 견적과 같음
        qs.adopt(full)
        want = qs.cost_prices(self.case)
        qs.adopt(a)
        self.assertEqual(qs.cost_prices(self.case), want)

    def test_unmerge_restores(self):
        full, a, b = self.split()
        before_a = set(a.lines.values_list('id', flat=True))
        before_b = set(b.lines.values_list('id', flat=True))
        gb = set(b.groups.values_list('id', flat=True))
        s0 = qs.round_summary(self.round)
        qs.merge_quotes(a, [b.id])
        self.assertEqual(set(a.lines.values_list('id', flat=True)), before_a | before_b)
        self.assertTrue(all(g.src_quote_id == b.id for g in QuoteGroup.objects.filter(id__in=gb)))
        qs.unmerge_quote(b)
        a.refresh_from_db(), b.refresh_from_db()
        self.assertIsNone(b.merged_into_id)
        self.assertEqual(set(a.lines.values_list('id', flat=True)), before_a)
        self.assertEqual(set(b.lines.values_list('id', flat=True)), before_b)
        self.assertFalse(QuoteLine.objects.filter(src_quote__isnull=False).exists())
        s1 = qs.round_summary(self.round)
        self.assertEqual([q['total'] for q in s1['quotes']], [q['total'] for q in s0['quotes']])

    def test_adopt_carries_and_rules(self):
        full, a, b = self.split()
        qs.adopt(b)
        qs.merge_quotes(a, [b.id])
        a.refresh_from_db(), b.refresh_from_db()
        self.assertTrue(a.adopted)
        self.assertFalse(b.adopted)
        self.assertEqual(qs.adopted_quote(self.case).id, a.id)
        with self.assertRaises(ValidationError):
            qs.adopt(b)                       # 합쳐진 견적은 채택 못 함
        with self.assertRaises(ValidationError):
            qs.merge_quotes(b, [full.id])     # 합쳐진 견적을 대표로 못 씀
        with self.assertRaises(ValidationError):
            qs.merge_quotes(full, [b.id])     # 이미 합쳐진 견적
        with self.assertRaises(ValidationError):
            qs.merge_quotes(a, [])
        with self.assertRaises(ValidationError):
            qs.unmerge_quote(a)

    def test_chain_merge(self):
        """a ← b 합친 뒤 a를 full에 합치면 b도 full 아래로, 풀면 각자 원래 견적으로"""
        full, a, b = self.split()
        n_full = full.lines.count()
        qs.merge_quotes(a, [b.id])
        qs.merge_quotes(full, [a.id])
        b.refresh_from_db()
        self.assertEqual(b.merged_into_id, full.id)
        self.assertEqual([p.id for p in qs.quote_parts(full)], [full.id, a.id, b.id])
        qs.unmerge_quote(b)
        qs.unmerge_quote(a)
        self.assertEqual(full.lines.count(), n_full)
        self.assertFalse(QuoteLine.objects.filter(src_quote__isnull=False).exists())

    def test_other_round_refused(self):
        full, a, b = self.split()
        r2 = qs.create_round(self.case, self.user)
        c = qs.add_quote(r2, make_tni_wb(False), 'tni.xlsx', sheet='ATOMS', user=self.user)
        with self.assertRaises(ValidationError):
            qs.merge_quotes(a, [c.id])

    def test_api(self):
        full, a, b = self.split()
        self.client.login(username='m', password='x')
        r = self.client.post(f'/api/reviews/quotes/{a.id}/merge/', {'quotes': [b.id]}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()['quotes']), 2)
        r = self.client.delete(f'/api/reviews/quotes/{b.id}/')
        self.assertEqual(r.status_code, 400)                  # 합쳐진 견적은 바로 못 지움
        r = self.client.get(f'/api/reviews/quotes/{a.id}/lines/')
        self.assertTrue(any(ln['src_quote'] == b.id for ln in r.json()['lines']))
        r = self.client.get(f'/api/reviews/quotes/{b.id}/file/')
        self.assertEqual(r.status_code, 200)                  # 원본 파일은 그대로
        r = self.client.get(f'/api/reviews/quote-rounds/{self.round.id}/export/')
        self.assertEqual(r.status_code, 200)
        r = self.client.post(f'/api/reviews/quotes/{b.id}/unmerge/', {}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(r.json()['quotes']), 3)
        qs.merge_quotes(a, [b.id])
        r = self.client.delete(f'/api/reviews/quotes/{a.id}/')  # 대표를 지우면 합친 견적도 같이
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Quote.objects.filter(id__in=[a.id, b.id]).exists())
