import io
import json
from unittest.mock import patch

from app import prompt_optimizer as module


def test_text_only_clone_never_sends_visuals_and_keeps_instruction_boundary():
    bodies=[]
    request={'mode':'references','duration':8.8,'prompt':'Replace the person in <Video 1> with <Picture 1>.',
             'text_only':True,'images':[{'tag':'<Picture 1>','dataUrl':'data:image/png;base64,private'}],
             'manifest':[{'tag':'<Video 1>','kind':'Video','role':'edit_source'}, {'tag':'<Picture 1>','kind':'Picture'}]}
    def completion(stage,body,multi):
        bodies.append(body)
        if stage=='planning':
            return json.dumps({'asset_roles':[{'tag':'<Video 1>'},{'tag':'<Picture 1>'}],'subjects':[{'sources':['<Picture 1>']}]})
        return 'assistant output <Subject 1>'
    with patch.object(module,'_prompt_issues',return_value=[]):
        module.optimize_prompt(request,completion)
    assert len(bodies)==2
    for body in bodies:
        assert isinstance(body['messages'][1]['content'],str)
        assert 'data:image' not in json.dumps(body)
        assert '禁止猜测人物长相' in body['messages'][0]['content']


def test_exact_duplicate_provider_is_not_retried_but_distinct_key_is():
    provider={'id':'one','name':'One','baseUrl':'https://example.com/v1','apiType':'chat','defaultModel':'flash','encryptedKey':'key'}
    providers=[provider,{**provider,'id':'duplicate','baseUrl':'https://example.com/v1/chat/completions'},
               {**provider,'id':'other-key','encryptedKey':'different'}]
    with patch.object(module,'load_assistant_settings',return_value={'enabled':True}), \
         patch.object(module,'load_assistant_providers',return_value=providers), \
         patch.object(module,'_decrypt_assistant_key',side_effect=lambda key:key), \
         patch.object(module,'_provider_completion',return_value=None) as factory, \
         patch.object(module,'optimize_prompt',side_effect=RuntimeError('timeout')) as optimize:
        result=module.optimize_preferred_prompt({'mode':'keyframes','duration':4,'prompt':'a cat'})
    assert factory.call_count==optimize.call_count==2
    assert result['optimizer']['source']=='passthrough'


def test_flash_non_thinking_parameter_is_limited_to_siliconflow_flash():
    provider={'baseUrl':'https://api.siliconflow.cn/v1','apiType':'OpenAI Chat Completions API','defaultModel':'deepseek-ai/DeepSeek-V4.1-Flash'}
    for config,expected in [(provider,False),({**provider,'baseUrl':'https://other.example/v1'},None),({**provider,'defaultModel':'other'},None)]:
        with patch.object(module.urllib.request,'urlopen',return_value=io.BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')) as send:
            assert module._provider_completion(config,'secret')('planning',{'messages':[]},False)=='OK'
        body=json.loads(send.call_args.args[0].data)
        assert body.get('enable_thinking') is expected
