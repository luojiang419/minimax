"""魔塔依赖发布不覆盖、不带增量、匿名全量核验后才允许应用更新。"""
import copy
import hashlib
import io
import json
from pathlib import Path
from unittest.mock import patch
import pytest
from scripts import shot_dependencies as shot

ROOT=Path(__file__).resolve().parents[1]

def test_complete_immutable_modelscope_snapshot(tmp_path):
    (tmp_path/'scripts').mkdir();manifest=shot.load_manifest(ROOT)
    for mutation in ('missing','mutable','external'):
        value=copy.deepcopy(manifest)
        if mutation=='missing':del value['assets']['wasm']
        elif mutation=='mutable':value['assets']['model']['urls']=['https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json']
        else:value['assets']['model']['urls']=['https://example.com/model.onnx']
        (tmp_path/'scripts/shot-dependencies.json').write_text(json.dumps(value),encoding='utf-8')
        with pytest.raises(ValueError):shot.load_manifest(tmp_path)

def test_existing_version_reused_and_never_overwritten(tmp_path):
    manifest=shot.load_manifest(ROOT)
    with patch.object(shot,'remote_manifest',return_value=manifest),patch.object(shot,'verify_remote',return_value={'verified':True}),patch.object(shot.subprocess,'run') as upload:
        assert shot.publish(ROOT,tmp_path)['verified'];upload.assert_not_called()
    different=copy.deepcopy(manifest);different['assets']['model']['sha256']='0'*64
    with patch.object(shot,'remote_manifest',return_value=different),patch.object(shot.subprocess,'run') as upload:
        with pytest.raises(ValueError,match='禁止覆盖'):shot.publish(ROOT,tmp_path)
        upload.assert_not_called()

def test_missing_asset_prevents_any_upload(tmp_path):
    with patch.object(shot,'remote_manifest',return_value=None),patch.object(shot.subprocess,'run') as upload:
        with pytest.raises(ValueError,match='待上传'):shot.publish(ROOT,tmp_path)
        upload.assert_not_called()

def test_interrupted_publication_cannot_overwrite_existing_different_asset(tmp_path):
    manifest=shot.load_manifest(ROOT)
    for spec in manifest['assets'].values():
        data=spec['filename'].encode();(tmp_path/spec['filename']).write_bytes(data)
        spec['size']=len(data);spec['sha256']=hashlib.sha256(data).hexdigest()
    prefix=f'shot-deps/{manifest["version"]}/'
    existing=[{'Path':prefix+'transnetv2.onnx','Size':1,'Sha256':'0'*64}]
    with patch.object(shot,'load_manifest',return_value=manifest),patch.object(shot,'remote_manifest',return_value=None),patch('scripts.publish_qwen21_models.remote_files',return_value=existing),patch.object(shot.subprocess,'run') as upload:
        with pytest.raises(ValueError,match='禁止覆盖'):shot.publish(ROOT,tmp_path)
        upload.assert_not_called()

def test_anonymous_full_hash_verification_rejects_corruption():
    spec={'filename':'test','size':5,'sha256':hashlib.sha256(b'right').hexdigest(),'urls':['https://example.invalid/test']}
    with patch.object(shot,'request',return_value=io.BytesIO(b'wrong')):
        with pytest.raises(ValueError,match='SHA-256'):shot.verify_asset(spec)
