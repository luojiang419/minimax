"""官方Qwen2.1提示词契约、助手协议及图像引用，不调用真实API。"""
import io
import json

import pytest
from PIL import Image

from app import image_prompt_optimizer as module

KEY='sk-fake-private-assistant-secret'
PROVIDER={'id':'primary','name':'测试助手','defaultModel':'test-image-rewriter','apiType':'OpenAI Chat Completions API',
          'baseUrl':'https://assistant.example/v1','encryptedKey':'encrypted-only'}


def png():
    result=io.BytesIO();Image.new('RGB',(80,60),'green').save(result,format='PNG');return result.getvalue()


@pytest.fixture(autouse=True)
def providers(monkeypatch):
    monkeypatch.setattr(module,'load_assistant_settings',lambda:{'enabled':True})
    monkeypatch.setattr(module,'load_assistant_providers',lambda:[dict(PROVIDER)])
    monkeypatch.setattr(module,'_decrypt_assistant_key',lambda _:KEY)


def answer(prompt='A square photograph of one red ceramic mug. The caption reads "春日限定".',ratio='1:1',edit=False):
    return json.dumps({'rewritten_prompt':prompt,'wh_ratio':ratio,**({'ratio_follow':''} if edit else {})},ensure_ascii=False)


@pytest.mark.parametrize('protocol',['OpenAI Chat Completions API','OpenAI Responses API'])
def test_actual_provider_protocol_uses_official_t2i_contract_and_preserves_text(monkeypatch,protocol):
    provider={**PROVIDER,'apiType':protocol};requests=[]
    monkeypatch.setattr(module,'load_assistant_providers',lambda:[provider])

    def response(request,**_kwargs):
        requests.append(request)
        value={'incomplete_details':None,'output':[{'content':[{'type':'output_text','text':answer()}]}]} if protocol=='OpenAI Responses API' else {'choices':[{'message':{'content':answer()}}]}
        return io.BytesIO(json.dumps(value).encode())

    monkeypatch.setattr('urllib.request.urlopen',response)
    result=module.optimize_image_prompt('一只红色杯子，上方写着“春日限定”。',[],width=512,height=512)
    wire=json.loads(requests[0].data)
    if protocol=='OpenAI Responses API':
        assert requests[0].full_url.endswith('/responses');system=wire['instructions'];context=wire['input']
    else:
        assert requests[0].full_url.endswith('/chat/completions');system=wire['messages'][0]['content'];context=wire['messages'][1]['content']
    assert 'Image Prompt Rewriting Expert' in system and 'rewritten_prompt' in system
    assert json.loads(context)['protected_text']==['春日限定']
    assert '春日限定' in result['prompt'] and 'integrated_multimodal_description' not in result['prompt']
    assert result['optimizer']['source']=='assistant' and result['optimizer']['task']=='t2i'
    assert KEY not in json.dumps(result)


def test_multimodal_edit_keeps_source_order_and_uses_official_image_tags(monkeypatch):
    captured=[]

    def complete(stage,body,vision):
        captured.append((stage,body,vision))
        return answer('将<image1>中的主体放入<image2>的场景，保留主体身份和配饰。',edit=True)

    monkeypatch.setattr(module,'_provider_completion',lambda *args:complete)
    result=module.optimize_image_prompt('图1人物放到图2场景', [png(),png()],width=512,height=512)
    assert captured[0][2]
    content=captured[0][1]['messages'][1]['content']
    assert [item['type'] for item in content]==['image_url','image_url','text']
    assert 'Edit Prompt Enhancer' in captured[0][1]['messages'][0]['content']
    assert result['optimizer']['vision']
    assert result['reference_map']==[{'original':1,'image':'<image1>'},{'original':2,'image':'<image2>'}]


def test_text_only_provider_falls_back_without_claiming_to_see_images(monkeypatch):
    captured=[]

    def complete(stage,body,vision):
        captured.append((body,vision))
        if vision:raise RuntimeError('AI 助手接口返回 HTTP 400：unknown image_url')
        assert 'has not received image pixels' in body['messages'][0]['content']
        return answer('将图像背景改成白色，保持主体及其他未指定内容不变。',edit=True)

    monkeypatch.setattr(module,'_provider_completion',lambda *args:complete)
    result=module.optimize_image_prompt('背景换成白色',[png()],width=512,height=512)
    assert len(captured)==2 and not result['optimizer']['vision']
    assert result['optimizer']['attempts']==2


def test_contact_sheet_and_mask_mapping_match_real_model_slots():
    images,mapping=module.reference_inputs([png()]*20,mask=png())
    assert len(images)==16
    assert mapping[13]=={'original':14,'image':'<image14>'}
    assert mapping[14]=={'original':15,'image':'<image15>','panel':'Reference 15'}
    assert mapping[-1]=={'original':20,'image':'<image15>','panel':'Reference 20'}


def test_minimax_native_official_templates_use_the_existing_provider(monkeypatch):
    calls = []

    def complete(stage, body, vision):
        calls.append((body, vision))
        if vision:
            return json.dumps({'expanded_caption': 'Apply the material of <Picture 2> to <Picture 1>.',
                               'target_aspect_ratio': '3:2'})
        return json.dumps({'expanded_caption': 'A red ceramic cup.', 'aspect_ratio': '1:1'})

    monkeypatch.setattr(module, '_provider_completion', lambda *_: complete)
    text = module.optimize_image_prompt('一个红杯', [], width=900, height=600, model_family='minimax-image')
    edit = module.optimize_image_prompt('把参考图2的材质用于参考图1', [png(), png()],
                                        width=900, height=600, model_family='minimax-image')
    assert text['optimizer']['wh_ratio'] == '3:2'
    assert edit['prompt'] == 'Apply the material of <Picture 2> to <Picture 1>.'
    assert all(output['optimizer']['rule_version'] == 'minimax-image-official-pe' for output in (text, edit))
    assert calls[0][0]['messages'][1]['content'] == module.minimax_image_prompt._template(
        't2i/task_prompt.txt').replace('input_text: {}', 'input_text: 一个红杯')
    parts = calls[1][0]['messages'][1]['content']
    assert parts[0]['text'] == module.minimax_image_prompt._template('edit/task_prompt.txt')
    assert parts[2]['text'].endswith('<Picture 1> [aspect_ratio 4:3]')
    assert parts[4]['text'].endswith('<Picture 2> [aspect_ratio 4:3]')
    assert parts[3]['type'] == parts[5]['type'] == 'image_url'
    assert 'User Aspect Ratio Selection:\n3:2' in parts[-1]['text']


def test_preserved_literal_spacing_is_not_normalized_away(monkeypatch):
    monkeypatch.setattr(module,'_provider_completion',lambda *args:lambda *args:answer('A poster reads "HELLO  WORLD".'))
    result=module.optimize_image_prompt('海报文字写着“HELLO  WORLD”',[],width=512,height=512)
    assert 'HELLO  WORLD' in result['prompt']


def test_invalid_first_answer_is_repaired_without_changing_canvas(monkeypatch):
    calls=[]

    def complete(stage,body,vision):
        calls.append(body)
        return answer(ratio='16:9' if len(calls)==1 else '1:1')

    monkeypatch.setattr(module,'_provider_completion',lambda *args:complete)
    result=module.optimize_image_prompt('红色杯子',[],width=512,height=512)
    assert len(calls)==2 and result['optimizer']['wh_ratio']=='1:1'
    assert 'Repair the previous answer' in calls[1]['messages'][1]['content']


def test_transparency_uses_official_rgba_affixes(monkeypatch):
    monkeypatch.setattr(module,'_provider_completion',lambda *args:lambda *args:answer('A red mug on a transparent background.'))
    result=module.optimize_image_prompt('透明背景的红杯子',[],width=512,height=512,transparent=True)
    assert result['prompt'].startswith(module.RGBA_START) and result['prompt'].endswith(module.RGBA_END)


@pytest.mark.parametrize('output',[answer('integrated_multimodal_description: wrong'),answer('参考<image2>处理',edit=True),
                                  answer('Only <image1> should change.',edit=True),answer('A poster with missing words.')])
def test_invalid_output_fails_instead_of_silently_generating(monkeypatch,output):
    monkeypatch.setattr(module,'_provider_completion',lambda *args:lambda *args:output)
    with pytest.raises(ValueError,match='未开始生成'):
        module.optimize_image_prompt('请写“春日限定”',[png()],width=512,height=512)


def test_no_provider_passes_through_without_processing_references(monkeypatch):
    monkeypatch.setattr(module,'load_assistant_providers',list)
    monkeypatch.setattr(module,'reference_inputs',lambda *_:pytest.fail('未配置时不应预处理参考图'))
    monkeypatch.setattr(module,'_provider_completion',lambda *_:pytest.fail('未配置时不应调用助手'))
    result=module.optimize_image_prompt('  杯子\n',[b'not decoded'],width=512,height=512)
    assert result=={'prompt':'  杯子\n','optimizer':{'source':'original','status':'not_configured'},'reference_map':[]}
    assert module.available() is False


def test_disabled_assistant_passes_through_without_loading_providers(monkeypatch):
    monkeypatch.setattr(module,'load_assistant_settings',lambda:{'enabled':False})
    monkeypatch.setattr(module,'load_assistant_providers',lambda:pytest.fail('关闭时不应读取助手'))
    result=module.optimize_image_prompt('杯子',[],width=512,height=512)
    assert result['prompt']=='杯子' and result['optimizer']['status']=='disabled'
    assert module.available() is False


def test_provider_secret_errors_are_safe(monkeypatch):

    def broken(*args):raise RuntimeError('AI 助手接口返回 HTTP 401：invalid key '+KEY)

    monkeypatch.setattr(module,'_provider_completion',lambda *args:broken)
    with pytest.raises(ValueError) as error:module.optimize_image_prompt('杯子',[],width=512,height=512)
    assert KEY not in str(error.value) and 'HTTP 401' in str(error.value)


def test_second_provider_can_complete_when_first_is_unavailable(monkeypatch):
    second={**PROVIDER,'id':'secondary','name':'第二助手'}
    monkeypatch.setattr(module,'load_assistant_providers',lambda:[PROVIDER,second])

    def factory(provider,key):
        if provider['id']=='primary':raise RuntimeError('HTTP 503')
        return lambda *args:answer()

    monkeypatch.setattr(module,'_provider_completion',factory)
    assert module.optimize_image_prompt('杯子',[],width=512,height=512)['optimizer']['id']=='secondary'


@pytest.mark.parametrize('response,protocol',[
    ({'choices':[{'message':{'content':None,'refusal':KEY}}]},'OpenAI Chat Completions API'),
    ({'choices':[{'finish_reason':'content_filter','message':{'content':''}}]},'OpenAI Chat Completions API'),
    ({'output':[{'content':[{'type':'refusal','refusal':KEY}]}]},'OpenAI Responses API'),
    ({'incomplete_details':{'reason':'content_filter'},'output':[]},'OpenAI Responses API'),
    ({'choices':[{'message':{'content':'抱歉，我无法协助处理这个请求。'+KEY}}]},'OpenAI Chat Completions API'),
    ({'choices':[{'message':{'content':"I'm sorry, but I can't assist with that request. "+KEY}}]},'OpenAI Chat Completions API'),
])
def test_refusal_is_explicit_and_stops_without_repair_or_provider_fallback(monkeypatch,response,protocol):
    requests=[]
    monkeypatch.setattr(module,'load_assistant_providers',lambda:[
        {**PROVIDER,'apiType':protocol},{**PROVIDER,'id':'secondary'}])

    def complete(request,**kwargs):
        requests.append(request)
        return io.BytesIO(json.dumps(response).encode())

    monkeypatch.setattr('urllib.request.urlopen',complete)
    with pytest.raises(ValueError,match='AI 助手拒绝处理') as error:
        module.optimize_image_prompt('测试描述',[],width=512,height=512)
    assert len(requests)==1
    assert '未开始生成' in str(error.value)
    assert '连接失败' not in str(error.value) and KEY not in str(error.value)
