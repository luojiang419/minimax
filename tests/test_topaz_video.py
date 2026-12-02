import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.topaz_video import (
    TopazInstallation,
    TopazSignature,
    TopazUpscaleSettings,
    TopazVideoError,
    available_topaz_models,
    build_topaz_upscale_command,
    candidate_topaz_install_dirs,
    candidate_topaz_model_data_dirs,
    candidate_topaz_model_dirs,
    humanize_topaz_ffmpeg_error,
    inspect_authenticode,
    parse_ffmpeg_progress,
    parse_ffprobe_video,
    preferred_topaz_model,
    resolve_target_dimensions,
    resolve_topaz_installation,
    resolve_topaz_output_encoder,
    topaz_child_environment,
    topaz_filter_available,
    topaz_filter_expression,
)


class TopazVideoTests(unittest.TestCase):
    def ready_installation(self, root: Path) -> TopazInstallation:
        model_dir = root / "definitions"
        model_data_dir = root / "model-data"
        model_dir.mkdir()
        model_data_dir.mkdir()
        (model_dir / "tvai.tz").write_bytes(b"definition")
        ffmpeg = root / "ffmpeg.exe"
        ffprobe = root / "ffprobe.exe"
        ffmpeg.write_bytes(b"exe")
        ffprobe.write_bytes(b"exe")
        return TopazInstallation(
            install_dir=root,
            ffmpeg_path=ffmpeg,
            ffprobe_path=ffprobe,
            model_dir=model_dir,
            model_data_dir=model_data_dir,
            signature=TopazSignature("Valid", "CN=Topaz Labs LLC", "7.0.0"),
            filter_available=True,
        )

    def test_discovers_configured_installation_and_rejects_invalid_signature(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "ffmpeg.exe").write_bytes(b"ffmpeg")
            (root / "ffprobe.exe").write_bytes(b"ffprobe")
            model_dir = root / "models"
            model_dir.mkdir()
            (model_dir / "tvai.tz").write_bytes(b"model")
            with (
                patch("app.topaz_video.candidate_topaz_model_dirs", return_value=[model_dir]),
                patch("app.topaz_video.candidate_topaz_model_data_dirs", return_value=[model_dir]),
            ):
                invalid = resolve_topaz_installation(
                    str(root),
                    signature_inspector=lambda _path: TopazSignature("HashMismatch", "CN=Topaz Labs LLC", "7.0.0"),
                    filter_probe=lambda _path: True,
                )
                valid = resolve_topaz_installation(
                    str(root),
                    signature_inspector=lambda _path: TopazSignature("Valid", "CN=Topaz Labs LLC", "7.0.0"),
                    filter_probe=lambda _path: True,
                )
        self.assertFalse(invalid.ready)
        self.assertIn("签名", invalid.error)
        self.assertTrue(valid.ready)

    def test_candidate_path_accepts_executable_or_directory(self):
        with patch.dict(os.environ, {"TOPAZ_VIDEO_AI_DIR": "D:/Topaz/ffmpeg.exe"}, clear=False):
            candidates = candidate_topaz_install_dirs()
        self.assertEqual(candidates[0], Path("D:/Topaz"))

    def test_current_topaz_install_and_model_paths_precede_legacy_paths(self):
        with patch.dict(os.environ, {"ProgramFiles": "D:/Program Files", "PROGRAMDATA": "C:/ProgramData"}, clear=False):
            installs = candidate_topaz_install_dirs()
            definitions = candidate_topaz_model_dirs()
        self.assertLess(installs.index(Path("D:/Program Files/Topaz Labs LLC/Topaz Video")),
                        installs.index(Path("D:/Program Files/Topaz Labs LLC/Topaz Video AI")))
        self.assertLess(definitions.index(Path("C:/ProgramData/Topaz Labs LLC/Topaz Video/models")),
                        definitions.index(Path("C:/ProgramData/Topaz Labs LLC/Topaz Video AI/models")))

    @unittest.skipUnless(os.name == "nt", "Win32 本机磁盘枚举")
    def test_auto_detection_excludes_network_and_unavailable_drive_letters(self):
        from ctypes import windll
        from string import ascii_uppercase

        types = {"C": 3, "E": 2, "Q": 4, "Y": 1}
        mask = sum(1 << ascii_uppercase.index(drive) for drive in types)
        with (
            patch.object(windll.kernel32, "GetLogicalDrives", return_value=mask),
            patch.object(windll.kernel32, "GetDriveTypeW", side_effect=lambda drive: types[drive[0]]),
            patch.object(Path, "exists", side_effect=AssertionError("自动发现不打开卷根路径")),
        ):
            candidates = candidate_topaz_install_dirs()
        self.assertIn(Path("C:/Program Files") / "Topaz Labs LLC/Topaz Video", candidates)
        self.assertIn(Path("E:/Program Files") / "Topaz Labs LLC/Topaz Video", candidates)
        self.assertFalse(any(path.drive in {"Q:", "Y:"} for path in candidates))

    def test_model_data_uses_current_registry_path_before_definition_fallback(self):
        with (
            patch.dict(os.environ, {"TVAI_MODEL_DATA_DIR": ""}, clear=False),
            patch("app.topaz_video.registry_topaz_model_data_dir", return_value=Path("D:/Topaz/models")),
        ):
            candidates = candidate_topaz_model_data_dirs()
        self.assertEqual(candidates[0], Path("D:/Topaz/models"))

    def test_filter_probe_uses_argument_array_without_shell(self):
        def runner(args, **kwargs):
            self.assertEqual(args[-2:], ["-hide_banner", "-filters"])
            self.assertNotIn("shell", kwargs)
            return subprocess.CompletedProcess(args, 0, " T. tvai_up V->V", "")

        self.assertTrue(topaz_filter_available(Path("D:/Topaz/ffmpeg.exe"), runner=runner))

    def test_signature_inspection_passes_path_through_child_environment(self):
        payload = json.dumps({"Status": "Valid", "Signer": "CN=Topaz Labs LLC", "Version": "7.0.0"})
        completed = subprocess.CompletedProcess([], 0, payload, "")
        with (
            patch("app.topaz_video.os.name", "nt"),
            patch("app.topaz_video.shutil.which", return_value="powershell.exe"),
            patch("app.topaz_video.subprocess.run", return_value=completed) as run,
        ):
            signature = inspect_authenticode(Path("D:/Topaz/ffmpeg.exe"))
        self.assertTrue(signature.valid)
        self.assertEqual(
            os.path.normcase(run.call_args.kwargs["env"]["MINIMAX_TOPAZ_SIGNATURE_TARGET"]),
            os.path.normcase(str(Path("D:/Topaz/ffmpeg.exe"))),
        )

    def test_available_models_filters_non_upscale_definitions_and_prefers_proteus(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for name in ("prob-4.json", "amq-13.json", "apo-8.json", "video-encoders.json"):
                (root / name).write_text("{}", encoding="utf-8")
            models = available_topaz_models(root)
        self.assertEqual({item["id"] for item in models}, {"prob-4", "amq-13"})
        self.assertEqual(preferred_topaz_model(models), "prob-4")

    def test_resolves_landscape_vertical_and_scaled_targets(self):
        self.assertEqual(resolve_target_dimensions(1280, 720, "2x"), (2560, 1440))
        self.assertEqual(resolve_target_dimensions(1920, 1080, "2160p"), (3840, 2160))
        self.assertEqual(resolve_target_dimensions(1080, 1920, "1440p"), (1440, 2560))

    def test_advanced_filter_contains_validated_topaz_parameters(self):
        settings = TopazUpscaleSettings(
            model="prob-4",
            target="2160p",
            output_width=3840,
            output_height=2160,
            noise=0.25,
            details=0.1,
            pre_noise=0.02,
            device="0",
            vram=0.8,
        )
        expression = topaz_filter_expression(settings)
        self.assertIn("tvai_up=model=prob-4:scale=0:w=3840:h=2160", expression)
        self.assertIn(":noise=0.25:details=0.1:", expression)
        self.assertIn(":prenoise=0.02:", expression)
        self.assertIn(":kcolor=1", expression)
        self.assertIn(":device=0:vram=0.8:", expression)

    def test_invalid_advanced_values_are_rejected(self):
        with self.assertRaises(TopazVideoError):
            TopazUpscaleSettings(noise=2).validated()
        with self.assertRaises(TopazVideoError):
            TopazUpscaleSettings(device="0;calc.exe").validated()
        with self.assertRaises(TopazVideoError):
            TopazUpscaleSettings(encoder="custom").validated()
        with self.assertRaises(TopazVideoError):
            TopazUpscaleSettings(encoder="libx264").validated()

    def test_grain_dictionary_preserves_nested_separator_and_full_strength_range(self):
        expression = topaz_filter_expression(TopazUpscaleSettings(
            grain=0.8, grain_type="grey", grain_sigma=0.4,
        ))
        self.assertIn(":grain=0.8:", expression)
        self.assertIn(":parameters='grain_type=grey\\:grain_sigma=0.4'", expression)
        # 默认命令继续让 Topaz 自行选择颗粒类型。
        self.assertNotIn(":parameters=", topaz_filter_expression(TopazUpscaleSettings()))

    def test_auto_encoder_uses_hevc_for_dimensions_above_h264_limit(self):
        self.assertEqual(
            resolve_topaz_output_encoder(
                TopazUpscaleSettings(encoder="auto", output_width=3840, output_height=2160)
            ),
            "h264_nvenc",
        )
        self.assertEqual(
            resolve_topaz_output_encoder(
                TopazUpscaleSettings(encoder="auto", output_width=7680, output_height=4320)
            ),
            "hevc_nvenc",
        )
        with self.assertRaisesRegex(TopazVideoError, "4096"):
            resolve_topaz_output_encoder(
                TopazUpscaleSettings(encoder="h264_nvenc", output_width=7680, output_height=4320)
            )

    def test_ffmpeg_error_hides_repeated_colorspace_warnings(self):
        message = humanize_topaz_ffmpeg_error(
            [
                "No accelerated colorspace conversion found from yuv420p to rgb48le.",
                "[h264_nvenc] Width 7680 exceeds 4096",
                "Error while opening encoder",
            ],
            encoder="h264_nvenc",
            output_width=7680,
            output_height=4320,
        )
        self.assertIn("7680×4320", message)
        self.assertIn("4096", message)
        self.assertNotIn("colorspace", message)

    def test_builds_safe_command_with_audio_and_progress(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            installation = self.ready_installation(root)
            source = root / "input clip.mp4"
            source.write_bytes(b"video")
            output = root / "output clip.mp4"
            settings = TopazUpscaleSettings(model="prob-4", target="2x", quality="high")
            command = build_topaz_upscale_command(
                installation,
                source,
                output,
                settings,
                available_models=["prob-4"],
            )
        self.assertEqual(command[0], str(installation.ffmpeg_path))
        self.assertIn(str(source), command)
        filter_argument = command[command.index("-vf") + 1]
        self.assertIn("tvai_up=model=prob-4:scale=2", filter_argument)
        self.assertIn("-progress", command)
        self.assertIn("-c:a", command)
        self.assertNotIn("shell", command)

    def test_child_environment_does_not_mutate_process_environment(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            installation = self.ready_installation(Path(temp_dir))
            before = os.environ.get("TVAI_MODEL_DIR")
            child = topaz_child_environment(installation)
        self.assertEqual(child["TVAI_MODEL_DIR"], str(installation.model_dir))
        self.assertEqual(os.environ.get("TVAI_MODEL_DIR"), before)

    def test_parses_ffprobe_and_ffmpeg_progress(self):
        metadata = parse_ffprobe_video(
            json.dumps(
                {
                    "streams": [{"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080}],
                    "format": {"duration": "10.0"},
                }
            )
        )
        progress = parse_ffmpeg_progress(
            ["frame=150", "fps=30", "out_time_us=5000000", "speed=0.5x", "progress=continue"],
            metadata["duration"],
        )
        self.assertEqual(metadata["width"], 1920)
        self.assertEqual(progress["progress"], 0.5)
        self.assertEqual(progress["frame"], 150)

    def test_progress_tolerates_na_numeric_fields(self):
        progress = parse_ffmpeg_progress(
            [
                "frame=N/A",
                "fps=N/A",
                "out_time_us=N/A",
                "out_time_ms=2500000",
                "speed=N/A",
                "progress=continue",
            ],
            10.0,
        )
        self.assertEqual(progress["frame"], 0)
        self.assertEqual(progress["fps"], 0.0)
        self.assertEqual(progress["processed_seconds"], 2.5)
        self.assertEqual(progress["progress"], 0.25)

        completed = parse_ffmpeg_progress(
            ["frame=N/A", "out_time_us=N/A", "progress=end"],
            10.0,
        )
        self.assertEqual(completed["progress"], 1.0)

    def test_ffprobe_uses_format_duration_when_stream_duration_is_na(self):
        metadata = parse_ffprobe_video(
            json.dumps(
                {
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1056,
                            "height": 608,
                            "duration": "N/A",
                        }
                    ],
                    "format": {"duration": "4.458333"},
                }
            )
        )
        self.assertEqual(metadata["duration"], 4.458333)


if __name__ == "__main__":
    unittest.main()
