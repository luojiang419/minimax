import assert from 'node:assert/strict';
import test from 'node:test';
import {installReferenceDrop} from '../web/image-studio/reference-drop.mjs';

function setup() {
  const handlers={}, classes=new Set(), received=[];
  const area={classList:{add:name=>classes.add(name),remove:name=>classes.delete(name)},scrollIntoView(){}};
  const target={addEventListener:(type,handler)=>{handlers[type]=handler;}};
  installReferenceDrop(area,files=>received.push(files),{document:target,window:target});
  return {handlers,classes,received};
}
function drag(types=['Files'],files=[]) {
  return {dataTransfer:{types,files,items:[]},preventDefault(){this.prevented=true;}};
}

test('外部文件拖入页面时显示提示，放下后添加并阻止图片导航',()=>{
  const {handlers,classes,received}=setup(), file={name:'reference.png'};
  const enter=drag();handlers.dragenter(enter);assert.equal(enter.prevented,true);assert(classes.has('is-dragover'));
  const over=drag();handlers.dragover(over);assert.equal(over.dataTransfer.dropEffect,'copy');
  const drop=drag(['Files'],[file]);handlers.drop(drop);
  assert.equal(drop.prevented,true);assert.deepEqual(received,[[file]]);assert(!classes.has('is-dragover'));
});
test('经过上传区子元素不会提前清除拖放提示，退出页面才清除',()=>{
  const {handlers,classes}=setup();handlers.dragenter(drag());handlers.dragenter(drag());
  handlers.dragleave();assert(classes.has('is-dragover'));handlers.dragleave();assert(!classes.has('is-dragover'));
});
test('正文拖动不被文件处理逻辑拦截，取消文件拖动会清理提示',()=>{
  const {handlers,classes,received}=setup(), text=drag(['text/plain']);
  handlers.dragenter(text);handlers.dragover(text);handlers.drop(text);
  assert.equal(text.prevented,undefined);assert.equal(received.length,0);
  handlers.dragenter(drag());handlers.blur();assert(!classes.has('is-dragover'));
});
test('拖放提供的多文件按原有顺序进入参考图队列',()=>{
  const {handlers,received}=setup(), files=[{name:'first.png'},{name:'second.webp'}];
  handlers.drop(drag(['Files'],files));assert.deepEqual(received,[files]);
});
