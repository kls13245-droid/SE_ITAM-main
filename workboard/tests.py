import json

from django.contrib.auth.models import User
from django.test import Client, TestCase


class WorkboardApiTest(TestCase):
    def setUp(self):
        User.objects.create_user('se', password='pw')
        self.c = Client()

    def test_login_required(self):
        self.assertEqual(self.c.get('/api/workboard/').status_code, 401)

    def test_sample_board(self):
        self.c.login(username='se', password='pw')
        r = self.c.get('/api/workboard/')
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d['source'], 'sample')
        self.assertTrue(d['readonly'])
        self.assertEqual([c['key'] for c in d['columns']], ['todo', 'doing', 'review', 'done'])
        self.assertEqual(d['members'], ['박정식', '강재규', '강민수', '박동인'])
        self.assertGreater(len(d['tasks']), 0)
        ids = {t['id'] for t in d['tasks']}
        self.assertEqual(len(ids), len(d['tasks']), '카드 id가 겹치면 안 됨')
        for t in d['tasks']:
            self.assertIn(t['status'], {'todo', 'doing', 'review', 'done'})
            self.assertTrue(t['title'])
        # 기록은 최신순, 연결된 카드가 있으면 실제 카드
        ats = [l['at'] for l in d['logs']]
        self.assertEqual(ats, sorted(ats, reverse=True))
        for l in d['logs']:
            self.assertTrue(not l['taskId'] or l['taskId'] in ids, l)

    def test_post_not_allowed(self):
        self.c.login(username='se', password='pw')
        self.assertEqual(self.c.post('/api/workboard/', '{}', content_type='application/json').status_code, 405)
