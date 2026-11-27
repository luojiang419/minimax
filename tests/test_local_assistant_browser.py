"""工作台本地模型与 API 互斥、持久化及请求路由。"""
import json
import pytest
from pathlib import Path
from tests.test_cloud_h3_browser import BRIDGE
from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import expect, OUT

pytest_plugins=('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('width',[1280,540])
def test_manual_model_lifecycle_visible_when_collapsed_and_cancelable(studio,width):
    page,_,data,errors,_=install(studio)
    page.set_viewport_size({'width':width,'height':1000})
    data['providers']=[{'id':'local-assistant','name':'本地模型','baseUrl':'local://assistant',
                        'defaultModel':'fixture','models':['fixture'],'enabled':True,'serverManaged':True}]
    page.reload()
    state={'busy':False,'loaded':False,'pid':None,'message':'本地模型未加载'}
    commands=[];held=[]
    catalog={'models':[{'id':'fixture','name':'Qwen3.5 9B','size':5680522464,'ready':True,'engine':'llama'}],
             'directories':[],'runtime':{'ready':True,'source':'本地 GPU'},'config':{'context_tokens':0}}

    def command(route):
        request=route.request.post_data_json['request'];commands.append(request)
        if request['action']=='catalog':return route.fulfill(json={**catalog,'inference':state})
        if request['action']=='load':
            state.update(busy=True,message='正在加载本地模型')
            held.append(route)
            return
        if request['action']=='release':
            state.update(busy=False,loaded=False,pid=None,message='本地模型已卸载')
            for pending in held:pending.fulfill(status=400,json={'detail':'本地助手已卸载'})
            held.clear()
        return route.fulfill(json=state)

    page.route('**/api/workbench/command/local_assistant',command)
    page.locator('.local-assistant').wait_for(state='attached')
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant"]').click()
    button=page.locator('[data-la-lifecycle]')
    expect(button).to_be_visible()
    expect(button).to_have_text('加载模型')
    expect(page.locator('.local-assistant details')).not_to_have_attribute('open','')
    button.click()
    expect(button).to_have_text('卸载模型')
    expect(button).to_be_enabled()
    button.click()
    expect(button).to_have_text('加载模型')
    button.click()
    expect(button).to_have_text('卸载模型')
    state.update(busy=False,loaded=True,pid=123,message='本地模型已加载，连续对话保持常驻')
    held.pop().fulfill(json=state)
    expect(page.locator('[data-la-inference]')).to_contain_text('连续对话保持常驻')
    page.screenshot(path=str(OUT/f'local-assistant-resident-{width}.png'),animations='disabled')
    # 后端因其他页面的生成任务卸载，折叠状态下也会同步按钮。
    state.update(busy=False,loaded=False,pid=None,message='本地模型已卸载')
    expect(button).to_have_text('加载模型',timeout=5000)
    assert len([c for c in commands if c['action']=='load'])==2
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert not errors


@pytest.mark.parametrize('width',[1280,540])
def test_local_model_selection_context_and_disable(studio,width):
    page,base,data,errors,_=install(studio)
    page.set_viewport_size({'width':width,'height':1000})
    remote={'id':'saved-api','name':'已保存 API','baseUrl':'https://example.com/v1','defaultModel':'remote',
            'models':['remote'],'serverManaged':True,'enabled':True,'hasKey':True}
    data['providers']=[remote]
    page.reload()
    page.locator('.local-assistant').wait_for(state='attached')
    commands=[]
    catalog={'models':[{'id':'fixture-gguf','name':'Qwen3.5 9B','size':5680522464,'ready':True,'engine':'llama'}],
             'directories':['E:\\models'],'runtime':{'ready':True,'source':'LM Studio 本地推理组件'},
             'config':{'context_tokens':0},'inference':{'busy':False,'pid':None}}
    def local(route):
        request=route.request.post_data_json['request'];commands.append(request)
        if request['action']=='config':
            catalog['config']['context_tokens']=request['context_tokens']
            return route.fulfill(json=catalog['config'])
        return route.fulfill(json=catalog)
    page.route('**/api/workbench/command/local_assistant',local)
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant"]').click()
    page.locator('.local-assistant summary').click()
    expect(page.locator('[data-la-status]')).to_contain_text('1 个可用模型')
    page.locator('[data-la-context]').fill('65536')
    page.locator('[data-la-save]').click()
    expect(page.locator('[data-la-status]')).to_contain_text('已保存模型设置')
    toggle=page.get_by_role('switch',name='使用本地模型')
    expect(toggle).to_have_attribute('aria-checked','false')
    expect(page.locator('.test-api-chat')).to_be_enabled()
    toggle.click()
    expect(toggle).to_have_attribute('aria-checked','true')
    assert any(c=={'action':'config','context_tokens':65536} for c in commands)
    assert data['providers'][0]['baseUrl']=='local://assistant'
    assert data['providers'][0]['defaultModel']=='fixture-gguf'
    assert data['providers'][0]['enabled'] is True
    assert data['providers'][1]==remote
    expect(page.locator('.test-api-chat')).to_be_enabled()
    expect(page.locator('.add-provider')).to_be_disabled()
    expect(page.locator('.provider-choice-card')).to_be_disabled()
    expect(page.locator('.provider-choice-card')).to_contain_text('暂不可用')
    expect(page.locator('[data-la-test]')).to_be_enabled()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    OUT.mkdir(exist_ok=True,parents=True)
    page.screenshot(path=str(OUT/f'local-assistant-mode-{width}.png'),full_page=True)
    page.reload()
    page.locator('.local-assistant').wait_for(state='attached')
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant"]').click()
    expect(toggle).to_have_attribute('aria-checked','true')
    expect(page.locator('.test-api-chat')).to_be_enabled()
    toggle.click()
    expect(page.locator('[data-la-status]')).to_contain_text('本地模型已关闭')
    assert data['providers'][0]['enabled'] is False
    assert data['providers'][1]==remote
    expect(page.locator('.test-api-chat')).to_be_enabled()
    expect(page.locator('.add-provider')).to_be_enabled()
    page.locator('.provider-choice-card').click()
    expect(page.locator('.provider-dialog')).to_be_visible()
    page.locator('.provider-collapse').click()
    catalog['models']=[]
    toggle.click()
    expect(page.locator('[data-la-status]')).to_contain_text('请先选择可用的本地模型')
    expect(toggle).to_have_attribute('aria-checked','false')
    expect(page.locator('.test-api-chat')).to_be_enabled()
    assert not errors


@pytest.mark.parametrize('service_running',[True,False])
def test_desktop_local_provider_chat_uses_backend_instead_of_rust_http(studio,service_running):
    page,base,_,errors=studio
    source=(Path(__file__).resolve().parents[1]/'desktop-workbench/src/index.html').read_text(encoding='utf-8')
    bridge=BRIDGE+'''<script>
      window.__localTestServiceRunning=SERVICE_RUNNING;
      const previousInvoke=window.__TAURI__.core.invoke;
      window.__TAURI__.core.invoke=(name,args)=>{
        if(name==='get_assistant_settings')return Promise.resolve({enabled:true});
        if(name==='service_status')return Promise.resolve({running:window.__localTestServiceRunning,web_url:location.origin});
        if(name==='start_aux_service'){window.__localTestServiceRunning=true;return Promise.resolve({});}
        return previousInvoke(name,args);
      };
    </script>'''.replace('SERVICE_RUNNING',json.dumps(service_running))
    page.route('**/desktop/index.html',lambda route:route.fulfill(body=source.replace('<head>','<head>'+bridge,1),content_type='text/html'))
    provider={'id':'local-assistant','name':'本地 Qwen','baseUrl':'local://assistant','defaultModel':'fixture-gguf',
              'models':['fixture-gguf'],'enabled':True,'encryptedKey':''}
    page.add_init_script('localStorage.setItem("minimax-assistant-providers",'+json.dumps(json.dumps([provider]))+');')
    requests=[]
    def chat(route):
        requests.append(route.request.post_data_json)
        return route.fulfill(json='本地模型测试完成')
    page.route('**/api/workbench/command/chat_assistant_api',chat)
    page.goto(base+'/desktop/index.html')
    page.locator('.local-assistant').wait_for(state='attached')
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant"]').click()
    page.locator('.test-api-chat').click()
    expect(page.get_by_role('dialog',name='测试本地模型',exact=True)).to_be_visible()
    page.locator('#assistant-chat-input-editor').fill('保留上下文，测试本地模型。')
    page.locator('.chat-send').click()
    expect(page.locator('.chat-messages')).to_contain_text('本地模型测试完成')
    assert requests[0]['request']['baseUrl']=='local://assistant'
    assert requests[0]['request']['messages'][-1]['content']=='保留上下文，测试本地模型。'
    assert page.evaluate('window.__commands.includes("chat_assistant_api")') is False
    assert not errors


@pytest.mark.parametrize('width',[1280,540])
def test_test_api_follows_local_mode_with_history_errors_and_api_restore(studio,width):
    page,_,data,errors,dialogs=install(studio)
    page.set_viewport_size({'width':width,'height':1000})
    remote={'id':'saved-api','name':'保存的 API','baseUrl':'https://example.com/v1',
            'defaultModel':'remote','models':['remote'],'enabled':True,'serverManaged':True,'hasKey':True}
    local={'id':'local-assistant','name':'本地 Qwen','baseUrl':'local://assistant',
           'defaultModel':'fixture-gguf','models':['fixture-gguf'],'enabled':True,'serverManaged':True}
    # API 排在前面时，本地模式的测试仍应选择本地模型。
    data['providers']=[remote,local]
    page.reload()
    page.locator('.local-assistant').wait_for(state='attached')
    requests=[]
    fail={'value':False}
    def chat(route):
        request=route.request.post_data_json['request'];requests.append(request)
        if fail['value']:
            return route.fulfill(status=400,json={'detail':'本地模型暂时不可用，请重试'})
        return route.fulfill(json='模型测试回复')
    page.route('**/api/workbench/command/chat_assistant_api',chat)
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant"]').click()
    expect(page.locator('.local-assistant details')).not_to_have_attribute('open','')
    page.locator('.test-api-chat').click()
    expect(page.get_by_role('dialog',name='测试本地模型',exact=True)).to_be_visible()
    expect(page.locator('.chat-provider option')).to_have_count(1)
    expect(page.locator('.chat-provider')).to_contain_text('本地 Qwen')
    page.locator('#assistant-chat-input-editor').fill('第一轮本地测试')
    page.locator('.chat-send').click()
    expect(page.locator('.chat-state')).to_contain_text('测试成功')
    assert requests[-1]['baseUrl']=='local://assistant'
    assert requests[-1]['model']=='fixture-gguf'
    assert requests[-1]['apiKey']==''
    fail['value']=True
    page.locator('#assistant-chat-input-editor').fill('第二轮本地测试')
    page.locator('.chat-send').click()
    expect(page.locator('.chat-state')).to_have_text('测试失败')
    expect(page.locator('.chat-messages')).to_contain_text('本地模型暂时不可用')
    expect(page.locator('.chat-send')).to_be_enabled()
    assert len(requests)==2 and all(row['baseUrl']=='local://assistant' for row in requests)
    fail['value']=False
    page.locator('.chat-send').click()
    expect(page.locator('.chat-state')).to_contain_text('测试成功')
    assert requests[-1]['messages']==[
        {'role':'user','content':'第一轮本地测试'}, {'role':'assistant','content':'模型测试回复'},
        {'role':'user','content':'第二轮本地测试'}]
    OUT.mkdir(exist_ok=True,parents=True)
    page.screenshot(path=str(OUT/f'local-assistant-unified-test-{width}.png'),animations='disabled')
    page.locator('.close-chat').click()
    page.get_by_role('switch',name='使用本地模型').click()
    expect(page.locator('[data-la-status]')).to_contain_text('本地模型已关闭')
    assert data['providers'][0]==remote
    page.locator('.test-api-chat').click()
    expect(page.get_by_role('dialog',name='测试 API',exact=True)).to_be_visible()
    expect(page.locator('.chat-provider option')).to_have_count(1)
    page.locator('#assistant-chat-input-editor').fill('测试保存的 API')
    page.locator('.chat-send').click()
    expect(page.locator('.chat-state')).to_contain_text('测试成功')
    assert requests[-1]['baseUrl']==remote['baseUrl']
    assert requests[-1]['providerId']==remote['id']
    assert requests[-1]['messages']==[{'role':'user','content':'测试保存的 API'}]
    assert not errors and not dialogs


def test_video_optimization_uses_only_local_until_switched_off(studio):
    page,_,data,errors,_=install(studio)
    data['providers']=[
        {'id':'saved-api','name':'保存的 API','baseUrl':'https://example.com/v1','defaultModel':'remote',
         'models':['remote'],'serverManaged':True,'enabled':True},
        {'id':'local-assistant','name':'本地模型','baseUrl':'local://assistant','defaultModel':'fixture-gguf',
         'models':['fixture-gguf'],'serverManaged':True,'enabled':True},
    ]
    page.reload()
    page.locator('.local-assistant').wait_for(state='attached')
    calls=[]
    def optimize(route):
        calls.append(route.request.post_data_json['request']['providerId'])
        return route.fulfill(status=400,json={'detail':'模型测试失败'})
    page.route('**/api/workbench/command/optimize_server_prompt',optimize)
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('[data-work-mode="keyframes"]').click()
    page.locator('#creation-prompt-editor').fill('一只猫坐在窗边')
    page.locator('.generate').click()
    expect(page.locator('.preview-message')).to_contain_text('AI 助手优化失败')
    assert calls==['local-assistant']
    assert not data['submitted']
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant"]').click()
    page.get_by_role('switch',name='使用本地模型').click()
    expect(page.locator('.test-api-chat')).to_be_enabled()
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('.generate').click()
    expect(page.locator('.preview-message')).to_contain_text('保存的 API')
    assert calls==['local-assistant','saved-api']
    assert not data['submitted'] and not errors
