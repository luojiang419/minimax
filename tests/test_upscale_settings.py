"""覆盖设置持久化、路径错误、模型隔离及 Topaz 失败清理。"""
import io
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from app.topaz_upscale import run_topaz_upscale
from app.topaz_video import (
    TopazInstallation,
    TopazSignature,
    available_topaz_models,
    resolve_topaz_installation,
)
from app.upscale_settings import (
    DEFAULTS,
    inspect_upscale_settings,
    load_upscale_settings,
    save_upscale_settings,
)
from app.upscale_task import upscale_saved_video


@pytest.fixture
def installation(tmp_path):
    definitions = tmp_path / 'models'
    definitions.mkdir()
    (definitions / 'tvai.tz').write_bytes(b'definitions')
    (definitions / 'prob-4.json').write_text('{}')
    return TopazInstallation(tmp_path, tmp_path / 'ffmpeg.exe', tmp_path / 'ffprobe.exe',
                             definitions, definitions, TopazSignature('Valid', 'Topaz Labs LLC', '1.7.1'), True)


def test_settings_defaults_atomic_replace_and_invalid_input(tmp_path):
    assert load_upscale_settings(tmp_path) == DEFAULTS
    for model in ('prob-3', 'amq-13'):
        save_upscale_settings({**DEFAULTS, 'topaz_model': model}, tmp_path)
        assert load_upscale_settings(tmp_path)['topaz_model'] == model
    before = (tmp_path / 'config/upscale-settings.json').read_bytes()
    with pytest.raises(ValueError):
        save_upscale_settings({'engine': 'other'}, tmp_path)
    assert (tmp_path / 'config/upscale-settings.json').read_bytes() == before
    assert not list((tmp_path / 'config').glob('*.tmp'))


def test_save_topaz_validates_and_canonicalizes_path(tmp_path, installation):
    with patch('app.topaz_video.resolve_topaz_installation', return_value=installation):
        saved = save_upscale_settings({**DEFAULTS, 'engine': 'topaz'}, tmp_path)
        assert saved['topaz_path'] == str(installation.install_dir)
        assert load_upscale_settings(tmp_path) == saved
        with pytest.raises(RuntimeError, match='不存在模型'):
            save_upscale_settings({**saved, 'topaz_model': 'slp-26'}, tmp_path)
        assert load_upscale_settings(tmp_path) == saved


def test_explicit_missing_installation_does_not_fall_back(tmp_path):
    other = tmp_path / 'other'
    other.mkdir()
    for filename in ('ffmpeg.exe', 'ffprobe.exe'):
        (other / filename).write_bytes(b'exe')
    with patch('app.topaz_video.candidate_topaz_install_dirs', return_value=[tmp_path / 'missing', other]):
        resolved = resolve_topaz_installation(str(tmp_path / 'missing'))
    assert not resolved.ready and resolved.install_dir is None


def test_neuroserver_disabled_and_broken_definitions_not_offered(tmp_path, installation):
    for model, content in [('prob-99', '{"isNeuroserverModel": true}'), ('rhea-99', '{"enabled":0}'),
                           ('ahq-99', 'broken'), ('slp-2.6', '{"isNeuroserverModel":true}')]:
        (installation.model_dir / f'{model}.json').write_text(content)
    assert [m['id'] for m in available_topaz_models(installation.model_dir)] == ['prob-4']
    (installation.model_dir / 'slp-2.5.json').write_text(json.dumps({'isNeuroserverModel': True, 'version': 'slp26.zip'}))
    with patch('app.topaz_video.resolve_topaz_installation', return_value=installation):
        status = inspect_upscale_settings(root=tmp_path)
    assert status['starlight']['detected'] and not status['starlight']['supported']


def test_topaz_history_avoids_aux_runtime_and_model_outputs_do_not_collide(tmp_path):
    folder = tmp_path / 'outputs/web'
    folder.mkdir(parents=True)
    (folder / 'clip.mp4').write_bytes(b'original')

    def render(_source, target, settings, **_kwargs):
        target.write_bytes(settings['topaz_model'].encode())

    with patch('app.topaz_upscale.run_topaz_upscale', side_effect=render) as run, \
         patch('app.upscale_task.prepare_auxiliary') as prepare:
        a = upscale_saved_video('clip.mp4', root=tmp_path, settings={**DEFAULTS, 'engine': 'topaz'})
        assert upscale_saved_video('clip.mp4', root=tmp_path, settings={**DEFAULTS, 'engine': 'topaz'}) == a
        b = upscale_saved_video('clip.mp4', root=tmp_path, settings={**DEFAULTS, 'engine': 'topaz', 'topaz_model': 'amq-13'})
    assert a.name == 'clip-topaz-prob-4-2x.mp4'
    assert b.name == 'clip-topaz-amq-13-2x.mp4'
    assert a.read_bytes() == b'prob-4' and b.read_bytes() == b'amq-13'
    assert (folder / 'clip.mp4').read_bytes() == b'original'
    assert run.call_count == 2
    prepare.assert_not_called()


@pytest.mark.parametrize('returncode,bad_dimensions', [(1, False), (0, True), (0, False)])
def test_topaz_checks_output_and_cleans_partial_files(tmp_path, installation, returncode, bad_dimensions):
    source, target = tmp_path / 'source.mp4', tmp_path / 'result.mp4'
    source.write_bytes(b'original')
    process = Mock(stdout=io.StringIO('frame=15\nout_time_us=3000000\nprogress=end\n'))
    process.wait.return_value = returncode
    process.poll.return_value = returncode

    def spawn(command, **kwargs):
        assert command[0] == str(installation.ffmpeg_path)
        assert kwargs['cwd'] == installation.install_dir
        assert kwargs['env']['TVAI_MODEL_DATA_DIR'] == str(installation.model_data_dir)
        assert kwargs.get('shell') is not True
        Path(command[-1]).write_bytes(b'rendered')
        return process

    info = {'width': 640, 'height': 360, 'duration': 3}
    output_info = {**info, 'width': 640 if bad_dimensions else 1280, 'height': 720}
    with patch('app.topaz_upscale.resolve_topaz_installation', return_value=installation), \
         patch('app.topaz_upscale.probe_video', side_effect=[info, output_info]), \
         patch('app.topaz_upscale.subprocess.Popen', side_effect=spawn):
        if returncode or bad_dimensions:
            with pytest.raises(RuntimeError):
                run_topaz_upscale(source, target, {**DEFAULTS, 'engine': 'topaz'})
            assert not target.exists()
        else:
            result = run_topaz_upscale(source, target, {**DEFAULTS, 'engine': 'topaz'})
            assert result['model'] == 'prob-4' and target.read_bytes() == b'rendered'
    assert source.read_bytes() == b'original'
    assert not list(tmp_path.glob('*partial*'))


def test_clone_worker_routes_topaz_before_importing_cuda(tmp_path):
    from app.clone_worker import upscale
    task = {'source': str(tmp_path / 'source.mp4'), 'output': str(tmp_path / 'target.mp4'),
            'upscale_settings': {**DEFAULTS, 'engine': 'topaz'}}
    with patch('app.topaz_upscale.run_topaz_upscale', return_value={'engine': 'topaz'}) as run:
        assert upscale(task) == {'engine': 'topaz'}
    assert run.call_args.args[2] == task['upscale_settings']


def test_topaz_rejects_overwriting_source(tmp_path):
    source = tmp_path / 'source.mp4'
    source.write_bytes(b'original')
    with pytest.raises(ValueError, match='覆盖输入'):
        run_topaz_upscale(source, source, {**DEFAULTS, 'engine': 'topaz'})
    assert source.read_bytes() == b'original'
