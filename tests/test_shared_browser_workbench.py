"""不注入 Tauri mock，真实浏览器桥接加载正式共享桌面页面。"""
import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from app.browser_workbench import DEFAULTS
from tests.test_image_studio_viewer_browser import expect

pytest_plugins=('tests.test_image_studio_viewer_browser',)
OUT=Path(__file__).resolve().parents[1]/'outputs/shared-browser-workbench'
SPEC='0.2MP 16:9 - 608x352'


def install(studio,*,admin=True,compatibility=False,public=False,managed=False,accept_dialog=None):
    page,base,_,errors=studio
    page.emulate_media(reduced_motion='reduce')
    items=[{'id':f'{index:032x}','filename':f'{index:032x}.png' if index%2==0 else f'clip-{index}.mp4',
            'media_type':'image' if index%2==0 else 'video','output':'/test-image/a.png' if index%2==0 else f'/outputs/clip-{index}.mp4',
            'width':800,'height':600,'resolution':'800x600','prompt':f'原任务描述 {index}',
            'steps':12,'seed':0,'created_at':index,'duration':5,'job_id':'original-job'} for index in range(230)]
    data={'items':items,'submitted':[],'commands':[],'settings':dict(DEFAULTS,acceleration_mode='standard'),
          'jobs':[],'providers':[],'requests':[],'owner':False}
    data.update(backend_running=True,service_actions=[])
    dialogs=[]
    def handle_dialog(dialog):
        dialogs.append(dialog.message)
        if accept_dialog and accept_dialog(dialog.message):
            dialog.accept()
        else:
            dialog.dismiss()
    page.on('dialog',handle_dialog)

    def api(route):
        path=urlparse(route.request.url).path
        if path=='/api/workbench/bootstrap':
            if compatibility:
                return route.fulfill(status=404,json={'detail':'Not Found'})
            return route.fulfill(json={'canManage':admin and not public,'serviceControl':managed,'settings':data['settings'],'providers':data['providers'],'version':'0.4.131',
                                       **({'publicRelease':{'enabled':True}} if public else {})})
        if path=='/api/public-settings/bootstrap':
            return route.fulfill(json={'canManage':data['owner'],'publicOwner':data['owner'],
                                       'managementPath':'/api/public-settings','settings':data['settings'],'providers':data['providers']})
        if path=='/api/public-settings/login':
            if route.request.post_data_json.get('code')!='fixture-owner-code':
                return route.fulfill(status=401,json={'detail':'实例管理码不正确'})
            data['owner']=True
            return route.fulfill(json={'authenticated':True})
        if path=='/api/public-settings/logout':
            data['owner']=False
            return route.fulfill(json={'authenticated':False})
        if path=='/api/public-release':
            return route.fulfill(json={'brand':'诗影 AI 工作台','assistantConfigured':False})
        if path=='/api/assistant-settings':
            return route.fulfill(json={'enabled':data.get('assistant_enabled',True)})
        if path=='/api/prompt-optimizer/status':
            return route.fulfill(json={'enabled':False})
        if path.startswith(('/api/workbench/command/','/api/public-settings/command/')):
            name=path.split('/')[-1];args=route.request.post_data_json
            data['commands'].append((name,args))
            if name=='companion_integration':
                return route.fulfill(json={'providers':[], 'companions':[]})
            if name=='set_assistant_enabled':
                data['assistant_enabled']=args['enabled'];return route.fulfill(json={'enabled':args['enabled']})
            if name=='get_upscale_settings':
                return route.fulfill(json={'settings':{'engine':'realesrgan','topaz_path':'','topaz_model':'prob-4'},
                                          'topaz':{'ready':False,'error':'未安装'},'models':[],
                                          'starlight':{'message':'未安装'},'preferred_model':'prob-4'})
            if name=='set_default_steps':
                data['settings']['default_steps']=args['steps']
                return route.fulfill(json=data['settings'])
            if name=='set_acceleration_mode':
                data['settings']['acceleration_mode']=args['mode']
                if managed:data['service_actions'].append('restart')
                return route.fulfill(json=data['settings'])
            if name=='save_assistant_providers':
                data['providers']=[{**{key:value for key,value in item.items() if key not in ('apiKey','encryptedKey')},
                                    'hasKey':True,'serverManaged':True} for item in args['providers']]
                return route.fulfill(json=data['providers'])
            if name=='optimize_server_prompt':
                return route.fulfill(json={'prompt':'integrated_multimodal_description:\n[Shot 1] A cat walks on a beach.\noverall_soundscape:\nWaves and footsteps.\nnon_diegetic_music:\nN/A'})
            if name=='install_directory_status':
                return route.fulfill(json={'path':'test-service','source':'auto'})
            if name=='storage_paths':
                return route.fulfill(json={'output':'test/output','database':'test/jobs.sqlite3'})
            if name=='reference_image_cache_status':
                return route.fulfill(json={'buckets':[]})
            return route.fulfill(json={})
        if managed and path.startswith('/api/comfy/'):
            action=path.split('/')[-1]
            if action!='control':
                data['service_actions'].append(action);data['backend_running']=action!='stop'
            state={'state':'ready' if data['backend_running'] else 'stopped','backend_running':data['backend_running'],
                   'manually_stopped':not data['backend_running'],'message':'生成服务运行正常' if data['backend_running'] else '生成服务已停止，网页保持在线','restarting':False}
            return route.fulfill(json=state if action=='control' else {'ok':True,'message':state['message'],'backend_start':state})
        if path=='/api/config':
            return route.fulfill(json={'resolutions':[SPEC],'defaults':{'resolution':SPEC,'duration':2,'steps':12},'acceleration_mode':'standard'})
        if path=='/api/status':
            return route.fulfill(json={'ready':data['backend_running'],'backend':{'ready':data['backend_running']},
                                      'backend_start':{'state':'ready' if data['backend_running'] else 'stopped','restarting':False},
                                      'h3_nodes':{'ok':True,'missing':[]},'queue':{},'works_count':230})
        if path=='/api/works/page':
            params=parse_qs(urlparse(route.request.url).query);data['requests'].append(params)
            kind=params.get('media_type',['all'])[0];query=params.get('query',[''])[0]
            works=[item for item in data['items'] if (kind=='all' or item['media_type']==kind)
                   and (not query or query in item['filename'] or query in item['prompt'])]
            works.sort(key=lambda item:item['created_at'],reverse=params.get('order',['desc'])[0]=='desc')
            offset,limit=int(params['offset'][0]),int(params['limit'][0])
            return route.fulfill(json={'items':works[offset:offset+limit],'total':len(works)})
        if path=='/api/jobs' or path=='/api/job-history':
            return route.fulfill(json={'items':data['jobs'],'total':len(data['jobs'])})
        if path=='/api/job-stats':
            return route.fulfill(json={'today_completed':0})
        if path=='/api/generate-upload':
            data['submitted'].append(route.request.post_data_buffer.decode('utf-8',errors='replace'))
            job={'id':'browser-job','status':'queued','prompt':'浏览器生成测试','created_at':time.time(),
                 'resolution':SPEC,'duration':2,'steps':12}
            data['jobs'].insert(0,job)
            return route.fulfill(json=job)
        if path=='/api/jobs/browser-job':
            return route.fulfill(json=data['jobs'][0])
        if path=='/api/image-studio/jobs/original-job':
            return route.fulfill(json={'id':'original-job','prompt':'原图编辑描述','size':'800x600','steps':12,'seed':0,'total':2,'references':[]})
        if path.startswith('/api/image-studio/images/') and not path.endswith('/file'):
            image_id=path.split('/')[-1]
            if route.request.method=='DELETE':
                data['items'][:]=[item for item in data['items'] if item['id']!=image_id]
                return route.fulfill(json={'deleted':True})
            return route.fulfill(json=next(item for item in data['items'] if item['id']==image_id))
        if path=='/api/clone/config':
            return route.fulfill(json={'resolutions':[SPEC],'models':{},'depth_models':[],
                                      'settings':{'steps':12,'seed':'','upscale':False,'depth_mode':'portrait','depth_model':'small'}})
        if path=='/api/clone/tasks':
            return route.fulfill(json={'items':[],'paused':False})
        return route.fallback()

    page.route('**/api/**',api)
    page.route('**/api/image-studio/images/*/file',lambda route:route.fulfill(body=b'browser-download-test',content_type='image/png'))
    page.goto(base+'/')
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select")?.options.length === 1')
    OUT.mkdir(exist_ok=True,parents=True)
    return page,base,data,errors,dialogs


def test_shared_navigation_theme_iframes_and_startup_preserves_providers(studio):
    page,_,data,errors,dialogs=install(studio)
    for name in ('overview','workbench','image','works'):
        page.locator(f'.dock [data-target="{name}"]').click()
        expect(page.locator(f'.page[data-page="{name}"]')).to_have_class('page active')
        if name=='image':
            expect(page.frame_locator('.image-studio-frame').locator('#prompt-editor')).to_be_visible()
    expect(page.locator('.dock [data-target=clone],.page[data-page=clone]')).to_have_count(0)
    assert not any(name=='save_assistant_providers' for name,_ in data['commands'])
    expect(page.locator('.dock [data-target="settings"]')).to_be_visible()
    page.locator('.dock [data-target="overview"]').click()
    page.locator('.theme-switch').click()
    expect(page.locator('#minimax-plan')).to_have_class('theme-ivory')
    page.reload()
    expect(page.locator('#minimax-plan')).to_have_class('theme-ivory')
    assert not errors,errors
    assert not dialogs,dialogs


def test_managed_home_buttons_and_server_side_acceleration_restart(studio):
    page,_,data,errors,dialogs=install(studio,managed=True)
    expect(page.locator('.start-service')).to_be_disabled()
    expect(page.locator('.stop-service')).to_be_enabled()
    expect(page.locator('.restart-service')).to_be_enabled()
    page.locator('.stop-service').click()
    expect(page.locator('.start-service')).to_be_enabled()
    expect(page.locator('.stop-service')).to_be_disabled()
    expect(page.locator('.hero-status strong')).to_have_text('生成服务已停止')
    page.locator('.start-service').click()
    expect(page.locator('.stop-service')).to_be_enabled()
    page.locator('.restart-service').click()
    page.wait_for_function('!document.querySelector(".restart-service").disabled')
    assert data['service_actions']==['stop','start','restart']
    page.locator('.dock [data-target=settings]').click()
    page.locator('[data-setting=generation]').click()
    page.locator('.performance-acceleration').select_option('sage_attention')
    expect(page.locator('.performance-settings-state')).to_contain_text('已保存')
    assert data['service_actions']==['stop','start','restart','restart']
    assert not errors and not dialogs,{'errors':errors,'dialogs':dialogs}
    OUT.mkdir(exist_ok=True,parents=True);page.locator('.dock [data-target=overview]').click()
    page.screenshot(path=str(OUT/'managed-service-home.png'))


def test_generation_clear_and_fullscreen(studio):
    page,_base,data,errors,dialogs=install(studio)
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('[data-work-mode="keyframes"]').click()
    page.locator('#creation-prompt-editor').fill('浏览器生成测试')
    page.locator('.generate').click()
    expect(page.locator('.task-list')).to_contain_text('browser-')
    page.wait_for_function('document.querySelector(".task-list").textContent.includes("排队")')
    assert len(data['submitted'])==1
    assert '浏览器生成测试' in data['submitted'][0]
    assert page.evaluate('localStorage.getItem("minimax-active-generation-engine")')=='local'
    page.locator('.clear-creation-input').click()
    expect(page.locator('.work-prompt')).to_have_value('')
    expect(page.locator('.task-list')).to_contain_text('browser-')
    page.locator('.task-rail-toggle').click()
    expect(page.locator('.task-rail-toggle')).to_have_attribute('aria-expanded','false')
    page.locator('.task-rail-toggle').click()
    assert page.locator('.stop-service').is_disabled()
    page.keyboard.press('F11')
    page.wait_for_function('Boolean(document.fullscreenElement)')
    page.keyboard.press('F11')
    page.wait_for_function('!document.fullscreenElement')
    assert not errors,errors
    assert not dialogs,dialogs


def test_custom_default_steps_save_reload_and_validate(studio):
    page,_,data,errors,dialogs=install(studio)
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="generation"]').click()
    steps=page.locator('.performance-default-steps')
    presets=page.locator('.performance-default-steps-preset')
    assert presets.locator('option').evaluate_all('(options) => options.filter(option => option.value).map(option => option.value)')==['8','12','16','20','30','50']
    for value in ('8','12','16','20','30','50'):
        presets.select_option(value)
        expect(steps).to_have_value(value)
        expect(presets).to_be_enabled()
        assert data['settings']['default_steps']==int(value)
    for value in ('27','50'):
        steps.fill(value)
        steps.press('Tab')
        page.wait_for_function('(value) => document.querySelector(".performance-default-steps").value === value && document.querySelector(".performance-settings-state").textContent.includes("已保存")',arg=value)
        assert data['settings']['default_steps']==int(value)
        expect(page.locator('.steps-input')).to_have_value(value)
        page.reload()
        expect(steps).to_have_value(value)
    commands=len(data['commands'])
    for value in ('','3','12.5'):
        steps.fill(value)
        steps.press('Tab')
        expect(page.locator('.performance-settings-state')).to_have_text('请输入不小于 4 的整数步数')
        assert len(data['commands'])==commands
        assert data['settings']['default_steps']==50
    steps.fill('50')
    OUT.mkdir(parents=True,exist_ok=True)
    steps.locator('..').locator('..').screenshot(path=str(OUT/'default-sampling-steps.png'))
    assert not errors,errors
    assert not dialogs,dialogs


@pytest.mark.parametrize('mode,fixed_steps',[('vsa_4step','4'),('turbo_8step','8')])
def test_default_steps_presets_preserve_fixed_acceleration(studio,mode,fixed_steps):
    page,_,data,errors,dialogs=install(studio)
    data['settings']['acceleration_mode']=mode
    page.route('**/api/config',lambda route:route.fulfill(json={
        'resolutions':[SPEC],'defaults':{'resolution':SPEC,'duration':2,'steps':12},'acceleration_mode':mode}))
    page.reload()
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="generation"]').click()
    preset=page.locator('.performance-default-steps-preset')
    preset.select_option('50')
    expect(preset).to_be_enabled()
    assert data['settings']['default_steps']==50
    expect(page.locator('.steps-input')).to_have_value(fixed_steps)
    expect(page.locator('.steps-input')).to_be_disabled()
    assert not errors,errors
    assert not dialogs,dialogs


def test_server_settings_save_reload_and_assistant_edit_without_key_echo(studio):
    page,_,data,errors,dialogs=install(studio)
    page.locator('.dock [data-target="settings"]').click()
    expect(page.locator('.page[data-page="settings"]')).to_be_visible()
    page.locator('[data-setting="app"]').click()
    page.locator('.appearance-reduce-motion').click()
    expect(page.locator('.appearance-reduce-motion')).to_have_attribute('aria-pressed','true')
    page.locator('[data-setting="generation"]').click()
    page.locator('.performance-default-steps').fill('16')
    page.locator('.performance-default-steps').press('Tab')
    page.wait_for_function('document.querySelector(".performance-settings-state").textContent.includes("已保存")')
    assert data['settings']['default_steps']==16
    expect(page.locator('.appearance-reduce-motion')).to_have_attribute('aria-pressed','true')
    page.reload()
    expect(page.locator('.performance-default-steps')).to_have_value('16')
    page.locator('[data-setting="assistant"]').click()
    page.locator('.add-provider').click()
    page.locator('.provider-config-name').fill('浏览器助手')
    page.locator('.provider-base-url').fill('https://example.com/v1')
    page.locator('.provider-api-key').fill('test-browser-key')
    page.locator('.manual-model').fill('flash')
    page.locator('.add-model').click()
    page.locator('.save-provider').click()
    expect(page.locator('.provider-dialog')).not_to_be_visible()
    expect(page.locator('.provider-choice-card')).to_contain_text('浏览器助手')
    assert 'test-browser-key' not in page.evaluate('JSON.stringify(localStorage)')
    page.reload()
    page.locator('[data-setting="assistant"]').click()
    page.locator('.provider-choice-card').get_by_role('button', name='编辑', exact=False).click()
    expect(page.locator('.provider-api-key')).to_have_value('')
    page.locator('.provider-config-name').fill('改名后助手')
    page.locator('.save-provider').click()
    expect(page.locator('.provider-choice-card')).to_contain_text('改名后助手')
    page.locator('.provider-choice-card').get_by_role('button', name='编辑', exact=False).click()
    page.locator('.delete-provider').click()
    expect(page.locator('.provider-choice-card')).to_have_count(0)
    assert not any(name in ('unprotect_assistant_key','protect_assistant_key') for name,_ in data['commands'])
    assert not errors,errors
    assert not dialogs,dialogs


def test_public_owner_unlocks_full_settings_and_can_log_out(studio):
    page,base,data,errors,dialogs=install(studio,public=True)
    qwen_requests=[]
    page.on('request',lambda request:qwen_requests.append(request.url) if '/api/qwen/' in request.url else None)
    public_script=Path(__file__).resolve().parents[1]/'web/public-release.js'
    if public_script.exists():
        page.add_script_tag(url=base+'/assets/public-release.js',type='module')
        expect(page.locator('.public-onboarding')).to_be_visible()
    expect(page.locator('.dock [data-target="settings"]')).to_be_hidden()
    page.locator('.public-settings-entry').click()
    expect(page.locator('.owner-settings-dialog')).to_be_visible()
    page.locator('.owner-settings-dialog input').fill('incorrect')
    page.locator('.owner-settings-dialog [type="submit"]').click()
    expect(page.locator('.owner-settings-status')).to_contain_text('不正确')
    page.locator('.owner-settings-dialog input').fill('fixture-owner-code')
    page.locator('.owner-settings-dialog [type="submit"]').click()
    expect(page.locator('.page[data-page="settings"]')).to_be_visible()
    if public_script.exists():
        page.add_script_tag(url=base+'/assets/public-release.js',type='module')
        expect(page.locator('.public-onboarding')).to_be_attached()
    expect(page.locator('.page[data-page="settings"]')).to_be_visible()
    expect(page.locator('[data-setting="qwen-api"]')).to_be_hidden()
    page.locator('.settings-search').fill('旧项目位置')
    expect(page.locator('.settings-search-results')).to_contain_text('没有找到设置项')
    page.locator('.settings-search').fill('')
    expect(page.locator('.performance-default-steps')).to_be_visible()
    page.locator('.performance-default-steps').fill('16')
    page.locator('.performance-default-steps').press('Tab')
    page.wait_for_function('document.querySelector(".performance-settings-state").textContent.includes("已保存")')
    assert data['settings']['default_steps']==16
    assert 'fixture-owner-code' not in page.evaluate('JSON.stringify(localStorage)')
    page.locator('.public-settings-entry').click()
    expect(page.locator('.dock [data-target="settings"]')).to_be_hidden()
    expect(page.locator('.public-settings-entry')).to_have_text('实例设置')
    assert not errors,errors
    assert not dialogs,dialogs
    assert not qwen_requests,qwen_requests


def test_image_library_pagination_download_and_reedit(studio):
    page,_,data,errors,dialogs=install(studio)
    page.locator('.dock [data-target="works"]').click()
    expect(page.locator('.work-card')).to_have_count(24)
    page.locator('.works-page-size').select_option('200')
    expect(page.locator('.work-card')).to_have_count(200)
    page.locator('[data-works-page="next"]').click()
    expect(page.locator('.work-card')).to_have_count(30)
    page.locator('[data-works-type="image"]').click()
    expect(page.locator('.work-card')).to_have_count(115)
    assert data['requests'][-1]['offset']==['0']
    card=page.locator('.work-card').first
    with page.expect_download() as download:
        card.get_by_role('button',name='下载',exact=True).click()
    assert download.value.suggested_filename.endswith('.png')
    card.get_by_role('button',name='重新编辑',exact=True).click()
    frame=page.frame_locator('.image-studio-frame')
    expect(frame.locator('#prompt')).to_have_value('原图编辑描述')
    expect(frame.locator('#seed')).to_have_value('0')
    expect(frame.locator('#count')).to_have_value('2')
    assert not errors,errors
    assert not dialogs,dialogs


@pytest.mark.parametrize('width,height',[(1920,1080),(1280,800),(960,640),(700,700),(390,844),(320,568)])
def test_same_workbench_on_desktop_and_mobile(studio,width,height):
    page,_,_,errors,dialogs=install(studio)
    page.set_viewport_size({'width':width,'height':height})
    for name in ('overview','workbench','works','settings'):
        page.locator(f'.dock [data-target="{name}"]').click()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        expect(page.locator(f'.dock [data-target="{name}"]')).to_be_in_viewport()
        page.screenshot(path=str(OUT/f'{name}-{width}.png'))
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('.generate').scroll_into_view_if_needed()
    expect(page.locator('.generate')).to_be_in_viewport()
    assert not errors,errors
    assert not dialogs,dialogs


def test_browser_can_browse_all_settings_without_configuration_writes(studio):
    page,_,data,errors,dialogs=install(studio,admin=False)
    page.locator('.dock [data-target="settings"]').click()
    expect(page.locator('[data-setting="generation"]')).to_have_attribute('aria-current','page')
    expect(page.locator('[data-setting-pane="engine"]')).to_be_visible()
    expect(page.locator('.performance-default-steps')).to_have_value('12')
    expect(page.locator('.performance-default-steps')).to_be_disabled()
    for group in ('connection','cluster','lan','assistant','assistant-models','api-config',
                  'qwen-api','files','upload-cache','app','diagnostics'):
        page.locator(f'[data-setting="{group}"]').click()
        expect(page.locator(f'[data-setting="{group}"]')).to_have_attribute('aria-current','page')
    about=page.locator('[data-setting-pane="about"]')
    expect(about.get_by_role('heading',name='开发者',exact=True)).to_be_visible()
    expect(about.get_by_text('江凯绅 Leo.J',exact=True)).to_be_visible()
    expect(about.get_by_role('link',name='15085152352')).to_have_attribute('href','tel:15085152352')
    page.evaluate("navigator.clipboard.writeText = async text => { window.copiedContact = text; }")
    copy=about.get_by_role('button',name='复制联系方式')
    copy.click()
    expect(copy).to_have_text('已复制')
    assert page.evaluate('window.copiedContact')=='15085152352'
    expect(about.get_by_text('MiniMax H3 模型 © 2026 MiniMax',exact=True)).to_be_visible()
    expect(page.locator('.settings-nav-group')).to_be_visible()
    expect(page.locator('[data-setting="works-storage"],[data-setting-pane="works-storage"]')).to_have_count(0)
    page.locator('.settings-search').fill('本机保存目录')
    expect(page.locator('.settings-search-results')).to_contain_text('没有找到设置项')
    page.locator('.settings-search').fill('')
    page.locator('.settings-nav-group summary').click()
    page.locator('[data-setting="workflows"]').click()
    expect(page.locator('[data-setting-pane="workflows"]')).to_contain_text('工作流预设')
    page.locator('.settings-search').fill('默认采样步数')
    page.locator('.settings-search-results button').first.click()
    expect(page.locator('[data-setting="generation"]')).to_have_attribute('aria-current','page')
    page.locator('[data-setting="app"]').click()
    page.locator('.appearance-reduce-motion').click()
    expect(page.locator('.appearance-reduce-motion')).to_have_attribute('aria-pressed','true')
    page.reload()
    expect(page.locator('.page[data-page="settings"]')).to_be_visible()
    expect(page.locator('[data-setting="generation"]')).to_have_attribute('aria-current','page')
    page.locator('[data-setting="app"]').click()
    expect(page.locator('.appearance-reduce-motion')).to_have_attribute('aria-pressed','true')
    assert not data['commands'],data['commands']
    assert not errors,errors
    assert not dialogs,dialogs


def test_local_works_storage_path_actions_and_save(studio):
    page,base,_,errors=studio
    storage={'works_directory':r'D:\作品', 'shared_directory':r'\\studio\团队作品'}
    saves=[]

    def native_page(route):
        response=route.fetch()
        bridge="""<script>
        const invokeFixture=window.__TAURI__.core.invoke;
        window.pathActions=[];
        window.__TAURI__.core.invoke=(name,args={})=>{
          if (name==='lan_device_identity') return Promise.resolve('desktop-fixture');
          if (name==='pick_works_storage_directory') {
            pathActions.push({name,...args});
            return Promise.resolve(args.shared ? '//studio/新项目' : 'D:/项目/新作品');
          }
          if (name==='open_collaboration_path' || name==='open_generated_directory') pathActions.push({name,...args});
          return invokeFixture(name,args);
        };
        </script>"""
        route.fulfill(response=response,body=response.text().replace('</head>',bridge+'</head>',1))

    def storage_api(route):
        if route.request.method == 'POST':
            saves.append(route.request.post_data_json)
            storage.update(saves[-1])
        route.fulfill(json=storage)

    page.route('**/desktop/index.html',native_page)
    page.route('**/api/lan/info',lambda route:route.fulfill(json={'device_id':'desktop-fixture'}))
    page.route('**/api/lan/local/storage',storage_api)
    page.set_viewport_size({'width':1560,'height':900})
    page.goto(base+'/desktop/index.html')
    page.locator('.dock [data-target="settings"]').click()
    page.locator('.settings-search').fill('本机保存目录')
    page.locator('.settings-search-results button').first.click()
    local=page.get_by_label('本机保存目录',exact=True)
    shared=page.get_by_label('其他设备访问路径',exact=True)
    expect(local).to_have_value(storage['works_directory'])
    expect(shared).to_have_value(storage['shared_directory'])
    assert abs(local.bounding_box()['y'] - shared.bounding_box()['y']) < 2
    page.get_by_role('button',name='更换本机保存目录').click()
    expect(local).to_have_value('D:/项目/新作品')
    page.get_by_role('button',name='打开本机保存目录').click()
    page.get_by_role('button',name='更换其他设备访问路径').click()
    expect(shared).to_have_value('//studio/新项目')
    page.get_by_role('button',name='打开其他设备访问路径').click()
    local.fill('')
    page.get_by_role('button',name='打开本机保存目录').click()
    shared.fill('')
    expect(page.get_by_role('button',name='打开其他设备访问路径')).to_be_disabled()
    assert page.evaluate('window.pathActions') == [
        {'name':'pick_works_storage_directory','currentPath':storage['works_directory'],'shared':False},
        {'name':'open_collaboration_path','path':'D:/项目/新作品'},
        {'name':'pick_works_storage_directory','currentPath':storage['shared_directory'],'shared':True},
        {'name':'open_collaboration_path','path':'//studio/新项目'},
        {'name':'open_generated_directory'},
    ]

    page.set_viewport_size({'width':390,'height':844})
    assert local.bounding_box()['y'] < shared.bounding_box()['y']
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    new_paths={'works_directory':r'D:\项目\长片成片\2026\制作组\最终版本',
               'shared_directory':r'\\studio\项目\长片成片\最终版本'}
    local.fill(new_paths['works_directory'])
    shared.fill(new_paths['shared_directory'])
    shared.press('Enter')
    expect(page.locator('.works-storage-status')).to_contain_text('已保存')
    assert saves == [new_paths]
    assert not errors,errors


def test_upload_cache_layout_refresh_and_clear(studio):
    page,_,_,errors,_=install(studio)
    usage={'count':24,'bytes':12 * 1024 ** 2}
    requests=[]

    def cache_api(route):
        requests.append(route.request.method)
        if route.request.method=='DELETE':
            usage.update(count=0,bytes=0)
        route.fulfill(json=usage)

    page.route('**/api/lan/local/cache',cache_api)
    page.set_viewport_size({'width':390,'height':844})
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="upload-cache"]').click()
    panel=page.locator('[data-setting-pane="upload-cache"]')
    count=panel.locator('[data-cache-count]')
    size=panel.locator('[data-cache-bytes]')
    expect(count).to_have_text('24 个')
    expect(size).to_have_text('12.0 MB')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

    usage.update(count=3,bytes=512)
    panel.get_by_role('button',name='刷新用量').click()
    expect(count).to_have_text('3 个')
    expect(size).to_have_text('512 B')
    clear=panel.get_by_role('button',name='清理上传缓存')
    clear.click()
    expect(count).to_have_text('0 个')
    expect(size).to_have_text('0 B')
    expect(panel.get_by_role('status')).to_have_text('上传缓存已清理。')
    expect(clear).to_be_disabled()
    assert requests==['GET','GET','DELETE']
    assert not errors,errors


def test_running_older_service_supports_same_ui_without_restart(studio):
    page,_,data,errors,dialogs=install(studio,compatibility=True)
    page.locator('.dock [data-target="works"]').click()
    expect(page.locator('.work-card')).to_have_count(24)
    expect(page.locator('.dock [data-target="settings"]')).to_be_hidden()
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('#creation-prompt-editor').fill('旧服务继续创作')
    page.reload()
    expect(page.locator('.work-prompt')).to_have_value('旧服务继续创作')
    assert not any(name=='save_assistant_providers' for name,_ in data['commands'])
    assert not errors,errors
    assert not dialogs,dialogs


def test_lan_generation_uses_server_assistant_without_receiving_key(studio):
    page,_,data,errors,dialogs=install(studio,admin=False)
    data['providers']=[{'id':'server-managed','name':'服务器助手','baseUrl':'http://remote-service.invalid',
                        'defaultModel':'server','models':['server'],'serverManaged':True,'enabled':True}]
    page.reload()
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('[data-work-mode="keyframes"]').click()
    page.locator('#creation-prompt-editor').fill('海边行走的小猫')
    page.locator('.generate').click()
    expect(page.locator('.task-list')).to_contain_text('browser-')
    assert any(name=='optimize_server_prompt' for name,_ in data['commands'])
    assert not any(name=='unprotect_assistant_key' for name,_ in data['commands'])
    assert 'A cat walks on a beach' in data['submitted'][0]
    assert not errors,errors
    assert not dialogs,dialogs


def test_existing_web_draft_migrates_without_erasing_saved_modes_or_tasks(studio):
    page,_,_,errors,dialogs=install(studio)
    page.evaluate('''() => {
      localStorage.removeItem('minimax-workbench-draft');
      localStorage.setItem('minimax-web-video-draft-v1',JSON.stringify({prompt:'之前保存的需求',mode:'keyframes',duration:4,steps:16,seed:123}));
      localStorage.setItem('minimax-compute-node-enabled-v1','true');
      localStorage.setItem('minimax-cloud-h3-tasks',JSON.stringify([{id:'old-cloud-task',status:'running'}]));
    }''')
    page.reload()
    page.locator('.dock [data-target="workbench"]').click()
    expect(page.locator('.work-prompt')).to_have_value('之前保存的需求')
    expect(page.locator('.duration-input')).to_have_value('4')
    expect(page.locator('.seed-input')).to_have_value('123')
    assert page.evaluate('localStorage.getItem("minimax-compute-node-enabled-v1")')=='true'
    assert json.loads(page.evaluate('localStorage.getItem("minimax-cloud-h3-tasks")'))==[{'id':'old-cloud-task','status':'running'}]
    assert not errors,errors
    assert not dialogs,dialogs


def test_model_provisioning_and_verification_percentage_in_center(studio):
    page,base,data,errors,_=install(studio)
    job={'id':'browser-job','status':'running','message':'VSA 模型下载 · 37/100 MB','created_at':time.time(),
         'resolution':SPEC,'duration':5,'steps':4,'progress':37,
         'model_preparation':{'model':'FastH3 VSA','phase':'download','percent':37,'message':'VSA 模型下载 · 37/100 MB'}}
    data['jobs']=[job]
    page.locator('.dock [data-target="workbench"]').click()
    page.locator('.task-card[data-job-id="browser-job"]').click()
    expect(page.locator('.preview-title')).to_have_text('正在补齐生成模型')
    expect(page.locator('.preview-sampling-label')).to_be_visible()
    expect(page.locator('.preview-sampling-label')).to_have_text('补齐 37%')
    expect(page.locator('.preview-message')).to_contain_text('37/100 MB')
    job['model_preparation']={'model':'FastH3 VSA','phase':'verify','percent':65,'message':'正在验证SHA-256'}
    job['message']='正在验证SHA-256';job['progress']=65
    expect(page.locator('.preview-title')).to_have_text('正在校验生成模型',timeout=30000)
    expect(page.locator('.preview-sampling-label')).to_have_text('校验 65%')
    OUT.mkdir(exist_ok=True,parents=True);page.screenshot(path=str(OUT/'model-provisioning-fixture.png'))
    assert not errors,errors


def test_cloud_video_retention_options_save_and_reload(studio):
    page, _, _, errors, _ = install(studio)
    policy = {'hours':0}
    page.route('**/api/workbench/command/storage_paths', lambda route:route.fulfill(json={
        'output':'test/output','database':'test/jobs.sqlite3','video_retention_hours':policy['hours']}))

    def save(route):
        policy.update(route.request.post_data_json)
        route.fulfill(json=policy)

    page.route('**/api/workbench/command/set_video_retention', save)
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="files"]').click()
    select = page.get_by_role('combobox', name='云端视频自动清理')
    expect(select).to_have_value('0')
    assert select.locator('option:not([disabled])').all_text_contents() == [
        '不清理', '2 小时', '4 小时', '6 小时', '12 小时',
    ]
    for hours in (2,4,6,12,0):
        with page.expect_response('**/api/workbench/command/set_video_retention'):
            select.select_option(str(hours))
        expect(page.locator('.video-retention-state')).to_have_text('已保存')
        assert policy == {'hours':hours}
    page.reload()
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="files"]').click()
    expect(select).to_have_value('0')
    assert not errors


def test_nsfw_setting_refreshes_video_workflow_menu(studio):
    page, _, data, errors, _ = install(studio)
    adult = {"id": "mystic-fl-flow", "name": "Mystic", "type": "视频", "ready": True,
             "supported": True, "route": "FL2VA", "steps": 20}

    def workflows(route):
        enabled = data["settings"]["nsfw_enabled"]
        route.fulfill(json={"defaults": {"视频": adult["id"] if enabled else ""},
                            "workflows": [adult] if enabled else []})

    def set_nsfw(route):
        data["settings"]["nsfw_enabled"] = route.request.post_data_json["enabled"]
        route.fulfill(json=data["settings"])

    page.route("**/api/workflows", workflows)
    page.route("**/api/workbench/command/set_nsfw_enabled", set_nsfw)
    page.locator('.dock [data-target="settings"]').click()
    page.locator('[data-setting="generation"]').click()
    page.locator('[data-setting-pane="performance"] .settings-advanced > summary').click()
    toggle = page.locator(".performance-nsfw")
    option = page.locator('.video-workflow-select option[value="mystic-fl-flow"]')
    expect(option).to_have_count(0)
    expect(toggle).to_have_attribute("aria-pressed", "false")
    with page.expect_response("**/api/workbench/command/set_nsfw_enabled"):
        toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(option).to_have_count(1)
    toggle.click()
    expect(option).to_have_count(0)
    assert not errors
