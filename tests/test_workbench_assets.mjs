import test from "node:test";
import assert from "node:assert/strict";
import { appendAssetFiles } from "../desktop-workbench/src/assets.js";

globalThis.createImageBitmap = async () => ({width:32, height:32, close() {}});

test("两种模式仅提交各自的图片、视频或首尾帧字段", async () => {
  const picture = new File(["image"], "image.jfif", {type:"image/jpeg"});
  const video = new File(["video"], "video.mp4", {type:"video/mp4"});
  const references = [{file:picture, video:false}, {file:video, video:true}];
  const frames = {first_frame:{file:picture}, last_frame:{file:picture}};
  const multi = new FormData();
  await appendAssetFiles(multi, "references", references, frames);
  assert.deepEqual([...multi.keys()], ["reference_images", "reference_videos"]);
  const keyframes = new FormData();
  await appendAssetFiles(keyframes, "keyframes", references, frames);
  assert.deepEqual([...keyframes.keys()], ["first_frame", "last_frame"]);
  assert.equal(keyframes.get("first_frame").name, "image.jpg");
  assert.equal(picture.name, "image.jfif");
  const empty = new FormData();
  await appendAssetFiles(empty, "keyframes", references, {});
  assert.equal([...empty.keys()].length, 0);
});
