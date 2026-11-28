(function(){
    'use strict';
    if(window.StudioRouteActivity) return;
    // 开关可在诊断时恢复旧行为；只信任同源宿主发来的路由消息。
    const ROUTE_ACTIVITY_ENABLED = true;
    const subscribers = new Set();
    function isActive(){
        if(!ROUTE_ACTIVITY_ENABLED) return true;
        if(document.visibilityState !== 'visible') return false;
        try {
            let current=window;
            while(current!==current.top){if(current.frameElement?.dataset.routeActive==='0')return false;current=current.parent;}
            return true;
        }
        catch(error) { return true; }
    }
    let active = isActive();
    function update(){
        const next = isActive();
        if(next === active) return;
        active = next;
        for(const frame of document.querySelectorAll('iframe'))frame.contentWindow?.postMessage({type:'studio-route-active',active},location.origin);
        for(const callback of subscribers) callback(active);
    }
    function subscribe(callback){
        subscribers.add(callback);
        return () => subscribers.delete(callback);
    }
    // 同一个回调不会重叠执行；恢复立即刷新。backgroundMs 只供生成任务使用。
    function poll(callback, intervalMs, options={}){
        let timer = null, disposed = false, running = false, refreshPending = false;
        const delay = () => isActive() ? (typeof intervalMs === 'function' ? intervalMs() : intervalMs) : (options.backgroundMs || 0);
        function schedule(){
            clearTimeout(timer);
            if(!disposed && delay()) timer = setTimeout(run, delay());
        }
        async function run(){
            clearTimeout(timer);
            if(disposed || !delay()) return;
            if(running){ refreshPending = true; return; }
            running = true;
            try { await callback(); }
            catch(error) { console.warn('后台刷新失败', error); }
            finally {
                running = false;
                if(refreshPending && !disposed){ refreshPending = false; void run(); }
                else schedule();
            }
        }
        const unsubscribe = subscribe(visible => { if(visible) void run(); else schedule(); });
        if(options.immediate !== false) void run(); else schedule();
        return () => { disposed = true; refreshPending = false; clearTimeout(timer); unsubscribe(); };
    }
    window.addEventListener('message', event => {
        if(event.origin !== location.origin || event.source !== window.parent || event.data?.type !== 'studio-route-active') return;
        update();
    });
    document.addEventListener('visibilitychange', update);
    window.StudioRouteActivity = {isActive, subscribe, poll, refresh:update};
    function notifyReady(){
        if(window.parent === window || !document.querySelector('button,input,select,textarea,a[href],[tabindex]')) return;
        window.parent.postMessage({type:'studio-frame-interactive'}, location.origin);
    }
    if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', notifyReady, {once:true});
    else notifyReady();
})();
