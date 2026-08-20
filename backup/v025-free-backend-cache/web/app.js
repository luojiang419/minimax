const statusText = document.querySelector("#statusText");
const jobText = document.querySelector("#jobText");
const promptInput = document.querySelector("#prompt");
const resolutionInput = document.querySelector("#resolution");
const durationInput = document.querySelector("#duration");
const stepsInput = document.querySelector("#steps");
const seedInput = document.querySelector("#seed");
const firstFrameInput = document.querySelector("#firstFrame");
const lastFrameInput = document.querySelector("#lastFrame");
const firstUploadBox = document.querySelector("#firstUploadBox");
const lastUploadBox = document.querySelector("#lastUploadBox");
const firstRemove = document.querySelector("#firstRemove");
const lastRemove = document.querySelector("#lastRemove");
const firstPreview = document.querySelector("#firstPreview");
const lastPreview = document.querySelector("#lastPreview");
const modeTabs = document.querySelectorAll("[data-mode]");
const keyframePanel = document.querySelector("#keyframePanel");
const referencePanel = document.querySelector("#referencePanel");
const referenceGrid = document.querySelector("#referenceGrid");
const addReferenceButton = document.querySelector("#addReference");
const referenceHint = document.querySelector("#referenceHint");
const generateButton = document.querySelector("#generate");
const refreshButton = document.querySelector("#refreshStatus");
const refreshWorksButton = document.querySelector("#refreshWorks");
const video = document.querySelector("#video");
const emptyState = document.querySelector("#emptyState");
const waitingState = document.querySelector("#waitingState");
const stageStatus = document.querySelector("#stageStatus");
const waitTipText = document.querySelector("#waitTipText");
const download = document.querySelector("#download");
const timerText = document.querySelector("#timerText");
const comfortText = document.querySelector("#comfortText");
const works = document.querySelector("#works");
const resourceUpdated = document.querySelector("#resourceUpdated");
const cpuUsage = document.querySelector("#cpuUsage");
const memoryUsage = document.querySelector("#memoryUsage");
const diskUsage = document.querySelector("#diskUsage");
const gpuUsage = document.querySelector("#gpuUsage");
const workMenuLayer = document.querySelector("#workMenuLayer");

let activeTimer = null;
let waitHintTimer = null;
let waitHintIndex = 0;
let resourceTimer = null;
let resourceRequestInFlight = false;
let worksRequestInFlight = false;
let worksRenderSignature = "";
let latestSubmitToken = 0;
let followedJobId = "";
const pollingJobIds = new Set();
let activeMode = "keyframes";
const referenceSlots = [];
const RESOURCE_REFRESH_MS = 1000;
const WAIT_HINTS = [
  "正在等待 H3 接手任务，页面保持打开即可。",
  "低显存模式会分段加载模型，等待计时会持续更新。",
  "排队任务会自动开始，不需要重复点击生成。",
  "生成完成后会自动出现在输出面板和作品管理里。",
];

async function loadConfig() {
  const res = await fetch("/api/config");
  const data = await res.json();
  resolutionInput.innerHTML = "";
  data.resolutions.forEach((name) => {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    resolutionInput.appendChild(option);
  });
  resolutionInput.value = data.defaults.resolution;
  durationInput.value = data.defaults.duration;
  stepsInput.value = data.defaults.steps;
}

async function refreshStatus() {
  statusText.textContent = "正在检测本地后端...";
  try {
    const res = await fetch("/api/status");
    const data = await res.json();
    if (data.ready && data.h3_nodes.ok) {
      statusText.textContent = "H3 后端已就绪";
    } else {
      statusText.textContent = `未就绪：${data.h3_nodes.missing.join("，")}`;
    }
  } catch (err) {
    statusText.textContent = `检测失败：${err.message}`;
  }
}

async function startGenerate() {
  const submitToken = ++latestSubmitToken;
  const validationError = validateBeforeSubmit();
  if (validationError) {
    jobText.textContent = validationError;
    showOutputMessage(validationError, "请补齐必填内容后再提交。");
    stopTimer();
    return;
  }
  const canSubmit = await confirmPreflightRisk(submitToken);
  if (!canSubmit) return;

  jobText.textContent = "正在提交新任务...";
  showWaitingState({ status: "queued", message: "正在提交新任务，已有任务会继续排队" });
  startTimer(Date.now() / 1000);

  try {
    const body = new FormData();
    body.append("mode", activeMode);
    body.append("prompt", promptInput.value);
    body.append("resolution", resolutionInput.value);
    body.append("duration", durationInput.value);
    body.append("steps", stepsInput.value);
    body.append("seed", seedInput.value.trim());
    if (activeMode === "references") {
      referenceSlots.forEach((slot) => {
        if (slot.file) body.append("reference_images", slot.file);
      });
    } else {
      if (firstFrameInput.files[0]) body.append("first_frame", firstFrameInput.files[0]);
      if (lastFrameInput.files[0]) body.append("last_frame", lastFrameInput.files[0]);
    }

    const res = await fetch("/api/generate-upload", { method: "POST", body });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "提交失败");
    if (submitToken === latestSubmitToken) {
      followedJobId = data.id;
      startTimer(data.created_at);
      showWaitingState(data);
    }
    loadWorks({ force: true });
    startJobPolling(data.id);
  } catch (err) {
    if (submitToken === latestSubmitToken) {
      jobText.textContent = err.message;
      showOutputMessage(`任务提交失败：${err.message}`, "提交没有进入生成队列，请按提示修正后重试。");
      stopTimer();
    }
  }
}

async function confirmPreflightRisk(submitToken) {
  jobText.textContent = "正在预检系统资源...";
  try {
    const res = await fetch("/api/preflight");
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "资源预检失败");
    if (submitToken !== latestSubmitToken) return false;
    if (data.level === "ok") return true;

    return choosePreflightAction(data);
  } catch (err) {
    if (submitToken === latestSubmitToken) {
      jobText.textContent = `资源预检失败：${err.message}`;
      return window.confirm(`资源预检失败：${err.message}\n\n是否跳过预检并继续生成？`);
    }
    return false;
  }
}

async function choosePreflightAction(data) {
  const reasons = (data.reasons || []).map((reason) => `- ${reason.message}`).join("\n");
  const message = [
    data.summary || "当前资源存在风险",
    reasons,
    "输入 1：继续生成",
    "输入 2：释放后端缓存后继续生成",
    "留空或其他内容：取消",
  ].filter(Boolean).join("\n\n");
  const choice = window.prompt(message, "1");
  if (choice === "1") return true;
  if (choice !== "2") {
    jobText.textContent = "已取消生成";
    return false;
  }
  const freed = await freeBackendCacheFromWorkbench();
  if (!freed) return false;
  return window.confirm("后端缓存已释放。下一次生成会重新加载模型，可能慢 15-25 秒。\n\n是否继续提交生成？");
}

async function freeBackendCacheFromWorkbench() {
  jobText.textContent = "正在释放后端缓存...";
  try {
    const res = await fetch("/api/comfy/free", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "释放后端缓存失败");
    jobText.textContent = data.message || "已释放后端缓存";
    await refreshResources();
    return true;
  } catch (err) {
    jobText.textContent = `释放后端缓存失败：${err.message}`;
    showOutputMessage(`释放后端缓存失败：${err.message}`, "当前没有提交生成任务，请处理后再重试。");
    return false;
  }
}

function validateBeforeSubmit() {
  if (!promptInput.value.trim()) return "提示词不能为空";
  if (activeMode === "references") {
    const selectedReferenceCount = referenceSlots.filter((slot) => slot.file).length;
    if (selectedReferenceCount === 0) {
      const hasKeyframeImage = Boolean(firstFrameInput.files[0] || lastFrameInput.files[0]);
      return hasKeyframeImage
        ? "多参考图模式需要在 <Picture 1> 槽位上传参考图，首帧/尾帧图片只用于首尾帧模式"
        : "多参考图模式至少需要上传 1 张参考图";
    }
  }
  return "";
}

function startJobPolling(jobId) {
  if (!jobId || pollingJobIds.has(jobId)) return;
  pollingJobIds.add(jobId);
  pollJob(jobId);
}

async function pollJob(jobId) {
  try {
    const res = await fetch(`/api/jobs/${jobId}`);
    const data = await res.json();
    const isFollowed = jobId === followedJobId;
    if (isFollowed) {
      jobText.textContent = formatJobStatus(data);
      startTimer(data.created_at);
    }

    if (data.status === "done") {
      pollingJobIds.delete(jobId);
      if (isFollowed) {
        const src = `${data.output}?t=${Date.now()}`;
        video.src = src;
        download.href = src;
        download.download = "MiniMax_H3.mp4";
        video.hidden = false;
        download.hidden = false;
        emptyState.hidden = true;
        hideWaitingState();
        comfortText.textContent = `生成完成，耗时 ${formatDuration(Math.round(data.elapsed_seconds || 0))}。`;
        timerText.textContent = `生成耗时 ${formatDuration(Math.round(data.elapsed_seconds || 0))}`;
        stopTimer(false);
      }
      loadWorks({ force: true });
      return;
    }

    if (data.status === "error") {
      pollingJobIds.delete(jobId);
      if (isFollowed) {
        showOutputMessage(data.error || "生成失败，请查看 logs/comfyui.log", "任务失败了，日志里会保留原因。");
        stopTimer(false);
      }
      loadWorks({ force: true });
      return;
    }

    if (isFollowed) showWaitingState(data);
    loadWorks();
    setTimeout(() => pollJob(jobId), 5000);
  } catch (err) {
    pollingJobIds.delete(jobId);
    if (jobId === followedJobId) {
      jobText.textContent = `轮询失败：${err.message}`;
      hideWaitingState();
      stopTimer(false);
    }
  }
}

function statusLabel(status) {
  return { queued: "排队中", running: "生成中", done: "已完成", error: "失败" }[status] || status;
}

function formatJobStatus(data) {
  const waitText = formatSeconds(data.wait_seconds);
  const runText = formatSeconds(data.run_seconds);
  if (data.status === "running") {
    if (data.warning?.message) return `生成中 - 已运行 ${runText || "较长时间"}，${data.warning.message}`;
    return runText
      ? `生成中 - 已运行 ${runText}，${data.message}`
      : `${statusLabel(data.status)} - ${data.message}`;
  }
  if (data.status === "queued" && Number.isFinite(Number(data.jobs_ahead))) {
    const ahead = Number(data.jobs_ahead);
    const suffix = waitText ? `，已等待 ${waitText}` : "";
    return ahead > 0
      ? `排队中 - 前方还有 ${ahead} 个任务${suffix}`
      : `排队中 - 即将开始${suffix}`;
  }
  return `${statusLabel(data.status)} - ${data.message}`;
}

function showWaitingState(data) {
  video.hidden = true;
  download.hidden = true;
  emptyState.hidden = true;
  waitingState.hidden = false;
  waitingState.dataset.status = data.status || "queued";
  stageStatus.textContent = getStageStatus(data);
  comfortText.textContent = getComfortMessage(data);
  renderWaitHint();
  startWaitHints();
}

function hideWaitingState() {
  waitingState.hidden = true;
  stopWaitHints();
}

function showOutputMessage(message, comfort) {
  video.hidden = true;
  download.hidden = true;
  hideWaitingState();
  emptyState.hidden = false;
  emptyState.textContent = message;
  comfortText.textContent = comfort;
}

function getStageStatus(data) {
  const waitText = formatSeconds(data.wait_seconds);
  const runText = formatSeconds(data.run_seconds);
  if (data.warning?.message) return data.warning.message;
  if (data.status === "running") return runText ? `H3 正在生成视频 · 已运行 ${runText}` : "H3 正在生成视频";
  if (Number(data.jobs_ahead) > 0) {
    return waitText
      ? `任务排队中，前方还有 ${Number(data.jobs_ahead)} 个 · 已等待 ${waitText}`
      : `任务排队中，前方还有 ${Number(data.jobs_ahead)} 个`;
  }
  return waitText ? `任务排队中，即将开始 · 已等待 ${waitText}` : "任务排队中，即将开始";
}

function getComfortMessage(data) {
  if (data.warning?.kind === "long_running") {
    return "这类长任务可能仍会完成。若 GPU 占用长时间为 0，优先查看 ComfyUI 日志后再决定是否重启服务。";
  }
  if (data.warning?.kind === "long_waiting") {
    return "任务还在队列里，前方任务结束后会自动开始。频繁重复提交会继续拉长后续等待。";
  }
  if (data.status === "running") return "已经开始生成，模型加载和采样期间页面可能看起来很安静。";
  if (Number(data.jobs_ahead) > 0) return "任务已进入队列，前面的任务完成后会自动开始。";
  return "任务已进入队列，低显存模式下模型会分段换入，请保持页面打开。";
}

function startWaitHints() {
  if (waitHintTimer) return;
  waitHintTimer = setInterval(() => {
    waitHintIndex = (waitHintIndex + 1) % WAIT_HINTS.length;
    renderWaitHint();
  }, 4000);
}

function stopWaitHints() {
  if (waitHintTimer) clearInterval(waitHintTimer);
  waitHintTimer = null;
  waitHintIndex = 0;
}

function renderWaitHint() {
  waitTipText.textContent = WAIT_HINTS[waitHintIndex];
}

function formatSeconds(value) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds)) return "";
  return formatDuration(Math.max(0, Math.round(seconds)));
}

function startTimer(createdAt) {
  if (activeTimer) clearInterval(activeTimer);
  const start = Number(createdAt) * 1000;
  const render = () => {
    const elapsed = Math.max(0, Math.floor((Date.now() - start) / 1000));
    timerText.textContent = `等待计时 ${formatDuration(elapsed)}`;
  };
  render();
  activeTimer = setInterval(render, 1000);
}

function stopTimer(reset = true) {
  if (activeTimer) clearInterval(activeTimer);
  activeTimer = null;
  if (reset) timerText.textContent = "等待计时 00:00";
}

function formatDuration(seconds) {
  const m = String(Math.floor(seconds / 60)).padStart(2, "0");
  const s = String(seconds % 60).padStart(2, "0");
  return `${m}:${s}`;
}

function bindPreview(input, img, removeButton) {
  input.addEventListener("change", () => {
    const file = input.files[0];
    const box = input.closest(".upload-field")?.querySelector(".upload-box");
    const placeholder = input.closest(".upload-field")?.querySelector(".upload-placeholder");
    if (!file) {
      resetUploadPreview(input, img, removeButton);
      return;
    }
    if (img.dataset.previewUrl) URL.revokeObjectURL(img.dataset.previewUrl);
    const previewUrl = URL.createObjectURL(file);
    img.src = previewUrl;
    img.dataset.previewUrl = previewUrl;
    img.hidden = false;
    box?.classList.add("has-image");
    if (placeholder) placeholder.textContent = "点击或拖入替换";
    removeButton.hidden = false;
  });
}

function bindRemoveUpload(removeButton, input, img) {
  removeButton.addEventListener("click", (event) => {
    event.stopPropagation();
    input.value = "";
    resetUploadPreview(input, img, removeButton);
  });
}

function resetUploadPreview(input, img, removeButton) {
  const box = input.closest(".upload-field")?.querySelector(".upload-box");
  const placeholder = input.closest(".upload-field")?.querySelector(".upload-placeholder");
  if (img.dataset.previewUrl) {
    URL.revokeObjectURL(img.dataset.previewUrl);
    delete img.dataset.previewUrl;
  }
  img.hidden = true;
  img.removeAttribute("src");
  box?.classList.remove("has-image");
  if (placeholder) placeholder.textContent = "点击或拖入图片";
  removeButton.hidden = true;
}

function bindUploadBox(box, input) {
  box.addEventListener("click", (event) => {
    event.stopPropagation();
    input.click();
  });
}

function bindUploadDrop(box, onImageDrop) {
  box.addEventListener("dragenter", (event) => {
    event.preventDefault();
    box.classList.add("drag-over");
  });
  box.addEventListener("dragover", (event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    box.classList.add("drag-over");
  });
  box.addEventListener("dragleave", (event) => {
    if (!box.contains(event.relatedTarget)) box.classList.remove("drag-over");
  });
  box.addEventListener("drop", (event) => {
    event.preventDefault();
    box.classList.remove("drag-over");
    const file = getDroppedImage(event);
    if (!file) {
      showUploadMessage("请拖入 png、jpg、jpeg 或 webp 图片");
      return;
    }
    onImageDrop(file);
  });
}

function getDroppedImage(event) {
  const file = Array.from(event.dataTransfer?.files || []).find(isSupportedImageFile);
  return file || null;
}

function isSupportedImageFile(file) {
  if (!file) return false;
  const supportedTypes = new Set(["image/png", "image/jpeg", "image/webp"]);
  if (supportedTypes.has(file.type)) return true;
  return /\.(png|jpe?g|webp)$/i.test(file.name || "");
}

function setFileInput(input, file) {
  const transfer = new DataTransfer();
  transfer.items.add(file);
  input.files = transfer.files;
  input.dispatchEvent(new Event("change", { bubbles: true }));
}

function showUploadMessage(message) {
  jobText.textContent = message;
}

function setMode(mode) {
  activeMode = mode;
  modeTabs.forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.mode === mode);
  });
  keyframePanel.hidden = mode !== "keyframes";
  referencePanel.hidden = mode !== "references";
  if (mode === "references" && referenceSlots.length === 0) {
    addReferenceSlot();
  }
}

function addReferenceSlot() {
  if (referenceSlots.length >= 9) return;
  const slot = {
    file: null,
    previewUrl: "",
    previewVersion: 0,
    isLoadingPreview: false,
    elements: null,
  };
  referenceSlots.push(slot);
  referenceGrid.appendChild(createReferenceSlotElement(slot));
  updateReferenceSlots();
}

function removeReferenceSlot(slot) {
  const index = referenceSlots.indexOf(slot);
  if (index < 0) return;
  referenceSlots.splice(index, 1);
  if (slot?.previewUrl) URL.revokeObjectURL(slot.previewUrl);
  slot.previewVersion += 1;
  slot.elements?.field.remove();
  updateReferenceSlots();
}

function createReferenceSlotElement(slot) {
  const field = document.createElement("div");
  field.className = "upload-field";

  const label = document.createElement("span");

  const box = document.createElement("button");
  box.className = "upload-box";
  box.type = "button";

  const img = document.createElement("img");
  img.alt = "";
  img.hidden = true;

  const placeholder = document.createElement("span");
  placeholder.className = "upload-placeholder";
  placeholder.textContent = "点击或拖入图片";

  const remove = document.createElement("button");
  remove.className = "upload-remove";
  remove.type = "button";
  remove.textContent = "移除";

  const input = document.createElement("input");
  input.className = "file-input";
  input.type = "file";
  input.accept = "image/png,image/jpeg,image/webp";

  box.append(img, placeholder);
  field.append(label, box, remove, input);
  slot.elements = { field, label, box, img, placeholder, remove, input };

  box.addEventListener("click", (event) => {
    event.stopPropagation();
    input.click();
  });
  bindUploadDrop(box, (file) => setReferenceSlotFile(slot, file));
  remove.addEventListener("click", (event) => {
    event.stopPropagation();
    removeReferenceSlot(slot);
  });
  input.addEventListener("change", () => {
    const file = input.files[0];
    if (!file) return;
    setReferenceSlotFile(slot, file);
  });

  return field;
}

function updateReferenceSlots() {
  referenceSlots.forEach((slot, index) => {
    updateReferenceSlotElement(slot, index);
  });
  addReferenceButton.disabled = referenceSlots.length >= 9;
  const selectedReferenceCount = referenceSlots.filter((slot) => slot.file).length;
  referenceHint.textContent = selectedReferenceCount
    ? `已选择 ${selectedReferenceCount} 张参考图；提示词中用 <Picture 1>、<Picture 2> 引用。`
    : "至少上传 1 张参考图，最多 9 张；提示词中用 <Picture 1>、<Picture 2> 引用。";
}

function updateReferenceSlotElement(slot, index) {
  const elements = slot.elements;
  if (!elements) return;
  elements.label.textContent = `<Picture ${index + 1}>`;
  elements.box.classList.toggle("has-image", Boolean(slot.previewUrl));
  elements.box.classList.toggle("is-loading", slot.isLoadingPreview);
  elements.box.setAttribute("aria-label", `选择参考图 ${index + 1}`);
  elements.remove.title = `移除参考图 ${index + 1}`;
  elements.img.hidden = !slot.previewUrl;
  if (slot.previewUrl && elements.img.src !== slot.previewUrl) {
    elements.img.src = slot.previewUrl;
  }
  if (!slot.previewUrl) {
    elements.img.removeAttribute("src");
  }
  elements.placeholder.textContent = slot.isLoadingPreview
    ? "正在生成预览..."
    : slot.file
      ? "点击或拖入替换"
      : "点击或拖入图片";
}

async function setReferenceSlotFile(slot, file) {
  if (!isSupportedImageFile(file)) {
    showUploadMessage("参考图只支持 png、jpg、jpeg 或 webp");
    return;
  }
  const version = slot.previewVersion + 1;
  slot.previewVersion = version;
  const oldPreviewUrl = slot.previewUrl;
  slot.file = file;
  slot.previewUrl = "";
  slot.isLoadingPreview = true;
  updateReferenceSlots();
  if (oldPreviewUrl) URL.revokeObjectURL(oldPreviewUrl);

  let nextPreviewUrl = "";
  try {
    nextPreviewUrl = await createReferencePreviewUrl(file);
  } catch {
    nextPreviewUrl = URL.createObjectURL(file);
  }

  if (slot.previewVersion !== version) {
    URL.revokeObjectURL(nextPreviewUrl);
    return;
  }
  slot.previewUrl = nextPreviewUrl;
  slot.isLoadingPreview = false;
  updateReferenceSlots();
}

async function createReferencePreviewUrl(file) {
  if (!("createImageBitmap" in window)) return URL.createObjectURL(file);

  const bitmap = await createImageBitmap(file);
  try {
    const maxPreviewSide = 960;
    const scale = Math.min(1, maxPreviewSide / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const context = canvas.getContext("2d");
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((resolve) => {
      canvas.toBlob(resolve, "image/jpeg", 0.82);
    });
    if (!blob) return URL.createObjectURL(file);
    return URL.createObjectURL(blob);
  } finally {
    bitmap.close?.();
  }
}

async function loadWorks(options = {}) {
  if (worksRequestInFlight) return;
  worksRequestInFlight = true;
  try {
    const [jobsRes, worksRes] = await Promise.all([fetch("/api/jobs"), fetch("/api/works")]);
    const jobsData = await jobsRes.json();
    const worksData = await worksRes.json();
    if (!jobsRes.ok) throw new Error(jobsData.detail || "任务读取失败");
    if (!worksRes.ok) throw new Error(worksData.detail || "作品读取失败");
    const items = worksData.items || [];
    const activeItems = jobsData.items || [];
    const nextSignature = JSON.stringify({ items, activeItems });
    if (!options.force && nextSignature === worksRenderSignature) return;
    worksRenderSignature = nextSignature;
    renderWorks(items, activeItems);
  } catch (err) {
    worksRenderSignature = "";
    works.innerHTML = `<div class="work-meta">作品读取失败：${escapeHtml(err.message)}</div>`;
  } finally {
    worksRequestInFlight = false;
  }
}

function startWorksPolling() {
  loadWorks({ force: true });
}

async function refreshResources() {
  if (resourceRequestInFlight) return;
  resourceRequestInFlight = true;
  try {
    const res = await fetch("/api/resources");
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "资源读取失败");
    renderResources(data);
  } catch (err) {
    if (resourceUpdated) resourceUpdated.textContent = `读取失败：${err.message}`;
  } finally {
    resourceRequestInFlight = false;
  }
}

function renderResources(data) {
  cpuUsage.textContent = `${formatPercent(data.cpu?.percent)}`;
  memoryUsage.textContent = `${formatPercent(data.memory?.percent)} · ${formatGb(data.memory?.used_gb)}/${formatGb(data.memory?.total_gb)}`;
  diskUsage.textContent = `${formatPercent(data.disk?.percent)} · ${formatGb(data.disk?.used_gb)}/${formatGb(data.disk?.total_gb)}`;
  const gpu = data.gpu?.[0];
  gpuUsage.textContent = gpu
    ? `${formatPercent(gpu.percent)} · 显存 ${formatPercent(gpu.memory_percent)}`
    : "未检测到";
  resourceUpdated.textContent = `更新于 ${new Date().toLocaleTimeString()}`;
}

function startResourcePolling() {
  if (resourceTimer) clearInterval(resourceTimer);
  refreshResources();
  resourceTimer = setInterval(refreshResources, RESOURCE_REFRESH_MS);
}

function formatPercent(value) {
  return Number.isFinite(Number(value)) ? `${Number(value).toFixed(1)}%` : "--";
}

function formatGb(value) {
  return Number.isFinite(Number(value)) ? `${Number(value).toFixed(1)}GB` : "--";
}

function renderWorks(items, activeItems = []) {
  if (!items.length && !activeItems.length) {
    works.innerHTML = `<div class="work-meta">还没有历史作品。</div>`;
    return;
  }
  const activeMarkup = activeItems.length
    ? `<div class="work-section-label">生成队列</div>${activeItems.map(renderActiveJobCard).join("")}`
    : "";
  const historyLabel = items.length
    ? `<div class="work-section-label">${activeItems.length ? "历史作品" : "全部作品"}</div>`
    : "";
  const historyMarkup = items.map((item) => {
    const when = new Date(item.created_at * 1000).toLocaleString();
    const elapsed = item.elapsed_seconds ? formatDuration(Math.round(item.elapsed_seconds)) : "未知";
    const modeLabel = item.mode === "references"
      ? `多参考图 · ${(item.reference_images || []).length} 张`
      : "首尾帧";
    return `
      <article class="work-card" data-id="${escapeHtml(item.id)}" data-output="${escapeHtml(item.output)}" tabindex="0" role="button" aria-label="在输出面板播放作品">
        <div class="work-thumb">
          <video src="${escapeHtml(item.output)}" muted playsinline preload="metadata"></video>
          <span class="work-play-mark" aria-hidden="true"></span>
        </div>
        <div class="work-menu">
          <button class="menu-trigger" type="button" data-menu="${escapeHtml(item.id)}" data-output="${escapeHtml(item.output)}" aria-label="作品菜单">⋯</button>
        </div>
        <div class="work-body">
          <div class="work-meta">${escapeHtml(when)} · 耗时 ${escapeHtml(elapsed)}</div>
          <div class="work-meta">${escapeHtml(modeLabel)} · ${escapeHtml(item.resolution)} · ${escapeHtml(String(item.steps))} steps</div>
          <div class="work-prompt">${escapeHtml(item.prompt)}</div>
        </div>
      </article>
    `;
  }).join("");
  works.innerHTML = `${activeMarkup}${historyLabel}${historyMarkup}`;
  document.querySelectorAll("[data-menu]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      toggleWorkMenu(button);
    });
  });
  document.querySelectorAll(".work-card[data-output]").forEach((card) => {
    card.addEventListener("click", (event) => {
      if (event.target.closest(".work-menu")) return;
      playWorkInOutput(card.dataset.output);
    });
    card.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      playWorkInOutput(card.dataset.output);
    });
  });
}

function renderActiveJobCard(item) {
  const when = new Date(item.created_at * 1000).toLocaleString();
  const waitText = formatSeconds(item.wait_seconds)
    || formatDuration(Math.max(0, Math.floor(Date.now() / 1000 - Number(item.created_at || 0))));
  const runText = formatSeconds(item.run_seconds);
  const modeLabel = item.mode === "references"
    ? `多参考图 · ${(item.reference_images || []).length} 张`
    : "首尾帧";
  const queueText = item.status === "running"
    ? runText
      ? `正在生成 · 已运行 ${runText}`
      : "正在生成"
    : Number(item.jobs_ahead) > 0
      ? `排队中 · 前方 ${Number(item.jobs_ahead)} 个`
      : "排队中 · 即将开始";
  const warningMarkup = item.warning?.message
    ? `<div class="work-meta">${escapeHtml(item.warning.message)}</div>`
    : "";
  return `
    <article class="work-card work-card-active" data-status="${escapeHtml(item.status)}" aria-label="正在生成的任务">
      <div class="work-thumb work-thumb-waiting">
        <span class="wait-spinner" aria-hidden="true"></span>
        <span class="work-wait-label">${escapeHtml(statusLabel(item.status))}</span>
      </div>
      <div class="work-body">
        <div class="work-meta">${escapeHtml(queueText)} · 已等待 ${escapeHtml(waitText)}</div>
        ${warningMarkup}
        <div class="work-meta">${escapeHtml(modeLabel)} · ${escapeHtml(item.resolution)} · ${escapeHtml(String(item.steps))} steps</div>
        <div class="work-prompt">${escapeHtml(item.prompt)}</div>
        <div class="work-meta">提交于 ${escapeHtml(when)}</div>
      </div>
    </article>
  `;
}

function playWorkInOutput(src) {
  if (!src) return;
  closeWorkMenus();
  hideWaitingState();
  stopTimer(false);
  video.src = src;
  video.hidden = false;
  video.controls = true;
  emptyState.hidden = true;
  download.href = src;
  download.download = src.split("/").pop() || "MiniMax_H3.mp4";
  download.hidden = false;
  jobText.textContent = "正在预览历史作品";
  timerText.textContent = "历史作品预览";
  comfortText.textContent = "可在输出面板播放，也可点击播放器自带全屏按钮全屏。";
  video.focus();
  video.play().catch(() => {});
}

function toggleWorkMenu(button) {
  const menuId = button.dataset.menu;
  if (!workMenuLayer || !menuId) return;
  const shouldClose = !workMenuLayer.hidden && workMenuLayer.dataset.menuId === menuId;
  closeWorkMenus();
  if (shouldClose) return;

  workMenuLayer.dataset.menuId = menuId;
  workMenuLayer.innerHTML = `
    <div class="floating-menu-panel" role="menu">
      <a href="${escapeHtml(button.dataset.output)}" download role="menuitem">下载</a>
      <button class="danger" type="button" data-delete="${escapeHtml(menuId)}" role="menuitem">删除</button>
    </div>
  `;
  workMenuLayer.hidden = false;
  positionWorkMenu(button);

  workMenuLayer.querySelector("[data-delete]")?.addEventListener("click", (event) => {
    event.stopPropagation();
    deleteWork(menuId);
  });
}

function positionWorkMenu(button) {
  const panel = workMenuLayer?.querySelector(".floating-menu-panel");
  if (!panel) return;
  const rect = button.getBoundingClientRect();
  const panelRect = panel.getBoundingClientRect();
  const gap = 6;
  const left = Math.max(8, Math.min(window.innerWidth - panelRect.width - 8, rect.right - panelRect.width));
  let top = rect.bottom + gap;
  if (top + panelRect.height > window.innerHeight - 8) {
    top = Math.max(8, rect.top - panelRect.height - gap);
  }
  panel.style.left = `${left}px`;
  panel.style.top = `${top}px`;
}

function closeWorkMenus() {
  if (!workMenuLayer) return;
  workMenuLayer.hidden = true;
  workMenuLayer.removeAttribute("data-menu-id");
  workMenuLayer.innerHTML = "";
}

async function deleteWork(id) {
  closeWorkMenus();
  const res = await fetch(`/api/works/${id}`, { method: "DELETE" });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    alert(data.detail || "删除失败");
    return;
  }
  loadWorks({ force: true });
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

refreshButton.addEventListener("click", refreshStatus);
generateButton.addEventListener("click", startGenerate);
refreshWorksButton.addEventListener("click", () => loadWorks({ force: true }));
document.addEventListener("click", closeWorkMenus);
works.addEventListener("scroll", closeWorkMenus);
window.addEventListener("resize", closeWorkMenus);
modeTabs.forEach((tab) => {
  tab.addEventListener("click", () => setMode(tab.dataset.mode));
});
addReferenceButton.addEventListener("click", addReferenceSlot);
bindUploadBox(firstUploadBox, firstFrameInput);
bindUploadBox(lastUploadBox, lastFrameInput);
bindUploadDrop(firstUploadBox, (file) => setFileInput(firstFrameInput, file));
bindUploadDrop(lastUploadBox, (file) => setFileInput(lastFrameInput, file));
bindRemoveUpload(firstRemove, firstFrameInput, firstPreview);
bindRemoveUpload(lastRemove, lastFrameInput, lastPreview);
bindPreview(firstFrameInput, firstPreview, firstRemove);
bindPreview(lastFrameInput, lastPreview, lastRemove);

loadConfig().then(refreshStatus);
startWorksPolling();
startResourcePolling();
