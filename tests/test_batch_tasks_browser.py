"""真实工作台与文档解析交互；助手使用确定性的接口替身验证稳定素材绑定。"""
import io
import json
import threading
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect,sync_playwright
from scripts.segment_workbench_preview import PreviewHandler
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.batch_tasks import install_routes
from tests.test_batch_tasks_backend import FakeJobs

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/batch-task-demo252'


def office_file(parts):
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,text in parts.items():archive.writestr(name,text)
    return buffer.getvalue()


def pdf_file():
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    stream=b'BT /F1 12 Tf 30 200 Td (Task one: use image A for identity.) Tj ET'
    objects.append(b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'\nendstream')
    data=b'%PDF-1.4\n';offsets=[0]
    for i,item in enumerate(objects,1):offsets.append(len(data));data+=f'{i} 0 obj\n'.encode()+item+b'\nendobj\n'
    start=len(data);data+=b'xref\n0 6\n0000000000 65535 f \n'+b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets[1:]);data+=f'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{start}\n%%EOF'.encode()
    return data


def test_batch_ai_documents_binding_and_queue(tmp_path):
    OUT.mkdir(parents=True,exist_ok=True)
    jobs=FakeJobs(tmp_path/'generated',auto=False);app=FastAPI()
    manager=install_routes(app,jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=lambda request:{'prompt':'背景 <Picture 1>；人物 <Picture 2>；服装 <Picture 3>，固定机位。','optimizer':{'source':'assistant'}})
    api=TestClient(app);api.__enter__()
    class Handler(PreviewHandler):
        def batch_request(self):
            headers={key:self.headers[key] for key in ('Content-Type','Range') if self.headers.get(key)}
            body=self.rfile.read(int(self.headers.get('Content-Length','0'))) if self.command=='POST' else None
            response=api.request(self.command,self.path,content=body,headers=headers)
            return self.send_data(response.content,response.headers.get('content-type','application/json'),response.status_code)
        def do_GET(self):
            if self.path.startswith('/api/batch-tasks'):return self.batch_request()
            return super().do_GET()
        def do_POST(self):
            if self.path.startswith('/api/batch-tasks'):return self.batch_request()
            return super().do_POST()
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page(viewport={'width':1280,'height':720});errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();host=page.locator('.batch-task-demo')
            # 当前主机原接口保持可用，只有这三个助手命令被替换；契约与真实入口一致。
            page.evaluate('''()=>{
              const original=window.__TAURI__.core.invoke;window.batchCalls=[];
              localStorage.setItem('minimax-assistant-providers',JSON.stringify([{id:'test',name:'测试助手',enabled:true,defaultModel:'test',baseUrl:'http://127.0.0.1:1',apiType:'OpenAI Chat Completions API'}]));
              window.__TAURI__.core.invoke=async(name,args)=>{
                if(name==='get_assistant_settings')return {enabled:true};
                if(name==='chat_assistant_api'){
                  window.batchCalls.push({name,args});await new Promise(resolve=>setTimeout(resolve,200));
                  const full=args.request.messages.map(m=>m.content).join('\\n'),list=JSON.parse(full.split('图片清单（顺序不是匹配规则）：\\n')[1].split('\\n需求文档片段')[0]);
                  const byName=Object.fromEntries(list.map(i=>[i.filename,i.assetId]));
                  const raw=full.split('需求文档片段 1：\\n')[1].split('\\n文档已全部提供')[0];
                  if(window.batchAmbiguous)return JSON.stringify({tasks:[],issues:['图123的用途需要核对'],unmatchedAssetIds:[]});
                  return JSON.stringify({tasks:[{label:'1',sourceQuote:raw.trim(),references:[{assetId:byName['1-3.png'],documentAlias:'图1',purpose:'背景'},{assetId:byName['1-1.png'],documentAlias:'图2',purpose:'人物身份'},{assetId:byName['1-2.png'],documentAlias:'图3',purpose:'服装'}],reason:'以文档显式说明为准'}],issues:[],unmatchedAssetIds:[]});
                }
                if(name==='optimize_assistant_prompt'){
                  window.batchCalls.push({name,args});await new Promise(resolve=>setTimeout(resolve,1000));
                  return {prompt:window.batchMissingRef?'仅 <Picture 1>':'背景参考 <Picture 1>；人物身份参考 <Picture 2>；服装参考 <Picture 3>，固定机位。',plan:{}};
                }
                return original(name,args);
              };
            }''')
            host.locator('[data-bt-name]').fill('三参考图真实提交测试')
            from PIL import Image
            image=io.BytesIO();Image.new('RGB',(64,64),'green').save(image,format='PNG')
            host.locator('[data-bt-images]').set_input_files([{'name':name,'mimeType':'image/png','buffer':image.getvalue()} for name in ('1-1.png','1-2.png','1-3.png')]);expect(host.locator('.btv-card')).to_have_count(0)
            document='需求一：图1使用1-3作为背景，图2使用1-1的人物，图3使用1-2的服装；保持固定机位。'
            # DOCX 不依赖 TXT 规则；文本顺序和图片用途均送入助手。
            word=office_file({'word/document.xml':f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>{document}</w:t></w:r></w:p></w:body></w:document>'})
            host.locator('[data-bt-text-file]').set_input_files({'name':'需求.docx','mimeType':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','buffer':word})
            expect(host.locator('[data-bt-text-summary]')).to_contain_text('需求.docx')
            host.locator('[data-bt-match]').click();expect(host.locator('[data-bt-validation]')).to_contain_text('AI 已匹配 1 条')
            expect(host.locator('.btv-refs img')).to_have_count(3)
            assert host.locator('.btv-refs img').evaluate_all('(items)=>items.map(i=>i.alt)')==['任务01-P1.png','任务01-P2.png','任务01-P3.png']
            geometries=[]
            for width,height in ((1440,900),(1280,720),(872,680),(640,720)):
                page.set_viewport_size({'width':width,'height':height});page.wait_for_timeout(70)
                geometry=host.evaluate('''el=>{const r=el.getBoundingClientRect();return {width:innerWidth,height:innerHeight,bottom:r.bottom,overflow:el.scrollWidth-el.clientWidth,documentOverflow:document.documentElement.scrollWidth-innerWidth}}''')
                assert geometry['bottom']<=height+1 and geometry['overflow']<=1 and geometry['documentOverflow']<=1,geometry
                geometries.append(geometry);page.screenshot(path=str(OUT/f'batch-ai-{width}x{height}.png'))
            page.set_viewport_size({'width':1280,'height':720})
            host.locator('[data-bt-run]').click()
            page.wait_for_timeout(100)
            assert host.locator('[data-bt-pause]').is_enabled(),host.locator('[data-bt-status]').inner_text()
            host.locator('[data-bt-pause]').click();expect(host.locator('[data-bt-pause]')).to_have_text('继续队列');host.locator('[data-bt-pause]').click()
            expect(host.locator('[data-bt-status]')).to_contain_text('逐条优化已完成',timeout=10000)
            calls=page.evaluate('window.batchCalls');optimized=next(c['args']['request'] for c in calls if c['name']=='optimize_assistant_prompt')
            assert [image['name'] for image in optimized['images']]==['任务01-P1.png','任务01-P2.png','任务01-P3.png']
            assert all(image['dataUrl'].startswith('data:image/jpeg;base64,') for image in optimized['images'])
            assert optimized['mode']=='references' and len(optimized['manifest'])==3
            assert '图123' in optimized['prompt'] and '用途：背景' in optimized['prompt']
            (OUT/'ai-optimization-input.json').write_text(json.dumps(optimized,ensure_ascii=False),encoding='utf-8')
            # 参数变化清除旧优化；返回未知/遗漏引用必须失败，不能伪造成功。
            host.locator('[data-bt-duration]').fill('7');host.locator('[data-bt-duration]').dispatch_event('change');page.evaluate('window.batchMissingRef=true')
            host.locator('[data-bt-run]').click();expect(host.locator('[data-bt-status]')).to_contain_text('遗漏')
            page.evaluate('window.batchMissingRef=false');host.locator('[data-bt-run]').click();host.locator('[data-bt-stop]').click();page.wait_for_timeout(500)
            expect(host.locator('[data-bt-status]')).to_contain_text('已停止');expect(host.locator('[data-bt-progress]')).to_have_text('0 / 1 已生成')
            # PDF 实际 worker 解析；无固定数字格式的文档仍可导入。
            host.locator('[data-bt-text-file]').set_input_files({'name':'requirements.pdf','mimeType':'application/pdf','buffer':pdf_file()})
            expect(host.locator('[data-bt-text-summary]')).to_contain_text('requirements.pdf',timeout=10000)
            host.locator('[data-bt-edit-text]').click();expect(page.locator('.bt-dialog textarea')).to_have_value(__import__('re').compile('Task one: use image A'))
            page.locator('.bt-dialog [data-close]').first.click()
            # XLSX 和 GBK 文本同样在本地读取，不需要主机装 Python 文档依赖。
            sheet=office_file({'xl/worksheets/sheet1.xml':f'<worksheet><sheetData><row><c r="A1" t="inlineStr"><is><t>{document}</t></is></c></row></sheetData></worksheet>'})
            host.locator('[data-bt-text-file]').set_input_files({'name':'需求.xlsx','mimeType':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','buffer':sheet})
            expect(host.locator('[data-bt-text-summary]')).to_contain_text('需求.xlsx')
            host.locator('[data-bt-text-file]').set_input_files({'name':'需求.md','mimeType':'text/markdown','buffer':document.encode('gbk')});expect(host.locator('[data-bt-text-summary]')).to_contain_text('需求.md')
            page.evaluate('window.batchAmbiguous=true');host.locator('[data-bt-match]').click();expect(host.locator('[data-bt-status]')).to_contain_text('图123的用途需要核对')
            page.evaluate('window.batchAmbiguous=false');host.locator('[data-bt-generate]').click()
            expect(host.locator('[data-bt-progress]')).to_have_text('0 / 1 已生成',timeout=10000)
            end=__import__('time').monotonic()+5
            while not jobs.rows and __import__('time').monotonic()<end:page.wait_for_timeout(30)
            assert len(jobs.calls)==1
            jobs.finish(next(iter(jobs.rows)))
            expect(host.locator('[data-bt-status]')).to_contain_text('已完成并归档',timeout=10000)
            host.locator('[data-bt-archive]').click();expect(page.locator('.bt-dialog')).to_contain_text('任务01-P1-P3.mp4');page.locator('.bt-dialog [data-close]').first.click()
            page.reload();page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();expect(page.locator('[data-bt-progress]')).to_have_text('1 / 1 已生成',timeout=10000);assert len(jobs.calls)==1
            page.locator('[data-ie-scope=video] [data-ie-mode=single]').click();expect(host).to_be_hidden();page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();expect(host).to_be_visible()
            assert not errors,errors
            (OUT/'ai-browser-verification.json').write_text(json.dumps({'geometry':geometries,'pageErrors':errors,'assistantCalls':len(calls),'referenceOrder':[i['name'] for i in optimized['images']]},ensure_ascii=False,indent=2),encoding='utf-8')
            browser.close()
    finally:server.shutdown();api.__exit__(None,None,None)
