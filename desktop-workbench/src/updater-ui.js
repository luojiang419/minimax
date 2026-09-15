const invoke = window.__TAURI__?.core?.invoke;
const pick = (selector) => document.querySelector(selector);
const fields = { policy: pick("#updatePolicy"), networkMode: pick("#updateNetworkMode"), manualProxyUrl: pick("#updateManualProxy"), releaseUrl: pick("#updateReleaseUrl") };
const state = pick(".update-state");
const result = pick(".update-result");
const install = pick(".update-install");
const check = pick(".update-check");

function show(message) { state.textContent = message; result.textContent = message; }
function values() { return Object.fromEntries(Object.entries(fields).map(([key, field]) => [key, field.value.trim()])); }
let activeModal = null;
function showUpdateModal(info) {
  if (activeModal) return;
  const layer = document.createElement("div");
  layer.className = "workbench-update-modal";
  layer.innerHTML = '<div class="workbench-update-dialog" role="dialog" aria-modal="true" aria-label="软件更新"><h2>更新已准备好</h2><p class="version"></p><p class="notes"></p><p class="activity" role="status"></p><div class="actions"><button type="button" class="later">稍后</button><button type="button" class="primary apply">立即更新</button></div></div>';
  layer.querySelector(".version").textContent = `MiniMax Studio v${info.latestVersion} · 更新后自动重新打开工作台`;
  layer.querySelector(".notes").textContent = info.notes || "";
  const apply = layer.querySelector(".apply");
  const activity = layer.querySelector(".activity");
  layer.querySelector(".later").addEventListener("click", () => { layer.remove(); activeModal = null; });
  apply.addEventListener("click", async () => {
    apply.disabled = true;
    activity.textContent = "正在启动独立更新器";
    try { await invoke("install_workbench_update"); }
    catch (error) { activity.textContent = String(error); apply.disabled = false; }
  });
  document.body.append(layer);
  activeModal = layer;
  apply.focus();
}
async function save() {
  try {
    await invoke("save_update_settings", { settings: values() });
    fields.manualProxyUrl.disabled = fields.networkMode.value !== "manualProxy";
    show("已保存");
  } catch (error) { show(String(error)); }
}
async function run(download) {
  if (!invoke) return;
  check.disabled = true;
  show(download ? "正在检查并下载" : "正在检查");
  try {
    const info = await invoke("check_workbench_update", { download });
    pick(".update-version").textContent = `当前版本 ${info.currentVersion} · 最新版本 ${info.latestVersion}`;
    pick(".update-notes").textContent = info.notes || "";
    show(info.message);
    install.hidden = !info.downloaded;
    if (info.available && info.downloaded) showUpdateModal(info);
  } catch (error) { show(String(error)); }
  finally { check.disabled = false; }
}

if (invoke) {
  invoke("get_update_settings").then((settings) => {
    for (const [key, field] of Object.entries(fields)) field.value = settings[key] || "";
    fields.manualProxyUrl.disabled = fields.networkMode.value !== "manualProxy";
    state.textContent = "已就绪";
    if (settings.policy === "automatic" && settings.releaseUrl) run(true);
  }).catch((error) => show(String(error)));
  for (const field of Object.values(fields)) field.addEventListener("change", save);
  check.addEventListener("click", () => run(true));
  install.addEventListener("click", async () => {
    install.disabled = true;
    try { await invoke("install_workbench_update"); }
    catch (error) { show(String(error)); install.disabled = false; }
  });
  setInterval(async () => {
    const settings = await invoke("get_update_settings").catch(() => null);
    if (settings?.policy === "automatic" && settings.releaseUrl && !install.hidden) return;
    if (settings?.policy === "automatic" && settings.releaseUrl) run(true);
  }, 6 * 60 * 60 * 1000);
}
