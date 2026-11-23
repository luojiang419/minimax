"""Real pool balance can be inspected while generation remains mocked."""
import unittest
from unittest.mock import patch
import httpx

from cloud_service.upstream import Upstream
from cloud_service.submission_media import SubmissionRejected


class UpstreamBalanceModeTest(unittest.TestCase):
    def test_compshare_parameter_rejection_and_idempotency_header(self):
        with patch('cloud_service.upstream.httpx.Client') as client:
            request = client.return_value.__enter__.return_value.request
            request.return_value = httpx.Response(200, json={'RetCode':220,
                'Message':'Params [Duration], should be in [1, 86400]', 'request_uuid':'fixture-request'},
                request=httpx.Request('POST','https://example.test/video_generation'))
            with self.assertRaisesRegex(SubmissionRejected, r'220.*Duration.*fixture-request'):
                Upstream('test-secret','real',0).submit({}, idempotency_key='cloud-job-fixture')
            self.assertEqual(request.call_args.kwargs['headers']['Idempotency-Key'], 'cloud-job-fixture')

    def test_internal_errors_and_conflicting_receipts_remain_ambiguous(self):
        cases = [(200, {'RetCode':500, 'Message':'internal error'}),
                 (503, {'type':'error','error':{'type':'internal_error','message':'unavailable'}}),
                 (200, {'RetCode':220,'Message':'Params [Duration] invalid','task_id':'accepted-task'}),
                 (200, [])]
        for status, body in cases:
            with self.subTest(body=body), patch('cloud_service.upstream.httpx.Client') as client:
                client.return_value.__enter__.return_value.request.return_value = httpx.Response(status,
                    json=body, request=httpx.Request('POST','https://example.test/video_generation'))
                with self.assertRaises(RuntimeError) as caught:
                    Upstream('test-secret','real',0).submit({})
                self.assertNotIsInstance(caught.exception, SubmissionRejected)

    def test_provider_error_details_survive_http_and_success_status(self):
        reason='未通过平台内容审查，原因：complete upstream reason'
        for status in (200,400):
            with self.subTest(status=status), patch('cloud_service.upstream.httpx.Client') as client:
                client.return_value.__enter__.return_value.request.return_value=httpx.Response(status,
                    json={'type':'error','error':{'code':'generation_failed','message':reason}},
                    request=httpx.Request('POST','https://example.test/video_generation'))
                upstream=Upstream('not-a-real-key','real',0)
                with self.assertRaisesRegex(RuntimeError,'complete upstream reason') as caught:
                    upstream.submit({})
                self.assertNotIn('not-a-real-key',str(caught.exception))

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
