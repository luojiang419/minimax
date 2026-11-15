"""图片工作流切换后的步数编辑、刷新保留及后端实际节点回归。"""
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from tests.test_image_reference_workflow_regression import legacy_center as legacy_center
from tests.test_workflow_center import center as center
from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('desktop', [False, True], ids=['web', 'desktop'])
def test_switch_refresh_and_submit_explicit_steps(studio, desktop):
    page, base, data, errors = studio
    state = {'revision': 0, 'steps': 8}

    def workflows(route):
        state['revision'] += 1
        route.fulfill(json={'defaults': {'图片': 'krea'}, 'workflows': [
            {'id': 'krea', 'name': f'Krea {state["revision"]}', 'type': '图片',
             'family': 'Krea2', 'ready': True, 'supported': True, 'steps': state['steps'], 'recipe': 'krea'},
            {'id': 'qwen', 'name': 'Qwen', 'type': '图片', 'family': 'Qwen2.1',
             'ready': True, 'supported': True, 'steps': 20}]})

    page.route('**/api/image-studio/workflows', workflows)
    page.goto(base + ('/desktop/image-studio/index.html?embedded=1' if desktop else '/image-studio/'))
    selector = page.locator('#imageWorkflow')
    steps = page.locator('#steps')
    expect(selector.locator('option[value="krea"]')).to_have_count(1)
    expect(steps).to_be_enabled()
    expect(steps).to_have_value('8')
    expect(steps).to_have_attribute('min', '4')
    for workflow, default, minimum in [('qwen', '20', '1'), ('krea', '8', '4'), ('', '8', '4')]:
        selector.select_option(workflow,force=True)
        expect(steps).to_be_enabled()
        expect(steps).to_have_value(default)
        expect(steps).to_have_attribute('min', minimum)
        steps.fill('18')
        for event in ['window.dispatchEvent(new Event("focus"))',
                      'window.dispatchEvent(new MessageEvent("message", {source:parent, data:{type:"workflow-center-changed"}}))']:
            revision = state['revision'] + 1
            page.evaluate(event)
            expect(selector.locator('option').first).to_contain_text(f'Krea {revision}')
            expect(steps).to_be_enabled()
            expect(steps).to_have_value('18')
    selector.select_option('__native__:zimage',force=True)
    expect(steps).to_be_enabled()
    expect(steps).to_have_attribute('min', '1')
    selector.select_option('krea',force=True)
    state['steps'] = 12
    revision = state['revision'] + 1
    page.evaluate('window.dispatchEvent(new Event("focus"))')
    expect(selector.locator('option').first).to_contain_text(f'Krea {revision}')
    expect(steps).to_have_value('12')
    steps.fill('24')
    page.locator('#prompt-editor').fill('一间森林中的小屋')
    with page.expect_response(lambda r: r.url.endswith('/api/image-studio/jobs') and r.request.method == 'POST'):
        page.locator('#generate').click()
    assert data['submitted'][-1]['steps'] == 24
    assert data['submitted'][-1]['workflow_id'] == 'krea'
    output = ROOT/'outputs/image-steps-validation'
    output.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(output/f'{"desktop" if desktop else "web"}-steps.png'))
    assert not errors, errors


@pytest.mark.parametrize('steps', [None, 4, 14, 80, 3])
def test_backend_uses_steps_in_snapshot_and_execution_graph(legacy_center, monkeypatch, steps):
    import app.image_studio as module
    monkeypatch.setattr('app.config.COMFY_DIR', legacy_center.model_root.parent)
    monkeypatch.setattr(module, 'ROOT_DIR', legacy_center.root)
    studio = module.ImageStudio(Mock(), legacy_center.root/'step-jobs')
    studio.executor.shutdown()
    studio.executor = Mock()
    probe = Mock(wraps=module.image_graph)
    monkeypatch.setattr(module, 'image_graph', probe)
    request = module.ImageRequest(prompt='森林小屋', workflow_id='saved-v91', steps=steps)
    if steps == 3:
        with pytest.raises(HTTPException, match='不少于 4'):
            studio.create(request)
        studio.executor.submit.assert_not_called()
        return
    job = studio.create(request)
    actual = steps if steps is not None else 8
    assert job['steps'] == job['workflow']['steps'] == job['workflow_settings']['workflow_steps'] == actual
    assert studio.get('jobs', job['id'])['steps'] == actual
    queued = studio.executor.submit.call_args.args
    assert queued[1]['steps'] == queued[3]['workflow_steps'] == actual
    assert probe.call_args.args[4] == actual
    graph = module.image_graph('krea2', '森林小屋', 512, 512, job['steps'], 42, [], settings=job['workflow_settings'])
    assert graph['599']['inputs']['steps'] == actual
    assert legacy_center.resolve('saved-v91', '图片')['steps'] == 8
