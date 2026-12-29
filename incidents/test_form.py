"""장애·유지보수 건 입력 개편: 날짜 이름·접수/취소·내용 4칸·서비스 레포트 (2026-12-29)"""
import json
import os
import shutil
import tempfile
from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings

from assets.models import FieldAsset

from . import report
from .models import Incident, IncidentFile
from .tests import IncidentApiTest as Base

TMP = tempfile.mkdtemp()
ADMIN = {'admin_username': 'boss', 'admin_password': 'bosspw'}


@override_settings(SERVICE_REPORT_ROOT=TMP)
class FormTest(Base):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def put(self, inc, **kw):
        return self.j('put', f"/api/incidents/{inc['id']}/", kw)

    def up(self, inc, name='점검 보고서.pdf', data=b'%PDF-1.4 x', client=None):
        f = SimpleUploadedFile(name, data)
        return (client or self.c).post(f"/api/incidents/{inc['id']}/files/", {'file': f}, HTTP_X_CSRFTOKEN=self.token)

    def disk(self):
        return [os.path.join(d, f) for d, _, fs in os.walk(TMP) for f in fs]

    def test_dates_and_labels(self):
        inc = self.make(action_on='2026-11-14')
        self.assertEqual(inc['action_on'], '2026-11-14')
        r = self.put(inc, action_on='2026-11-12')
        self.assertIn('조치일이 발생일보다', r.json()['error'])
        r = self.put(inc, status='DONE', done_on='2026-11-13')
        self.assertIn('완료일이 조치일보다', r.json()['error'])
        r = self.put(inc, kind='MAINT', action_on='2026-11-01')
        self.assertIn('진행일이 접수일보다', r.json()['error'])

    def test_details_in_report_and_search(self):
        inc = self.make(first_log='', symptom='포트 다운\n통신 끊김', cause_text='', action_text='포트 교체', prevention='예비 포트 확보')
        self.assertEqual((inc['symptom'], inc['logs']), ('포트 다운\n통신 끊김', []))
        text = report.preview_text(date(2026, 11, 14))
        self.assertIn('    - 현상: 포트 다운\n        - 통신 끊김\n    - 조치: 포트 교체\n    - 재발방지대책: 예비 포트 확보', text)
        self.assertNotIn('원인:', text)
        self.assertEqual(len(self.c.get('/api/incidents/?year=2026&q=예비 포트').json()['items']), 1)

    def test_received_and_canceled_counts(self):
        a, b = self.make(status='접수'), self.make(title='취소될 건')
        self.put(b, status='CANCELED')
        row = next(r for r in report.counts(2026) if r['kind'] == 'FAULT')
        self.assertEqual((row['total'], row['in_progress'], row['done'], row['waiting']), (1, 0, 0, 1))
        self.assertEqual([i.id for i in report.report_incidents(date(2026, 11, 20))], [a['id']])
        Incident.objects.update(occurred_on='2025-05-01')     # 지난해 건: 안 끝난 것만 올해 목록에
        self.assertEqual([i['id'] for i in self.c.get('/api/incidents/?year=2026').json()['items']], [a['id']])

    def test_cancel_restores_asset(self):
        asset = FieldAsset.objects.create(hostname='FORM-1', status='가동', health={'disk': '정상'})
        inc = self.make(status='RECEIVED', cause='HW', parts=['disk'], field_asset_id=asset.id)
        asset.refresh_from_db()
        self.assertEqual((asset.status, asset.health['disk']), ('Parts 교체 필요', 'Fault'))
        self.assertEqual(len(next(i for i in self.c.get('/api/field-assets/').json()['items'] if i['id'] == asset.id)['open_incidents']), 1)
        self.put(inc, status='CANCELED')
        asset.refresh_from_db()
        self.assertEqual((asset.status, asset.health['disk']), ('가동', '정상'))

    def test_workboard(self):
        a, b = self.make(status='RECEIVED'), self.make(status='CANCELED')
        tasks = {t['id']: t for t in self.c.get('/api/workboard/').json()['tasks']}
        self.assertEqual(tasks[f"inc-{a['id']}"]['status'], 'wait')
        self.assertNotIn(f"inc-{b['id']}", tasks)

    def test_report_file_upload_download_delete(self):
        inc = self.make(kind='MAINT')
        r = self.up(inc)
        self.assertEqual(r.status_code, 201, r.content)
        f = r.json()['files'][0]
        self.assertEqual((f['name'], f['created_by'], len(self.disk())), ('점검 보고서.pdf', 'se', 1))
        self.assertIn(os.path.join(TMP, '2026', f"INC{inc['id']}-"), self.disk()[0])
        url = f"/api/incidents/files/{f['id']}/"
        got = self.c.get(url)
        self.assertEqual(b''.join(got.streaming_content), b'%PDF-1.4 x')
        self.assertIn('attachment', got['Content-Disposition'])
        self.assertEqual(Client().get(url).status_code, 401)
        self.assertEqual(self.c.get('/api/incidents/?year=2026').json()['items'][0]['file_count'], 1)
        self.assertEqual(self.j('delete', url).status_code, 403)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.j('delete', url, ADMIN).status_code, 200)
        self.assertEqual((IncidentFile.objects.count(), self.disk()), (0, []))

    def test_bad_files_rejected(self):
        inc = self.make()
        for name, data in (('a.exe', b'x'), ('a.html', b'x'), ('noext', b'x'), ('a.pdf', b''), ('big.pdf', b'x' * (19 * 1024 * 1024 + 1))):
            self.assertEqual(self.up(inc, name, data).status_code, 400, name)
        self.assertEqual(self.disk(), [])

    def test_deleting_incident_removes_files(self):
        inc = self.make()
        self.up(inc); self.up(inc)
        with self.captureOnCommitCallbacks(execute=True):
            self.j('delete', f"/api/incidents/{inc['id']}/", ADMIN)
        self.assertEqual(self.disk(), [])


for _n in [n for n in dir(Base) if n.startswith('test_')]:   # 물려받은 시험은 tests.py 에서만 돌린다
    if _n not in FormTest.__dict__:
        setattr(FormTest, _n, None)
del Base
