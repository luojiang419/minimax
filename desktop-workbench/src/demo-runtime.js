const root = document.querySelector("#minimax-plan");
const qs = (selector) => root.querySelector(selector);
const qsa = (selector) => [...root.querySelectorAll(selector)];
const invoke = window.__TAURI__.core.invoke;
const API = "http://127.0.0.1:7860";
const runtime = { mode: "references", files: [], currentJob: localStorage.getItem("minimax-current-job") || "" };

function showPage(name) {
  qsa(".page").forEach((page) => page.classList.toggle("active", page.dataset.page === name));
  qsa(".dock button[data-target]").forEach((button) => {
    const active = button.dataset.target === name;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  localStorage.setItem("minimax-page", name);
}

function setTheme(name) {
  root.classList.toggle("theme-ivory", name === "ivory");
  root.classList.toggle("theme-pure", name === "pure");
  qsa(".theme-choice button").forEach((button) => button.classList.toggle("active", button.dataset.themeName === name));
  localStorage.setItem("minimax-theme", name);
}

function bindInterface() {
  qsa(".dock button[data-target]").forEach((button) => button.addEventListener("click", () => showPage(button.dataset.target)));
  qsa(".goto-workbench").forEach((button) => button.addEventListener("click", () => showPage("workbench")));
  qsa(".goto-works").forEach((button) => button.addEventListener("click", () => showPage("works")));
  qsa(".goto-settings").forEach((button) => button.addEventListener("click", () => showPage("settings")));
  qsa("[data-right-tab]").forEach((button) => button.addEventListener("click", () => {
    qsa("[data-right-tab]").forEach((item) => {
      const active = item === button;
      item.classList.toggle("active", active);
      item.setAttribute("aria-selected", String(active));
    });
    qsa("[data-right-pane]").forEach((pane) => pane.classList.toggle("active", pane.dataset.rightPane === button.dataset.rightTab));
  }));
  qsa("[data-setting]").forEach((button) => button.addEventListener("click", () => {
    qsa("[data-setting]").forEach((item) => item.classList.toggle("active", item === button));
    qsa("[data-setting-pane]").forEach((pane) => pane.classList.toggle("active", pane.dataset.settingPane === button.dataset.setting));
  }));
  const themes = ["night", "ivory", "pure"];
  qs(".theme-switch")?.addEventListener("click", () => {
    const current = localStorage.getItem("minimax-theme") || "night";
    setTheme(themes[(themes.indexOf(current) + 1) % themes.length]);
  });
  qsa(".theme-choice button").forEach((button) => button.addEventListener("click", () => setTheme(button.dataset.themeName)));
  qs(".work-prompt").addEventListener("input", () => { qs(".prompt-count").textContent = `${qs(".work-prompt").value.trim().length} 字`; });
  showPage(localStorage.getItem("minimax-page") || "overview");
  setTheme(localStorage.getItem("minimax-theme") || "night");
}

async function api(path, options = {}) {
  const response = await fetch(`${API}${path}`, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `请求失败 (${response.status})`);
  return data;
}

function intercept(element, handler) {
  element?.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopImmediatePropagation();
    handler(event);
  }, true);
}

function frameLength(duration) {
  const base = Math.max(5, Math.round(Number(duration) * 24));
  return base + ((5 - (base % 17)) % 17);
}

function setPreview(title, message, progress = 0) {
  qs(".preview-title").textContent = title;
  qs(".preview-message").textContent = message || "";
  qs(".preview-progress i").style.width = `${Math.max(0, Math.min(100, progress))}%`;
}

async function loadConfig() {
  const config = await api("/api/config");
  const select = qs(".resolution-select");
  select.innerHTML = "";
  config.resolutions.forEach((name) => select.add(new Option(name, name)));
  select.value = config.defaults.resolution;
  qs(".duration-input").value = config.defaults.duration;
  qs(".steps-input").value = config.acceleration_mode.startsWith("turbo") ? 8 : config.defaults.steps;
  qs(".steps-input").disabled = config.acceleration_mode.startsWith("turbo");
  const outputs = qsa('.parameter-row output');
  const accelerationOutput = outputs.find((item) => item.parentElement?.firstElementChild?.textContent === "加速方案");
  if (accelerationOutput) accelerationOutput.textContent = config.acceleration_mode;
  updateSpecs();
}

function updateSpecs() {
  const duration = Number(qs(".duration-input").value) || 1;
  qs(".frames-output").textContent = `${frameLength(duration)} 帧 · 自动对齐`;
  qs(".preview-time").textContent = `00:${String(Math.round(duration)).padStart(2, "0")}`;
  const resolution = qs(".resolution-select").value;
  const dimensions = resolution.match(/(\d+)x(\d+)/);
  qs(".preview-spec").textContent = dimensions ? `预览输出 · ${dimensions[1]} × ${dimensions[2]} · ${frameLength(duration)} 帧` : `${resolution} · ${frameLength(duration)} 帧`;
}

function installAssetPicker() {
  const grid = qs(".asset-grid");
  const input = document.createElement("input");
  input.type = "file";
  input.multiple = true;
  input.accept = "image/png,image/jpeg,image/webp,video/mp4,video/quicktime,.mov";
  input.hidden = true;
  root.append(input);
  runtime.files = [];
  renderFiles();
  grid.addEventListener("click", (event) => {
    const button = event.target.closest(".asset");
    if (!button) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (button.classList.contains("add-asset")) input.click();
    else if (button.dataset.runtimeIndex) {
      const index = Number(button.dataset.runtimeIndex);
      runtime.files.splice(index, 1);
      renderFiles();
    }
  }, true);
  input.addEventListener("change", () => {
    for (const file of input.files) {
      const video = file.type.startsWith("video/") || /\.(mp4|mov)$/i.test(file.name);
      const count = runtime.files.filter((item) => item.video === video).length;
      if (count < (video ? 3 : 9)) runtime.files.push({ file, video });
    }
    input.value = "";
    renderFiles();
  });
}

function renderFiles() {
  const grid = qs(".asset-grid");
  grid.innerHTML = "";
  let pictures = 0;
  let videos = 0;
  runtime.files.forEach((item, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "asset filled";
    button.dataset.runtimeIndex = String(index);
    button.dataset.assetKind = item.video ? "video" : "picture";
    const number = item.video ? ++videos : ++pictures;
    button.textContent = `${item.file.name} · ${item.video ? "V" : "P"}${number}`;
    button.title = "点击移除";
    grid.append(button);
  });
  const add = document.createElement("button");
  add.type = "button";
  add.className = "asset add-asset";
  add.textContent = "＋";
  grid.append(add);
  qs(".asset-summary").textContent = `参考素材 · 图片 ${pictures}/9 · 视频 ${videos}/3`;
}

async function submitGeneration() {
  const prompt = qs(".work-prompt").value.trim();
  if (!prompt) return setPreview("无法提交", "请输入提示词");
  if (runtime.mode === "references" && !runtime.files.length) return setPreview("无法提交", "请添加至少一个参考素材");
  try {
    const preflight = await api("/api/preflight");
    qs(".preflight-state").textContent = preflight.summary;
    if (!preflight.ok && !window.confirm(`${preflight.summary}\n\n仍要继续提交吗？`)) return;
    const body = new FormData();
    body.append("mode", runtime.mode);
    body.append("prompt", prompt);
    body.append("resolution", qs(".resolution-select").value);
    body.append("duration", qs(".duration-input").value);
    body.append("steps", qs(".steps-input").value);
    body.append("seed", qs(".seed-input").value.trim());
    runtime.files.forEach(({ file, video }) => body.append(video ? "reference_videos" : "reference_images", file));
    setPreview("正在提交", "正在上传素材并创建任务", 8);
    const job = await api("/api/generate-upload", { method: "POST", body });
    runtime.currentJob = job.id;
    localStorage.setItem("minimax-current-job", job.id);
    setPreview("任务已排队", `任务 ${job.id.slice(0, 8)}`, 12);
    await loadTasks();
  } catch (error) {
    setPreview("提交失败", error.message, 0);
  }
}

async function loadTasks() {
  const data = await api("/api/job-history?limit=100&order=desc");
  const list = qs(".task-list");
  list.innerHTML = "";
  let active = 0;
  for (const job of data.items || []) {
    if (["queued", "running"].includes(job.status)) active++;
    const card = document.createElement("article");
    card.className = `task-card${job.status === "cancelled" ? " is-cancelled" : ""}`;
    const copy = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = `任务 ${job.id.slice(0, 8)}`;
    const meta = document.createElement("div");
    meta.className = "task-meta";
    meta.textContent = `${job.mode === "references" ? "多参考" : "首尾帧"} · ${job.resolution || "-"} · ${job.duration || "-"}秒 · ${job.steps || "-"} Steps · Seed ${job.seed || "随机"}`;
    copy.append(title, meta);
    const action = document.createElement("button");
    if (["queued", "running"].includes(job.status)) {
      action.className = "task-cancel";
      action.textContent = "×";
      action.title = "取消任务";
      action.addEventListener("click", async () => { await api(`/api/jobs/${job.id}`, { method: "DELETE" }); await loadTasks(); });
    } else {
      action.className = `task-result${job.status === "done" ? "" : " is-error"}`;
      action.textContent = job.status === "done" ? "✓" : "!";
    }
    card.append(copy, action);
    list.append(card);
  }
  qs(".task-count").textContent = "最近100";
  qs(".task-summary span").textContent = `最近 100 条 · ${active} 个活动任务`;
  const activity = qs(".activity");
  qsa(".activity-row").forEach((row) => row.remove());
  for (const job of (data.items || []).slice(0, 3)) {
    const row = document.createElement("div");
    row.className = "activity-row";
    const status = job.status === "done" ? "已完成" : job.status === "running" ? "生成中" : job.status === "queued" ? "排队中" : "失败";
    row.innerHTML = `<span class="thumb">${job.status === "done" ? "▶" : "…"}</span><div><strong>任务 ${job.id.slice(0, 8)}</strong><small>${job.resolution || "-"} · ${job.duration || "-"} 秒 · ${job.steps || "-"} steps</small></div><span class="badge">${status}</span>`;
    activity.append(row);
  }
}

async function loadTodayCompleted() {
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const startSeconds = start.getTime() / 1000;
  let offset = 0;
  let count = 0;
  while (true) {
    const page = await api(`/api/job-history?limit=100&offset=${offset}&status=done&order=desc`);
    const items = page.items || [];
    count += items.filter((job) => Number(job.completed_at || 0) >= startSeconds).length;
    if (!page.has_more || !items.length || Number(items.at(-1)?.completed_at || 0) < startSeconds) break;
    offset = page.next_offset;
  }
  qsa(".metric strong")[2].textContent = String(count);
}

async function loadWorks() {
  const data = await api("/api/works");
  const grid = qs(".works-grid");
  grid.innerHTML = "";
  qs('[data-page="works"] .subtitle').textContent = `${data.total} 个作品`;
  for (const work of (data.items || []).slice(0, 24)) {
    const card = document.createElement("article");
    card.className = "work-card";
    const media = document.createElement("div");
    media.className = "work-image media-target";
    const video = document.createElement("video");
    video.src = `${API}${work.output}`;
    video.preload = "metadata";
    video.muted = true;
    media.append(video);
    const info = document.createElement("div");
    info.className = "work-info";
    const title = document.createElement("strong");
    title.textContent = work.filename || `作品 ${work.id.slice(0, 8)}`;
    const meta = document.createElement("small");
    meta.textContent = `${work.resolution || "-"} · ${work.duration || "-"} 秒`;
    info.append(title, meta);
    const actions = document.createElement("div");
    actions.className = "work-actions";
    for (const [label, action] of [["下载", "download"], ["复制提示词", "copy"], ["重新编辑", "edit"], ["删除", "delete"]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.addEventListener("click", async (event) => {
        event.stopPropagation();
        if (action === "download") location.href = `${API}/api/jobs/${work.id}/download`;
        if (action === "copy") { await navigator.clipboard.writeText(work.prompt || ""); button.textContent = "已复制"; }
        if (action === "edit") { qs(".work-prompt").value = work.prompt || ""; qs(".duration-input").value = work.duration; qs(".steps-input").value = work.steps; qs(".seed-input").value = work.seed || ""; qsa('.dock button[data-target="workbench"]')[0]?.click(); updateSpecs(); }
        if (action === "delete" && window.confirm("确定删除这个作品吗？")) { await api(`/api/works/${work.id}`, { method: "DELETE" }); await loadWorks(); }
      }, true);
      actions.append(button);
    }
    card.append(media, info, actions);
    grid.append(card);
  }
}

async function refreshOverview() {
  try {
    const [service, apiStatus, resources] = await Promise.all([invoke("service_status"), invoke("api_status"), invoke("system_resources")]);
    const ready = Boolean(service.running && apiStatus?.ready);
    qs(".titlebar .status").innerHTML = `<i class="dot"></i>${ready ? "本地服务正常" : "服务启动中"} · 127.0.0.1:7860`;
    qs(".service-panel .badge").textContent = ready ? "运行正常" : "启动中";
    qs(".mini-status").setAttribute("aria-label", ready ? "服务运行正常" : "服务启动中");
    qs(".mini-status").title = ready ? "服务运行正常" : "服务启动中";
    qs(".hero-status strong").textContent = ready ? "MiniMax H3 已就绪" : "正在启动 MiniMax H3";
    qs(".hero-status p").textContent = service.message;
    const metrics = qsa(".metric strong");
    const gpu = resources?.gpu?.[0];
    metrics[0].textContent = gpu ? `${gpu.memory_used_gb} / ${gpu.memory_total_gb} GB` : "-";
    metrics[1].textContent = resources?.memory ? `${resources.memory.used_gb} / ${resources.memory.total_gb} GB` : "-";
    metrics[3].textContent = `${apiStatus?.works_count ?? 0}`;
    const running = Number(apiStatus?.queue?.running_count || 0);
    const queued = Number(apiStatus?.queue?.queued_count || 0);
    qs(".queue .badge").textContent = running ? "生成中" : queued ? "排队中" : "空闲";
    qs(".queue-main strong").textContent = running ? "运行中" : "空闲";
    qs(".queue-main span").textContent = `队列 ${queued}`;
  } catch (error) {
    qs(".titlebar .status").innerHTML = `<i class="dot"></i>服务连接中 · ${error}`;
  }
}

function bindDesktopCommands() {
  const serviceButtons = qsa(".service-panel button");
  intercept(serviceButtons.find((button) => button.textContent.includes("重启")), () => invoke("restart_service").then(refreshOverview));
  intercept(serviceButtons.find((button) => button.textContent.includes("画布")), () => invoke("open_canvas"));
  intercept(serviceButtons.find((button) => button.textContent.includes("日志")), () => invoke("open_service_log"));
  intercept(serviceButtons.find((button) => button.textContent.includes("缓存")), () => invoke("free_backend_cache").then(refreshOverview));
  const titleButtons = qsa(".titlebar .icon-btn");
  intercept(titleButtons.find((button) => button.getAttribute("aria-label") === "最小化"), () => window.__TAURI__.window.getCurrentWindow().minimize());
  intercept(titleButtons.find((button) => button.getAttribute("aria-label") === "关闭"), () => window.__TAURI__.window.getCurrentWindow().close());
}

qsa("[data-work-mode]").forEach((button) => button.addEventListener("click", () => {
  runtime.mode = button.dataset.workMode;
  qs(".mode-output").textContent = runtime.mode === "references" ? "多参考素材" : "首尾帧";
}, true));
qs(".duration-input").addEventListener("input", updateSpecs, true);
qs(".resolution-select").addEventListener("change", updateSpecs, true);
intercept(qs(".generate"), submitGeneration);
intercept(qs(".refresh-tasks"), loadTasks);
installAssetPicker();
bindDesktopCommands();
bindInterface();
Promise.allSettled([loadConfig(), loadTasks(), loadTodayCompleted(), loadWorks(), refreshOverview()]);
setInterval(refreshOverview, 3000);
setInterval(() => loadTasks().catch(() => {}), 3000);
setInterval(() => loadTodayCompleted().catch(() => {}), 30000);
