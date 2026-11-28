"""检验真正送入模型的素材、编辑绑定和文字边界。"""
from pathlib import Path

import pytest
from PIL import Image

from app.atlas_generation import compile_request


def test_color_edits_preserve_geometry_without_restricting_shape_changes():
    from app.atlas_generation import is_color_edit
    assert is_color_edit('将衣服改为红色')
    assert is_color_edit('将鞋子改为黑色')
    assert not is_color_edit('换成红色大衣')
    assert not is_color_edit('衣服改为红色，版型改成宽松长款')


def test_generic_clothes_and_shoes_get_object_masks_instead_of_rectangles():
    from app.atlas_upstream.local_masks import resolve_target, locator_prompt
    assert resolve_target('auto', '将衣服改为红色') == 'outfit'
    assert resolve_target('auto', '将鞋子改为黑色，保持衣服不变') == 'shoes'
    assert resolve_target('auto', '上衣改为红色') == 'top'
    assert 'Exclude exposed skin, socks' in locator_prompt('shoes')
    assert 'other garments, shoes' not in locator_prompt('shoes')
    from fastapi import HTTPException
    from app.atlas_upstream.local_edits import validate_mask_target
    with pytest.raises(HTTPException, match='重新预览'):
        validate_mask_target({'target': 'region', 'manual': False}, {'target': 'auto', 'prompt': '衣服改为红色'})
    validate_mask_target({'target': 'region', 'manual': True}, {'target': 'auto', 'prompt': '衣服改为红色'})


def test_locator_allows_small_rounding_error_but_rejects_wrong_points():
    from app.atlas_upstream.local_masks import validate_locator, LocatorError
    value = {'box_2d': [490, 225, 786, 869], 'positive_points': [[660, 790], [267, 705]], 'negative_points': [], 'confidence': .97}
    assert validate_locator(value)['box_2d'][2] > 790
    value['positive_points'] = [[660, 950]]
    with pytest.raises(LocatorError):
        validate_locator(value)


def test_recolor_retains_connected_background_but_applies_object_color():
    from PIL import ImageDraw
    from app.atlas_generation import preserve_neutral_background, locks_neutral_background
    source = Image.new('RGB', (200, 200), '#d6d6d6')
    ImageDraw.Draw(source).rectangle((50, 50, 150, 150), fill='green')
    generated = Image.new('RGB', (200, 200), 'white')
    ImageDraw.Draw(generated).rectangle((50, 50, 150, 150), fill='red')
    result = preserve_neutral_background(source, generated)
    assert result.getpixel((0, 0)) == (214, 214, 214)
    assert result.getpixel((100, 100)) == (255, 0, 0)
    assert locks_neutral_background({'edits': [{'instruction': '衣服改为红色'}]})
    assert not locks_neutral_background({'edits': [{'instruction': '衣服改为白色'}]})


def test_context_blend_preserves_pixels_outside_crop_and_keeps_edit_strength():
    from app.atlas_generation import restore_focus
    source = Image.new('RGB', (300, 200), 'green')
    patch = Image.new('RGB', (160, 120), 'red')
    result = restore_focus(source, patch, [50, 40, 210, 160])
    assert result.getpixel((49, 60)) == result.getpixel((50, 60)) == (0, 128, 0)
    assert result.getpixel((62, 70)) not in {(0, 128, 0), (255, 0, 0)}
    assert result.getpixel((80, 70)) == (255, 0, 0)


@pytest.fixture
def inputs(tmp_path):
    paths = []
    for name, color in [('canvas.png', '#587d69'), ('guide.png', 'black'),
                        ('annotated.png', '#ff00ff'), ('SLOT_01-reference.png', 'red'),
                        ('SLOT_02-reference.png', 'blue')]:
        path = tmp_path / name
        Image.new('RGB', (800, 600), color).save(path)
        paths.append(path)
    return paths


@pytest.mark.parametrize('model', ['minimax-image', 'qwen-image-2.1'])
def test_group_inputs_keep_only_clean_canvas_and_bind_each_reference(inputs, model):
    contract = {'version': 1, 'canvas': [800, 600], 'edits': [
        {'slot_id': 'SLOT_01', 'bbox_in_input_canvas': [50, 100, 200, 300], 'reference_indices': [4],
         'instruction': '只把左侧衣服改为参考图1的颜色'},
        {'slot_id': 'SLOT_02', 'bbox_in_input_canvas': [500, 100, 200, 300], 'reference_indices': [5],
         'instruction': '只把右侧鞋子改为参考图1的材质，胸牌文字改为“参考图1”'},
    ]}
    prompt, paths = compile_request(model, inputs, contract)
    assert paths == [inputs[0], inputs[3], inputs[4]]
    assert 'SLOT_' not in prompt and 'bbox_in_input_canvas' not in prompt
    assert '“参考图1”' in prompt
    if model == 'minimax-image':
        assert '<Picture 2>的颜色' in prompt and '<Picture 3>的材质' in prompt
        assert '<Subject 1>' in prompt and 'The target image' in prompt
    else:
        assert '<image2>的颜色' in prompt and '<image3>的材质' in prompt
        assert '<Picture' not in prompt and '<Subject' not in prompt


def test_missing_reference_and_old_protocol_fail_before_generation(inputs):
    with pytest.raises(ValueError, match='旧版'):
        compile_request('minimax-image', inputs, {})
    contract = {'version': 1, 'canvas': [800, 600], 'edits': [
        {'bbox_in_input_canvas': [50, 100, 200, 300], 'reference_indices': [4], 'instruction': '使用参考图2的颜色'},
    ]}
    with pytest.raises(ValueError, match='未添加'):
        compile_request('minimax-image', inputs, contract)
    contract['edits'][0]['reference_indices'] = [3]
    with pytest.raises(ValueError, match='定位图'):
        compile_request('minimax-image', inputs, contract)


def test_long_coat_reconstruction_keeps_original_extended_context(inputs, tmp_path):
    from app.atlas_generation import focus_canvas
    contract = {'version': 1, 'canvas': [800, 600], 'coherent': True, 'edits': [
        {'bbox_in_input_canvas': [400, 150, 160, 180], 'instruction': '将上衣换成及膝大衣'},
    ]}
    paths, _, box = focus_canvas(inputs, contract, tmp_path)
    assert paths == inputs and box is None


def test_batch_package_carries_frozen_prompt_bindings_without_rendering_controls(inputs, tmp_path):
    from app.atlas_upstream.edit_contracts import EditDocument, EditSlot
    from app.atlas_upstream.submission import prepare_package
    doc = EditDocument(document_id='a' * 12, width=800, height=600, slots=[
        EditSlot(slot_id='SLOT_01', name='左侧衣服', bbox=(50, 100, 200, 300)),
        EditSlot(slot_id='SLOT_02', name='右侧鞋子', bbox=(500, 100, 200, 300)),
    ])
    package_dir = tmp_path / 'package'
    package = prepare_package(doc, inputs[0], {'SLOT_01': [inputs[3]], 'SLOT_02': [inputs[4]]},
                              'quick', package_dir, coherent=True)
    for group in package['groups']:
        prompt, selected = compile_request('minimax-image', [package_dir / path for path in group['images']], group['edit_contract'])
        assert selected[0].name == 'canvas.png'
        assert all(path.name not in {'annotated.png', 'guide.png'} for path in selected)
        assert 'SLOT_' not in prompt


@pytest.mark.parametrize('model, family', [('minimax-image', 'minimax-image'), ('qwen-image-2.1', 'qwen21')])
def test_provider_uses_official_rewriter_with_only_clean_inputs(inputs, monkeypatch, tmp_path, model, family):
    import base64
    from types import SimpleNamespace
    from app.atlas_workbench import AtlasWorkbench, CONTEXT
    from app.qwen_keys import QwenPrincipal
    captured = []

    def rewrite(prompt, references, **options):
        assert options['model_family'] == family
        import io
        with Image.open(io.BytesIO(references[0])) as base:
            assert base.getpixel((0, 0)) == (88, 125, 105) and base.size != (800, 600)
        assert references[1] == inputs[3].read_bytes()
        assert 'SLOT_' not in prompt
        return {'prompt': '已按模型官方规范改写的编辑指令', 'optimizer': {'status': 'completed'}}

    def create(request, principal):
        captured.append(request)
        return {'id': 'job', 'status': 'completed', 'images': [{'id': 'result'}]}

    monkeypatch.setattr('app.image_prompt_optimizer.available', lambda: True)
    monkeypatch.setattr('app.image_prompt_optimizer.optimize_image_prompt', rewrite)
    generated = tmp_path / 'red-patch.png'
    Image.new('RGB', (400, 400), 'red').save(generated)
    studio = SimpleNamespace(create=create, image_path=lambda _: generated)
    contract = {'version': 1, 'canvas': [800, 600], 'edits': [
        {'bbox_in_input_canvas': [50, 100, 200, 300], 'reference_indices': [4], 'instruction': '使用参考图1的颜色'},
    ]}
    token = CONTEXT.set({'principal': QwenPrincipal()})
    try:
        result = AtlasWorkbench(studio).generate('SLOT_01 旧定位协议', inputs, '4:3', tmp_path / 'result',
                                                {'model': model, 'edit_contract': contract})
    finally:
        CONTEXT.reset(token)
    assert len(captured) == 1 and captured[0].prompt == '已按模型官方规范改写的编辑指令'
    assert base64.b64decode(captured[0].image[1].split(',', 1)[1]) == inputs[3].read_bytes()
    with Image.open(result) as restored:
        assert restored.size == (800, 600)
        assert restored.getpixel((0, 0)) == (88, 125, 105)
        assert restored.getpixel((100, 150)) == (255, 0, 0)
    assert captured[0].optimize_prompt is False  # 已完成适配，不再对成品指令二次改写。
