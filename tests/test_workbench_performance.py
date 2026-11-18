from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from app.job_store import JobStore
from app.jobs import JobManager
from app.library import WorkLibrary
from app.server import app
from app.thumbnails import video_thumbnail


class WorkbenchPaginationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.output = self.root / "web"
        self.output.mkdir()
        self.patches = [
            patch("app.library.WEB_OUTPUT_DIR", self.output),
            patch("app.library.WORK_LIBRARY_FILE", self.root / "works.json"),
            patch("app.jobs.WEB_OUTPUT_DIR", self.output),
            patch("app.server.WEB_OUTPUT_DIR", self.output),
        ]
        for item in self.patches:
            item.start()
        self.store = JobStore(self.root / "jobs.sqlite3")
        records = []
        for index in range(251):
            filename = f"clip_{index:03d}.mp4"
            path = self.output / filename
            path.touch()
            os.utime(path, (1700000000 + index, 1700000000 + index))
            records.append({"id": f"job-{index}", "output": f"/outputs/{filename}", "prompt": f"素材 {index}", "created_at": 1700000000 + index})
        self.store.import_completed(records)
        self.manager = JobManager(store=self.store, library=WorkLibrary(), migrate_legacy=False)
        self.server_patch = patch("app.server.jobs", self.manager)
        self.server_patch.start()
        self.client = TestClient(app)

    def tearDown(self):
        self.server_patch.stop()
        self.manager._executor.shutdown(wait=True)
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_delete_by_exact_filename_preserves_record_on_disk_error(self):
        import asyncio
        import json
        from urllib.parse import quote

        from httpx import ASGITransport, AsyncClient

        name = "作品%20片段.MOV"
        target = self.output / name
        neighbor = self.output / "作品 片段.MOV"
        target.touch()
        neighbor.touch()
        catalog = self.root / "works.json"
        records = [{"filename": name, "id": "target"}, {"filename": neighbor.name, "id": "neighbor"}]
        catalog.write_text(json.dumps(records), encoding="utf-8")
        endpoint = "/api/works/" + quote(f"file:{name}", safe="")
        headers = {"Origin": "http://tauri.localhost"}
        original_unlink = Path.unlink

        async def delete():
            # TestClient 会对已经解码的路径再解码一次，与实际 ASGI 服务器不同。
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                return await client.delete(endpoint, headers=headers)

        def occupied(path, *args, **kwargs):
            if path == target:
                raise PermissionError("fixture file is busy")
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", occupied):
            response = asyncio.run(delete())
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.headers["access-control-allow-origin"], headers["Origin"])
        self.assertEqual(json.loads(catalog.read_text(encoding="utf-8")), records)
        self.assertTrue(target.exists())
        self.assertEqual(asyncio.run(delete()).status_code, 200)
        self.assertFalse(target.exists())
        self.assertTrue(neighbor.exists())
        self.assertEqual(json.loads(catalog.read_text(encoding="utf-8")), records[1:])

    def test_all_251_works_accessible_without_recent_json(self):
        for size in (12, 24, 48, 100, 200):
            ids = []
            for offset in range(0, 251, size):
                response = self.client.get(f"/api/works/page?limit={size}&offset={offset}")
                self.assertEqual(response.status_code, 200)
                page = response.json()
                self.assertEqual(page["total"], 251)
                self.assertLessEqual(len(page["items"]), size)
                ids.extend(item["id"] for item in page["items"])
            self.assertEqual(len(set(ids)), 251)
            self.assertEqual(ids[0], "job-250")
            self.assertEqual(ids[-1], "job-0")

    def test_clear_failed_history_preserves_other_tasks_and_files(self):
        from dataclasses import asdict
        from app.jobs import Job
        for index in range(105):
            job = Job(id=f"failed-{index}", status="error")
            self.store.save(asdict(job))
            self.manager._jobs[job.id] = job
        abnormal = Job(id="abnormal-status", status="unexpected")
        self.store.save(asdict(abnormal))
        self.manager._jobs[abnormal.id] = abnormal
        canceled = Job(id="canceled-task", status="canceled")
        self.store.save(asdict(canceled))
        self.manager._jobs[canceled.id] = canceled
        missing = Job(id="missing-output", status="done", output="/outputs/deleted.mp4")
        self.store.save(asdict(missing))
        self.manager._jobs[missing.id] = missing
        for output in (None, ""):
            empty = Job(id=f"empty-output-{output}", status="done", output=output)
            self.store.save(asdict(empty))
            self.manager._jobs[empty.id] = empty
        for status in ("queued", "running"):
            job = Job(id=f"keep-{status}", status=status)
            self.store.save(asdict(job))
            self.manager._jobs[job.id] = job
        response = self.client.delete('/api/job-history/failed')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['deleted_count'], 110)
        self.assertIsNone(self.manager.get('failed-0'))
        self.assertIsNone(self.manager.get('abnormal-status'))
        self.assertIsNone(self.manager.get('canceled-task'))
        self.assertIsNone(self.manager.get('missing-output'))
        self.assertEqual(self.store.list(status='error')['total'], 0)
        for status in ("queued", "running"):
            self.assertEqual(self.manager.get(f'keep-{status}').status, status)
        self.assertEqual(self.store.list(status='done')['total'], 251)
        self.assertEqual(len(list(self.output.glob('*.mp4'))), 251)
        self.assertEqual(self.client.delete('/api/job-history/failed').json()['deleted_count'], 0)

    def test_search_old_prompt_filename_id_and_literal_wildcard(self):
        for query in ("素材 0", "job-0", "clip_000"):
            data = self.client.get("/api/works/page", params={"query": query}).json()
            self.assertEqual(data["total"], 1)
            self.assertEqual(data["items"][0]["id"], "job-0")
        self.assertEqual(self.client.get("/api/works/page?query=%25").json()["total"], 0)
        self.assertEqual(self.client.get("/api/works/page?order=asc").json()["items"][0]["id"], "job-0")

    def test_mixed_works_filter_before_pagination_and_search_all_images(self):
        from unittest.mock import Mock
        from app.image_studio import ImageStudio
        studio = ImageStudio(Mock(), self.root / "image-studio")
        try:
            for index in range(205):
                image_id = f"{index:032x}"
                (studio.directory / f"{image_id}.png").write_bytes(b"fixture")
                studio.save("images", {"id": image_id, "job_id": f"image-job-{index}",
                            "prompt": f"图片画面 {index}", "width": 1024, "height": 768,
                            "created_at": 1700000000 + index + 0.5,
                            "url": f"/api/image-studio/images/{image_id}/file"})
            with patch("app.server.image_studio", studio):
                first = self.client.get('/api/works/page?limit=200&media_type=all').json()
                second = self.client.get('/api/works/page?limit=200&offset=200&media_type=all').json()
                last = self.client.get('/api/works/page?limit=200&offset=400&media_type=all').json()
                assert first['total'] == second['total'] == last['total'] == 456
                items = first['items'] + second['items'] + last['items']
                assert len({item['id'] for item in items}) == 456
                assert first['items'][46]['media_type'] == 'image'
                assert first['items'][47]['id'] == 'job-204'
                images = self.client.get('/api/works/page?limit=200&media_type=image').json()
                assert images['total'] == 205 and len(images['items']) == 200
                assert all(item['media_type'] == 'image' for item in images['items'])
                oldest = self.client.get('/api/works/page?media_type=image&order=asc&query=图片画面%200').json()
                assert oldest['total'] == 1 and oldest['items'][0]['id'] == '0' * 32
                by_job = self.client.get('/api/works/page?media_type=image&query=image-job-204').json()
                assert by_job['total'] == 1
                videos = self.client.get('/api/works/page?limit=200&media_type=video').json()
                assert videos['total'] == 251 and len(videos['items']) == 200
                assert all(item['media_type'] == 'video' for item in videos['items'])
                (studio.directory / f"{0:032x}.png").unlink()
                assert self.client.get('/api/works/page?media_type=image').json()['total'] == 204
        finally:
            studio.executor.shutdown()

    def test_delete_old_work_retains_task_history_and_updates_total(self):
        self.assertEqual(self.client.delete("/api/works/job-0").status_code, 200)
        self.assertFalse((self.output / "clip_000.mp4").exists())
        self.assertIsNotNone(self.store.get("job-0"))
        self.assertEqual(self.client.get("/api/works/page").json()["total"], 250)
        self.assertEqual(self.client.delete("/api/works/job-0").status_code, 404)

    def test_delete_waits_for_thumbnail_without_blocking_library_reads(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from types import SimpleNamespace
        started, release = Event(), Event()
        source = self.output / 'clip_000.mp4'
        def transcode(*args, **kwargs):
            started.set()
            if not release.wait(3):
                raise TimeoutError('test worker did not release')
            return SimpleNamespace(stdout=b'fake-jpeg')
        with patch('app.thumbnails.subprocess.run', side_effect=transcode), patch('app.thumbnails.shutil.which', return_value='ffmpeg'), ThreadPoolExecutor(max_workers=3) as pool:
            thumb = pool.submit(video_thumbnail, source, self.root / 'cache')
            self.assertTrue(started.wait(2))
            delete = pool.submit(self.manager.delete_work, 'job-0')
            try:
                pool.submit(self.manager.list_works).result(timeout=1)
                self.assertFalse(delete.done())
            finally:
                release.set()
            self.assertTrue(thumb.result().is_file())
            self.assertTrue(delete.result())
            self.assertFalse(source.exists())

    def test_invalid_pagination_and_missing_thumbnail(self):
        for query in ("limit=201", "offset=-1", "limit=0", "order=invalid", "media_type=audio"):
            self.assertEqual(self.client.get(f"/api/works/page?{query}").status_code, 400)
        self.assertEqual(self.client.get("/api/work-thumbnail/missing.mp4").status_code, 404)

    def test_stats_count_completion_time_not_submission_time(self):
        job = self.store.get("job-0")
        job.update(completed_at=1800000000, updated_at=1800000000)
        self.store.save(job)
        self.assertEqual(self.client.get("/api/job-stats?since=1800000000").json()["completed"], 1)


class ThumbnailTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
    def test_real_thumbnail_dimensions_cache_and_source_change(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "sample.mp4"
            subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=640x360:d=0.2", "-y", str(source)], check=True, capture_output=True)
            thumbnail = video_thumbnail(source, root / "cache")
            with Image.open(thumbnail) as image:
                self.assertEqual(image.size, (384, 216))
            with patch("app.thumbnails.subprocess.run", side_effect=AssertionError("缓存命中不应转码")):
                self.assertEqual(video_thumbnail(source, root / "cache"), thumbnail)
            os.utime(source, (1800000000, 1800000000))
            self.assertNotEqual(video_thumbnail(source, root / "cache"), thumbnail)


if __name__ == "__main__":
    unittest.main()
