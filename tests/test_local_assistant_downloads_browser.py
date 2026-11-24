"""下载页真实交互：成套下载、暂停续传、重载恢复、筛选与下载后使用。"""
import re
import pytest
from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import expect, OUT

pytest_plugins=('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('width,theme',[(1280,'theme-graphite'),(540,'theme-ivory')])
def test_model_download_page_and_use_after_verification(studio,width,theme):
    page,base,state,errors,_=install(studio)
    page.set_viewport_size({'width':width,'height':1000})
    page.evaluate('(theme)=>localStorage.setItem("minimax-theme",theme)', 'ivory' if theme=='theme-ivory' else 'night')
    rows=[
        {'id':'qwen35','name':'Qwen3.5 9B · 推荐','size':5680522464,'engine':'llama','recommended':True,
         'supports_vision':True,'dependencies':['mmproj'],'description':'图片和视频提示词优化。'},
        {'id':'qwen3','name':'Qwen3 4B','size':2497281120,'engine':'llama','description':'轻量文字优化。'},
        {'id':'mmproj','name':'Qwen3.5 9B 视觉组件','size':918166080,'engine':'projector','description':'理解参考图片。'},
        {'id':'llama-runtime','name':'本地推理组件','size':24876565,'engine':'runtime','description':'CPU 推理。'},
    ]
    for row in rows:
        row.update(ready=False,downloaded=False,downloadable=True,download_requested=False,
                   state='not_downloaded',received=0,license='Apache-2.0')
    catalog={'models':rows,'directory':'G:\\models\\assistant','directories':[],
             'runtime':{'ready':False,'source':'尚未安装'},'config':{'context_tokens':0},'inference':{'busy':False}}
    requests=[]
    def commands(route):
        request=route.request.post_data_json['request'];requests.append(request)
        action=request['action']
        if action in ('download','cancel'):
            assert request['id']=='qwen35'
            for row in (rows[0],rows[2],rows[3]):
                row.update(state='downloading' if action=='download' else 'cancelled',received=row['size']//4)
            rows[0]['download_requested']=action=='download'
            return route.fulfill(json={'accepted':True})
        if action=='config':return route.fulfill(json={'context_tokens':request['context_tokens']})
        return route.fulfill(json=catalog)
    page.route('**/api/workbench/command/local_assistant',commands)
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant-models"]').click()
    expect(page.locator('[data-setting-pane="assistant-models"]')).to_be_visible()
    expect(page.locator('[data-lad-summary]')).to_contain_text('2 款可下载模型')
    card=page.locator('[data-model-id="qwen35"]')
    expect(card).to_contain_text('视觉组件')
    card.locator('[data-lad-action="download"]').click()
    expect(card.locator('[data-lad-action="download"]')).to_have_text('暂停下载')
    assert {'action':'download','id':'qwen35','include_dependencies':True} in requests
    expect(card.locator('progress')).to_have_attribute('value',str(sum(row['size']//4 for row in (rows[0],rows[2],rows[3]))))
    other=page.locator('[data-model-id="qwen3"]')
    expect(other.locator('[data-lad-action="download"]')).to_have_text('下载')
    expect(other.locator('[data-lad-action="download"]')).to_be_enabled()
    expect(other.locator('progress')).to_have_attribute('value','0')
    card.locator('[data-lad-action="download"]').click()
    expect(card.locator('[data-lad-action="download"]')).to_have_text('继续下载')
    assert {'action':'cancel','id':'qwen35','include_dependencies':True} in requests
    page.reload()
    page.locator('.local-assistant-downloads').wait_for(state='attached')
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant-models"]').click()
    expect(card.locator('[data-lad-action="download"]')).to_have_text('继续下载')
    page.locator('[data-lad-search]').fill('qwen3 4b')
    expect(page.locator('.lad-card')).to_have_count(1)
    page.locator('[data-lad-search]').fill('')
    page.locator('[data-lad-filter]').select_option('components')
    expect(page.locator('.lad-card')).to_have_count(2)
    page.locator('[data-lad-filter]').select_option('vision')
    expect(page.locator('.lad-card')).to_have_count(1)
    page.locator('[data-lad-filter]').select_option('all')
    for row in (rows[0],rows[2],rows[3]):row.update(ready=True,downloaded=True,state='ready',received=row['size'])
    catalog['runtime'].update(ready=True,source='已下载的本地推理组件')
    page.locator('[data-lad-refresh]').click()
    expect(card).to_contain_text('下载完成，校验通过')
    expect(card.locator('[data-lad-action="use"]')).to_be_enabled()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    if theme=='theme-ivory':
        expect(page.locator('#minimax-plan')).to_have_class('theme-ivory')
    OUT.mkdir(exist_ok=True,parents=True)
    page.screenshot(path=str(OUT/f'assistant-downloads319-{width}.png'),full_page=True)
    card.locator('[data-lad-action="use"]').click()
    expect(page.locator('[data-setting-pane="assistant"]')).to_be_visible()
    expect(page.locator('[data-la-status]')).to_contain_text(re.compile('已保存|本地助手已启用'))
    expect(page.locator('[data-la-model]')).to_have_value('qwen35')
    assert state['providers'][0]['defaultModel']=='qwen35'
    assert not errors
