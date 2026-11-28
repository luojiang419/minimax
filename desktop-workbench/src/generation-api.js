const endpoint = '/api/generation-providers';
const labels = {image:'图片', video:'视频', voice:'声音'};
const storageKeyFor = kind => 'minimax-generation-api-' + kind;
const modelsOf = profile => [{id:profile.model,parameters:profile.parameters}, ...(profile.models || [])];
const sourceValue = (profileId, modelId) => modelId ? JSON.stringify([profileId, modelId]) : profileId;

export function createApiCardModel(model) {
  const label = document.createElement('span');
  label.className = 'generation-api-card-model';
  label.textContent = model || '尚未选用模型';
  if (model) label.title = model;
  return label;
}

export function bindApiCard(card, select, edit) {
  let clickTimer;
  card.addEventListener('click', event => {
    if (event.target.closest('.api-card-actions')) return;
    clearTimeout(clickTimer);
    clickTimer = setTimeout(select, 250);
  });
  card.addEventListener('dblclick', event => {
    if (event.target.closest('.api-card-actions')) return;
    clearTimeout(clickTimer);
    edit?.();
  });
  card.addEventListener('keydown', event => {
    if (event.target !== card) return;
    if (['Enter',' '].includes(event.key)) { event.preventDefault(); select(); }
    if (event.key === 'F2') { event.preventDefault(); edit?.(); }
  });
}

const catalog = {
  image:[
    {id:'openai-image',name:'OpenAI 图像',base_url:'https://api.openai.com/v1',model:'gpt-image-1'},
    {id:'shiying',name:'SHIYING AI · OpenAI 兼容',base_url:'https://api.tiantoken.com/v1',model:'gpt-image-2',
      submit_path:'images/generations', parameters:[
        {key:'size',label:'画面尺寸',type:'select',options:['auto','1024x1024','1536x1024','1024x1536'],default:'auto'},
        {key:'quality',label:'画质',type:'select',options:['auto','low','medium','high'],default:'auto'},
      ]},
    ...[['grsai-cn','Grsai 国内节点','https://grsai.dakka.com.cn'],['grsai-global','Grsai 全球节点','https://grsaiapi.com']].map(
      ([id,name,base_url]) => ({id,name,base_url,model:'nano-banana-2',protocol:'json',submit_path:'v1/api/generate',
        status_path:'v1/api/result?id={id}', result_path:'results', reference_key:'images', extra:{replyType:'json'},
        parameters:[
          {key:'aspectRatio',label:'画幅',type:'select',options:['1:1','16:9','9:16','4:3','3:4','3:2','2:3'],default:'1:1'},
          {key:'imageSize',label:'分辨率',type:'select',options:['1K','2K','4K'],default:'2K'},
        ]})),
  ],
  video:[
    {id:'compshare-h3',name:'优云智算 MiniMax H3',base_url:'https://cp.compshare.cn',model:'MiniMax-H3',protocol:'compshare',
      extra:{use_context_ir:false,mute_audio:false,aigc_watermark:false}},
    {id:'openai-video',name:'OpenAI 兼容视频',base_url:'https://api.openai.com/v1',model:''},
  ],
  voice:[
    {id:'openai-voice',name:'OpenAI Speech',base_url:'https://api.openai.com/v1',model:'gpt-4o-mini-tts'},
    {id:'voxcpm',name:'本机 VoxCPM Studio',base_url:'http://127.0.0.1:8818/v1',model:'VoxCPM2',
      protocol:'json',submit_path:'audio/speech',parameters:[]},
  ],
};

const selectField = (key, label, options, value) => ({key, label, type:'select', options, default:value});
function preset(kind, protocol) {
  if (protocol === 'json') return [];
  if (kind === 'voice') return [selectField('voice', '声音', ['alloy', 'ash', 'coral', 'echo', 'nova', 'onyx', 'sage', 'shimmer'], 'alloy')];
  if (protocol === 'compshare') return [
    selectField('resolution', '分辨率', ['480P', '768P', '1080P', '2K', '4K'], '768P'),
    selectField('ratio', '画幅', ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9'], '16:9'),
    {key:'duration', label:'时长（秒）', type:'integer', min:4, max:30, default:6},
    {key:'mute_audio', label:'静音', type:'boolean', default:false},
  ];
  if (kind === 'video') return [
    selectField('size', '画面尺寸', ['1280x720', '720x1280'], '1280x720'),
    selectField('seconds', '时长（秒）', ['4', '8', '12'], '4'),
  ];
  return [
    selectField('size', '画面尺寸', ['auto', '1024x1024', '1536x1024', '1024x1536'], 'auto'),
    selectField('quality', '画质', ['auto', 'low', 'medium', 'high'], 'auto'),
    {key:'n', label:'图片数量', type:'integer', min:1, max:10, default:1},
  ];
}

export const generationPath = kind => endpoint + '/' + kind + '/jobs';
export const generationRequest = (method, payload) => ({
  method, headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload),
});

export function bindGenerationPicker({kind, picker, fields, localFields, onChange, enabled = () => true}) {
  const storageKey = storageKeyFor(kind);
  const fieldValues = new Map();
  let profiles = [];
  let current = null;
  function render() {
    picker.parentElement.hidden = !profiles.length || !enabled();
    const selected = localStorage.getItem(storageKey) || '';
    const sources = profiles.flatMap(profile => modelsOf(profile).map((model, index, all) => ({
      ...profile, model:model.id, parameters:model.parameters,
      value:sourceValue(profile.id, index ? model.id : ''),
      label:all.length > 1 ? profile.name + ' · ' + model.id : profile.name,
    })));
    picker.replaceChildren(new Option('本地工作流', ''), ...sources.map(source => new Option(source.label, source.value)));
    picker.value = sources.some(source => source.value === selected) ? selected : '';
    current = enabled() ? sources.find(source => source.value === picker.value) || null : null;
    localFields.forEach(element => element.classList.toggle('generation-api-inactive', Boolean(current)));
    fields.hidden = !current;
    fields.replaceChildren();
    if (current) {
      const values = fieldValues.get(current.value) || {};
      for (const parameter of current.parameters) fields.append(createParameter(parameter, values[parameter.key], fields.classList.contains('canvas-parameter-grid')));
    }
    onChange?.(current);
  }
  picker.addEventListener('change', () => {
    localStorage.setItem(storageKey, picker.value);
    render();
  });
  fields.addEventListener('change', () => {
    if (current) fieldValues.set(current.value, Object.fromEntries(current.parameters.map(parameter => [
      parameter.key, parameter.type === 'boolean'
        ? String(fields.querySelector('[name="' + parameter.key + '"]').checked)
        : fields.querySelector('[name="' + parameter.key + '"]').value,
    ])));
  });
  return {
    setProfiles(rows) {
      profiles = rows.filter(profile => profile.kind === kind && profile.enabled !== false);
      render();
    },
    render,
    selected:() => current,
    select(profileId, model) {
      const profile = profiles.find(row => row.id === profileId);
      if (!profile) return;
      const alternative = profile.models?.some(item => item.id === model);
      picker.value = sourceValue(profileId, alternative ? model : '');
      picker.dispatchEvent(new Event('change'));
    },
    payload(prompt, references = []) {
      const parameters = {};
      for (const parameter of current.parameters) {
        const control = fields.querySelector('[name="' + parameter.key + '"]');
        if (!control.reportValidity()) throw new Error('请检查' + parameter.label);
        if (parameter.type === 'boolean') parameters[parameter.key] = control.checked;
        else if (control.value !== '') {
          if (parameter.type === 'select') parameters[parameter.key] = parameter.options[Number(control.value)];
          else if (parameter.type === 'number' || parameter.type === 'integer') parameters[parameter.key] = Number(control.value);
          else parameters[parameter.key] = control.value;
        }
      }
      return {profile_id:current.id, model:current.model, parameters, prompt:prompt.trim(), references};
    },
  };
}

function createParameter(parameter, saved, video) {
  const label = document.createElement('label');
  if (video) label.className = 'canvas-parameter';
  const caption = document.createElement('span');
  caption.textContent = parameter.label;
  const input = document.createElement(parameter.type === 'select' ? 'select' : 'input');
  input.name = parameter.key;
  input.required = parameter.required;
  if (parameter.type === 'select') {
    if (parameter.default == null) input.append(new Option('使用服务默认值', ''));
    parameter.options.forEach((value, index) => input.append(new Option(String(value), String(index))));
    const initial = parameter.options.findIndex(value => Object.is(value, parameter.default));
    input.value = saved ?? (initial < 0 ? '' : String(initial));
  } else if (parameter.type === 'boolean') {
    input.type = 'checkbox';
    input.checked = saved == null ? parameter.default === true : saved === 'true';
  } else {
    input.type = parameter.type === 'text' ? 'text' : 'number';
    if (input.type === 'number') {
      input.step = parameter.type === 'integer' ? '1' : 'any';
      if (parameter.min != null) input.min = parameter.min;
      if (parameter.max != null) input.max = parameter.max;
    }
    input.value = saved ?? parameter.default ?? '';
  }
  label.append(caption, input);
  return label;
}

export function bindGenerationSettings(root, request, onProfiles) {
  const section = root.querySelector('.generation-api-settings');
  const dialog = root.querySelector('.generation-api-dialog:not(.generation-api-recommend-dialog)');
  const form = dialog.querySelector('form');
  const fields = form.elements;
  const status = section.querySelector('[role="status"]');
  const feedback = form.querySelector('[role="status"]');
  let active = null;
  let configuredModels = new Map();
  let discoveredModels = [];
  let defaultModel = '';
  let adapter = null;
  let saving = false;
  const modelSelection = form.querySelector('.generation-api-model-selection');
  const modelSearch = form.querySelector('.generation-api-model-search');
  const fetchButton = form.querySelector('.generation-api-fetch-models');
  const saveButton = form.querySelector('[type="submit"]');
  const categories = [...root.querySelectorAll('[data-api-category]')];
  const panels = [...root.querySelectorAll('[data-api-panel]')];
  const search = root.querySelector('.generation-api-search');
  const count = root.querySelector('.generation-api-count');
  const assistantCards = root.querySelector('[data-api-panel="assistant"] .provider-picker');
  const recommendation = root.querySelector('.generation-api-recommend-dialog');
  const choosePreset = recommendation.querySelector('.generation-api-recommend-list');
  const selectTitle = recommendation.querySelector('h2');
  const directory = root.querySelector('.generation-api-catalog-body');
  const addAll = root.querySelector('.generation-api-add-all');
  let category = 'image';
  let rows = [];
  let preview = null;

  function filterCards() {
    const query = search.value.trim().toLocaleLowerCase();
    for (const card of panels.flatMap(panel => [...panel.querySelectorAll('[data-api-card]')])) {
      card.hidden = Boolean(query) && !card.dataset.apiCard.includes(query);
    }
    count.textContent = String(rows.length + assistantCards.querySelectorAll('[data-api-card]').length);
  }

  function selectCategory(kind) {
    category = kind;
    directory.classList.toggle('show-all-apis', category === 'all');
    addAll.hidden = category !== 'all';
    for (const tab of categories) tab.setAttribute('aria-selected', String(tab.dataset.apiCategory === category));
    for (const panel of panels) panel.hidden = category !== 'all' && panel.dataset.apiPanel !== category;
    filterCards();
  }

  for (const tab of categories) tab.onclick = () => selectCategory(tab.dataset.apiCategory);
  search.oninput = filterCards;
  new MutationObserver(filterCards).observe(assistantCards, {childList:true});
  selectCategory(category);

  root.querySelector('.generation-api-recommend').onclick = () => {
    selectTitle.textContent = '推荐 API';
    recommendation.setAttribute('aria-label', selectTitle.textContent);
    choosePreset.replaceChildren();
    if (category === 'assistant' || category === 'all') {
      choosePreset.append(action('AI 助手供应商', () => {
        recommendation.close();
        selectCategory('assistant');
        root.querySelector('.add-provider').click();
      }));
    }
    for (const kind of Object.keys(labels).filter(kind => category === 'all' || category === kind)) {
      for (const provider of catalog[kind]) choosePreset.append(action(provider.name, () => {
        recommendation.close();
        selectCategory(kind === 'voice' ? 'all' : kind);
        open(kind);
        fields.preset.value = provider.id;
        fields.preset.dispatchEvent(new Event('change'));
      }));
    }
    recommendation.showModal();
  };
  addAll.onclick = () => {
    selectTitle.textContent = '选择配置用途';
    recommendation.setAttribute('aria-label', selectTitle.textContent);
    choosePreset.replaceChildren();
    for (const [kind, label] of Object.entries({image:'图片生成',video:'视频生成',assistant:'AI 助手',voice:'声音服务'})) {
      choosePreset.append(action(label, () => {
        recommendation.close();
        if (kind === 'assistant') {
          selectCategory('assistant');
          root.querySelector('.add-provider').click();
        } else {
          open(kind);
        }
      }));
    }
    recommendation.showModal();
  };
  recommendation.querySelector('.generation-api-close-recommend').onclick = () => recommendation.close();

  function refreshCards() {
    for (const kind of Object.keys(labels)) {
      const group = section.querySelector('[data-api-profiles="' + kind + '"]');
      group.replaceChildren();
      for (const profile of rows.filter(item => item.kind === kind)) {
        const models = modelsOf(profile).map(model => model.id);
        const selection = localStorage.getItem(storageKeyFor(kind)) || '';
        const selectedModel = models.find(id => selection === sourceValue(profile.id, id));
        const selected = selection === profile.id || Boolean(selectedModel);
        const enabled = profile.enabled !== false;
        const card = document.createElement('article');
        card.className = 'provider-choice-card generation-api-profile-card' + (selected ? ' active' : '');
        card.dataset.apiCard = [profile.name, profile.base_url, ...models].join(' ').toLocaleLowerCase();
        card.tabIndex = 0;
        card.setAttribute('role', 'button');
        card.setAttribute('aria-label', profile.name + '，设为默认 API');
        card.setAttribute('aria-pressed', String(selected));
        const name = document.createElement('strong');
        name.className = 'provider-choice-name';
        name.textContent = profile.name;
        const statusLine = document.createElement('span');
        statusLine.className = 'provider-choice-status';
        statusLine.textContent = !enabled ? '已停用' : selected ? '当前默认' : '已配置';
        const address = document.createElement('span');
        address.className = 'generation-api-card-address';
        address.textContent = profile.base_url;
        const model = createApiCardModel(selectedModel || profile.model);
        const actions = document.createElement('div');
        actions.className = 'api-card-actions';
        const edit = () => open(kind, profile);
        const editButton = action('✎', edit);
        editButton.setAttribute('aria-label', '编辑 ' + profile.name);
        editButton.title = '编辑配置';
        actions.append(editButton);
        if (kind === 'voice') {
          const test = action('试听', () => void listen(profile, test));
          test.disabled = !enabled;
          actions.append(test);
        }
        bindApiCard(card, () => {
          if (!enabled || selected) return;
          localStorage.setItem(storageKeyFor(kind), profile.id);
          update(rows);
        }, edit);
        card.append(name, statusLine, address, model, actions);
        group.append(card);
      }
    }
    filterCards();
  }

  function update(items) {
    rows = items;
    refreshCards();
    onProfiles(rows);
  }

  function action(label, click) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'secondary';
    button.textContent = label;
    button.onclick = click;
    return button;
  }

  async function listen(profile, button) {
    button.disabled = true;
    try {
      const {audio} = await request(endpoint + '/voice/' + profile.id + '/preview', generationRequest('POST', {}));
      preview ||= section.querySelector('.generation-voice-preview');
      preview.src = audio;
      preview.hidden = false;
      status.textContent = '';
    } catch (error) { status.textContent = error.message; }
    finally { button.disabled = false; }
  }

  function renderModels() {
    const models = new Set([...configuredModels.keys(), ...discoveredModels.map(model => model.id)]);
    const query = modelSearch.value.trim().toLowerCase();
    modelSearch.hidden = models.size < 6;
    saveButton.disabled = saving || configuredModels.size === 0;
    modelSelection.replaceChildren();
    for (const id of models) {
      if (query && !modelSearch.hidden && !id.toLowerCase().includes(query)) continue;
      const row = document.createElement('div');
      row.className = 'generation-api-model-row';
      const label = document.createElement('label');
      const choice = document.createElement('input');
      choice.type = 'checkbox';
      choice.checked = configuredModels.has(id);
      choice.onchange = () => {
        if (choice.checked) {
          configuredModels.set(id, discoveredModels.find(model => model.id === id)?.parameters ?? null);
          defaultModel ||= id;
        } else {
          configuredModels.delete(id);
          if (defaultModel === id) defaultModel = configuredModels.keys().next().value || '';
        }
        const index = [...modelSelection.children].indexOf(row);
        renderModels();
        modelSelection.children[index]?.querySelector('input')?.focus();
      };
      label.append(choice, document.createTextNode(id));
      row.append(label);
      if (id === defaultModel) {
        row.append(Object.assign(document.createElement('small'), {textContent:'默认'}));
      } else if (choice.checked) {
        row.append(action('设为默认', () => {defaultModel = id; renderModels();}));
      }
      modelSelection.append(row);
    }
  }

  function resetModels(profile) {
    defaultModel = profile.model || '';
    configuredModels = defaultModel
      ? new Map(modelsOf(profile).map(model => [model.id, model.parameters ?? null])) : new Map();
    discoveredModels = [];
    modelSearch.value = '';
    renderModels();
  }

  function serviceAddress() {
    const raw = fields.base_url.value.trim();
    if (!raw) throw new Error('请输入 API 地址');
    const local = /^(?:localhost(?=[:/]|$)|127\.|\[::1\](?=[:/]|$))/i.test(raw);
    let url;
    try { url = new URL(/^https?:\/\//i.test(raw) ? raw : (local ? 'http://' : 'https://') + raw); }
    catch { throw new Error('请输入有效的 API 地址'); }
    if (url.username || url.password || url.search || url.hash) throw new Error('API 地址不应包含凭据或查询参数');
    fields.base_url.value = url.href.replace(/\/+$/, '');
    return fields.base_url.value;
  }

  const discoveryRequest = baseUrl => ({
    id:active.id, kind:active.kind, base_url:baseUrl,
    ...(fields.api_key.value ? {api_key:fields.api_key.value} : {}),
  });

  modelSearch.addEventListener('input',renderModels);
  const manualAdd = form.querySelector('.generation-api-add-model');
  manualAdd.onclick = () => {
    const id = fields.manual_model.value.trim();
    if (!id) return;
    if (!configuredModels.has(id)) configuredModels.set(id, discoveredModels.find(model => model.id === id)?.parameters ?? null);
    defaultModel ||= id;
    fields.manual_model.value = '';
    renderModels();
  };

  fields.manual_model.addEventListener('keydown', event => {
    if (event.key === 'Enter') {event.preventDefault(); manualAdd.click();}
  });

  fetchButton.onclick = async () => {
    const profile = active;
    const service = adapter;
    fetchButton.disabled = true;
    feedback.textContent = '正在获取模型…';
    try {
      const baseUrl = serviceAddress();
      const {models} = await request(endpoint + '/models', generationRequest('POST', discoveryRequest(baseUrl)));
      if (!dialog.open || active !== profile || service !== adapter || fields.base_url.value !== baseUrl) return;
      discoveredModels = models;
      for (const model of models) {
        if (model.parameters != null && configuredModels.has(model.id)) configuredModels.set(model.id, model.parameters);
      }
      modelSearch.value = '';
      renderModels();
      feedback.textContent = models.length ? '勾选要使用的模型' : '此地址未列出该类型的模型，可以手动添加模型 ID。';
    } catch (error) {
      if (active === profile && service === adapter) feedback.textContent = error.message;
    } finally {
      fetchButton.disabled = false;
    }
  };

  function open(kind, profile) {
    active = profile || {kind, id:crypto.randomUUID()};
    form.reset();
    feedback.textContent = '';
    form.querySelector('h2').textContent = (profile ? '编辑' : '添加') + labels[kind] + ' API';
    form.querySelector('.generation-api-delete').hidden = !profile;
    form.querySelector('.generation-api-enable').hidden = !profile;
    form.querySelector('.generation-api-manual').open = false;
    fields.preset.replaceChildren(new Option('自定义（OpenAI 兼容）',''), ...catalog[kind].map(item => new Option(item.name,item.id)));
    fields.preset.value = profile?.preset || '';
    fields.enabled.checked = profile?.enabled !== false;
    adapter = profile || {};
    fields.name.value = profile?.name || '';
    fields.base_url.value = profile?.base_url || '';
    fields.api_key.placeholder = profile?.has_key ? '留空保留现有 API Key' : '服务需要时填写';
    resetModels(profile || {});
    dialog.showModal();
  }

  fields.preset.onchange = () => {
    adapter = catalog[active.kind].find(item => item.id === fields.preset.value) || {};
    fields.name.value = adapter.name || '';
    fields.base_url.value = adapter.base_url || '';
    fields.api_key.value = '';
    fields.api_key.placeholder = '服务需要时填写';
    resetModels(adapter);
  };

  async function resolveParameters(id, saved, connection) {
    if (saved != null) return saved;
    if (adapter.model === id && adapter.id && catalog[active.kind].some(item => item.id === adapter.id)) {
      return adapter.parameters ?? preset(active.kind, adapter.protocol || 'openai');
    }
    try {
      const {parameters, has_schema} = await request(endpoint + '/capabilities',
        generationRequest('POST', {...connection, model:id}));
      if (has_schema ?? Boolean(parameters.length)) return parameters;
    } catch {
      // 接口只提供模型名时，直接使用上游生成默认值。
    }
    return [];
  }

  async function refresh({showError = false} = {}) {
    try {
      const profiles = await request(endpoint);
      if (!Array.isArray(profiles)) return;
      update(profiles);
      status.textContent = '';
    } catch (error) {
      if (showError) status.textContent = '暂时无法读取生成 API，请确认本地 Web 服务已启动。';
    }
  }

  section.querySelectorAll('[data-add-generation-api]').forEach(button => {
    button.onclick = () => open(button.dataset.addGenerationApi);
  });
  form.querySelector('.generation-api-close').onclick = () => dialog.close();
  form.querySelector('.generation-api-delete').onclick = async () => {
    try {
      update(await request(endpoint + '/' + active.id, {method:'DELETE'}));
      dialog.close();
    } catch (error) { feedback.textContent = error.message; }
  };
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (saving || !configuredModels.size) return;
    saving = true;
    saveButton.disabled = true;
    fetchButton.disabled = true;
    const profile = active;
    const service = adapter;
    try {
      const baseUrl = serviceAddress();
      const connection = discoveryRequest(baseUrl);
      const primary = defaultModel;
      const name = fields.name.value.trim() || new URL(baseUrl).host;
      const enabled = fields.enabled.checked;
      const providerPreset = fields.preset.value;
      const entries = [...configuredModels];
      feedback.textContent = '正在保存配置…';
      const models = await Promise.all(entries.map(async ([id, parameters]) => ({
        id, parameters:await resolveParameters(id, parameters, connection),
      })));
      if (!dialog.open || active !== profile || adapter !== service) return;
      const row = {
        ...connection, name, enabled, preset:providerPreset, protocol:service.protocol || 'openai',
        model:primary, parameters:models.find(model => model.id === primary).parameters,
        models:models.filter(model => model.id !== primary),
      };
      for (const key of ['submit_path','status_path','task_id_path','status_field','result_path','content_path','reference_key','extra']) {
        if (service[key] != null) row[key] = service[key];
      }
      const updated = await request(endpoint, generationRequest('PUT', row));
      const storageKey = storageKeyFor(profile.kind);
      if (!profile.model && !localStorage.getItem(storageKey)) localStorage.setItem(storageKey, row.id);
      if (!row.enabled && localStorage.getItem(storageKey) === row.id) localStorage.removeItem(storageKey);
      update(updated);
      if (active === profile) dialog.close();
    } catch (error) {
      if (active === profile) feedback.textContent = error.message;
    } finally {
      saving = false;
      fetchButton.disabled = false;
      saveButton.disabled = configuredModels.size === 0;
    }
  });
  return {refresh, refreshCards, selectCategory};
}

export async function readGenerationProfiles(request) {
  return request(endpoint);
}

export const acceptsGenerationReferences = profile => Boolean(profile.reference_key || profile.kind === 'video' && ['openai','compshare'].includes(profile.protocol));

export async function generationDataUrl(input) {
  const blob = input instanceof Blob ? input : await fetch(input).then(response => {
    if (!response.ok) throw new Error('参考图读取失败');
    return response.blob();
  });
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('参考图读取失败'));
    reader.onload = () => resolve(reader.result);
    reader.readAsDataURL(blob);
  });
}
