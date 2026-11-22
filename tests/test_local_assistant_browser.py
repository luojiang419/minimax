"""真实共享浏览器页面：本地模型选择、上下文保存与窄屏布局。"""
import json
import pytest
from pathlib import Path
from tests.test_cloud_h3_browser import BRIDGE
from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import expect, OUT

pytest_plugins=('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('width',[1280,540])
def test_local_model_selection_context_and_disable(studio,width):
    page,base,data,errors,_=install(studio)
    page.set_viewport_size({'width':width,'height':1000})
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
    expect(page.locator('[data-la-status]')).to_contain_text('已保存')
    assert any(c=={'action':'config','context_tokens':65536} for c in commands)
    assert data['providers'][0]['baseUrl']=='local://assistant'
    assert data['providers'][0]['defaultModel']=='fixture-gguf'
    assert data['providers'][0]['enabled'] is True
    expect(page.locator('.provider-picker')).to_contain_text('本地 · Qwen3.5 9B')
    page.locator('.provider-choice-card').click()
    expect(page.locator('.provider-dialog')).not_to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    OUT.mkdir(exist_ok=True,parents=True)
    page.screenshot(path=str(OUT/f'local-assistant319-{width}.png'),full_page=True)
    page.locator('[data-la-disable]').click()
    expect(page.locator('[data-la-status]')).to_contain_text('已停用')
    assert data['providers'][0]['enabled'] is False
    assert not errors


def test_desktop_local_provider_chat_uses_backend_instead_of_rust_http(studio):
    page,base,_,errors=studio
    source=(Path(__file__).resolve().parents[1]/'desktop-workbench/src/index.html').read_text(encoding='utf-8')
    bridge=BRIDGE+'''<script>
      const previousInvoke=window.__TAURI__.core.invoke;
      window.__TAURI__.core.invoke=(name,args)=>{
        if(name==='get_assistant_settings')return Promise.resolve({enabled:true});
        if(name==='service_status')return Promise.resolve({running:true,web_url:location.origin});
        return previousInvoke(name,args);
      };
    </script>'''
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
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant"]').click()
    page.locator('.test-api-chat').click()
    page.locator('#assistant-chat-input-editor').fill('保留上下文，测试本地模型。')
    page.locator('.chat-send').click()
    expect(page.locator('.chat-messages')).to_contain_text('本地模型测试完成')
    assert requests[0]['request']['baseUrl']=='local://assistant'
    assert requests[0]['request']['messages'][-1]['content']=='保留上下文，测试本地模型。'
    assert page.evaluate('window.__commands.includes("chat_assistant_api")') is False
    assert not errors
