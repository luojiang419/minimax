const API = "http://127.0.0.1:7860";
const $ = (selector) => document.querySelector(selector);
const invoke = window.__TAURI__.core.invoke;
const state = { mode: "references", assets: [], currentJob: localStorage.getItem("minimax-current-job") || "", timer: null, config: null };
let startupAttempted = false;

function frameLength(duration) {
  const base = Math.max(5, Math.round(Number(duration) * 24));
  return base + ((5 - (base % 17)) % 17);
}

async function api(path, options = {}) {
  const response = await fetch(`${API}${path}`, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `请求失败 (${response.status})`);
  return data;
}

function setMode(mode) {
  state.mode = mode;
  document.querySelectorAll("[data-generate-mode]").forEach((button) => button.classList.toggle("active", button.dataset.generateMode === mode));
  $("#referenceAssets").hidden = mode !== "references";
  $("#keyframeAssets").hidden = mode !== "keyframes";
  $("#modeSummary").textContent = mode === "references" ? "多参考素材" : "首尾帧";
}

function renderAssets() {
  const queue = $("#assetQueue");
  queue.innerHTML = "";
  let picture = 0;
  let video = 0;
  state.assets.forEach((asset, index) => {
    const card = document.createElement("div");
    card.className = "asset-card";
    card.draggable = true;
    card.dataset.index = String(index);
    const media = document.createElement(asset.kind === "image" ? "img" : "video");
    media.src = asset.url;
    if (asset.kind === "video") media.muted = true;
    const label = document.createElement("b");
    label.textContent = asset.kind === "image" ? `Picture ${++picture}` : `Video ${++video}`;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "×";
    remove.title = `移除 ${asset.file.name}`;
    remove.addEventListener("click", () => removeAsset(index));
    card.addEventListener("dragstart", () => card.classList.add("dragging"));
    card.addEventListener("dragend", () => card.classList.remove("dragging"));
    card.addEventListener("dragover", (event) => event.preventDefault());
    card.addEventListener("drop", (event) => {
      event.preventDefault();
      const from = Number(queue.querySelector(".dragging")?.dataset.index);
      if (!Number.isInteger(from) || from === index) return;
      const [moved] = state.assets.splice(from, 1);
      state.assets.splice(index, 0, moved);
      renderAssets();
    });
    card.append(media, label, remove);
    queue.append(card);
  });
  $("#assetCount").textContent = `图片 ${picture}/9 · 视频 ${video}/3`;
}

function removeAsset(index) {
  URL.revokeObjectURL(state.assets[index].url);
  state.assets.splice(index, 1);
  renderAssets();
}

function addAssets(files) {
  let images = state.assets.filter((item) => item.kind === "image").length;
  let videos = state.assets.length - images;
  for (const file of files) {
    const kind = file.type.startsWith("video/") || /\.(mp4|mov)$/i.test(file.name) ? "video" : "image";
    if ((kind === "image" && images >= 9) || (kind === "video" && videos >= 3)) continue;
    state.assets.push({ id: crypto.randomUUID(), file, kind, url: URL.createObjectURL(file) });
    kind === "image" ? images++ : videos++;
  }
  renderAssets();
}

function updateSpecs() {
  $("#frameCount").textContent = `${frameLength($("#durationDesktop").value)} 帧 · 自动对齐`;
  const turbo = state.config?.acceleration_mode?.startsWith("turbo");
  $("#stepsDesktop").disabled = Boolean(turbo);
  if (turbo) $("#stepsDesktop").value = "8";
}

function showOutput(title, detail, output = "") {
  $("#outputState").hidden = Boolean(output);
  $("#outputState strong").textContent = title;
  $("#outputState span").textContent = detail || "";
  $("#outputVideo").hidden = !output;
  $("#outputDownload").hidden = !output;
  if (output) {
    const url = `${API}${output}`;
    $("#outputVideo").src = url;
    $("#outputDownload").href = url;
    $("#outputDownload").download = "";
  }
}

async function submit() {
  const prompt = $("#promptDesktop").value.trim();
  if (!prompt) return showOutput("无法提交", "请输入提示词");
  if (state.mode === "references" && !state.assets.length) return showOutput("无法提交", "多参考模式至少添加一项素材");
  try {
    const preflight = await api("/api/preflight");
    $("#preflightSummary").textContent = preflight.summary;
    if (!preflight.ok && !window.confirm(`${preflight.summary}\n\n仍要继续提交吗？`)) return;
  } catch (error) {
    return showOutput("资源检查失败", error.message);
  }
  const body = new FormData();
  body.append("mode", state.mode);
  body.append("prompt", prompt);
  body.append("resolution", $("#resolutionDesktop").value);
  body.append("duration", $("#durationDesktop").value);
  body.append("steps", $("#stepsDesktop").value);
  body.append("seed", $("#seedDesktop").value.trim());
  if (state.mode === "references") {
    state.assets.forEach((asset) => body.append(asset.kind === "image" ? "reference_images" : "reference_videos", asset.file));
  } else {
    const first = $("#firstFrameDesktop").files[0];
    const last = $("#lastFrameDesktop").files[0];
    if (first) body.append("first_frame", first);
    if (last) body.append("last_frame", last);
  }
  $("#generateDesktop").disabled = true;
  showOutput("正在提交", "正在上传素材并创建任务");
  try {
    const job = await api("/api/generate-upload", { method: "POST", body });
    state.currentJob = job.id;
    localStorage.setItem("minimax-current-job", job.id);
    showOutput("任务已排队", `任务 ${job.id.slice(0, 8)}`);
    await loadTasks();
    startPolling();
  } catch (error) {
    showOutput("提交失败", error.message);
  } finally {
    $("#generateDesktop").disabled = false;
  }
}

function startPolling() {
  clearInterval(state.timer);
  pollCurrent();
  state.timer = setInterval(pollCurrent, 1500);
}

async function pollCurrent() {
  if (!state.currentJob) return;
  try {
    const job = await api(`/api/jobs/${state.currentJob}`);
    if (job.status === "done") {
      clearInterval(state.timer);
      localStorage.removeItem("minimax-current-job");
      showOutput("生成完成", "视频已保存到作品管理", job.output);
    } else if (["failed", "cancelled"].includes(job.status)) {
      clearInterval(state.timer);
      localStorage.removeItem("minimax-current-job");
      showOutput(job.status === "cancelled" ? "任务已取消" : "生成失败", job.error || job.message || "");
    } else {
      showOutput(job.status === "running" ? "正在生成" : "任务排队中", job.queue_position ? `队列位置 ${job.queue_position}` : `任务 ${job.id.slice(0, 8)}`);
    }
    await loadTasks();
  } catch (error) {
    showOutput("状态读取失败", error.message);
  }
}

async function cancelJob(id, button) {
  button.disabled = true;
  try {
    await api(`/api/jobs/${id}`, { method: "DELETE" });
    if (state.currentJob === id) {
      localStorage.removeItem("minimax-current-job");
      showOutput("任务已取消", "服务端已确认取消");
    }
    await loadTasks();
  } catch (error) {
    $("#workbenchStatus").textContent = error.message;
    button.disabled = false;
  }
}

async function loadTasks() {
  try {
    const data = await api("/api/job-history?limit=100&order=desc");
    const list = $("#taskList");
    list.innerHTML = "";
    for (const job of data.items || []) {
      const card = document.createElement("article");
      card.className = "task-card";
      const copy = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = job.name || `任务 ${job.id.slice(0, 8)}`;
      const meta = document.createElement("small");
      meta.textContent = `${job.mode === "references" ? "多参考" : "首尾帧"} · ${job.resolution || "-"} · ${job.duration || "-"}秒 · ${job.steps || "-"} Steps`;
      copy.append(title, meta);
      const action = document.createElement("button");
      action.className = "task-action";
      if (["queued", "running"].includes(job.status)) {
        action.classList.add("cancel");
        action.textContent = "×";
        action.title = "取消任务";
        action.addEventListener("click", () => cancelJob(job.id, action));
      } else {
        action.textContent = job.status === "done" ? "✓" : "!";
        action.disabled = true;
      }
      card.append(copy, action);
      list.append(card);
    }
    if (!list.children.length) list.innerHTML = '<span class="muted">暂无任务</span>';
  } catch (error) {
    $("#taskList").textContent = error.message;
  }
}

async function loadConfig() {
  try {
    state.config = await api("/api/config");
    const select = $("#resolutionDesktop");
    select.innerHTML = "";
    state.config.resolutions.forEach((value) => select.add(new Option(value, value)));
    select.value = state.config.defaults.resolution;
    $("#durationDesktop").value = state.config.defaults.duration;
    $("#stepsDesktop").value = state.config.defaults.steps;
    $("#engineSummary").textContent = `${state.config.acceleration_mode} · 24 FPS · 输出帧数自动对齐`;
    $("#workbenchStatus").textContent = "生成配置已同步";
    updateSpecs();
    const preflight = await api("/api/preflight");
    $("#preflightSummary").textContent = preflight.summary;
    await loadTasks();
    if (state.currentJob) startPolling();
  } catch (error) {
    if (!startupAttempted) {
      startupAttempted = true;
      $("#workbenchStatus").textContent = "正在自动启动本地生成服务...";
      try {
        await invoke("start_service");
        return loadConfig();
      } catch (startupError) {
        $("#workbenchStatus").textContent = `服务启动失败：${startupError}`;
        return;
      }
    }
    $("#workbenchStatus").textContent = `服务未连接：${error.message}`;
  }
}

document.querySelectorAll("[data-generate-mode]").forEach((button) => button.addEventListener("click", () => setMode(button.dataset.generateMode)));
document.querySelectorAll("[data-workbench-tab]").forEach((button) => button.addEventListener("click", () => {
  document.querySelectorAll("[data-workbench-tab]").forEach((item) => item.classList.toggle("active", item === button));
  $("#paramsPane").classList.toggle("active", button.dataset.workbenchTab === "params");
  $("#tasksPane").classList.toggle("active", button.dataset.workbenchTab === "tasks");
  if (button.dataset.workbenchTab === "tasks") loadTasks();
}));
$("#addAssetsBtn").addEventListener("click", () => $("#assetFiles").click());
$("#assetFiles").addEventListener("change", (event) => { addAssets(event.target.files); event.target.value = ""; });
$("#durationDesktop").addEventListener("input", updateSpecs);
$("#generateDesktop").addEventListener("click", submit);
window.addEventListener("focus", () => state.config ? loadTasks() : loadConfig());
setMode("references");
loadConfig();
setInterval(loadTasks, 3000);
