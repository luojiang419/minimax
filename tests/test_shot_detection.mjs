import test from 'node:test';
import assert from 'node:assert/strict';
import {frameSignature,ShotBoundaryDetector,shotsFromBoundaries,shotIntervals,shotDecoderUrl} from '../desktop-workbench/src/shot-detection.js';
import {intervalErrors,intervalPlan} from '../desktop-workbench/src/interval-editor.js';

const signature=color=>frameSignature(Uint8ClampedArray.from(Array.from({length:64},()=>[...color,255]).flat()));
const red=signature([255,0,0]),blue=signature([0,0,255]),green=signature([0,180,0]),white=signature([255,255,255]);
test('桌面、根路径和独立Web入口都从实际发布位置加载媒体解码依赖',()=>{
  for(const [moduleUrl,expected] of [['https://host/shot-detection.js','https://host/clone-center/vendor/mediabunny.js'],['https://host/assets/studio/shot-detection.js','https://host/assets/clone-center/vendor/mediabunny.js'],['http://tauri.localhost/shot-detection.js','http://tauri.localhost/clone-center/vendor/mediabunny.js']])
    assert.equal(shotDecoderUrl(moduleUrl),expected);
});
const detect=(frames,duration=frames.length/24)=>{
  const detector=new ShotBoundaryDetector();frames.forEach((value,index)=>detector.push(index,value));return detector.finish(duration);
};
test('识别实际硬切，15秒生成边界不制造镜头',()=>{
  const shots=detect([...Array(48).fill(red),...Array(48).fill(blue),...Array(48).fill(green)]);
  assert.deepEqual(shots.map(shot=>[shot.start,shot.end]),[[0,2],[2,4],[4,6]]);
  assert.deepEqual(detect(Array(24*30).fill(red)).map(shot=>[shot.start,shot.end]),[[0,30]]);
});
test('一帧或两帧闪光回到原画面时不会产生两个假切镜',()=>{
  for(const length of [1,2])assert.equal(detect([...Array(30).fill(red),...Array(length).fill(white),...Array(40).fill(red)]).length,1);
});
test('真实短镜头达到四帧时保留，不按0.25秒规则合并快速蒙太奇',()=>{
  const shots=detect([...Array(30).fill(red),...Array(4).fill(blue),...Array(30).fill(green)]);
  assert.deepEqual(shots.map(s=>s.start_frame),[0,30,34]);
});
test('小范围运动不被识别为全画面切镜',()=>{
  const frames=Array.from({length:72},(_,frame)=>{
    const pixels=Uint8ClampedArray.from(Array.from({length:64},(_,index)=>[index===frame%64?255:0,0,0,255]).flat());
    return frameSignature(pixels);
  });
  assert.equal(detect(frames).length,1);
});
test('边界帧排序、去重、短闪镜抑制和小数尾部统一24FPS',()=>{
  assert.deepEqual(shotsFromBoundaries([48,48,1,96,1319],55.03).map(s=>[s.start_frame,s.end_frame]),[[0,48],[48,96],[96,1320]]);
  assert.throws(()=>shotsFromBoundaries([],NaN));
});
const original=()=>({id:'keep',name:'旧段',start:1,end:5,operation:'人物',target:'前景人物',instruction:'参考 <Picture 1> 更换人物',refs:['person'],preserve:['动作'],colorIndex:0});
test('按镜头拆分保留已有要求、绑定和稳定编号，空白镜头不启用生成',()=>{
  const row=original(),shots=shotsFromBoundaries([48,96],6);let counter=0;
  const next=shotIntervals([row],shots,{createId:()=>`new-${counter++}`});
  assert.deepEqual(next.map(s=>[s.start,s.end]),[[0,1],[1,2],[2,4],[4,5],[5,6]]);
  assert.equal(next[1].id,'keep');assert.equal(next[1].colorIndex,0);
  assert.equal(new Set(next.map(s=>s.name)).size,next.length);
  assert.deepEqual(next.filter(s=>s.edit_enabled!==false).map(s=>s.instruction),Array(3).fill(row.instruction));
  next[1].refs.push('other');assert.deepEqual(next[2].refs,['person']);assert.deepEqual(row.refs,['person']);
});
test('重新建立镜头区间不保留旧替换要求，编辑开关决定真正提交范围',()=>{
  let counter=0;
  const shots=shotIntervals([original()],shotsFromBoundaries([48,96],6),{replace:true,createId:()=>`new-${counter++}`});
  const context={duration:6,sourceId:'source',materials:[],globalPrompt:''};
  assert.ok(shots.every(s=>s.edit_enabled===false&&s.instruction===''));
  assert.equal(intervalErrors(shots,context).length,1);
  Object.assign(shots[1],{edit_enabled:true,instruction:'修改这一镜头的颜色'});
  assert.deepEqual(intervalErrors(shots,context),[]);
  const plan=intervalPlan(shots,context);
  assert.deepEqual(plan.parts.map(p=>[p.kind,p.start,p.end]),[['preserve',0,2],['edit',2,4],['preserve',4,6]]);
  assert.equal(plan.execution.jobs.length,1);assert.equal(plan.execution.jobs[0].edits.length,1);
});
test('已有重叠区间不会在检测时被静默覆盖',()=>{
  const rows=[original(),{...original(),id:'other',start:4,end:6}],before=structuredClone(rows);
  assert.throws(()=>shotIntervals(rows,shotsFromBoundaries([48],6)),/重叠/);assert.deepEqual(rows,before);
});
