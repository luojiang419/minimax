# 087 - 参考视频 Web 与 API 接入

生成时间：2026-08-13

## 已完成内容

- “多参考图”界面升级为“多参考素材”，图片与视频分组展示。
- Web 支持创建、替换、拖放和移除 1–3 个参考视频槽位，支持 MP4/MOV 预览。
- 表单提交新增同名 multipart 字段 `reference_videos`。
- 提交校验改为参考图片或参考视频至少存在一个，不再强制必须有图片。
- 历史作品重新编辑时可通过参考素材读取接口回填参考视频。
- 作品卡片、全部视频列表和活动任务显示图片数与视频数。
- 新增 multipart 和 JSON Base64 API 回归测试，专项测试总计 9 项。
- 使用本地独立测试端口完成浏览器动态交互验证，测试服务和临时视频均已清理。

## 当前模块和修改文件

- 当前模块：Web 多参考素材界面、开发者 API 表单与历史回填。
- `web/index.html`
- `web/app.js`
- `web/styles.css`
- `tests/test_reference_video.py`

## 代码前后对比 / Diff

修改前：

```javascript
referenceSlots.forEach((slot) => {
  if (slot.file) body.append("reference_images", slot.file);
});
```

修改后：

```javascript
referenceSlots.forEach((slot) => {
  if (slot.file) body.append("reference_images", slot.file);
});
referenceVideoSlots.forEach((slot) => {
  if (slot.file) body.append("reference_videos", slot.file);
});
```

提交校验修改前只统计图片；修改后同时统计：

```javascript
const selectedImageCount = referenceSlots.filter((slot) => slot.file).length;
const selectedVideoCount = referenceVideoSlots.filter((slot) => slot.file).length;
if (selectedImageCount + selectedVideoCount === 0) {
  return "多参考素材模式至少需要上传 1 个参考图片或参考视频";
}
```

## 验证命令与结果

```text
node --check web/app.js
通过

.venv\Scripts\python.exe -m unittest tests.test_reference_video -v
Ran 9 tests ... OK

浏览器动态验证：
- 添加参考视频后槽位可见。
- 连续添加到 3 个后“添加参考视频”按钮禁用。
- 选择 MP4 后视频预览可见，提示显示“已选择 1 个参考视频”。
- 移除槽位后数量和按钮状态恢复。
- 文件 accept 为 video/mp4, video/quicktime, .mp4, .mov。
```

## 待办清单

- [x] Web 槽位、拖放、预览和移除。
- [x] multipart 表单提交字段。
- [x] 历史作品参考视频回填。
- [x] 作品列表参考素材计数。
- [x] multipart/JSON API 回归测试。
- [ ] 更新 README、H3 能力分析和公网 API 文档。
- [ ] 递增控制面板版本、创建大模块备份并完成全量测试和构建。

## 下一步

更新面向用户和开发者的文档，明确 `reference_videos` 的格式、限制、标签与调用示例；随后递增版本并执行全量验证。

## 已知避坑和恢复说明

- Web 历史作品中旧记录没有 `reference_videos`，读取时必须使用 `(item.reference_videos || [])` 保持兼容。
- 参考视频预览的对象 URL 在替换或移除时必须释放，避免长时间使用页面造成内存累积。
- 浏览器资源缓存版本已更新为 `20260813-reference-video`，避免旧 JS/CSS 掩盖新功能。
