import test from 'node:test';
import assert from 'node:assert/strict';
import {attachServerUpscales,serverUpscaleWorks} from '../desktop-workbench/src/lan-upscales.js';
test('通过服务器现有成片关联手动超分，保留原片并选择最新成片',()=>{
 const jobs=[{id:'a',output:'/outputs/%E6%88%90%E7%89%87.mp4',upscale:null},{id:'b',output:'/outputs/other.mp4'}];
 const works=[{filename:'成片-2x.mp4',output:'/outputs/old.mp4',created_at:1},{filename:'成片-dlss5-4x.mp4',output:'/outputs/new.mp4',created_at:2}];
 const result=attachServerUpscales(jobs,works);
 assert.equal(result[0].output,jobs[0].output);assert.equal(result[0].upscale.output,'/outputs/new.mp4');assert.equal(result[0].upscale.status,'done');
 assert.equal(result[1],jobs[1]);assert.equal(jobs[0].upscale,null);
});
test('遍历服务器超分页，识别不依赖客户端 localStorage',async()=>{
 const requests=[];const works=await serverUpscaleWorks(async path=>{const p=new URL('http://test'+path).searchParams;requests.push(p.get('offset'));assert.equal(p.get('media_type'),'upscaled');return p.get('offset')==='0'?{items:[{filename:'one-dlss-1.5x.mp4'}],has_more:true}:{items:[{filename:'two-2x.mp4'}],has_more:false};});
 assert.deepEqual(requests,['0','1']);assert.equal(works.length,2);
});
