import test from 'node:test';
import assert from 'node:assert/strict';
import {normalizeApiBase,submissionBase,rebaseServiceUrl} from '../desktop-workbench/src/service-endpoint.js';

test('只迁移明确属于本地服务的端口，远端节点和运行模式保持绑定',()=>{
  const snapshot={apiBase:'http://127.0.0.1:7860',endpointMode:'local'};
  assert.equal(submissionBase(snapshot,{apiBase:'http://127.0.0.1:47231',endpointMode:'local'}),'http://127.0.0.1:47231');
  for(const mode of ['node','web',undefined])assert.throws(()=>submissionBase({...snapshot,endpointMode:mode},{apiBase:'http://127.0.0.1:47231',endpointMode:mode}));
  assert.throws(()=>submissionBase(snapshot,{apiBase:snapshot.apiBase,endpointMode:'node'}));
});

test('地址校验拒绝凭据和非服务根路径，媒体迁移不改动云端或本地素材',()=>{
  for(const value of ['file:///a','http://secret@localhost:7860','http://localhost:7860/api','http://localhost:7860/?key=secret'])assert.equal(normalizeApiBase(value),null);
  assert.equal(normalizeApiBase('http://localhost:17860/'),'http://localhost:17860');
  const previous='http://127.0.0.1:7860',current='http://127.0.0.1:47231';
  assert.equal(rebaseServiceUrl(previous+'/outputs/a.mp4?v=1',previous,current),current+'/outputs/a.mp4?v=1');
  for(const value of ['blob:sample','data:image/png;base64,abc','/outputs/a.mp4','https://cloud.example/a.mp4'])assert.equal(rebaseServiceUrl(value,previous,current),value);
});
