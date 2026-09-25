"""Real pool balance can be inspected while generation remains mocked."""
import unittest
from unittest.mock import patch

from cloud_service.upstream import Upstream


class UpstreamBalanceModeTest(unittest.TestCase):
    def test_real_balance_is_cached_but_mock_generation_never_calls_api(self):
        upstream = Upstream('sk-ml-test-key', 'mock', 10000, 'real')
        balance = {'total_points': 730, 'available_points': 700, 'reserved_points': 30}
        with patch.object(upstream, '_request', return_value=balance) as request:
            self.assertEqual(upstream.balance(), balance)
            self.assertEqual(upstream.balance(), balance)
            self.assertEqual(request.call_count, 1)
            self.assertEqual(upstream.balance(fresh=True), balance)
            self.assertEqual(request.call_count, 2)
            submitted = upstream.submit({'resolution': '480P', 'duration': 4})
            self.assertIn('task_id', submitted)
            self.assertEqual(request.call_count, 2)

    def test_invalid_balance_is_rejected(self):
        upstream = Upstream('sk-ml-test-key', 'mock', 10000, 'real')
        with patch.object(upstream, '_request', return_value={
            'total_points': 10, 'available_points': 20, 'reserved_points': 0}):
            with self.assertRaisesRegex(RuntimeError, '无效'):
                upstream.balance()


if __name__ == '__main__':
    unittest.main()
