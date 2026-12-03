(() => {
  if (window.top !== window) return;
  const script = document.currentScript;
  const revision = Number(script.dataset.revision);
  const mock = script.hasAttribute('data-mock');
  const message = mock ? '布局预览 · 示例数据' : '源码开发预览';
  document.title += ` · ${message}`;

  async function checkForChanges() {
    try {
      const response = await fetch('/__layout-preview/revision');
      if (response.ok && await response.json() !== revision) return location.reload();
    } catch { /* 预览服务重启后继续检查。 */ }
    setTimeout(checkForChanges, 700);
  }
  setTimeout(checkForChanges, 700);
  if (!mock) return;

  const origin = location.origin;
  const service = { running: true, web_url: origin, managed: false, message };
  const responses = {
    service_status: service,
    service_endpoint: service,
    start_service: { status: service },
    start_aux_service: { status: service },
    service_runtime_available: true,
    aux_runtime_available: true,
    api_status: { running: true, ready: false, jobs: [], message },
    get_panel_settings: { generation_engine: 'local', acceleration_mode: 'standard', default_steps: 20,
      workbench_reference_model: 'fl2va', cloud_clone_reference_type: 'source', download_mode: 'ask' },
    get_assistant_settings: { enabled: false },
    get_assistant_providers: { providers: [] },
    get_update_settings: { policy: 'disabled', networkMode: 'direct' },
    get_upscale_settings: { settings: { engine: 'realesrgan' }, topaz: { ready: false }, models: [], starlight: { message } },
    cloud_h3_configured: false,
    lan_client_state: { native_client: false },
    storage_paths: { output: message, database: message },
    install_directory_status: { path: message, source: 'preview' },
  };
  window.MinimaxBrowser = { canManage: true, assetBase: `${origin}/` };
  window.__TAURI__ = {
    core: { invoke: async command => {
      if (Object.hasOwn(responses, command)) return responses[command];
      if (/^(get_|list_|restore_|persist_)/.test(command)) return {};
      if (['system_resources', 'workflow_center', 'companion_integration'].includes(command)) return {};
      throw new Error('此操作需要正式工作台。');
    } },
    event: { listen: async () => () => {} },
    webviewWindow: { getCurrentWebviewWindow: () => ({ onDragDropEvent: async () => () => {} }) },
  };

})();
