"""真实同源 Web 管理端账号操作与用户视频播放，复用桌面端源。"""
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from uuid import uuid4

import httpx
import uvicorn
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'.tmp/ui-test-deps'))
from playwright.sync_api import sync_playwright
from cloud_service.app import create_app
from cloud_service.config import Config
from cloud_service.db import Audit, CloudJob, User, Wallet
from cloud_service.security import hash_password
from tests.test_cloud_service import FakeUpstream


def main():
    with tempfile.TemporaryDirectory() as directory:
        tmp=Path(directory)
        config=Config(f"sqlite:///{(tmp/'test.db').as_posix()}",'x'*48,'','mock',10000,tmp/'objects',False,('*',),'','',587,'','','')
        upstream=FakeUpstream();upstream.task=lambda task_id:{'task':{'status':'succeeded','content':{'url':'https://media.example.com/review.mp4'}}}
        app=create_app(config,upstream)
        with app.state.sessions() as session:
            admin_id=str(uuid4());legacy_id=str(uuid4())
            session.add_all([User(id=admin_id,email='admin@example.com',name='rootadmin',password_hash=hash_password('admin-pass-123'),role='admin'),
                             User(id=legacy_id,email='legacy@example.com',name='原有账号',password_hash=hash_password('legacy-pass'),role='user')])
            session.flush();session.add_all([Wallet(user_id=admin_id),Wallet(user_id=legacy_id)]);session.commit()
        listener=socket.socket();listener.bind(('127.0.0.1',0));base=f'http://127.0.0.1:{listener.getsockname()[1]}'
        server=uvicorn.Server(uvicorn.Config(app,log_level='error',timeout_graceful_shutdown=2))
        thread=threading.Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True);thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.05)
            assert server.started
            with httpx.Client(base_url=base) as api:
                registration=api.post('/auth/register',json={'username':'新注册用户','email':'new@example.com','password':'REDACTED_SECRET'})
                registration.raise_for_status();user_id=registration.json()['user']['id']
                tokens=api.post('/auth/login',json={'username':'新注册用户','password':'REDACTED_SECRET'}).json()
                with app.state.sessions() as session:
                    for index in range(6):
                        session.add(CloudJob(id=str(uuid4()),user_id=legacy_id,request_key=str(uuid4()),payload_ref='historic.json',
                            resolution='768P',ratio='16:9',duration=4,quoted_points=80,charged_points=80 if index<5 else 0,
                            status='succeeded' if index<5 else 'failed',upstream_id='historic-'+str(index),
                            result_url='https://media.example.com/review.mp4'))
                    for index in range(7):
                        session.add(CloudJob(id=str(uuid4()),user_id=user_id,request_key=str(uuid4()),payload_ref='test.json',
                            resolution='480P',ratio='16:9',duration=4,quoted_points=40,charged_points=40,status='succeeded' if index<6 else 'failed',
                            upstream_id='browser-'+str(index),result_url='https://media.example.com/review.mp4'))
                    session.commit()
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(channel='msedge',headless=True)
                    context=browser.new_context(viewport={'width':1220,'height':800})
                    fixture=(ROOT/'tests/fixtures/mock-upstream-video.mp4').read_bytes()
                    def media_route(route):
                        value=route.request.headers.get('range','')
                        if value.startswith('bytes='):
                            start,end=value[6:].split('-',1);start=int(start or 0);end=min(int(end) if end else len(fixture)-1,len(fixture)-1)
                            route.fulfill(status=206,content_type='video/mp4',headers={'Accept-Ranges':'bytes','Content-Range':f'bytes {start}-{end}/{len(fixture)}'},body=fixture[start:end+1])
                        else:
                            route.fulfill(status=200,content_type='video/mp4',headers={'Accept-Ranges':'bytes'},body=fixture)
                    context.route('https://media.example.com/review.mp4',media_route)
                    page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                    page.goto(base+'/admin/')
                    assert page.locator('[name=server]').input_value()==base
                    page.locator('[name=username]').fill('rootadmin');page.locator('[name=password]').fill('admin-pass-123')
                    page.get_by_role('button',name='登录管理端').click()
                    page.get_by_role('heading',name='营收',exact=True).wait_for()
                    page.locator('#dock [data-page=users]').click()
                    row=page.locator('tr').filter(has_text='new@example.com');row.get_by_text('账号密码',exact=True).wait_for()
                    legacy=page.locator('tr').filter(has_text='legacy@example.com')
                    assert row.locator('[data-generated-count]').inner_text()=='6'
                    assert legacy.locator('[data-generated-count]').inner_text()=='5'
                    assert page.locator('thead th').all_text_contents()==['用户 / 邮箱','注册时间','可用积分','预占积分','生成数量','状态','操作']
                    assert legacy.locator('[data-user-tool]').count()==1
                    assert legacy.get_by_text('旧账号仅开放视频查看').is_visible()
                    legacy.get_by_role('button',name='生成视频',exact=True).click()
                    page.wait_for_function("document.querySelector('#reviewTaskPager')?.textContent.includes('6 条')")
                    assert '原有账号' in page.locator('[data-user-tool-panel]').inner_text()
                    assert '768P' in page.locator('#reviewTaskRows').inner_text()
                    page.locator('[data-review-play]:not([disabled])').first.click()
                    page.wait_for_function("document.querySelector('#reviewStage video')?.readyState>=2")
                    legacy_video=page.locator('video').element_handle()
                    page.locator('[data-review-page="1"]').click()
                    page.wait_for_function("document.querySelector('#reviewTaskPager')?.textContent.includes('第 2 /')")
                    assert legacy_video.evaluate('el=>el.paused&&!el.hasAttribute("src")')
                    (ROOT/'outputs/legacy-user-video-197').mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(ROOT/'outputs/legacy-user-video-197/legacy-video-tasks.png'))
                    page.locator('[data-user-tool-close]').click()
                    row.get_by_role('button',name='账号密码',exact=True).click()
                    page.locator('#accountActionReason').fill('用户需要找回账号密码')
                    page.get_by_role('button',name='查看密码',exact=True).click()
                    page.locator('#accountPasswordValue').wait_for()
                    assert page.locator('#accountPasswordValue').input_value()=='Original123!'
                    assert page.locator('#accountPasswordValue').get_attribute('type')=='password'
                    page.get_by_role('button',name='显示密码',exact=True).click()
                    assert page.locator('#accountPasswordValue').get_attribute('type')=='text'
                    page.get_by_role('button',name='完成并关闭').click()
                    row.get_by_role('button',name='重置密码',exact=True).click()
                    page.locator('#newAccountPassword').fill('Reset5678!')
                    page.locator('#accountActionReason').fill('用户主动申请重置密码')
                    page.get_by_role('button',name='确认重置',exact=True).click()
                    page.get_by_role('heading',name='密码已重置').wait_for()
                    assert page.locator('#accountPasswordValue').input_value()=='Reset5678!'
                    assert api.get('/wallet',headers={'Authorization':'Bearer '+tokens['access_token']}).status_code==401
                    page.get_by_role('button',name='完成并关闭').click()
                    row.get_by_role('button',name='生成视频',exact=True).click()
                    page.get_by_role('heading',name='用户生成视频').wait_for()
                    page.wait_for_function("document.querySelector('#reviewTaskPager')?.textContent.includes('7 条')")
                    page.locator('[data-review-play]:not([disabled])').first.click()
                    page.wait_for_function("document.querySelector('#reviewStage video')?.readyState>=2")
                    assert page.locator('#reviewStage video').evaluate('el=>el.videoWidth>0&&el.duration>0')
                    page.locator('#reviewStage video').evaluate('el=>el.pause()')
                    page.locator('#reviewProgress').fill('50');page.locator('#reviewProgress').dispatch_event('input')
                    page.wait_for_function('Math.abs(document.querySelector("video").currentTime-document.querySelector("video").duration/2)<.2')
                    page.locator('#reviewVolume').fill('0.3');page.locator('#reviewVolume').dispatch_event('input')
                    assert abs(page.locator('video').evaluate('el=>el.volume')-.3)<.01
                    page.locator('#reviewSpeed').select_option('2')
                    assert page.locator('video').evaluate('el=>el.playbackRate')==2
                    page.locator('[data-review-mute]').click();assert page.locator('video').evaluate('el=>el.muted')
                    page.keyboard.press('m');assert page.locator('video').evaluate('el=>!el.muted')
                    page.locator('video').dispatch_event('wheel',{'deltaY':-100})
                    assert 'scale(1.1)' in page.locator('video').get_attribute('style')
                    page.locator('[data-review-fit]').click()
                    assert 'scale(1)' in page.locator('video').get_attribute('style')
                    page.locator('[data-review-fullscreen]').click()
                    page.wait_for_function('!!document.fullscreenElement')
                    page.evaluate('document.exitFullscreen()')
                    for width,height in [(1220,800),(1000,720)]:
                        page.set_viewport_size({'width':width,'height':height})
                        assert page.locator('.user-video-review').evaluate('el=>el.scrollHeight<=el.clientHeight+1')
                        assert page.locator('[data-review-fullscreen]').evaluate('el=>el.getBoundingClientRect().bottom<=innerHeight')
                    page.screenshot(path=str(ROOT/'.tmp/operator-user-video-review.png'))
                    old_video=page.locator('video').element_handle()
                    page.locator('[data-review-page="1"]').click()
                    page.wait_for_function("document.querySelector('#reviewTaskPager')?.textContent.includes('第 2 /')")
                    assert old_video.evaluate('el=>el.paused&&!el.hasAttribute("src")')
                    page.locator('[data-user-tool-close]').click()
                    row.get_by_role('button',name='禁用账号',exact=True).click()
                    page.locator('#accountActionReason').fill('测试禁用恶意账号')
                    page.get_by_role('button',name='确认禁用',exact=True).click()
                    row.get_by_role('button',name='恢复账号',exact=True).wait_for()
                    assert api.post('/auth/login',json={'username':'新注册用户','password':'Reset5678!'}).status_code==401
                    row.get_by_role('button',name='恢复账号',exact=True).click()
                    page.locator('#accountActionReason').fill('核验后恢复账号')
                    page.get_by_role('button',name='确认恢复',exact=True).click()
                    row.get_by_role('button',name='禁用账号',exact=True).wait_for()
                    assert api.post('/auth/login',json={'username':'新注册用户','password':'Reset5678!'}).status_code==200
                    assert not errors,errors
                    with app.state.sessions() as session:
                        assert session.get(User,legacy_id).managed_account is False
                        assert session.get(User,legacy_id).password_ciphertext is None
                        assert session.get(User,legacy_id).active is True
                        assert session.query(Audit).filter_by(action='review_user_video').count()==2
                    browser.close()
                print('PASS: legacy/new user video review, new-only credentials/reset/status, real MP4 playback controls, pagination and cleanup')
        finally:
            server.should_exit=True;thread.join(timeout=5);listener.close();app.state.sessions.kw['bind'].dispose()


if __name__=='__main__':main()
