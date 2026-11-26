(function(global){
    'use strict';
    if(global.StudioTextEditor) return;
    const SELECTOR = 'textarea, [contenteditable="true"], [contenteditable=""], [contenteditable="plaintext-only"], [role="textbox"][aria-multiline="true"]';
    const records = new Map(), layers = new Map();
    let frame = 0, session = null;
    const px = value => Number.parseFloat(value) || 0;
    const english = () => (document.documentElement.lang || '').startsWith('en');
    const words = () => english() ? {expand:'Full screen', title:'Full screen editor', close:'Close', done:'Done', hint:'Changes sync to the original field · Esc to return', readonly:'Read only', missing:'The original field was removed. Copy your text before closing.'} : {expand:'全屏编辑', title:'全屏编辑', close:'关闭', done:'完成编辑', hint:'修改同步回原编辑框 · Esc 返回', readonly:'只读文本', missing:'原编辑框已被移除，请复制文本后关闭。'};

    const CLASSIC_EDITOR_BATCH_SIZE_ENABLED = true;
    let sizeBatch=null;
    function readFixedSize(el){
        const style=getComputedStyle(el);
        const line=px(style.lineHeight)||px(style.fontSize)*1.5||20;
        const rows=Number(el.getAttribute('rows'))||4;
        return {el,height:Math.round(Math.min(240,Math.max(96,px(style.minHeight),line*rows+px(style.paddingTop)+px(style.paddingBottom)+2))),
            paddingRight:style.paddingRight,width:Math.min(600,Math.max(140,px(style.minWidth)))};
    }
    function writeFixedSize({el,height,paddingRight,width}){
        el.style.setProperty('--studio-editor-height',height+'px');
        el.style.setProperty('--studio-editor-padding-right',paddingRight);
        if(el.classList.contains('edit-text-inline'))el.style.setProperty('--studio-editor-width',width+'px');
        el.classList.add('studio-fixed-editor');
    }
    function batchFixedSize(callback){
        if(!CLASSIC_EDITOR_BATCH_SIZE_ENABLED){callback();return;}
        const previous=sizeBatch;sizeBatch=new Set();
        try{callback();const sizes=[...sizeBatch].map(readFixedSize);sizes.forEach(writeFixedSize);}
        finally{sizeBatch=previous;}
    }
    function fixedSize(el){
        if(!el || el.closest('.studio-text-focus')) return {height:0,maxHeight:0,changed:false};
        // 随容器伸缩的编辑框（如提示词节点）：不套用固定高度，仍保留全屏编辑入口。
        if(el.hasAttribute?.('data-text-focus-fill')){
            if(el.classList.contains('studio-fixed-editor')){
                el.classList.remove('studio-fixed-editor');
                ['--studio-editor-height','--studio-editor-padding-right','--studio-editor-width'].forEach(name => el.style.removeProperty(name));
            }
            return {height:el.offsetHeight,maxHeight:el.offsetHeight,changed:false};
        }
        if(!el.classList.contains('studio-fixed-editor')){
            if(sizeBatch)sizeBatch.add(el);else writeFixedSize(readFixedSize(el));
        }
        const height=px(el.style.getPropertyValue('--studio-editor-height'))||120;
        return {height,maxHeight:height,changed:false};
    }
    function layerFor(el){
        const host = el.closest('dialog[open]') || document.body;
        let layer = layers.get(host);
        if(!layer){
            layer = document.createElement('div'); layer.className = 'studio-editor-buttons';
            host.append(layer); layers.set(host, layer);
        }
        return layer;
    }
    function labelFor(el){
        const label = el.closest('label');
        return el.getAttribute('aria-label') || (el.labels?.[0]?.textContent || label?.querySelector('span, b')?.textContent || el.getAttribute('placeholder') || el.dataset.placeholder || '').trim().slice(0, 100);
    }
    function register(el){
        if(records.has(el)){fixedSize(el); return;}
        if(el.closest('.studio-text-focus, [data-text-focus-ignore]') || el.parentElement?.closest('[contenteditable="true"], [contenteditable="plaintext-only"]')) return;
        fixedSize(el);
        const button = document.createElement('button'); button.type = 'button'; button.className = 'studio-editor-expand';
        button.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 3H3v5M16 3h5v5M21 16v5h-5M8 21H3v-5"/></svg>';
        button.title = words().expand;
        const label = labelFor(el);
        button.setAttribute('aria-label', button.title + (label ? ' · ' + label : ''));
        if(!button.hidden)button.hidden = true;
        // 防止点击入口先触发源控件 blur 保存、父级表单提交或画布拖动。
        button.addEventListener('pointerdown', event => {event.preventDefault(); event.stopPropagation();});
        button.addEventListener('mousedown', event => {event.preventDefault(); event.stopPropagation();});
        button.addEventListener('click', event => {event.preventDefault(); event.stopPropagation(); open(el);});
        const wheel = event => event.stopPropagation();
        el.addEventListener('wheel', wheel, {passive:true});
        records.set(el, {button, wheel}); resize.observe(el);
    }
    function scan(root){
        if(root.nodeType !== 1) return;
        if(root.matches(SELECTOR)) register(root);
        root.querySelectorAll(SELECTOR).forEach(register);
    }
    function schedule(){ if(!frame) frame = requestAnimationFrame(layout); }
    function layout(){
        frame = 0;
        const writes=[];
        if(CLASSIC_EDITOR_BATCH_SIZE_ENABLED){
            for(const [el,record] of records){
                if(!el.isConnected){record.button.remove();resize.unobserve(el);el.removeEventListener('wheel',record.wheel);records.delete(el);continue;}
                if(!record.button.hidden)record.button.hidden=true;
            }
        }
        for(const [el, record] of records){
            if(!el.isConnected){
                record.button.remove(); resize.unobserve(el); el.removeEventListener('wheel', record.wheel); records.delete(el); continue;
            }
            const button = record.button;
            if(session || el.hidden || el.disabled || el.closest('[hidden], [inert]') || !el.getClientRects().length){if(!button.hidden)button.hidden = true; continue;}
            const rect = el.getBoundingClientRect(), style = getComputedStyle(el);
            if(style.visibility !== 'visible' || rect.width < 48 || rect.height < 28 || rect.bottom < 0 || rect.top > innerHeight){if(!button.hidden)button.hidden = true; continue;}
            const editorScale = rect.height / el.offsetHeight || 1;
            const size = Math.min(24, Math.max(14, 22 * editorScale));
            const inset = Math.max(3, 4 * editorScale);
            const scrollbar = Math.max(0, el.offsetWidth - el.clientWidth - px(style.borderLeftWidth) - px(style.borderRightWidth)) * editorScale;
            const buttonRight = rect.right - inset - scrollbar;
            const buttonTop = rect.top + inset;
            let top = Math.max(0, rect.top), right = Math.min(innerWidth, rect.right), bottom = Math.min(innerHeight, rect.bottom), left = Math.max(0, rect.left);
            for(let parent = el.parentElement; parent && parent !== document.body; parent = parent.parentElement){
                const css = getComputedStyle(parent);
                if(/hidden|clip|auto|scroll/.test(css.overflowX + css.overflowY)){
                    const box = parent.getBoundingClientRect();
                    top = Math.max(top, box.top); bottom = Math.min(bottom, box.bottom); left = Math.max(left, box.left); right = Math.min(right, box.right);
                }
            }
            // 只在编辑框自身右上角可见时显示，避免被裁切的节点按钮漂浮在画布边缘。
            if(top > buttonTop || right < buttonRight || bottom < buttonTop + size || left > buttonRight - size){if(!button.hidden)button.hidden = true; continue;}
            if(!button.hidden)button.hidden = true;
            const hit = document.elementFromPoint(buttonRight - size / 2, buttonTop + size / 2);
            if(hit !== el && !el.contains(hit)) continue;
            const layer = layerFor(el);
            const layerRect = layer.getBoundingClientRect(), scale = layerRect.width / layer.offsetWidth || 1;
            const write=()=>{
                if(button.parentElement !== layer)layer.append(button);
                button.style.setProperty('--focus-button-size',size/scale+'px');
                button.style.left=(buttonRight-size-layerRect.left)/scale+'px';
                button.style.top=(buttonTop-layerRect.top)/scale+'px';
                button.hidden=false;
            };
            if(CLASSIC_EDITOR_BATCH_SIZE_ENABLED)writes.push(write);else write();
        }
        writes.forEach(write=>write());
        for(const [host, layer] of layers){if(!host.isConnected || !layer.childElementCount){layer.remove(); layers.delete(host);}}
    }
    function resolveSource(current){
        if(current.source.isConnected) return current.source;
        if(current.snapshot?.selector){
            const replacement = document.querySelector(current.snapshot.selector);
            if(replacement && !replacement.closest('.studio-text-focus')) return (current.source = replacement);
        }
        return null;
    }
    function selectionIn(el){
        const selection = getSelection();
        if(!selection.rangeCount) return null;
        const range = selection.getRangeAt(0);
        if(!el.contains(range.startContainer) || !el.contains(range.endContainer)) return null;
        const path = node => {
            const indices = [];
            while(node !== el){indices.unshift([...node.parentNode.childNodes].indexOf(node)); node = node.parentNode;}
            return indices;
        };
        return {start:path(range.startContainer), end:path(range.endContainer), startOffset:range.startOffset, endOffset:range.endOffset};
    }
    function restoreSelection(el, saved){
        if(!saved) return;
        try{
            const nodeAt = path => path.reduce((node, index) => node.childNodes[index], el);
            const range = document.createRange();
            range.setStart(nodeAt(saved.start), saved.startOffset); range.setEnd(nodeAt(saved.end), saved.endOffset);
            const selection = getSelection(); selection.removeAllRanges(); selection.addRange(range);
        } catch(_) { /* 源控件可能在 input 回调中规范化内容，此时保留默认光标。 */ }
    }
    function sync(current){
        if(current.readonly || current.composing) return;
        const source = resolveSource(current);
        if(!source){current.status.textContent = words().missing; return;}
        if(current.reference) return; // 素材编辑器通过自己的 onChange 维护引用映射。
        if(source.tagName === 'TEXTAREA') source.value = current.editor.value;
        else if(current.editor.tagName === 'TEXTAREA') source.textContent = current.editor.value;
        else source.innerHTML = current.editor.innerHTML;
        source.dispatchEvent(new Event('input', {bubbles:true}));
    }
    function close(){
        const current = session;
        if(!current || current.closing || current.composing || current.reference?.composing) return;
        const savedSelection = current.reference ? current.reference.caret() : selectionIn(current.editor);
        sync(current);
        const source = resolveSource(current);
        if(!source && !current.missingAcknowledged){
            current.status.textContent = words().missing;
            current.missingAcknowledged = true;
            return;
        }
        if(source && !current.readonly) source.dispatchEvent(new Event('change', {bubbles:true}));
        current.closing = true;
        const finish = () => {
            if(session !== current) return;
            clearTimeout(current.closeTimer);
            current.reference?.destroy();
            session = null;
            current.dialog.close(); current.dialog.remove();
            document.documentElement.classList.remove('studio-text-focus-open');
            const target = resolveSource(current);
            if(target?.isConnected){
                target.focus({preventScroll:true});
                if(target.tagName === 'TEXTAREA') target.setSelectionRange(current.editor.selectionStart, current.editor.selectionEnd);
                else if(current.reference){
                    global.PromptReferenceEditor.forEditor(target)?.select(savedSelection.start, savedSelection.end);
                } else if(current.editor.tagName === 'TEXTAREA'){
                    restoreSelection(target, {start:[0], end:[0], startOffset:current.editor.selectionStart, endOffset:current.editor.selectionEnd});
                } else restoreSelection(target, savedSelection);
            }
            schedule();
        };
        if(!current.dialog.open || global.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches){finish(); return;}
        current.dialog.addEventListener('animationend', event => {
            if(event.target === current.dialog && event.animationName === 'studio-focus-panel-out') finish();
        });
        current.dialog.classList.add('is-closing');
        // 动画被宿主或主题样式中断时，也必须完成关闭并释放模态焦点。
        current.closeTimer = setTimeout(finish, 220);
    }
    function open(source){
        if(!source?.isConnected || source.disabled || session) return;
        const reference = global.PromptReferenceEditor?.forEditor?.(source);
        const savedSelection = reference ? reference.caret() : selectionIn(source);
        const dialog = document.createElement('dialog'); dialog.className = 'studio-text-focus';
        dialog.setAttribute('aria-label', words().title);
        dialog.innerHTML = '<header><div><h2></h2><p class="studio-focus-context"></p></div><button type="button" data-focus-close></button></header><div class="studio-focus-body"></div><footer><span role="status" aria-live="polite"></span><button type="button" class="studio-focus-done"></button></footer>';
        dialog.querySelector('h2').textContent = words().title;
        dialog.querySelector('.studio-focus-context').textContent = labelFor(source);
        dialog.querySelector('[data-focus-close]').textContent = words().close + ' · Esc';
        dialog.querySelector('.studio-focus-done').textContent = words().done;
        const readonly = source.readOnly || source.getAttribute('contenteditable') === 'false';
        // 无内嵌素材的 contenteditable 使用纯文本弹窗，避免不同样式的 DIV/BR 产生重复换行。
        const plain = source.tagName === 'TEXTAREA' || reference || !source.querySelector('[contenteditable="false"]');
        const editor = document.createElement(plain ? 'textarea' : 'div');
        editor.setAttribute('aria-label', words().title); editor.spellcheck = source.spellcheck;
        if(editor.tagName === 'TEXTAREA'){
            editor.value = reference ? reference.input.value : source.tagName === 'TEXTAREA' ? source.value : source.innerText;
            editor.readOnly = Boolean(readonly);
            const limit = reference ? reference.input.maxLength : source.maxLength;
            if(limit >= 0) editor.maxLength = limit;
            editor.placeholder = source.placeholder || source.dataset.placeholder || '';
        } else {
            editor.contentEditable = readonly ? 'false' : source.getAttribute('contenteditable') || 'true';
            editor.setAttribute('role', 'textbox'); editor.setAttribute('aria-multiline', 'true'); editor.innerHTML = source.innerHTML;
            if(readonly) editor.tabIndex = 0;
        }
        const status = dialog.querySelector('[role="status"]'); status.textContent = readonly ? words().readonly : words().hint;
        dialog.querySelector('.studio-focus-body').append(editor);
        document.body.append(dialog);
        const current = {source, dialog, editor, readonly, status, composing:false, snapshot:global.StudioFocusGuard?.capture(source)};
        session = current;
        if(reference) current.reference = reference.expandInto(editor, dialog, {
            resolve:() => global.PromptReferenceEditor.forEditor(resolveSource(current)),
            onMissing:() => {status.textContent = words().missing;}
        });
        editor.addEventListener('compositionstart', () => {current.composing = true;});
        editor.addEventListener('compositionend', () => {current.composing = false; sync(current);});
        editor.addEventListener('input', event => {if(!event.isComposing) sync(current);});
        if(editor.tagName !== 'TEXTAREA'){
            editor.addEventListener('paste', event => {
                event.preventDefault(); document.execCommand('insertText', false, event.clipboardData.getData('text/plain'));
            });
            editor.addEventListener('click', event => {
                const chip = event.target.closest('.loop-token-chip, .loop-smart-token-chip');
                if(!readonly && chip && event.target.closest('button')){
                    event.preventDefault(); chip.remove(); sync(current);
                }
            });
        }
        dialog.querySelectorAll('button').forEach(button => {if(button.matches('[data-focus-close], .studio-focus-done')) button.addEventListener('click', close);});
        dialog.addEventListener('cancel', event => {event.preventDefault(); close();});
        // 屏蔽页面级删除、生成、Esc 关闭父弹窗等快捷键，保留文本编辑快捷键。
        dialog.addEventListener('keydown', event => {
            if(current.closing){event.preventDefault(); event.stopPropagation(); return;}
            if(event.key === 'Escape' && !event.defaultPrevented && !event.isComposing && !current.composing){event.preventDefault(); close();}
            event.stopPropagation();
        });
        for(const name of ['pointerdown', 'mousedown', 'click', 'wheel']) dialog.addEventListener(name, event => event.stopPropagation());
        dialog.addEventListener('close', () => {if(session === current) close();});
        dialog.addEventListener('animationend', event => {
            if(event.target === dialog && event.animationName === 'studio-focus-panel-in' && current.reference && !current.reference.popup.hidden) current.reference.position();
        });
        document.documentElement.classList.add('studio-text-focus-open');
        dialog.showModal();
        (current.reference?.editor || editor).focus({preventScroll:true});
        if(current.reference) current.reference.select(savedSelection.start, savedSelection.end);
        else if(editor.tagName !== 'TEXTAREA') restoreSelection(editor, savedSelection);
        if(editor.tagName === 'TEXTAREA' && !reference){
            const start = source.selectionStart ?? editor.value.length;
            editor.setSelectionRange(start, source.selectionEnd ?? start);
        }
        schedule();
    }
    // 画布拖拽、框选、平移和缩放每帧都会改写样式；逐编辑框测量会造成强制布局。
    // 交互期间只隐藏入口按钮，静止后再统一定位一次。
    const INTERACTION_CLASSES = ['canvas-node-drag', 'canvas-node-resize', 'canvas-selecting', 'canvas-board-pan'];
    const VIEWPORT_SELECTOR = '#world, .world';
    const SETTLE_DELAY = 140;
    let settleTimer = 0;
    function interactionActive(){
        const list = document.body?.classList;
        return Boolean(list && INTERACTION_CLASSES.some(name => list.contains(name)));
    }
    function isViewportMutation(mutation){
        return mutation.type === 'attributes' && mutation.attributeName === 'style' && Boolean(mutation.target.matches?.(VIEWPORT_SELECTOR));
    }
    function defer(){
        if(frame){cancelAnimationFrame(frame); frame = 0;}
        for(const record of records.values()) if(!record.button.hidden) record.button.hidden = true;
        clearTimeout(settleTimer);
        settleTimer = setTimeout(() => {
            settleTimer = 0;
            if(interactionActive()) defer(); else schedule();
        }, SETTLE_DELAY);
    }
    function request(){ if(settleTimer || interactionActive()) defer(); else schedule(); }
    const resize = new ResizeObserver(request);
    const observer = new MutationObserver(mutations => {
        let changed = false, moving = false;
        batchFixedSize(()=>{for(const mutation of mutations){
            if(mutation.target.closest?.('.studio-editor-buttons, .studio-text-focus')) continue;
            if(mutation.type === 'childList') mutation.addedNodes.forEach(scan);
            else if(mutation.target.matches?.(SELECTOR)) register(mutation.target);
            if(isViewportMutation(mutation)) moving = true;
            changed = true;
        }});
        if(moving) defer();
        else if(changed) request();
    });
    function init(){
        batchFixedSize(()=>scan(document.body));
        observer.observe(document.body, {subtree:true, childList:true, attributes:true, attributeFilter:['class', 'style', 'hidden', 'disabled', 'contenteditable', 'open']});
        document.addEventListener('scroll', request, {capture:true, passive:true});
        global.addEventListener('resize', schedule);
        global.addEventListener('studio-ui-scale-change', schedule);
        schedule();
    }
    global.StudioTextEditor = {open, close, fixedSize, refresh:schedule, isEditing:el => session?.source === el};
    if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, {once:true}); else init();
})(window);
