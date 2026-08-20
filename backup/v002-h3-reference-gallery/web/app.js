const statusText = document.querySelector("#statusText");
const jobText = document.querySelector("#jobText");
const promptInput = document.querySelector("#prompt");
const resolutionInput = document.querySelector("#resolution");
const durationInput = document.querySelector("#duration");
const stepsInput = document.querySelector("#steps");
const seedInput = document.querySelector("#seed");
const firstFrameInput = document.querySelector("#firstFrame");
const lastFrameInput = document.querySelector("#lastFrame");
const firstPreview = document.querySelector("#firstPreview");
const lastPreview = document.querySelector("#lastPreview");
const generateButton = document.querySelector("#generate");
const refreshButton = document.querySelector("#refreshStatus");
const refreshWorksButton = document.querySelector("#refreshWorks");
const video = document.querySelector("#video");
const emptyState = document.querySelector("#emptyState");
const download = document.querySelector("#download");
const timerText = document.querySelector("#timerText");
const comfortText = document.querySelector("#comfortText");
const works = document.querySelector("#works");

const samplePrompt = `Realistic cinematic city rooftop chase at rainy dusk, practical film photography, anamorphic lens, shallow depth of field, film grain, fast hard cuts, a protagonist leaps between buildings while pursuers close in, wind and distant traffic, tense percussion and city ambience, no text, no logos, no subtitles.`;

promptInput.value = samplePrompt;
let activeTimer = null;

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
    body.append("prompt", promptInput.value);
    body.append("resolution", resolutionInput.value);
    body.append("duration", durationInput.value);
    body.append("steps", stepsInput.value);
    body.append("seed", seedInput.value.trim());
    if (firstFrameInput.files[0]) body.append("first_frame", firstFrameInput.files[0]);
    if (lastFrameInput.files[0]) body.append("last_frame", lastFrameInput.files[0]);

    const res = await fetch("/api/generate-upload", { method: "POST", body });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "提交失败");
    startTimer(data.created_at);
    pollJob(data.id);
  } catch (err) {
    jobText.textContent = err.message;
    emptyState.textContent = "任务提交失败。";
    generateButton.disabled = false;
    stopTimer();
  }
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
      comfortText.textContent = "生成完成，可以继续调参或在作品管理里回看。";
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

function bindPreview(input, img) {
  input.addEventListener("change", () => {
    const file = input.files[0];
    if (!file) {
      img.hidden = true;
      img.removeAttribute("src");
      return;
    }
    img.src = URL.createObjectURL(file);
    img.hidden = false;
  });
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

function renderWorks(items) {
  if (!items.length) {
    works.innerHTML = `<div class="work-meta">还没有历史作品。</div>`;
    return;
  }
  works.innerHTML = items.map((item) => {
    const when = new Date(item.created_at * 1000).toLocaleString();
    return `
      <article class="work-card" data-id="${escapeHtml(item.id)}">
        <video src="${escapeHtml(item.output)}" controls preload="metadata"></video>
        <div class="work-body">
          <div class="work-meta">${escapeHtml(when)} · ${escapeHtml(item.resolution)} · ${escapeHtml(String(item.steps))} steps</div>
          <div class="work-prompt">${escapeHtml(item.prompt)}</div>
          <div class="work-actions">
            <a href="${escapeHtml(item.output)}" download>下载</a>
            <button class="danger" data-delete="${escapeHtml(item.id)}">删除</button>
          </div>
        </div>
      </article>
    `;
  }).join("");
  document.querySelectorAll("[data-delete]").forEach((button) => {
    button.addEventListener("click", () => deleteWork(button.dataset.delete));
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
bindPreview(firstFrameInput, firstPreview);
bindPreview(lastFrameInput, lastPreview);

loadConfig().then(refreshStatus);
loadWorks();
