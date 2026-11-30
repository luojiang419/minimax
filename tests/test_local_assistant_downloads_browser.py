"""下载页真实交互：成套下载、取消、删除、重新下载及使用。"""
import re
import pytest
from tests.test_shared_browser_workbench import install
from tests.test_image_studio_viewer_browser import expect, OUT

pytest_plugins=('tests.test_image_studio_viewer_browser',)


@pytest.mark.parametrize('width',[1280,540])
def test_only_first_family_shows_recommendation_until_versions_open(studio,width):
    page,_,_,errors,dialogs=install(studio)
    page.set_viewport_size({'width':width,'height':1000})
    rows=[]
    for index,name in enumerate(['Heretic','Qwen','GLM']):
        for version in ['Q4_K_M','Q6_K']:
            rows.append({'id':name if version=='Q4_K_M' else name+'-q6',
                         'name':f'{name} · {version} · 推荐' if version=='Q4_K_M' else f'{name} · {version}',
                         'version_group':name,'version':version,'recommended':index<2 and version=='Q4_K_M',
                         'vram_fit':{'status':'recommended' if version=='Q4_K_M' else 'fits','estimated_bytes':100},
                         'engine':'llama','size':100,'downloadable':True,'state':'not_downloaded','ready':False,
                         'dependencies':['projector']})
    rows.append({'id':'projector','name':'视觉组件','size':10,'engine':'projector','ready':True})
    catalog={'models':rows,'families':{name:name for name in ['Heretic','Qwen','GLM']},
             'runtime':{'ready':True,'source':'本地'},'config':{},'inference':{}}
    page.route('**/api/workbench/command/local_assistant',lambda route:route.fulfill(json=catalog))
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant-models"]').click()
    cards=page.locator('.lad-card')
    expect(cards).to_have_count(3)
    expect(cards.locator('.lad-badge').filter(has_text=re.compile('^推荐$'))).to_have_count(1)
    expect(cards.first.locator('.lad-vram-badge[data-fit="recommended"]:visible')).to_have_count(1)
    for name in ['Qwen','GLM']:
        card=page.locator(f'.lad-card[data-model-family="{name}"]')
        expect(card.locator('.lad-badge')).not_to_have_text('推荐')
        expect(card.locator('.lad-parts')).not_to_contain_text('推荐')
        trigger=card.locator('.lad-variant > button')
        expect(trigger).not_to_contain_text('推荐')
        trigger.click()
        menu=page.get_by_role('listbox',name=f'{name} 可选版本')
        expect(menu.get_by_role('option',name=re.compile('Q4_K_M.*推荐'))).to_be_visible()
        menu.get_by_role('option',name=re.compile('Q6_K')).click()
        expect(card.locator('.lad-variant > button')).not_to_contain_text('推荐')
    OUT.mkdir(exist_ok=True,parents=True)
    page.screenshot(path=str(OUT/f'assistant-recommendation-cards-{width}.png'),animations='disabled')
    # 搜索不能把其他家族提升为全局推荐。
    page.locator('[data-lad-search]').fill('Qwen')
    expect(cards).to_have_count(1)
    expect(cards.locator('.lad-badge')).not_to_have_text('推荐')
    expect(cards.locator('.lad-variant > button')).not_to_contain_text('推荐')
    assert not errors and not dialogs


@pytest.mark.parametrize('legacy_popover', [False, True], ids=['modern', 'legacy-webview'])
@pytest.mark.parametrize('width', [1280, 540])
def test_version_selector_only_downloads_chosen_asset(studio, legacy_popover, width):
    if legacy_popover:
        studio[0].add_init_script("""
            AbortSignal.any = undefined;
            for (const method of ['querySelector', 'querySelectorAll', 'matches']) {
                const original = Element.prototype[method];
                Element.prototype[method] = function(selector, ...args) {
                    if (selector.includes(':popover-open')) throw new DOMException('Invalid selector: ' + selector, 'SyntaxError');
                    return original.call(this, selector, ...args);
                };
            }
            HTMLElement.prototype.showPopover = undefined;
            HTMLElement.prototype.hidePopover = undefined;
        """)
    approve = False
    page, _, _, errors, dialogs = install(studio, accept_dialog=lambda message: approve)
    page.set_viewport_size({'width':width, 'height':1000})
    rows = [
        {'id': 'heretic', 'name': 'Heretic Q4_K_M', 'version_group': 'heretic', 'version': 'Q4_K_M', 'recommended': True},
        {'id': 'heretic-q6', 'name': 'Heretic Q6_K', 'version_group': 'heretic', 'version': 'Q6_K'},
        {'id': 'other', 'name': 'Other Q4_K_M', 'version_group': 'other', 'version': 'Q4_K_M'},
        {'id': 'other-q8', 'name': 'Other Q8_0', 'version_group': 'other', 'version': 'Q8_0'},
    ]
    for row in rows:
        row.update(engine='llama', size=100, downloadable=True, state='not_downloaded', ready=False)
    rows[0]['vram_fit'] = {'status': 'recommended', 'estimated_bytes': 6 * 1024**3}
    rows[1]['vram_fit'] = {'status': 'insufficient', 'estimated_bytes': 12 * 1024**3}
    catalog = {'models': rows, 'families': {'heretic': 'Heretic', 'other': 'Other'},
               'vram': {'device_name': '测试 GPU', 'total_bytes': 8 * 1024**3},
               'runtime': {'ready': True, 'source': '本地'}, 'config': {}, 'inference': {}}
    downloads = []

    def commands(route):
        request = route.request.post_data_json['request']
        if request['action'] == 'download':
            downloads.append(request)
            return route.fulfill(json={'accepted': True})
        return route.fulfill(json=catalog)

    page.route('**/api/workbench/command/local_assistant', commands)
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant-models"]').click()
    cards = page.locator('.lad-card')
    expect(cards).to_have_count(2)
    heretic = cards.first
    trigger = heretic.get_by_role('button', name='Heretic 模型版本 Q4_K_M')
    expect(trigger).to_be_visible()
    trigger.press('ArrowDown')
    menu = page.get_by_role('listbox', name='Heretic 可选版本')
    expect(trigger).to_have_attribute('aria-expanded', 'true')
    page.keyboard.press('Escape')
    expect(menu).not_to_be_visible()
    expect(trigger).to_have_attribute('aria-expanded', 'false')
    expect(trigger).to_be_focused()
    trigger.click()
    page.mouse.click(1, 1)
    expect(menu).not_to_be_visible()
    expect(trigger).to_have_attribute('aria-expanded', 'false')
    trigger.press('ArrowDown')
    expect(menu.get_by_role('option', name=re.compile('Q4_K_M.*推荐'))).to_be_focused()
    expect(menu.get_by_role('option', name=re.compile('Q6_K.*显存不足'))).to_be_visible()
    bounds = menu.bounding_box()
    assert bounds['x'] >= 0 and bounds['x'] + bounds['width'] <= width
    assert bounds['y'] >= 0 and bounds['y'] + bounds['height'] <= 1000
    OUT.mkdir(exist_ok=True, parents=True)
    page.screenshot(path=str(OUT / f'assistant-version-menu-{width}-{legacy_popover}.png'), animations='disabled')
    page.keyboard.press('ArrowDown')
    page.keyboard.press('Enter')
    expect(heretic.locator('h3')).to_have_text('Heretic')
    expect(heretic.get_by_role('button', name='Heretic 模型版本 Q6_K')).to_be_focused()
    assert not downloads
    heretic.locator('[data-lad-action="download"]').click()
    assert dialogs and '显存' in dialogs[-1]
    assert not downloads
    approve = True
    heretic.locator('[data-lad-action="download"]').click()
    expect(page.locator('[data-lad-status]')).to_contain_text('下载已开始')
    expect(heretic.get_by_role('button', name='Heretic 模型版本 Q6_K')).to_be_visible()
    assert downloads == [{'action': 'download', 'id': 'heretic-q6', 'include_dependencies': True}]
    expect(cards.last.get_by_role('button', name='Other 模型版本 Q4_K_M')).to_be_visible()
    assert not errors


@pytest.mark.parametrize('width,theme',[(1280,'theme-graphite'),(540,'theme-ivory')])
def test_model_download_page_and_use_after_verification(studio,width,theme):
    confirm_delete=False
    page,base,state,errors,dialogs=install(studio,accept_dialog=lambda message: confirm_delete and '下载断点' in message)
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
                   state='not_downloaded',received=0,license='Apache-2.0',managed_copy=True,deletable=False)
    catalog={'models':rows,'directory':'G:\\models\\assistant','directories':[],
             'runtime':{'ready':False,'source':'尚未安装'},'config':{'context_tokens':0},'inference':{'busy':False}}
    requests=[]
    def commands(route):
        request=route.request.post_data_json['request'];requests.append(request)
        action=request['action']
        if action in ('download','cancel'):
            assert request['id']=='qwen35'
            for row in (rows[0],rows[2],rows[3]):
                if not row['downloaded']:
                    row.update(state='downloading' if action=='download' else 'cancelling',received=row['size']//4,deletable=False)
            rows[0]['download_requested']=action=='download'
            return route.fulfill(json={'accepted':True})
        if action=='delete':
            assert request['id']=='qwen35'
            rows[0].update(ready=False,downloaded=False,state='not_downloaded',received=0,deletable=False)
            return route.fulfill(json={'deleted':True})
        if action=='config':return route.fulfill(json={'context_tokens':request['context_tokens']})
        route.fulfill(json=catalog)
        for row in rows:
            if row['state']=='cancelling':
                row.update(state='cancelled',deletable=row['engine']=='llama')
    page.route('**/api/workbench/command/local_assistant',commands)
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="assistant-models"]').click()
    expect(page.locator('[data-setting-pane="assistant-models"]')).to_be_visible()
    expect(page.locator('[data-lad-summary]')).to_contain_text('2 款可下载模型')
    card=page.locator('[data-model-id="qwen35"]')
    expect(card).to_contain_text('视觉组件')
    card.locator('[data-lad-action="download"]').click()
    expect(card.locator('[data-lad-action="download"]')).to_have_text('取消下载')
    assert {'action':'download','id':'qwen35','include_dependencies':True} in requests
    expect(card.locator('progress')).to_have_attribute('value',str(sum(row['size']//4 for row in (rows[0],rows[2],rows[3]))))
    other=page.locator('[data-model-id="qwen3"]')
    expect(other.locator('[data-lad-action="download"]')).to_have_text('下载')
    expect(other.locator('[data-lad-action="download"]')).to_be_enabled()
    expect(other.locator('progress')).to_have_attribute('value','0')
    card.locator('[data-lad-action="download"]').click()
    expect(card.locator('[data-lad-action="download"]')).to_have_text('等待取消完成')
    expect(card.locator('[data-lad-action="delete"]')).to_have_count(0)
    expect(card.locator('[data-lad-action="download"]')).to_have_text('继续下载')
    expect(card.locator('[data-lad-action="delete"]')).to_be_visible()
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
    for row in (rows[0],rows[2],rows[3]):
        row.update(ready=True,downloaded=True,state='ready',received=row['size'],deletable=row['engine']=='llama')
    catalog['runtime'].update(ready=True,source='已下载的本地推理组件')
    page.locator('[data-lad-refresh]').click()
    expect(card).to_contain_text('下载完成，校验通过')
    expect(card.locator('[data-lad-action="use"]')).to_be_enabled()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    if theme=='theme-ivory':
        expect(page.locator('#minimax-plan')).to_have_class('theme-ivory')
    OUT.mkdir(exist_ok=True,parents=True)
    page.screenshot(path=str(OUT/f'assistant-model-delete319-{width}.png'),full_page=True)
    card.locator('[data-lad-action="use"]').click()
    expect(page.locator('[data-setting-pane="assistant"]')).to_be_visible()
    expect(page.locator('[data-la-status]')).to_contain_text(re.compile('已保存|本地助手已启用'))
    expect(page.locator('[data-la-model]')).to_have_value('qwen35')
    assert state['providers'][0]['defaultModel']=='qwen35'

    page.locator('[data-setting="assistant-models"]').click()
    page.locator('[data-lad-filter]').select_option('downloaded')
    remove=card.locator('[data-lad-action="delete"]')
    remove.click()
    expect(card.locator('[data-lad-action="use"]')).to_be_enabled()
    assert {'action':'delete','id':'qwen35'} not in requests

    confirm_delete=True
    remove.click()
    expect(page.locator('[data-lad-status]')).to_contain_text('可重新下载')
    expect(page.locator('[data-lad-filter]')).to_have_value('all')
    expect(card.locator('[data-lad-action="download"]')).to_have_text('下载模型与配套组件')
    expect(card.locator('[data-lad-action="use"]')).to_be_disabled()
    expect(card.locator('progress')).to_have_attribute('value','0')
    expect(remove).to_have_count(0)
    assert {'action':'delete','id':'qwen35'} in requests
    card.locator('[data-lad-action="download"]').click()
    expect(card.locator('[data-lad-action="download"]')).to_have_text('取消下载')
    assert requests.count({'action':'download','id':'qwen35','include_dependencies':True})==2
    assert len(dialogs)==2 and all('下载断点' in message for message in dialogs)
    assert not errors
