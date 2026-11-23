import test from 'node:test';
import assert from 'node:assert/strict';
import {timelineLayout,timelineScaleAt,zoomTimeline,timelinePointerTime,timelineTicks} from '../desktop-workbench/src/interval-timeline.js';
import {isIntervalPlaybackKey} from '../desktop-workbench/src/interval-editor.js';

test('两小时源片默认可滚动，不挤成单屏；全片可主动适配',()=>{
  const auto=timelineLayout(7200,720),fit=timelineLayout(7200,720,{scale:'fit'});
  assert.equal(auto.pixelsPerSecond,8);assert.equal(auto.contentWidth,57600);
  assert.equal(fit.contentWidth,720);assert.equal(fit.start,0);assert.equal(fit.end,7200);
  assert.ok(timelineTicks(auto).length<20);
});
test('放大缩小时保持鼠标锚点对应的绝对时间',()=>{
  const before=timelineLayout(3600,800,{scale:16,start:1200}),anchor=217;
  const next=zoomTimeline(before,96,anchor),after=timelineLayout(3600,800,next);
  assert.ok(Math.abs((before.scrollLeft+anchor)/before.pixelsPerSecond-(after.scrollLeft+anchor)/after.pixelsPerSecond)<1e-8);
  assert.equal(timelineScaleAt(before,0),before.fit);
  assert.ok(Math.abs(timelineScaleAt(before,100)-before.max)<1e-8);
});
test('拖动在放大和横向滚动后仍按真实秒数换算',()=>{
  assert.equal(timelinePointerTime(225,100,1800*120,120),1800+125/120);
  assert.equal(timelinePointerTime(285,100,1800*120,120)-timelinePointerTime(225,100,1800*120,120),.5);
  assert.equal(timelinePointerTime(225,100,1800*120+120,120)-timelinePointerTime(225,100,1800*120,120),1);
});
test('恢复视口和极限缩放会限制在源片内，窄窗口不会生成负滚动值',()=>{
  const end=timelineLayout(3600,640,{scale:120,start:9000});
  assert.equal(end.end,3600);assert.ok(end.start>=0);
  const zoom=zoomTimeline(end,1e9,640);assert.equal(zoom.scale,end.max);
  assert.equal(timelineLayout(10,800,{scale:1,start:-1}).contentWidth,800);
});
test('刻度保持绝对时间并只渲染可见窗口，小时显示可读',()=>{
  const layout=timelineLayout(7200,800,{scale:80,start:3600}),ticks=timelineTicks(layout);
  assert.ok(ticks.length<20);assert.ok(ticks.some(t=>t.label.startsWith('1:00:')));
  assert.ok(ticks.every(t=>t.time>=3600&&t.left===t.time*80));
});
test('空格对按钮、时间数值和页面区域生效，文字输入与组合键不拦截',()=>{
  const event=field=>({code:'Space',target:{closest:()=>field}});
  assert.equal(isIntervalPlaybackKey(event(null)),true);
  for(const type of ['button','number','range','checkbox'])assert.equal(isIntervalPlaybackKey(event({tagName:'INPUT',type})),true);
  for(const field of [{tagName:'INPUT',type:'text'},{tagName:'TEXTAREA'},{tagName:'DIV',isContentEditable:true}])assert.equal(isIntervalPlaybackKey(event(field)),false);
  assert.equal(isIntervalPlaybackKey({...event(null),ctrlKey:true}),false);
  assert.equal(isIntervalPlaybackKey({...event(null),isComposing:true}),false);
  assert.equal(isIntervalPlaybackKey({...event(null),repeat:true}),true);
});
