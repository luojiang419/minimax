"""生成队列调度钩子：本地助手等待上一条生成（gate），API 助手提前并发准备（prefetch）。不调用生成后端。"""
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        if self.path != '/fixture':
            return super().do_GET()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(b'<!doctype html><body>queue scheduling</body>')


@pytest.fixture(params=['desktop-workbench/src', 'web'], ids=['desktop-source', 'served-web'])
def page(request):
    handler = partial(Handler, directory=str(ROOT / request.param))
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True, args=['--no-proxy-server'])
            page = browser.new_context().new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/fixture')
            yield page
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


SETUP = """async (name) => {
  const {SubmissionQueue}=await import('/submission-queue.js');
  window.log=[];window.release={};
  const hold=key=>new Promise(resolve=>{release[key]=resolve;});
  window.q=new SubmissionQueue(name,async(data,context)=>{
    log.push('run:'+data.text+(data.cached?':cached':''));
    await hold('run:'+data.text);
    await context.submitting();log.push('submitted:'+data.text);return {id:data.text};
  });
  await q.ready;await q.reconcile([]);await q.start();
}"""


def test_gate_waits_before_preparing_and_keeps_tasks_serial(page):
    page.evaluate(SETUP, 'gate')
    page.evaluate("""() => {
      q.gate=async(data,context)=>{
        log.push('gate:'+data.text);
        await context.stage('waiting','等待上一条任务生成完毕');
        await new Promise((resolve,reject)=>{release['gate:'+data.text]=resolve;
          context.signal.addEventListener('abort',()=>reject(new Error('任务已取消')));});
        context.check();
      };
    }""")
    page.evaluate("async()=>{await q.add({text:'one'});await q.add({text:'two'})}")
    page.wait_for_function("typeof release['gate:one']==='function'")
    rows = page.evaluate('q.rows()')
    assert rows[0]['phase'] == 'waiting' and rows[0]['status'] == 'running'
    # 等待期间不开始准备提示词，也不提前处理下一条。
    assert page.evaluate('log') == ['gate:one']
    page.evaluate("release['gate:one']()")
    page.wait_for_function("typeof release['run:one']==='function'")
    assert page.evaluate('q.rows()[0].phase') == 'prompt'
    page.evaluate("release['run:one']()")
    page.wait_for_function("typeof release['gate:two']==='function'")
    assert page.evaluate('log') == ['gate:one', 'run:one', 'submitted:one', 'gate:two']
    # 等待中的任务可以取消，不进入准备和提交。
    page.evaluate("async()=>{await q.cancel(q.items[0].id)}")
    page.wait_for_function('!q.busy')
    assert page.evaluate('log') == ['gate:one', 'run:one', 'submitted:one', 'gate:two']
    assert page.evaluate('q.items[0].status') == 'canceled'


def test_prefetch_prepares_later_tasks_concurrently_and_submits_in_order(page):
    page.evaluate(SETUP, 'prefetch')
    page.evaluate("""() => {
      window.active=0;window.peak=0;
      q.canPrefetch=data=>data.api;
      q.prefetch=async(data,context)=>{
        log.push('prefetch:'+data.text);active++;peak=Math.max(peak,active);
        await new Promise(resolve=>{release['prefetch:'+data.text]=resolve;});
        active--;context.check();
        if(data.text==='bad')throw new Error('API 暂时失败');
        return {cached:{prompt:'P-'+data.text}};
      };
    }""")
    page.evaluate("""async()=>{
      for(const text of ['one','two','three','four','bad'])await q.add({text,api:true});
    }""")
    page.wait_for_function("typeof release['run:one']==='function' && typeof release['prefetch:four']==='function'")
    # 第一条按正常流程执行；其后最多三条同时提前准备。
    assert page.evaluate('peak') == 3
    assert page.evaluate("log.filter(x=>x.startsWith('prefetch:')).sort()") == ['prefetch:four', 'prefetch:three', 'prefetch:two']
    for text in ['two', 'three', 'four']:
        page.evaluate(f"release['prefetch:{text}']()")
    page.wait_for_function("typeof release['prefetch:bad']==='function'")
    page.evaluate("release['prefetch:bad']()")
    page.wait_for_function("q.items.find(x=>x.data.text==='bad')?.prepared===true")
    prepared = page.evaluate("q.items.filter(x=>x.data.cached).map(x=>[x.data.text,x.data.cached.prompt,x.message])")
    assert [row[:2] for row in prepared] == [['two', 'P-two'], ['three', 'P-three'], ['four', 'P-four']]
    assert all(row[2] == '提示词已准备，等待提交生成' for row in prepared)
    # 仍按添加顺序逐条提交；已准备的不重复优化，失败的轮到时正常重新准备。
    for text in ['one', 'two', 'three', 'four', 'bad']:
        page.wait_for_function(f"typeof release['run:{text}']==='function'")
        page.evaluate(f"release['run:{text}']()")
    page.wait_for_function('!q.busy && !q.owned')
    assert [x for x in page.evaluate('log') if x.startswith(('run:', 'submitted:'))] == [
        'run:one', 'submitted:one', 'run:two:cached', 'submitted:two', 'run:three:cached', 'submitted:three',
        'run:four:cached', 'submitted:four', 'run:bad', 'submitted:bad']
    assert page.evaluate("log.filter(x=>x.startsWith('prefetch:')).length") == 4


def test_canceling_during_prefetch_skips_submission(page):
    page.evaluate(SETUP, 'prefetch-cancel')
    page.evaluate("""() => {
      q.canPrefetch=()=>true;
      q.prefetch=async(data,context)=>{
        await new Promise(resolve=>{release['prefetch:'+data.text]=resolve;});
        context.check();return {cached:{prompt:'x'}};
      };
    }""")
    page.evaluate("async()=>{await q.add({text:'one'});await q.add({text:'two'})}")
    page.wait_for_function("typeof release['prefetch:two']==='function'")
    page.evaluate("async()=>{await q.cancel(q.items[1].id)}")
    page.evaluate("release['prefetch:two']()")
    page.wait_for_function("typeof release['run:one']==='function'")
    page.evaluate("release['run:one']()")
    page.wait_for_function('!q.busy')
    assert page.evaluate('log') == ['run:one', 'submitted:one']
    assert page.evaluate('q.items.map(x=>[x.data.text,x.status,!!x.data.cached])') == [['two', 'canceled', False]]
