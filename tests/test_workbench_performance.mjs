import test from "node:test";
import assert from "node:assert/strict";
import { pageCount, lastOffset, worksFailure, LatestRequest, createPoller, ThumbnailLoader } from "../desktop-workbench/src/performance.js";

test("区分服务未启动、跨域网络故障、旧版接口和请求失败", () => {
  assert.match(worksFailure(new TypeError("Failed to fetch"), { running: false }), /服务未启动/);
  assert.match(worksFailure(new TypeError("Failed to fetch"), { running: true }), /无法连接本地服务/);
  assert.match(worksFailure(Object.assign(new Error("Not Found"), {status: 404}), {running:false}), /需要更新/);
  assert.match(worksFailure(Object.assign(new Error("busy"), {status: 503}), {running:false}), /busy/);
  assert.match(worksFailure(Object.assign(new Error(), {name:"TimeoutError"}), {running:true}), /超时/);
});

test("分页覆盖空库、整页和超过200条的尾页", () => {
  assert.equal(pageCount(0, 24), 1);
  assert.equal(lastOffset(0, 24), 0);
  assert.equal(lastOffset(240, 24), 216);
  assert.equal(lastOffset(251, 100), 200);
});

test('离开作品页后取消在途缩略图并立即归还并发槽位', () => {
  globalThis.IntersectionObserver = class { observe() {} unobserve() {} };
  const loader = new ThumbnailLoader(1);
  const old = {isConnected:true,dataset:{src:'old'},removeAttribute(){this.src='';}};
  const next = {isConnected:true,dataset:{src:'new'},removeAttribute(){this.src='';}};
  loader.queue = [old,next]; loader.pump();
  assert.equal(loader.active,1);
  loader.release({contains:image=>image===old});
  assert.equal(old.src,'');
  assert.equal(next.src,'new');
  assert.equal(loader.active,1);
  loader.release({contains:()=>true});
  assert.equal(loader.active,0);
  assert.equal(loader.inflight.size,0);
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
