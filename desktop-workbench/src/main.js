import { accelerationSaveFeedback, backendTransition } from "./acceleration-status.js";

const invoke = window.__TAURI__.core.invoke;

const els = {
  statusPill: document.querySelector("#statusPill"),
  pidText: document.querySelector("#pidText"),
  addressText: document.querySelector("#addressText"),
  startBtn: document.querySelector("#startBtn"),
  stopBtn: document.querySelector("#stopBtn"),
  restartBtn: document.querySelector("#restartBtn"),
  openBtn: document.querySelector("#openBtn"),
  canvasBtn: document.querySelector("#canvasBtn"),
  copyBtn: document.querySelector("#copyBtn"),
  outputDirBtn: document.querySelector("#outputDirBtn"),
  logBtn: document.querySelector("#logBtn"),
  freeCacheBtn: document.querySelector("#freeCacheBtn"),
  messageText: document.querySelector("#messageText"),
  uptimeText: document.querySelector("#uptimeText"),
  readyText: document.querySelector("#readyText"),
  nodesText: document.querySelector("#nodesText"),
  managedText: document.querySelector("#managedText"),
  resourceTime: document.querySelector("#resourceTime"),
  cpuText: document.querySelector("#cpuText"),
  cpuBar: document.querySelector("#cpuBar"),
  memoryText: document.querySelector("#memoryText"),
  memoryBar: document.querySelector("#memoryBar"),
  diskText: document.querySelector("#diskText"),
  diskBar: document.querySelector("#diskBar"),
  gpuText: document.querySelector("#gpuText"),
  gpuBar: document.querySelector("#gpuBar"),
  cacheTime: document.querySelector("#cacheTime"),
  cacheTotalText: document.querySelector("#cacheTotalText"),
  cacheList: document.querySelector("#cacheList"),
  clearCacheBtn: document.querySelector("#clearCacheBtn"),
  addressList: document.querySelector("#addressList"),
  queueText: document.querySelector("#queueText"),
  worksCountText: document.querySelector("#worksCountText"),
  settingsBtn: document.querySelector("#settingsBtn"),
  settingsCloseBtn: document.querySelector("#settingsCloseBtn"),
  settingsPage: document.querySelector('[data-page="settings"]'),
  closeBehaviorSelect: document.querySelector("#closeBehaviorSelect"),
  settingsState: document.querySelector("#settingsState"),
  vramReserveSelect: document.querySelector("#vramReserveSelect"),
  vramSettingsState: document.querySelector("#vramSettingsState"),
  accelerationModeSelect: document.querySelector("#accelerationModeSelect"),
  accelerationSettingsState: document.querySelector("#accelerationSettingsState"),
  nsfwToggle: document.querySelector("#nsfwToggle"),
  nsfwSettingsState: document.querySelector("#nsfwSettingsState"),
  nsfwProfileSelect: document.querySelector("#nsfwProfileSelect"),
  nsfwProfileHelp: document.querySelector("#nsfwProfileHelp")
};

let latestStatus = null;
let latestApiStatus = null;
let commandBusy = false;
let statusRefreshInFlight = false;
let apiRefreshInFlight = false;
let resourceRefreshInFlight = false;
let cacheRefreshInFlight = false;
const STATUS_REFRESH_MS = 1500;
const API_STATUS_REFRESH_MS = 12000;
const RESOURCE_REFRESH_MS = 3000;
const CACHE_REFRESH_MS = 30000;

function setBusy(busy) {
  commandBusy = busy;
  syncServiceButtons();
}

function syncServiceButtons() {
  const running = Boolean(latestStatus?.running);
  const backendState = latestApiStatus?.backend_start?.state;
  const transition = backendTransition(apiStatus);
  const backendStarting = Boolean(backendStart?.restarting || ["starting", "checking_nodes", "checking_dependencies", "preparing_dependencies", "waiting_restart", "restarting"].includes(backendState));
  const backendReady = Boolean(latestApiStatus?.ready);
  const backendFailed = backendState === "failed";
  const backendNeedsStart = running && !backendReady && !backendStarting;
  els.startBtn.textContent = backendStarting
    ? "启动中"
    : backendFailed
      ? "重试后端"
      : backendNeedsStart
        ? "启动后端"
        : running
          ? "运行中"
          : "启动";
  els.startBtn.disabled = commandBusy || backendStarting || (running && backendReady);
  els.stopBtn.disabled = commandBusy || !running;
  els.restartBtn.disabled = commandBusy;
  els.freeCacheBtn.disabled = commandBusy || !running;
  els.clearCacheBtn.disabled = commandBusy;
}

function percentBar(bar, value) {
  const percent = Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 0;
  bar.style.width = `${percent}%`;
}

function fmtPercent(value) {
  return Number.isFinite(value) ? `${value.toFixed(1)}%` : "-";
}

function fmtBytes(bytes) {
  const value = Number(bytes);
  if (!Number.isFinite(value) || value <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let next = value;
  let unitIndex = 0;
  while (next >= 1024 && unitIndex < units.length - 1) {
    next /= 1024;
    unitIndex += 1;
  }
  return unitIndex === 0 ? `${value} ${units[unitIndex]}` : `${next.toFixed(2)} ${units[unitIndex]}`;
}

function fmtUptime(startedAtMs) {
  if (!startedAtMs) return "运行：-";
  const seconds = Math.max(0, Math.floor((Date.now() - Number(startedAtMs)) / 1000));
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return `运行：${h.toString().padStart(2, "0")}:${m.toString().padStart(2, "0")}:${s
    .toString()
    .padStart(2, "0")}`;
}

function vramReserveLabel(value) {
  return Number(value) === 0 ? "完全放开" : `预留 ${Number(value)}GB`;
}

function accelerationLabel(mode) {
  return {
    vsa_4step: "FastH3 VSA 四步预览",
    standard: "标准 Attention",
    sage_attention: "SageAttention",
    turbo_8step: "Turbo 8-step LoRA",
    turbo_8step_sage: "Turbo 8-step + SageAttention"
  }[mode] || "标准 Attention";
}

function nsfwProfileLabel(profile) {
  if (profile === "naughtytimes") return "NaughtyTimes v3 + Heretic";
  if (profile === "naughtytimes_standard") return "NaughtyTimes v3 + 标准编码器";
  return "AfterMidnight v1.2";
}

function nsfwProfileHelp(profile) {
  if (profile === "naughtytimes") {
    return "NaughtyTimes v3 + Heretic：文生和首尾帧，NVFP4 在 RTX 40 系属实验兼容，strength 0.5。";
  }
  if (profile === "naughtytimes_standard") {
    return "NaughtyTimes v3：文生和首尾帧，复用已验证的标准 INT8 编码器，strength 0.5。";
  }
  return "AfterMidnight v1.2：多参考素材 Ref2VA，强调动作连贯性。";
}

function renderStatus(status) {
  latestStatus = status;
  const apiStatus = latestApiStatus;
  const queue = apiStatus?.queue;
  const queuedCount = Number(queue?.queued_count);
  const runningCount = Number(queue?.running_count);
  const worksCount = Number(apiStatus?.works_count);
  const backendStart = apiStatus?.backend_start;
  const backendState = backendStart?.state;
  const backendStarting = ["starting", "checking_nodes", "checking_dependencies", "preparing_dependencies"].includes(backendState);
  const backendFailed = backendState === "failed";

  els.statusPill.textContent = !status.running
    ? "服务未运行"
    : backendStarting
      ? "后端启动中"
      : backendFailed
        ? "后端启动失败"
        : apiStatus?.ready
          ? "服务运行中"
          : "Web 已运行";
  if (transition) els.statusPill.textContent = transition.title;
  els.statusPill.classList.toggle("running", status.running);
  document.querySelector(".service-indicator")?.classList.toggle("running", status.running);
  document.querySelector(".dock")?.classList.toggle("running", status.running);
  els.pidText.textContent = `PID：${status.pid ?? "-"}`;
  els.addressText.textContent = status.web_url;
  els.messageText.textContent = backendFailed
    ? `${backendStart.message}：${backendStart.error || "请查看服务日志"}`
    : backendStarting || backendState === "ready"
      ? backendStart.message
      : status.message;
  els.managedText.textContent = status.managed ? "控制面板托管" : status.running ? "外部进程" : "未运行";
  els.readyText.textContent = !status.running
    ? "未连接"
    : backendStarting
      ? backendStart.message
      : backendFailed
        ? "启动失败"
        : apiStatus?.ready
          ? "后端已就绪"
          : "Web 已连接";
  els.uptimeText.textContent = fmtUptime(status.started_at_ms);
  els.queueText.textContent =
    status.running && Number.isFinite(queuedCount)
      ? `${queuedCount} 个等待 · ${Number.isFinite(runningCount) ? runningCount : 0} 个运行`
      : "-";
  els.worksCountText.textContent = status.running && Number.isFinite(worksCount) ? `${worksCount} 个` : "-";
  syncServiceButtons();

  const nodeStatus = apiStatus?.h3_nodes;
  if (!status.running) {
    els.nodesText.textContent = "-";
  } else if (nodeStatus?.ok) {
    els.nodesText.textContent = "正常";
  } else if (backendStarting) {
    els.nodesText.textContent = "启动检查中";
  } else if (backendFailed) {
    els.nodesText.textContent = backendStart.error || "启动失败";
  } else if (Array.isArray(nodeStatus?.missing) && nodeStatus.missing.length) {
    els.nodesText.textContent = nodeStatus.missing[0];
  } else if (apiStatus?.backend?.message) {
    els.nodesText.textContent = apiStatus.backend.message;
  } else {
    els.nodesText.textContent = "检查中";
  }
  if (apiStatus?.acceleration_mode && !backendStarting) {
    els.nodesText.textContent = `${els.nodesText.textContent} · ${accelerationLabel(apiStatus.acceleration_mode)}`;
  }
  if (!els.accelerationModeSelect.disabled && els.accelerationModeSelect.value) {
    const feedback = accelerationSaveFeedback(els.accelerationModeSelect.value, apiStatus);
    els.accelerationSettingsState.textContent = feedback.state;
    document.querySelector("#accelerationModeHelp").textContent = feedback.message;
  }
}

function renderResources(resources) {
  if (!resources) {
    els.resourceTime.textContent = "服务未运行";
    for (const [text, bar] of [
      [els.cpuText, els.cpuBar],
      [els.memoryText, els.memoryBar],
      [els.diskText, els.diskBar],
      [els.gpuText, els.gpuBar]
    ]) {
      text.textContent = "-";
      percentBar(bar, 0);
    }
    return;
  }

  const cpu = resources.cpu?.percent;
  const mem = resources.memory?.percent;
  const disk = resources.disk?.percent;
  const gpu = resources.gpu?.[0];

  els.cpuText.textContent = fmtPercent(cpu);
  percentBar(els.cpuBar, cpu);
  els.memoryText.textContent = resources.memory
    ? `${fmtPercent(mem)} · ${resources.memory.used_gb}/${resources.memory.total_gb} GB`
    : "-";
  percentBar(els.memoryBar, mem);
  els.diskText.textContent = resources.disk
    ? `${fmtPercent(disk)} · ${resources.disk.used_gb}/${resources.disk.total_gb} GB`
    : "-";
  percentBar(els.diskBar, disk);
  els.gpuText.textContent = gpu
    ? `${fmtPercent(gpu.percent)} · ${gpu.memory_used_gb}/${gpu.memory_total_gb} GB · 预算 ${gpu.model_vram_budget_gb ?? "-"} GB · ${gpu.temperature}°C`
    : "未检测到 NVIDIA GPU";
  percentBar(els.gpuBar, gpu?.memory_percent);
  els.resourceTime.textContent = new Date().toLocaleTimeString();
}

function renderCacheStatus(status) {
  if (!status) {
    els.cacheTotalText.textContent = "-";
    els.cacheList.textContent = "缓存扫描失败";
    els.cacheTime.textContent = "读取失败";
    return;
  }

  els.cacheTotalText.textContent = `${fmtBytes(status.clearable_bytes)} 可清理 / ${fmtBytes(status.total_bytes)} 总量`;
  els.clearCacheBtn.disabled = commandBusy || Number(status.clearable_bytes) <= 0;
  els.cacheList.innerHTML = "";
  for (const bucket of status.buckets || []) {
    const item = document.createElement("div");
    item.className = "cache-item";

    const title = document.createElement("div");
    title.className = "cache-item-title";
    const label = document.createElement("span");
    label.textContent = bucket.label;
    const size = document.createElement("strong");
    size.textContent = fmtBytes(bucket.size_bytes);
    title.append(label, size);

    const meta = document.createElement("p");
    meta.textContent = `${bucket.file_count || 0} 个文件 · ${bucket.description}`;

    const path = document.createElement("small");
    path.textContent = bucket.path;

    item.append(title, meta, path);
    els.cacheList.append(item);
  }
  els.cacheTime.textContent = `更新于 ${new Date().toLocaleTimeString()}`;
}

async function refreshStatus() {
  if (statusRefreshInFlight) return;
  statusRefreshInFlight = true;
  try {
    renderStatus(await invoke("service_status"));
  } catch (err) {
    els.messageText.textContent = String(err);
    els.statusPill.textContent = "控制面板异常";
    els.statusPill.classList.remove("running");
  } finally {
    statusRefreshInFlight = false;
  }
}

async function refreshApiStatus() {
  if (apiRefreshInFlight) return;
  if (!latestStatus) return;
  if (!latestStatus?.running) {
    latestApiStatus = null;
    renderStatus(latestStatus);
    return;
  }
  apiRefreshInFlight = true;
  try {
    latestApiStatus = await invoke("api_status");
    renderStatus(latestStatus);
  } catch (err) {
    latestApiStatus = null;
    els.nodesText.textContent = "检查失败";
    els.messageText.textContent = String(err);
  } finally {
    apiRefreshInFlight = false;
  }
}

async function refreshResourceStatus() {
  if (resourceRefreshInFlight) return;
  if (!latestStatus?.running) {
    renderResources(null);
    return;
  }
  resourceRefreshInFlight = true;
  try {
    renderResources(await invoke("system_resources"));
  } catch (err) {
    els.resourceTime.textContent = "资源读取失败";
    els.messageText.textContent = String(err);
  } finally {
    resourceRefreshInFlight = false;
  }
}

async function refreshCacheStatus() {
  if (cacheRefreshInFlight) return;
  cacheRefreshInFlight = true;
  try {
    renderCacheStatus(await invoke("reference_image_cache_status"));
  } catch (err) {
    renderCacheStatus(null);
    els.messageText.textContent = String(err);
  } finally {
    cacheRefreshInFlight = false;
  }
}

async function refreshAddresses() {
  try {
    const addresses = await invoke("copyable_addresses");
    els.addressList.innerHTML = "";
    for (const address of addresses) {
      const button = document.createElement("button");
      button.className = "address-item";
      button.textContent = address;
      button.addEventListener("click", () => navigator.clipboard.writeText(address));
      els.addressList.append(button);
    }
  } catch {
    els.addressList.textContent = "地址读取失败";
  }
}

async function refreshSettings() {
  try {
    const settings = await invoke("get_panel_settings");
    els.closeBehaviorSelect.value = settings.close_behavior;
    els.vramReserveSelect.value = String(settings.vram_reserve_gb);
    els.accelerationModeSelect.value = settings.acceleration_mode || (settings.sage_attention_enabled ? "sage_attention" : "standard");
    els.nsfwToggle.checked = Boolean(settings.nsfw_enabled);
    els.nsfwProfileSelect.value = settings.nsfw_profile || "aftermidnight";
    els.nsfwProfileHelp.textContent = nsfwProfileHelp(els.nsfwProfileSelect.value);
    els.settingsState.textContent = "已同步";
    els.vramSettingsState.textContent = "已同步";
    els.accelerationSettingsState.textContent = "已同步";
    els.nsfwSettingsState.textContent = settings.nsfw_enabled ? "已开启" : "已关闭";
  } catch (err) {
    els.settingsState.textContent = "读取失败";
    els.vramSettingsState.textContent = "读取失败";
    els.accelerationSettingsState.textContent = "读取失败";
    els.nsfwSettingsState.textContent = "读取失败";
    els.messageText.textContent = String(err);
  }
}

function openSettings() {
  showPage("settings");
}

function closeSettings() {
  showPage("overview");
}

function showPage(route) {
  const target = document.querySelector(`[data-page="${route}"]`);
  if (!target) return;
  document.querySelectorAll("[data-page]").forEach((page) => page.classList.toggle("active", page === target));
  document.querySelectorAll("[data-route]").forEach((button) => {
    const active = button.dataset.route === route;
    button.classList.toggle("active", active);
    button.setAttribute("aria-current", active ? "page" : "false");
  });
  localStorage.setItem("minimax-route", route);
  document.querySelector(".page-host")?.scrollTo({ top: 0 });
}

function setTheme(theme) {
  const supported = new Set(["ivory", "night", "pure"]);
  const next = supported.has(theme) ? theme : "night";
  document.documentElement.dataset.theme = next;
  document.querySelector("#themeSelect").value = next;
  localStorage.setItem("minimax-theme", next);
}

async function runCommand(command) {
  setBusy(true);
  try {
    const result = await invoke(command);
    els.messageText.textContent = result.message;
    renderStatus(result.status);
    await refreshApiStatus();
    await refreshResourceStatus();
    await refreshAddresses();
  } catch (err) {
    els.messageText.textContent = String(err);
  } finally {
    setBusy(false);
  }
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForBackendReady(timeoutMs = 1200000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const status = await invoke("api_status");
    latestApiStatus = status;
    if (latestStatus) renderStatus(latestStatus);
    if (status?.ready) return;

    const startup = status?.backend_start;
    if (startup?.state === "failed") {
      throw new Error(startup.error || startup.message || "ComfyUI 启动失败");
    }
    await delay(1000);
  }
  throw new Error("等待 ComfyUI 就绪超时，请查看服务日志");
}

async function freeBackendCache() {
  const confirmed = window.confirm(
    "释放后端缓存会卸载 ComfyUI 已加载的模型并释放显存。\n\n下一次生成可能需要重新加载模型，会慢 15-25 秒，但可降低异常卡顿概率。\n\n是否继续？"
  );
  if (!confirmed) return;
  setBusy(true);
  try {
    const result = await invoke("free_backend_cache");
    els.messageText.textContent = result.message || "已释放后端缓存；下一次生成可能需要重新加载模型。";
    await refreshApiStatus();
    await refreshResourceStatus();
  } catch (err) {
    els.messageText.textContent = String(err);
  } finally {
    setBusy(false);
  }
}

async function clearDiskCache() {
  const confirmed = window.confirm(
    "将清理没有被作品记录或当前队列引用的提交参考图片。\n\n不会删除模型、已生成视频、作品记录，以及仍可用于重新编辑回填的参考图。\n\n是否继续？"
  );
  if (!confirmed) return;
  setBusy(true);
  try {
    const result = await invoke("clear_reference_image_cache");
    els.messageText.textContent = result.message;
    renderCacheStatus(result.status);
    await refreshResourceStatus();
  } catch (err) {
    els.messageText.textContent = String(err);
    await refreshCacheStatus();
  } finally {
    setBusy(false);
  }
}

els.startBtn.addEventListener("click", () => runCommand("start_service"));
els.stopBtn.addEventListener("click", () => runCommand("stop_service"));
els.restartBtn.addEventListener("click", () => runCommand("restart_service"));
els.openBtn.addEventListener("click", () => showPage("workbench"));
els.canvasBtn.addEventListener("click", async () => {
  els.canvasBtn.disabled = true;
  try {
    els.messageText.textContent = "正在提交 ComfyUI 启动请求...";
    await invoke("request_comfy_start");
    await waitForBackendReady();
    await invoke("open_canvas");
    els.messageText.textContent =
      "已打开 ComfyUI 官方画布，并自动载入当前使用的 H3 工作流";
  } catch (err) {
    els.messageText.textContent = String(err);
  } finally {
    els.canvasBtn.disabled = false;
  }
});
els.outputDirBtn.addEventListener("click", async () => {
  try {
    await invoke("open_generated_directory");
    els.messageText.textContent = "已打开生成目录";
  } catch (err) {
    els.messageText.textContent = String(err);
  }
});
els.logBtn.addEventListener("click", () => invoke("open_service_log"));
els.freeCacheBtn.addEventListener("click", freeBackendCache);
els.clearCacheBtn.addEventListener("click", clearDiskCache);
els.settingsBtn.addEventListener("click", openSettings);
els.settingsCloseBtn.addEventListener("click", closeSettings);
document.querySelectorAll("[data-route]").forEach((button) => button.addEventListener("click", () => showPage(button.dataset.route)));
document.querySelector("#themeSelect").addEventListener("change", (event) => setTheme(event.target.value));
els.copyBtn.addEventListener("click", async () => {
  const text = latestStatus?.web_url || "http://127.0.0.1:7860";
  await navigator.clipboard.writeText(text);
  els.messageText.textContent = "地址已复制";
});
els.closeBehaviorSelect.addEventListener("change", async () => {
  els.settingsState.textContent = "保存中";
  try {
    const settings = await invoke("set_close_behavior", {
      behavior: els.closeBehaviorSelect.value
    });
    els.closeBehaviorSelect.value = settings.close_behavior;
    els.settingsState.textContent = "已保存";
    els.messageText.textContent =
      settings.close_behavior === "minimize_to_tray"
        ? "关闭按钮将最小化到系统托盘"
        : "关闭按钮将停止控制面板托管的服务并退出";
  } catch (err) {
    els.settingsState.textContent = "保存失败";
    els.messageText.textContent = String(err);
    await refreshSettings();
  }
});
els.vramReserveSelect.addEventListener("change", async () => {
  const reserveGb = Number(els.vramReserveSelect.value);
  els.vramReserveSelect.disabled = true;
  els.vramSettingsState.textContent = "保存中";
  try {
    const settings = await invoke("set_vram_reserve", { reserveGb });
    els.vramReserveSelect.value = String(settings.vram_reserve_gb);
    const running = Boolean(latestStatus?.running);
    els.vramSettingsState.textContent = running ? "重启服务后生效" : "下次启动生效";
    els.messageText.textContent = `${vramReserveLabel(settings.vram_reserve_gb)}已保存，${
      running ? "请重启服务使显存策略生效" : "将在下次启动服务时生效"
    }`;
  } catch (err) {
    els.vramSettingsState.textContent = "保存失败";
    els.messageText.textContent = String(err);
    await refreshSettings();
  } finally {
    els.vramReserveSelect.disabled = false;
  }
});
els.accelerationModeSelect.addEventListener("change", async () => {
  const mode = els.accelerationModeSelect.value;
  els.accelerationModeSelect.disabled = true;
  els.accelerationSettingsState.textContent = "保存中";
  try {
    const settings = await invoke("set_acceleration_mode", { mode });
    els.accelerationModeSelect.value = settings.acceleration_mode;
    if (latestStatus?.running) {
      els.accelerationSettingsState.textContent = "ComfyUI 重启中";
      els.messageText.textContent = "正在重启 ComfyUI 以应用加速方案，请稍候";
      try {
        const result = await invoke("request_comfy_restart");
        latestApiStatus = {...latestApiStatus,ready:false,backend_start:result.backend_start};
        renderStatus(latestStatus);
      } catch (error) {
        throw new Error(`方案已保存，自动重启失败：${error}`);
      }
    }
    // Read the running service directly. A periodic refresh may already be in
    // flight and must not turn a stale status into a false success message.
    let actual = null;
    try {
      actual = await invoke("api_status");
    } catch {
      // Saving succeeded; distinguish an unavailable status from save failure.
    }
    const feedback = accelerationSaveFeedback(settings.acceleration_mode, actual);
    els.accelerationSettingsState.textContent = feedback.state;
    document.querySelector("#accelerationModeHelp").textContent = feedback.message;
    els.messageText.textContent = feedback.message;
  } catch (err) {
    els.accelerationSettingsState.textContent = "保存失败";
    els.messageText.textContent = String(err);
    await refreshSettings();
  } finally {
    els.accelerationModeSelect.disabled = false;
  }
});
els.nsfwToggle.addEventListener("change", async () => {
  const enabled = els.nsfwToggle.checked;
  els.nsfwToggle.disabled = true;
  els.nsfwSettingsState.textContent = "保存中";
  try {
    const settings = await invoke("set_nsfw_enabled", { enabled });
    els.nsfwToggle.checked = Boolean(settings.nsfw_enabled);
    els.nsfwSettingsState.textContent = settings.nsfw_enabled ? "已开启" : "已关闭";
    els.messageText.textContent = settings.nsfw_enabled
      ? `NSFW 已开启，新任务将按需加载 ${nsfwProfileLabel(settings.nsfw_profile)}`
      : "NSFW 已关闭，新提交任务不加载 NSFW 模型";
  } catch (err) {
    els.nsfwSettingsState.textContent = "保存失败";
    els.messageText.textContent = String(err);
    await refreshSettings();
  } finally {
    els.nsfwToggle.disabled = false;
  }
});
els.nsfwProfileSelect.addEventListener("change", async () => {
  const profile = els.nsfwProfileSelect.value;
  els.nsfwProfileSelect.disabled = true;
  els.nsfwSettingsState.textContent = "保存中";
  try {
    const settings = await invoke("set_nsfw_profile", { profile });
    els.nsfwProfileSelect.value = settings.nsfw_profile;
    els.nsfwProfileHelp.textContent = nsfwProfileHelp(settings.nsfw_profile);
    els.nsfwSettingsState.textContent = settings.nsfw_enabled ? "已开启" : "已关闭";
    els.messageText.textContent = `${nsfwProfileLabel(settings.nsfw_profile)} 已保存，将用于匹配的新提交任务`;
  } catch (err) {
    els.nsfwSettingsState.textContent = "保存失败";
    els.messageText.textContent = String(err);
    await refreshSettings();
  } finally {
    els.nsfwProfileSelect.disabled = false;
  }
});

setTheme(localStorage.getItem("minimax-theme") || "night");
showPage(localStorage.getItem("minimax-route") || "overview");
refreshStatus();
refreshApiStatus();
refreshResourceStatus();
refreshCacheStatus();
refreshAddresses();
refreshSettings();
setInterval(refreshStatus, STATUS_REFRESH_MS);
setInterval(refreshApiStatus, API_STATUS_REFRESH_MS);
setInterval(refreshResourceStatus, RESOURCE_REFRESH_MS);
setInterval(refreshCacheStatus, CACHE_REFRESH_MS);
setInterval(() => {
  if (latestStatus?.running) {
    els.uptimeText.textContent = fmtUptime(latestStatus.started_at_ms);
  }
}, 1000);
