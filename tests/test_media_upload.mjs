import assert from 'node:assert/strict';
import test from 'node:test';
import {uploadJson,uploadText} from '../desktop-workbench/src/media-upload.js';

class Request {
  constructor() {this.upload={};Request.current=this;}
  open(method,url) {this.method=method;this.url=url;}
  setRequestHeader() {}
  send(body) {this.body=body;}
  abort() {this.onabort();}
  respond(status,body) {this.status=status;this.responseText=body;this.onload();}
}
globalThis.XMLHttpRequest=Request;

test('字节上传与服务器确认分开，确认前不返回生成任务',async()=>{
  const changes=[];
  const result=uploadJson('/upload',{body:'payload',onProgress:value=>changes.push(value)});
  const xhr=Request.current;
  xhr.upload.onprogress({lengthComputable:true,loaded:25,total:100});
  assert.equal(changes.at(-1).percent,25);
  assert(changes.at(-1).speed>0);
  xhr.upload.onload({lengthComputable:true,loaded:100,total:100});
  assert.equal(changes.at(-1).phase,'processing');
  let resolved=false;result.then(()=>{resolved=true;});
  await Promise.resolve();assert.equal(resolved,false);
  xhr.respond(200,'{"id":"accepted"}');
  assert.equal((await result).id,'accepted');
  assert.equal(changes.at(-1).phase,'done');
});

test('上传失败保留HTTP状态，取消不会产生成功任务',async()=>{
  const errors=[];
  const first=uploadJson('/upload',{onProgress:value=>errors.push(value)});
  Request.current.respond(503,'<html>Unavailable</html>');
  await assert.rejects(first,error=>error.status===503&&error.message.includes('503'));
  assert.equal(errors.at(-1).phase,'failed');
  const controller=new AbortController();
  const second=uploadJson('/upload',{signal:controller.signal});
  controller.abort();
  await assert.rejects(second,{name:'AbortError'});
});

test('上传信息显示真实大小与速率，确认阶段不声称正在采样',()=>{
  assert.match(uploadText({phase:'uploading',loaded:1024,total:2048,speed:512,percent:50}),/1.0 KB.*2.0 KB.*512 B\/s.*50%/);
  assert.match(uploadText({phase:'processing',loaded:2048,total:2048}),/等待服务器确认/);
  assert.doesNotMatch(uploadText({phase:'processing',loaded:2048,total:2048}),/生成中|采样/);
});
