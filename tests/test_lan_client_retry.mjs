import test from 'node:test';
import assert from 'node:assert/strict';
import {lanAssistantCommand} from '../desktop-workbench/src/lan-client.js';

const reply=(status,data)=>({ok:status<300,status,json:async()=>data});

test('服务器助手设备生成中返回稍后重试时等待并重试，不判为优化失败',async()=>{
  const replies=[reply(409,{detail:'AI 助手所在设备正在生成上一条任务',retry_after:0.01}),reply(200,{prompt:'优化完成',optimizer:{source:'assistant'}})];
  const calls=[];globalThis.fetch=async(url,options)=>{calls.push(url);return replies.shift();};
  const waits=[];
  const result=await lanAssistantCommand('http://server','optimize_server_prompt',{request:{prompt:'p'},waiting:message=>waits.push(message)});
  assert.equal(result.prompt,'优化完成');
  assert.equal(calls.length,2);
  assert.deepEqual(waits,['AI 助手所在设备正在生成上一条任务']);
});

test('等待期间取消立即停止，普通冲突仍按失败返回',async()=>{
  globalThis.fetch=async()=>reply(409,{detail:'忙',retry_after:0.01});
  await assert.rejects(lanAssistantCommand('http://server','optimize_server_prompt',{request:{},check:()=>{throw new Error('任务已取消');}}),/任务已取消/);
  globalThis.fetch=async()=>reply(409,{detail:'请求 ID 冲突'});
  await assert.rejects(lanAssistantCommand('http://server','optimize_server_prompt',{request:{}}),/请求 ID 冲突/);
});
