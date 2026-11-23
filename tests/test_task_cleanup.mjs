import test from 'node:test';
import assert from 'node:assert/strict';
import {abnormalTask} from '../desktop-workbench/src/task-cleanup.js';
import {savedCloudTasks,saveCloudTask,mergeCloudTasks,allCloudTasks,flushCloudTasks} from '../desktop-workbench/src/cloud-h3.js';

test('云端清理标记抵抗旧响应与服务器任务重导入，账号隔离和有效成片保留',async()=>{
  const storage=()=>{const data=new Map();return {getItem:key=>data.get(key)||null,setItem:(key,value)=>data.set(key,value)};};
  globalThis.localStorage=storage();globalThis.sessionStorage=storage();
  globalThis.window={__TAURI__:{core:{invoke:async()=>{}}},dispatchEvent(){}};
  localStorage.setItem('minimax-active-generation-engine','platform_h3');sessionStorage.setItem('minimax-platform-user-id','alice');
  const base={provider:'platform',ownerId:'alice',cloud:true};
  for(const row of [{id:'bad',status:'failed'},{id:'no-output',status:'done'},{id:'active',status:'running'},
    {id:'saving',status:'done',output:'https://cdn.test/video.mp4'},
    {id:'saved',status:'done',localPath:'C:/saved.mp4'},
    {id:'other-user',status:'failed',ownerId:'bob'}])saveCloudTask({...base,...row});
  for(const row of savedCloudTasks(true).filter(abnormalTask))saveCloudTask({...row,historyHidden:true});
  saveCloudTask({...base,id:'bad',status:'running'});
  const merged=mergeCloudTasks(allCloudTasks(),[{...base,id:'bad',status:'failed'}]);
  assert.equal(merged.find(row=>row.id==='bad').historyHidden,true);
  assert.equal(allCloudTasks().find(row=>row.id==='other-user').historyHidden,undefined);
  assert.deepEqual(savedCloudTasks(true).map(row=>row.id).sort(),['active','saved','saving']);
  await flushCloudTasks();
});
