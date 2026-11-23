"""真实非安全HTTP的队列互斥、刷新恢复和租约接管；不调用生成后端。"""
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
        self.wfile.write(b'<!doctype html><body>HTTP queue test</body>')


@pytest.fixture(params=['desktop-workbench/src', 'web'], ids=['desktop-source', 'served-web'])
def http_queue(request):
    # 同时检查实际发布的 Web 副本；仅测桌面源码会漏掉反代仍提供旧模块的回归。
    handler = partial(Handler, directory=str(ROOT/request.param))
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True, args=[
                '--host-resolver-rules=MAP queue-http.test 127.0.0.1', '--no-proxy-server'])
            context = browser.new_context()
            errors = []
            context.on('page', lambda page: page.on('pageerror', lambda error: errors.append(str(error))))
            yield context, server.server_port, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def open_page(context, port, host='queue-http.test'):
    page = context.new_page()
    page.goto(f'http://{host}:{port}/fixture')
    return page


@pytest.mark.parametrize('host', ['queue-http.test', '127.0.0.1'])
def test_queue_multiwindow_exclusion_and_release(http_queue, host):
    context, port, errors = http_queue
    one, two = open_page(context, port, host), open_page(context, port, host)
    assert one.evaluate('isSecureContext') == (host=='127.0.0.1')
    create = """async () => {
      const {SubmissionQueue}=await import('/submission-queue.js');
      window.sent=[];window.q=new SubmissionQueue('exclusive',async(data,context)=>{
        await new Promise(resolve=>{window.resume=resolve});
        await context.submitting();sent.push(data.text);return {id:data.text};
      });
      await q.ready;await q.reconcile([]);await q.start();return 'ready';
    }"""
    # 两个空闲页面均可初始化；互斥只覆盖实际准备/提交。
    assert one.evaluate(create)==two.evaluate(create)=='ready'
    if host=='127.0.0.1':assert one.evaluate('async()=>(await navigator.locks.query()).held.length')==0
    one.evaluate("async()=>{await q.add({text:'one'})}")
    one.wait_for_function('typeof resume==="function"')
    blocked=two.evaluate("async()=>{try{await q.add({text:'two'})}catch(error){return error.message}}")
    assert '另一窗口' in blocked
    two.evaluate('async()=>{await q.reconcile([]);await q.start()}')
    one.evaluate('resume()');one.wait_for_function('!q.busy && !q.owned')
    # 无需重建队列或刷新第二页，就能在第一份任务提交后继续使用。
    two.evaluate("async()=>{await q.add({text:'two'})}")
    two.wait_for_function('typeof resume==="function"');two.evaluate('resume()')
    two.wait_for_function('!q.busy && !q.owned')
    assert one.evaluate('sent')==['one'] and two.evaluate('sent')==['two']
    assert not errors, errors


def test_http_queue_file_snapshot_and_uncertain_submission_survive_reload(http_queue):
    context, port, errors = http_queue
    page = open_page(context, port)
    assert page.evaluate('({secure:isSecureContext,locks:typeof navigator.locks,uuid:typeof crypto.randomUUID})') == {
        'secure':False, 'locks':'undefined', 'uuid':'undefined'}
    page.evaluate("""async()=>{
      const {SubmissionQueue}=await import('/submission-queue.js');
      window.q=new SubmissionQueue('reload',async()=>{}); q.canRun=()=>false;
      await q.withOwnership(async()=>{
      const draft={text:'original',file:new File(['original bytes'],'reference.txt')};
      const preparing=await q.add(draft); draft.text='mutated';
      Object.assign(preparing,{status:'running',phase:'prompt'}); await q.write(preparing);
      const uncertain=await q.add({text:'uncertain'});
      Object.assign(uncertain,{status:'running',phase:'submitting'}); await q.write(uncertain);
      });
    }""")
    page.reload()
    page.evaluate("""async()=>{
      const {SubmissionQueue}=await import('/submission-queue.js');
      window.sent=[]; window.q=new SubmissionQueue('reload',async(data,ctx)=>{
        sent.push({text:data.text,file:await data.file.text(),name:data.file.name});
        await ctx.submitting(); return {id:'fake'};
      }); await q.start();
    }""")
    page.wait_for_function('sent.length===1 && !q.busy')
    assert page.evaluate('sent')==[{'text':'original','file':'original bytes','name':'reference.txt'}]
    rows = page.evaluate('q.rows()')
    assert len(rows)==1 and rows[0]['phase']=='submitting' and rows[0]['status']=='error'
    assert not errors, errors


@pytest.mark.parametrize('phase', ['prompt', 'submitting'])
def test_http_expired_owner_is_fenced_before_duplicate_submission(http_queue, phase):
    context, port, errors = http_queue
    one, two = open_page(context, port), open_page(context, port)
    one.evaluate("""async(phase)=>{
      const {SubmissionQueue}=await import('/submission-queue.js');
      window.sent=[]; window.q=new SubmissionQueue('takeover',async(data,ctx)=>{
        if(phase==='submitting') await ctx.submitting();
        await new Promise(resolve=>{window.resumeOld=resolve});
        if(phase==='prompt') await ctx.submitting();
        sent.push(data.text); return {id:'old'};
      }); await q.add({text:'one'});
    }""", phase)
    one.wait_for_function('typeof resumeOld==="function"')
    two.evaluate("""async()=>{
      const db=await new Promise((resolve,reject)=>{
        const request=indexedDB.open('minimax-submissions-takeover',1);
        request.onsuccess=()=>resolve(request.result);request.onerror=()=>reject(request.error);
      });
      await new Promise((resolve,reject)=>{
        const tx=db.transaction('tasks','readwrite'),store=tx.objectStore('tasks');
        const request=store.get('__minimax_queue_owner__');
        request.onsuccess=()=>{store.put({...request.result,expiresAt:0})};
        tx.oncomplete=resolve;tx.onabort=()=>reject(tx.error);
      }); db.close();
      const {SubmissionQueue}=await import('/submission-queue.js');
      window.sent=[];window.q=new SubmissionQueue('takeover',async(data,ctx)=>{
        await ctx.submitting();sent.push(data.text);return {id:'new'};
      });await q.start();
    }""")
    two.wait_for_function('!q.busy')
    one.evaluate('resumeOld()')
    one.wait_for_function('!q.busy && !!q.lockError')
    if phase=='prompt':
        assert one.evaluate('sent')==[]
        assert two.evaluate('sent')==['one']
    else:
        assert one.evaluate('sent')==['one']
        assert two.evaluate('sent')==[]
        assert two.evaluate('q.rows()[0].phase')=='submitting'
        assert two.evaluate('q.rows()[0].status')=='error'
    assert not errors, errors


def test_http_queue_storage_failure_does_not_submit(http_queue):
    context, port, errors = http_queue
    page = open_page(context, port)
    result = page.evaluate("""async()=>{
      indexedDB.open=()=>{throw new Error('storage unavailable')};
      const {SubmissionQueue}=await import('/submission-queue.js');
      window.sent=0;const q=new SubmissionQueue('no-storage',async()=>{sent++});
      try {await q.add({text:'one'})} catch(error) {return error.message}
    }""")
    assert result=='storage unavailable'
    assert page.evaluate('sent')==0
    assert not errors, errors


@pytest.mark.parametrize('host', ['queue-http.test', '127.0.0.1'])
def test_idle_observer_can_retry_failed_snapshot_without_refresh(http_queue, host):
    context, port, errors = http_queue
    one,two=open_page(context,port,host),open_page(context,port,host)
    create="""async(fail)=>{
      const {SubmissionQueue}=await import('/submission-queue.js');
      window.sent=[];window.q=new SubmissionQueue('failed-handoff',async(data,ctx)=>{
        if(fail)throw new Error('preparation failed');
        await ctx.submitting();sent.push({text:data.text,file:await data.file.text()});return {id:'accepted'};
      });await q.start();
    }"""
    one.evaluate(create,True);two.evaluate(create,False)
    id=one.evaluate("""async()=>{
      const data={text:'original',file:new File(['original bytes'],'reference.txt')};
      const item=await q.add(data);data.text='changed';return item.id;
    }""")
    one.wait_for_function('!q.busy && !q.owned && q.rows()[0]?.status==="error"')
    two.wait_for_function('q.rows()[0]?.status==="error"')
    two.evaluate('async(id)=>{await q.retry(id)}',id)
    two.wait_for_function('!q.busy && !q.owned && q.rows().length===0')
    one.wait_for_function('q.rows().length===0')
    assert two.evaluate('sent')==[{'text':'original','file':'original bytes'}]
    assert one.evaluate('sent')==[]
    assert not errors,errors


def test_http_image_editor_queues_two_snapshots_without_web_locks(http_queue):
    context, port, errors = http_queue
    page = context.new_page()
    submissions = []
    def api(route):
        if route.request.method=='POST' and route.request.url.endswith('/api/image-studio/jobs'):
            payload = route.request.post_data_json
            submissions.append(payload)
            return route.fulfill(json={'id':f'fake-image-{len(submissions)}','status':'queued',
                'prompt':payload['prompt'],'total':1,'completed':0,'images':[]})
        route.fulfill(json={'ready':True,'jobs':[],'images':[],'browser_authenticated':True})
    page.route('**/api/**', api)
    page.goto(f'http://queue-http.test:{port}/image-studio/index.html')
    assert not page.evaluate('isSecureContext')
    page.locator('#prompt-editor').fill('HTTP第一张图片')
    page.locator('#generate').click()
    page.wait_for_function("document.querySelector('[data-job-id=\"fake-image-1\"]')")
    page.locator('#prompt-editor').fill('HTTP第二张图片')
    page.locator('#generate').click()
    page.wait_for_function("document.querySelector('[data-job-id=\"fake-image-2\"]')")
    assert [item['prompt'] for item in submissions]==['HTTP第一张图片','HTTP第二张图片']
    assert '当前浏览器不支持后台任务锁' not in page.locator('#notice').text_content()
    assert not errors, errors
