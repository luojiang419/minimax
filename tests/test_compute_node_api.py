from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import server


class ComputeNodeApiTests(TestCase):
    def setUp(self):
        self.client = TestClient(server.app)

    def test_info_and_rejects_invalid_source(self):
        info = self.client.get('/api/node-info').json()
        self.assertEqual(info['api'], 'minimax-compute-node')
        self.assertEqual(info['version'], 1)
        self.assertEqual(self.client.post('/api/upscale', json={'filename': '../other.mp4'}).status_code, 400)
        self.assertEqual(self.client.post('/api/upscale', json={'filename': 'missing.mp4'}).status_code, 404)

    def test_upscale_runs_on_node_and_returns_media_path(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'source.mp4'
            source.write_bytes(b'video')

            def fake_upscale(name, *, on_start, **kwargs):
                on_start()
                self.assertEqual(name, source.name)
                output = source.with_name('source-2x.mp4')
                output.write_bytes(b'upscaled')
                return output

            with patch.object(server, 'WEB_OUTPUT_DIR', Path(directory)), patch('app.upscale_task.upscale_saved_video', side_effect=fake_upscale):
                started = self.client.post('/api/upscale', json={'filename': source.name})
                self.assertEqual(started.status_code, 200)
                task_id = started.json()['task_id']
                for _ in range(30):
                    result = self.client.get(f'/api/upscale/{task_id}').json()
                    if result['status'] not in {'queued','running'}:
                        break
                    sleep(0.02)
                self.assertEqual(result['status'], 'done')
                self.assertEqual(result['output'], '/outputs/source-2x.mp4')

    def test_direct_worker_returns_verified_result_before_hiding_card(self):
        from hashlib import sha256
        from uuid import uuid4
        from app.lan_storage import CollaborationStore

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/'source.mp4'
            media = (Path(__file__).parent/'fixtures/mock-upstream-video.mp4').read_bytes()
            source.write_bytes(media)
            def perform(name, *, on_start, **kwargs):
                on_start()
                output = root/'source-2x.mp4'
                output.write_bytes(media)
                return output
            payload = {'filename':source.name,'request_id':str(uuid4()),'request_local_copy':True}
            with patch.object(server.lan,'store',CollaborationStore(root)), patch.object(server,'WEB_OUTPUT_DIR',root), patch('app.upscale_task.upscale_saved_video',side_effect=perform) as run:
                started = self.client.post('/api/upscale',json=payload).raise_for_status().json()
                self.assertEqual(started['task_id'],payload['request_id'])
                status_path = '/api/upscale/'+started['task_id']
                for _ in range(100):
                    job = self.client.get(status_path).raise_for_status().json()
                    if job['status'] == 'done':
                        break
                    sleep(.02)
                self.assertEqual(job['works'][0]['sha256'],sha256(media).hexdigest())
                self.assertEqual(self.client.post('/api/upscale',json=payload).json()['task_id'],started['task_id'])
                run.assert_called_once()
                self.assertFalse(job.get('received_local'))
                for _ in range(2):
                    self.client.delete(job['delivery_ack']).raise_for_status()
                self.assertTrue(self.client.get(status_path).json()['received_local'])
                self.assertTrue((root/'source-2x.mp4').is_file())
