// 独立绑定，便于用正式控件验证设置与路径选择。
export function bindUpscaleSettings(root, invoke) {
  const qs = selector => root.querySelector(selector);
  const status = qs('.upscale-settings-state');
  const engine = qs('.upscale-engine');
  const path = qs('.topaz-path');
  const model = qs('.topaz-model');
  const dlssScale = qs('.dlss-scale');
  const autoUpscale = qs('.upscale-auto');
  const parameterButton = qs('.topaz-parameters-open');
  const dialog = qs('.topaz-parameters-dialog');
  const form = qs('.topaz-parameters-form');
  const parameterState = qs('.topaz-parameters-state');
  const dialogModel = qs('.topaz-parameter-model');
  const buttons = [...root.querySelectorAll('.topaz-pick, .topaz-detect, .topaz-auto, .upscale-save, .topaz-parameters-open, .topaz-parameters-dialog button')];
  let parameterFields = [];
  let parameterDefaults = {};
  let parameters = {};
  let loaded = false;
  let busy = false;
  let ready = false;
  let detectedPath = null;
  let savedDlssScale;
  let dlssNeedsPreparation = false;
  function setAutoUpscale(enabled) {
    autoUpscale.setAttribute('aria-checked', String(enabled));
    autoUpscale.classList.toggle('off', !enabled);
  }
  const engineLabel = () => ({topaz:'Topaz',vosr2:'VOSR 2.0',moody_fps:'Moody 放大补帧',seedvr2:'SeedVR2',dlss:'NVIDIA DLSS 5'}[engine.value] || 'Real-ESRGAN');
  function showEngine() {
    parameterButton.hidden = engine.value !== 'topaz';
    const info = qs('.vosr2-install-info');
    if (info) info.hidden = engine.value !== 'vosr2';
    const dlss = qs('.dlss-install-info');
    if (dlss) dlss.hidden = engine.value !== 'dlss';
    const moody=qs('.moody-fps-settings');if(moody)moody.hidden=engine.value!=='moody_fps';
    for (const row of [qs('.topaz-path-row'), model.closest('.setting'), qs('.topaz-status-row')]) {
      if (row) row.hidden = ['vosr2','moody_fps','seedvr2','dlss'].includes(engine.value);
    }
  }
  function render(data, restoreSettings = false) {
    const settings = data.settings;
    parameterFields = data.parameter_fields || parameterFields;
    parameterDefaults = data.parameter_defaults || parameterDefaults;
    if (restoreSettings) parameters = {...parameterDefaults, ...settings.topaz_parameters};
    if (restoreSettings) { engine.value = settings.engine; path.value = settings.topaz_path; }
    if (restoreSettings) {
      setAutoUpscale(settings.auto_upscale === true);
      savedDlssScale = settings.dlss_scale;
      dlssScale.value = savedDlssScale ?? 2;
    }
    if(restoreSettings)for(const [key,value] of Object.entries(settings.moody_fps||{scale:1.75,multiplier:4,speed:1})) {const control=qs(`[data-moody-fps="${key}"]`);if(control)control.value=value;}
    const selected = restoreSettings ? settings.topaz_model : model.value || settings.topaz_model;
    model.replaceChildren();
    for (const item of data.models || []) model.add(new Option(`${item.name} · ${item.description}`, item.id));
    ready = Boolean(data.topaz.ready && model.options.length);
    detectedPath = path.value.trim();
    model.disabled = !ready;
    if (!model.options.length) model.add(new Option('没有可用的经典模型', ''));
    model.value = [...model.options].some(option => option.value === selected) ? selected : data.preferred_model;
    qs('.topaz-install-info').textContent = ready
      ? `${data.topaz.version || '本机 Topaz'} · ${data.topaz.install_dir} · ${data.models.length} 个模型；缺失权重由 Topaz 自动下载`
      : data.topaz.error || '没有可用的经典模型';
    qs('.topaz-starlight').textContent = data.starlight.message;
    const dlssStatus = qs('.dlss-runtime-state');
    if (dlssStatus) dlssStatus.textContent = data.dlss?.message || 'DLSS 由服务主机管理';
    dlssNeedsPreparation = Boolean(data.dlss?.can_prepare && !data.dlss.installed);
    status.textContent = ready ? 'Topaz 已就绪' : 'Topaz 未就绪';
    if (engine.value === 'vosr2') status.textContent = 'VOSR 2.0 · 使用时自动校验并补齐';
    if (engine.value === 'moody_fps') status.textContent = 'Moody 原工作流 · Lanczos 放大 → RIFE 4.9 补帧 → 音轨同步';
    if (engine.value === 'dlss') {
      if (data.dlss?.installed) status.textContent = 'DLSS 5 本地组件已安装';
      else status.textContent = data.dlss?.can_prepare ? '首次超分自动补齐' : 'DLSS 5 未就绪';
    }
    showEngine();
    loaded = true;
  }
  async function action(work) {
    if (busy) return;
    busy = true;
    buttons.forEach(button => { button.disabled = true; });
    engine.disabled = path.disabled = model.disabled = true;
    dlssScale.disabled = true;
    autoUpscale.disabled = true;
    form.querySelectorAll('input, select').forEach(control => { control.disabled = true; });
    status.textContent = '正在检测并处理…';
    try { await work(); }
    catch (error) {
      status.textContent = String(error);
      if (dialog.open) parameterState.textContent = String(error);
    }
    finally {
      busy = false;
      buttons.forEach(button => { button.disabled = false; });
      engine.disabled = path.disabled = false;
      dlssScale.disabled = false;
      autoUpscale.disabled = !loaded;
      model.disabled = !ready;
      form.querySelectorAll('input, select').forEach(control => { control.disabled = false; });
      dialogModel.disabled = !ready;
      syncAudio();
    }
  }
  const detect = async () => render(await invoke('get_upscale_settings', {path: path.value.trim()}));
  engine.addEventListener('change', showEngine);
  autoUpscale.addEventListener('click', () => {
    setAutoUpscale(autoUpscale.getAttribute('aria-checked') !== 'true');
    status.textContent = '自动超分设置已修改，保存后生效';
  });
  qs('.topaz-detect').addEventListener('click', () => action(detect));
  qs('.topaz-auto').addEventListener('click', () => action(async () => { path.value = ''; await detect(); }));
  qs('.topaz-pick').addEventListener('click', () => action(async () => {
    const selected = await invoke('pick_topaz_directory');
    if (selected !== null) { path.value = selected; await detect(); }
    else status.textContent = '已取消目录选择';
  }));
  async function save(nextParameters = parameters, nextModel = null) {
    if (engine.value === 'topaz' && (!ready || detectedPath !== path.value.trim())) await detect();
    if (engine.value === 'topaz' && !ready) throw new Error('请先选择并检测可用的 Topaz 安装路径');
    const scale = engine.value === 'dlss' ? dlssScale.valueAsNumber : savedDlssScale;
    const data = await invoke('save_upscale_settings', {settings: {
      engine: engine.value, topaz_path: path.value.trim(), topaz_model: nextModel || model.value || 'prob-4',
      auto_upscale: autoUpscale.getAttribute('aria-checked') === 'true',
      topaz_parameters: nextParameters,
      ...(scale === undefined ? {} : {dlss_scale: scale}),
      ...(engine.value==='moody_fps'?{moody_fps:Object.fromEntries([...root.querySelectorAll('[data-moody-fps]')].map(n=>[n.dataset.moodyFps,Number(n.value)]))}:{}),
    }});
    render(data, true);
    const suffix = engine.value === 'moody_fps' ? '' : ` ${engine.value === 'dlss' ? scale : 2}×`;
    status.textContent = `已保存 · ${engineLabel()}${suffix}`;
  }
  qs('.upscale-save').addEventListener('click', () => {
    if (engine.value === 'dlss' && !dlssScale.reportValidity()) return;
    action(() => save());
  });

  function syncAudio() {
    const mode = form.querySelector('[data-topaz-parameter="audio_mode"]');
    const bitrate = form.querySelector('[data-topaz-parameter="audio_bitrate_kbps"]');
    if (bitrate) bitrate.disabled = busy || mode.value !== 'aac';
    const slider = form.querySelector('[data-slider-for="audio_bitrate_kbps"]');
    if (slider) slider.disabled = bitrate.disabled;
  }
  function fillParameters(values) {
    const container = qs('.topaz-parameter-groups');
    container.replaceChildren();
    const groups = new Map();
    for (const field of parameterFields) {
      if (!groups.has(field.group)) {
        const group = document.createElement('fieldset');
        const legend = document.createElement('legend');
        legend.textContent = field.group;
        group.append(legend);
        container.append(group);
        groups.set(field.group, group);
      }
      const wrapper = document.createElement('div');
      wrapper.className = 'topaz-parameter-field';
      const label = document.createElement('label');
      label.textContent = field.label;
      label.htmlFor = `topaz-parameter-${field.key}`;
      const control = document.createElement(field.type === 'select' ? 'select' : 'input');
      control.id = label.htmlFor;
      control.dataset.topazParameter = field.key;
      if (field.type === 'select') {
        for (const option of field.options) control.add(new Option(option.label, option.value));
      } else {
        control.type = field.type;
      }
      if (field.type === 'checkbox') control.checked = values[field.key];
      else { control.value = values[field.key]; control.required = field.type !== 'select'; }
      const inputs = document.createElement('div');
      inputs.className = 'topaz-parameter-inputs';
      if (field.type === 'number') {
        for (const key of ['min', 'max', 'step']) control[key] = field[key];
        const slider = document.createElement('input');
        slider.type = 'range';
        slider.dataset.sliderFor = field.key;
        slider.setAttribute('aria-label', `${field.label}滑块`);
        for (const key of ['min', 'max', 'step']) slider[key] = field[key];
        slider.value = control.value;
        slider.addEventListener('input', () => { control.value = slider.value; });
        control.addEventListener('input', () => {
          if (control.value !== '' && control.validity.valid) slider.value = control.value;
        });
        inputs.append(slider);
      }
      if (field.key === 'device') {
        control.pattern = '(?:-2|-1|[0-9]+(?:\\.[0-9]+)*)';
        control.title = '请输入 -2、-1 或显卡编号，例如 0、0.1';
      }
      inputs.append(control);
      const description = document.createElement('small');
      description.id = `${control.id}-description`;
      description.textContent = field.description;
      control.setAttribute('aria-describedby', description.id);
      wrapper.append(label, inputs, description);
      groups.get(field.group).append(wrapper);
    }
    form.querySelector('[data-topaz-parameter="audio_mode"]')?.addEventListener('change', syncAudio);
    syncAudio();
  }
  parameterButton.addEventListener('click', () => {
    if (busy) return;
    parameterState.textContent = '';
    dialogModel.replaceChildren(...[...model.options].map(option => option.cloneNode(true)));
    dialogModel.value = model.value;
    dialogModel.disabled = !ready;
    fillParameters(parameters);
    dialog.showModal();
    dialog.scrollTop = 0;
  });
  root.querySelectorAll('[data-topaz-parameters-close]').forEach(button => {
    button.addEventListener('click', () => { if (!busy) dialog.close(); });
  });
  dialog.addEventListener('cancel', event => { if (busy) event.preventDefault(); });
  qs('.topaz-parameters-reset').addEventListener('click', () => {
    fillParameters(parameterDefaults);
    parameterState.textContent = '已恢复参数默认值，点击“保存默认参数”后生效。';
  });
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const draft = {};
    for (const field of parameterFields) {
      const control = form.querySelector(`[data-topaz-parameter="${field.key}"]`);
      draft[field.key] = field.type === 'checkbox' ? control.checked
        : field.type === 'number' ? Number(control.value) : control.value.trim();
    }
    parameterState.textContent = '正在保存默认参数…';
    action(async () => {
      await save(draft, dialogModel.value || model.value || 'prob-4');
      dialog.close();
      status.textContent = '已保存 · Topaz 默认超分参数';
    });
  });
  return {
    load: () => loaded && !dlssNeedsPreparation
      ? Promise.resolve()
      : action(async () => render(await invoke('get_upscale_settings', {path:null}), !loaded)),
  };
}
