import test from 'node:test';
import assert from 'node:assert/strict';
import {sourceShots,sourceClock,shotIntervals,predictionCuts,sourceFrameStep} from '../desktop-workbench/src/shot-detection.js';
import {intervalPlan,intervalErrors} from '../desktop-workbench/src/interval-editor.js';
import {verifyShotAsset} from '../desktop-workbench/src/shot-model.js';
import {createHash} from 'node:crypto';

test('源帧切点按时间戳保留，支持分数帧率、60/120p和VFR',()=>{
  for(const fps of [24000/1001,25,30000/1001,50,60000/1001,60,120]){
    const times=Array.from({length:40},(_,i)=>i/fps),shots=sourceShots([10,21],times,40/fps);
    assert.equal(shots[1].start,10/fps);assert.equal(shots[1].end,21/fps);
    assert.equal(sourceClock(times).variable,false);
    const rows=shotIntervals([],shots,{createId:()=>crypto.randomUUID()});
    assert.equal(rows[1].start,10/fps);assert.equal(rows[1].time_base,'source-pts');
  }
  const times=[0,.016,.049,.07,.12,.136,.2];
  const shots=sourceShots([2,5],times,.25);
  assert.equal(shots[1].start,.049);assert.equal(shots[1].end,.136);
  assert.equal(sourceClock(times).variable,true);
});
test('模型连续转场只形成一处分界，单帧切镜用下一帧时间',()=>{
  assert.deepEqual(predictionCuts([0,.8,0,0,.6,.9,.7,0],[0,0,0,0,.8,.9,.8,0]),[2,6]);
  assert.deepEqual(predictionCuts([0,0,.1,.2,.1,0],[0,.8,.9,.9,.8,0]),[3]);
});
test('VFR方向键选择真实下一帧或上一帧，不以平均FPS猜测',()=>{
  const times=[0,.016,.049,.07,.12,.136,.2];
  assert.equal(sourceFrameStep(times,.049,1),.07);
  assert.equal(sourceFrameStep(times,.049,-1),.016);
  assert.equal(sourceFrameStep(times,.071,1),.12);
  assert.equal(sourceFrameStep(times,.071,-1),.07);
  assert.equal(sourceFrameStep(times,.2,1,.25),.25);
});
test('60p短镜头保留为可编辑区间，不因H3帧率而删除；过短启用时明确拦截',()=>{
  const shots=sourceShots([10,12],Array.from({length:40},(_,i)=>i/60),40/60);
  const rows=shotIntervals([],shots);assert.equal(rows.length,3);
  const context={duration:40/60,sourceId:'source',materials:[],globalPrompt:''};
  assert.ok(intervalErrors(rows,context).every(message=>!message.includes('短于')));
  Object.assign(rows[1],{edit_enabled:true,instruction:'改为水彩'});
  assert.ok(intervalErrors(rows,context).some(message=>message.includes('1/24')));
});
test('源时间与24FPS生成时间分别记录，草稿不被规划回写',()=>{
  const row={id:'a',name:'A',start:.4,end:.84,operation:'自定义',target:'物体',instruction:'改变颜色',refs:[],preserve:[]};
  const plan=intervalPlan([row],{duration:2,sourceId:'source',materials:[],globalPrompt:''});
  assert.equal(row.start,.4);assert.equal(plan.parts[1].start,.4);
  const edit=plan.execution.jobs[0].edits[0];
  assert.equal(edit.source_start,.4);assert.equal(edit.start,10/24);
  assert.ok(Math.abs(edit.alignment_start_ms-16.6666666667)<1e-6);
});
test('模型文件大小和SHA256都校验，损坏文件不能进入推理',async()=>{
  const bytes=new TextEncoder().encode('known fixture').buffer;
  const spec={name:'test',size:bytes.byteLength,sha256:createHash('sha256').update(new Uint8Array(bytes)).digest('hex')};
  assert.equal(await verifyShotAsset(bytes,spec),bytes);
  await assert.rejects(verifyShotAsset(bytes,{...spec,size:1}),/大小/);
  await assert.rejects(verifyShotAsset(bytes,{...spec,sha256:'0'.repeat(64)}),/校验/);
});
