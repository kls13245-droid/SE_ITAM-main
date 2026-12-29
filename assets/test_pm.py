"""PM 현황: 구분·주기·달력 기간 완료 판정·유지보수 건 연결 (2026-12-29)"""
import datetime as dt
from unittest import mock

from django.test import SimpleTestCase

from incidents.models import Incident

from .models import FieldAsset, PMRecord
from .pm import period, pm_info
from .tests import BaseTest

D = dt.date


class PeriodTest(SimpleTestCase):
    def test_calendar_periods(self):
        for cycle, on, start, end in [
            ('MONTH', D(2028, 2, 10), D(2028, 2, 1), D(2028, 2, 29)),
            ('QUARTER', D(2026, 3, 31), D(2026, 1, 1), D(2026, 3, 31)),
            ('QUARTER', D(2026, 4, 1), D(2026, 4, 1), D(2026, 6, 30)),
            ('QUARTER', D(2026, 12, 29), D(2026, 10, 1), D(2026, 12, 31)),
            ('HALF', D(2026, 6, 30), D(2026, 1, 1), D(2026, 6, 30)),
            ('HALF', D(2026, 7, 1), D(2026, 7, 1), D(2026, 12, 31)),
            ('YEAR', D(2026, 5, 5), D(2026, 1, 1), D(2026, 12, 31)),
        ]:
            self.assertEqual(period(cycle, on)[:2], (start, end), (cycle, on))

    def test_state(self):
        st = lambda pm, plan, on, basis='CONTRACT': pm_info(basis, 'QUARTER', pm, plan, on)['state']
        self.assertEqual(st(D(2026, 12, 1), None, D(2026, 12, 31)), 'DONE')
        self.assertEqual(st(D(2026, 12, 1), None, D(2027, 1, 1)), 'TODO')       # 새 분기 첫날 저절로 미완료
        self.assertEqual(st(None, D(2026, 12, 28), D(2026, 12, 29)), 'LATE')
        self.assertEqual(st(None, D(2026, 12, 29), D(2026, 12, 29)), 'TODO')    # 예정일 당일은 지연 아님
        self.assertEqual(st(None, D(2026, 9, 20), D(2026, 12, 29)), 'TODO')     # 지난 분기 예정일은 따지지 않음
        self.assertEqual(st(D(2026, 12, 1), None, D(2026, 12, 29), ''), 'NONE')
        self.assertEqual(pm_info('SALES', 'QUARTER', D(2026, 12, 1), D(2027, 1, 5), D(2026, 12, 29))['plan'], D(2027, 1, 5))


@mock.patch('assets.pm.timezone.localdate', return_value=D(2026, 12, 29))
class PMStatusApiTest(BaseTest):
    def setUp(self):
        super().setUp()
        self.a = FieldAsset.objects.create(hostname='PM-1', status='가동')
        self.b = FieldAsset.objects.create(hostname='PM-2', status='가동', pm_date=D(2026, 11, 3), pm_status='완료')

    def target(self, **kw):
        return self.post('/api/field-assets/pm-target/', {'ids': [self.a.id, self.b.id], **kw})

    def state(self):
        return {i['hostname']: i['pm']['state'] for i in self.c.get('/api/field-assets/').json()['items']}

    def pm(self, asset, **kw):
        return self.post(f'/api/field-assets/{asset.id}/pm/', {'pm_date': '2026-12-29', 'pm_status': '완료', **kw})

    def test_target_then_done_then_removed(self, _):
        self.assertEqual(self.state(), {'PM-1': 'NONE', 'PM-2': 'NONE'})
        r = self.target(basis='CONTRACT', cycle='QUARTER', plan_date='2026-12-30')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.state(), {'PM-1': 'TODO', 'PM-2': 'DONE'})        # 이미 이번 분기에 한 장비는 완료
        self.a.refresh_from_db()
        self.assertFalse(self.a.locally_modified)                              # monday CSV 갱신을 막지 않음
        self.pm(self.a)
        self.assertEqual(self.state()['PM-1'], 'DONE')
        self.target(basis='')
        self.a.refresh_from_db()
        self.assertEqual((self.a.pm_cycle, self.a.pm_plan_date, self.a.pm_records.count()), ('', None, 1))

    def test_only_sent_values_change(self, _):
        self.target(basis='SALES', cycle='YEAR')
        self.assertEqual(self.target(cycle='MONTH').status_code, 200)
        self.a.refresh_from_db()
        self.assertEqual((self.a.pm_basis, self.a.pm_cycle), ('SALES', 'MONTH'))

    def test_bad_target_changes_nothing(self, _):
        for kw in ({}, {'basis': 'X', 'cycle': 'YEAR'}, {'basis': 'SALES'}, {'cycle': 'YEAR'}, {'basis': 'SALES', 'cycle': 'WEEK'},
                   {'basis': 'SALES', 'cycle': 'MONTH', 'plan_date': '2026-11-30'}):
            self.assertEqual(self.target(**kw).status_code, 400, kw)
        self.assertFalse(FieldAsset.objects.exclude(pm_basis='').exists())

    def test_deleting_wrong_record_restores_previous(self, _):
        self.target(basis='CONTRACT', cycle='MONTH')
        self.pm(self.b)
        self.assertEqual(self.state()['PM-2'], 'DONE')
        self.c.delete(f'/api/field-assets/pm/delete/{PMRecord.objects.get().id}/', HTTP_X_CSRFTOKEN=self.token)
        self.b.refresh_from_db()
        self.assertEqual((self.b.pm_date, self.b.pm_status), (D(2026, 11, 3), '완료'))
        self.assertEqual(self.state()['PM-2'], 'TODO')

    def test_needs_check_makes_followup(self, _):
        self.target(basis='CONTRACT', cycle='QUARTER')
        r = self.pm(self.a, pm_status='확인 필요', note='팬 소음')
        inc = Incident.objects.get(field_asset=self.a)
        self.assertEqual((inc.kind, inc.field_asset_id, inc.status), ('PM', self.a.id, 'IN_PROGRESS'))
        self.assertIn('팬 소음', inc.logs.first().text)
        self.assertEqual((r.json()['asset']['pm']['state'], r.json()['asset']['status']), ('DONE', '확인 필요'))
        self.pm(self.a, pm_status='확인 필요')                                     # 진행 중 건이 있으면 새로 만들지 않음
        self.assertEqual(Incident.objects.filter(field_asset=self.a).count(), 1)

    def test_fault_makes_one_incident(self, _):
        self.pm(self.a, pm_status='확인 필요', health={'disk': 'Fault'})
        self.assertEqual(Incident.objects.get(field_asset=self.a).parts, ['disk'])

    def test_bulk_needs_check(self, _):
        r = self.post('/api/field-assets/bulk/', {'ids': [self.a.id, self.b.id], 'pm': {'pm_date': '2026-12-29', 'pm_status': '확인 필요'}})
        self.assertEqual(len(r.json()['incident_sync']['created']), 2)
        self.assertEqual({i['status'] for i in r.json()['items']}, {'확인 필요'})
