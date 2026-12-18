from datetime import date

from django.contrib.auth.models import User
import io
import json
import os
import tempfile
import time
from unittest import mock

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from assets.models import Building, Campus, Rack, ServerAsset
from incidents.models import Incident, IncidentLog
from reviews.models import ReviewCase
from workboard import team_sync


class WorkboardApiTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('se', password='pw')
        self.c = Client()
        Incident.objects.all().delete()  # 마이그레이션이 넣은 2026년 건은 빼고 시험

    def get(self, **params):
        self.c.login(username='se', password='pw')
        r = self.c.get('/api/workboard/', params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_login_required(self):
        self.assertEqual(self.c.get('/api/workboard/').status_code, 401)

    def test_post_not_allowed(self):
        self.c.login(username='se', password='pw')
        self.assertEqual(self.c.post('/api/workboard/', '{}', content_type='application/json').status_code, 405)

    def test_unknown_source(self):
        self.c.login(username='se', password='pw')
        self.assertEqual(self.c.get('/api/workboard/', {'source': 'x'}).status_code, 400)

    def test_itam_board(self):
        today = timezone.localdate()
        inc_wait = Incident.objects.create(kind='MAINT', title='UPS 교체', status='WAIT', occurred_on=today, created_by=self.user)
        Incident.objects.create(kind='FAULT', title='디스크 불량', status='IN_PROGRESS', occurred_on=today, asset_name='db01')
        Incident.objects.create(kind='FAULT', title='보류 건', status='HOLD', occurred_on=today)
        Incident.objects.create(kind='FAULT', title='올해 완료', status='DONE', occurred_on=today, done_on=today)
        Incident.objects.create(kind='FAULT', title='작년 완료', status='DONE', occurred_on=date(today.year - 1, 3, 1),
                                done_on=date(today.year - 1, 3, 2))
        IncidentLog.objects.create(incident=inc_wait, text='자재 요청', date=today, created_by=self.user)

        rack = Rack.objects.create(building=Building.objects.create(campus=Campus.objects.create(name='화성'), name='A동'), name='R01')
        ServerAsset.objects.create(rack=rack, hostname='new-01', model_name='DL380', status='WAIT', start_u=10)
        ServerAsset.objects.create(hostname='new-02', model_name='R760', status='SETUP')
        ServerAsset.objects.create(hostname='run-01', model_name='R760', status='OPER')  # 운영 장비는 보드에 안 나옴

        ReviewCase.objects.create(title='AEGIS 증설', status='DRAFT', year='2026', line='L1', product='AEGIS')
        ReviewCase.objects.create(title='LLM 서버', status='DONE', year='2026')

        d = self.get()
        self.assertEqual(d['source'], 'itam')
        self.assertEqual([c['key'] for c in d['columns']], ['wait', 'doing', 'hold', 'done'])
        self.assertEqual(d['summary'], {
            'incident': {'wait': 1, 'doing': 1, 'hold': 1, 'done': 1},
            'setup': {'wait': 1, 'doing': 1, 'hold': 0, 'done': 0},
            'review': {'wait': 0, 'doing': 1, 'done': 1, 'hold': 0},
        })
        titles = {t['title'] for t in d['tasks']}
        self.assertNotIn('작년 완료', titles)
        self.assertNotIn('run-01', titles)
        by = {t['title']: t for t in d['tasks']}
        self.assertEqual(by['new-01']['place'], '화성 › A동 › R01 10U')
        self.assertEqual(by['new-01']['open']['rack_id'], rack.id)
        self.assertIsNone(by['new-02']['open'])
        self.assertEqual(by['AEGIS 증설']['open'], {'view': 'reviews', 'id': by['AEGIS 증설']['open']['id'],
                                                   'year': '2026', 'stage': 'PROGRESS'})
        self.assertEqual(by['UPS 교체']['who'], 'se')
        self.assertEqual(d['logs'][0]['taskId'], by['UPS 교체']['id'])

    @override_settings(TEAM_BOARD_URL='')
    def test_sample_board(self):
        team_sync._last_try.update(at=0, error='')
        d = self.get(source='sample')
        self.assertEqual(d['source'], 'sample')
        self.assertEqual([c['key'] for c in d['columns']], ['todo', 'doing', 'review', 'done'])
        self.assertEqual(d['members'], ['박정식', '강재규', '강민수', '박동인'])
        ids = {t['id'] for t in d['tasks']}
        self.assertEqual(len(ids), len(d['tasks']))
        ats = [l['at'] for l in d['logs']]
        self.assertEqual(ats, sorted(ats, reverse=True))
        for l in d['logs']:
            self.assertTrue(not l['taskId'] or l['taskId'] in ids, l)


class WorkboardMoveTest(TestCase):
    """2026-12-11: 카드를 끌어 놓으면 원래 메뉴의 상태가 바뀐다."""

    def setUp(self):
        self.user = User.objects.create_user('se', password='pw')
        self.c = Client()
        self.c.login(username='se', password='pw')
        Incident.objects.all().delete()
        self.today = timezone.localdate()

    def move(self, tid, status, code=200):
        r = self.c.post('/api/workboard/move/', {'id': tid, 'status': status}, content_type='application/json')
        self.assertEqual(r.status_code, code, r.content)
        return r.json()

    def card(self, d, tid):
        return next(t for t in d['tasks'] if t['id'] == tid)

    def test_login_required(self):
        self.c.logout()
        self.assertEqual(self.c.post('/api/workboard/move/', '{}', content_type='application/json').status_code, 401)

    def test_incident_all_columns(self):
        inc = Incident.objects.create(kind='FAULT', title='F/W 장애', status='WAIT', occurred_on=date(2026, 8, 7))
        tid = f'inc-{inc.id}'
        self.assertEqual(self.card(self.c.get('/api/workboard/').json(), tid)['moves'], ['wait', 'doing', 'hold', 'done'])
        d = self.move(tid, 'doing')
        self.assertEqual(self.card(d, tid)['status'], 'doing')
        inc.refresh_from_db()
        self.assertEqual(inc.status, 'IN_PROGRESS')
        self.move(tid, 'hold')
        inc.refresh_from_db()
        self.assertEqual(inc.status, 'HOLD')
        # 완료로 옮기면 완료일 = 오늘 (장애 화면과 같은 규칙), 다시 빼면 완료일 지움
        self.move(tid, 'done')
        inc.refresh_from_db()
        self.assertEqual((inc.status, inc.done_on), ('DONE', self.today))
        self.move(tid, 'wait')
        inc.refresh_from_db()
        self.assertEqual((inc.status, inc.done_on), ('WAIT', None))

    def test_setup_all_columns(self):
        """셋업도 대기·진행·보류·완료 모두 (2026-12-11). 완료 = 납품/운영 + 셋업 완료일"""
        s = ServerAsset.objects.create(hostname='new-01', status='WAIT')
        ServerAsset.objects.create(hostname='run-01', status='OPER')   # 예전부터 운영 → 완료 칸에 안 나옴
        tid = f'srv-{s.id}'
        self.assertEqual(self.card(self.c.get('/api/workboard/').json(), tid)['moves'], ['wait', 'doing', 'hold', 'done'])
        for col, status in (('doing', 'SETUP'), ('hold', 'HOLD')):
            d = self.move(tid, col)
            s.refresh_from_db()
            self.assertEqual((s.status, s.setup_done_on), (status, None))
            self.assertEqual(self.card(d, tid)['status'], col)
        d = self.move(tid, 'done')
        s.refresh_from_db()
        self.assertEqual((s.status, s.setup_done_on), ('OPER', self.today))
        self.assertEqual(self.card(d, tid)['status'], 'done')
        self.assertIn('셋업 완료', self.card(d, tid)['date'])
        self.assertNotIn('run-01', {t['title'] for t in d['tasks']})
        self.assertEqual(d['summary']['setup'], {'wait': 0, 'doing': 0, 'hold': 0, 'done': 1})
        self.move(tid, 'wait')
        s.refresh_from_db()
        self.assertEqual((s.status, s.setup_done_on), ('WAIT', None))
        # 장애·유휴 장비는 보드에 없으므로 옮기지 않음
        s.status = 'MAINT'
        s.save()
        self.move(tid, 'doing', 400)

    def test_setup_done_date_from_rack_screen(self):
        """랙 화면 등 다른 곳에서 셋업 단계 → 납품/운영으로 바꿔도 셋업 완료일이 들어간다"""
        s = ServerAsset.objects.create(hostname='new-02', status='SETUP')
        s = ServerAsset.objects.get(id=s.id)
        s.status = 'OPER'
        s.save()
        self.assertEqual(s.setup_done_on, self.today)
        s.status = 'MAINT'   # 운영 중 장애 → 완료일은 그대로
        s.save()
        self.assertEqual(s.setup_done_on, self.today)

    def test_review_doing_and_done(self):
        case = ReviewCase.objects.create(title='AEGIS', status='REVIEW', year='2026')
        tid = f'rev-{case.id}'
        self.move(tid, 'doing')   # 같은 칸 → 그대로
        case.refresh_from_db()
        self.assertEqual(case.status, 'REVIEW')
        self.move(tid, 'done')
        case.refresh_from_db()
        self.assertEqual(case.status, 'DONE')
        self.move(tid, 'doing')   # '다시 작성'과 같음
        case.refresh_from_db()
        self.assertEqual(case.status, 'DRAFT')
        self.move(tid, 'wait', 400)
        self.move(tid, 'hold', 400)

    def test_bad_requests(self):
        self.move('x-1', 'doing', 400)
        self.move('inc-abc', 'doing', 400)
        self.move('inc-999', 'doing', 404)
        inc = Incident.objects.create(kind='FAULT', title='a', status='WAIT', occurred_on=self.today)
        self.move(f'inc-{inc.id}', 'nope', 400)


class TeamBoardSyncTest(TestCase):
    """2026-12-16: 팀 작업 보드 사본을 GitHub에서 몇 시간마다 받아 온다 (토큰 없이, 못 받으면 마지막 사본)."""

    URL = 'https://example.test/team_board.json'

    def setUp(self):
        User.objects.create_user('se', password='pw')
        self.c = Client()
        self.c.login(username='se', password='pw')
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = os.path.join(self.tmp.name, 'team_board.json')
        self.ov = override_settings(TEAM_BOARD_URL=self.URL, TEAM_BOARD_CACHE=self.cache)
        self.ov.enable()
        team_sync._last_try.update(at=0, error='')

    def tearDown(self):
        self.ov.disable()
        self.tmp.cleanup()

    def remote(self, title='새 작업', at='2026-12-16T09:00:00+09:00'):
        body = {'snapshot_at': at, 'members': ['박동인'],
                'tasks': [{'id': 't1', 'title': title, 'who': '박동인', 'status': 'doing'}],
                'logs': [{'id': 'l1', 'taskId': 't1', 'who': '박동인', 'text': '했음', 'at': 1}]}
        r = mock.MagicMock()
        r.__enter__.return_value = io.BytesIO(json.dumps(body).encode())
        return r

    def get(self, **q):
        return self.c.get('/api/workboard/', {'source': 'sample', **q}).json()

    def test_fetch_and_cache(self):
        with mock.patch('urllib.request.urlopen', return_value=self.remote()) as op:
            d = self.get()
        self.assertEqual(op.call_args[0][0].full_url, self.URL)
        self.assertEqual([t['title'] for t in d['tasks']], ['새 작업'])
        self.assertEqual(d['source_label'], '팀 작업 보드 · 12/16 09:00 기준')
        self.assertEqual(d['sync']['origin'], 'remote')
        self.assertTrue(os.path.exists(self.cache))
        # 3시간 안에는 다시 받지 않음
        with mock.patch('urllib.request.urlopen') as op:
            d = self.get()
        op.assert_not_called()
        self.assertEqual(d['sync']['origin'], 'cache')

    def test_stale_refetch_and_failure_keeps_last(self):
        with mock.patch('urllib.request.urlopen', return_value=self.remote('예전 작업')):
            self.get()
        old = time.time() - team_sync.REFRESH - 60
        os.utime(self.cache, (old, old))
        team_sync._last_try.update(at=0)
        with mock.patch('urllib.request.urlopen', side_effect=OSError('no network')):
            d = self.get()
        self.assertEqual([t['title'] for t in d['tasks']], ['예전 작업'])
        self.assertEqual(d['sync']['origin'], 'cache')
        self.assertIn('받지 못했습니다', d['sync']['error'])
        # 실패 직후 다시 열어도 곧바로 재시도하지 않음
        with mock.patch('urllib.request.urlopen') as op:
            self.get()
        op.assert_not_called()

    def test_force_refresh_and_bad_format(self):
        with mock.patch('urllib.request.urlopen', return_value=self.remote('첫 사본')):
            self.get()
        team_sync._last_try.update(at=0)
        with mock.patch('urllib.request.urlopen', return_value=self.remote('지금 받은 사본')):
            d = self.get(refresh='1')
        self.assertEqual([t['title'] for t in d['tasks']], ['지금 받은 사본'])
        # 형식이 틀린 파일은 쓰지 않음
        team_sync._last_try.update(at=0)
        bad = mock.MagicMock()
        bad.__enter__.return_value = io.BytesIO(b'{"oops": 1}')
        with mock.patch('urllib.request.urlopen', return_value=bad):
            d = self.get(refresh='1')
        self.assertEqual([t['title'] for t in d['tasks']], ['지금 받은 사본'])

    def test_no_cache_no_network_uses_bundled(self):
        with mock.patch('urllib.request.urlopen', side_effect=OSError('x')):
            d = self.get()
        self.assertEqual(d['sync']['origin'], 'bundled')
        self.assertGreater(len(d['tasks']), 10)


class TeamBoardMixedTimeTest(TeamBoardSyncTest):
    """2026-12-18 강민수: 보드 일부 카드·기록의 시각이 ISO 글자로 들어와 숫자와 섞이면
    '<' not supported between 'str' and 'int' 로 작업 보드가 안 열리던 문제"""

    def test_mixed_time_formats(self):
        body = {'snapshot_at': '2026-12-18T12:37:43+09:00', 'members': [],
                'tasks': [{'id': 't1', 'title': '숫자', 'status': 'done', 'createdAt': 1797573700000, 'updatedAt': 1797573700000},
                          {'id': 't2', 'title': '글자', 'status': 'doing', 'createdAt': '2026-12-17T10:40:00+09:00',
                           'updatedAt': '2026-12-17T10:30:00+09:00'}],
                'logs': [{'id': 'l1', 'taskId': 't1', 'text': '숫자 기록', 'at': 1797573700000},
                         {'id': 'l2', 'taskId': 't2', 'text': '글자 기록', 'at': '2026-12-17T17:35:00+09:00'},
                         {'id': 'l3', 'taskId': 't2', 'text': '시각 없음'},
                         {'id': 'l4', 'taskId': 't2', 'text': '이상한 값', 'at': '어제'}]}
        r = mock.MagicMock()
        r.__enter__.return_value = io.BytesIO(json.dumps(body).encode())
        with mock.patch('urllib.request.urlopen', return_value=r):
            res = self.c.get('/api/workboard/', {'source': 'sample'})
        self.assertEqual(res.status_code, 200, res.content)
        d = res.json()
        self.assertEqual([l['text'] for l in d['logs']], ['숫자 기록', '글자 기록', '시각 없음', '이상한 값'])
        self.assertTrue(all(isinstance(l['at'], int) or l['at'] is None for l in d['logs']))
        t2 = next(t for t in d['tasks'] if t['id'] == 't2')
        self.assertEqual(t2['createdAt'], 1797471600000)   # 2026-12-17 10:40 KST

    def test_to_ms(self):
        self.assertEqual(team_sync.to_ms('2026-12-17T10:40:00+09:00'), 1797471600000)
        self.assertEqual(team_sync.to_ms('2026-12-17T10:40:00'), 1797471600000)   # 시간대 없으면 한국 시각
        self.assertEqual(team_sync.to_ms('1797471600000'), 1797471600000)
        self.assertEqual(team_sync.to_ms(1797471600000.0), 1797471600000)
        self.assertIsNone(team_sync.to_ms('어제'))
        self.assertIsNone(team_sync.to_ms(None))

    def test_snapshot_tool(self):
        import importlib.util
        from pathlib import Path
        spec = importlib.util.spec_from_file_location('snap', Path(__file__).resolve().parent.parent / 'tools' / 'team_board_snapshot.py')
        snap = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(snap)
        tp, lp = os.path.join(self.tmp.name, 't.jsonl'), os.path.join(self.tmp.name, 'l.jsonl')
        with open(tp, 'w', encoding='utf-8') as f:
            f.write(json.dumps({'id': 'a', 'data': {'title': 'A', 'createdAt': 1797573700000}}) + '\n')
            f.write(json.dumps({'id': 'b', 'data': {'title': 'B', 'createdAt': '2026-12-17T10:40:00+09:00'}}) + '\n')
        with open(lp, 'w', encoding='utf-8') as f:
            f.write(json.dumps({'id': 'x', 'data': {'text': 'X', 'at': '2026-12-17T17:35:00+09:00'}}) + '\n')
            f.write(json.dumps({'id': 'y', 'data': {'text': 'Y', 'at': 1797573700000}}) + '\n')
        data = snap.build(tp, lp)
        self.assertEqual([t['id'] for t in data['tasks']], ['b', 'a'])
        self.assertEqual([lg['id'] for lg in data['logs']], ['y', 'x'])
