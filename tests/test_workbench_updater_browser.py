"""更新弹窗必须安装自己展示的版本，而非后台刚发现的最新版。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tmp/ui-test-deps'))
from playwright.sync_api import expect, sync_playwright


@pytest.fixture
def updater_page():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.set_content('''
            <select id="updatePolicy"><option>automatic</option></select>
            <select id="updateNetworkMode"><option>direct</option></select>
            <input id="updateManualProxy"><div class="settings-proxy-setting"></div>
            <p class="update-state"></p><p class="update-result"></p>
            <p class="update-version"></p><p class="update-notes"></p>
            <button class="update-install" hidden>安装</button>
            <button class="update-check">检查</button>
            <button class="title-update-check">更新</button>
        ''')
        page.evaluate('''() => {
          window.calls=[]; window.version='0.4.141'; window.failInstall=false;
          window.setInterval=fn=>{window.periodicCheck=fn; return 1;};
          window.__TAURI__={core:{invoke:async(command,args)=>{
            calls.push({command,args});
            if(command==='get_update_settings')return {policy:'automatic',networkMode:'direct'};
            if(command==='check_workbench_update')return {
              latestVersion:version,currentVersion:'0.4.140',available:true,
              downloaded:true,notes:'test',message:'更新已下载，可以安装'};
            if(command==='install_workbench_update'){
              if(failInstall)throw new Error('下载失败，请重试');
              return new Promise(resolve=>{window.finishInstall=resolve;});
            }
          }}};
        }''')
        page.add_script_tag(path=str(ROOT / 'desktop-workbench/src/updater-ui.js'), type='module')
        expect(page.locator('.workbench-update-dialog')).to_be_visible()
        yield page
        assert not errors, errors
        browser.close()


def test_open_modal_keeps_version_when_another_check_finds_new_release(updater_page):
    page = updater_page
    page.evaluate("version='0.4.142'")
    page.locator('.update-check').click()
    expect(page.locator('.update-version')).to_contain_text('0.4.142')
    expect(page.locator('.workbench-update-dialog .version')).to_contain_text('0.4.141')
    page.locator('.apply').click()
    page.wait_for_function("calls.some(c=>c.command==='install_workbench_update')")
    assert page.evaluate("calls.filter(c=>c.command==='install_workbench_update').at(-1).args") == {
        'expectedVersion': '0.4.141'}
    expect(page.locator('.apply')).to_be_disabled()
    expect(page.locator('.later')).to_be_disabled()
    expect(page.locator('.activity')).to_contain_text('缺失或损坏时会重新下载')


def test_install_failure_allows_retry_for_same_version(updater_page):
    page = updater_page
    page.evaluate('failInstall=true')
    page.locator('.apply').click()
    expect(page.locator('.activity')).to_contain_text('下载失败，请重试')
    expect(page.locator('.apply')).to_be_enabled()
    expect(page.locator('.later')).to_be_enabled()
    page.evaluate('failInstall=false')
    page.locator('.apply').click()
    assert page.evaluate("calls.filter(c=>c.command==='install_workbench_update').map(c=>c.args.expectedVersion)") == [
        '0.4.141', '0.4.141']


def test_background_poll_does_not_replace_open_update(updater_page):
    page = updater_page
    before = page.evaluate('calls.length')
    page.evaluate('periodicCheck()')
    assert page.evaluate('calls.length') == before


def test_settings_install_button_passes_prepared_version(updater_page):
    page = updater_page
    page.locator('.later').click()
    page.locator('.update-install').click()
    page.wait_for_function("calls.some(c=>c.command==='install_workbench_update')")
    assert page.evaluate("calls.filter(c=>c.command==='install_workbench_update').at(-1).args.expectedVersion") == '0.4.141'
