// 完整原版编辑器位于 atlas/；这里只负责工作台全屏入口和结果回传。
export class LocalImageEditor {
  constructor({onOpen, onResult, onSettings, apiBase}) {
    Object.assign(this, {onOpen, onResult, onSettings, apiBase});
    this.dialog = document.getElementById('localEditDialog');
    this.frame = document.getElementById('localEditFrame');
    this.dialog.addEventListener('cancel', event => {event.preventDefault(); this.close();});
    window.addEventListener('message', event => {
      if (event.source !== this.frame.contentWindow || event.origin !== location.origin) return;
      if (event.data?.type === 'minimax-atlas-closed') {
        this.dialog.close(); this.frame.dataset.routeActive = '0'; this.onOpen(false);
      } else if (event.data?.type === 'minimax-atlas-result') this.onResult(event.data.image);
      else if (event.data?.type === 'minimax-atlas-ready' && this.dialog.open) this.showFrame();
      else if (event.data?.type === 'studio-open-api-settings') this.onSettings?.();
    });
  }
  open(images) {
    images = [...new Map((Array.isArray(images) ? images : [images]).filter(Boolean).map(image => [image.id, image])).values()];
    if (!images.length) return;
    const base = this.apiBase?.() || new URL(images[0].url, location.href).origin;
    const key = base + ':' + images.map(image => image.id).join(',');
    if (key !== this.key) {
      this.key = key;
      const url = new URL('./atlas/index.html', new URL('./', import.meta.url));
      const params = new URLSearchParams({apiBase:base});
      images.forEach(image => params.append('source', image.id));
      url.search = params.toString();
      this.frame.src = url.href;
    }
    if (!this.dialog.open) {this.dialog.showModal(); this.onOpen(true);}
    this.showFrame();
  }
  showFrame() {
    this.frame.dataset.routeActive = '1';
    this.frame.contentWindow?.postMessage({type:'minimax-atlas-visible'}, location.origin);
    this.frame.contentWindow?.postMessage({type:'studio-route-active', active:true}, location.origin);
  }
  close() {
    if (this.dialog.open) this.frame.contentWindow?.postMessage({type:'minimax-atlas-close'}, location.origin);
  }
  updateJobs() {}
  rekey() {}
}
