const invoke = window.__TAURI__?.core?.invoke;
const pick = (selector) => document.querySelector(selector);
const fields = { policy: pick("#updatePolicy"), networkMode: pick("#updateNetworkMode"), manualProxyUrl: pick("#updateManualProxy") };
const state = pick(".update-state");
const result = pick(".update-result");
const install = pick(".update-install");
const check = pick(".update-check");
const titleCheck = pick(".title-update-check");
const proxySetting = pick(".settings-proxy-setting");
function renderProxySetting() {
  const manual = fields.networkMode.value === "manualProxy";
  fields.manualProxyUrl.disabled = !manual;
  proxySetting.hidden = !manual;
}

function show(message) { state.textContent = message; result.textContent = message; }
function values() { return Object.fromEntries(Object.entries(fields).map(([key, field]) => [key, field.value.trim()])); }
let activeModal = null;
let latestInfo = null;
let checkInFlight = null;

function renderTitleCheck({ checking = false, available = false, message = "检查更新" } = {}) {
  titleCheck.classList.toggle("is-checking", checking);
  titleCheck.classList.toggle("has-update", available);
  titleCheck.disabled = checking;
  titleCheck.setAttribute("aria-busy", String(checking));
  titleCheck.setAttribute("aria-label", message);
  titleCheck.title = message;
}

function showUpdateModal(info) {
  if (activeModal) return;
  const layer = document.createElement("div");
  layer.className = "workbench-update-modal";
  layer.innerHTML = '<div class="workbench-update-dialog" role="dialog" aria-modal="true" aria-label="软件更新"><h2>更新已准备好</h2><p class="version"></p><p class="notes"></p><p class="activity" role="status"></p><div class="actions"><button type="button" class="later">稍后</button><button type="button" class="primary apply">立即更新</button></div></div>';
  layer.querySelector(".version").textContent = `MiniMax Studio v${info.latestVersion} · 更新后自动重新打开工作台`;
  layer.querySelector(".notes").textContent = info.notes || "";
  const apply = layer.querySelector(".apply");
  const later = layer.querySelector(".later");
  const activity = layer.querySelector(".activity");
  layer.querySelector(".later").addEventListener("click", () => {
    if (globalThis.WorkbenchMotion) WorkbenchMotion.remove(layer);
    else layer.remove();
    activeModal = null;
  });
  apply.addEventListener("click", async () => {
    apply.disabled = true;
    later.disabled = true;
    activity.textContent = `正在校验 v${info.latestVersion}，缺失或损坏时会重新下载`;
    try { await invoke("install_workbench_update", { expectedVersion: info.latestVersion }); }
    catch (error) { activity.textContent = String(error); apply.disabled = false; later.disabled = false; }
  });
  document.body.append(layer);
  activeModal = layer;
  apply.focus();
}
async function save() {
  try {
    await invoke("save_update_settings", { settings: values() });
    renderProxySetting();
    show("已保存");
  } catch (error) { show(String(error)); }
}
async function run(download, reveal = false) {
  if (!invoke) return;
  if (checkInFlight) return checkInFlight;
  checkInFlight = (async () => {
    check.disabled = true;
    renderTitleCheck({ checking: true, message: download ? "正在检查并准备更新" : "正在检查更新" });
    show(download ? "正在检查并下载" : "正在检查");
    try {
      const info = await invoke("check_workbench_update", { download });
      latestInfo = info;
      pick(".update-version").textContent = `当前版本 ${info.currentVersion} · 最新版本 ${info.latestVersion}`;
      pick(".update-notes").textContent = info.notes || "";
      show(info.message);
      install.hidden = !info.downloaded;
      const title = info.available
        ? `发现新版本 v${info.latestVersion}，点击${info.downloaded ? "安装" : "准备更新"}`
        : "已是最新版本，点击重新检查";
      renderTitleCheck({ available: info.available, message: title });
      if (reveal && info.available && info.downloaded) showUpdateModal(info);
      return info;
    } catch (error) {
      const message = String(error);
      show(message);
      const knownUpdate = Boolean(latestInfo?.available);
      renderTitleCheck({ available: knownUpdate, message: knownUpdate ? `已发现 v${latestInfo.latestVersion}，点击安装` : `检查更新失败：${message}` });
      return null;
    } finally {
      check.disabled = false;
    }
  })();
  try { return await checkInFlight; }
  finally { checkInFlight = null; }
}

if (invoke) {
  invoke("get_update_settings").then((settings) => {
    for (const [key, field] of Object.entries(fields)) field.value = settings[key] || "";
    renderProxySetting();
    state.textContent = "已就绪";
    if (settings.policy === "automatic") run(true, true);
  }).catch((error) => show(String(error)));
  for (const field of Object.values(fields)) field.addEventListener("change", save);
  fields.networkMode.addEventListener("change", renderProxySetting);
  check.addEventListener("click", () => run(true, true));
  titleCheck.addEventListener("click", () => {
    if (latestInfo?.available && latestInfo.downloaded) showUpdateModal(latestInfo);
    else run(true, true);
  });
  install.addEventListener("click", async () => {
    install.disabled = true;
    try { await invoke("install_workbench_update", { expectedVersion: latestInfo?.latestVersion || "" }); }
    catch (error) { show(String(error)); install.disabled = false; }
  });
  setInterval(async () => {
    if (activeModal) return;
    const settings = await invoke("get_update_settings").catch(() => null);
    if (settings?.policy === "automatic" && !install.hidden) return;
    if (settings?.policy === "automatic") run(true);
  }, 6 * 60 * 60 * 1000);
}
