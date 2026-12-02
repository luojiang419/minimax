import test from 'node:test';
import assert from 'node:assert/strict';
import {hideArchivedVideoFiles, RemoteTaskArchive} from '../desktop-workbench/src/remote-tasks.js';

test('旧服务和重启后的缓存按归档关系隐藏同来源文件，保留其他节点同名视频', async()=>{
  const id='0123456789abcdef0123456789abcdef';
  const base='http://node:8000', other='http://other:8000';
  const name='H3-20261202-233210-'+id+'.mp4';
  const task={id:'job',lan:true,status:'done',output:'/api/lan/works/'+id+'/file',steps:8,
    works:[{filename:name,source_filename:'original.mp4',source_node:''}]};
  const archive=new RemoteTaskArchive(async()=>{},async()=>{},()=>{},{add(){}});
  const saved=await archive.remember(base,'video',task);
  const file=(filename,sourceBase)=>({id:'file:'+filename,sourceBase,kind:'video'});
  const original=file('original.mp4',base), duplicate=file(name,base), independent=file(name,other);
  assert.deepEqual(hideArchivedVideoFiles([saved,original,duplicate,independent]),[saved,independent]);
  const old={...saved,works:undefined};
  assert.deepEqual(hideArchivedVideoFiles([old,duplicate,independent]),[old,independent]);
  const local={...task,sourceBase:''}, imported=file(name,'');
  assert.deepEqual(hideArchivedVideoFiles([local,imported,independent]),[local,independent]);
  assert.deepEqual(hideArchivedVideoFiles([imported]),[imported]);
});
