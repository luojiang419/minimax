import base64
import json
import shutil
from pathlib import Path

import pytest

from app import adult_video_access as access, browser_settings, config
from app.external_models import apply_models
from app.workflow_center import Center
from app.workflow_prompt_resources import for_request, resource_content


def test_signed_authorization_is_bound_to_device_and_checked_on_every_read(tmp_path, monkeypatch):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    monkeypatch.setattr(access, 'PUBLIC_MODULUS', key.public_key().public_numbers().n)
    device = 'a' * 64
    signature = key.sign(access.PURPOSE + device.encode(), padding.PKCS1v15(), hashes.SHA256())
    assert access.verify(device, signature)
    assert not access.verify('b' * 64, signature)
    assert not access.verify(device, signature[:-1] + bytes([signature[-1] ^ 1]))
    if access.os.name != 'nt':
        assert not access.unlocked()
        return
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(access, 'device_code', lambda: device)
    token = tmp_path / access.LICENSE_PATH
    assert not access.unlocked()
    token.parent.mkdir(parents=True)
    token.write_bytes(base64.b64encode(signature))
    assert access.unlocked()
    token.write_bytes(token.read_bytes() + b'!')
    assert not access.unlocked()


def test_locked_saved_workflows_and_resources_do_not_leak_or_resolve(tmp_path, monkeypatch):
    monkeypatch.setattr(access, 'unlocked', lambda: False)
    project = Path(__file__).resolve().parents[1]
    (tmp_path / 'scripts').mkdir()
    shutil.copyfile(project / 'scripts/workflow-model-catalog.json', tmp_path / 'scripts/workflow-model-catalog.json')
    shutil.copytree(project / 'app/workflow_resources', tmp_path / 'app/workflow_resources')
    center = Center(tmp_path, model_root=tmp_path / 'models')
    catalog = center.catalog()
    mystic = next(w for w in catalog['presets'] if w['id'] == 'mystic-fl-flow')
    alias = 'local-mystic'
    filename = 'MysticXXX_MMH3-V5.safetensors'

    def add_old_settings(data):
        data['resources'][alias] = {'filename': filename, 'path': str(tmp_path / filename)}
        data['workflows'].append({**mystic, 'id': 'custom-old', 'loras': [{'id': alias}]})
        data['defaults']['视频'] = 'custom-old'
        data['legacy_imported'] = True

    center.change(add_old_settings)
    choices = center.choices()
    ids = {w['id'] for w in choices['workflows']}
    assert 'h3-default' in ids and 'custom-old' not in ids
    assert choices['defaults']['视频'] == '' and center.resolve('', '视频') is None
    assert not ids.intersection(access.WORKFLOW_IDS)
    resources = {item['id'] for item in center.state(overview=True)['resources']}
    assert 'zitmystic' in resources and alias not in resources
    assert not resources.intersection(access.RESOURCE_IDS)
    for id in (*access.WORKFLOW_IDS, 'custom-old'):
        with pytest.raises(ValueError, match=access.LOCKED_MESSAGE):
            center.resolve(id, '视频', prepare_missing=True)
        with pytest.raises(ValueError, match=access.LOCKED_MESSAGE):
            for_request({'workflow_id': id}, root=tmp_path)
    with pytest.raises(ValueError, match='资源不存在'):
        center.start('mystic-fl', spawn=False)
    with pytest.raises(ValueError, match=access.LOCKED_MESSAGE):
        resource_content('workflow-mystic-fl', root=tmp_path)
    assert center.load()['defaults']['视频'] == 'custom-old'

    monkeypatch.setattr(access, 'unlocked', lambda: True)
    choices = center.choices()
    assert access.WORKFLOW_IDS <= {w['id'] for w in choices['workflows']}
    assert choices['defaults']['视频'] == 'custom-old'
    for id, mode, resource in (('mystic-fl-flow', 'keyframes', 'mystic-fl'), ('mystic-ref-flow', 'references', 'mystic-ref')):
        resolved = center.resolve(id, '视频', mode=mode, prepare_missing=True)
        assert resource in resolved['settings']['pending_workflow_resources']
        assert resolved['settings']['workflow_id'] == id


def test_legacy_configuration_cannot_turn_on_restricted_models(tmp_path, monkeypatch):
    monkeypatch.setattr(access, 'unlocked', lambda: False)
    monkeypatch.setenv('MINIMAX_NSFW_ENABLED', 'true')
    monkeypatch.setenv('MINIMAX_NSFW_PROFILE', 'naughtytimes')
    settings = tmp_path / 'control-panel-settings.json'
    settings.write_text(json.dumps({'nsfw_enabled': True, 'nsfw_profile': 'naughtytimes'}))
    assert not config.nsfw_enabled(settings)
    assert config.nsfw_profile(settings) == config.DEFAULT_NSFW_PROFILE
    with pytest.raises(ValueError, match=access.LOCKED_MESSAGE):
        browser_settings.execute('set_nsfw_enabled', {'enabled': True}, tmp_path)
    with pytest.raises(ValueError, match=access.LOCKED_MESSAGE):
        apply_models({}, 'h3', tmp_path, settings={'loras': [{'path': 'C:/models/MysticXXX_MMH3-V5.safetensors'}]})
