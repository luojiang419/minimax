// API Key 只在连接请求中使用；浏览器保存受限 HttpOnly 会话，不写入本地存储。
export class ImageConnection {
  constructor({base, connected}) {
    this.base = base; this.connected = connected; this.requiredKey = false;
    this.button = document.createElement('button');
    this.button.id = 'imageConnection'; this.button.type = 'button';
    this.button.hidden = true; this.button.textContent = '连接图片服务';
    document.querySelector('.header-actions').prepend(this.button);
    this.button.onclick = () => this.open();
  }
  required() {
    this.requiredKey = true; this.button.hidden = false; this.button.textContent = '连接图片服务';
  }
  observe(authenticated) {
    if (authenticated) { this.requiredKey = false; this.button.hidden = false; this.button.textContent = '图片连接设置'; }
  }
  open() {
    if (!this.dialog) {
      this.dialog = document.createElement('dialog');
      this.dialog.className = 'image-connection-dialog';
      this.dialog.setAttribute('aria-label','连接图片服务');
      this.dialog.innerHTML = '<form><h2>连接图片服务</h2><p>此主机已启用 API Key 验证。请在主机工作台的“设置 → API Key”复制已有密钥。</p><label>API Key<input type="password" autocomplete="off" spellcheck="false" required></label><p role="status" aria-live="polite"></p><div><button type="button" data-disconnect>断开连接</button><button type="button" data-cancel>取消</button><button type="submit">连接</button></div></form>';
      document.body.append(this.dialog);
      this.dialog.querySelector('[data-cancel]').onclick = () => this.dialog.close();
      this.dialog.addEventListener('close', () => { this.dialog.querySelector('input').value = ''; });
      this.dialog.querySelector('[data-disconnect]').onclick = async () => {
        try {
          await this.request('DELETE'); this.required(); this.dialog.close(); await this.connected();
        } catch (error) { this.dialog.querySelector('[role=status]').textContent = error.message; }
      };
      this.dialog.querySelector('form').onsubmit = async event => {
        event.preventDefault();
        const input = this.dialog.querySelector('input'), submit = this.dialog.querySelector('[type=submit]');
        const status = this.dialog.querySelector('[role=status]');
        submit.disabled = true; status.textContent = '正在验证连接…';
        try {
          await this.request('POST', input.value.trim()); input.value = '';
          this.requiredKey = false; this.dialog.close(); await this.connected();
        } catch (error) { status.textContent = error.message; }
        finally { submit.disabled = false; }
      };
    }
    this.dialog.querySelector('[role=status]').textContent = '';
    this.dialog.showModal(); this.dialog.querySelector('input').focus();
  }
  async request(method, key) {
    const base = new URL(this.base());
    if (base.origin !== location.origin) throw new Error('请直接打开此主机的 Web 地址后连接图片服务');
    const controller = new AbortController(), timer = setTimeout(() => controller.abort(),10000);
    try {
      const response = await fetch(new URL('/api/image-studio/session',base), {method,credentials:'same-origin',
        headers:key ? {Authorization:`Bearer ${key}`} : {},signal:controller.signal});
      const data = await response.json().catch(()=>({}));
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '连接失败，请检查 API Key');
      return data;
    } catch (error) { throw new Error(error.name === 'AbortError' ? '连接超时，请检查主机或网络后重试' : error.message); }
    finally { clearTimeout(timer); }
  }
}
