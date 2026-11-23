from __future__ import annotations

import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.h3_workflow import build_prompt, sanitize_request
from app.jobs import Job
from app.server import _archive_api_reference_payload, _prepare_reference_video, app


def reference_request(**overrides):
    data = {
        "mode": "references",
        "prompt": "Follow <Video 1>'s motion and preserve its pacing.",
        "resolution": "0.2MP 16:9 - 608x352",
        "duration": 4,
        "steps": 8,
        "seed": 1234,
        "reference_videos": ["h3_refs/video_1.mp4"],
    }
    data.update(overrides)
    return sanitize_request(data)


class ReferenceVideoRequestTests(unittest.TestCase):
    def test_reference_mode_accepts_video_without_image(self) -> None:
        request = reference_request()

        self.assertEqual(request.reference_images, ())
        self.assertEqual(request.reference_videos, ("h3_refs/video_1.mp4",))

    def test_reference_mode_requires_at_least_one_asset(self) -> None:
        with self.assertRaisesRegex(ValueError, "参考图片或参考视频"):
            reference_request(reference_videos=[])

    def test_reference_video_count_and_suffix_are_validated(self) -> None:
        with self.assertRaisesRegex(ValueError, "最多支持 3 个参考视频"):
            reference_request(reference_videos=[f"h3_refs/video_{index}.mp4" for index in range(4)])
        with self.assertRaisesRegex(ValueError, "只支持 mp4、mov"):
            reference_request(reference_videos=["h3_refs/video.webm"])

    def test_workflow_extracts_frames_and_pairs_same_numbered_audio(self) -> None:
        prompt = build_prompt(reference_request(), use_sage_attention=False)

        self.assertEqual(prompt["301"], {
            "class_type": "LoadVideo",
            "inputs": {"file": "h3_refs/video_1.mp4"},
        })
        self.assertEqual(prompt["311"], {
            "class_type": "GetVideoComponents",
            "inputs": {"video": ["301", 0]},
        })
        self.assertEqual(prompt["104"]["inputs"]["ref_videos.ref_video_0"], ["311", 0])
        self.assertEqual(
            prompt["104"]["inputs"]["ref_video_audios.ref_video_audio_0"],
            ["311", 1],
        )

    def test_workflow_accepts_standalone_audio_reference(self) -> None:
        request = reference_request(reference_videos=[], reference_audios=["h3_refs/voice.wav"])
        prompt = build_prompt(request, use_sage_attention=False)

        self.assertEqual(prompt["401"], {"class_type": "LoadAudio", "inputs": {"audio": "h3_refs/voice.wav"}})
        self.assertEqual(prompt["104"]["inputs"]["ref_audios.ref_audio_0"], ["401", 0])


class ReferenceVideoPreparationTests(unittest.TestCase):
    def test_24fps_video_is_kept_without_transcoding(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "reference.mp4"
            path.touch()
            with patch("app.server._probe_reference_video", return_value={"duration": 5.0, "fps": 24.0}), patch(
                "app.server._transcode_reference_video_to_24fps"
            ) as transcode:
                prepared = _prepare_reference_video(path, normalize_fps=True)

            self.assertEqual(prepared, path)
            transcode.assert_not_called()

    def test_non_24fps_video_is_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "reference.mov"
            normalized = Path(temp_dir) / "reference_24fps.mp4"
            path.touch()
            with patch("app.server._probe_reference_video", return_value={"duration": 5.0, "fps": 30.0}), patch(
                "app.server._transcode_reference_video_to_24fps", return_value=normalized
            ) as transcode:
                prepared = _prepare_reference_video(path, normalize_fps=True)

            self.assertEqual(prepared, normalized)
            transcode.assert_called_once_with(path)

    def test_invalid_duration_removes_only_new_uploads(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            new_path = Path(temp_dir) / "new.mp4"
            existing_path = Path(temp_dir) / "existing.mp4"
            new_path.touch()
            existing_path.touch()
            with patch("app.server._probe_reference_video", return_value={"duration": 1.0, "fps": 24.0}):
                with self.assertRaisesRegex(ValueError, "2 到 15 秒"):
                    _prepare_reference_video(new_path, normalize_fps=True)
                with self.assertRaisesRegex(ValueError, "2 到 15 秒"):
                    _prepare_reference_video(existing_path, normalize_fps=False)

            self.assertFalse(new_path.exists())
            self.assertTrue(existing_path.exists())


class ReferenceVideoApiTests(unittest.TestCase):
    def test_multipart_endpoint_passes_saved_reference_video_to_job(self) -> None:
        client = TestClient(app)
        saved_path = "h3_refs/video_test.mp4"
        with patch("app.server._save_reference_video", new=AsyncMock(return_value=saved_path)), patch(
            "app.server.jobs.create",
            return_value=Job(id="job-test", mode="references", reference_videos=(saved_path,)),
        ) as create_job:
            response = client.post(
                "/api/generate-upload",
                data={
                    "mode": "references",
                    "reference_model": "fl2va",
                    "prompt": "Follow <Video 1>'s motion.",
                    "resolution": "0.2MP 16:9 - 608x352",
                    "duration": "4",
                    "steps": "8",
                },
                files={"reference_videos": ("reference.mp4", b"video", "video/mp4")},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reference_videos"], [saved_path])
        self.assertEqual(create_job.call_args.args[0]["reference_videos"], [saved_path])
        self.assertEqual(create_job.call_args.args[0]["reference_model"], "fl2va")

    def test_multipart_endpoint_passes_saved_reference_audio_to_job(self) -> None:
        client = TestClient(app)
        saved_path = "h3_refs/audio_test.wav"
        with patch("app.server._save_reference_audio", new=AsyncMock(return_value=saved_path)), patch(
            "app.server.jobs.create",
            return_value=Job(id="job-test", mode="references", reference_audios=(saved_path,)),
        ) as create_job:
            response = client.post(
                "/api/generate-upload",
                data={"mode": "references", "prompt": "Use <Audio 1>.", "resolution": "0.2MP 16:9 - 608x352", "duration": "4", "steps": "8"},
                files={"reference_audios": ("voice.wav", b"audio", "audio/wav")},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reference_audios"], [saved_path])
        self.assertEqual(create_job.call_args.args[0]["reference_audios"], [saved_path])

    def test_json_base64_video_is_archived_as_reference_video(self) -> None:
        encoded = base64.b64encode(b"video-bytes").decode("ascii")
        with patch("app.server._save_reference_video_bytes", return_value="h3_refs/video_json.mp4") as save:
            payload = _archive_api_reference_payload(
                {
                    "reference_videos": [
                        {
                            "filename": "reference.mp4",
                            "base64": encoded,
                        }
                    ]
                }
            )

        self.assertEqual(payload["reference_videos"], ["h3_refs/video_json.mp4"])
        save.assert_called_once_with(b"video-bytes", "reference.mp4", "video")

    def test_control_video_is_archived_independently(self) -> None:
        with patch(
            "app.server._archive_api_reference_video_value",
            return_value="h3_refs/control_depth.mp4",
        ) as archive:
            payload = _archive_api_reference_payload({
                "reference_videos": [],
                "control_video": "h3_refs/raw_depth.mp4",
            })

        self.assertEqual(payload["reference_videos"], [])
        self.assertEqual(payload["control_video"], "h3_refs/control_depth.mp4")
        archive.assert_called_once_with("h3_refs/raw_depth.mp4", "control")


if __name__ == "__main__":
    unittest.main()
