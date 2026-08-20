const statusText = document.querySelector("#statusText");
const jobText = document.querySelector("#jobText");
const promptInput = document.querySelector("#prompt");
const resolutionInput = document.querySelector("#resolution");
const durationInput = document.querySelector("#duration");
const stepsInput = document.querySelector("#steps");
const seedInput = document.querySelector("#seed");
const generateButton = document.querySelector("#generate");
const refreshButton = document.querySelector("#refreshStatus");
const video = document.querySelector("#video");
const emptyState = document.querySelector("#emptyState");
const download = document.querySelector("#download");

const samplePrompt = `Realistic cinematic city rooftop chase at rainy dusk, practical film photography, anamorphic lens, shallow depth of field, film grain, fast hard cuts, a protagonist leaps between buildings while pursuers close in, wind and distant traffic, tense percussion and city ambience, no text, no logos, no subtitles.`;

promptInput.value = samplePrompt;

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

  try {
    const res = await fetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt: promptInput.value,
        resolution: resolutionInput.value,
        duration: Number(durationInput.value),
        steps: Number(stepsInput.value),
        seed: seedInput.value.trim(),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "提交失败");
    pollJob(data.id);
  } catch (err) {
    jobText.textContent = err.message;
    emptyState.textContent = "任务提交失败。";
    generateButton.disabled = false;
  }
}

async function pollJob(jobId) {
  try {
    const res = await fetch(`/api/jobs/${jobId}`);
    const data = await res.json();
    jobText.textContent = `${data.status} - ${data.message}`;

    if (data.status === "done") {
      const src = `${data.output}?t=${Date.now()}`;
      video.src = src;
      download.href = src;
      download.download = "MiniMax_H3.mp4";
      video.hidden = false;
      download.hidden = false;
      emptyState.hidden = true;
      generateButton.disabled = false;
      return;
    }

    if (data.status === "error") {
      emptyState.textContent = data.error || "生成失败，请查看 logs/comfyui.log";
      generateButton.disabled = false;
      return;
    }

    setTimeout(() => pollJob(jobId), 5000);
  } catch (err) {
    jobText.textContent = `轮询失败：${err.message}`;
    generateButton.disabled = false;
  }
}

refreshButton.addEventListener("click", refreshStatus);
generateButton.addEventListener("click", startGenerate);

loadConfig().then(refreshStatus);

