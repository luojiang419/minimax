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
from app.topaz_parameters import TOPAZ_PARAMETER_DEFAULTS, validate_topaz_parameters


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
    assert DEFAULTS['auto_upscale'] is False
    for model in ('prob-3', 'amq-13'):
        save_upscale_settings({**DEFAULTS, 'topaz_model': model}, tmp_path)
        assert load_upscale_settings(tmp_path)['topaz_model'] == model
    before = (tmp_path / 'config/upscale-settings.json').read_bytes()
    with pytest.raises(ValueError):
        save_upscale_settings({'engine': 'other'}, tmp_path)
    with pytest.raises(ValueError, match='自动超分开关'):
        save_upscale_settings({'auto_upscale': 'false'}, tmp_path)
    assert (tmp_path / 'config/upscale-settings.json').read_bytes() == before
    assert not list((tmp_path / 'config').glob('*.tmp'))


def test_dlss_scale_migrates_and_validates_settings(tmp_path):
    from app.upscale_settings import validate_upscale_settings

    assert validate_upscale_settings({'engine': 'dlss'})['dlss_scale'] == 2
    with patch('app.dlss_upscale.inspect_dlss', return_value={'installed': True}):
        for value in (1.25, 1.67, 4):
            save_upscale_settings({'engine': 'dlss', 'dlss_scale': value}, tmp_path)
            assert load_upscale_settings(tmp_path)['dlss_scale'] == value
    with patch('app.dlss_upscale.inspect_dlss', return_value={'installed': False, 'can_prepare': True}):
        assert save_upscale_settings({'engine': 'dlss', 'dlss_scale': 4}, tmp_path)['dlss_scale'] == 4
    for value in (None, True, '2', 1.24, 1.999, 4.01, float('nan')):
        with pytest.raises(ValueError, match='DLSS 放大倍数'):
            validate_upscale_settings({'engine': 'dlss', 'dlss_scale': value})


def test_topaz_parameters_migrate_old_config_and_round_trip(tmp_path, installation):
    config = tmp_path / 'config/upscale-settings.json'
    config.parent.mkdir()
    config.write_text(json.dumps({'engine': 'topaz', 'topaz_path': '', 'topaz_model': 'prob-4'}))
    assert load_upscale_settings(tmp_path)['topaz_parameters'] == TOPAZ_PARAMETER_DEFAULTS
    assert load_upscale_settings(tmp_path)['auto_upscale'] is False
    parameters = {'noise': 0.35, 'details': -0.2, 'grain': 0.8, 'grain_type': 'grey',
                  'grain_sigma': 0.3, 'download_models': False, 'encoder': 'hevc_nvenc',
                  'audio_mode': 'copy', 'device': '0.1', 'instances': 2}
    with patch('app.topaz_video.resolve_topaz_installation', return_value=installation):
        saved = save_upscale_settings({**DEFAULTS, 'engine': 'topaz', 'topaz_parameters': parameters}, tmp_path)
    assert saved == load_upscale_settings(tmp_path)
    assert saved['topaz_parameters'] == {**TOPAZ_PARAMETER_DEFAULTS, **parameters}
    # 返回配置中的可变对象不能污染默认值。
    saved['topaz_parameters']['noise'] = 1
    assert DEFAULTS['topaz_parameters']['noise'] == 0


@pytest.mark.parametrize('parameters', [
    None, [], {'noise': 1.01}, {'grain': -0.1}, {'grain': 1.1}, {'grain_sigma': float('nan')},
    {'estimate': 1.5}, {'instances': True}, {'audio_bitrate_kbps': 320.5}, {'vram': float('inf')},
    {'noise': '0.5'}, {'download_models': 'false'}, {'device': '0;calc.exe'}, {'grain_type': 'invalid'},
    {'encoder': 'libx264'}, {'output_width': 4096}, {'unknown': 0},
])
def test_invalid_topaz_parameters_leave_config_unchanged(tmp_path, parameters):
    save_upscale_settings(DEFAULTS, tmp_path)
    config = tmp_path / 'config/upscale-settings.json'
    before = config.read_bytes()
    with pytest.raises((TypeError, ValueError, RuntimeError)):
        save_upscale_settings({**DEFAULTS, 'topaz_parameters': parameters}, tmp_path)
    assert config.read_bytes() == before


def test_each_topaz_parameter_validates_boundaries():
    from app.topaz_parameters import TOPAZ_PARAMETER_FIELDS
    for field in TOPAZ_PARAMETER_FIELDS:
        if field['type'] == 'number':
            for value in (field['min'], field['max']):
                assert validate_topaz_parameters({field['key']: value})[field['key']] == value


def test_browser_api_exposes_chinese_schema_and_saves_parameters(tmp_path, installation):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.browser_workbench import install_routes

    app = FastAPI()
    install_routes(app, root=tmp_path)
    with patch('app.topaz_video.resolve_topaz_installation', return_value=installation), \
         TestClient(app, client=('127.0.0.1', 12345)) as client:
        url = '/api/workbench/command/'
        response = client.post(url + 'get_upscale_settings', json={})
        assert response.status_code == 200
        data = response.json()
        assert any(field['label'] == '降噪' for field in data['parameter_fields'])
        response = client.post(url + 'save_upscale_settings', json={'settings': {
            **data['settings'], 'engine': 'topaz', 'auto_upscale': True, 'topaz_parameters': {'noise': 0.45},
        }})
        assert response.status_code == 200, response.text
        assert response.json()['settings']['topaz_parameters']['noise'] == 0.45
        assert load_upscale_settings(tmp_path)['auto_upscale'] is True
        assert client.post(url + 'get_upscale_settings', json={}).json()['settings'] == load_upscale_settings(tmp_path)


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


@patch('app.comfy_client.ComfyClient.probe', return_value={'ready': False, 'state': 'offline'})
def test_topaz_history_avoids_aux_runtime_and_model_outputs_do_not_collide(_probe, tmp_path):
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
        expression = command[command.index('-vf') + 1]
        assert ':noise=0.35:' in expression
        assert ':device=0:vram=0.8:instances=2:download=0:kcolor=0' in expression
        assert command[command.index('-c:v') + 1] == 'hevc_nvenc'
        assert '-an' in command
        Path(command[-1]).write_bytes(b'rendered')
        return process

    info = {'width': 640, 'height': 360, 'duration': 3}
    output_info = {**info, 'width': 640 if bad_dimensions else 1280, 'height': 720}
    settings = {**DEFAULTS, 'engine': 'topaz', 'topaz_parameters': {
        'noise': 0.35, 'device': '0', 'vram': 0.8, 'instances': 2,
        'download_models': False, 'color_correction': False, 'encoder': 'hevc_nvenc', 'audio_mode': 'none',
    }}
    with patch('app.topaz_upscale.resolve_topaz_installation', return_value=installation), \
         patch('app.topaz_upscale.probe_video', side_effect=[info, output_info]), \
         patch('app.topaz_upscale.subprocess.Popen', side_effect=spawn):
        if returncode or bad_dimensions:
            with pytest.raises(RuntimeError):
                run_topaz_upscale(source, target, settings)
            assert not target.exists()
        else:
            result = run_topaz_upscale(source, target, settings)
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


@pytest.mark.parametrize('engine', ['realesrgan','dlss','topaz'])
def test_execution_settings_only_skips_topaz_and_dlss_discovery(tmp_path, engine):
    from app.browser_settings import execute

    config = tmp_path / 'config'
    config.mkdir()
    (config / 'upscale-settings.json').write_text(json.dumps({'engine':engine}), encoding='utf-8')
    denied = OSError(13, '用户名或密码不正确。', 'Q:/', 1326)
    with patch('app.browser_settings.inspect_upscale_settings', side_effect=denied) as inspect:
        assert execute('get_upscale_settings', {'settingsOnly':True}, tmp_path) == {'settings':{'engine':engine}}
    inspect.assert_not_called()
