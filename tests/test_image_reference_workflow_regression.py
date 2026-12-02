"""覆盖升级后旧工作流元数据、正式图片页上传及参考分支提交的回归。"""
import base64
import copy
import io
import shutil
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from PIL import Image

from app.external_models import atomic_json
from app.workflow_recipes import build, specification
from tests.test_workflow_center import center as center, import_all, weight
from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs/image-reference-regression'


@pytest.fixture
def legacy_center(center, monkeypatch):
    instance = import_all(center)
    shutil.copytree(ROOT/'app/workflow_resources', instance.root/'app/workflow_resources', dirs_exist_ok=True)
    monkeypatch.setattr('app.workflow_runtime.available', lambda *_: True)
    monkeypatch.setattr('app.workflow_runtime.profile', lambda *_: {'custom_nodes': str(instance.root/'nodes')})
    catalog = instance.catalog()
    preset = catalog['presets'][0]
    preset.update(recipe='krea', min_references=0, max_references=0)
    for id, filename, category in (
        ('krea-style', 'krea2_style_reference.safetensors', 'loras'),
        ('extra-0-4x-clearrealityv1', 'clearreality.pth', 'upscale_models'),
    ):
        path = weight(instance.root/'extra', filename, 'lora_A.weight')
        catalog['resources'].append({'id': id, 'filename': filename, 'family': 'Krea2',
                                     'category_dir': category,
                                     'category': 'LoRA' if category == 'loras' else '放大模型'})
        instance.change(lambda d, id=id, path=path: d['resources'].__setitem__(id, {'path': str(path)}))
    preset['dependencies'] = ['extra-0-4x-clearrealityv1']
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    shutil.copytree(ROOT/'app/workflow_templates', instance.root/'app/workflow_templates')
    instance.change(lambda d: d['workflows'].append({**preset, 'id': 'saved-v91', 'builtin': False}))
    instance.command({'action': 'default', 'kind': '图片', 'id': 'saved-v91'})
    return instance


def png():
    data = io.BytesIO()
    Image.new('RGB', (96, 96), '#678956').save(data, format='PNG')
    return data.getvalue()


def test_old_saved_and_builtin_capabilities_upgrade_without_mutating_storage(legacy_center):
    before = copy.deepcopy(legacy_center.load())
    choices = legacy_center.choices()['workflows']
    assert all((w['min_references'], w['max_references']) == (0, 3) for w in choices)
    assert legacy_center.load() == before
    assert legacy_center.load()['workflows'][0]['max_references'] == 0


@pytest.mark.parametrize('count', [0, 1, 3, 4])
def test_reference_submission_freezes_mode_style_and_exact_references(legacy_center, monkeypatch, count):
    import app.image_studio as module
    monkeypatch.setattr('app.config.COMFY_DIR', legacy_center.model_root.parent)
    monkeypatch.setattr(module, 'ROOT_DIR', legacy_center.root)
    studio = module.ImageStudio(Mock(), legacy_center.root/'jobs')
    studio.executor.shutdown()
    studio.executor = Mock()
    url = 'data:image/png;base64,' + base64.b64encode(png()).decode()
    request = module.ImageRequest(prompt='保留参考图配色', workflow_id='saved-v91', image=[url]*count)
    if count > 3:
        with pytest.raises(HTTPException, match='0～3'):
            studio.create(request)
        studio.executor.submit.assert_not_called()
        return
    job = studio.create(request)
    assert job['reference_count'] == count
    assert job['generation_mode'] == ('参考图生成' if count else '文本生成')
    assert len(job['references']) == count
    settings = job['workflow_settings']
    assert settings['components']['style'].endswith('krea2_style_reference.safetensors')
    graph = build(legacy_center.root, settings, job['prompt'], 512, 512, 8, 42, ['ref.png']*count)
    assert ('workbench_reference_encode' in graph) == bool(count)
    if count:
        assert graph['599']['inputs']['model'] == ['workbench_reference_sampling', 0]
        assert all(f'image{i}' in graph['workbench_reference_encode']['inputs'] for i in range(1, count+1))


def test_missing_style_explicitly_blocks_reference_mode_only(legacy_center):
    legacy_center.change(lambda d: d['resources']['krea-style'].update(path='', detached=True))
    assert legacy_center.resolve('saved-v91', '图片', mode='text')
    with pytest.raises(ValueError, match='Style Reference'):
        legacy_center.resolve('saved-v91', '图片', mode='references')


@pytest.mark.parametrize('recipe,maximum', [('krea', 3), ('zit-i2i', 1), ('zib-zit', 1)])
def test_reference_recipe_capabilities_remain_in_release(recipe, maximum):
    assert specification(recipe)['min_references'] == 0
    assert specification(recipe)['max_references'] == maximum


@pytest.mark.parametrize('regression', ['none', 'limits', 'branch', 'capabilities', 'mode'])
def test_release_gate_rejects_incomplete_reference_routing(tmp_path, regression):
    from scripts.installer.check_h3_release import validate_image_reference_routing
    (tmp_path/'app').mkdir()
    for name in ('workflow_recipes.py', 'workflow_center.py', 'image_studio.py', 'image_model_api.py'):
        shutil.copyfile(ROOT/'app'/name, tmp_path/'app'/name)
    mutations = {
        'limits': ('workflow_recipes.py', "'max_references': 3", "'max_references': 0"),
        'branch': ('workflow_recipes.py', '        apply_krea_references(', '        removed_branch('),
        'capabilities': ('workflow_center.py', "specification(workflow['recipe'])", "removed_capability(workflow['recipe'])"),
        'mode': ('image_model_api.py', "mode = 'references' if reference_count else 'text'", "mode = 'text'"),
    }
    if regression == 'none':
        validate_image_reference_routing(tmp_path)
    else:
        name, old, new = mutations[regression]
        path = tmp_path/'app'/name
        text = path.read_text(encoding='utf-8')
        assert old in text
        path.write_text(text.replace(old, new), encoding='utf-8')
        with pytest.raises(ValueError, match='图片参考图回归'):
            validate_image_reference_routing(tmp_path)


@pytest.mark.parametrize('desktop', [False, True], ids=['web', 'desktop'])
def test_real_page_switch_upload_limit_refresh_and_submission(studio, legacy_center, desktop):
    page, base, data, errors = studio
    page.route('**/api/image-studio/workflows', lambda r: r.fulfill(json=legacy_center.choices()))
    page.goto(base + ('/desktop/image-studio/index.html?embedded=1' if desktop else '/image-studio/'))
    select = page.locator('#imageWorkflow')
    expect(select.locator('option[value="saved-v91"]')).to_have_count(1)
    select.select_option('saved-v91',force=True)
    expect(page.locator('#referenceCount')).to_have_text('0 / 3')
    expect(page.get_by_role('button', name='添加参考图片', exact=True)).to_be_visible()
    page.locator('#references').set_input_files([
        {'name': f'reference-{i}.png', 'mimeType': 'image/png', 'buffer': png()} for i in range(4)
    ])
    expect(page.locator('#referenceCount')).to_have_text('3 / 3')
    expect(page.locator('#referenceList .ref')).to_have_count(3)
    expect(page.get_by_role('button', name='添加参考图片', exact=True)).to_have_count(0)
    page.get_by_role('button', name='移除参考图 3', exact=True).click()
    expect(page.locator('#referenceCount')).to_have_text('2 / 3')
    expect(page.get_by_role('button', name='添加参考图片', exact=True)).to_be_visible()
    select.select_option('preset',force=True)
    select.select_option('',force=True)
    page.evaluate('window.dispatchEvent(new Event("focus"))')
    expect(page.locator('#referenceCount')).to_have_text('2 / 3')
    page.locator('#prompt-editor').fill('保留参考图的配色，画一间森林小屋')
    page.locator('#generate').click()
    expect(page.locator('#gallery [data-job-id="job-1"]')).to_be_visible()
    assert data['submitted'][-1]['workflow_id'] == 'saved-v91'
    assert len(data['submitted'][-1]['image']) == 2
    assert all(url.startswith('data:image/png;base64,') for url in data['submitted'][-1]['image'])
    OUT.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT / f'{"desktop" if desktop else "web"}-reference-submit.png'))
    assert not errors, errors
