"""云账号同步后的资源桥、作品星级和分页隔离。"""
from tests.test_cloud_browser_gateway import BrowserGatewayTest
from cloud_service.worker import run_once


class CloudPortalSyncTest(BrowserGatewayTest):
    def test_clone_pages_and_shared_modules_have_cloud_bridge(self):
        for name in ('entry.html', 'legacy.html', 'index.html'):
            page = self.client.get('/assets/clone-center/' + name)
            self.assertEqual(page.status_code, 200)
            self.assertIn('/assets/studio/cloud-frame.js', page.text)
        for name in ('clone-toolbar.js', 'works-batch.js', 'works-ratings.js', 'workflow-center.js'):
            self.assertEqual(self.client.get('/assets/studio/' + name).status_code, 200)

    def test_ratings_are_owned_persistent_and_filtered_before_pagination(self):
        user = self.account().json()
        auth = {'Authorization': 'Bearer ' + user['access_token']}
        # 隔离测试钱包预分配，所有作业由FakeUpstream完成。
        self.post('/recharge-orders', headers={**auth, 'Idempotency-Key': 'ratings-fixture'},
                  json={'amount_yuan': 10, 'method': 'wechat'}).raise_for_status()
        ids = []
        for index in range(2):
            job = self.post('/jobs', headers={**auth, 'Idempotency-Key': f'rating-job-{index}'},
                            json={'payload': {'model': 'MiniMax-H3', 'content': [{'type': 'text', 'text': '测试'}],
                                              'resolution': '768P', 'ratio': '16:9', 'duration': 6}})
            job.raise_for_status()
            ids.append(job.json()['id'])
        for _ in range(6):
            run_once(self.backend.state.sessions, self.backend.state.config.object_dir, self.backend.state.upstream)
        name = f'优云H3-{ids[0]}.mp4'
        options = {'headers': {**auth, 'Origin': 'https://portal.test'}, 'json': {'filenames': [name], 'rating': 5}}
        self.assertEqual(self.client.post('/api/works/ratings', **options).status_code, 200)
        page = self.client.get('/api/works/page?rating=5&limit=1', headers=auth).json()
        self.assertEqual(page['total'], 1)
        self.assertEqual(page['items'][0]['filename'], name)
        self.assertEqual(page['items'][0]['rating'], 5)
        self.assertEqual(self.client.get('/api/works/page?rating=0', headers=auth).json()['total'], 1)
        self.assertEqual(self.client.get('/api/works/page?media_type=upscaled', headers=auth).json()['total'], 0)
        self.assertEqual(self.client.get('/api/works/page?rating=6', headers=auth).status_code, 422)
        self.assertEqual(self.client.get('/api/job-stats?since=0', headers=auth).json()['completed'], 2)
        self.assertEqual(self.client.get('/api/job-history', headers=auth).json()['items'], [])
        self.assertEqual(self.client.post('/api/works/ratings', headers=auth, json=options['json']).status_code, 403)
        other = self.account('另一位独立用户').json()
        other_auth = {'Authorization': 'Bearer ' + other['access_token'], 'Origin': 'https://portal.test'}
        self.assertEqual(self.client.post('/api/works/ratings', headers=other_auth, json=options['json']).status_code, 404)
        self.assertEqual(self.client.get('/api/works/page?rating=5', headers=other_auth).json()['total'], 0)
        options['json']['rating'] = 0
        self.assertEqual(self.client.post('/api/works/ratings', **options).status_code, 200)
        self.assertEqual(self.client.get('/api/works/page?rating=-1', headers=auth).json()['total'], 0)
