"""Real FFmpeg coverage for the clone comparison export."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app.clone_compare_export import ComparisonView, _font_path, _labels_filter, _upscale_scheme, export_comparison


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg unavailable")
def test_export_comparison_tiles_videos_and_keeps_generated_audio(tmp_path: Path):
    ffmpeg, ffprobe = Path(shutil.which("ffmpeg")), Path(shutil.which("ffprobe"))
    try:
        _font_path()
    except RuntimeError:
        pytest.skip("Chinese font unavailable")
    source, generated, destination = (tmp_path / name for name in ("source.mp4", "generated.mp4", "comparison.mp4"))
    subprocess.run([str(ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=320x180:d=0.5",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source)], check=True)
    subprocess.run([str(ffmpeg), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=1.2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(generated)], check=True)
    assert export_comparison(source, generated, destination, ffmpeg, ffprobe) == destination
    data = json.loads(subprocess.check_output([str(ffprobe), "-v", "error", "-show_streams", "-of", "json", str(destination)]))
    streams = data["streams"]
    video = next(stream for stream in streams if stream["codec_type"] == "video")
    assert (video["width"], video["height"]) == (640, 180)
    assert any(stream["codec_type"] == "audio" for stream in streams)
    frame = tmp_path / "frame.png"
    subprocess.run([str(ffmpeg), "-v", "error", "-y", "-ss", "0.7", "-i", str(destination),
                    "-frames:v", "1", str(frame)], check=True)
    with Image.open(frame).convert("RGB") as image:
        assert image.getpixel((100, 100))[0] > 150  # original remains visible after its short input ends
        assert image.getpixel((540, 100))[2] > 120  # generated video occupies the right panel
        assert all(sum(image.getpixel((319, y))) > 300 for y in (30, 90, 150))
        assert max(image.getpixel((242, 16))) < 100  # left title background, beside divider
        assert max(image.getpixel((335, 16))) < 100  # right title background, beside divider
    assert not list(tmp_path.glob(".*.tmp.mp4"))


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg unavailable")
def test_export_uses_zoom_and_pan_on_both_panels(tmp_path: Path):
    ffmpeg, ffprobe = Path(shutil.which("ffmpeg")), Path(shutil.which("ffprobe"))
    try:
        _font_path()
    except RuntimeError:
        pytest.skip("Chinese font unavailable")
    video = tmp_path / "video-dlss5-4x.mp4"
    subprocess.run([str(ffmpeg), "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x180:d=0.25",
                    "-vf", "drawbox=x=136:y=76:w=48:h=28:color=lime:t=fill", "-c:v", "libx264",
                    str(video)], check=True)

    def frame(scale, x=0):
        destination, still = tmp_path / "comparison.mp4", tmp_path / "frame.png"
        export_comparison(video, video, destination, ffmpeg, ffprobe,
                          view=ComparisonView(scale=scale, x=x), upscale_only=True)
        subprocess.run([str(ffmpeg), "-v", "error", "-y", "-i", str(destination), "-frames:v", "1", str(still)], check=True)
        with Image.open(still) as image:
            return image.convert("RGB")

    for scale in (1, 2, 4, 6, 8):
        image = frame(scale)
        assert image.size == (640, 180)
        for offset in (0, 320):
            assert image.getpixel((offset + min(315, 160 + 22 * scale), 90))[1] > 130
            if scale < 6:
                assert image.getpixel((offset + 160 + 27 * scale, 90))[0] > 130
    image = frame(4, .5)
    for offset in (0, 320):
        assert image.getpixel((offset + 160, 90))[0] > 130
    assert "text=原片 · 未超分" in _labels_filter(320, 180, True, True, _upscale_scheme(video))
    assert "text=生成视频 · 超分 · DLSS 5" in _labels_filter(320, 180, False, True, _upscale_scheme(video))
