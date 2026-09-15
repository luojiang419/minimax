import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from app.comfy_client import ComfyClient


class StatusNodeCacheTests(unittest.TestCase):
    def test_status_reuses_node_directory_but_submission_always_checks(self):
        client = ComfyClient()
        with patch.object(client, '_get_json', return_value={}) as query:
            for _ in range(8):
                client.check_h3_nodes(acceleration_mode='standard', nsfw_enabled=False, max_age=30)
            self.assertEqual(query.call_count, 1)
            client.check_h3_nodes(acceleration_mode='standard', nsfw_enabled=False)
            self.assertEqual(query.call_count, 2)
            client._node_info_loaded_at = -100
            client.check_h3_nodes(acceleration_mode='standard', nsfw_enabled=False, max_age=30)
            self.assertEqual(query.call_count, 3)

    def test_concurrent_status_requests_share_one_fetch(self):
        client = ComfyClient()
        with patch.object(client, '_get_json', return_value={}) as query, ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: client.check_h3_nodes(acceleration_mode='standard', nsfw_enabled=False, max_age=30), range(16)))
            self.assertEqual(query.call_count, 1)
