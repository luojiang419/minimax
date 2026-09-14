import test from "node:test";
import assert from "node:assert/strict";
import { pageCount, lastOffset, LatestRequest, createPoller } from "../desktop-workbench/src/performance.js";

test("分页覆盖空库、整页和超过200条的尾页", () => {
  assert.equal(pageCount(0, 24), 1);
  assert.equal(lastOffset(0, 24), 0);
  assert.equal(lastOffset(240, 24), 216);
  assert.equal(lastOffset(251, 100), 200);
});

test("旧请求取消后不能发布结果", () => {
  const latest = new LatestRequest();
  const first = latest.begin();
  const second = latest.begin();
  assert.equal(first.signal.aborted, true);
  assert.equal(first.current(), false);
  assert.equal(second.current(), true);
  latest.cancel();
  assert.equal(second.current(), false);
});

test("慢轮询不重叠，隐藏时暂停，恢复只补一次", async () => {
  let resolve;
  let visible = true;
  let calls = 0;
  const poller = createPoller(() => { calls++; return new Promise(r => { resolve = r; }); }, () => 10000, () => visible);
  const first = poller.wake();
  await poller.wake();
  await poller.wake();
  assert.equal(calls, 1);
  visible = false;
  poller.pause();
  resolve();
  await first;
  await poller.wake();
  assert.equal(calls, 1);
  visible = true;
  const second = poller.wake();
  assert.equal(calls, 2);
  visible = false;
  resolve();
  await second;
  poller.pause();
});
