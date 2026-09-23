from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from app.video_names import promote_generated_video, reserve_video_name


def test_sequence_is_shared_and_increases_under_concurrency(tmp_path):
    moment = datetime(2026, 9, 23, 22, 0, 1)
    with ThreadPoolExecutor(max_workers=8) as pool:
        names = list(pool.map(lambda _: reserve_video_name(tmp_path, now=moment), range(12)))
    assert len(set(names)) == 12
    assert sorted(names) == [f"{n:06d}-LWai-20260923-220001.mp4" for n in range(1, 13)]
    (tmp_path / "000020-LWai-20260923-220001-2x.mp4").write_bytes(b"upscaled")
    assert reserve_video_name(tmp_path, now=moment) == "000021-LWai-20260923-220001.mp4"


def test_promote_replaces_temporary_generator_name(tmp_path):
    source = tmp_path / "comfy-uuid.mp4"
    source.write_bytes(b"video")
    target = promote_generated_video(source, tmp_path)
    assert target.read_bytes() == b"video"
    assert not source.exists()
