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
const download = document.querySelector("#download");
const timerText = document.querySelector("#timerText");
const comfortText = document.querySelector("#comfortText");
const works = document.querySelector("#works");
const resourceUpdated = document.querySelector("#resourceUpdated");
const cpuUsage = document.querySelector("#cpuUsage");
const memoryUsage = document.querySelector("#memoryUsage");
const diskUsage = document.querySelector("#diskUsage");
const gpuUsage = document.querySelector("#gpuUsage");
const workViewer = document.querySelector("#workViewer");
const workViewerVideo = document.querySelector("#workViewerVideo");
const workViewerClose = document.querySelector("#workViewerClose");

const samplePrompt = `Realistic cinematic city rooftop chase at rainy dusk, practical film photography, anamorphic lens, shallow depth of field, film grain, fast hard cuts, a protagonist leaps between buildings while pursuers close in, wind and distant traffic, tense percussion and city ambience, no text, no logos, no subtitles.`;

promptInput.value = samplePrompt;
let activeTimer = null;
let resourceTimer = null;
let resourceRequestInFlight = false;
let activeMode = "keyframes";
const referenceSlots = [];
const RESOURCE_REFRESH_MS = 1000;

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
  const validationError = validateBeforeSubmit();
  if (validationError) {
    jobText.textContent = validationError;
    emptyState.hidden = false;
    emptyState.textContent = validationError;
    comfortText.textContent = "请补齐必填内容后再提交。";
    return;
  }

  generateButton.disabled = true;
  jobText.textContent = "任务已提交";
  video.hidden = true;
  download.hidden = true;
  emptyState.hidden = false;
  emptyState.textContent = "H3 正在生成，这可能需要几分钟。";
  comfortText.textContent = "任务已进入队列，低显存模式下模型会分段换入，请保持页面打开。";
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
    startTimer(data.created_at);
    pollJob(data.id);
  } catch (err) {
    jobText.textContent = err.message;
    emptyState.textContent = `任务提交失败：${err.message}`;
    comfortText.textContent = "提交没有进入生成队列，请按提示修正后重试。";
    generateButton.disabled = false;
    stopTimer();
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

async function pollJob(jobId) {
  try {
    const res = await fetch(`/api/jobs/${jobId}`);
    const data = await res.json();
    jobText.textContent = `${statusLabel(data.status)} - ${data.message}`;
    startTimer(data.created_at);

    if (data.status === "done") {
      const src = `${data.output}?t=${Date.now()}`;
      video.src = src;
      download.href = src;
      download.download = "MiniMax_H3.mp4";
      video.hidden = false;
      download.hidden = false;
      emptyState.hidden = true;
      generateButton.disabled = false;
      comfortText.textContent = `生成完成，耗时 ${formatDuration(Math.round(data.elapsed_seconds || 0))}。`;
      timerText.textContent = `生成耗时 ${formatDuration(Math.round(data.elapsed_seconds || 0))}`;
      stopTimer(false);
      loadWorks();
      return;
    }

    if (data.status === "error") {
      emptyState.textContent = data.error || "生成失败，请查看 logs/comfyui.log";
      generateButton.disabled = false;
      comfortText.textContent = "任务失败了，日志里会保留原因。";
      stopTimer(false);
      return;
    }

    setTimeout(() => pollJob(jobId), 5000);
  } catch (err) {
    jobText.textContent = `轮询失败：${err.message}`;
    generateButton.disabled = false;
    stopTimer(false);
  }
}

function statusLabel(status) {
  return { queued: "排队中", running: "生成中", done: "已完成", error: "失败" }[status] || status;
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
  };
  referenceSlots.push(slot);
  renderReferenceSlots();
}

function removeReferenceSlot(index) {
  const [slot] = referenceSlots.splice(index, 1);
  if (slot?.previewUrl) URL.revokeObjectURL(slot.previewUrl);
  renderReferenceSlots();
}

function renderReferenceSlots() {
  referenceGrid.innerHTML = "";
  referenceSlots.forEach((slot, index) => {
    const field = document.createElement("div");
    field.className = "upload-field";

    const label = document.createElement("span");
    label.textContent = `<Picture ${index + 1}>`;

    const box = document.createElement("button");
    box.className = `upload-box${slot.file ? " has-image" : ""}`;
    box.type = "button";
    box.setAttribute("aria-label", `选择参考图 ${index + 1}`);

    const img = document.createElement("img");
    img.alt = "";
    img.hidden = !slot.file;
    if (slot.previewUrl) img.src = slot.previewUrl;

    const placeholder = document.createElement("span");
    placeholder.className = "upload-placeholder";
    placeholder.textContent = slot.file ? "点击或拖入替换" : "点击或拖入图片";

    const remove = document.createElement("button");
    remove.className = "upload-remove";
    remove.type = "button";
    remove.title = `移除参考图 ${index + 1}`;
    remove.textContent = "移除";

    const input = document.createElement("input");
    input.className = "file-input";
    input.type = "file";
    input.accept = "image/png,image/jpeg,image/webp";

    box.append(img, placeholder);
    field.append(label, box, remove, input);
    referenceGrid.appendChild(field);

    box.addEventListener("click", (event) => {
      event.stopPropagation();
      input.click();
    });
    bindUploadDrop(box, (file) => setReferenceSlotFile(slot, file));
    remove.addEventListener("click", (event) => {
      event.stopPropagation();
      removeReferenceSlot(index);
    });
    input.addEventListener("change", () => {
      const file = input.files[0];
      if (!file) return;
      setReferenceSlotFile(slot, file);
    });
  });
  addReferenceButton.disabled = referenceSlots.length >= 9;
  const selectedReferenceCount = referenceSlots.filter((slot) => slot.file).length;
  referenceHint.textContent = selectedReferenceCount
    ? `已选择 ${selectedReferenceCount} 张参考图；提示词中用 <Picture 1>、<Picture 2> 引用。`
    : "至少上传 1 张参考图，最多 9 张；提示词中用 <Picture 1>、<Picture 2> 引用。";
}

function setReferenceSlotFile(slot, file) {
  if (!isSupportedImageFile(file)) {
    showUploadMessage("参考图只支持 png、jpg、jpeg 或 webp");
    return;
  }
  if (slot.previewUrl) URL.revokeObjectURL(slot.previewUrl);
  slot.file = file;
  slot.previewUrl = URL.createObjectURL(file);
  renderReferenceSlots();
}

async function loadWorks() {
  try {
    const res = await fetch("/api/works");
    const data = await res.json();
    renderWorks(data.items || []);
  } catch (err) {
    works.innerHTML = `<div class="work-meta">作品读取失败：${escapeHtml(err.message)}</div>`;
  }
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

function renderWorks(items) {
  if (!items.length) {
    works.innerHTML = `<div class="work-meta">还没有历史作品。</div>`;
    return;
  }
  works.innerHTML = items.map((item) => {
    const when = new Date(item.created_at * 1000).toLocaleString();
    const elapsed = item.elapsed_seconds ? formatDuration(Math.round(item.elapsed_seconds)) : "未知";
    const modeLabel = item.mode === "references"
      ? `多参考图 · ${(item.reference_images || []).length} 张`
      : "首尾帧";
    return `
      <article class="work-card" data-id="${escapeHtml(item.id)}" data-output="${escapeHtml(item.output)}" tabindex="0" role="button" aria-label="全屏浏览作品">
        <div class="work-thumb">
          <video src="${escapeHtml(item.output)}" muted playsinline preload="metadata"></video>
          <span class="work-play-mark" aria-hidden="true"></span>
        </div>
        <div class="work-menu">
          <button class="menu-trigger" type="button" data-menu="${escapeHtml(item.id)}" aria-label="作品菜单">⋯</button>
          <div class="menu-panel" hidden>
            <a href="${escapeHtml(item.output)}" download>下载</a>
            <button class="danger" type="button" data-delete="${escapeHtml(item.id)}">删除</button>
          </div>
        </div>
        <div class="work-body">
          <div class="work-meta">${escapeHtml(when)} · 耗时 ${escapeHtml(elapsed)}</div>
          <div class="work-meta">${escapeHtml(modeLabel)} · ${escapeHtml(item.resolution)} · ${escapeHtml(String(item.steps))} steps</div>
          <div class="work-prompt">${escapeHtml(item.prompt)}</div>
        </div>
      </article>
    `;
  }).join("");
  document.querySelectorAll("[data-menu]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      const panel = button.nextElementSibling;
      const shouldOpen = panel.hidden;
      closeWorkMenus();
      panel.hidden = !shouldOpen;
    });
  });
  document.querySelectorAll("[data-delete]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      deleteWork(button.dataset.delete);
    });
  });
  document.querySelectorAll("[data-output]").forEach((card) => {
    card.addEventListener("click", (event) => {
      if (event.target.closest(".work-menu")) return;
      openWorkViewer(card.dataset.output);
    });
    card.addEventListener("keydown", (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      openWorkViewer(card.dataset.output);
    });
  });
}

function closeWorkMenus() {
  document.querySelectorAll(".menu-panel").forEach((panel) => {
    panel.hidden = true;
  });
}

async function deleteWork(id) {
  const res = await fetch(`/api/works/${id}`, { method: "DELETE" });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    alert(data.detail || "删除失败");
    return;
  }
  loadWorks();
}

async function openWorkViewer(src) {
  closeWorkMenus();
  workViewerVideo.src = src;
  workViewer.hidden = false;
  document.body.classList.add("viewer-open");
  workViewerVideo.focus();
  try {
    await workViewer.requestFullscreen();
  } catch {
    // 浏览器可能拒绝全屏请求，保留覆盖层浏览。
  }
}

function closeWorkViewer(exitFullscreen = true) {
  if (workViewer.hidden) return;
  workViewerVideo.pause();
  workViewerVideo.removeAttribute("src");
  workViewerVideo.load();
  workViewer.hidden = true;
  document.body.classList.remove("viewer-open");
  if (exitFullscreen && document.fullscreenElement) {
    document.exitFullscreen().catch(() => {});
  }
}

function toggleWorkViewerPlayback() {
  if (workViewer.hidden) return;
  if (workViewerVideo.paused) {
    workViewerVideo.play().catch(() => {});
  } else {
    workViewerVideo.pause();
  }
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
refreshWorksButton.addEventListener("click", loadWorks);
workViewerClose.addEventListener("click", () => closeWorkViewer());
workViewer.addEventListener("click", (event) => {
  if (event.target === workViewer) closeWorkViewer();
});
document.addEventListener("fullscreenchange", () => {
  if (!document.fullscreenElement && !workViewer.hidden) closeWorkViewer(false);
});
document.addEventListener("keydown", (event) => {
  if (workViewer.hidden) return;
  if (event.key === "Escape") {
    event.preventDefault();
    closeWorkViewer();
  }
  if (event.code === "Space") {
    event.preventDefault();
    toggleWorkViewerPlayback();
  }
});
document.addEventListener("click", closeWorkMenus);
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
loadWorks();
startResourcePolling();
