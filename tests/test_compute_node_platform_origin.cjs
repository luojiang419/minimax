const test = require('node:test');
const assert = require('node:assert/strict');
const {publicHost, publicProtocol} = require('../deploy/compute-node/platform-origin.cjs');

for (const domain of ['first-instance.example','next-image-instance.example']) {
  test(`恢复当前平台入口端口 ${domain}`, () => {
    assert.equal(publicHost(domain,[`https://${domain}:8443`]),`${domain}:8443`);
    assert.equal(publicHost(`${domain}:8443`,[`https://${domain}:8443`]),`${domain}:8443`);
  });
}
test('不替换其他域名、不信任旧域名或错误端口', () => {
  assert.equal(publicHost('new.example',['https://old.example:8443']),'new.example');
  assert.equal(publicHost('new.example:9000',['https://new.example:8443']),'new.example:9000');
  assert.equal(publicHost('evil.example',['https://new.example:8443']),'evil.example');
});
test('IPv6 公网入口正确添加方括号端口', () => {
  assert.equal(publicHost('[2001:db8::1]',['https://[2001:db8::1]:8443']),'[2001:db8::1]:8443');
});
test('缺失和损坏平台地址保留原 Host，拒绝 URL 凭据混入', () => {
  assert.equal(publicHost('new.example',[]),'new.example');
  assert.equal(publicHost('new.example',['bad','ftp://new.example:8443','https://user:pass@new.example:8443']),'new.example');
  assert.equal(publicHost('user@new.example',['https://new.example:8443']),'user@new.example');
});

test('同一AutoDL实例备用地域入口保留主机并恢复可信端口与协议', () => {
  const urls=['https://uu825539-793130d90b2c.weste.seetacloud.com:8443'];
  for(const host of ['uu825539-793130d90b2c.westd.seetacloud.com','uu825539-793130d90b2c.westd.seetacloud.com:8443']) {
    assert.equal(publicHost(host,urls),'uu825539-793130d90b2c.westd.seetacloud.com:8443');
    assert.equal(publicProtocol(host,urls),'https');
  }
});

test('备用地域不能信任其他用户、实例、非官方后缀或错误端口', () => {
  const urls=['https://uu825539-793130d90b2c.weste.seetacloud.com:8443'];
  for(const host of ['uu999999-793130d90b2c.westd.seetacloud.com',
    'uu825539-111111111111.westd.seetacloud.com','uu825539-793130d90b2c.westd.seetacloud.com.evil.invalid',
    'uu825539-793130d90b2c.westd.seetacloud.com:9000']) {
    assert.equal(publicHost(host,urls),host);
    assert.equal(publicProtocol(host,urls),null);
  }
});

test('可信协议只来自有效平台入口，不采纳路径或查询参数', () => {
  assert.equal(publicProtocol('node.example',['https://node.example:8443']),'https');
  assert.equal(publicProtocol('node.example',['http://node.example:6008']),'http');
  for(const url of ['https://node.example:8443/path','https://node.example:8443?port=8443','https://node.example:8443/#hash']) {
    assert.equal(publicHost('node.example',[url]),'node.example');
    assert.equal(publicProtocol('node.example',[url]),null);
  }
});
