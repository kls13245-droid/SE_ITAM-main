import json
from datetime import date

from django.contrib.auth.models import User
from django.test import Client, TestCase

from . import report
from .models import Incident, IncidentLog, ReportBaseline


class IncidentApiTest(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        User.objects.create_user('se', password='pw')
        User.objects.create_user('boss', password='bosspw', is_staff=True)
        self.c = Client(enforce_csrf_checks=True)
        self.token = self.c.get('/api/csrf/').json()['csrf_token']
        r = self.c.post('/api/login/', json.dumps({'username': 'se', 'password': 'pw'}),
                        content_type='application/json', HTTP_X_CSRFTOKEN=self.token)
        self.token = r.json()['csrf_token']
        # 마이그레이션이 넣은 2026년 기존 건은 빼고 빈 상태에서 시험한다
        Incident.objects.all().delete()
        ReportBaseline.objects.all().delete()

    def j(self, method, url, data=None):
        return getattr(self.c, method)(url, json.dumps(data or {}), content_type='application/json',
                                       HTTP_X_CSRFTOKEN=self.token)

    def make(self, **kw):
        data = {'pjt_code': 'H26-DEMO01-ADC60-51', 'kind': 'FAULT', 'title': '스위치 포트 불량', 'occurred_on': '2026-11-13', 'first_log': '현장 확인'}
        data.update(kw)
        r = self.j('post', '/api/incidents/', data)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    # --- 입력 ---------------------------------------------------------------
    def test_login_required(self):
        self.assertEqual(Client().get('/api/incidents/').status_code, 401)

    def test_create_and_logs(self):
        inc = self.make()
        self.assertEqual(inc['status'], 'IN_PROGRESS')
        self.assertEqual(len(inc['logs']), 1)
        r = self.j('post', f"/api/incidents/{inc['id']}/logs/", {'text': '포트 교체', 'date': '2026-11-15', 'level': 2})
        logs = r.json()['logs']
        self.assertEqual([l['level'] for l in logs], [1, 2])
        r = self.j('post', f"/api/incidents/{inc['id']}/logs/reorder/", {'ids': [logs[1]['id'], logs[0]['id']]})
        self.assertEqual([l['text'] for l in r.json()['logs']], ['포트 교체', '현장 확인'])
        self.assertEqual(self.j('post', f"/api/incidents/{inc['id']}/logs/", {'text': 'x', 'level': 5}).status_code, 400)

    def test_done_sets_done_on_and_reopen_clears(self):
        inc = self.make()
        r = self.j('put', f"/api/incidents/{inc['id']}/", {'status': '완료'})
        self.assertEqual(r.json()['status'], 'DONE')
        self.assertTrue(r.json()['done_on'])
        r = self.j('put', f"/api/incidents/{inc['id']}/", {'status': 'IN_PROGRESS'})
        self.assertIsNone(r.json()['done_on'])

    def test_validation(self):
        self.assertEqual(self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'title': ''}).status_code, 400)
        self.assertEqual(self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'title': 'a', 'kind': 'X'}).status_code, 400)
        r = self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'title': 'a', 'status': 'DONE', 'occurred_on': '2026-11-10',
                                                'done_on': '2026-11-01'})
        self.assertEqual(r.status_code, 400)

    def test_delete_needs_admin(self):
        inc = self.make()
        self.assertEqual(self.j('delete', f"/api/incidents/{inc['id']}/").status_code, 403)
        r = self.j('delete', f"/api/incidents/{inc['id']}/", {'admin_username': 'boss', 'admin_password': 'bosspw'})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Incident.objects.exists())

    def test_counts_with_baseline(self):
        self.make()
        self.make(title='b', status='WAIT')
        self.make(title='c', status='DONE', done_on='2026-11-14')
        self.j('put', '/api/incidents/baseline/', {'year': 2026, 'values': {'FAULT': 26}})
        row = next(r for r in report.counts(2026) if r['kind'] == 'FAULT')
        self.assertEqual((row['total'], row['in_progress'], row['done'], row['waiting']), (29, 1, 27, 1))

    # --- 보고 글 -------------------------------------------------------------
    def test_report_selection_and_format(self):
        a = self.make(title='진행 건')
        self.make(title='오래전 완료', status='DONE', occurred_on='2026-10-01', done_on='2026-10-02')
        self.make(title='최근 완료', status='DONE', occurred_on='2026-11-10', done_on='2026-11-14')
        self.make(title='숨김', hide_in_report=True)
        IncidentLog.objects.create(incident_id=a['id'], date=date(2026, 10, 1), text='예전 기록', order=5)
        titles = [i.title for i in report.report_incidents(date(2026, 11, 17))]
        self.assertEqual(sorted(titles), sorted(['최근 완료', '진행 건']))
        lines = report.incident_lines(Incident.objects.get(id=a['id']), date(2026, 11, 17))
        self.assertEqual(report.line_plain(lines[0]), '[장애]  진행 건 | 진행 중')
        self.assertEqual(lines[0]['ops'][2]['attrs']['color'], report.STATUS_COLOR)
        self.assertIn('background', lines[1]['ops'][0]['attrs'])      # 11/13: 최근 7일
        self.assertNotIn('background', lines[2]['ops'][0]['attrs'])   # 10/01: 옛 기록
        self.assertEqual(lines[1]['indent'], 1)

    def test_report_text(self):
        self.make()
        r = self.j('post', '/api/incidents/report/text/', {'date': '2026-11-17'})
        self.assertEqual(r.json()['week'], 'WW47')
        self.assertIn('[장애]  스위치 포트 불량 | 진행 중', r.json()['text'])

    def test_baseline_api(self):
        r = self.j('put', '/api/incidents/baseline/', {'year': 2026, 'values': {'PM': 4}})
        row = next(x for x in r.json()['counts'] if x['kind'] == 'PM')
        self.assertEqual((row['total'], row['done']), (4, 4))
        self.assertEqual(self.j('put', '/api/incidents/baseline/', {'year': 2026, 'values': {'PM': -1}}).status_code, 400)

    def test_edit_count_table(self):
        self.make()                                   # 장애 진행 중 1
        self.make(title='b', status='WAIT')           # 장애 대기 1
        r = self.j('put', '/api/incidents/baseline/', {'year': 2026, 'values': {
            'FAULT': {'in_progress': 0, 'done': 28, 'waiting': 6}}})
        self.assertEqual(r.status_code, 200, r.content)
        row = next(x for x in r.json()['counts'] if x['kind'] == 'FAULT')
        self.assertEqual((row['total'], row['in_progress'], row['done'], row['waiting']), (34, 0, 28, 6))
        self.assertEqual(row['adjust'], {'in_progress': -1, 'done': 28, 'waiting': 5})
        # 그 뒤 건이 늘면 표도 따라 움직인다
        self.make(title='c', status='HOLD')
        row = next(x for x in report.counts(2026) if x['kind'] == 'FAULT')
        self.assertEqual((row['total'], row['waiting']), (35, 7))
        bad = self.j('put', '/api/incidents/baseline/', {'year': 2026, 'values': {'FAULT': {'in_progress': -1}}})
        self.assertEqual(bad.status_code, 400)


class HwLinkTest(TestCase):
    """장애·유지보수 ↔ H/W 현황 연동 (2026-12-17 강민수)"""
    def setUp(self):
        from django.core.cache import cache
        from assets.models import FieldAsset
        cache.clear()
        User.objects.create_user('se', password='pw')
        self.c = Client(enforce_csrf_checks=True)
        self.token = self.c.get('/api/csrf/').json()['csrf_token']
        r = self.c.post('/api/login/', json.dumps({'username': 'se', 'password': 'pw'}),
                        content_type='application/json', HTTP_X_CSRFTOKEN=self.token)
        self.token = r.json()['csrf_token']
        Incident.objects.all().delete()
        ok = {p: '정상' for p in FieldAsset.HEALTH_PARTS}
        self.a = FieldAsset.objects.create(hostname='P1-DB01', status='가동', health=dict(ok))
        self.b = FieldAsset.objects.create(hostname='P1-DB02', status='가동', health=dict(ok))
        self.d = FieldAsset.objects.create(hostname='P1-DB03', status='유휴 서버 전환', health=dict(ok))

    def j(self, method, url, data=None):
        return getattr(self.c, method)(url, json.dumps(data or {}), content_type='application/json',
                                       HTTP_X_CSRFTOKEN=self.token)

    def fresh(self, a):
        a.refresh_from_db()
        return a

    # 건 → 장비
    def test_hw_incident_marks_asset_and_restores_on_done(self):
        r = self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'kind': 'FAULT', 'title': 'DB01 디스크', 'occurred_on': '2026-12-17',
                                              'field_asset_id': self.a.id, 'cause': 'HW', 'parts': ['disk']})
        self.assertEqual(r.status_code, 201, r.content)
        inc = r.json()
        a = self.fresh(self.a)
        self.assertEqual(a.status, 'Parts 교체 필요')
        self.assertEqual(a.health['disk'], 'Fault')
        self.assertTrue(any('H/W 현황 자동 반영' in l['text'] for l in inc['logs']))
        self.assertEqual(inc['asset_status'], 'Parts 교체 필요')
        self.j('put', f"/api/incidents/{inc['id']}/", {'status': 'DONE'})
        a = self.fresh(self.a)
        self.assertEqual(a.status, '가동')
        self.assertEqual(a.health['disk'], '정상')

    def test_os_incident_check_needed_and_restores_previous_status(self):
        r = self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'kind': 'FAULT', 'title': 'OS 부팅 불가', 'occurred_on': '2026-12-17',
                                              'field_asset_id': self.d.id, 'cause': 'OS', 'parts': ['disk']})
        inc = r.json()
        self.assertEqual(inc['parts'], [])   # H/W 아니면 부품 비움
        self.assertEqual(self.fresh(self.d).status, '확인 필요')
        self.j('put', f"/api/incidents/{inc['id']}/", {'status': 'DONE'})
        self.assertEqual(self.fresh(self.d).status, '유휴 서버 전환')   # 원래 상태로

    def test_other_open_incident_keeps_problem(self):
        i1 = self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'kind': 'FAULT', 'title': '디스크', 'occurred_on': '2026-12-17',
                                               'field_asset_id': self.a.id, 'cause': 'HW', 'parts': ['disk']}).json()
        self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'kind': 'FAULT', 'title': '팬', 'occurred_on': '2026-12-17',
                                          'field_asset_id': self.a.id, 'cause': 'HW', 'parts': ['fans']})
        self.j('put', f"/api/incidents/{i1['id']}/", {'status': 'DONE'})
        a = self.fresh(self.a)
        self.assertEqual(a.status, 'Parts 교체 필요')
        self.assertEqual(a.health['disk'], '정상')
        self.assertEqual(a.health['fans'], 'Fault')

    def test_incident_without_cause_changes_nothing(self):
        self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'kind': 'MAINT', 'title': '정기 작업', 'occurred_on': '2026-12-17',
                                          'field_asset_id': self.a.id})
        self.assertEqual(self.fresh(self.a).status, '가동')

    def test_bad_cause_or_part(self):
        r = self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'kind': 'FAULT', 'title': 'x', 'occurred_on': '2026-12-17', 'cause': 'ZZ'})
        self.assertEqual(r.status_code, 400)
        r = self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'kind': 'FAULT', 'title': 'x', 'occurred_on': '2026-12-17', 'cause': 'HW', 'parts': ['gpu']})
        self.assertEqual(r.status_code, 400)

    # 장비 → 건
    def test_asset_edit_creates_incident_then_auto_closes(self):
        r = self.j('put', f'/api/field-assets/update/{self.a.id}/', {'health': {**self.a.health, 'memory': 'Fault'}})
        self.assertEqual(r.status_code, 200, r.content)
        new = r.json()['incident_sync']['created']
        inc = Incident.objects.get(id=new)
        self.assertEqual((inc.kind, inc.cause, inc.parts, inc.status, inc.auto_created), ('FAULT', 'HW', ['memory'], 'IN_PROGRESS', True))
        self.assertIn('Memory', inc.title)
        # 같은 장비에 또 고장 → 새 건 대신 기록 추가
        r = self.j('put', f'/api/field-assets/update/{self.a.id}/', {'status': 'Parts 교체 필요', 'health': {**self.fresh(self.a).health, 'disk': 'Fault'}})
        self.assertEqual(r.json()['incident_sync']['logged'], new)
        self.assertEqual(Incident.objects.count(), 1)
        self.assertEqual(Incident.objects.get(id=new).parts, ['memory', 'disk'])
        # 다시 정상 → 자동 완료
        ok = {p: '정상' for p in self.a.health}
        r = self.j('put', f'/api/field-assets/update/{self.a.id}/', {'status': '가동', 'health': ok})
        self.assertEqual(r.json()['incident_sync']['closed'], [new])
        self.assertEqual(Incident.objects.get(id=new).status, 'DONE')

    def test_pm_record_creates_pm_kind(self):
        r = self.j('post', f'/api/field-assets/{self.a.id}/pm/',
                   {'pm_date': '2026-12-17', 'pm_status': '완료', 'health': {**self.a.health, 'cache_battery': 'Fault'}})
        self.assertEqual(r.status_code, 200, r.content)
        inc = Incident.objects.get(field_asset=self.a)
        self.assertEqual((inc.kind, inc.parts), ('PM', ['cache_battery']))

    def test_no_change_no_incident(self):
        self.j('put', f'/api/field-assets/update/{self.a.id}/', {'note': '메모만'})
        self.assertEqual(Incident.objects.count(), 0)

    # 한꺼번에 바꾸기 — 장비마다 다른 상태
    def test_bulk_per_asset(self):
        r = self.j('post', '/api/field-assets/bulk/', {
            'ids': [self.a.id, self.b.id, self.d.id],
            'fields': {'note': '12월 점검'},
            'per_asset': {str(self.a.id): {'status': 'Parts 교체 필요', 'health': {'disk': 'Fault'}},
                          str(self.b.id): {'status': '가동'},
                          str(self.d.id): {'ipmi_status': '접속 불가'}},
        })
        self.assertEqual(r.status_code, 200, r.content)
        a, b, d = self.fresh(self.a), self.fresh(self.b), self.fresh(self.d)
        self.assertEqual((a.status, a.health['disk'], a.note), ('Parts 교체 필요', 'Fault', '12월 점검'))
        self.assertEqual((b.status, b.health['disk']), ('가동', '정상'))
        self.assertEqual((d.status, d.ipmi_status), ('유휴 서버 전환', '접속 불가'))
        self.assertEqual(len(r.json()['incident_sync']['created']), 1)
        self.assertEqual(Incident.objects.get().field_asset_id, self.a.id)

    def test_bulk_per_asset_with_pm(self):
        r = self.j('post', '/api/field-assets/bulk/', {
            'ids': [self.a.id, self.b.id],
            'per_asset': {str(self.b.id): {'health': {'fans': 'Fault'}}},
            'pm': {'pm_date': '2026-12-17', 'pm_status': '완료', 'health': {'cpu': '정상'}},
        })
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.fresh(self.b).health['fans'], 'Fault')
        self.assertEqual(self.fresh(self.a).health['fans'], '정상')
        inc = Incident.objects.get()
        self.assertEqual((inc.field_asset_id, inc.kind), (self.b.id, 'PM'))

    def test_bulk_per_asset_rejects_other_fields(self):
        r = self.j('post', '/api/field-assets/bulk/', {'ids': [self.a.id], 'per_asset': {str(self.a.id): {'serial_number': 'x'}}})
        self.assertEqual(r.status_code, 400)

    def test_filter_by_field_asset(self):
        self.j('put', f'/api/field-assets/update/{self.a.id}/', {'health': {**self.a.health, 'memory': 'Fault'}})
        r = self.c.get(f'/api/incidents/?field_asset={self.a.id}&year=2026')
        self.assertEqual(len(r.json()['items']), 1)
        r = self.c.get(f'/api/incidents/?field_asset={self.b.id}&year=2026')
        self.assertEqual(len(r.json()['items']), 0)


class CauseFwTest(HwLinkTest):
    """F/W(펌웨어) 원인 (2026-12-18 강민수: 스토리지 F/W 장애)"""
    def test_fw_cause_marks_check_needed(self):
        r = self.j('post', '/api/incidents/', {'pjt_code': 'H26-DEMO01-ADC60-51', 'kind': 'FAULT', 'title': 'PureStorage F/W 장애', 'occurred_on': '2026-12-18',
                                              'field_asset_id': self.a.id, 'cause': 'FW', 'parts': ['disk']})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()['cause'], r.json()['cause_label'], r.json()['parts']), ('FW', 'F/W(펌웨어)', []))
        self.assertEqual(self.fresh(self.a).status, '확인 필요')
        self.j('put', f"/api/incidents/{r.json()['id']}/", {'status': 'DONE'})
        self.assertEqual(self.fresh(self.a).status, '가동')


class NoCauseLinkTest(HwLinkTest):
    """원인이 빈 건 (2026-12-18 강민수, A+B)"""
    def test_link_without_cause_marks_check_needed(self):
        inc = Incident.objects.create(kind='FAULT', title='PureStorage F/W 장애', status='WAIT', occurred_on='2026-08-07')
        r = self.j('put', f'/api/incidents/{inc.id}/', {'field_asset_id': self.a.id})
        self.assertEqual(r.json()['cause'], 'FW')   # 제목에 F/W
        inc2 = Incident.objects.create(kind='FAULT', title='응답 없음', status='WAIT', occurred_on='2026-08-07')
        self.assertEqual(self.j('put', f'/api/incidents/{inc2.id}/', {'field_asset_id': self.b.id}).json()['cause'], 'ETC')
        self.assertEqual(self.fresh(self.a).status, '확인 필요')
        self.j('put', f'/api/incidents/{inc.id}/', {'status': 'DONE'})
        self.assertEqual(self.fresh(self.a).status, '가동')

    def test_maint_without_cause_untouched(self):
        inc = Incident.objects.create(kind='MAINT', title='정기 작업', status='IN_PROGRESS', occurred_on='2026-12-18')
        r = self.j('put', f'/api/incidents/{inc.id}/', {'field_asset_id': self.a.id})
        self.assertEqual(r.json()['cause'], '')
        self.assertEqual(self.fresh(self.a).status, '가동')

    def test_done_incident_link_untouched(self):
        inc = Incident.objects.create(kind='FAULT', title='예전 장애', status='DONE', occurred_on='2026-01-01', done_on='2026-01-02')
        self.j('put', f'/api/incidents/{inc.id}/', {'field_asset_id': self.a.id})
        self.assertEqual(self.fresh(self.a).status, '가동')
        self.assertEqual(Incident.objects.get(id=inc.id).cause, '')

    def test_command_dry_run_then_apply(self):
        from io import StringIO
        from django.core.management import call_command
        Incident.objects.create(kind='FAULT', title='F/W 장애', status='WAIT', occurred_on='2026-08-07', field_asset=self.a)
        Incident.objects.create(kind='FAULT', title='팬 불량', status='HOLD', occurred_on='2026-09-01', field_asset=self.b, cause='HW', parts=['fans'])
        Incident.objects.create(kind='MAINT', title='정기 작업', status='IN_PROGRESS', occurred_on='2026-12-01', field_asset=self.d)
        Incident.objects.create(kind='FAULT', title='끝난 장애', status='DONE', occurred_on='2026-01-01', field_asset=self.d)
        out = StringIO()
        call_command('sync_incident_assets', stdout=out)
        self.assertIn('바뀔 장비 2건', out.getvalue())
        self.assertIn('원인 없는 유지보수 건 1건', out.getvalue())
        self.assertEqual((self.fresh(self.a).status, self.fresh(self.b).status), ('가동', '가동'))   # 확인만
        self.assertEqual(Incident.objects.filter(cause='FW').count(), 0)
        call_command('sync_incident_assets', '--apply', stdout=StringIO())
        a, b, d = self.fresh(self.a), self.fresh(self.b), self.fresh(self.d)
        self.assertEqual((a.status, b.status, b.health['fans'], d.status), ('확인 필요', 'Parts 교체 필요', 'Fault', '유휴 서버 전환'))
        self.assertEqual(Incident.objects.get(title='F/W 장애').cause, 'FW')
        out = StringIO()
        call_command('sync_incident_assets', stdout=out)   # 다시 돌려도 0건
        self.assertIn('바뀔 장비 0건', out.getvalue())
