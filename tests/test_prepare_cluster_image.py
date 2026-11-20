import json
import sqlite3

import pytest

from scripts.prepare_cluster_image import prepare_image, auth_fingerprint


def fixture(tmp_path):
    root, comfy = tmp_path / 'node', tmp_path / 'comfy'
    for directory in (root/'app', root/'config', root/'outputs/web', root/'outputs/runtime/linux-dependencies/pkg', root/'outputs/image-studio', comfy/'models', comfy/'output', comfy/'input'):
        directory.mkdir(parents=True)
    (root/'app/server.py').write_text('# source')
    (comfy/'main.py').write_text('# comfy')
    (root/'config/cluster.json').write_text(json.dumps({'secret':'preserved'}))
    (root/'outputs/web/test.mp4').write_bytes(b'video')
    (root/'outputs/runtime/linux-dependencies/pkg/engine.so').write_bytes(b'library')
    (comfy/'models/model.safetensors').write_bytes(b'weights')
    (comfy/'input/ref.png').write_bytes(b'image')
    (comfy/'output/resume.pt').write_bytes(b'checkpoint')
    db_path=root/'outputs/image-studio/jobs.sqlite3'
    with sqlite3.connect(db_path) as db:
        for table in ('jobs','images','api_keys','qwen_api_settings'):
            db.execute('CREATE TABLE '+table+'(id TEXT PRIMARY KEY, value TEXT)')
            db.execute('INSERT INTO '+table+' VALUES (?,?)',('id','preserved-key' if table=='api_keys' else 'data'))
    return root,comfy,db_path


def test_cleans_generation_data_but_retains_models_dependencies_and_api_keys(tmp_path):
    root,comfy,db_path=fixture(tmp_path)
    before=auth_fingerprint(db_path)
    result=prepare_image(root,comfy,apply=True)
    assert result['removed_files']>0
    assert not (root/'outputs/web').exists()
    assert not list((comfy/'output').iterdir()) and not list((comfy/'input').iterdir())
    assert (comfy/'models/model.safetensors').read_bytes()==b'weights'
    assert (root/'outputs/runtime/linux-dependencies/pkg/engine.so').read_bytes()==b'library'
    assert auth_fingerprint(db_path)==before
    with sqlite3.connect(db_path) as db:
        assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM images').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM api_keys').fetchone()[0]==1


def test_preview_is_read_only(tmp_path):
    root,comfy,db=fixture(tmp_path)
    result=prepare_image(root,comfy)
    assert result['dry_run']
    assert (root/'outputs/web/test.mp4').exists()
    with sqlite3.connect(db) as source:
        assert source.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==1


def test_bytecode_without_source_is_retained_for_packaged_plugins(tmp_path):
    root,comfy,_=fixture(tmp_path)
    cache=root/'app/__pycache__';cache.mkdir()
    (cache/'plugin.cpython-312.pyc').write_bytes(b'only installed plugin')
    result=prepare_image(root,comfy,apply=True)
    assert (cache/'plugin.cpython-312.pyc').exists()
    assert str(cache/'plugin.cpython-312.pyc') in result['retained_bytecode']


def test_rebuildable_bytecode_is_removed(tmp_path):
    root,comfy,_=fixture(tmp_path)
    cache=root/'app/__pycache__';cache.mkdir()
    (root/'app/plugin.py').write_text('# rebuild source')
    (cache/'plugin.cpython-312.pyc').write_bytes(b'rebuildable')
    result=prepare_image(root,comfy,apply=True)
    assert not cache.exists() and result['retained_bytecode']==[]


def test_symlink_does_not_delete_its_target(tmp_path):
    root,comfy,_=fixture(tmp_path)
    external=tmp_path/'outside';external.mkdir();(external/'important').write_text('keep')
    link=root/'outputs/external'
    try:
        link.symlink_to(external,target_is_directory=True)
    except OSError:
        pytest.skip('需要创建符号链接的系统权限')
    prepare_image(root,comfy,apply=True)
    assert (external/'important').read_text()=='keep'
    assert not link.exists()
