const endpoint = '/api/generation-providers';
const labels = {image:'图片', video:'视频', voice:'声音'};
const storageKeyFor = kind => 'minimax-generation-api-' + kind;
const modelsOf = profile => [{id:profile.model,parameters:profile.parameters}, ...(profile.models || [])];
const sourceValue = (profileId, modelId) => modelId ? JSON.stringify([profileId, modelId]) : profileId;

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
const types = {select:'选项', integer:'整数', number:'数值', boolean:'开关', text:'文本'};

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
  const editor = form.querySelector('.generation-api-parameter-editor');
  const status = section.querySelector('[role="status"]');
  const feedback = form.querySelector('[role="status"]');
  let active = null;
  let configuredModels = new Map();
  let discoveredModels = [];
  let editingModel = '';
  const modelSelection = form.querySelector('.generation-api-model-selection');
  const parameterRows = form.querySelector('.generation-api-parameter-rows');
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

  function update(items) {
    rows = items;
    for (const kind of Object.keys(labels)) {
      const group = section.querySelector('[data-api-profiles="' + kind + '"]');
      group.replaceChildren();
      for (const profile of rows.filter(item => item.kind === kind)) {
        const models = modelsOf(profile).map(model => model.id);
        const selection = localStorage.getItem(storageKeyFor(kind)) || '';
        const selected = selection === profile.id || models.some(id => selection === sourceValue(profile.id, id));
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
        const modelList = document.createElement('div');
        modelList.className = 'generation-api-card-models';
        for (const id of models) {
          const chip = document.createElement('span');
          chip.textContent = id;
          modelList.append(chip);
        }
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
        card.append(name, statusLine, address, modelList, actions);
        group.append(card);
      }
    }
    onProfiles(rows);
    filterCards();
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

  function readParameterRows() {
    return [...parameterRows.children].map(row => {
      const field = name => row.querySelector('[data-param="' + name + '"]');
      const kind = field('type').value;
      const raw = field('default').value;
      const parameter = {key:field('key').value.trim(), label:field('label').value.trim(), type:kind,
        required:field('required').checked};
      if (kind === 'select') {
        parameter.options = JSON.parse(field('options').value || '[]');
        if (raw !== '') parameter.default = parameter.options.find(value => String(value) === raw) ?? raw;
      } else if (kind === 'integer' || kind === 'number') {
        for (const name of ['min','max','default']) if (field(name).value !== '') parameter[name] = Number(field(name).value);
      } else if (kind === 'boolean' && raw !== '') {
        if (!['true','false'].includes(raw)) throw new Error('开关默认值请输入 true 或 false');
        parameter.default = raw === 'true';
      } else if (raw !== '') parameter.default = raw;
      return parameter;
    });
  }

  function renderParamRows(parameters) {
    parameterRows.replaceChildren();
    for (const parameter of parameters) {
      const row = document.createElement('div');
      row.className = 'generation-api-parameter-row';
      function input(name, caption, control) {
        const label = document.createElement('label');
        label.className = 'provider-field';
        const text = document.createElement('span');
        text.textContent = caption;
        control.dataset.param = name;
        label.append(text, control);
        row.append(label);
        return control;
      }
      function text(name, caption, value = '', type = 'text') {
        const control = document.createElement('input');
        control.type = type;
        if (type === 'number') control.step = 'any';
        control.value = value ?? '';
        return input(name, caption, control);
      }
      text('key','API 字段',parameter.key);
      text('label','显示名称',parameter.label);
      const type = document.createElement('select');
      for (const [value, name] of Object.entries(types)) type.append(new Option(name,value));
      type.value = parameter.type;
      input('type','控件类型',type);
      text('default','默认值',parameter.default);
      text('options','选项 JSON',JSON.stringify(parameter.options || []));
      text('min','最小值',parameter.min,'number');
      text('max','最大值',parameter.max,'number');
      const required = document.createElement('input');
      required.type = 'checkbox';
      required.checked = Boolean(parameter.required);
      input('required','必填',required);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'secondary';
      remove.textContent = '移除参数';
      remove.onclick = () => {row.remove(); syncRows();};
      row.append(remove);
      parameterRows.append(row);
      const updateType = () => {
        const numeric = ['integer','number'].includes(type.value);
        row.querySelector('[data-param="options"]').parentElement.hidden = type.value !== 'select';
        for (const name of ['min','max']) row.querySelector('[data-param="' + name + '"]').parentElement.hidden = !numeric;
      };
      updateType();
      type.addEventListener('change', updateType);
    }
  }

  let parametersFromJson = false;
  function setEditor(parameters) {
    parametersFromJson = false;
    editor.value = JSON.stringify(parameters, null, 2);
    renderParamRows(parameters);
  }

  function syncRows() {
    parametersFromJson = false;
    try {
      editor.value = JSON.stringify(readParameterRows(), null, 2);
      feedback.textContent = '';
    } catch (error) { feedback.textContent = error.message; }
  }

  parameterRows.addEventListener('change',syncRows);
  editor.addEventListener('input', () => { parametersFromJson = true; });
  editor.addEventListener('change', () => {
    try {
      const parameters = JSON.parse(editor.value || '[]');
      if (!Array.isArray(parameters)) throw new Error('生成参数须为数组');
      renderParamRows(parameters);
    } catch (error) { feedback.textContent = error.message; }
  });
  form.querySelector('.generation-api-add-parameter').onclick = () => {
    try {setEditor([...readParameterRows(), {key:'',label:'',type:'text'}]);}
    catch (error) { feedback.textContent = error.message; }
  };
  const readEditor = () => parametersFromJson ? JSON.parse(editor.value || '[]') : readParameterRows();

  function saveModelEditor() {
    if (editingModel) configuredModels.set(editingModel, readEditor());
  }

  function resetModels(profile, parameters) {
    configuredModels = new Map((profile.models || []).map(model => [model.id, model.parameters]));
    editingModel = fields.model.value.trim();
    if (editingModel) configuredModels.set(editingModel, parameters);
    discoveredModels = [];
    setEditor(parameters);
    renderModels();
  }

  function renderModels() {
    const all = new Map([...configuredModels].map(([id,parameters]) => [id,{id,parameters}]));
    for (const row of discoveredModels) if (!all.has(row.id)) all.set(row.id,row);
    modelSelection.replaceChildren();
    const defaultModel = fields.model.value.trim();
    for (const {id,parameters} of all.values()) {
      const label = document.createElement('label');
      const choice = document.createElement('input');
      choice.type = 'checkbox';
      choice.checked = configuredModels.has(id);
      choice.disabled = id === defaultModel;
      choice.onchange = () => {
        try {
          saveModelEditor();
          if (choice.checked) {
            configuredModels.set(id, parameters);
            if (!defaultModel) {
              fields.model.value = id;
              editingModel = id;
              setEditor(parameters);
            }
          }
          else configuredModels.delete(id);
          if (editingModel === id && !choice.checked) {
            editingModel = defaultModel;
            setEditor(configuredModels.get(defaultModel) || []);
          }
          renderModels();
        } catch (error) { feedback.textContent = error.message; }
      };
      label.append(choice, document.createTextNode(id));
      modelSelection.append(label);
    }
    fields.edit_model.replaceChildren(...[...configuredModels.keys()].map(id => new Option(id,id)));
    fields.edit_model.value = editingModel;
    fields.edit_model.disabled = !configuredModels.size;
  }

  fields.model.addEventListener('change', () => {
    try {
      const id = fields.model.value.trim();
      if (!id || id === editingModel) return;
      const parameters = configuredModels.get(id) || (editingModel ? [] : readEditor());
      saveModelEditor();
      configuredModels.set(id, parameters);
      editingModel = id;
      setEditor(parameters);
      renderModels();
    } catch (error) { feedback.textContent = error.message; }
  });
  fields.edit_model.onchange = () => {
    try {
      saveModelEditor();
      editingModel = fields.edit_model.value;
      setEditor(configuredModels.get(editingModel));
    } catch (error) {
      fields.edit_model.value = editingModel;
      feedback.textContent = error.message;
    }
  };
  form.querySelector('.generation-api-add-model').onclick = () => {
    const id = fields.manual_model.value.trim();
    if (!id) return;
    try {
      saveModelEditor();
      if (!fields.model.value.trim()) fields.model.value = id;
      if (!configuredModels.has(id)) configuredModels.set(id, editingModel ? [] : readEditor());
      editingModel = id;
      setEditor(configuredModels.get(id));
      fields.manual_model.value = '';
      renderModels();
    } catch (error) { feedback.textContent = error.message; }
  };
  form.querySelector('.generation-api-fetch-models').onclick = async event => {
    if (!fields.base_url.reportValidity()) return;
    const button = event.currentTarget;
    const profile = active;
    button.disabled = true;
    feedback.textContent = '正在拉取模型…';
    try {
      const payload = {id:profile.id, kind:profile.kind, base_url:fields.base_url.value.trim()};
      if (fields.api_key.value) payload.api_key = fields.api_key.value;
      const {models} = await request(endpoint + '/models', generationRequest('POST', payload));
      if (!dialog.open || active !== profile) return;
      discoveredModels = models;
      renderModels();
      feedback.textContent = models.length ? '勾选要使用的模型' : '未返回该分类的模型，可手动添加模型 ID';
    } catch (error) { if (active === profile) feedback.textContent = error.message; }
    finally { button.disabled = false; }
  };

  form.querySelector('.generation-api-import').onclick = async event => {
    if (!fields.base_url.reportValidity() || (!editingModel && !fields.model.reportValidity())) return;
    const button = event.currentTarget;
    const profile = active;
    button.disabled = true;
    feedback.textContent = '正在读取模型参数…';
    try {
      const payload = {id:active.id, base_url:fields.base_url.value.trim(), model:editingModel || fields.model.value.trim()};
      if (fields.api_key.value) payload.api_key = fields.api_key.value;
      const {parameters} = await request(endpoint + '/capabilities', generationRequest('POST', payload));
      if (active !== profile || !dialog.open) return;
      if (parameters.length) setEditor(parameters);
      feedback.textContent = parameters.length ? '已读取模型参数' : '接口未公布参数清单，可编辑预设或手动添加。';
    } catch (error) { if (active === profile) feedback.textContent = error.message; }
    finally { button.disabled = false; }
  };

  function applyProtocol() {
    form.querySelector('.generation-api-contract').hidden = fields.protocol.value !== 'json';
    if (!fields.submit_path.value) fields.submit_path.placeholder = active.kind === 'image' ? 'images/generations' : 'videos';
  }

  function open(kind, profile) {
    active = profile || {kind, id:crypto.randomUUID()};
    form.reset();
    feedback.textContent = '';
    form.querySelector('h2').textContent = (profile ? '编辑' : '添加') + labels[kind] + ' API';
    form.querySelector('.generation-api-delete').hidden = !profile;
    fields.preset.replaceChildren(new Option('自定义 API',''), ...catalog[kind].map(item => new Option(item.name,item.id)));
    fields.preset.value = profile?.preset || '';
    fields.protocol.querySelector('[value="compshare"]').disabled = kind !== 'video';
    fields.enabled.checked = profile?.enabled !== false;
    fields.use_default.checked = !profile || localStorage.getItem(storageKeyFor(kind)) === profile.id;
    setConnectionFields(profile || {});
    fields.api_key.placeholder = profile?.has_key ? '留空保留现有 API Key' : '由生成服务提供';
    resetModels(profile || {}, profile?.parameters || preset(kind, fields.protocol.value));
    applyProtocol();
    dialog.showModal();
  }

  function setConnectionFields(profile) {
    for (const name of ['name','base_url','model','protocol','submit_path','status_path','task_id_path','status_field','result_path','content_path','reference_key']) {
      fields[name].value = profile[name] ?? fields[name].defaultValue ?? '';
    }
    if (!fields.protocol.value) fields.protocol.value = 'openai';
    fields.extra.value = profile.extra && Object.keys(profile.extra).length ? JSON.stringify(profile.extra, null, 2) : '';
  }

  fields.preset.onchange = () => {
    const profile = catalog[active.kind].find(item => item.id === fields.preset.value) || {};
    setConnectionFields(profile);
    fields.api_key.value = '';
    resetModels(profile, profile.parameters || preset(active.kind, fields.protocol.value));
    applyProtocol();
  };

  async function refresh({showError = false} = {}) {
    try {
      update(await request(endpoint));
      status.textContent = '';
    } catch (error) {
      if (showError) status.textContent = '暂时无法读取生成 API，请确认本地 Web 服务已启动。';
    }
  }

  section.querySelectorAll('[data-add-generation-api]').forEach(button => {
    button.onclick = () => open(button.dataset.addGenerationApi);
  });
  fields.protocol.onchange = () => {
    setEditor(preset(active.kind, fields.protocol.value));
    applyProtocol();
  };
  form.querySelector('.generation-api-reset').onclick = () => setEditor(preset(active.kind, fields.protocol.value));
  form.querySelector('.generation-api-close').onclick = () => dialog.close();
  form.querySelector('.generation-api-delete').onclick = async () => {
    try {
      update(await request(endpoint + '/' + active.id, {method:'DELETE'}));
      dialog.close();
    } catch (error) { feedback.textContent = error.message; }
  };
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const save = form.querySelector('[type="submit"]');
    save.disabled = true;
    try {
      const primary = fields.model.value.trim();
      const editorParameters = readEditor();
      saveModelEditor();
      const row = {id:active.id, kind:active.kind, enabled:fields.enabled.checked, preset:fields.preset.value,
        parameters:configuredModels.get(primary) || (editingModel ? [] : editorParameters),
        models:[...configuredModels].filter(([id]) => id !== primary).map(([id,parameters]) => ({id,parameters})),
        extra:JSON.parse(fields.extra.value || '{}')};
      for (const name of ['name','base_url','model','protocol','submit_path','status_path','task_id_path','status_field','result_path','content_path','reference_key'])
        row[name] = fields[name].value.trim();
      if (fields.api_key.value) row.api_key = fields.api_key.value;
      const updated = await request(endpoint, generationRequest('PUT', row));
      const storageKey = storageKeyFor(active.kind);
      if (fields.use_default.checked && row.enabled) localStorage.setItem(storageKey, row.id);
      else if (localStorage.getItem(storageKey) === row.id) localStorage.removeItem(storageKey);
      update(updated);
      dialog.close();
    } catch (error) {
      feedback.textContent = error instanceof SyntaxError ? '请检查生成参数和固定参数的 JSON 格式。' : error.message;
    } finally {
      save.disabled = false;
    }
  });
  return {refresh, selectCategory};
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
