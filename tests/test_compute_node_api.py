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

            def fake_upscale(name):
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
                    if result['status'] != 'running':
                        break
                    sleep(0.02)
                self.assertEqual(result['status'], 'done')
                self.assertEqual(result['output'], '/outputs/source-2x.mp4')
