const {execFileSync} = require('node:child_process');

function readPlatformUrls() {
  try {
    const code = 'import json; from node_monitor.agent import runtime_environment,access_urls; print(json.dumps(access_urls(runtime_environment())))';
    const output = execFileSync('/root/minimax-node/venv/bin/python', ['-c', code],
      {cwd:'/root/minimax-node', encoding:'utf8', timeout:5000, stdio:['ignore','pipe','ignore']});
    const urls = JSON.parse(output);
    return Array.isArray(urls) ? urls : [];
  } catch {
    return [];
  }
}

function platformAddress(incoming, platformUrls) {
  if (!incoming) return null;
  let host;
  try {
    host = new URL(`http://${incoming}`);
    if (host.username || host.password || host.pathname !== '/' || host.search || host.hash) return null;
  } catch { return null; }
  for (const value of platformUrls) {
    try {
      const address = new URL(value);
      if (!['http:','https:'].includes(address.protocol) || address.username || address.password ||
          address.pathname !== '/' || address.search || address.hash) continue;
      const instance = name => name.toLowerCase().match(/^(uu\d+-[a-f0-9]+(?:-[a-f0-9]+)*)\.west[a-z]\.seetacloud\.com$/)?.[1];
      const sameHost = host.hostname.toLowerCase() === address.hostname.toLowerCase();
      const sameInstance = instance(host.hostname) && instance(host.hostname) === instance(address.hostname);
      // AutoDL可用不同地域入口访问同一实例。只补可信端口，保留请求实际主机。
      if ((sameHost || sameInstance) && (!host.port || host.port === address.port)) {
        const result = new URL(address.origin);
        result.hostname = host.hostname;
        return result;
      }
    } catch { /* 忽略损坏的平台地址，保留原 Host。 */ }
  }
  return null;
}

function publicHost(incoming, platformUrls) {
  return platformAddress(incoming, platformUrls)?.host || incoming;
}

function publicProtocol(incoming, platformUrls) {
  return platformAddress(incoming, platformUrls)?.protocol.slice(0, -1) || null;
}

module.exports = {readPlatformUrls, publicHost, publicProtocol};
