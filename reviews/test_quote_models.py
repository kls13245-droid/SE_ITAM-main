from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import Quote, QuoteRound, ReviewCase


class QuoteModelTest(TestCase):
    def setUp(self):
        self.case = ReviewCase.objects.create(title='견적 테스트')
        self.round = QuoteRound.objects.create(case=self.case, no=1)

    def test_adopt_is_unique_per_round(self):
        a = Quote.objects.create(round=self.round, vendor='투비던')
        b = Quote.objects.create(round=self.round, vendor='티앤아이')
        a.adopted = True
        a.save()
        b.adopted = True
        b.save()
        self.assertEqual(list(Quote.objects.filter(adopted=True).values_list('id', flat=True)), [b.id])

    def test_round_no_unique(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            QuoteRound.objects.create(case=self.case, no=1)
