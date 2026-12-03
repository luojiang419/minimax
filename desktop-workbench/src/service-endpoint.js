// 地址变化只有在明确属于同一本地服务时才允许迁移待提交任务。
export function normalizeApiBase(value) {
  try {
    const url = new URL(value);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.pathname !== '/' || url.search || url.hash) return null;
    return url.origin;
  } catch { return null; }
}

export function bindServiceAddressSelect(select, loadAddresses) {
  let base = '';
  let local = false;
  let picked = '';
  let request;
  let available;

  function render(address, showLocalAddresses) {
    if (base !== address || local !== showLocalAddresses) picked = '';
    base = address;
    local = showLocalAddresses;
    const options = local && available?.base === base ? available.options : [base];
    const existing = Array.from(select.options, option => option.value);
    if (existing.length !== options.length || options.some((option, index) => option !== existing[index])) {
      select.replaceChildren(...options.map(option => new Option(option, option)));
    }
    select.value = options.includes(picked) ? picked : options[0];
    select.title = select.value;
  }

  select.addEventListener('change', () => { picked = select.value; select.title = picked; });

  return {
    render,
    async discover(address, force) {
      if (request?.base === address && !force) return;
      const pending = {base: address};
      request = pending;
      const data = await loadAddresses(address).catch(() => null);
      if (request !== pending || !Array.isArray(data?.lan_addresses)) return;
      const api = new URL(address);
      if (data.lan_port) api.port = String(data.lan_port);
      const fallback = api.origin;
      const addresses = data.lan_addresses.map(ip => {
        api.hostname = ip;
        return api.origin;
      });
      available = {base: address, options: [...new Set([...addresses, fallback])]};
      if (base === address) render(base, local);
    },
  };
}

export function submissionBase(snapshot, service) {
  const previous = normalizeApiBase(snapshot.apiBase);
  const current = normalizeApiBase(service.apiBase);
  if (!current || !previous) throw new Error('生成服务地址无效，请重新连接');
  if (snapshot.endpointMode && service.endpointMode && snapshot.endpointMode !== service.endpointMode) {
    throw new Error('运行模式已切换，请切回原模式后重试此任务');
  }
  if (previous !== current && !(snapshot.endpointMode === 'local' && service.endpointMode === 'local')) {
    throw new Error('节点已切换，请切回原节点后重试此任务');
  }
  return current;
}

export function rebaseServiceUrl(value, previous, current) {
  if (typeof value !== 'string' || !/^https?:\/\//.test(value)) return value;
  try {
    const url = new URL(value);
    return url.origin === previous ? current + url.pathname + url.search + url.hash : value;
  } catch { return value; }
}

export function rebaseServiceMedia(root, previous, current) {
  for (const element of root.querySelectorAll('img,video,audio,source,a,[data-src]')) {
    for (const attribute of ['src','href','poster','data-src']) {
      const value=element.getAttribute(attribute), updated=rebaseServiceUrl(value,previous,current);
      if (updated !== value) element.setAttribute(attribute,updated);
    }
  }
}
