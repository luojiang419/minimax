from pathlib import Path
import sqlite3
from contextlib import closing
import unittest
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

import httpx

from tests import test_cloud_browser_gateway as gateway_fixtures

PROMPT = 'integrated_multimodal_description:\n[Shot 1] A cat leans forward, then starts walking while the camera tracks right and settles beside the window.\noverall_soundscape:\nSoft footsteps and quiet room ambience.\nnon_diegetic_music:\nN/A'


class PersonalAssistantTest(unittest.TestCase):
    post = gateway_fixtures.BrowserGatewayTest.post
    account = gateway_fixtures.BrowserGatewayTest.account
    tearDown = gateway_fixtures.BrowserGatewayTest.tearDown

    def setUp(self):
        self.calls = []
        def provider(request):
            self.calls.append(request)
            if request.url.path.endswith('/models'):
                return httpx.Response(200, json={'data':[{'id':'deepseek-v4-pro'},{'id':'deepseek-flash'}]})
            return httpx.Response(200, json={'choices':[{'message':{'content':PROMPT}}]})
        self.llm_transport = httpx.MockTransport(provider)
        gateway_fixtures.BrowserGatewayTest.setUp(self)
        self.user = self.account().json()
        self.auth = {'Authorization':'Bearer '+self.user['access_token'], 'Origin':'https://portal.test'}

    def command(self, name, data, auth=None):
        return self.client.post('/portal/command/'+name, headers=auth or self.auth, json=data)

    def save(self):
        provider = {'id':'personal-deepseek','name':'DeepSeek','baseUrl':'https://api.deepseek.com/v1',
                    'apiType':'OpenAI Chat Completions API','apiKey':'sk-fixture-personal-key',
                    'models':['deepseek-flash'],'defaultModel':'deepseek-flash','enabled':True}
        response=self.command('save_assistant_providers',{'providers':[provider]})
        self.assertEqual(response.status_code,200,response.text)
        return response

    def test_discovery_encryption_retention_and_h3_compile(self):
        discovery=self.command('fetch_assistant_models',{'request':{'baseUrl':'https://api.deepseek.com/v1','apiKey':'sk-fixture-personal-key'}})
        self.assertEqual(discovery.json()['models'],['deepseek-flash','deepseek-v4-pro'])
        saved=self.save()
        self.assertNotIn('sk-fixture-personal-key',saved.text)
        self.assertTrue(saved.json()[0]['hasKey'])
        boot=self.client.get('/portal/bootstrap',headers=self.auth)
        self.assertNotIn('secret',boot.text)
        self.assertNotIn('sk-fixture-personal-key',boot.text)
        updated={**saved.json()[0],'name':'改名并保留 Key'}
        self.command('save_assistant_providers',{'providers':[updated]}).raise_for_status()
        request={'providerId':'personal-deepseek','prompt':'一只猫走向窗户','mode':'keyframes','duration':6,'assets':'','images':[],'videoFrames':[],'manifest':[]}
        result=self.command('optimize_server_prompt',{'request':request})
        self.assertEqual(result.status_code,200,result.text)
        self.assertIn('integrated_multimodal_description',result.json()['prompt'])
        self.assertEqual(result.json()['optimizer']['source'],'personal')
        call=self.calls[-1]
        self.assertEqual(call.headers['authorization'],'Bearer sk-fixture-personal-key')
        body=__import__('json').loads(call.content)
        self.assertEqual(body['model'],'deepseek-flash')
        self.assertEqual(body['thinking'],{'type':'disabled'})
        self.assertIn('integrated_multimodal_description',body['messages'][0]['content'])
        with closing(sqlite3.connect(Path(self.tmp.name)/'portal/users.sqlite3')) as db:
            encrypted=db.execute('SELECT providers FROM assistant_profiles').fetchone()[0]
            self.assertNotIn('sk-fixture-personal-key',encrypted)

    def test_account_isolation_and_official_url_guard(self):
        self.save()
        other=self.account('另一个云端用户').json()
        auth={'Authorization':'Bearer '+other['access_token'],'Origin':'https://portal.test'}
        self.assertEqual(self.client.get('/portal/bootstrap',headers=auth).json()['providers'],[])
        denied=self.command('fetch_assistant_models',{'request':{'providerId':'personal-deepseek','baseUrl':'https://api.deepseek.com/v1'}},auth)
        self.assertEqual(denied.status_code,400)
        self.assertEqual(len(self.calls),0)
        for url in ('http://127.0.0.1:8188','https://169.254.169.254','https://api.deepseek.com.evil.test/v1','https://api.deepseek.com:444/v1'):
            blocked=self.command('fetch_assistant_models',{'request':{'baseUrl':url,'apiKey':'test-key'}})
            self.assertEqual(blocked.status_code,400,url)
        self.assertEqual(len(self.calls),0)
        self.assertEqual(self.client.get('/portal/bootstrap').status_code,401)
        self.assertEqual(self.client.post('/portal/command/set_assistant_enabled',json={'enabled':False}).status_code,403)

    def test_disabled_assistant_does_not_call_vendor(self):
        self.save()
        self.command('set_assistant_enabled',{'enabled':False}).raise_for_status()
        result=self.command('optimize_server_prompt',{'request':{'prompt':'保留原文'}})
        self.assertEqual(result.json()['prompt'],'保留原文')
        self.assertEqual(self.calls,[])

    def test_private_materials_persist_and_deny_other_accounts(self):
        data=b'\x89PNG\r\n\x1a\nfixture'
        response=self.client.post('/portal/materials',headers=self.auth,files={'file':('sample.png',data,'image/png')},data={'kind':'image'})
        self.assertEqual(response.status_code,200,response.text)
        identifier=response.json()['id']
        self.assertEqual(self.client.get('/portal/materials/'+identifier,headers=self.auth).content,data)
        other=self.account('其他素材用户').json()
        auth={'Authorization':'Bearer '+other['access_token']}
        self.assertEqual(self.client.get('/portal/materials/'+identifier,headers=auth).status_code,404)
        self.assertEqual(self.client.post('/portal/materials',files={'file':('sample.png',data,'image/png')},data={'kind':'image'}).status_code,401)

    def test_parallel_task_updates_preserve_all_rows_and_profile_restart(self):
        from cloud_service.browser_assistant import AssistantStore
        directory=Path(self.tmp.name)/'portal'
        self.save()
        store=AssistantStore(directory)
        owner=self.user['user']['id']
        provider,key=store.credentials(owner,{'providerId':'personal-deepseek'})
        self.assertEqual(key,'sk-fixture-personal-key')
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda n:store.upsert_task(owner,'cloud-tasks',{'id':str(n),'ownerId':owner}),range(16)))
        self.assertEqual(len(store.state(owner,'cloud-tasks')),16)
        with self.assertRaises(ValueError):
            store.upsert_task(owner,'cloud-tasks',{'id':'foreign','ownerId':'other'})

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg 不可用')
    def test_cpu_video_clip_and_owned_comparison(self):
        from cloud_service.db import Wallet
        from cloud_service.worker import run_once
        source=Path(self.tmp.name)/'source.mp4'
        subprocess.run([shutil.which('ffmpeg'),'-nostdin','-hide_banner','-loglevel','error','-f','lavfi','-i','color=c=blue:s=160x90:r=8','-t','6','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',str(source)],check=True)
        uploaded=self.client.post('/portal/materials',headers=self.auth,files={'file':('source.mp4',source.read_bytes(),'video/mp4')},data={'kind':'video'})
        uploaded.raise_for_status();identifier=uploaded.json()['id']
        clipped=self.client.get('/portal/materials/'+identifier+'/clip?start=1&end=5',headers=self.auth)
        self.assertEqual(clipped.status_code,200,clipped.text[:100] if clipped.status_code!=200 else '')
        self.assertIn(b'ftyp',clipped.content[:40])
        self.assertEqual(self.client.get('/portal/materials/'+identifier+'/clip?start=1&end=99',headers=self.auth).status_code,422)
        owner=self.user['user']['id']
        with self.backend.state.sessions() as db:
            db.get(Wallet,owner).available=500;db.commit()
        payload={'model':'MiniMax-H3','content':[{'type':'text','text':'隔离的对比导出验收'}],'resolution':'768P','ratio':'16:9','duration':6}
        created=self.post('/jobs',headers={**self.auth,'Idempotency-Key':'cpu-comparison-fixture'},json={'payload':payload})
        created.raise_for_status()
        run_once(self.backend.state.sessions,self.backend.state.config.object_dir,self.backend.state.upstream)
        run_once(self.backend.state.sessions,self.backend.state.config.object_dir,self.backend.state.upstream)
        self.client.app.state.portal_media_transport=httpx.MockTransport(lambda _request:httpx.Response(200,content=source.read_bytes()))
        compared=self.client.post('/portal/comparison',headers=self.auth,json={'taskId':created.json()['id'],'sourceId':identifier,'start':0,'end':6})
        self.assertEqual(compared.status_code,200,compared.text[:100] if compared.status_code!=200 else '')
        self.assertIn(b'ftyp',compared.content[:40])


if __name__=='__main__':
    unittest.main()
