from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from cloud_service.archive import archive_video


class ArchiveTest(unittest.TestCase):
    def test_streams_mp4_and_rejects_invalid_or_private_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            job_id = str(uuid4())
            original_client = httpx.Client
            transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=b'\0\0\0\x18ftypisom' + b'video'))
            with patch('cloud_service.archive.httpx.Client', side_effect=lambda **kwargs: original_client(transport=transport)):
                ref = archive_video('https://cdn.example.com/video.mp4', job_id, root)
            self.assertEqual(ref, f'videos/{job_id}.mp4')
            self.assertIn(b'ftyp', (root / ref).read_bytes())
            with self.assertRaises(ValueError):
                archive_video('https://127.0.0.1/video.mp4', str(uuid4()), root)


if __name__ == '__main__':
    unittest.main()
