import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

// 从正式 HTML 构造最小 DOM，完整运行脚本，捕获初始化中断与轮询未启动。
function boot() {
  const html = readFileSync(new URL("../web/clone-center/index.html", import.meta.url), "utf8");
  const script = readFileSync(new URL("../web/clone-center/app.js", import.meta.url), "utf8");
  function element() {
    return {
      value: "", checked: false, hidden: true, style: {}, dataset: {}, listeners: {},
      classList: { add() {}, remove() {}, toggle() {} },
      append() {}, replaceChildren() {}, querySelectorAll: () => [],
      addEventListener(name, fn) { this.listeners[name] = fn; },
      setAttribute(name, value) { this[name] = value; },
      pause() {},
    };
  }
  const elements = new Map([...html.matchAll(/id="([^"]+)"/g)].map((m) => [m[1], element()]));
  const overlay = element();
  const timers = [];
  const requests = [];
  let task = { id: "depth-test", kind: "depth", status: "running", percent: 36, message: "加载深度模型权重", request: { source_id: "source-test" } };
  const context = vm.createContext({
    document: { getElementById: (id) => elements.get(id) || null, querySelector: () => overlay, addEventListener() {} },
    window: { addEventListener() {} }, location: { hostname: "127.0.0.1", port: "7860", origin: "http://127.0.0.1:7860" },
    Option: function () {}, setTimeout: (fn) => timers.push(fn), clearTimeout() {},
    fetch: async (url) => {
      requests.push(url);
      const data = url.includes("/config")
        ? { resolutions: ["0.2MP 16:9 - 608x352"], settings: { depth_mode: "portrait", upscale: true, steps: 20, seed: "" }, models: {} }
        : url.includes("/tasks/depth-test") ? task : { items: [task], paused: false };
      return { ok: true, json: async () => data };
    },
  });
  vm.runInContext(script, context);
  return { context, elements, overlay, timers, requests, setTask: (next) => { task = { ...task, ...next }; } };
}

test("正式页面全部 ID 依赖存在，启动完成并启动轮询，参数可展开收起", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  assert.ok(ui.requests.some((url) => url.includes("/tasks?")));
  assert.ok(ui.timers.length);
  const button = ui.elements.get("parametersToggle");
  button.listeners.click();
  assert.equal(ui.elements.get("generationParameters").hidden, false);
  assert.equal(button["aria-expanded"], "true");
  button.listeners.click();
  assert.equal(ui.elements.get("generationParameters").hidden, true);
  assert.equal(ui.elements.get("upscale").checked, true);
  assert.equal(ui.elements.get("personMask").checked, false);
  assert.equal(typeof ui.elements.get("personMask").onchange, "function");
});

test("完整初始化后深度进度与详细消息持续更新，完成和失败均恢复操作", async () => {
  const ui = boot();
  await new Promise(setImmediate);
  vm.runInContext('state.pending = {id:"depth-test",kind:"depth"}; state.busy = true;', ui.context);
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.elements.get("percent").textContent, "36%");
  assert.equal(ui.elements.get("progressDetail").textContent, "加载深度模型权重");
  ui.setTask({ percent: 82, message: "人物分割 40/48 帧" });
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.elements.get("percent").textContent, "82%");
  assert.equal(ui.elements.get("progressDetail").textContent, "人物分割 40/48 帧");
  ui.setTask({ status: "done", percent: 100, result: { duration: 2 } });
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.elements.get("percent").textContent, "100%");
  assert.equal(vm.runInContext("state.depth && !state.busy && state.pending === null", ui.context), true);
  assert.equal(ui.overlay.hidden, true);
  vm.runInContext('state.pending = {id:"depth-test",kind:"depth"}; state.busy = true;', ui.context);
  ui.setTask({ status: "error", message: "深度模型加载失败" });
  await vm.runInContext("poll()", ui.context);
  assert.equal(ui.elements.get("toast").textContent, "深度模型加载失败");
  assert.equal(vm.runInContext("state.busy", ui.context), false);
});
