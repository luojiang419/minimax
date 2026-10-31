"""实际父工作台与图片 iframe 联动，验证原生下载命令及明确反馈。"""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.test_cloud_h3_browser import BRIDGE

pytest_plugins = ('tests.test_image_studio_viewer_browser',)
ROOT = Path(__file__).resolve().parents[1]
IMAGE_ID = 'a'*32


def open_native(studio, result):
    page, base, data, errors = studio
    data['images'][0]['id'] = IMAGE_ID
    script = BRIDGE + '''<script>
    const originalInvoke=window.__TAURI__.core.invoke;
    window.nativeRequests=[];window.nativeResult=RESULT;
    window.__TAURI__.core.invoke=async(command,args)=>{
      if(command==='service_status')return {running:true,web_url:location.origin};
      if(command==='download_node_work'){
        window.nativeRequests.push(args);
        if(window.nativeResult==='error')throw new Error('测试保存失败');
        if(window.nativeResult==='pending')return new Promise(resolve=>window.finishNative=resolve);
        return window.nativeResult;
      }
      return originalInvoke(command,args);
    };
    </script>'''.replace('RESULT', json.dumps(result))
    html = (ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8')
    page.route('**/desktop/index.html', lambda route: route.fulfill(
        body=html.replace('<head>', '<head>'+script, 1), content_type='text/html'))
    page.goto(base+'/desktop/index.html')
    page.locator('.dock [data-target="image"]').click()
    page.wait_for_function('document.querySelector(".image-studio-frame").contentDocument?.querySelector("#preview")?.naturalWidth===800')
    return page, page.frame_locator('.image-studio-frame'), errors


@pytest.mark.parametrize('result, message', [
    ({'saved': True, 'path': 'C:/Pictures/original.png'}, '原图已保存：C:/Pictures/original.png'),
    ({'saved': False}, '已取消保存'),
    ('error', '原图下载失败：测试保存失败'),
    ({}, '保存接口未返回有效结果'),
])
def test_native_download_uses_parent_command_and_keeps_page(studio, result, message):
    page, frame, errors = open_native(studio, result)
    downloads = []
    page.on('download', lambda download: downloads.append(download))
    frame.locator('#download').click()
    expect(frame.locator('#notice')).to_contain_text(message)
    expect(frame.locator('#download')).to_be_enabled()
    requests = page.evaluate('window.nativeRequests')
    assert requests == [{'baseUrl': studio[1], 'output': f'/api/image-studio/images/{IMAGE_ID}/file',
                         'suggestedFilename': f'qwen-{IMAGE_ID}.png'}]
    assert not downloads
    assert not frame.locator('#imageDialog').evaluate('el=>el.open')
    page.evaluate("window.nativeResult={saved:true,path:'C:/Pictures/retry.png'}")
    frame.locator('#download').click()
    expect(frame.locator('#notice')).to_contain_text('原图已保存：C:/Pictures/retry.png')
    assert not errors, errors


def test_pending_native_download_locks_clicked_image_and_rejects_foreign_messages(studio):
    page, frame, errors = open_native(studio, 'pending')
    page.evaluate("window.postMessage({type:'image-studio-download',nonce:'foreign',imageId:'a'.repeat(32)},'*')")
    frame.locator('#download').click()
    expect(frame.locator('#download')).to_have_text('等待保存…')
    expect(frame.locator('#download')).to_be_disabled()
    frame.locator('#gallery [data-image-id="b"]').click()
    frame.locator('#download').evaluate('el=>el.click()')
    assert len(page.evaluate('window.nativeRequests')) == 1
    assert page.evaluate('window.nativeRequests[0].output').endswith(IMAGE_ID+'/file')
    page.evaluate("window.finishNative({saved:false})")
    expect(frame.locator('#notice')).to_have_text('已取消保存')
    expect(frame.locator('#download')).to_be_enabled()
    assert not errors, errors
