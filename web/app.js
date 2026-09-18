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
const referenceFilesInput = document.querySelector("#referenceFiles");
const referenceVideoFilesInput = document.querySelector("#referenceVideoFiles");
const referenceAudioFilesInput = document.querySelector("#referenceAudioFiles");
const referenceHint = document.querySelector("#referenceHint");
const referenceVideoGrid = referenceGrid;
const addReferenceVideoButton = document.querySelector("#addReferenceVideo");
const referenceVideoHint = document.querySelector("#referenceVideoHint");
const addReferenceAudioButton = document.querySelector("#addReferenceAudio");
const referenceAudioHint = document.querySelector("#referenceAudioHint");
const referenceHoverPreview = document.querySelector("#referenceHoverPreview");
const generateButton = document.querySelector("#generate");
const refreshButton = document.querySelector("#refreshStatus");
const refreshWorksButton = document.querySelector("#refreshWorks");
const showAllVideosButton = document.querySelector("#showAllVideos");
const video = document.querySelector("#video");
const stage = document.querySelector(".stage");
const swipeFeedback = document.querySelector("#swipeFeedback");
const emptyState = document.querySelector("#emptyState");
const waitingState = document.querySelector("#waitingState");
const stageStatus = document.querySelector("#stageStatus");
const waitTipText = document.querySelector("#waitTipText");
const download = document.querySelector("#download");
const timerText = document.querySelector("#timerText");
const comfortText = document.querySelector("#comfortText");
const works = document.querySelector("#works");
const worksSummary = document.querySelector("#worksSummary");
const resourceUpdated = document.querySelector("#resourceUpdated");
const cpuUsage = document.querySelector("#cpuUsage");
const memoryUsage = document.querySelector("#memoryUsage");
const diskUsage = document.querySelector("#diskUsage");
const gpuUsage = document.querySelector("#gpuUsage");
const workMenuLayer = document.querySelector("#workMenuLayer");
const allVideosModal = document.querySelector("#allVideosModal");
const allVideosContent = document.querySelector("#allVideosContent");
const allVideosCount = document.querySelector("#allVideosCount");
const closeAllVideosButton = document.querySelector("#closeAllVideos");
const videoOrderButtons = document.querySelectorAll("[data-video-order]");
const mobileDockButtons = document.querySelectorAll("[data-mobile-target]");

let workThumbnailObserver = null;
let allVideosObserver = null;
let activeTimer = null;
let waitHintTimer = null;
let waitHintIndex = 0;
let resourceTimer = null;
let resourceRequestInFlight = false;
let worksRequestInFlight = false;
let worksRenderSignature = "";
let historyWorks = [];
let activeWorkOutput = "";
let outputTouchStart = null;
let outputPointerId = null;
let swipeFeedbackTimer = null;
let latestSubmitToken = 0;
let followedJobId = "";
const pollingJobIds = new Set();
let activeMode = "references";
let allVideosOrder = "desc";
let allVideosItems = [];
let allVideosTotal = 0;
let allVideosNextOffset = 0;
let allVideosHasMore = true;
let allVideosLoading = false;
let allVideosLoadError = "";
let allVideosLoadToken = 0;
let outputVideoWidth = 0;
let outputVideoHeight = 0;
let referenceHoverTimer = null;
let draggedReferenceSlot = null;
const referenceSlots = [];
const referenceVideoSlots = [];
const referenceAudioSlots = [];
const RESOURCE_REFRESH_MS = 1000;
const ALL_VIDEOS_PAGE_SIZE = 100;
const WAIT_HINTS = [
  "正在等待 H3 接手任务，页面保持打开即可。",
  "低显存模式会分段加载模型，任务开始后会显示生成耗时。",
  "等待中的任务会自动开始，不需要重复点击生成。",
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

  activeWorkOutput = "";
  updateActiveWorkCard();
  setMobileSection("output");
  jobText.textContent = "正在提交新任务...";
  showWaitingState({ status: "queued", message: "正在提交新任务，已有任务时会等待生成" });
  stopTimer(false);
  timerText.textContent = "等待生成中";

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
      referenceVideoSlots.forEach((slot) => {
        if (slot.file) body.append("reference_videos", slot.file);
      });
      referenceAudioSlots.forEach((slot) => {
        if (slot.file) body.append("reference_audios", slot.file);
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
      updateJobTimer(data);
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
  const reasonText = (data.reasons || []).map((reason) => reason.message).filter(Boolean).join("；");
  jobText.textContent = reasonText
    ? `${data.summary || "当前资源存在风险"}：${reasonText}`
    : data.summary || "当前资源存在风险，已继续提交生成";
  return true;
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
    const selectedImageCount = referenceSlots.filter((slot) => slot.file).length;
    const selectedVideoCount = referenceVideoSlots.filter((slot) => slot.file).length;
    const selectedAudioCount = referenceAudioSlots.filter((slot) => slot.file).length;
    if (selectedImageCount + selectedVideoCount + selectedAudioCount === 0) {
      const hasKeyframeImage = Boolean(firstFrameInput.files[0] || lastFrameInput.files[0]);
      return hasKeyframeImage
        ? "多参考素材模式需要上传参考图片、视频或音频，首帧/尾帧图片只用于首尾帧模式"
        : "多参考素材模式至少需要上传 1 个参考图片、视频或音频";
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
    const preserveWorkPlayback = isHistoryWorkPlaybackActive();
    if (isFollowed) {
      const backgroundPrefix = preserveWorkPlayback ? "后台任务 · " : "";
      jobText.textContent = `${backgroundPrefix}${formatJobStatus(data)}`;
      if (!preserveWorkPlayback) updateJobTimer(data);
    }

    if (data.status === "done") {
      pollingJobIds.delete(jobId);
      if (isFollowed && !preserveWorkPlayback) {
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
      if (isFollowed && !preserveWorkPlayback) {
        showOutputMessage(data.error || "生成失败，请查看 logs/comfyui.log", "任务失败了，日志里会保留原因。");
        stopTimer(false);
      }
      loadWorks({ force: true });
      return;
    }

    if (isFollowed && !preserveWorkPlayback) showWaitingState(data);
    loadWorks();
    setTimeout(() => pollJob(jobId), 5000);
  } catch (err) {
    pollingJobIds.delete(jobId);
    if (jobId === followedJobId) {
      jobText.textContent = `轮询失败：${err.message}`;
      if (!isHistoryWorkPlaybackActive()) {
        hideWaitingState();
        stopTimer(false);
      }
    }
  }
}

function statusLabel(status) {
  return { queued: "等待生成中", running: "生成中", done: "已完成", error: "失败" }[status] || status;
}

function formatJobStatus(data) {
  const runText = formatSeconds(data.run_seconds);
  if (data.status === "running") {
    if (data.warning?.message) return `生成中 - 已运行 ${runText || "较长时间"}，${data.warning.message}`;
    return runText
      ? `生成中 - 已运行 ${runText}，${data.message}`
      : `${statusLabel(data.status)} - ${data.message}`;
  }
  if (data.status === "queued" && Number.isFinite(Number(data.jobs_ahead))) {
    const ahead = Number(data.jobs_ahead);
    return ahead > 0
      ? `等待生成中 - 前方还有 ${ahead} 个任务`
      : "等待生成中 - 即将开始";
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
  const runText = formatSeconds(data.run_seconds);
  if (data.warning?.message) return data.warning.message;
  if (data.status === "running") return runText ? `H3 正在生成视频 · 已运行 ${runText}` : "H3 正在生成视频";
  if (Number(data.jobs_ahead) > 0) {
    return `等待生成中，前方还有 ${Number(data.jobs_ahead)} 个任务`;
  }
  return "等待生成中";
}

function getComfortMessage(data) {
  if (data.warning?.kind === "long_running") {
    return "这类长任务可能仍会完成。若 GPU 占用长时间为 0，优先查看 ComfyUI 日志后再决定是否重启服务。";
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

function updateJobTimer(data) {
  if (data.status === "running") {
    startTimer(data.started_at || Date.now() / 1000);
    return;
  }
  stopTimer(false);
  timerText.textContent = "等待生成中";
}

function startTimer(startedAt) {
  if (activeTimer) clearInterval(activeTimer);
  const start = Number(startedAt) * 1000;
  const render = () => {
    const elapsed = Math.max(0, Math.floor((Date.now() - start) / 1000));
    timerText.textContent = `生成耗时 ${formatDuration(elapsed)}`;
  };
  render();
  activeTimer = setInterval(render, 1000);
}

function stopTimer(reset = true) {
  if (activeTimer) clearInterval(activeTimer);
  activeTimer = null;
  if (reset) timerText.textContent = "等待生成中";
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

function clearKeyframeInputs() {
  firstFrameInput.value = "";
  lastFrameInput.value = "";
  resetUploadPreview(firstFrameInput, firstPreview, firstRemove);
  resetUploadPreview(lastFrameInput, lastPreview, lastRemove);
}

function clearReferenceSlots() {
  while (referenceSlots.length) {
    removeReferenceSlot(referenceSlots[0]);
  }
}

function clearReferenceVideoSlots() {
  while (referenceVideoSlots.length) {
    removeReferenceVideoSlot(referenceVideoSlots[0]);
  }
}

function clearReferenceAudioSlots() {
  referenceAudioSlots.splice(0).forEach((slot) => slot.element.remove());
  updateReferenceAudioSlots();
}

function addReferenceAudioFiles(files) {
  const accepted = Array.from(files || []).filter(isSupportedAudioFile).slice(0, 3 - referenceAudioSlots.length);
  accepted.forEach((file) => {
    const element = document.createElement("div");
    element.className = "upload-field reference-audio-field";
    const name = document.createElement("span");
    name.textContent = file.name;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "upload-remove";
    remove.textContent = "移除";
    const slot = { file, element };
    remove.addEventListener("click", () => {
      referenceAudioSlots.splice(referenceAudioSlots.indexOf(slot), 1);
      element.remove();
      updateReferenceAudioSlots();
    });
    element.append(name, remove);
    referenceGrid.append(element);
    referenceAudioSlots.push(slot);
  });
  updateReferenceAudioSlots();
}

function updateReferenceAudioSlots() {
  addReferenceAudioButton.disabled = referenceAudioSlots.length >= 3;
  const count = referenceAudioSlots.length;
  updateNumberedHint(referenceAudioHint, "3", `${count ? `已选择 ${count} 个参考音频。` : ""}支持 MP3、WAV、M4A、AAC、FLAC、OGG，单个不超过 50MB；提示词中使用 <Audio 1> 引用。`);
}

function isSupportedAudioFile(file) {
  return Boolean(file) && (file.type.startsWith("audio/") || /\.(mp3|wav|m4a|aac|flac|ogg)$/i.test(file.name || ""));
}

function setMode(mode) {
  hideReferenceHoverPreview();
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
  if (referenceSlots.length >= 9) return null;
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
  return slot;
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
  field.className = "upload-field reference-image-field";
  field.draggable = true;

  const label = document.createElement("span");

  const box = document.createElement("button");
  box.className = "upload-box";
  box.type = "button";
  box.draggable = true;

  const img = document.createElement("img");
  img.alt = "";
  img.hidden = true;
  img.draggable = false;

  const order = document.createElement("span");
  order.className = "reference-order";
  order.setAttribute("aria-hidden", "true");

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

  box.append(img, order, placeholder);
  field.append(label, box, remove, input);
  slot.elements = { field, label, box, img, order, placeholder, remove, input };

  box.addEventListener("click", (event) => {
    event.stopPropagation();
    if (slot.file) input.click();
    else referenceFilesInput.click();
  });
  bindReferenceUploadDrop(box, slot);
  remove.addEventListener("click", (event) => {
    event.stopPropagation();
    removeReferenceSlot(slot);
  });
  input.addEventListener("change", () => {
    const file = input.files[0];
    if (!file) return;
    setReferenceSlotFile(slot, file);
  });
  field.addEventListener("dragstart", (event) => {
    draggedReferenceSlot = slot;
    field.classList.add("is-dragging");
    event.dataTransfer.effectAllowed = "move";
  });
  field.addEventListener("dragend", () => {
    draggedReferenceSlot = null;
    field.classList.remove("is-dragging");
    updateReferenceImageOrderFromDom();
  });
  field.addEventListener("dragover", (event) => {
    if (!draggedReferenceSlot || draggedReferenceSlot === slot) return;
    event.preventDefault();
    const draggedField = draggedReferenceSlot.elements.field;
    const rect = field.getBoundingClientRect();
    const insertAfter = event.clientX > rect.left + rect.width / 2;
    referenceGrid.insertBefore(draggedField, insertAfter ? field.nextSibling : field);
  });

  return field;
}

function updateReferenceImageOrderFromDom() {
  const ordered = Array.from(referenceGrid.querySelectorAll(".reference-image-field"))
    .map((field) => referenceSlots.find((slot) => slot.elements?.field === field))
    .filter(Boolean);
  referenceSlots.splice(0, referenceSlots.length, ...ordered);
  updateReferenceSlots();
}

function updateReferenceSlots() {
  referenceSlots.forEach((slot, index) => {
    updateReferenceSlotElement(slot, index);
  });
  addReferenceButton.disabled = referenceSlots.length >= 9;
  const selectedReferenceCount = referenceSlots.filter((slot) => slot.file).length;
  updateNumberedHint(
    referenceHint,
    "1",
    selectedReferenceCount
      ? `已选择 ${selectedReferenceCount} 张参考图；提示词中用 <Picture 1>、<Picture 2> 引用。`
      : "可上传最多 9 张参考图；提示词中用 <Picture 1>、<Picture 2> 引用。",
  );
}

function updateReferenceSlotElement(slot, index) {
  const elements = slot.elements;
  if (!elements) return;
  elements.label.textContent = `参考图 ${index + 1}`;
  elements.order.textContent = String(index + 1);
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

async function addReferenceFiles(files, preferredSlot = null) {
  const incoming = Array.from(files || []);
  const supported = incoming.filter(isSupportedImageFile);
  if (!supported.length) {
    showUploadMessage("请选择 png、jpg、jpeg 或 webp 图片");
    return;
  }

  const targets = [];
  if (preferredSlot && referenceSlots.includes(preferredSlot)) targets.push(preferredSlot);
  referenceSlots.forEach((slot) => {
    if (!slot.file && !targets.includes(slot)) targets.push(slot);
  });

  const selectedCount = referenceSlots.filter((slot) => slot.file).length;
  const replacementCapacity = preferredSlot?.file ? 1 : 0;
  const accepted = supported.slice(0, Math.min(supported.length, 9 - selectedCount + replacementCapacity));
  accepted.forEach(() => {
    if (targets.length >= accepted.length) return;
    const slot = addReferenceSlot();
    if (slot) targets.push(slot);
  });
  await Promise.all(accepted.map((file, index) => setReferenceSlotFile(targets[index], file)));

  const skipped = incoming.length - accepted.length;
  if (skipped > 0) {
    showUploadMessage(`已添加 ${accepted.length} 张参考图，另有 ${skipped} 张因格式不支持或超过 9 张上限未添加。`);
  }
}

function bindReferenceUploadDrop(box, slot) {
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
    addReferenceFiles(event.dataTransfer?.files, slot);
  });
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
  if (oldPreviewUrl) URL.revokeObjectURL(oldPreviewUrl);
  updateReferenceSlots();

  try {
    const nextPreviewUrl = await createServerThumbnailUrl(file);
    if (slot.previewVersion !== version) {
      URL.revokeObjectURL(nextPreviewUrl);
      return;
    }
    slot.previewUrl = nextPreviewUrl;
  } catch {
    if (slot.previewVersion !== version) return;
    slot.previewUrl = URL.createObjectURL(file);
  }
  slot.isLoadingPreview = false;
  updateReferenceSlots();
}

async function createServerThumbnailUrl(file) {
  const body = new FormData();
  body.append("image", file);
  const response = await fetch("/api/reference-thumbnail", { method: "POST", body });
  if (!response.ok) throw new Error("缩略图生成失败");
  return URL.createObjectURL(await response.blob());
}

function addReferenceVideoSlot() {
  if (referenceVideoSlots.length >= 3) return null;
  const slot = {
    file: null,
    previewUrl: "",
    elements: null,
  };
  referenceVideoSlots.push(slot);
  referenceVideoGrid.appendChild(createReferenceVideoSlotElement(slot));
  updateReferenceVideoSlots();
  return slot;
}

function removeReferenceVideoSlot(slot) {
  const index = referenceVideoSlots.indexOf(slot);
  if (index < 0) return;
  referenceVideoSlots.splice(index, 1);
  if (slot.previewUrl) URL.revokeObjectURL(slot.previewUrl);
  slot.elements?.field.remove();
  updateReferenceVideoSlots();
}

function createReferenceVideoSlotElement(slot) {
  const field = document.createElement("div");
  field.className = "upload-field reference-video-field";

  const label = document.createElement("span");

  const box = document.createElement("button");
  box.className = "upload-box";
  box.type = "button";

  const preview = document.createElement("video");
  preview.muted = true;
  preview.playsInline = true;
  preview.preload = "metadata";
  preview.hidden = true;
  preview.draggable = false;

  const order = document.createElement("span");
  order.className = "reference-order";
  order.setAttribute("aria-hidden", "true");

  const placeholder = document.createElement("span");
  placeholder.className = "upload-placeholder";
  placeholder.textContent = "点击或拖入视频";

  const remove = document.createElement("button");
  remove.className = "upload-remove";
  remove.type = "button";
  remove.textContent = "移除";

  const input = document.createElement("input");
  input.className = "file-input";
  input.type = "file";
  input.accept = "video/mp4,video/quicktime,.mp4,.mov";

  box.append(preview, order, placeholder);
  field.append(label, box, remove, input);
  slot.elements = { field, label, box, preview, order, placeholder, remove, input };

  box.addEventListener("click", (event) => {
    event.stopPropagation();
    if (slot.file) input.click();
    else referenceVideoFilesInput.click();
  });
  bindVideoUploadDrop(box, (file) => setReferenceVideoSlotFile(slot, file));
  remove.addEventListener("click", (event) => {
    event.stopPropagation();
    removeReferenceVideoSlot(slot);
  });
  input.addEventListener("change", () => {
    const file = input.files[0];
    if (file) setReferenceVideoSlotFile(slot, file);
  });

  return field;
}

function updateReferenceVideoSlots() {
  referenceVideoSlots.forEach((slot, index) => {
    const elements = slot.elements;
    if (!elements) return;
    elements.label.textContent = index === 0 ? "参考视频" : `参考视频 ${index + 1}`;
    elements.order.textContent = String(index + 1);
    elements.box.classList.toggle("has-image", Boolean(slot.previewUrl));
    elements.box.setAttribute("aria-label", `选择参考视频 ${index + 1}`);
    elements.remove.title = `移除参考视频 ${index + 1}`;
    elements.preview.hidden = !slot.previewUrl;
    if (slot.previewUrl && elements.preview.src !== slot.previewUrl) {
      elements.preview.src = slot.previewUrl;
      elements.preview.load();
    }
    if (!slot.previewUrl) elements.preview.removeAttribute("src");
    elements.placeholder.textContent = slot.file ? "点击或拖入替换" : "点击或拖入视频";
  });
  addReferenceVideoButton.disabled = referenceVideoSlots.length >= 3;
  const selectedCount = referenceVideoSlots.filter((slot) => slot.file).length;
  const selectedText = selectedCount ? `已选择 ${selectedCount} 个参考视频。` : "";
  updateNumberedHint(
    referenceVideoHint,
    "2",
    `${selectedText}支持 MP4、MOV，2–15 秒、单个不超过 50MB；非 24 FPS 会自动转换。提示词中使用 <Video 1> 引用，视频内音轨会自动配对为 <Audio N>。`,
  );
}

function updateNumberedHint(element, number, text) {
  const badge = document.createElement("span");
  badge.className = "hint-number";
  badge.textContent = number;
  const content = document.createElement("span");
  content.className = "hint-text";
  content.textContent = text;
  element.replaceChildren(badge, content);
}

function addReferenceVideoFiles(files) {
  const incoming = Array.from(files || []);
  const supported = incoming.filter(isSupportedVideoFile);
  if (!supported.length) {
    showUploadMessage("请选择 mp4 或 mov 视频");
    return;
  }

  const targets = referenceVideoSlots.filter((slot) => !slot.file);
  const selectedCount = referenceVideoSlots.filter((slot) => slot.file).length;
  const accepted = supported.slice(0, Math.min(supported.length, 3 - selectedCount));
  accepted.forEach(() => {
    if (targets.length >= accepted.length) return;
    const slot = addReferenceVideoSlot();
    if (slot) targets.push(slot);
  });
  accepted.forEach((file, index) => setReferenceVideoSlotFile(targets[index], file));

  const skipped = incoming.length - accepted.length;
  if (skipped > 0) {
    showUploadMessage(`已添加 ${accepted.length} 个参考视频，另有 ${skipped} 个因格式不支持或超过 3 个上限未添加。`);
  }
}

function bindReferenceHoverPreview() {
  new Set([referenceGrid, referenceVideoGrid]).forEach((grid) => {
    grid.addEventListener("pointerover", (event) => {
      const box = event.target.closest(".upload-box");
      if (!box || box.contains(event.relatedTarget)) return;
      const media = box.querySelector("img:not([hidden]), video:not([hidden])");
      if (!media?.src) return;
      clearTimeout(referenceHoverTimer);
      referenceHoverTimer = setTimeout(() => showReferenceHoverPreview(box, media), 500);
    });
    grid.addEventListener("pointerout", (event) => {
      const box = event.target.closest(".upload-box");
      if (!box || box.contains(event.relatedTarget)) return;
      hideReferenceHoverPreview();
    });
    grid.addEventListener("scroll", hideReferenceHoverPreview);
  });
}

function showReferenceHoverPreview(box, media) {
  referenceHoverPreview.replaceChildren();
  const preview = document.createElement(media.tagName === "VIDEO" ? "video" : "img");
  preview.src = media.src;
  if (preview.tagName === "VIDEO") {
    preview.muted = true;
    preview.loop = true;
    preview.playsInline = true;
    preview.autoplay = true;
  } else {
    preview.alt = "参考图大图预览";
  }
  referenceHoverPreview.append(preview);
  referenceHoverPreview.hidden = false;

  const boxRect = box.getBoundingClientRect();
  const previewRect = referenceHoverPreview.getBoundingClientRect();
  const gap = 10;
  let left = boxRect.right + gap;
  if (left + previewRect.width > window.innerWidth - gap) {
    left = boxRect.left - previewRect.width - gap;
  }
  left = Math.max(gap, Math.min(left, window.innerWidth - previewRect.width - gap));
  let top = boxRect.top + boxRect.height / 2 - previewRect.height / 2;
  top = Math.max(gap, Math.min(top, window.innerHeight - previewRect.height - gap));
  referenceHoverPreview.style.left = `${left}px`;
  referenceHoverPreview.style.top = `${top}px`;
  preview.play?.().catch(() => {});
}

function hideReferenceHoverPreview() {
  clearTimeout(referenceHoverTimer);
  referenceHoverTimer = null;
  referenceHoverPreview.querySelector("video")?.pause();
  referenceHoverPreview.hidden = true;
  referenceHoverPreview.replaceChildren();
}

function setReferenceVideoSlotFile(slot, file) {
  if (!isSupportedVideoFile(file)) {
    showUploadMessage("参考视频只支持 mp4、mov");
    return;
  }
  if (file.size > 50 * 1024 * 1024) {
    showUploadMessage("参考视频不能超过 50MB");
    return;
  }
  if (slot.previewUrl) URL.revokeObjectURL(slot.previewUrl);
  slot.file = file;
  slot.previewUrl = URL.createObjectURL(file);
  updateReferenceVideoSlots();
}

function bindVideoUploadDrop(box, onVideoDrop) {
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
    const file = Array.from(event.dataTransfer?.files || []).find(isSupportedVideoFile);
    if (!file) {
      showUploadMessage("请拖入 mp4 或 mov 视频");
      return;
    }
    onVideoDrop(file);
  });
}

function isSupportedVideoFile(file) {
  if (!file) return false;
  if (["video/mp4", "video/quicktime"].includes(file.type)) return true;
  return /\.(mp4|mov)$/i.test(file.name || "");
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
    updateWorksSummary(activeItems.length, worksData.total);
    const nextSignature = createWorksRenderSignature(items, activeItems);
    if (!options.force && nextSignature === worksRenderSignature) {
      updateActiveJobCards(activeItems);
      return;
    }
    worksRenderSignature = nextSignature;
    renderWorks(items, activeItems);
  } catch (err) {
    worksRenderSignature = "";
    works.innerHTML = `<div class="work-meta">作品读取失败：${escapeHtml(err.message)}</div>`;
  } finally {
    worksRequestInFlight = false;
  }
}

function updateWorksSummary(activeCount, completedCount) {
  const active = Math.max(0, Number.parseInt(activeCount, 10) || 0);
  const completed = Math.max(0, Number.parseInt(completedCount, 10) || 0);
  worksSummary.textContent = `${active} 生成中 / ${completed} 已完成`;
}

function createWorksRenderSignature(items, activeItems) {
  return JSON.stringify({
    items: items.map((item) => ({
      id: item.id,
      output: item.output,
      prompt: item.prompt,
      resolution: item.resolution,
      steps: item.steps,
      mode: item.mode,
      referenceImageCount: (item.reference_images || []).length,
      referenceVideoCount: (item.reference_videos || []).length,
      created_at: item.created_at,
      elapsed_seconds: item.elapsed_seconds,
    })),
    activeItems: activeItems.map((item) => ({
      id: item.id,
      status: item.status,
      prompt: item.prompt,
      resolution: item.resolution,
      steps: item.steps,
      mode: item.mode,
      referenceImageCount: (item.reference_images || []).length,
      referenceVideoCount: (item.reference_videos || []).length,
      created_at: item.created_at,
      queue_position: item.queue_position,
      jobs_ahead: item.jobs_ahead,
      warning: item.warning?.message || "",
    })),
  });
}

function findHistoryWork(id) {
  return historyWorks.find((item) => item.id === id) || null;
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
  const reserveGb = data.policy?.vram_reserve_gb;
  gpuUsage.textContent = gpu
    ? `${formatPercent(gpu.percent)} · 显存 ${formatPercent(gpu.memory_percent)} · 预留 ${formatGb(reserveGb)}`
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

function referenceModeLabel(item) {
  const imageCount = (item.reference_images || []).length;
  const videoCount = (item.reference_videos || []).length;
  const parts = [];
  if (imageCount) parts.push(`${imageCount} 张图`);
  if (videoCount) parts.push(`${videoCount} 个视频`);
  return parts.length ? `多参考素材 · ${parts.join(" · ")}` : "多参考素材";
}

function renderWorks(items, activeItems = []) {
  historyWorks = items;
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
      ? referenceModeLabel(item)
      : "首尾帧";
    return `
      <article class="work-card${item.output === activeWorkOutput ? " work-card-selected" : ""}" data-id="${escapeHtml(item.id)}" data-output="${escapeHtml(item.output)}" tabindex="0" role="button" aria-label="在输出面板播放作品">
        <div class="work-thumb">
          <span class="work-thumb-fallback-label">视频预览</span>
          <video data-work-thumbnail data-src="${escapeHtml(item.output)}#t=0.12" muted playsinline preload="metadata"></video>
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
  hydrateWorkThumbnails();
  updateActiveJobCards(activeItems);
  if (document.body.dataset.mobileSection === "works") {
    loadInitialWorkThumbnails();
  }
}

function renderAllVideoItem(item) {
  const timestamp = Number(item.created_at);
  const when = Number.isFinite(timestamp) ? new Date(timestamp * 1000).toLocaleString() : "时间未知";
  const elapsed = Number(item.elapsed_seconds) > 0
    ? ` · 耗时 ${formatDuration(Math.round(item.elapsed_seconds))}`
    : "";
  let detailText;
  let promptText;
  if (item.has_metadata) {
    const modeLabel = item.mode === "references"
      ? referenceModeLabel(item)
      : "首尾帧";
    const details = [modeLabel, item.resolution];
    if (Number.isFinite(Number(item.steps))) details.push(`${item.steps} steps`);
    detailText = details.filter(Boolean).join(" · ");
    promptText = item.prompt || item.filename;
  } else {
    detailText = `历史视频文件 · ${item.filename}`;
    promptText = "该视频早于当前作品索引，仅保留视频文件与生成时间。";
  }
  return `
    <article class="all-video-card" data-all-video-id="${escapeHtml(item.id)}" data-all-video-filename="${escapeHtml(item.filename)}">
      <video data-all-video data-src="${escapeHtml(item.output)}" controls playsinline preload="none" aria-label="${escapeHtml(when)}生成的视频"></video>
      <div class="all-video-info">
        <div class="work-meta">${escapeHtml(when)}${escapeHtml(elapsed)}</div>
        <div class="work-meta">${escapeHtml(detailText)}</div>
        <div class="all-video-prompt">${escapeHtml(promptText)}</div>
      </div>
    </article>
  `;
}

function updateAllVideosHeader() {
  allVideosCount.textContent = allVideosLoading && !allVideosItems.length
    ? "正在读取视频..."
    : `已显示 ${allVideosItems.length} / 共 ${allVideosTotal} 个视频`;
  videoOrderButtons.forEach((button) => {
    const isActive = button.dataset.videoOrder === allVideosOrder;
    button.classList.toggle("active", isActive);
    button.setAttribute("aria-pressed", String(isActive));
  });
}

function updateAllVideosLoadState() {
  allVideosContent.querySelector("[data-all-videos-load-state]")?.remove();
  let message = "";
  let stateClass = "";
  if (allVideosLoadError) {
    message = `视频加载失败：${allVideosLoadError}`;
    stateClass = " error";
  } else if (allVideosLoading) {
    message = "正在加载 100 个视频...";
  } else if (!allVideosItems.length && !allVideosHasMore) {
    message = "还没有历史视频。";
  } else if (allVideosHasMore) {
    message = "继续向下滚动加载更多";
  } else {
    message = `已加载全部 ${allVideosItems.length} 个视频`;
  }
  allVideosContent.insertAdjacentHTML(
    "beforeend",
    `<div class="all-videos-load-state${stateClass}" data-all-videos-load-state>${escapeHtml(message)}</div>`,
  );
  updateAllVideosHeader();
}

function hydrateAllVideos(videos) {
  const loadVideo = (videoElement) => {
    if (videoElement.src || !videoElement.dataset.src) return;
    bindVideoAspectRatio(videoElement);
    videoElement.preload = "metadata";
    videoElement.src = videoElement.dataset.src;
  };

  if (!("IntersectionObserver" in window)) {
    videos.forEach(loadVideo);
    return;
  }

  if (!allVideosObserver) {
    allVideosObserver = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        allVideosObserver.unobserve(entry.target);
        loadVideo(entry.target);
      });
    }, { root: allVideosContent, rootMargin: "320px 0px" });
  }
  videos.forEach((videoElement) => allVideosObserver.observe(videoElement));
}

function bindVideoAspectRatio(videoElement) {
  if (videoElement.dataset.aspectRatioBound) return;
  videoElement.dataset.aspectRatioBound = "1";
  videoElement.addEventListener("loadedmetadata", () => syncVideoAspectRatio(videoElement));
  if (videoElement.readyState >= 1) syncVideoAspectRatio(videoElement);
}

function syncVideoAspectRatio(videoElement) {
  const width = Number(videoElement.videoWidth);
  const height = Number(videoElement.videoHeight);
  if (!(width > 0 && height > 0)) return;
  videoElement.style.setProperty("--video-aspect-ratio", `${width} / ${height}`);
  if (videoElement === video) {
    outputVideoWidth = width;
    outputVideoHeight = height;
    fitOutputVideo();
  }
}

function fitOutputVideo() {
  if (!(outputVideoWidth > 0 && outputVideoHeight > 0 && stage?.clientWidth && stage.clientHeight)) return;
  const videoRatio = outputVideoWidth / outputVideoHeight;
  const stageRatio = stage.clientWidth / stage.clientHeight;
  video.classList.toggle("video-fit-height", videoRatio < stageRatio);
}

function appendAllVideoItems(items) {
  if (!items.length) return;
  allVideosContent.querySelector("[data-all-videos-load-state]")?.remove();
  const startIndex = allVideosContent.querySelectorAll(".all-video-card").length;
  allVideosContent.insertAdjacentHTML("beforeend", items.map(renderAllVideoItem).join(""));
  const videos = [...allVideosContent.querySelectorAll("[data-all-video]")].slice(startIndex);
  hydrateAllVideos(videos);
}

async function loadNextAllVideos() {
  if (allVideosLoading || !allVideosHasMore || allVideosModal.hidden) return;
  const token = allVideosLoadToken;
  allVideosLoading = true;
  allVideosLoadError = "";
  updateAllVideosLoadState();
  try {
    const params = new URLSearchParams({
      offset: String(allVideosNextOffset),
      limit: String(ALL_VIDEOS_PAGE_SIZE),
      order: allVideosOrder,
    });
    const res = await fetch(`/api/videos?${params}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "视频读取失败");
    if (token !== allVideosLoadToken || allVideosModal.hidden) return;

    const knownFiles = new Set(allVideosItems.map((item) => item.filename));
    const newItems = (data.items || []).filter((item) => !knownFiles.has(item.filename));
    allVideosItems.push(...newItems);
    allVideosTotal = Number(data.total) || 0;
    allVideosNextOffset = Number(data.next_offset) || allVideosItems.length;
    allVideosHasMore = Boolean(data.has_more);
    appendAllVideoItems(newItems);
  } catch (err) {
    if (token !== allVideosLoadToken || allVideosModal.hidden) return;
    allVideosLoadError = err.message;
    allVideosHasMore = false;
  } finally {
    if (token === allVideosLoadToken) {
      allVideosLoading = false;
      updateAllVideosLoadState();
    }
  }
}

function resetAllVideos() {
  allVideosLoadToken += 1;
  allVideosObserver?.disconnect();
  allVideosObserver = null;
  allVideosContent.querySelectorAll("video").forEach((videoElement) => videoElement.pause());
  allVideosItems = [];
  allVideosTotal = 0;
  allVideosNextOffset = 0;
  allVideosHasMore = true;
  allVideosLoading = false;
  allVideosLoadError = "";
  allVideosContent.innerHTML = "";
  allVideosContent.scrollTop = 0;
  updateAllVideosHeader();
  loadNextAllVideos();
}

function openAllVideos() {
  closeWorkMenus();
  allVideosModal.hidden = false;
  resetAllVideos();
  closeAllVideosButton.focus();
}

function closeAllVideos() {
  if (allVideosModal.hidden) return;
  allVideosLoadToken += 1;
  allVideosLoading = false;
  allVideosObserver?.disconnect();
  allVideosObserver = null;
  allVideosContent.querySelectorAll("video").forEach((videoElement) => {
    videoElement.pause();
    videoElement.removeAttribute("src");
    videoElement.load();
  });
  allVideosModal.hidden = true;
  showAllVideosButton.focus();
}

function setAllVideosOrder(order) {
  if (order !== "asc" && order !== "desc") return;
  if (order === allVideosOrder) return;
  allVideosOrder = order;
  resetAllVideos();
}

function loadMoreAllVideosNearBottom() {
  const remaining = allVideosContent.scrollHeight - allVideosContent.scrollTop - allVideosContent.clientHeight;
  if (remaining <= 800) loadNextAllVideos();
}

function formatActiveJobQueueText(item) {
  const runText = formatSeconds(item.run_seconds);
  return item.status === "running"
    ? runText
      ? `正在生成 · 已运行 ${runText}`
      : "正在生成"
    : Number(item.jobs_ahead) > 0
      ? `等待生成中 · 前方 ${Number(item.jobs_ahead)} 个`
      : "等待生成中";
}

function renderActiveJobCard(item) {
  const when = new Date(item.created_at * 1000).toLocaleString();
  const modeLabel = item.mode === "references"
    ? referenceModeLabel(item)
    : "首尾帧";
  const queueText = formatActiveJobQueueText(item);
  const warningMarkup = item.warning?.message
    ? `<div class="work-meta" data-active-warning>${escapeHtml(item.warning.message)}</div>`
    : "";
  return `
    <article class="work-card work-card-active" data-active-job-id="${escapeHtml(item.id)}" data-status="${escapeHtml(item.status)}" aria-label="正在生成的任务">
      <div class="work-thumb work-thumb-waiting">
        <span class="wait-spinner" aria-hidden="true"></span>
        <span class="work-wait-label">${escapeHtml(statusLabel(item.status))}</span>
      </div>
      <div class="work-body">
        <div class="work-meta" data-active-queue-text>${escapeHtml(queueText)}</div>
        ${warningMarkup}
        <div class="work-meta">${escapeHtml(modeLabel)} · ${escapeHtml(item.resolution)} · ${escapeHtml(String(item.steps))} steps</div>
        <div class="work-prompt">${escapeHtml(item.prompt)}</div>
        <div class="work-meta">提交于 ${escapeHtml(when)}</div>
      </div>
    </article>
  `;
}

function updateActiveJobCards(activeItems) {
  activeItems.forEach((item) => {
    const card = works.querySelector(`[data-active-job-id="${cssEscape(item.id)}"]`);
    const queueText = card?.querySelector("[data-active-queue-text]");
    if (queueText) queueText.textContent = formatActiveJobQueueText(item);
    const warning = card?.querySelector("[data-active-warning]");
    if (warning && item.warning?.message) warning.textContent = item.warning.message;
  });
}

function playWorkInOutput(src) {
  if (!src) return;
  activeWorkOutput = src;
  setMobileSection("output");
  closeWorkMenus();
  hideWaitingState();
  stopTimer(false);
  if (video.getAttribute("src") !== src) {
    video.src = src;
  }
  video.hidden = false;
  video.controls = true;
  emptyState.hidden = true;
  download.href = src;
  download.download = src.split("/").pop() || "MiniMax_H3.mp4";
  download.hidden = false;
  updateActiveWorkCard();
  updateOutputWorkLabel();
  timerText.textContent = "历史作品预览";
  comfortText.textContent = "可在输出面板播放，也可点击播放器自带全屏按钮全屏。";
  video.focus();
  video.play().catch(() => {});
}

function isHistoryWorkPlaybackActive() {
  return Boolean(activeWorkOutput);
}

function updateActiveWorkCard() {
  document.querySelectorAll(".work-card[data-output]").forEach((card) => {
    card.classList.toggle("work-card-selected", card.dataset.output === activeWorkOutput);
  });
}

function updateOutputWorkLabel() {
  const index = historyWorks.findIndex((item) => item.output === activeWorkOutput);
  jobText.textContent = index >= 0
    ? `正在预览历史作品 ${index + 1}/${historyWorks.length}`
    : "正在预览历史作品";
}

function switchOutputWork(direction) {
  const currentIndex = historyWorks.findIndex((item) => item.output === activeWorkOutput);
  if (currentIndex < 0) return;
  const targetIndex = currentIndex + direction;
  if (targetIndex < 0 || targetIndex >= historyWorks.length) {
    showSwipeFeedback(targetIndex < 0 ? "已是第一条作品" : "已是最后一条作品");
    return;
  }

  video.classList.remove("work-swipe-next", "work-swipe-previous");
  void video.offsetWidth;
  video.classList.add(direction > 0 ? "work-swipe-next" : "work-swipe-previous");
  playWorkInOutput(historyWorks[targetIndex].output);
  showSwipeFeedback(`第 ${targetIndex + 1} / ${historyWorks.length} 个作品`);
}

function showSwipeFeedback(message) {
  if (!swipeFeedback) return;
  swipeFeedback.textContent = message;
  swipeFeedback.hidden = false;
  clearTimeout(swipeFeedbackTimer);
  swipeFeedbackTimer = window.setTimeout(() => {
    swipeFeedback.hidden = true;
  }, 1200);
}

function bindOutputSwipe() {
  if (!stage) return;
  const options = { passive: true, capture: true };
  const begin = (clientX, clientY) => {
    if (!window.matchMedia("(max-width: 760px)").matches || isOutputVideoFullscreen()) return;
    outputTouchStart = { x: clientX, y: clientY };
  };
  const finish = (clientX, clientY) => {
    if (!outputTouchStart || !window.matchMedia("(max-width: 760px)").matches || isOutputVideoFullscreen()) {
      outputTouchStart = null;
      return;
    }
    const deltaX = clientX - outputTouchStart.x;
    const deltaY = clientY - outputTouchStart.y;
    outputTouchStart = null;
    if (Math.abs(deltaX) < 56 || Math.abs(deltaX) <= Math.abs(deltaY) * 1.2) return;
    switchOutputWork(deltaX < 0 ? 1 : -1);
  };

  if (window.PointerEvent) {
    stage.addEventListener("pointerdown", (event) => {
      if (event.pointerType !== "touch") return;
      outputPointerId = event.pointerId;
      begin(event.clientX, event.clientY);
    }, options);
    stage.addEventListener("pointerup", (event) => {
      if (event.pointerId !== outputPointerId) return;
      outputPointerId = null;
      finish(event.clientX, event.clientY);
    }, options);
    stage.addEventListener("pointercancel", () => {
      outputPointerId = null;
      outputTouchStart = null;
    }, options);
    return;
  }

  stage.addEventListener("touchstart", (event) => {
    const touch = event.touches[0];
    if (touch) begin(touch.clientX, touch.clientY);
  }, options);
  stage.addEventListener("touchend", (event) => {
    const touch = event.changedTouches[0];
    if (touch) finish(touch.clientX, touch.clientY);
  }, options);
  stage.addEventListener("touchcancel", () => {
    outputTouchStart = null;
  }, options);
}

function isOutputVideoFullscreen() {
  return Boolean(document.fullscreenElement || document.webkitFullscreenElement || video.webkitDisplayingFullscreen);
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
      <button type="button" data-reedit="${escapeHtml(menuId)}" role="menuitem">重新编辑</button>
      <button type="button" data-copy-prompt="${escapeHtml(menuId)}" role="menuitem">复制提示词</button>
      <a href="${escapeHtml(button.dataset.output)}" download role="menuitem">下载</a>
      <button class="danger" type="button" data-delete="${escapeHtml(menuId)}" role="menuitem">删除</button>
    </div>
  `;
  workMenuLayer.hidden = false;
  positionWorkMenu(button);

  workMenuLayer.querySelector("[data-reedit]")?.addEventListener("click", (event) => {
    event.stopPropagation();
    reeditWork(menuId);
  });
  workMenuLayer.querySelector("[data-copy-prompt]")?.addEventListener("click", (event) => {
    event.stopPropagation();
    copyWorkPrompt(menuId, event.currentTarget);
  });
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

async function reeditWork(id) {
  const item = findHistoryWork(id);
  if (!item) {
    alert("没有找到这个历史作品");
    closeWorkMenus();
    return;
  }

  closeWorkMenus();
  setMobileSection("create");
  promptInput.value = item.prompt || "";
  if (item.resolution) resolutionInput.value = item.resolution;
  if (Number.isFinite(Number(item.duration))) durationInput.value = item.duration;
  if (Number.isFinite(Number(item.steps))) stepsInput.value = item.steps;
  seedInput.value = item.seed ?? "";
  showUploadMessage("正在回填历史作品...");

  const failedAssets = [];
  try {
    clearKeyframeInputs();
    clearReferenceSlots();
    clearReferenceVideoSlots();
    clearReferenceAudioSlots();

    if (item.mode === "references") {
      setMode("references");
      clearReferenceSlots();
      await restoreReferenceImages(item.reference_images || [], failedAssets);
      await restoreReferenceVideos(item.reference_videos || [], failedAssets);
      await restoreReferenceAudios(item.reference_audios || [], failedAssets);
    } else {
      setMode("keyframes");
      await restoreKeyframeImage(item.first_frame, firstFrameInput, firstPreview, firstRemove, "first_frame.png", failedAssets);
      await restoreKeyframeImage(item.last_frame, lastFrameInput, lastPreview, lastRemove, "last_frame.png", failedAssets);
    }

    const okText = "已回填历史作品，可以继续编辑后重新生成。";
    showUploadMessage(failedAssets.length ? `${okText} ${failedAssets.length} 个参考素材未能回填。` : okText);
  } catch (err) {
    showUploadMessage(`已回填提示词，但参考素材回填失败：${err.message}`);
  }
}

async function restoreReferenceImages(imagePaths, failedImages) {
  if (!imagePaths.length) {
    addReferenceSlot();
    return;
  }

  const limitedPaths = imagePaths.slice(0, 9);
  limitedPaths.forEach(() => addReferenceSlot());
  await Promise.all(limitedPaths.map(async (imagePath, index) => {
    try {
      const file = await fetchReferenceImageFile(imagePath, `reference_${index + 1}.png`);
      await setReferenceSlotFile(referenceSlots[index], file);
    } catch {
      failedImages.push(imagePath);
    }
  }));
}

async function restoreReferenceVideos(videoPaths, failedAssets) {
  const limitedPaths = videoPaths.slice(0, 3);
  limitedPaths.forEach(() => addReferenceVideoSlot());
  await Promise.all(limitedPaths.map(async (videoPath, index) => {
    try {
      const file = await fetchReferenceAssetFile(videoPath, `reference_video_${index + 1}.mp4`);
      setReferenceVideoSlotFile(referenceVideoSlots[index], file);
    } catch {
      failedAssets.push(videoPath);
    }
  }));
}

async function restoreReferenceAudios(audioPaths, failedAssets) {
  for (const [index, audioPath] of audioPaths.slice(0, 3).entries()) {
    try { addReferenceAudioFiles([await fetchReferenceAssetFile(audioPath, `reference_audio_${index + 1}.mp3`)]); }
    catch { failedAssets.push(audioPath); }
  }
}

async function restoreKeyframeImage(imagePath, input, preview, removeButton, fallbackName, failedImages) {
  if (!imagePath) return;
  try {
    const file = await fetchReferenceImageFile(imagePath, fallbackName);
    setFileInput(input, file);
  } catch {
    failedImages.push(imagePath);
    resetUploadPreview(input, preview, removeButton);
  }
}

async function fetchReferenceImageFile(imagePath, fallbackName) {
  return fetchReferenceAssetFile(imagePath, fallbackName);
}

async function fetchReferenceAssetFile(assetPath, fallbackName) {
  const res = await fetch(referenceInputUrl(assetPath));
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || "参考素材读取失败");
  }
  const blob = await res.blob();
  const filename = String(assetPath || "").split("/").pop() || fallbackName;
  return new File([blob], filename, { type: blob.type || referenceMimeFromName(filename) });
}

function referenceInputUrl(assetPath) {
  return `/api/reference-input/${String(assetPath || "").split("/").map(encodeURIComponent).join("/")}`;
}

function referenceMimeFromName(filename) {
  if (/\.mp4$/i.test(filename)) return "video/mp4";
  if (/\.mov$/i.test(filename)) return "video/quicktime";
  if (/\.webp$/i.test(filename)) return "image/webp";
  if (/\.jpe?g$/i.test(filename)) return "image/jpeg";
  return "image/png";
}

async function copyWorkPrompt(id, feedbackButton) {
  const item = findHistoryWork(id);
  if (!item) {
    alert("没有找到这个历史作品");
    closeWorkMenus();
    return;
  }

  try {
    await writeClipboardText(item.prompt || "");
    if (feedbackButton) feedbackButton.textContent = "已复制";
    setTimeout(closeWorkMenus, 500);
  } catch (err) {
    alert(`复制失败：${err.message}`);
  }
}

async function writeClipboardText(text) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }

  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.style.position = "fixed";
  textarea.style.left = "-9999px";
  document.body.appendChild(textarea);
  textarea.focus();
  textarea.select();
  const ok = document.execCommand("copy");
  textarea.remove();
  if (!ok) throw new Error("浏览器拒绝访问剪贴板");
}

function hydrateWorkThumbnails() {
  const videos = document.querySelectorAll("[data-work-thumbnail]");
  if (!videos.length) return;
  if (!("IntersectionObserver" in window)) {
    videos.forEach(loadWorkThumbnail);
    return;
  }
  if (!workThumbnailObserver) {
    workThumbnailObserver = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        workThumbnailObserver.unobserve(entry.target);
        loadWorkThumbnail(entry.target);
      });
    }, { root: works, rootMargin: "180px 0px" });
  }
  videos.forEach((videoElement) => workThumbnailObserver.observe(videoElement));
}

function loadInitialWorkThumbnails(limit = 8) {
  Array.from(document.querySelectorAll("[data-work-thumbnail]"))
    .filter((videoElement) => !videoElement.dataset.thumbnailLoading)
    .slice(0, limit)
    .forEach(loadWorkThumbnail);
}

function loadWorkThumbnail(videoElement) {
  if (videoElement.dataset.thumbnailLoading) return;
  videoElement.dataset.thumbnailLoading = "1";
  videoElement.addEventListener("loadedmetadata", () => seekWorkThumbnail(videoElement), { once: true });
  videoElement.addEventListener("loadeddata", () => markWorkThumbnailLoaded(videoElement), { once: true });
  videoElement.addEventListener("seeked", () => captureWorkThumbnail(videoElement), { once: true });
  videoElement.addEventListener("error", () => markWorkThumbnailFallback(videoElement), { once: true });
  videoElement.src = videoElement.dataset.src;
  videoElement.load();
}

function seekWorkThumbnail(videoElement) {
  const duration = Number(videoElement.duration);
  const target = Number.isFinite(duration) && duration > 0.3 ? Math.min(0.18, duration / 4) : 0;
  try {
    videoElement.currentTime = target;
  } catch {
    markWorkThumbnailLoaded(videoElement);
  }
}

function captureWorkThumbnail(videoElement) {
  if (!videoElement.videoWidth || !videoElement.videoHeight) {
    markWorkThumbnailLoaded(videoElement);
    return;
  }
  try {
    const canvas = document.createElement("canvas");
    const maxWidth = 520;
    const scale = Math.min(1, maxWidth / videoElement.videoWidth);
    canvas.width = Math.max(1, Math.round(videoElement.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(videoElement.videoHeight * scale));
    const context = canvas.getContext("2d");
    context.drawImage(videoElement, 0, 0, canvas.width, canvas.height);
    videoElement.poster = canvas.toDataURL("image/jpeg", 0.78);
  } catch {
    // Same-origin videos can be drawn to canvas; if a browser refuses, keep the loaded video frame.
  }
  markWorkThumbnailLoaded(videoElement);
}

function markWorkThumbnailLoaded(videoElement) {
  const thumb = videoElement.closest(".work-thumb");
  thumb?.classList.add("has-thumbnail");
}

function markWorkThumbnailFallback(videoElement) {
  const thumb = videoElement.closest(".work-thumb");
  thumb?.classList.add("thumbnail-failed");
}

function setMobileSection(section) {
  document.body.dataset.mobileSection = section;
  mobileDockButtons.forEach((button) => {
    const isActive = button.dataset.mobileTarget === section;
    button.classList.toggle("active", isActive);
    button.setAttribute("aria-pressed", String(isActive));
  });
  closeWorkMenus();
  if (section === "works") {
    requestAnimationFrame(() => {
      hydrateWorkThumbnails();
      loadInitialWorkThumbnails();
    });
  }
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

function cssEscape(value) {
  if (window.CSS?.escape) return CSS.escape(String(value));
  return String(value).replaceAll("\\", "\\\\").replaceAll('"', '\\"');
}

refreshButton.addEventListener("click", refreshStatus);
generateButton.addEventListener("click", startGenerate);
refreshWorksButton.addEventListener("click", () => loadWorks({ force: true }));
showAllVideosButton.addEventListener("click", openAllVideos);
closeAllVideosButton.addEventListener("click", closeAllVideos);
videoOrderButtons.forEach((button) => {
  button.addEventListener("click", () => setAllVideosOrder(button.dataset.videoOrder));
});
document.addEventListener("click", closeWorkMenus);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !document.fullscreenElement) closeAllVideos();
});
works.addEventListener("scroll", closeWorkMenus);
allVideosContent.addEventListener("scroll", loadMoreAllVideosNearBottom);
window.addEventListener("resize", closeWorkMenus);
window.addEventListener("resize", fitOutputVideo);
modeTabs.forEach((tab) => {
  tab.addEventListener("click", () => setMode(tab.dataset.mode));
});
mobileDockButtons.forEach((button) => {
  button.addEventListener("click", () => setMobileSection(button.dataset.mobileTarget));
});
addReferenceButton.addEventListener("click", () => referenceFilesInput.click());
referenceFilesInput.addEventListener("change", () => {
  addReferenceFiles(referenceFilesInput.files).finally(() => {
    referenceFilesInput.value = "";
  });
});
addReferenceVideoButton.addEventListener("click", () => referenceVideoFilesInput.click());
referenceVideoFilesInput.addEventListener("change", () => {
  addReferenceVideoFiles(referenceVideoFilesInput.files);
  referenceVideoFilesInput.value = "";
});
addReferenceAudioButton.addEventListener("click", () => referenceAudioFilesInput.click());
referenceAudioFilesInput.addEventListener("change", () => {
  addReferenceAudioFiles(referenceAudioFilesInput.files);
  referenceAudioFilesInput.value = "";
});
bindUploadBox(firstUploadBox, firstFrameInput);
bindUploadBox(lastUploadBox, lastFrameInput);
bindUploadDrop(firstUploadBox, (file) => setFileInput(firstFrameInput, file));
bindUploadDrop(lastUploadBox, (file) => setFileInput(lastFrameInput, file));
bindRemoveUpload(firstRemove, firstFrameInput, firstPreview);
bindRemoveUpload(lastRemove, lastFrameInput, lastPreview);
bindPreview(firstFrameInput, firstPreview, firstRemove);
bindPreview(lastFrameInput, lastPreview, lastRemove);
bindOutputSwipe();
bindReferenceHoverPreview();
bindVideoAspectRatio(video);
if ("ResizeObserver" in window) {
  new ResizeObserver(fitOutputVideo).observe(stage);
}

setMobileSection("create");
setMode(activeMode);
loadConfig().then(refreshStatus);
startWorksPolling();
startResourcePolling();
