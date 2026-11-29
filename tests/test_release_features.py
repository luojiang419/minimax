"""拒绝曾发布的旧实现回流，并证明凭据覆盖此前未保护的应用文件。"""
import shutil
import json
from pathlib import Path

import pytest

from scripts.installer.release_features import FEATURES, FEATURE_FILES, payload_snapshot, validate_features

ROOT = Path(__file__).resolve().parents[1]


def test_release_guard_keeps_every_published_feature():
    state = json.loads((ROOT/'scripts/workbench-release-state.json').read_text(encoding='utf-8'))
    assert set(state['feature_groups']) <= FEATURES.keys()


def test_removing_published_check_is_rejected_before_source_validation(tmp_path, monkeypatch):
    path = tmp_path/'scripts/workbench-release-state.json'
    path.parent.mkdir()
    path.write_text(json.dumps({'feature_groups': ['single-standard-video-workflow-entry']}), encoding='utf-8')
    monkeypatch.delitem(FEATURES, 'single-standard-video-workflow-entry')
    with pytest.raises(ValueError, match='累计检查不得删除'):
        validate_features(tmp_path)


@pytest.mark.parametrize(('name', 'old', 'new'), [
    ('desktop-workbench/src-tauri/src/updater.rs', 'crate::stop_all_services(&service, "desktop.update")?', '/* removed update service cleanup */'),
    ('desktop-workbench/src-tauri/src/updater_session.rs', 'identifier.push_str(".updater")', 'identifier.push_str("")'),
    ('desktop-workbench/src-tauri/src/main.rs', 'context.config_mut().app.windows.clear()', '/* removed single-instance window ordering */'),
    ('desktop-workbench/src/image-studio/styles.css', 'grid-template-columns: minmax(0, 1fr); grid-template-rows: 44px', 'grid-template-columns: auto; grid-template-rows: 44px'),
    ('app/qwen_workflow.py', 'max_short_edge / min(image.size)', 'max_short_edge / max(image.size)'),
    ('desktop-workbench/src/workflow-picker.js', 'document.body.append(menu);', 'document.body.append(menu); /* workflow-picker-tooltip */'),
    ('app/jobs.py', 'if req.reference_videos or (', 'if False and req.reference_videos or ('),
    ('app/gpu_scheduler.py', 'def _release_standalone_image_models(', 'def removed_standalone_image_models('),
    ('desktop-workbench/src/page-layout.css', 'input{min-width:0;min-height:0;', 'input{min-width:0;'),
    ('desktop-workbench/src/compute-pool.js', 'async select(requestId)', 'async removedSelect(requestId)'),
    ('desktop-workbench/src-tauri/src/compute_nodes.rs', 'pub fn set_compute_nodes', 'pub fn removed_compute_nodes'),
    ('app/cluster.py', 'def federated_records(', 'def removed_federated_records('),
    ('desktop-workbench/src-tauri/src/main.rs', 'TRAY_STARTING', 'REMOVED_TRAY_FLAG'),
    ('web/image-studio/workflow-selector.js', "steps.disabled=base.model==='minimax-image'", "steps.disabled=Boolean(w)"),
    ('app/image_studio.py', 'workflow and request.steps is None', 'workflow'),
    ('web/studio/workflow-center.js', '    lastKey=key;', '    steps.disabled=Boolean(w);lastKey=key;'),
    ('app/jobs.py', 'normalize_advanced(', 'removed_advanced('),
    ('app/image_studio.py', 'def stop_prompt(', 'def removed_stop_prompt('),
    ('web/image-studio/app.js', "$('deleteSelected').onclick", "$('removedDelete').onclick"),
    ('app/workflow_runtime.py', 'return super().cancel_prompt(prompt_id)', "self._post_json('/interrupt', b'{}')"),
])
def test_reintroduced_old_implementation_blocks_release(tmp_path, name, old, new):
    for relative in set(FEATURE_FILES) | {'web/studio/workflow-center.js'}:
        path = tmp_path/relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT/relative, path)
    validate_features(tmp_path)
    target = tmp_path/name
    content = target.read_text(encoding='utf-8')
    assert old in content
    target.write_text(content.replace(old, new), encoding='utf-8')
    with pytest.raises(ValueError, match='累计功能回退'):
        validate_features(tmp_path)


def test_payload_snapshot_tracks_new_backend_and_browser_files_and_ignores_cache(tmp_path):
    directory = tmp_path/'scripts/installer'
    directory.mkdir(parents=True)
    for name in ('workbench-upgrade.iss', 'h3-bootstrap-files.iss'):
        shutil.copy2(ROOT/'scripts/installer'/name, directory/name)
    (tmp_path/'app').mkdir()
    module = tmp_path/'app/future_feature.py'
    module.write_text('enabled = True\n', encoding='utf-8')
    cache = tmp_path/'web/__pycache__'
    cache.mkdir(parents=True)
    (cache/'temporary.pyc').write_bytes(b'cache')
    first = payload_snapshot(tmp_path)
    assert set(first) == {'app/future_feature.py'}
    module.write_text('enabled = False\n', encoding='utf-8')
    assert first != payload_snapshot(tmp_path)
    assert len(payload_snapshot(ROOT)) > 400
