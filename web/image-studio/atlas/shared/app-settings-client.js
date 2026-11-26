(function(){
    'use strict';
    // 同一文档内共享 GET /api/image-studio/atlas/preferences/app：并发请求合并，短时间内复用结果。
    // 任一页面保存设置后通过 BroadcastChannel 通知其他 iframe 丢弃缓存。
    if(window.ShiyinAppSettings) return;
    const MAX_AGE_MS = 1500;
    const CHANNEL_NAME = 'shiyin-app-settings';
    let cached = null;
    let cachedAt = 0;
    let inflight = null;
    let inflightVersion = 0;
    let version = 0;
    const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel(CHANNEL_NAME) : null;

    function invalidate(){
        cached = null;
        cachedAt = 0;
        version += 1;
    }
    function notifyChanged(){
        invalidate();
        try { channel?.postMessage({type: 'app-settings:changed'}); } catch(error) {}
    }
    if(channel) channel.onmessage = invalidate;

    // 每个调用方拿到独立的 Response，body 可各自读取。
    function toResponse(entry){
        return new Response(entry.text, {
            status: entry.status,
            headers: {'Content-Type': entry.contentType},
        });
    }

    function get(options){
        if(options && options.fresh) invalidate();
        if(cached && Date.now() - cachedAt < MAX_AGE_MS) return Promise.resolve(toResponse(cached));
        if(!inflight || inflightVersion !== version){
            const startedVersion = version;
            inflightVersion = startedVersion;
            const request = fetch('/api/image-studio/atlas/preferences/app', {cache: 'no-store'})
                .then(async response => ({
                    ok: response.ok,
                    status: response.status,
                    contentType: response.headers.get('Content-Type') || 'application/json',
                    text: await response.text(),
                }))
                .then(entry => {
                    // 4xx（如非管理员的 403）同样短时复用；5xx 与网络错误不缓存，下次调用重试。
                    if(entry.status < 500 && startedVersion === version){
                        cached = entry;
                        cachedAt = Date.now();
                    }
                    return entry;
                })
                .finally(() => { if(inflight === request) inflight = null; });
            inflight = request;
        }
        return inflight.then(toResponse);
    }

    window.ShiyinAppSettings = {get, invalidate, notifyChanged};
})();
