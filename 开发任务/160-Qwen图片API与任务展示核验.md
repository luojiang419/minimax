[CODEX_LONG_TASK_CONTINUE_V3]

# Qwen 图片 API 与任务展示核验

状态：完整生图兼容接口、页面透明背景选项、真实生成验收及桌面构建完成，本地提交交付。
下一步：旧客户端基础地址改为 `http://地址:7860/qwen`；在线图片页刷新即可使用透明背景，桌面安装版需使用本次新构建。
TODO：无功能遗留。未关闭或覆盖当前运行的桌面安装程序，未发布升级安装包。
最近验证：最终组合 49 项 API／浏览器／作品检查通过，补充 20 图页面回填和完整 64 位种子边界各 1 项通过，共 51 项；Ruff、JS 语法和 diff 检查通过。5 个真实生成任务成功，含 API 蒙版透明图与页面透明选项；最终桌面 `npm.cmd run build` 成功（2m23s）。
Branch/Commit：`fix/qwen-api-task-visibility`，本文件所在提交，基于 `513955d`。
GitHub：2026-10-17 已检查，本次仅本地提交。
阻塞：无。保留原有 126 文档与运行数据；不停止工作台窗口或 ComfyUI，不打断生成任务。

## 验收

- 模型发现、同步生成、参考图编辑及异步图片任务均使用同一归档，返回结果与保存的参数一致。
- API 请求执行中出现在最近创作任务卡，完成后出现图片；完成作品可在作品管理的全部和图片筛选内定位。
- 编辑接口支持 `image` 与常见客户端的 `image[]` 上传字段，明确处理 steps、seed 和透明背景要求，不静默忽略。
- 隔离测试覆盖接口到页面；至少一次本机真实 Qwen API 生成成功，结果可下载且两个页面均可见。
- 提供中文调用示例和同步等待时间、异步轮询、展示位置说明；记录实际验证和 Git 交付。

## 用户追加范围（已明确确认）

- 用户计划不再维护 `G:/app/qwen2.1`，选择“完整兼容生图 API，包括蒙版、透明背景和任务/图库查询”。本轮不迁移账号、API Key 管理与旧图库数据。
- 旧 `/api/jobs` 与本项目视频接口冲突；使用 `http://地址:7860/qwen` 为兼容基础地址，保留旧 `/api/jobs`、`/api/images` 等路径和契约。现有顶层 `/v1/images/*` 继续可用，全部调用共用当前项目图片归档。
- 旧项目实际支持 20 张／24MiB 参考图，超出模型 16 槽时打包联系表；蒙版占一个槽，白色编辑、黑色保留，并在输出像素合成保留区域。透明背景使用独立 BiRefNet CPU 分割。
- 旧接口包含 `/health`、`/v1/models`、两种同步生成、异步创建／列表／详情、图库搜索／收藏过滤／详情／原图／参考图／收藏切换／删除。账号、密钥和助手配置不在本次选定范围。
- 已读取旧 `studio_api.py`、`docs/API.md`、`transparent_background.py`，只读参考，未修改旧项目。

## 已完成基础验证

- 修复 multipart 编辑忽略 steps、seed、transparent，增加 `image[]`；后续按用户追加要求支持蒙版和透明 PNG。
- 新增 `tests/test_image_api_visibility_browser.py`：真实 FastAPI 路由、SQLite 与静态页面串联，模拟推理，验证 API 执行中卡片、完成的批量图片和作品类型筛选；generations 的 b64_json 和 edits 的 URL 均通过。
- 新增中文 `API文档-Qwen2.1图片创作.md` 和 README 链接，已更新完整兼容路径、调用示例和本轮权限范围。
- 在确认视频、图片、克隆和 ComfyUI 队列均空后，仅将本项目 Web API 从 PID 99248 重启至 86444，保留原环境及 8188 ComfyUI、工作台窗口。
- 真实文生图任务 `9bbb5084bff94d9ab25bedad3bae7bf9` → 图片 `8d4e5ebccf974154922887f1c90230cf`；真实编辑任务 `9cd28f73e7874670923be5a8d8d79e33` → 图片 `18aa24964a4741ccafc52ff60fa5204a`。原图可下载，steps 和 seed 一致，作品 API 的 image/all/video 查询总数分别 1/1/0。
- `.tmp/qwen-api-live/` 保存结果 JSON、生成图片及实际最近创作截图。本机工作台 EXE 仍运行原安装版，未覆盖或关闭。

## 最终实现

- `app/qwen_api.py`：同一 Web 服务挂载 `/qwen` 子应用，复用当前 `ImageStudio`；兼容旧 health、模型、两种同步生成、异步任务和图库的全部生图路由，提供收藏、搜索、参考图下载和 204 删除。已有 H3 `/api/jobs` 保持原功能。
- `app/image_processing.py`：20 张参考图按模型槽位打包，完整保存原图；蒙版白色编辑、黑色保留，轻度羽化并按最终像素尺寸合成，空白蒙版在排队前拒绝。
- `app/image_background.py`、`scripts/qwen21-background-model.json`：固定 BiRefNet revision 和四个文件哈希，首次从已验证 HF 缓存或公开固定版本下载源补齐到本项目 `models/image-background/BiRefNet`。本机已补齐并实际执行成功，444,473,596 字节权重独立于旧 Qwen 路径，代码及资源不从旧项目导入。
- 透明模型使用 CPU，与生成服务共用现有 Python 中的 PyTorch、torchvision、transformers；`requirements-image.txt` 声明 timm，MIT 许可保存在 `third_party/birefnet/LICENSE`。没有改写已发布的 H3／Qwen 后端依赖清单，没有发布新依赖包或安装器。
- 图片页面新增“透明背景”选项，接入生成请求、草稿、刷新恢复及继续编辑，预览元数据标明透明 PNG。参考图 UI 同步支持 20 张／24MiB，API 20 图回填不会出现 20/16。蒙版仍通过 API 提交，页面回填蒙版任务时明确提示该差异。
- API 保持 0～2^63-1 的种子范围，批量结果逐张加一，越界组合在排队前拒绝；当前页面原有安全整数限制保持有效。

## 最终验证

- `tests/test_qwen_api_compat.py` 7 项：完整旧路径、URL/base64、任务 counts/progress、图库／收藏／删除、原始参考图、20 图打包、蒙版像素保留、可空采样进度及种子边界。
- `tests/test_image_api_visibility_browser.py` 2 项：外部 generations 和 edits 请求经过实际 API 和持久化，执行中在最近创作可见，完成图片进入两个页面。
- 继续编辑、透明选项提交／保存／恢复、清空输入、前端副本、作品类型筛选及分页组合验证共 49 项通过；随后新增 20 图回填和种子边界各 1 项通过。测试 fixture 使用模块内别名，避免与浏览器的同名 studio fixture 冲突。
- 真实兼容蒙版透明任务 `c573213fbb564d3ca6a8de61c2c94042` → 图片 `e23756fb7bad4a66bd03a6c2a964bc01`：RGBA、alpha 范围 0～255，黑色蒙版覆盖处原始 RGB 像素一致，收藏、参考图、最近任务及作品筛选正常。
- 真实兼容异步任务 `c9c44e016f4e45649372e86358ccfaf4` → 图片 `6a013b51da534c388d7a4a8c020273d6` 完成。实测发现采样事件空值引发兼容进度查询 500，已修复，并用页面任务实际连续轮询 33 次确认无错误；完成结果可从兼容路径下载。
- 页面实际勾选“透明背景”生成任务 `011494c548d54d66a3d151e29b195d0c` → 图片 `a77973553d5a438696f902481d8e5b78`：RGBA、alpha 0～255；最近创作展示透明结果，作品 all/image 可查询到，同一任务可以通过兼容接口轮询。
- 实际桌面源码预览连接当前 7860 服务，作品总数 2319（含 11 张图片），图片筛选＋提示词搜索可以准确定位上述 API 蒙版透明图。截图 `compat-works.png`；原有工作台窗口未关闭。
- BiRefNet 三个小文件从固定公开地址完整下载并验证 SHA-256，权重 Range 下载 HTTP 206；本机完整权重从缓存复制后逐文件哈希通过，实际 CPU 分割输出 RGBA 及 alpha 0～255。
- 最终 Web API PID 35164，7860，8188 ComfyUI 未停止；重载前均检查图片、视频、克隆及 ComfyUI 队列为空。正式版本保持 0.4.130，最终 EXE 位于 `desktop-workbench/src-tauri/target/release/minimax-h3-workbench.exe`。
- 验收后已关闭两个临时浏览器页及本次创建的 7872 预览进程 PID 104108，并恢复图片页验证前的输入和透明设置；测试生成图片及验收证据保留。
