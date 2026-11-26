// 仅适配宿主地址和浏览器缓存命名；画布操作由原版模块实现。
(() => {
  const params = new URLSearchParams(location.search);
  const apiBase = new URL(params.get('apiBase') || location.origin).origin;
  const prefix = '/api/image-studio/atlas';
  const namespace = 'minimax-atlas:' + apiBase + ':' + params.get('source') + ':';
  window.minimaxAtlasStorage = {
    getItem: key => localStorage.getItem(namespace + key),
    setItem: (key, value) => localStorage.setItem(namespace + key, value),
    removeItem: key => localStorage.removeItem(namespace + key),
  };
  const nativeFetch = window.fetch.bind(window);
  const rebase = value => {
    if (typeof value === 'string' && value.startsWith('/api/image-studio/')) return new URL(value, apiBase).href;
    if (Array.isArray(value)) return value.map(rebase);
    if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, rebase(item)]));
    return value;
  };
  window.fetch = async (input, options = {}) => {
    const url = typeof input === 'string' ? input : input.url;
    if (!url.startsWith(prefix)) return nativeFetch(input, options);
    const response = await nativeFetch(new URL(url, apiBase), {...options, credentials:'include'});
    if (!response.headers.get('Content-Type')?.includes('application/json')) return response;
    return new Response(JSON.stringify(rebase(await response.json())), {
      status:response.status, statusText:response.statusText, headers:response.headers,
    });
  };
  window.minimaxAtlasAPI = apiBase;
})();
