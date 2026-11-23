import io
import json
import urllib.error
from unittest.mock import patch

from app import prompt_optimizer as module


def test_text_only_edit_merges_untimed_edit_paragraphs_without_changing_source_cuts():
    request={'mode':'references','text_only':True,'manifest':[{'tag':'<Video 1>','kind':'Video','role':'edit_source'}]}
    text='detailed_description:\n[Shot 1] Replace the person.\n[Shot 2] Preserve all source cuts and actions. At 2 seconds change the hat.'
    normalized=module._normalize_model_prompt(text,request)
    assert '[Shot 2]' not in normalized
    assert '[Shot 1]' in normalized
    assert 'Preserve all source cuts and actions. At 2 seconds change the hat.' in normalized
    assert '[Shot 2]' in module._normalize_model_prompt(text,{**request,'text_only':False})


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


def test_provider_root_error_is_reported_without_exposing_key():
    provider={'baseUrl':'https://api.siliconflow.cn/v1','apiType':'chat','defaultModel':'text-model'}
    error=urllib.error.HTTPError(provider['baseUrl'],400,'Bad Request',{},
        io.BytesIO(json.dumps({'code':20041,'message':'Not a VLM; key=private-key'}).encode()))
    with patch.object(module.urllib.request,'urlopen',side_effect=error):
        try:
            module._provider_completion(provider,'private-key')('planning',{'messages':[]},True)
        except RuntimeError as exc:
            assert 'HTTP 400' in str(exc) and 'Not a VLM' in str(exc)
            assert 'private-key' not in str(exc)
        else:
            raise AssertionError('HTTP error must remain a failure')


def test_selected_provider_is_used_once_and_failure_preserves_stages(caplog):
    first={'id':'first','name':'First','baseUrl':'https://example.com/v1','apiType':'chat',
           'defaultModel':'text','encryptedKey':'encrypted'}
    second={**first,'id':'second','name':'Second','defaultModel':'vision'}
    def fail(stage,body,multi):
        raise RuntimeError('test outage: private-key')
    def optimize(request,complete):
        return complete('planning',{'messages':[]},True)
    with patch.object(module,'load_assistant_settings',return_value={'enabled':True}), \
         patch.object(module,'load_assistant_providers',return_value=[first,second]), \
         patch.object(module,'_decrypt_assistant_key',return_value='private-key'), \
         patch.object(module,'_provider_completion',return_value=fail) as factory, \
         patch.object(module,'optimize_prompt',side_effect=optimize):
        result=module.optimize_preferred_prompt({'providerId':'second','prompt':'a cat','mode':'keyframes','duration':5})
    factory.assert_called_once_with(second,'private-key')
    assert result['optimizer']['source']=='passthrough'
    failed=result['optimizer']['failed_attempts']
    assert len(failed)==1 and failed[0]['id']=='second'
    assert failed[0]['stages'][0]['stage']=='planning'
    assert 'private-key' not in json.dumps(result) and 'private-key' not in caplog.text


def test_output_quality_gate_and_repair_are_not_called():
    stages=[]
    def completion(stage,body,multi):
        stages.append(stage)
        return 'Free-form model output. The camera pans right.'
    with patch.object(module,'_prompt_issues',side_effect=AssertionError('quality gate called')), \
         patch.object(module.prompt_intent,'issues',side_effect=AssertionError('intent gate called')):
        result=module.optimize_prompt({'mode':'keyframes','duration':5,'prompt':'固定镜头'},completion)
    assert stages==['generate']
    assert result['prompt']=='Free-form model output. The camera pans right.'
