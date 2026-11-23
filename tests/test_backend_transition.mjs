import assert from 'node:assert/strict';
import test from 'node:test';
import {backendTransition,accelerationSaveFeedback} from '../desktop-workbench/src/acceleration-status.js';

test('queued switch and live restart cannot report ready', () => {
  for (const state of ['waiting_restart','restarting','checking_nodes']) {
    const status = {ready:true,acceleration_mode:'vsa_4step',h3_nodes:{ok:true},
      backend_start:{state,restarting:true,message:'正在应用加速方案'}};
    assert.match(backendTransition(status).title, /等待切换|重启中/);
    assert.notEqual(accelerationSaveFeedback('vsa_4step',status).state,'已生效');
  }
});
test('restart error is visible, normal readiness clears transition', () => {
  assert.equal(backendTransition({backend_start:{state:'failed',error:'节点无法加载'}}).message,'节点无法加载');
  assert.equal(backendTransition({backend_start:{state:'ready',restarting:false}}),null);
});
