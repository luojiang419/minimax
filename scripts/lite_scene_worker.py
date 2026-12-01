"""服务器专用片场渲染进程；客户端与 H3 服务无需加载 Playwright 依赖。"""
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime/lite-render'))
from playwright.sync_api import sync_playwright

def execute(payload):
    base,options,session=payload['base'],payload['options'],payload['session']
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='msedge' if os.name=='nt' else 'chromium',headless=True,args=['--enable-unsafe-swiftshader'])
        try:
            page=browser.new_page(viewport={'width':1280,'height':820})
            page.route(base+'/**',lambda route:route.continue_(headers={**route.request.headers,'x-minimax-lan-session':session}))
            page.goto(base+'/api/lan/client/scene-page?liteRender=1')
            page.wait_for_function('Boolean(window.LiteSceneRenderer)',timeout=60000)
            page.set_default_timeout(600000)
            return page.evaluate('options=>window.LiteSceneRenderer(options)',options)
        finally:
            browser.close()

if __name__=='__main__':
    print(json.dumps(execute(json.load(sys.stdin)),ensure_ascii=True))
