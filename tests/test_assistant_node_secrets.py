import json
from unittest.mock import patch

import pytest

from app.assistant_secrets import open_node_key, seal_node_key
from app.prompt_optimizer import _decrypt_assistant_key, load_assistant_providers


def test_node_key_roundtrip_persists_without_plaintext_in_shared_configuration(tmp_path):
    secret = 'private-assistant-key-for-test'
    encrypted = seal_node_key(secret, tmp_path)
    assert encrypted.startswith('node:v1:') and secret not in encrypted
    assert open_node_key(encrypted, tmp_path) == secret
    assert seal_node_key(secret, tmp_path) != encrypted
    with patch('app.prompt_optimizer.ROOT', tmp_path):
        assert _decrypt_assistant_key(encrypted) == secret
    path = tmp_path / 'providers.json'
    path.write_text(json.dumps([{'id': 'node-assistant', 'name': 'A01', 'baseUrl': 'https://api.example.com/v1',
        'defaultModel': 'vision-model', 'apiType': 'OpenAI Responses API', 'encryptedKey': encrypted}]), encoding='utf-8')
    assert load_assistant_providers(path)[0]['encryptedKey'] == encrypted
    assert secret not in path.read_text()


def test_wrong_or_missing_master_key_fails_without_disclosing_secret(tmp_path):
    secret = 'private-assistant-key-for-test'
    encrypted = seal_node_key(secret, tmp_path)
    other = tmp_path / 'other-node'
    seal_node_key('another-key', other)
    for root in [other, tmp_path / 'missing-node']:
        with pytest.raises(RuntimeError) as error:
            open_node_key(encrypted, root)
        assert secret not in str(error.value) and encrypted not in str(error.value)
