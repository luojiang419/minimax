import test from 'node:test';
import assert from 'node:assert/strict';
import {normalizeNodeAddress, probeNode} from '../desktop-workbench/src/compute-node.js';

test('节点地址补齐协议与默认端口', () => {
  assert.equal(normalizeNodeAddress('192.168.1.20'), 'http://192.168.1.20:7890');
  assert.equal(normalizeNodeAddress(' 192.168.1.20:7860/ '), 'http://192.168.1.20:7860');
  assert.equal(normalizeNodeAddress('https://gpu.example.com'), 'https://gpu.example.com');
  assert.equal(normalizeNodeAddress('node.local:9000'), 'http://node.local:9000');
  assert.equal(normalizeNodeAddress('203.0.113.8:45678'), 'http://203.0.113.8:45678');
});

test('节点地址拒绝路径、凭据和不安全格式', () => {
  for (const address of ['', 'example.com/api', 'http://user:pass@example.com:7890', 'example.com:70000', 'https://example.com?x=1']) {
    assert.throws(() => normalizeNodeAddress(address), address);
  }
});

test('连接探测只接受兼容的节点 API', async () => {
  const fetcher = async (url) => {
    assert.equal(url, 'http://192.168.1.20:7890/api/node-info');
    return {ok:true,json:async () => ({api:'minimax-compute-node',version:1})};
  };
  assert.equal((await probeNode('192.168.1.20', fetcher)).base, 'http://192.168.1.20:7890');
  await assert.rejects(probeNode('192.168.1.20', async () => ({ok:true,json:async () => ({api:'other',version:1})})));
});

test('节点入口网络限制与普通服务异常分别提示', async () => {
  await assert.rejects(probeNode('node.local', async () => ({ok:false,status:403,
    json:async () => ({error:'network_not_allowed'})})), /入口拒绝当前网络访问.*network_not_allowed/);
  await assert.rejects(probeNode('node.local', async () => ({ok:false,status:503,
    json:async () => {throw new Error('not JSON');}})), /节点响应异常 \(503\)/);
});
