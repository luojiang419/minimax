const EASING = 'cubic-bezier(.22,1,.36,1)';
const $ = id => document.getElementById(id);

// 预览与全屏各自保存缩放位置，切换图片时回到适应窗口。
export class ImageViewer {
  constructor({images, selected, select, error, onOpen = () => {}}) {
    Object.assign(this, {images, selected, select, error, onOpen});
    this.dialog = $('imageDialog');
    this.closing = false;
    this.revision = 0;
    this.surfaces = [
      {stage:$('previewStage'), image:$('preview'), label:$('previewScale')},
      {stage:$('viewerStage'), image:$('largeImage'), label:$('viewerScale')},
    ];
    for (const surface of this.surfaces) {
      surface.view = {scale:1, x:0, y:0};
      this.bindSurface(surface);
    }
    $('zoom').onclick = () => this.open();
    $('previewReset').onclick = () => this.reset(this.surfaces[0]);
    $('viewerReset').onclick = () => this.reset(this.surfaces[1]);
    $('viewerZoomIn').onclick = () => this.zoom(this.surfaces[1], 1.25);
    $('viewerZoomOut').onclick = () => this.zoom(this.surfaces[1], .8);
    $('previousImage').onclick = () => this.move(-1);
    $('nextImage').onclick = () => this.move(1);
    $('closeDialog').onclick = () => this.close();
    // 部分移动浏览器在滑动/缩放后会吞掉紧接着的兼容 click。
    // 明确处理工具栏的轻触，并取消重复的合成 click；键盘和鼠标保持原路径。
    for (const button of this.dialog.querySelectorAll('.viewer-toolbar button')) {
      let start;
      button.addEventListener('touchstart', event => {
        start = event.touches.length === 1 ? {x:event.touches[0].clientX,y:event.touches[0].clientY} : null;
      }, {passive:true});
      button.addEventListener('touchcancel', () => { start = null; }, {passive:true});
      button.addEventListener('touchend', event => {
        const point = event.changedTouches[0], rect = button.getBoundingClientRect();
        if (start && point && !event.touches.length && Math.hypot(point.clientX-start.x,point.clientY-start.y) < 12
          && point.clientX >= rect.left && point.clientX <= rect.right && point.clientY >= rect.top && point.clientY <= rect.bottom) {
          event.preventDefault();
          button.click();
        }
        start = null;
      }, {passive:false});
    }
    this.dialog.addEventListener('cancel', event => { event.preventDefault(); this.close(); });
    document.addEventListener('keydown', event => {
      if (this.closing || event.altKey || event.ctrlKey || event.metaKey || event.target.closest('input,textarea,select,[contenteditable="true"]')) return;
      if (!this.selected()) return;
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault(); this.move(event.key === 'ArrowRight' ? 1 : -1);
      } else if (event.key === 'Enter' && event.target === $('previewStage')) {
        event.preventDefault(); this.open();
      }
    });
    this.observer = new ResizeObserver(() => {
      for (const surface of this.surfaces) this.apply(surface);
    });
    this.surfaces.forEach(surface => this.observer.observe(surface.stage));
  }

  duration(ms) { return globalThis.WorkbenchMotion?.reduced() || matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : ms; }

  fit(surface) {
    const {width, height} = surface.stage.getBoundingClientRect();
    const image = surface.image;
    const ratio = Math.min(width / (image.naturalWidth || width || 1), height / (image.naturalHeight || height || 1));
    return {width, height, imageWidth:(image.naturalWidth || width) * ratio, imageHeight:(image.naturalHeight || height) * ratio};
  }

  apply(surface) {
    const {view, stage, image, label} = surface;
    const fit = this.fit(surface);
    const maxX = Math.max(0, (fit.imageWidth * view.scale - fit.width) / 2);
    const maxY = Math.max(0, (fit.imageHeight * view.scale - fit.height) / 2);
    view.x = Math.max(-maxX, Math.min(maxX, view.x));
    view.y = Math.max(-maxY, Math.min(maxY, view.y));
    image.style.transform = `translate3d(${view.x}px, ${view.y}px, 0) scale(${view.scale})`;
    stage.classList.toggle('is-zoomed', view.scale > 1.001);
    label.textContent = `${Math.round(view.scale * 100)}%`;
  }

  reset(surface) {
    surface.cancelDrag?.();
    surface.view = {scale:1, x:0, y:0};
    this.apply(surface);
  }

  zoom(surface, factor, point) {
    if (!this.selected() || this.closing) return;
    surface.animation?.cancel(); surface.ghost?.remove();
    const {view, stage} = surface;
    const rect = stage.getBoundingClientRect();
    const next = Math.max(1, Math.min(8, view.scale * factor));
    const x = point ? point.x - rect.left - rect.width / 2 : 0;
    const y = point ? point.y - rect.top - rect.height / 2 : 0;
    const ratio = next / view.scale;
    view.x = x - (x - view.x) * ratio;
    view.y = y - (y - view.y) * ratio;
    view.scale = next;
    this.apply(surface);
  }

  bindSurface(surface) {
    const {stage, image} = surface;
    image.addEventListener('dragstart', event => event.preventDefault());
    image.addEventListener('load', () => this.apply(surface));
    stage.addEventListener('wheel', event => {
      if (!this.selected() || event.target.closest('button')) return;
      event.preventDefault();
      const delta = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? stage.clientHeight : 1);
      this.zoom(surface, Math.exp(-Math.max(-500, Math.min(500, delta)) * .002), {x:event.clientX, y:event.clientY});
    }, {passive:false});
    let drag = null, suppressClick = false, pinchDistance = 0;
    const touches = new Map();
    const end = event => {
      if (!drag || event && drag.id !== event.pointerId) return;
      if (event?.type === 'pointerup' && drag.touch && surface === this.surfaces[1] && surface.view.scale <= 1.001) {
        const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
        if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) this.move(dx < 0 ? 1 : -1);
      }
      const {id} = drag;
      drag = null;
      stage.classList.remove('is-dragging');
      if (stage.hasPointerCapture(id)) stage.releasePointerCapture(id);
    };
    surface.cancelDrag = () => { end(); touches.clear(); pinchDistance = 0; };
    stage.addEventListener('pointerdown', event => {
      if (event.pointerType === 'touch' && this.selected() && !this.closing && !event.target.closest('button')) {
        // 适应窗口的页内预览保留原生纵向滚动；全屏内支持双指缩放。
        if (surface === this.surfaces[0] && surface.view.scale <= 1.001) return;
        touches.set(event.pointerId, {x:event.clientX,y:event.clientY});
        if (touches.size > 1) {
          event.preventDefault(); drag = null; stage.classList.remove('is-dragging'); suppressClick = true;
          const [a,b] = [...touches.values()];
          pinchDistance = Math.hypot(a.x-b.x,a.y-b.y);
          stage.setPointerCapture(event.pointerId);
          return;
        }
      }
      if (![0, 1].includes(event.button) || !event.isPrimary || !this.selected() || this.closing || event.target.closest('button')) return;
      // 阻止中键自动滚屏及鼠标原生拖动，平移由指针捕获持续处理。
      event.preventDefault();
      end();
      suppressClick = event.button === 1 || surface.view.scale > 1.001;
      surface.animation?.cancel(); surface.ghost?.remove();
      // 使用当前目标视图，避免“适应窗口”的过渡帧把旧缩放写回状态。
      stage.classList.add('is-dragging');
      this.apply(surface);
      drag = {id:event.pointerId, buttons:event.button === 1 ? 4 : 1,
        touch:event.pointerType === 'touch',
        x:event.clientX, y:event.clientY, originX:surface.view.x, originY:surface.view.y};
      stage.setPointerCapture(event.pointerId);
    });
    stage.addEventListener('pointermove', event => {
      if (touches.has(event.pointerId)) {
        touches.set(event.pointerId, {x:event.clientX,y:event.clientY});
        if (touches.size > 1) {
          const [a,b] = [...touches.values()];
          const distance = Math.hypot(a.x-b.x,a.y-b.y);
          if (pinchDistance > 0) this.zoom(surface, distance/pinchDistance, {x:(a.x+b.x)/2,y:(a.y+b.y)/2});
          pinchDistance = distance;
          return;
        }
      }
      if (!drag || drag.id !== event.pointerId) return;
      if (!(event.buttons & drag.buttons)) { end(event); return; }
      const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
      if (Math.hypot(dx, dy) > 4) suppressClick = true;
      surface.view.x = drag.originX + dx; surface.view.y = drag.originY + dy;
      this.apply(surface);
    });
    const release = event => { touches.delete(event.pointerId); if (touches.size < 2) pinchDistance = 0; end(event); };
    stage.addEventListener('pointerup', release);
    stage.addEventListener('pointercancel', release);
    stage.addEventListener('lostpointercapture', release);
    window.addEventListener('blur', surface.cancelDrag);
    stage.addEventListener('mousedown', event => {
      if (event.button === 1 && this.selected() && !event.target.closest('button')) event.preventDefault();
    });
    stage.addEventListener('auxclick', event => {
      if (event.button === 1 && this.selected() && !event.target.closest('button')) event.preventDefault();
    });
    stage.addEventListener('click', event => {
      if (surface === this.surfaces[0] && event.button === 0 && !suppressClick && surface.view.scale <= 1.001 && !event.target.closest('button') && this.selected()) this.open();
    });
  }

  async setImage(image, {direction = 0} = {}) {
    const revision = ++this.revision;
    this.updateNavigation();
    try {
      const loaded = new Image(); loaded.src = image.url;
      await loaded.decode();
      if (revision !== this.revision) return;
      for (const surface of this.surfaces) {
        surface.animation?.cancel(); surface.ghost?.remove();
        const previous = surface.image.getAttribute('src');
        if (previous && previous !== image.url && direction && (surface !== this.surfaces[1] || this.dialog.open)) {
          const ghost = surface.image.cloneNode();
          ghost.removeAttribute('id'); ghost.removeAttribute('hidden'); ghost.alt = ''; ghost.setAttribute('aria-hidden','true');
          ghost.classList.add('viewer-ghost'); surface.stage.append(ghost); surface.ghost = ghost;
          const animation = ghost.animate([{opacity:.65}, {opacity:0, transform:`translateX(${-direction * 36}px) scale(.98)`}], {duration:this.duration(260), easing:EASING});
          animation.finished.catch(() => {}).finally(() => ghost.remove());
        }
        surface.image.src = image.url;
        surface.image.alt = image.prompt || '生成的图片';
        this.reset(surface);
        if (direction) surface.animation = surface.image.animate([
          {opacity:0, transform:`translateX(${direction * 36}px) scale(.98)`},
          {opacity:1, transform:'translateX(0) scale(1)'},
        ], {duration:this.duration(280), easing:EASING});
      }
    } catch {
      if (revision === this.revision) {
        for (const surface of this.surfaces) {
          surface.animation?.cancel(); surface.ghost?.remove();
          surface.image.removeAttribute('src'); surface.image.alt = '图片加载失败，请重新选择图片';
          this.reset(surface);
        }
        this.error('图片加载失败，请检查连接或重新选择图片');
      }
    }
  }

  updateNavigation() {
    const images = this.images(), index = images.findIndex(image => image.id === this.selected()?.id);
    $('viewerPosition').textContent = index < 0 ? '' : `${index + 1} / ${images.length}`;
    $('previousImage').disabled = index <= 0;
    $('nextImage').disabled = index < 0 || index >= images.length - 1;
  }

  move(direction) {
    if (this.closing) return;
    const images = this.images(), index = images.findIndex(image => image.id === this.selected()?.id);
    const next = images[index + direction];
    if (index >= 0 && next) this.select(next, {direction});
  }

  open() {
    if (!this.selected() || this.dialog.open || this.closing) return;
    this.onOpen();
    this.focusBeforeOpen = document.activeElement;
    this.updateNavigation(); this.reset(this.surfaces[1]);
    this.dialog.showModal(); document.body.classList.add('viewer-open');
    if (window.parent !== window) window.parent.postMessage({type:'image-studio-viewer-state',open:true}, '*');
    this.dialog.animate([{opacity:0, transform:'translateY(12px) scale(.97)'}, {opacity:1, transform:'none'}], {duration:this.duration(280), easing:EASING});
    $('closeDialog').focus();
  }

  async close() {
    if (!this.dialog.open || this.closing) return;
    this.surfaces[1].cancelDrag?.();
    this.closing = true; this.dialog.classList.add('is-closing');
    try {
      await this.dialog.animate([{opacity:1, transform:'none'}, {opacity:0, transform:'translateY(12px) scale(.97)'}], {duration:this.duration(260), easing:EASING}).finished;
    } catch { /* 窗口隐藏或动画取消时也要完成退出。 */ }
    this.dialog.close(); this.dialog.classList.remove('is-closing'); this.closing = false;
    document.body.classList.remove('viewer-open');
    if (window.parent !== window) window.parent.postMessage({type:'image-studio-viewer-state',open:false}, '*');
    this.focusBeforeOpen?.focus({preventScroll:true});
  }
}
