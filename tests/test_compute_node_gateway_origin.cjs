const test = require('node:test');
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {createRequire} = require('node:module');

const root = path.resolve(__dirname, '..');
const runtime = process.env.MINIMAX_GATEWAY_TEST_RUNTIME || '/root/minimax-node/gateway-runtime/package.json';

test('真实HTTP代理恢复备用入口，拒绝其他来源，不信任转发头', {skip:!fs.existsSync(runtime)}, async () => {
  const requireRuntime = createRequire(runtime);
  const helper = require('../deploy/compute-node/platform-origin.cjs');
  const publicUrl = 'https://uu825539-793130d90b2c.weste.seetacloud.com:8443';
  const westd = 'uu825539-793130d90b2c.westd.seetacloud.com';
  const backend = http.createServer((req,res) => {
    const origin = req.headers.origin;
    const allowed = !origin || origin === 'http://tauri.localhost' || origin === `${req.headers['x-forwarded-proto']}://${req.headers.host}`;
    res.writeHead(allowed ? 200 : 403, {'Content-Type':'application/json'});
    res.end(JSON.stringify({host:req.headers.host,origin,protocol:req.headers['x-forwarded-proto'],
      forwarded:req.headers.forwarded,forwardedFor:req.headers['x-forwarded-for']}));
  });
  await new Promise(resolve=>backend.listen(0,'127.0.0.1',resolve));
  let gateway;
  const fakeFs = {...fs,existsSync:p=>p.endsWith('public-maintenance.json') ? false : fs.existsSync(p),
    readFileSync:(p,...args)=>p.endsWith('config/gateway.json') ? JSON.stringify({restrictNetwork:false}) : fs.readFileSync(p,...args)};
  const source = fs.readFileSync(path.join(root,'deploy/compute-node/gateway.cjs'),'utf8')
    .replace("target:'http://127.0.0.1:7890'",`target:'http://127.0.0.1:${backend.address().port}'`);
  try {
    vm.runInNewContext(source, {
      require:name=>name==='node:http' ? {...http,createServer:fn=>(gateway=http.createServer(fn))} :
        name==='node:fs' ? fakeFs : name==='node:module' ? {createRequire:()=>requireRuntime} :
        name==='./platform-origin.cjs' ? {...helper,readPlatformUrls:()=>[publicUrl]} : require(name),
      process:{env:{MINIMAX_GATEWAY_PORT:'0'}},setInterval:()=>({unref(){}}),console:{log(){}}
    });
    if(!gateway.listening)await new Promise(resolve=>gateway.once('listening',resolve));
    async function request(host,origin,extra={}) {
      return new Promise((resolve,reject)=>{
        const req=http.request({host:'127.0.0.1',port:gateway.address().port,path:'/api/image-studio/jobs',method:'POST',
          headers:{Host:host,Origin:origin,'Content-Type':'application/json',...extra}},res=>{
          let body='';res.on('data',chunk=>body+=chunk);res.on('end',()=>resolve({status:res.statusCode,data:JSON.parse(body)}));
        });
        req.on('error',reject);req.end('{"prompt":"a blue ceramic cup","references":[]}');
      });
    }
    for(const host of [westd,westd+':8443']) {
      const result=await request(host,`https://${westd}:8443`,{'X-Forwarded-Proto':'http','X-Forwarded-Host':'evil.invalid',
        'X-Forwarded-For':'1.2.3.4','Forwarded':'host=evil.invalid;proto=http'});
      assert.equal(result.status,200);assert.equal(result.data.host,westd+':8443');
      assert.equal(result.data.protocol,'https');assert.equal(result.data.forwarded,undefined);assert.equal(result.data.forwardedFor,undefined);
    }
    for(const origin of ['https://evil.invalid','https://uu825539-111111111111.westd.seetacloud.com:8443',`https://${westd}`]) {
      assert.equal((await request(westd,origin)).status,403);
    }
    assert.equal((await request(westd,'http://tauri.localhost')).status,200);
  } finally {
    await Promise.all([gateway && new Promise(resolve=>gateway.close(resolve)),new Promise(resolve=>backend.close(resolve))]);
  }
});
