from pathlib import Path
from unittest.mock import patch

import pytest

from app.upscale_task import upscale_metadata, upscale_saved_video


def test_upscale_keeps_original_and_uses_distinct_suffix(tmp_path: Path):
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    original = folder / "cloud-h3-abc.mp4"
    original.write_bytes(b"original")

    def render(task):
        Path(task["output"]).write_bytes(b"upscaled")

    with patch("app.upscale_task.prepare_auxiliary"), patch("app.clone_worker.upscale", side_effect=render) as worker:
        result = upscale_saved_video(original.name, root=tmp_path)
        assert upscale_saved_video(original.name, root=tmp_path) == result

    assert worker.call_count == 1
    assert original.read_bytes() == b"original"
    assert result.name == "cloud-h3-abc-2x.mp4"
    assert result.read_bytes() == b"upscaled"
    assert not (folder / "cloud-h3-abc-2x.partial.mp4").exists()


def test_processing_time_is_saved_and_reused_without_measuring_cache_hit(tmp_path: Path):
    folder = tmp_path / 'outputs/web'
    folder.mkdir(parents=True)
    (folder / 'clip.mp4').write_bytes(b'original')

    def render(task):
        Path(task['output']).write_bytes(b'upscaled')

    with patch('app.upscale_task.prepare_auxiliary'), patch('app.clone_worker.upscale', side_effect=render), \
            patch('app.upscale_task.perf_counter', side_effect=[100, 185.5]):
        output = upscale_saved_video('clip.mp4', root=tmp_path)
    assert upscale_metadata(output) == {'isUpscaleVariant': True, 'upscale_elapsed_seconds': 85.5}
    with patch('app.upscale_task.perf_counter', side_effect=AssertionError('cached output must keep its original time')):
        assert upscale_saved_video('clip.mp4', root=tmp_path) == output
    assert upscale_metadata(output)['upscale_elapsed_seconds'] == 85.5
    output.with_suffix('.upscale.json').write_text('{broken', encoding='utf-8')
    assert upscale_metadata(output) == {}
    output.with_suffix('.upscale.json').unlink()
    assert upscale_metadata(output) == {}


def test_upscale_rejects_outside_paths_and_processed_video(tmp_path: Path):
    with pytest.raises(ValueError):
        upscale_saved_video("../other.mp4", root=tmp_path)
    folder = tmp_path / "outputs/web"
    folder.mkdir(parents=True)
    (folder / "clip-2x.mp4").write_bytes(b"processed")
    with pytest.raises(ValueError):
        upscale_saved_video("clip-2x.mp4", root=tmp_path)
