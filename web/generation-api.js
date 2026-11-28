const endpoint = '/api/generation-providers';
const labels = {image:'图片', video:'视频'};
const types = {select:'选项', integer:'整数', number:'数值', boolean:'开关', text:'文本'};

const selectField = (key, label, options, value) => ({key, label, type:'select', options, default:value});
function preset(kind, protocol) {
  if (protocol === 'json') return [];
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
  const storageKey = 'minimax-generation-api-' + kind;
  const fieldValues = new Map();
  let profiles = [];
  let current = null;
  function render() {
    picker.parentElement.hidden = !profiles.length || !enabled();
    const selected = localStorage.getItem(storageKey) || '';
    picker.replaceChildren(new Option('本地工作流', ''), ...profiles.map(profile => new Option(profile.name, profile.id)));
    picker.value = profiles.some(profile => profile.id === selected) ? selected : '';
    current = enabled() ? profiles.find(profile => profile.id === picker.value) || null : null;
    localFields.forEach(element => element.classList.toggle('generation-api-inactive', Boolean(current)));
    fields.hidden = !current;
    fields.replaceChildren();
    if (current) {
      const values = fieldValues.get(current.id) || {};
      for (const parameter of current.parameters) fields.append(createParameter(parameter, values[parameter.key], fields.classList.contains('canvas-parameter-grid')));
    }
    onChange?.(current);
  }
  picker.addEventListener('change', () => {
    localStorage.setItem(storageKey, picker.value);
    render();
  });
  fields.addEventListener('change', () => {
    if (current) fieldValues.set(current.id, Object.fromEntries(current.parameters.map(parameter => [
      parameter.key, parameter.type === 'boolean'
        ? String(fields.querySelector('[name="' + parameter.key + '"]').checked)
        : fields.querySelector('[name="' + parameter.key + '"]').value,
    ])));
  });
  return {
    setProfiles(rows) {
      profiles = rows.filter(profile => profile.kind === kind);
      render();
    },
    render,
    selected:() => current,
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
      return {profile_id:current.id, parameters, prompt:prompt.trim(), references};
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
  const dialog = root.querySelector('.generation-api-dialog');
  const form = dialog.querySelector('form');
  const fields = form.elements;
  const editor = form.querySelector('.generation-api-parameter-editor');
  const status = section.querySelector('[role="status"]');
  const feedback = form.querySelector('[role="status"]');
  let active = null;
  const parameterRows = form.querySelector('.generation-api-parameter-rows');

  function update(rows) {
    for (const kind of Object.keys(labels)) {
      const group = section.querySelector('[data-api-profiles="' + kind + '"]');
      group.replaceChildren();
      for (const profile of rows.filter(item => item.kind === kind)) {
        const card = document.createElement('button');
        card.type = 'button';
        card.className = 'provider-choice-card';
        const name = document.createElement('span');
        name.className = 'provider-choice-name';
        name.textContent = profile.name;
        const model = document.createElement('span');
        model.className = 'provider-choice-meta';
        model.textContent = profile.model;
        card.append(name, model);
        card.onclick = () => open(kind, profile);
        group.append(card);
      }
    }
    onProfiles(rows);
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
  form.querySelector('.generation-api-import').onclick = async event => {
    if (!fields.base_url.reportValidity() || !fields.model.reportValidity()) return;
    const button = event.currentTarget;
    const profile = active;
    button.disabled = true;
    feedback.textContent = '正在读取模型参数…';
    try {
      const payload = {id:active.id, base_url:fields.base_url.value.trim(), model:fields.model.value.trim()};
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
    for (const name of ['name','base_url','model','protocol','submit_path','status_path','task_id_path','status_field','result_path','content_path','reference_key']) {
      if (profile?.[name] != null) fields[name].value = profile[name];
    }
    fields.extra.value = profile?.extra && Object.keys(profile.extra).length ? JSON.stringify(profile.extra, null, 2) : '';
    fields.api_key.placeholder = profile?.has_key ? '留空保留现有 API Key' : '由生成服务提供';
    setEditor(profile?.parameters || preset(kind, fields.protocol.value));
    applyProtocol();
    dialog.showModal();
  }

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
      const row = {id:active.id, kind:active.kind, parameters:parametersFromJson ? JSON.parse(editor.value || '[]') : readParameterRows(), extra:JSON.parse(fields.extra.value || '{}')};
      for (const name of ['name','base_url','model','protocol','submit_path','status_path','task_id_path','status_field','result_path','content_path','reference_key'])
        row[name] = fields[name].value.trim();
      if (fields.api_key.value) row.api_key = fields.api_key.value;
      update(await request(endpoint, generationRequest('PUT', row)));
      dialog.close();
    } catch (error) {
      feedback.textContent = error instanceof SyntaxError ? '请检查生成参数和固定参数的 JSON 格式。' : error.message;
    } finally {
      save.disabled = false;
    }
  });
  return {refresh};
}

export async function readGenerationProfiles(request) {
  return request(endpoint);
}

export const acceptsGenerationReferences = profile => Boolean(profile.reference_key || profile.kind === 'video' && profile.protocol === 'openai');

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
