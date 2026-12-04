from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from app.video_names import promote_generated_video, reserve_video_name


def test_sequence_is_shared_and_increases_under_concurrency(tmp_path):
    moment = datetime(2026, 9, 23, 22, 0, 1)
    with ThreadPoolExecutor(max_workers=8) as pool:
        names = list(pool.map(lambda _: reserve_video_name(tmp_path, now=moment), range(12)))
    assert len(set(names)) == 12
    assert sorted(names) == [f"H3-20260923-220001-{n:03d}.mp4" for n in range(1, 13)]
    (tmp_path / "000020-LWai-20260923-220001-2x.mp4").write_bytes(b"upscaled")
    (tmp_path / "优云H3-000024-LWai-20260923-220001.mp4").write_bytes(b"cloud")
    assert reserve_video_name(tmp_path, now=moment) == "H3-20260923-220001-025.mp4"
    (tmp_path / "本地H3-000028-LWai-20260923-220001-2x.mp4").write_bytes(b"upscaled")
    assert reserve_video_name(tmp_path, now=moment) == "H3-20260923-220001-029.mp4"
    (tmp_path / "本地H3-000035-LWai-20260923-220001-topaz-prob-4-2x.mp4").write_bytes(b"topaz")
    assert reserve_video_name(tmp_path, now=moment) == "H3-20260923-220001-036.mp4"
    (tmp_path / "H3-20260923-220001-050-cloud-dlss5-2x.mp4").write_bytes(b"upscaled")
    assert reserve_video_name(tmp_path, now=moment) == "H3-20260923-220001-051.mp4"


def test_sequence_expands_after_three_digits(tmp_path):
    moment = datetime(2026, 9, 23, 22, 0, 1)
    (tmp_path / ".lwai-sequence").write_text("999", encoding="ascii")
    assert reserve_video_name(tmp_path, now=moment) == "H3-20260923-220001-1000.mp4"


def test_promote_replaces_temporary_generator_name(tmp_path):
    source = tmp_path / "comfy-uuid.mp4"
    source.write_bytes(b"video")
    target = promote_generated_video(source, tmp_path)
    assert target.read_bytes() == b"video"
    assert not source.exists()
