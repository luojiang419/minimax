import { pageCount, lastOffset, worksFailure, LatestRequest, createPoller, ThumbnailLoader } from "./performance.js";
const root = document.querySelector("#minimax-plan");
const qs = (selector) => root.querySelector(selector);
const qsa = (selector) => [...root.querySelectorAll(selector)];
const invoke = window.__TAURI__.core.invoke;
const API = "http://127.0.0.1:7860";
const runtime = {
  page: "overview",
  worksOffset: 0,
  worksTargetOffset: 0,
  worksTotal: 0,
  worksSize: [12, 24, 48, 100].includes(Number(localStorage.getItem("minimax-works-size"))) ? Number(localStorage.getItem("minimax-works-size")) : 24,
  worksQuery: "",
  worksOrder: "desc",
  worksSignature: "",
  worksLoadedAt: 0,
  worksFailed: false,
  worksViewSize: 24,
  worksViewQuery: "",
  worksViewOrder: "desc",
  tasksLoadedAt: 0,
  taskItems: [],
  activeSignature: "",
  mode: "references",
  files: [],
  currentJob: localStorage.getItem("minimax-current-job") || "",
  selectedWork: null,
  playerMedia: null,
  previewJobId: "",
  taskSignature: "",
  tasksLoading: false,
  worksLoading: false,
  overviewRefreshInFlight: false,
  serviceCommandRunning: false,
  overviewGeneration: 0,
  serviceStatus: null,
  apiStatus: null,
  resources: null,
  settings: null,
  taskStateInitialized: false,
  activeJobIds: new Set(),
};

const worksRequest = new LatestRequest();
const thumbnails = new ThumbnailLoader(4);

function showPage(name) {
  if (!["overview", "workbench", "works", "settings"].includes(name)) name = "overview";
  const changed = runtime.page !== name;
  runtime.page = name;
  if (changed) {
    qs(".preview-media")?.pause();
    closePlayer();
    if (name !== "works") { worksRequest.cancel(); runtime.worksLoading = false; renderPagination(); }
  }
  qsa(".page").forEach((page) => page.classList.toggle("active", page.dataset.page === name));
  qsa(".dock button[data-target]").forEach((button) => {
    const active = button.dataset.target === name;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  localStorage.setItem("minimax-page", name);
  if (name === "works" && (Date.now() - runtime.worksLoadedAt > 15000 || !runtime.worksSignature || runtime.worksQuery !== runtime.worksViewQuery || runtime.worksOrder !== runtime.worksViewOrder || runtime.worksSize !== runtime.worksViewSize || runtime.worksTargetOffset !== runtime.worksOffset)) loadWorks().catch(() => {});
  if (name === "workbench" || name === "overview") { runtime.taskSignature = ""; loadTasks().catch(() => {}); }
  if (name === "workbench") requestAnimationFrame(fitCenterPreview);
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
    if (button.dataset.setting === "storage") loadStorageSettings();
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
  const response = await fetch(`${API}${path}`, { signal: AbortSignal.timeout(options.method === "POST" ? 120000 : 15000), ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.detail || `请求失败 (${response.status})`);
    error.status = response.status;
    throw error;
  }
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
  const media = qs(".preview-media");
  if (!media.hidden) media.pause();
  media.hidden = true;
  qs(".preview-copy").hidden = false;
  const preview = qs(".preview");
  preview.style.width = "";
  preview.style.aspectRatio = "";
  runtime.previewJobId = "";
  qsa(".task-card").forEach((card) => card.classList.remove("selected"));
  qs(".preview-title").textContent = title;
  qs(".preview-message").textContent = message || "";
  qs(".preview-progress i").style.width = `${Math.max(0, Math.min(100, progress))}%`;
}

function fitCenterPreview() {
  const media = qs(".preview-media");
  if (media.hidden || !media.videoWidth || !media.videoHeight) return;
  const canvas = qs(".canvas").getBoundingClientRect();
  const ratio = media.videoWidth / media.videoHeight;
  const maxWidth = Math.min(510, canvas.width * 0.84);
  const maxHeight = canvas.height * 0.8;
  const width = Math.min(maxWidth, maxHeight * ratio);
  const preview = qs(".preview");
  preview.style.width = `${Math.round(width)}px`;
  preview.style.aspectRatio = `${media.videoWidth} / ${media.videoHeight}`;
}

function playTaskInPreview(job) {
  if (!job?.output) return;
  const media = qs(".preview-media");
  const src = `${API}${job.output}`;
  runtime.previewJobId = job.id;
  qs(".preview-copy").hidden = true;
  media.hidden = false;
  if (media.getAttribute("src") !== src) media.src = src;
  if (!media.dataset.aspectRatioBound) {
    media.dataset.aspectRatioBound = "1";
    media.addEventListener("loadedmetadata", fitCenterPreview);
  }
  if (media.readyState >= 1) fitCenterPreview();
  qs(".preview-spec").textContent = `历史任务 · ${job.resolution || "规格未知"}`;
  qs(".preview-time").textContent = `${job.duration || "--"} 秒`;
  qsa(".task-card").forEach((card) => card.classList.toggle("selected", card.dataset.jobId === job.id));
  media.play().catch(() => {});
}

async function loadConfig() {
  const config = await api("/api/config");
  const select = qs(".resolution-select");
  select.innerHTML = "";
  config.resolutions.forEach((name) => select.add(new Option(name, name)));
  select.value = config.defaults.resolution;
  qs(".duration-input").value = config.defaults.duration;
  qs(".steps-input").value = config.acceleration_mode.startsWith("turbo") ? 8 : (runtime.settings?.default_steps || config.defaults.steps);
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
    if (runtime.settings?.preflight_enabled !== false) {
      const preflight = await api("/api/preflight");
      qs(".preflight-state").textContent = preflight.summary;
      if (!preflight.ok && !window.confirm(`${preflight.summary}\n\n仍要继续提交吗？`)) return;
    } else {
      qs(".preflight-state").textContent = "资源检查已关闭";
    }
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
  if (runtime.tasksLoading) return;
  runtime.tasksLoading = true;
  let data;
  try {
    const activeData = await api("/api/jobs");
    const activeItems = activeData.items || [];
    const activeSignature = JSON.stringify(activeItems.map((job) => [job.id, job.status, job.updated_at]));
    if (activeSignature !== runtime.activeSignature || Date.now() - runtime.tasksLoadedAt > 30000) {
      data = await api("/api/job-history?limit=100&order=desc");
      runtime.taskItems = data.items || [];
      runtime.tasksLoadedAt = Date.now();
      runtime.activeSignature = activeSignature;
    }
    const activeIds = new Set(activeItems.map((job) => job.id));
    data = { items: [...activeItems, ...runtime.taskItems.filter((job) => !activeIds.has(job.id) && !["queued", "running"].includes(job.status))] };
  } finally {
    runtime.tasksLoading = false;
  }
  const items = data.items || [];
  if (runtime.taskStateInitialized && runtime.settings?.free_gpu_cache_after_task) {
    const completed = items.some((job) => job.status === "done" && runtime.activeJobIds.has(job.id));
    if (completed) invoke("free_backend_cache").catch(() => {});
  }
  runtime.activeJobIds = new Set(items.filter((job) => ["queued", "running"].includes(job.status)).map((job) => job.id));
  runtime.taskStateInitialized = true;
  const signature = JSON.stringify(items.map((job) => [job.id, job.status, job.output, job.mode, job.resolution, job.duration, job.steps, job.seed]));
  const active = items.filter((job) => ["queued", "running"].includes(job.status)).length;
  if (!["overview", "workbench"].includes(runtime.page)) return;
  qs(".task-count").textContent = String(items.length);
  qs(".task-summary span").textContent = `最近 100 条 · ${active} 个活动任务`;
  if (signature === runtime.taskSignature) return;
  runtime.taskSignature = signature;
  const list = qs(".task-list");
  const previous = new Map([...list.children].map((card) => [card.dataset.jobId, card]));
  const cards = [];
  for (const job of (runtime.page === "workbench" ? items : [])) {
    const cardSignature = JSON.stringify([job.id, job.status, job.output, job.mode, job.resolution, job.duration, job.steps, job.seed]);
    const old = previous.get(job.id);
    if (old?.dataset.signature === cardSignature) { cards.push(old); previous.delete(job.id); continue; }
    const card = document.createElement("article");
    card.className = `task-card${job.status === "canceled" ? " is-cancelled" : ""}${job.output ? " can-preview" : ""}`;
    card.dataset.jobId = job.id;
    card.dataset.signature = cardSignature;
    if (job.output) {
      card.tabIndex = 0;
      card.setAttribute("role", "button");
      card.setAttribute("aria-label", `在中心区域播放任务 ${job.id.slice(0, 8)}`);
      card.classList.toggle("selected", runtime.previewJobId === job.id);
      card.addEventListener("click", (event) => {
        if (!event.target.closest("button")) playTaskInPreview(job);
      });
      card.addEventListener("keydown", (event) => {
        if (event.key !== "Enter") return;
        event.preventDefault();
        playTaskInPreview(job);
      });
    }
    const thumbnail = document.createElement("div");
    thumbnail.className = "task-thumbnail";
    if (job.output) {
      thumbnail.append(createThumbnail(job));
    } else {
      thumbnail.textContent = job.status === "running" ? "生成中" : job.status === "queued" ? "排队" : "--";
    }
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
    card.append(thumbnail, copy, action);
    cards.push(card);
  }
  if (runtime.page === "workbench") {
    for (const card of previous.values()) { thumbnails.release(card); card.remove(); }
    // insertBefore 只移动顺序有变化的卡片，保留焦点和已加载缩略图。
    cards.forEach((card, index) => { if (list.children[index] !== card) list.insertBefore(card, list.children[index] || null); });
  }
  const activity = qs(".activity");
  qsa(".activity-row").forEach((row) => row.remove());
  for (const job of items.slice(0, 3)) {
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
  const data = await api(`/api/job-stats?since=${start.getTime() / 1000}`);
  qsa(".metric strong")[2].textContent = String(data.completed);
}

function createThumbnail(work) {
  const image = document.createElement("img");
  image.alt = work.filename || `任务 ${String(work.id).slice(0, 8)}`;
  image.decoding = "async";
  const filename = work.filename || decodeURIComponent(work.output.split("/").at(-1));
  image.dataset.src = isImageWork(work) ? `${API}${work.output}` : `${API}/api/work-thumbnail/${encodeURIComponent(filename)}?v=${encodeURIComponent(work.thumbnail_version || work.completed_at || work.created_at || 0)}`;
  thumbnails.observe(image);
  return image;
}

function releaseMedia(media) {
  if (!(media instanceof HTMLVideoElement)) return;
  media.pause();
  media.removeAttribute("src");
  media.load();
}

function isImageWork(work) {
  return /\.(?:avif|gif|jpe?g|png|webp)$/i.test(work.filename || work.output || "");
}

function createWorkMedia(work) {
  const element = document.createElement(isImageWork(work) ? "img" : "video");
  element.src = `${API}${work.output}`;
  element.setAttribute("aria-label", work.filename || "作品预览");
  if (element instanceof HTMLVideoElement) {
    element.preload = "metadata";
    element.muted = true;
    element.playsInline = true;
  } else {
    element.alt = work.filename || "作品预览";
    element.loading = "lazy";
  }
  return element;
}

function formatMediaTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "00:00";
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.floor(seconds % 60);
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

function updatePlayerState() {
  const media = runtime.playerMedia;
  const toggle = qs(".player-toggle");
  const stageToggle = qs(".player-stage-toggle");
  const progress = qs(".player-progress");
  const time = qs(".player-time");
  if (!(media instanceof HTMLVideoElement)) {
    qs(".player-controls").classList.add("image-mode");
    toggle.hidden = true;
    stageToggle.hidden = true;
    progress.hidden = true;
    time.textContent = "图片";
    return;
  }
  qs(".player-controls").classList.remove("image-mode");
  toggle.hidden = false;
  stageToggle.hidden = false;
  progress.hidden = false;
  const paused = media.paused;
  toggle.textContent = paused ? "▶" : "Ⅱ";
  toggle.setAttribute("aria-label", paused ? "播放" : "暂停");
  stageToggle.textContent = paused ? "▶" : "Ⅱ";
  const duration = Number.isFinite(media.duration) ? media.duration : 0;
  progress.value = duration ? String((media.currentTime / duration) * 100) : "0";
  time.textContent = `${formatMediaTime(media.currentTime)} / ${formatMediaTime(duration)}`;
}

function fitPlayerToMedia() {
  const media = runtime.playerMedia;
  if (!media) return;
  const sourceWidth = media instanceof HTMLVideoElement ? media.videoWidth : media.naturalWidth;
  const sourceHeight = media instanceof HTMLVideoElement ? media.videoHeight : media.naturalHeight;
  if (!sourceWidth || !sourceHeight) return;
  const ratio = sourceWidth / sourceHeight;
  const maxWidth = Math.min(1080, window.innerWidth * 0.92);
  const maxHeight = Math.max(240, window.innerHeight - 150);
  const width = Math.min(maxWidth, maxHeight * ratio);
  qs(".fullscreen-player").style.width = `${Math.round(width)}px`;
  qs(".fullscreen-stage").style.aspectRatio = `${sourceWidth} / ${sourceHeight}`;
}

async function togglePlayerPlayback() {
  const media = runtime.playerMedia;
  if (!(media instanceof HTMLVideoElement)) return;
  if (media.paused) await media.play();
  else media.pause();
  updatePlayerState();
}

function openPlayer(work = runtime.selectedWork) {
  if (!work) return;
  const modal = qs(".player-modal");
  const stage = qs(".fullscreen-stage");
  releaseMedia(runtime.playerMedia);
  const media = createWorkMedia(work);
  stage.replaceChildren(media, qs(".player-stage-toggle"));
  runtime.playerMedia = media;
  qs(".player-title").textContent = work.filename || `作品 ${String(work.id).slice(0, 8)}`;
  modal.classList.add("open");
  if (media instanceof HTMLVideoElement) {
    media.muted = false;
    media.addEventListener("loadedmetadata", () => {
      fitPlayerToMedia();
      updatePlayerState();
    });
    media.addEventListener("timeupdate", updatePlayerState);
    media.addEventListener("play", updatePlayerState);
    media.addEventListener("pause", updatePlayerState);
    media.addEventListener("ended", updatePlayerState);
  } else {
    media.addEventListener("load", fitPlayerToMedia);
  }
  if ((media instanceof HTMLVideoElement && media.readyState >= 1) || (media instanceof HTMLImageElement && media.complete)) fitPlayerToMedia();
  updatePlayerState();
}

function closePlayer() {
  const media = runtime.playerMedia;
  releaseMedia(media);
  runtime.playerMedia = null;
  qs(".player-modal").classList.remove("open");
  const stageToggle = qs(".player-stage-toggle");
  const stage = qs(".fullscreen-stage");
  stage.style.aspectRatio = "";
  qs(".fullscreen-player").style.width = "";
  stage.replaceChildren(stageToggle);
}

function selectWork(work, card) {
  const unchanged = runtime.selectedWork?.id === work.id;
  runtime.selectedWork = work;
  qsa(".work-card").forEach((item) => item.classList.toggle("selected", item === card));
  const preview = qs(".large-preview");
  if (!unchanged) { thumbnails.release(preview); preview.replaceChildren(createThumbnail(work)); }
  qs(".inspector-title").textContent = work.filename || `作品 ${String(work.id).slice(0, 8)}`;
  qs(".inspector-subtitle").textContent = "双击画面可全屏播放";
  qs('[data-work-detail="id"]').textContent = work.id || "--";
  qs('[data-work-detail="spec"]').textContent = `${work.resolution || "--"} · ${work.duration || "--"} 秒`;
  qs('[data-work-detail="mode"]').textContent = work.mode || "--";
}

function editSelectedWork() {
  const work = runtime.selectedWork;
  if (!work) return;
  qs(".work-prompt").value = work.prompt || "";
  if (work.duration != null) qs(".duration-input").value = work.duration;
  if (work.steps != null) qs(".steps-input").value = work.steps;
  qs(".seed-input").value = work.seed || "";
  showPage("workbench");
  updateSpecs();
}

function bindWorkViewer() {
  const playerModal = qs(".player-modal");
  const promptModal = qs(".prompt-modal");
  const toggle = () => { void togglePlayerPlayback().catch(() => {}); };

  qs(".large-preview").addEventListener("click", () => openPlayer());
  qs(".player-toggle").addEventListener("click", toggle);
  qs(".player-stage-toggle").addEventListener("click", toggle);
  qs(".player-progress").addEventListener("input", (event) => {
    const media = runtime.playerMedia;
    if (!(media instanceof HTMLVideoElement) || !Number.isFinite(media.duration)) return;
    media.currentTime = media.duration * (Number(event.currentTarget.value) / 100);
    updatePlayerState();
  });
  qs('[aria-label="关闭播放器"]').addEventListener("click", closePlayer);
  qs('[aria-label="关闭提示词"]').addEventListener("click", () => promptModal.classList.remove("open"));
  playerModal.addEventListener("click", (event) => { if (event.target === playerModal) closePlayer(); });
  promptModal.addEventListener("click", (event) => { if (event.target === promptModal) promptModal.classList.remove("open"); });

  qs('[data-inspector-action="download"]').addEventListener("click", () => {
    if (runtime.selectedWork) location.href = `${API}${runtime.selectedWork.output}`;
  });
  qs('[data-inspector-action="prompt"]').addEventListener("click", () => {
    if (!runtime.selectedWork) return;
    qs(".prompt-dialog p").textContent = runtime.selectedWork.prompt || "此作品没有可用提示词。";
    promptModal.classList.add("open");
  });
  qs('[data-inspector-action="edit"]').addEventListener("click", editSelectedWork);
  qs('[data-inspector-action="delete"]').addEventListener("click", async () => {
    const work = runtime.selectedWork;
    if (!work || !window.confirm("确定删除这个作品吗？")) return;
    await api(`/api/works/${encodeURIComponent(work.id)}`, { method: "DELETE" });
    clearSelectedWork();
    await loadWorks({ force: true });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (playerModal.classList.contains("open")) closePlayer();
      if (promptModal.classList.contains("open")) promptModal.classList.remove("open");
    }
    if (event.code === "Space" && playerModal.classList.contains("open")) {
      event.preventDefault();
      toggle();
    }
  });
  window.addEventListener("resize", () => {
    if (playerModal.classList.contains("open")) fitPlayerToMedia();
    fitCenterPreview();
  });
}

function clearSelectedWork() {
  runtime.selectedWork = null;
  const preview = qs(".large-preview");
  thumbnails.release(preview);
  preview.textContent = "选择作品查看详情";
  qs(".inspector-title").textContent = "未选择作品";
  for (const field of qsa("[data-work-detail]")) field.textContent = "--";
}

function renderPagination() {
  const page = Math.floor(runtime.worksOffset / runtime.worksViewSize) + 1;
  const pages = pageCount(runtime.worksTotal, runtime.worksViewSize);
  qs(".works-page-info").textContent = `第 ${page} / ${pages} 页 · 共 ${runtime.worksTotal} 个作品`;
  for (const button of qsa("[data-works-page]")) {
    const backwards = ["first", "previous"].includes(button.dataset.worksPage);
    button.disabled = runtime.worksLoading || runtime.worksFailed || (backwards ? page <= 1 : page >= pages);
  }
  qs(".refresh-works").disabled = runtime.worksLoading;
  qs(".works-grid").setAttribute("aria-busy", String(runtime.worksLoading));
}

function bindWorksPagination() {
  qs(".works-start-service").addEventListener("click", async () => {
    await runServiceCommand("start_service", "启动中");
    if (runtime.serviceStatus?.running && !runtime.worksLoading) loadWorks().catch(() => {});
  });
  qs(".works-service-overview").addEventListener("click", () => showPage("overview"));
  qs(".works-page-size").value = String(runtime.worksSize);
  qs(".works-page-size").addEventListener("change", (event) => {
    runtime.worksSize = Number(event.target.value);
    localStorage.setItem("minimax-works-size", String(runtime.worksSize));
    loadWorks({ offset: 0 }).catch(() => {});
  });
  qs(".works-order").addEventListener("change", (event) => {
    runtime.worksOrder = event.target.value;
    loadWorks({ offset: 0 }).catch(() => {});
  });
  let searchTimer;
  qs(".works-search").addEventListener("input", (event) => {
    clearTimeout(searchTimer);
    worksRequest.cancel();
    runtime.worksLoading = false;
    runtime.worksQuery = event.target.value.trim();
    searchTimer = setTimeout(() => loadWorks({ offset: 0 }).catch(() => {}), 250);
  });
  qs(".refresh-works").addEventListener("click", () => loadWorks({ force: true }).catch(() => {}));
  for (const button of qsa("[data-works-page]")) button.addEventListener("click", () => {
    const offsets = { first: 0, previous: Math.max(0, runtime.worksOffset - runtime.worksSize), next: runtime.worksOffset + runtime.worksSize, last: lastOffset(runtime.worksTotal, runtime.worksSize) };
    loadWorks({ offset: offsets[button.dataset.worksPage] }).catch(() => {});
  });
}

async function loadWorks({ offset = runtime.worksTargetOffset, force = false, background = false } = {}) {
  if (background && (runtime.worksLoading || runtime.page !== "works")) return;
  const request = worksRequest.begin();
  const grid = qs(".works-grid");
  const status = qs('[data-page="works"] .subtitle');
  runtime.worksLoading = true;
  runtime.worksTargetOffset = offset;
  runtime.worksFailed = false;
  if (!background) status.textContent = "正在读取作品…";
  renderPagination();
  const size = runtime.worksSize;
  const query = runtime.worksQuery;
  const order = runtime.worksOrder;
  try {
    const params = new URLSearchParams({ offset, limit: size, order, query });
    const signal = AbortSignal.any([request.signal, AbortSignal.timeout(15000)]);
    let data = await api(`/api/works/page?${params}`, { signal });
    if (!request.current()) return;
    if (offset > lastOffset(data.total, size)) {
      offset = lastOffset(data.total, size);
      params.set("offset", offset);
      data = await api(`/api/works/page?${params}`, { signal });
      if (!request.current()) return;
    }
    const changedPage = runtime.worksOffset !== offset || size !== runtime.worksViewSize || query !== runtime.worksViewQuery || order !== runtime.worksViewOrder;
    runtime.worksOffset = offset;
    runtime.worksTargetOffset = offset;
    runtime.worksViewSize = size;
    runtime.worksViewQuery = query;
    runtime.worksViewOrder = order;
    runtime.worksTotal = data.total;
    runtime.worksLoadedAt = Date.now();
    qs(".works-error-actions").hidden = true;
    status.textContent = query ? `找到 ${data.total} 个作品` : `${data.total} 个作品`;
    const signature = JSON.stringify([offset, size, query, order, data.items]);
    if (signature === runtime.worksSignature && !force) return;
    runtime.worksSignature = signature;
    thumbnails.release(grid);
    const fragment = document.createDocumentFragment();
    for (const work of data.items || []) {
      const card = document.createElement("article");
      card.className = "work-card";
      card.dataset.workId = work.id;
      card.tabIndex = 0;
      card.setAttribute("aria-label", `查看 ${work.filename || work.id}`);
      const media = document.createElement("div");
      media.className = "work-image media-target";
      media.append(createThumbnail(work));
      card.addEventListener("click", () => selectWork(work, card));
      card.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && event.target === card) { selectWork(work, card); openPlayer(work); }
      });
      media.addEventListener("dblclick", () => { selectWork(work, card); openPlayer(work); });
      const info = document.createElement("div");
      info.className = "work-info";
      const title = document.createElement("strong");
      title.textContent = work.filename || `作品 ${work.id.slice(0, 8)}`;
      title.title = title.textContent;
      const meta = document.createElement("small");
      meta.textContent = `${work.resolution || "规格未知"} · ${work.duration || "--"} 秒`;
      info.append(title, meta);
      const actions = document.createElement("div");
      actions.className = "work-actions";
      for (const [label, action] of [["下载", "download"], ["复制提示词", "copy"], ["重新编辑", "edit"], ["删除", "delete"]]) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = label;
        button.addEventListener("click", async (event) => {
          event.stopPropagation();
          try {
            if (action === "download") location.href = `${API}/api/jobs/${encodeURIComponent(work.id)}/download`;
            if (action === "copy") { await navigator.clipboard.writeText(work.prompt || ""); button.textContent = "已复制"; }
            if (action === "edit") { selectWork(work, card); editSelectedWork(); }
            if (action === "delete" && window.confirm("确定删除这个作品吗？")) {
              button.disabled = true;
              await api(`/api/works/${encodeURIComponent(work.id)}`, { method: "DELETE" });
              if (runtime.selectedWork?.id === work.id) clearSelectedWork();
              await loadWorks({ force: true });
            }
          } catch (error) { status.textContent = `操作失败：${error.message || error}`; }
          finally { button.disabled = false; }
        });
        actions.append(button);
      }
      card.append(media, info, actions);
      fragment.append(card);
    }
    if (!data.items?.length) {
      const empty = document.createElement("p");
      empty.className = "subtitle works-empty";
      empty.textContent = query ? "没有匹配的作品，请调整搜索条件。" : "还没有作品，完成生成后会显示在这里。";
      fragment.append(empty);
    }
    grid.replaceChildren(fragment);
    if (runtime.selectedWork) {
      const selected = data.items.find((work) => work.id === runtime.selectedWork.id);
      const selectedCard = [...grid.children].find((card) => card.dataset.workId === runtime.selectedWork.id);
      if (selected && selectedCard) selectWork(selected, selectedCard);
      else clearSelectedWork();
    }
    if (changedPage) qs('[data-page="works"]').scrollTop = 0;
  } catch (error) {
    if (!request.current()) return;
    runtime.worksFailed = true;
    let service = runtime.serviceStatus;
    if (!error.status) service = await invoke("service_status").catch(() => service);
    if (!request.current()) return;
    status.textContent = worksFailure(error, service);
    qs(".works-error-actions").hidden = false;
    qs(".works-start-service").hidden = Boolean(error.status) || service?.running !== false;
    if (!runtime.worksSignature) qs(".works-empty").textContent = "作品将在服务连接后显示。";
    throw error;
  } finally {
    if (request.current()) { runtime.worksLoading = false; renderPagination(); }
  }
}

function renderOverview(service, apiStatus = null, resources = null) {
    const wasRunning = Boolean(runtime.serviceStatus?.running);
    runtime.serviceStatus = service;
    runtime.apiStatus = apiStatus;
    runtime.resources = resources;
    const running = Boolean(service?.running);
    const ready = Boolean(running && (apiStatus?.ready || runtime.settings?.prestart_comfyui === false));
    qs(".start-service").textContent = running ? "运行中" : "启动服务";
    qs(".start-service").disabled = runtime.serviceCommandRunning || running;
    qs(".stop-service").disabled = runtime.serviceCommandRunning || !running;
    qs(".restart-service").disabled = runtime.serviceCommandRunning || !running;
    const serviceLabel = ready ? "本地服务正常" : running ? "服务启动中" : "服务已停止";
    qs(".titlebar .status").innerHTML = `<i class="dot"></i>${serviceLabel} · 127.0.0.1:7860`;
    qs(".service-panel .badge").textContent = ready ? "运行正常" : running ? "启动中" : "已停止";
    qs(".settings-service-state").textContent = ready ? "服务正常" : running ? "启动中" : "已停止";
    qs(".about-service-state").textContent = running ? "已连接" : "未连接";
    qs(".about-backend-state").textContent = ready ? "正常" : running ? "启动中" : "未连接";
    qs(".mini-status").setAttribute("aria-label", ready ? "服务运行正常" : running ? "服务启动中" : "服务已停止");
    qs(".mini-status").title = ready ? "服务运行正常" : running ? "服务启动中" : "服务已停止";
    qs(".hero-status strong").textContent = ready ? "MiniMax H3 已就绪" : running ? "正在启动 MiniMax H3" : "MiniMax H3 已停止";
    qs(".hero-status p").textContent = service?.message || "服务未运行";
    const metrics = qsa(".metric strong");
    const gpu = resources?.gpu?.[0];
    metrics[0].textContent = gpu ? `${gpu.memory_used_gb} / ${gpu.memory_total_gb} GB` : "-";
    metrics[1].textContent = resources?.memory ? `${resources.memory.used_gb} / ${resources.memory.total_gb} GB` : "-";
    metrics[3].textContent = `${apiStatus?.works_count ?? 0}`;
    const runningJobs = Number(apiStatus?.queue?.running_count || 0);
    const queued = Number(apiStatus?.queue?.queued_count || 0);
    qs(".queue .badge").textContent = runningJobs ? "生成中" : queued ? "排队中" : "空闲";
    qs(".queue-main strong").textContent = runningJobs ? "运行中" : "空闲";
    qs(".queue-main span").textContent = `队列 ${queued}`;
    if (running && !wasRunning) {
      runtime.tasksLoadedAt = 0;
      Promise.allSettled([runtime.page === "works" ? loadWorks() : Promise.resolve(), loadTasks(), loadTodayCompleted(), loadConfig()]);
    }
}

async function refreshOverview() {
  if (runtime.overviewRefreshInFlight || runtime.serviceCommandRunning) return;
  const generation = runtime.overviewGeneration;
  runtime.overviewRefreshInFlight = true;
  try {
    const service = await invoke("service_status");
    let apiStatus = null;
    let resources = runtime.resources;
    if (service.running) {
      [apiStatus, resources] = await Promise.all([
        api("/api/status"),
        runtime.page === "overview" ? api("/api/resources", { signal: AbortSignal.timeout(5000) }).catch(() => runtime.resources) : Promise.resolve(resources),
      ]);
    }
    if (generation === runtime.overviewGeneration && !runtime.serviceCommandRunning) {
      renderOverview(service, apiStatus, resources);
    }
  } catch (error) {
    qs(".titlebar .status").innerHTML = `<i class="dot"></i>服务连接中 · ${error}`;
  } finally {
    runtime.overviewRefreshInFlight = false;
  }
}

async function runServiceCommand(command, pendingLabel) {
  if (runtime.serviceCommandRunning) return;
  runtime.serviceCommandRunning = true;
  runtime.overviewGeneration += 1;
  const controls = qsa(".service-control-actions button");
  const worksStart = qs(".works-start-service");
  worksStart.disabled = true;
  worksStart.textContent = "启动中…";
  controls.forEach((button) => { button.disabled = true; });
  if (pendingLabel) qs(".start-service").textContent = pendingLabel;
  try {
    const result = await invoke(command);
    renderOverview(result.status);
  } catch (error) {
    qs(".hero-status p").textContent = String(error);
    if (runtime.page === "works") qs('[data-page="works"] .subtitle').textContent = `服务操作失败：${error}`;
  } finally {
    runtime.serviceCommandRunning = false;
    worksStart.disabled = false;
    worksStart.textContent = "启动服务";
    await refreshOverview();
    if (runtime.serviceStatus) renderOverview(runtime.serviceStatus, runtime.apiStatus, runtime.resources);
  }
}

function bindDesktopCommands() {
  const serviceButtons = qsa(".service-panel button");
  intercept(qs(".start-service"), () => runServiceCommand("start_service", "启动中"));
  intercept(qs(".stop-service"), () => runServiceCommand("stop_service"));
  intercept(qs(".restart-service"), () => runServiceCommand("restart_service"));
  intercept(serviceButtons.find((button) => button.textContent.includes("画布")), () => invoke("open_canvas"));
  intercept(serviceButtons.find((button) => button.textContent.includes("日志")), () => invoke("open_service_log"));
  intercept(serviceButtons.find((button) => button.textContent.includes("缓存")), () => invoke("free_backend_cache").then(refreshOverview));
}

function setToggleState(toggle, enabled) {
  toggle.classList.toggle("off", !enabled);
  toggle.setAttribute("aria-pressed", String(enabled));
}

function renderPerformanceSettings(settings) {
  runtime.settings = settings;
  qs(".performance-acceleration").value = settings.acceleration_mode;
  qs(".performance-default-steps").value = String(settings.default_steps);
  qs(".performance-vram-reserve").value = String(settings.vram_reserve_gb);
  qs(".performance-nsfw-profile").value = settings.nsfw_profile;
  setToggleState(qs(".performance-preflight"), settings.preflight_enabled);
  setToggleState(qs(".performance-free-cache"), settings.free_gpu_cache_after_task);
  setToggleState(qs(".performance-nsfw"), settings.nsfw_enabled);
  const turbo = settings.acceleration_mode.startsWith("turbo");
  qs(".steps-input").disabled = turbo;
  qs(".steps-input").value = turbo ? 8 : settings.default_steps;
  qs(".performance-settings-state").textContent = "已保存";
  renderGeneralSettings(settings);
}

function renderGeneralSettings(settings) {
  setToggleState(qs(".service-prestart-comfy"), settings.prestart_comfyui);
  setToggleState(qs(".window-f11"), settings.f11_fullscreen_enabled);
  setToggleState(qs(".appearance-reduce-motion"), settings.reduce_motion);
  qs(".window-close-behavior").value = settings.close_behavior;
  root.classList.toggle("reduce-motion", settings.reduce_motion);
}

async function loadPerformanceSettings() {
  try {
    renderPerformanceSettings(await invoke("get_panel_settings"));
  } catch (error) {
    qs(".performance-settings-state").textContent = "读取失败";
  }
}

async function savePerformanceSetting(control, command, args) {
  control.disabled = true;
  qs(".performance-settings-state").textContent = "保存中";
  try {
    renderPerformanceSettings(await invoke(command, args));
  } catch (error) {
    qs(".performance-settings-state").textContent = "保存失败";
    await loadPerformanceSettings();
  } finally {
    control.disabled = false;
  }
}

function bindPerformanceSettings() {
  const acceleration = qs(".performance-acceleration");
  const steps = qs(".performance-default-steps");
  const preflight = qs(".performance-preflight");
  const vram = qs(".performance-vram-reserve");
  const freeCache = qs(".performance-free-cache");
  const nsfw = qs(".performance-nsfw");
  const profile = qs(".performance-nsfw-profile");
  acceleration.addEventListener("change", () => savePerformanceSetting(acceleration, "set_acceleration_mode", { mode: acceleration.value }));
  steps.addEventListener("change", () => savePerformanceSetting(steps, "set_default_steps", { steps: Number(steps.value) }));
  preflight.addEventListener("click", () => savePerformanceSetting(preflight, "set_preflight_enabled", { enabled: preflight.classList.contains("off") }));
  vram.addEventListener("change", () => savePerformanceSetting(vram, "set_vram_reserve", { reserveGb: Number(vram.value) }));
  freeCache.addEventListener("click", () => savePerformanceSetting(freeCache, "set_free_gpu_cache_after_task", { enabled: freeCache.classList.contains("off") }));
  nsfw.addEventListener("click", () => savePerformanceSetting(nsfw, "set_nsfw_enabled", { enabled: nsfw.classList.contains("off") }));
  profile.addEventListener("change", () => savePerformanceSetting(profile, "set_nsfw_profile", { profile: profile.value }));
}

async function saveGeneralSetting(control, command, args) {
  control.disabled = true;
  try {
    renderPerformanceSettings(await invoke(command, args));
  } catch (error) {
    qs(".performance-settings-state").textContent = "保存失败";
    await loadPerformanceSettings();
  } finally {
    control.disabled = false;
  }
}

async function loadStorageSettings() {
  try {
    const [paths, cache] = await Promise.all([invoke("storage_paths"), invoke("reference_image_cache_status")]);
    qs(".storage-output-path").textContent = paths.output;
    qs(".storage-database-path").textContent = paths.database;
    const stale = cache.buckets?.find((bucket) => bucket.id === "h3-refs-stale");
    const copy = qs(".storage-clear-refs").parentElement.querySelector("small");
    if (stale && copy) copy.textContent = `${stale.file_count} 个未引用文件，可释放 ${formatBytes(stale.size_bytes)}`;
    qs('[data-setting-pane="storage"] .settings-pane-head .subtitle').textContent = "已读取存储状态";
  } catch (error) {
    qs('[data-setting-pane="storage"] .settings-pane-head .subtitle').textContent = "读取失败";
  }
}

function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024) return `${value} B`;
  if (value < 1024 ** 2) return `${(value / 1024).toFixed(1)} KB`;
  if (value < 1024 ** 3) return `${(value / 1024 ** 2).toFixed(1)} MB`;
  return `${(value / 1024 ** 3).toFixed(2)} GB`;
}

function bindRemainingSettings() {
  const prestart = qs(".service-prestart-comfy");
  const closeBehavior = qs(".window-close-behavior");
  const f11 = qs(".window-f11");
  const reduceMotion = qs(".appearance-reduce-motion");
  prestart.addEventListener("click", () => saveGeneralSetting(prestart, "set_prestart_comfyui", { enabled: prestart.classList.contains("off") }));
  closeBehavior.addEventListener("change", () => saveGeneralSetting(closeBehavior, "set_close_behavior", { behavior: closeBehavior.value }));
  f11.addEventListener("click", () => saveGeneralSetting(f11, "set_f11_fullscreen_enabled", { enabled: f11.classList.contains("off") }));
  reduceMotion.addEventListener("click", () => saveGeneralSetting(reduceMotion, "set_reduce_motion", { enabled: reduceMotion.classList.contains("off") }));

  qs(".service-copy-address").addEventListener("click", () => navigator.clipboard.writeText(API));
  qs(".settings-stop-service").addEventListener("click", () => runServiceCommand("stop_service"));
  qs(".settings-restart-service").addEventListener("click", () => runServiceCommand("restart_service"));
  qs(".settings-diagnose-service").addEventListener("click", refreshOverview);
  qs(".settings-open-canvas").addEventListener("click", () => invoke("open_canvas").catch((error) => { qs(".settings-service-state").textContent = String(error); }));
  qs(".settings-view-addresses").addEventListener("click", async () => {
    const addresses = await invoke("copyable_addresses");
    window.alert(addresses.join("\n"));
  });

  qs(".storage-open-output").addEventListener("click", () => invoke("open_generated_directory"));
  qs(".storage-open-data").addEventListener("click", () => invoke("open_data_directory"));
  qs(".storage-clear-refs").addEventListener("click", async () => {
    if (!window.confirm("仅删除没有被作品或任务引用的参考图片，是否继续？")) return;
    await invoke("clear_reference_image_cache");
    await loadStorageSettings();
  });
  qs(".storage-free-backend").addEventListener("click", () => invoke("free_backend_cache").then(refreshOverview));
  qs(".about-open-log").addEventListener("click", () => invoke("open_service_log"));

  document.addEventListener("keydown", async (event) => {
    if (event.key !== "F11" || !runtime.settings?.f11_fullscreen_enabled) return;
    event.preventDefault();
    const appWindow = window.__TAURI__.window.getCurrentWindow();
    await appWindow.setFullscreen(!(await appWindow.isFullscreen()));
  });
}

const ASSISTANT_STORAGE_KEY = "minimax-assistant-provider";

function assistantElements() {
  const card = qs(".provider-card");
  return {
    card,
    name: card?.querySelector(".provider-config-name"),
    baseUrl: card?.querySelector(".provider-base-url"),
    apiKey: card?.querySelector(".provider-api-key"),
    apiType: card?.querySelector(".api-type"),
    autoModels: card?.querySelector(".auto-models"),
    state: card?.querySelector(".provider-state"),
    preview: card?.querySelector(".url-preview"),
    models: card?.querySelector(".model-options"),
    defaultModel: card?.querySelector(".provider-default-model"),
    toggle: card?.querySelector(".toggle"),
    collapse: card?.querySelector(".provider-collapse"),
  };
}

function setAssistantCardCollapsed(collapsed) {
  const els = assistantElements();
  els.card.classList.toggle("collapsed", collapsed);
  els.collapse.setAttribute("aria-expanded", String(!collapsed));
  els.collapse.setAttribute("aria-label", collapsed ? "展开 API 配置" : "收起 API 配置");
}

function normalizedAssistantUrl(raw) {
  let value = raw.trim().replace(/\/+$/, "");
  if (!value) return "";
  if (!/^https?:\/\//i.test(value)) value = `http://${value}`;
  value = value.replace(/\/(responses|chat\/completions|models)$/i, "");
  if (!/\/v1$/i.test(value)) value += "/v1";
  return value;
}

function renderAssistantModels(modelIds, selected = "") {
  const els = assistantElements();
  els.models.innerHTML = "";
  els.defaultModel.innerHTML = "";
  if (!modelIds.length) {
    els.models.innerHTML = '<span class="subtitle">接口未返回可用模型</span>';
    els.defaultModel.add(new Option("未选择模型", ""));
    return;
  }
  for (const id of modelIds) {
    const label = document.createElement("label");
    label.className = "model-option";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = true;
    checkbox.value = id;
    label.append(checkbox, document.createTextNode(id));
    els.models.append(label);
    els.defaultModel.add(new Option(id, id));
  }
  els.defaultModel.value = modelIds.includes(selected) ? selected : modelIds[0];
}

async function runAssistantRequest(command, button) {
  const els = assistantElements();
  const request = { baseUrl: els.baseUrl.value, apiKey: els.apiKey.value };
  button.disabled = true;
  const original = button.textContent;
  button.textContent = command === "fetch_assistant_models" ? "获取中..." : "测试中...";
  els.state.textContent = "正在连接接口";
  try {
    const result = await invoke(command, { request });
    els.baseUrl.value = result.normalizedBaseUrl;
    els.preview.textContent = `${result.normalizedBaseUrl}/models`;
    renderAssistantModels(result.models, els.defaultModel.value);
    els.state.textContent = result.models.length ? `已获取 ${result.models.length} 个模型` : result.message;
    qs(".assistant-global-state").textContent = "可用";
    return result;
  } catch (error) {
    els.state.textContent = String(error);
    qs(".assistant-global-state").textContent = "连接失败";
    throw error;
  } finally {
    button.disabled = false;
    button.textContent = original;
  }
}

function bindAssistantSettings() {
  const els = assistantElements();
  if (!els.card) return;
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem(ASSISTANT_STORAGE_KEY) || "null"); } catch { localStorage.removeItem(ASSISTANT_STORAGE_KEY); }
  if (saved) {
    els.name.value = saved.name || "";
    els.baseUrl.value = saved.baseUrl || "";
    els.apiType.value = saved.apiType || "OpenAI Responses API";
    els.autoModels.checked = saved.autoModels !== false;
    els.toggle.classList.toggle("off", saved.enabled === false);
    els.providerEnabled = saved.enabled !== false;
    renderAssistantModels(saved.models || [], saved.defaultModel || "");
    els.state.textContent = "已加载本机配置";
    qs(".provider-name").textContent = saved.name || "AI 接口";
    qs(".assistant-global-state").textContent = saved.enabled === false ? "已停用" : "已配置";
    setAssistantCardCollapsed(true);
  }
  const updatePreview = () => {
    const value = normalizedAssistantUrl(els.baseUrl.value);
    els.preview.textContent = value ? `${value}/models` : "请输入服务地址";
  };
  els.baseUrl.addEventListener("input", updatePreview);
  updatePreview();
  els.toggle.addEventListener("click", () => {
    els.providerEnabled = els.toggle.classList.contains("off");
    els.toggle.classList.toggle("off", !els.providerEnabled);
  });
  els.collapse.addEventListener("click", () => setAssistantCardCollapsed(!els.card.classList.contains("collapsed")));
  qs(".add-provider").addEventListener("click", () => {
    setAssistantCardCollapsed(false);
    els.name.focus();
  });
  qs(".fetch-models").addEventListener("click", () => runAssistantRequest("fetch_assistant_models", qs(".fetch-models")).catch(() => {}));
  qs(".test-provider").addEventListener("click", () => runAssistantRequest("test_assistant_connection", qs(".test-provider")).catch(() => {}));
  qs(".save-provider").addEventListener("click", async () => {
    if (!els.baseUrl.value.trim()) { els.state.textContent = "请填写服务地址"; return; }
    if (qs(".auto-models").checked) {
      try { await runAssistantRequest("fetch_assistant_models", qs(".save-provider")); } catch { return; }
    }
    const models = [...els.models.querySelectorAll('input[type="checkbox"]:checked')].map((input) => input.value);
    const savedProvider = { name: els.name.value.trim(), apiType: els.apiType.value, baseUrl: normalizedAssistantUrl(els.baseUrl.value), autoModels: els.autoModels.checked, enabled: els.providerEnabled !== false, models, defaultModel: els.defaultModel.value };
    localStorage.setItem(ASSISTANT_STORAGE_KEY, JSON.stringify(savedProvider));
    els.name.value = savedProvider.name;
    els.baseUrl.value = savedProvider.baseUrl;
    qs(".provider-name").textContent = savedProvider.name || "AI 接口";
    els.state.textContent = "配置已保存";
    qs(".assistant-global-state").textContent = savedProvider.enabled ? "已配置" : "已停用";
    setAssistantCardCollapsed(true);
  });
  qs(".delete-provider").addEventListener("click", () => {
    localStorage.removeItem(ASSISTANT_STORAGE_KEY);
    els.name.value = ""; els.baseUrl.value = ""; els.apiKey.value = "";
    renderAssistantModels([]); updatePreview();
    els.state.textContent = "请填写并保存 API 配置";
    qs(".provider-name").textContent = "未配置接口";
    qs(".assistant-global-state").textContent = "未配置";
    setAssistantCardCollapsed(false);
  });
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
bindWorksPagination();
bindInterface();
bindPerformanceSettings();
bindRemainingSettings();
bindAssistantSettings();
bindWorkViewer();
Promise.allSettled([loadPerformanceSettings().then(loadConfig), refreshOverview()]);
const overviewPoller = createPoller(refreshOverview, () => runtime.page === "overview" ? 5000 : 15000);
const tasksPoller = createPoller(() => runtime.serviceStatus?.running ? loadTasks() : Promise.resolve(), () => runtime.activeJobIds.size ? 3000 : 15000);
const worksPoller = createPoller(() => loadWorks({ background: true }), () => 30000, () => !document.hidden && runtime.page === "works" && Boolean(runtime.serviceStatus?.running));
const statsPoller = createPoller(loadTodayCompleted, () => 60000, () => !document.hidden && runtime.page === "overview" && Boolean(runtime.serviceStatus?.running));
const pollers = [overviewPoller, tasksPoller, worksPoller, statsPoller];
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { pollers.forEach((poller) => poller.pause()); qs(".preview-media").pause(); closePlayer(); }
  else pollers.forEach((poller) => poller.wake());
});
qsa(".dock button[data-target], .goto-workbench, .goto-works, .goto-settings").forEach((button) => button.addEventListener("click", () => { overviewPoller.wake(); worksPoller.wake(); statsPoller.wake(); }));
pollers.forEach((poller) => poller.wake());
