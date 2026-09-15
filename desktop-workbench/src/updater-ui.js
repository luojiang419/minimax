const invoke = window.__TAURI__?.core?.invoke;
const pick = (selector) => document.querySelector(selector);
const fields = { policy: pick("#updatePolicy"), networkMode: pick("#updateNetworkMode"), manualProxyUrl: pick("#updateManualProxy"), releaseUrl: pick("#updateReleaseUrl") };
const state = pick(".update-state");
const result = pick(".update-result");
const install = pick(".update-install");
const check = pick(".update-check");

function show(message) { state.textContent = message; result.textContent = message; }
function values() { return Object.fromEntries(Object.entries(fields).map(([key, field]) => [key, field.value.trim()])); }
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
