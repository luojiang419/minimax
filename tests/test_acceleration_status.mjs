import assert from "node:assert/strict";
import test from "node:test";
import { accelerationSaveFeedback } from "../control-panel/src/acceleration-status.js";

test("environment override is not reported as Turbo enabled", () => {
  assert.equal(accelerationSaveFeedback("turbo_8step", {
    ready: true, acceleration_mode: "sage_attention", h3_nodes: { ok: true }
  }).state, "已保存但未生效");
});
test("missing LoRA blocks success feedback", () => {
  const result = accelerationSaveFeedback("turbo_8step", {
    ready: true, acceleration_mode: "turbo_8step", h3_nodes: { ok: false, missing: ["Turbo LoRA 模型"] }
  });
  assert.equal(result.state, "依赖未就绪");
  assert.match(result.message, /Turbo LoRA/);
});
test("only matching ready mode reports automatic LoRA loading", () => {
  const result = accelerationSaveFeedback("turbo_8step", {
    ready: true, acceleration_mode: "turbo_8step", h3_nodes: { ok: true }
  });
  assert.equal(result.state, "已生效");
  assert.match(result.message, /自动加载 Turbo LoRA/);
});
test("unavailable status does not imply save failure or active mode", () => {
  assert.equal(accelerationSaveFeedback("turbo_8step", null).state, "已保存，待确认");
});
