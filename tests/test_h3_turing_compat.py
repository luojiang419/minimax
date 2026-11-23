"""完整兼容补丁幂等、未知源码及错误输出的写入保护。"""
import hashlib
from unittest.mock import patch

import pytest

from scripts import apply_h3_turing_compat as compat


def fixture(tmp_path):
    specs = {}
    for name in ['custom_nodes/H3-Optimizations/apply.py', 'custom_nodes/H3-Optimizations/kitchen_qkv.py']:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        before, after = b'value = 1\r\n', b'value = 2\r\n'
        target.write_bytes(before)
        specs[name] = {'before_sha256': hashlib.sha256(before).hexdigest(),
                       'after_sha256': hashlib.sha256(after).hexdigest(),
                       'edits': [{'before': 'value = 1\n', 'after': 'value = 2\n', 'count': 1}]}
    return specs


def test_compat_patch_is_idempotent_and_verifies_every_file(tmp_path):
    specs = fixture(tmp_path)
    with patch.object(compat, 'PATCHES', specs):
        result = compat.apply_compat(tmp_path)
        assert result == {name: spec['after_sha256'] for name, spec in specs.items()}
        assert compat.apply_compat(tmp_path) == result
        target = tmp_path / next(iter(specs))
        target.write_text('unknown user edits')
        with pytest.raises(ValueError, match='基线'):
            compat.apply_compat(tmp_path)
        with pytest.raises(ValueError, match='兼容补丁'):
            compat.validate_compat_source(tmp_path)


@pytest.mark.parametrize('fault', ['unknown_input', 'bad_output_hash', 'bad_edit_count'])
def test_all_inputs_and_outputs_are_verified_before_any_write(tmp_path, fault):
    specs = fixture(tmp_path)
    first, second = list(specs)
    if fault == 'unknown_input':
        (tmp_path / second).write_text('value = 99\n')
    elif fault == 'bad_output_hash':
        specs[second]['after_sha256'] = '0' * 64
    else:
        specs[second]['edits'][0]['count'] = 2
    with patch.object(compat, 'PATCHES', specs), pytest.raises(ValueError):
        compat.apply_compat(tmp_path)
    assert (tmp_path / first).read_bytes() == b'value = 1\r\n'
