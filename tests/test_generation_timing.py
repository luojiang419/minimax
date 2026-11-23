"""以受控时钟验证真实采样事件、任务隔离、持久化和预估失效。"""
import json
import tempfile
import threading
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from app.comfy_progress import ProgressObserver
from app.generation_timing import SamplingTiming
from app.job_store import JobStore
from app.jobs import Job, JobManager


class GenerationTimingTests(unittest.TestCase):
    def test_first_step_and_recent_steps_update_time_without_counting_duplicates(self):
        timing = SamplingTiming(35)
        with patch('app.generation_timing.time.monotonic', return_value=0), patch('app.generation_timing.time.time', return_value=1000):
            timing.start()
        self.assertIsNone(timing.snapshot()['estimated_completion_at'])
        for value, elapsed in [(1, 38), (2, 57), (3, 78), (4, 96)]:
            with patch('app.generation_timing.time.monotonic', return_value=elapsed), patch('app.generation_timing.time.time', return_value=1000 + elapsed):
                self.assertTrue(timing.progress(value, 8))
        snapshot = timing.snapshot()
        self.assertEqual(snapshot['first_step_seconds'], 38)
        self.assertAlmostEqual(snapshot['average_step_seconds'], 58/3)
        self.assertEqual(snapshot['completed_steps'], 4)
        self.assertAlmostEqual(snapshot['estimated_completion_at'] - 1096, 131)
        with patch('app.generation_timing.time.monotonic', return_value=200):
            self.assertFalse(timing.progress(4, 8))
        self.assertEqual(snapshot, timing.snapshot())

    def test_missing_start_does_not_invent_first_step_time_and_retry_clears_estimate(self):
        timing = SamplingTiming()
        with patch('app.generation_timing.time.monotonic', return_value=38):
            timing.progress(1, 8)
        self.assertIsNone(timing.deadline)
        self.assertIsNone(timing.first_seconds)
        with patch('app.generation_timing.time.monotonic', return_value=57):
            timing.progress(2, 8)
        self.assertIsNotNone(timing.deadline)
        self.assertEqual(timing.snapshot()['average_step_seconds'], 19)
        with patch('app.generation_timing.time.monotonic', return_value=58):
            timing.progress(0, 8)
        self.assertIsNone(timing.deadline)
        self.assertEqual(timing.value, 0)

    def test_invalid_or_fractional_progress_is_ignored(self):
        timing = SamplingTiming()
        for value, maximum in [(1,0), (-1,8), (9,8), (float('nan'),8), (1,float('inf')), (1.5,8)]:
            self.assertFalse(timing.progress(value, maximum))
        self.assertIsNone(timing.started)

    def test_sample_completion_preserves_estimate_through_decode_and_save(self):
        timing = SamplingTiming(35)
        with patch('app.generation_timing.time.monotonic', return_value=0):
            timing.start()
        with patch('app.generation_timing.time.monotonic', return_value=38), patch('app.generation_timing.time.time', return_value=1038):
            timing.progress(1, 1)
        self.assertEqual(timing.snapshot()['stage'], 'sample')
        self.assertEqual(timing.finished_at, 1038)
        deadline = timing.deadline
        timing.finish('decode')
        timing.finish('save')
        self.assertEqual(timing.deadline, deadline)
        self.assertEqual(timing.snapshot()['stage'], 'save')

    def test_websocket_filters_other_jobs_and_persists_timing_for_refresh(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JobStore(Path(directory) / 'jobs.sqlite3')
            manager = JobManager.__new__(JobManager)
            manager._lock = threading.Lock()
            manager._store = store
            manager._jobs = {'job': Job(id='job', status='running')}
            observer = ProgressObserver.__new__(ProgressObserver)
            observer.prompt_id = 'ours'
            observer.active = False
            observer.stop = threading.Event()
            observer._state_lock = threading.Lock()
            observer._last_activity = 0
            observer._node = None
            observer._stage = ''
            observer._progress_key = None
            observer.timing = SamplingTiming(35)
            observer.on_timing = lambda timing: manager._update('job', sampling_timing=timing)
            observer.callback = lambda percent, message: manager._update('job', progress=percent, message=message)
            elapsed = [0]
            events = iter([
                (0, 'executing', {'prompt_id':'other', 'node':'14'}),
                (5, 'progress', {'prompt_id':'other', 'value':1, 'max':8}),
                (10, 'executing', {'prompt_id':'ours', 'node':'14'}),
                (48, 'progress', {'prompt_id':'ours', 'value':1, 'max':8}),
                (49, 'progress', {'prompt_id':'other', 'value':8, 'max':8}),
                (50, 'progress', {'prompt_id':'ours', 'value':1, 'max':8}),
                (67, 'progress', {'value':2, 'max':8}),
            ])
            class Connection:
                def recv(self, **_):
                    try:
                        at, kind, data = next(events)
                        elapsed[0] = at
                        return json.dumps({'type':kind, 'data':data})
                    except StopIteration:
                        observer.stop.set()
                        return b''
            observer.connection = Connection()
            with patch('app.generation_timing.time.monotonic', side_effect=lambda: elapsed[0]), patch('app.generation_timing.time.time', side_effect=lambda: 1000 + elapsed[0]):
                observer.read()
            restored = JobStore(store.path).get('job')
            self.assertEqual(restored['sampling_timing']['completed_steps'], 2)
            self.assertEqual(restored['sampling_timing']['first_step_seconds'], 38)
            self.assertEqual(restored['sampling_timing']['average_step_seconds'], 19)
            self.assertEqual(manager._jobs['job'].progress, 25)

    def test_history_uses_only_matching_successful_profiles_and_requires_three_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            store = JobStore(Path(directory) / 'jobs.sqlite3')
            profile = Job(id='active', resolution='608x352', duration=4, steps=8)
            for index in range(3):
                job = asdict(profile)
                job.update(id=str(index), status='done', completed_at=1100 + index*10,
                           sampling_timing={'sampling_finished_at':1070 + index*10, 'reference_model':'ref2va'})
                store.save(job)
                expected = 34.5 if index == 2 else None
                self.assertEqual(store.generation_tail_seconds(asdict(profile)), expected)
            profile.resolution = '1216x672'
            self.assertIsNone(store.generation_tail_seconds(asdict(profile)))
            profile.resolution = '608x352'
            profile.reference_model = 'fl2va'
            self.assertIsNone(store.generation_tail_seconds(asdict(profile)))


if __name__ == '__main__':
    unittest.main()
