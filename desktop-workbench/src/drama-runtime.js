const $ = (selector, root = document) => root.querySelector(selector);
const API = 'http://127.0.0.1:7860';
const invoke = window.__TAURI__?.core?.invoke;
const PROJECTS_KEY = 'minimax-drama-projects-v1';
const VIDEO_PROVIDERS_KEY = 'minimax-drama-video-providers-v1';
const TEXT_PROVIDER_KEY = 'minimax-drama-text-provider-v1';

const state = { projects: [], activeProjectId: '', activeEpisodeId: '', jobs: [], busy: false };

function uid() { return crypto.randomUUID(); }
function now() { return Date.now(); }
function defaultEpisode() { return { id: uid(), title: '第 1 集', script: '', boards: [] }; }
function defaultProject() { return { id: uid(), title: '未命名短剧', style: '电影感现实主义', synopsis: '', episodes: [defaultEpisode()], updatedAt: now() }; }
function readJson(key, fallback) { try { const value = JSON.parse(localStorage.getItem(key) || ''); return value ?? fallback; } catch { return fallback; } }
function saveProjects() { localStorage.setItem(PROJECTS_KEY, JSON.stringify(state.projects)); $('.drama-save-state').textContent = '本机草稿已保存'; }
function videoProviders() { return readJson(VIDEO_PROVIDERS_KEY, []); }
function saveVideoProviders(items) { localStorage.setItem(VIDEO_PROVIDERS_KEY, JSON.stringify(items)); }
function assistantProviders() { return readJson('minimax-assistant-providers', []); }
function activeProject() { return state.projects.find(item => item.id === state.activeProjectId); }
function activeEpisode() { return activeProject()?.episodes.find(item => item.id === state.activeEpisodeId); }
function updateProject(mutator) { const project = activeProject(); if (!project) return; mutator(project); project.updatedAt = now(); saveProjects(); }

function ensureState() {
  const saved = readJson(PROJECTS_KEY, []);
  state.projects = Array.isArray(saved) ? saved.filter(item => Array.isArray(item.episodes) && item.episodes.length) : [];
  if (!state.projects.length) state.projects = [defaultProject()];
  state.activeProjectId = state.projects[0].id;
  state.activeEpisodeId = state.projects[0].episodes[0].id;
  saveProjects();
}

function createText(text, className = '') { const node = document.createElement('span'); node.className = className; node.textContent = text; return node; }

function renderProjects() {
  const list = $('.drama-project-list');
  list.replaceChildren();
  for (const project of state.projects.sort((a, b) => b.updatedAt - a.updatedAt)) {
    const button = document.createElement('button');
    button.type = 'button'; button.className = `drama-project-choice${project.id === state.activeProjectId ? ' active' : ''}`;
    const title = document.createElement('strong'); title.textContent = project.title || '未命名短剧';
    const meta = document.createElement('small'); meta.textContent = `${project.episodes.length} 集 · ${project.style || '未设置风格'}`;
    button.append(title, meta);
    button.addEventListener('click', () => { state.activeProjectId = project.id; state.activeEpisodeId = project.episodes[0]?.id || ''; render(); });
    list.append(button);
  }
}

function renderEpisodeTabs() {
  const tabs = $('.drama-episode-tabs'); const project = activeProject(); tabs.replaceChildren();
  for (const episode of project.episodes) {
    const button = document.createElement('button'); button.type = 'button'; button.className = `drama-episode-tab${episode.id === state.activeEpisodeId ? ' active' : ''}`;
    button.textContent = episode.title || '未命名集';
    button.addEventListener('click', () => { state.activeEpisodeId = episode.id; render(); }); tabs.append(button);
  }
}

function renderBoards() {
  const list = $('.drama-board-list'); const episode = activeEpisode(); list.replaceChildren();
  if (!episode?.boards.length) { const empty = document.createElement('p'); empty.className = 'drama-empty'; empty.textContent = '暂无分镜。可以从剧本拆分，或手动添加镜头。'; list.append(empty); return; }
  episode.boards.forEach((board, index) => {
    const item = document.createElement('article'); item.className = 'drama-board';
    const number = createText(String(index + 1), 'drama-board-index');
    const body = document.createElement('div'); body.className = 'drama-board-body';
    const title = document.createElement('input'); title.className = 'drama-board-title'; title.value = board.title || `镜头 ${index + 1}`; title.setAttribute('aria-label', `镜头 ${index + 1} 标题`);
    const prompt = document.createElement('textarea'); prompt.className = 'drama-board-prompt'; prompt.value = board.prompt || ''; prompt.placeholder = '描述人物、动作、镜头与声音。'; prompt.setAttribute('aria-label', `镜头 ${index + 1} 视频提示词`);
    const status = createText(board.status || '待生成', 'drama-board-status'); body.append(title, prompt, status);
    const actions = document.createElement('div'); actions.className = 'drama-board-actions';
    const generate = document.createElement('button'); generate.type = 'button'; generate.className = 'secondary'; generate.textContent = '生成'; generate.addEventListener('click', () => generateBoard(board.id));
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'secondary'; remove.textContent = '移除'; remove.addEventListener('click', () => { updateProject(() => { episode.boards = episode.boards.filter(item => item.id !== board.id); }); renderBoards(); });
    title.addEventListener('input', () => updateProject(() => { board.title = title.value; }));
    prompt.addEventListener('input', () => updateProject(() => { board.prompt = prompt.value; }));
    actions.append(generate, remove); item.append(number, body, actions); list.append(item);
  });
}

function renderForm() {
  const project = activeProject(); const episode = activeEpisode(); if (!project || !episode) return;
  $('.drama-title').value = project.title || ''; $('.drama-style').value = project.style || '电影感现实主义'; $('.drama-synopsis').value = project.synopsis || ''; $('.drama-script').value = episode.script || '';
  renderEpisodeTabs(); renderBoards();
}

function renderJobs() {
  const list = $('.drama-job-list'); list.replaceChildren();
  if (!state.jobs.length) { const empty = document.createElement('p'); empty.className = 'drama-empty'; empty.textContent = '短剧生成任务会显示在这里。'; list.append(empty); return; }
  for (const job of state.jobs.slice(0, 12)) {
    const item = document.createElement('div'); item.className = 'drama-job';
    const title = document.createElement('strong'); title.textContent = job.title;
    const meta = document.createElement('small'); meta.textContent = `${job.provider} · ${job.status}`;
    item.append(title, meta); list.append(item);
  }
}

function renderVideoProviders() {
  const select = $('.drama-video-provider'); select.replaceChildren();
  select.add(new Option('本机 MiniMax H3（默认）', 'local-h3'));
  for (const provider of videoProviders().filter(item => item.enabled !== false)) select.add(new Option(provider.name || '外部视频 API', provider.id));
  const saved = localStorage.getItem('minimax-drama-selected-video-provider') || 'local-h3';
  select.value = [...select.options].some(item => item.value === saved) ? saved : 'local-h3';
}

function renderTextProviders() {
  const select = $('.drama-text-provider'); if (!select) return; select.replaceChildren();
  select.add(new Option('自动使用 AI 助手默认模型', 'assistant-default'));
  for (const provider of assistantProviders().filter(item => item.enabled !== false && item.defaultModel)) select.add(new Option(`${provider.name || 'AI 助手'} · ${provider.defaultModel}`, provider.id));
  const saved = localStorage.getItem(TEXT_PROVIDER_KEY) || 'assistant-default'; select.value = [...select.options].some(item => item.value === saved) ? saved : 'assistant-default';
}

function renderVideoConfig() {
  const list = $('.drama-video-config-list'); if (!list) return; list.replaceChildren();
  const builtin = document.createElement('div'); builtin.className = 'drama-video-config builtin';
  const copy = document.createElement('div'); const title = document.createElement('strong'); title.textContent = '本机 MiniMax H3'; const text = document.createElement('span'); text.textContent = '默认 · 自动使用工作台当前 H3 配置'; copy.append(title, document.createElement('br'), text);
  const badge = createText('已启用', 'badge'); builtin.append(copy, badge); list.append(builtin);
  for (const provider of videoProviders()) {
    const card = document.createElement('div'); card.className = 'drama-video-config';
    const name = configInput('名称', provider.name || '', 'text'); const endpoint = configInput('创建接口', provider.endpoint || '', 'url'); const model = configInput('模型 ID', provider.model || '', 'text');
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'secondary'; remove.textContent = '删除';
    const hint = document.createElement('small'); hint.textContent = '发送 OpenAI 兼容视频任务：model、prompt、duration、size。密钥使用工作台加密存储。';
    const key = configInput('API Key', '', 'password'); key.input.placeholder = provider.encryptedKey ? '已保存，留空保持不变' : '可选';
    name.input.addEventListener('change', () => updateVideoProvider(provider.id, { name: name.input.value })); endpoint.input.addEventListener('change', () => updateVideoProvider(provider.id, { endpoint: endpoint.input.value })); model.input.addEventListener('change', () => updateVideoProvider(provider.id, { model: model.input.value }));
    key.input.addEventListener('change', async () => { if (!key.input.value) return; provider.encryptedKey = await invoke('protect_assistant_key', { key: key.input.value }); saveVideoProviders(videoProviders().map(item => item.id === provider.id ? provider : item)); key.input.value = ''; $('.drama-config-state').textContent = '外部视频 API 已保存'; });
    remove.addEventListener('click', () => { saveVideoProviders(videoProviders().filter(item => item.id !== provider.id)); renderVideoProviders(); renderVideoConfig(); });
    card.append(name.label, endpoint.label, model.label, remove, key.label, hint); list.append(card);
  }
}

async function loadSharedH3Settings() {
  const stateNode = $('.drama-config-state');
  if (!stateNode) return;
  stateNode.textContent = '正在读取';
  try {
    const settings = await invoke('get_drama_h3_settings');
    $('.drama-h3-base-url').value = settings.baseUrl || 'https://api.minimaxi.com';
    $('.drama-h3-model').value = settings.model || 'MiniMax-H3';
    $('.drama-h3-api-key').value = '';
    stateNode.textContent = settings.configured ? '已同步 Web 配置' : '待填写 API Key';
  } catch (error) { stateNode.textContent = `读取失败：${error.message || error}`; }
}

async function saveSharedH3Settings() {
  const button = $('.drama-h3-save'); const stateNode = $('.drama-config-state');
  button.disabled = true; stateNode.textContent = '保存中';
  try {
    const settings = await invoke('save_drama_h3_settings', { request: { baseUrl: $('.drama-h3-base-url').value, apiKey: $('.drama-h3-api-key').value, model: $('.drama-h3-model').value } });
    $('.drama-h3-api-key').value = '';
    stateNode.textContent = settings.configured ? '已保存并同步到 Web' : '已保存，待填写 API Key';
  } catch (error) { stateNode.textContent = `保存失败：${error.message || error}`; }
  finally { button.disabled = false; }
}

function configInput(labelText, value, type) { const label = document.createElement('label'); const span = document.createElement('span'); span.textContent = labelText; const input = document.createElement('input'); input.type = type; input.value = value; label.append(span, input); return { label, input }; }
function updateVideoProvider(id, patch) { saveVideoProviders(videoProviders().map(item => item.id === id ? { ...item, ...patch } : item)); $('.drama-config-state').textContent = '外部视频 API 已保存'; renderVideoProviders(); }

function render() { renderProjects(); renderForm(); renderJobs(); renderVideoProviders(); renderTextProviders(); renderVideoConfig(); }

function addProject() { const project = defaultProject(); state.projects.unshift(project); state.activeProjectId = project.id; state.activeEpisodeId = project.episodes[0].id; saveProjects(); render(); $('.drama-title').focus(); }
function addEpisode() { updateProject(project => { const episode = { ...defaultEpisode(), title: `第 ${project.episodes.length + 1} 集` }; project.episodes.push(episode); state.activeEpisodeId = episode.id; }); render(); }
function addBoard() { const episode = activeEpisode(); if (!episode) return; updateProject(() => { episode.boards.push({ id: uid(), title: `镜头 ${episode.boards.length + 1}`, prompt: '', status: '待生成' }); }); renderBoards(); }
function splitBoards() {
  const episode = activeEpisode(); const script = episode?.script.trim(); if (!script) { $('.drama-run-state').textContent = '请先填写本集剧本。'; return; }
  const chunks = script.split(/(?<=[。！？!?])\s*|\n+/).map(item => item.trim()).filter(Boolean).slice(0, 12);
  updateProject(() => { episode.boards = chunks.map((prompt, index) => ({ id: uid(), title: `镜头 ${index + 1}`, prompt: `${activeProject().style}，${prompt}`, status: '待生成' })); }); renderBoards(); $('.drama-run-state').textContent = `已生成 ${chunks.length} 条分镜，可逐条调整后提交。`;
}

async function requestJson(path, options = {}) {
  const response = await fetch(`${API}${path}`, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) }, signal: AbortSignal.timeout(120000) });
  const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.detail || `请求失败 (${response.status})`); return data;
}

async function selectedTextProvider() {
  const preferred = localStorage.getItem(TEXT_PROVIDER_KEY) || 'assistant-default'; const choices = assistantProviders().filter(item => item.enabled !== false && item.defaultModel);
  const provider = preferred === 'assistant-default' ? choices[0] : choices.find(item => item.id === preferred);
  if (!provider) throw new Error('请先在“AI 助手”中保存并启用一个文本模型。');
  return { ...provider, apiKey: provider.encryptedKey ? await invoke('unprotect_assistant_key', { encrypted: provider.encryptedKey }) : '' };
}

async function generateScript() {
  const project = activeProject(); const episode = activeEpisode(); if (!project?.synopsis.trim()) { $('.drama-run-state').textContent = '请先填写故事梗概。'; return; }
  const button = $('.drama-ai-script'); button.disabled = true; button.textContent = '生成中…';
  try {
    const provider = await selectedTextProvider();
    const prompt = `请为短剧《${project.title || '未命名短剧'}》撰写${episode.title}剧本。风格：${project.style}。故事梗概：${project.synopsis}。输出 5 到 8 个连续段落，包含人物动作、场景、对白与镜头可执行信息；不要使用 Markdown。`;
    const text = await invoke('generate_drama_text', { request: { baseUrl: provider.baseUrl, apiKey: provider.apiKey, model: provider.defaultModel, apiType: provider.apiType, prompt } });
    updateProject(() => { episode.script = text; }); $('.drama-script').value = text; $('.drama-run-state').textContent = `已使用 ${provider.name || provider.defaultModel} 生成本集剧本。`;
  } catch (error) { $('.drama-run-state').textContent = `剧本生成失败：${error.message || error}`; }
  finally { button.disabled = false; button.textContent = 'AI 生成剧本'; }
}

function currentParams() { return { resolution: $('.drama-resolution').value, duration: Number($('.drama-duration').value), steps: Number($('.drama-steps').value) }; }
async function generateBoard(boardId) {
  const board = activeEpisode()?.boards.find(item => item.id === boardId); if (!board?.prompt.trim()) throw new Error('请先填写该分镜的视频提示词。');
  const providerId = $('.drama-video-provider').value; const params = currentParams(); board.status = '提交中'; renderBoards();
  try {
    if (providerId === 'local-h3') {
      const job = await requestJson('/api/generate', { method: 'POST', body: JSON.stringify({ mode: 'keyframes', prompt: board.prompt, ...params, seed: '' }) });
      board.status = `H3 任务 ${job.id.slice(0, 8)} 已提交`; state.jobs.unshift({ title: board.title, provider: '本机 H3', status: board.status, jobId: job.id });
    } else {
      const provider = videoProviders().find(item => item.id === providerId); if (!provider?.endpoint || !provider?.model) throw new Error('请在短剧助手 AI 配置中完善外部视频 API 的创建接口和模型 ID。');
      const apiKey = provider.encryptedKey ? await invoke('unprotect_assistant_key', { encrypted: provider.encryptedKey }) : '';
      const result = await invoke('submit_external_video', { request: { endpoint: provider.endpoint, apiKey, model: provider.model, prompt: board.prompt, duration: params.duration, resolution: params.resolution } });
      board.status = '外部任务已提交'; state.jobs.unshift({ title: board.title, provider: provider.name || '外部视频 API', status: result.message || board.status });
    }
    saveProjects(); renderBoards(); renderJobs(); $('.drama-run-state').textContent = `${board.title} 已提交。`;
  } catch (error) { board.status = `提交失败：${error.message || error}`; saveProjects(); renderBoards(); $('.drama-run-state').textContent = board.status; }
}

async function generateAll() { const boards = activeEpisode()?.boards.filter(item => item.prompt.trim()) || []; if (!boards.length) { $('.drama-run-state').textContent = '请先创建至少一条带提示词的分镜。'; return; } const button = $('.drama-generate-all'); button.disabled = true; for (const board of boards) await generateBoard(board.id); button.disabled = false; }

function bind() {
  $('.drama-new-project').addEventListener('click', addProject); $('.drama-add-project').addEventListener('click', addProject); $('.drama-add-episode').addEventListener('click', addEpisode); $('.drama-add-board').addEventListener('click', addBoard); $('.drama-create-boards').addEventListener('click', splitBoards); $('.drama-ai-script').addEventListener('click', generateScript); $('.drama-generate-all').addEventListener('click', generateAll);
  $('.drama-title').addEventListener('input', event => updateProject(project => { project.title = event.target.value; })); $('.drama-style').addEventListener('change', event => updateProject(project => { project.style = event.target.value; })); $('.drama-synopsis').addEventListener('input', event => updateProject(project => { project.synopsis = event.target.value; })); $('.drama-script').addEventListener('input', event => updateProject(() => { activeEpisode().script = event.target.value; }));
  $('.drama-video-provider').addEventListener('change', event => localStorage.setItem('minimax-drama-selected-video-provider', event.target.value)); $('.drama-text-provider').addEventListener('change', event => { localStorage.setItem(TEXT_PROVIDER_KEY, event.target.value); $('.drama-config-state').textContent = '默认文本模型已保存'; });
  $('.drama-add-video-provider').addEventListener('click', () => { const items = videoProviders(); items.push({ id: uid(), name: '外部视频 API', endpoint: '', model: '', enabled: true }); saveVideoProviders(items); renderVideoProviders(); renderVideoConfig(); });
  document.querySelectorAll('[data-target="short-drama"]').forEach(node => node.addEventListener('click', async event => {
    event.preventDefault();
    try { await invoke('open_local_drama'); }
    catch (error) { alert(`完整短剧助手启动失败：${error.message || error}`); }
  }));
  $('.drama-h3-save')?.addEventListener('click', saveSharedH3Settings);
  $('.drama-open-web-config')?.addEventListener('click', () => invoke('open_local_drama_config').catch(error => alert(`短剧配置窗口启动失败：${error.message || error}`)));
  document.querySelectorAll('[data-setting="drama-ai"]').forEach(node => node.addEventListener('click', loadSharedH3Settings));
}

ensureState(); bind(); render(); loadSharedH3Settings();
