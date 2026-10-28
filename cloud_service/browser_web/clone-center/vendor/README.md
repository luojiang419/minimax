# 浏览器视频裁切依赖

mediabunny 1.61.6（MPL-2.0），完整原始源码：https://registry.npmjs.org/mediabunny/-/mediabunny-1.61.6.tgz 。
本目录发布由未修改的 npm 源码打包的浏览器模块，许可证见 LICENSE。
可复现构建：在 scripts/browser-media 执行 npm ci 和 npm run build，再运行 node desktop-workbench/scripts/sync-clone-center.mjs。
依赖随工作台静态文件发布，运行时不访问 CDN，不需要安装本地 Python 或 ffmpeg。

同一模块也导出 VideoSampleSink 与 UrlSource，供自动探测镜头按时间顺序解码源视频。镜头检测不上传本地文件，不需要启动生成服务。

精准镜头检测：ONNX Runtime Web 1.22.0（MIT，`ort/LICENSE`）的 JS 胶水随页面发布，WASM 11,210,254 字节及 TransNet V2 ONNX 31,250,929 字节按需下载、SHA-256 校验并存于浏览器 IndexedDB；不随升级包携带模型或 WASM 大文件。
模型固定来源 `elya5/transnetv2@e1cfcb717af91e41ffb84b5fd851505682c576ee`，SHA-256 `c4d54a682bace32f25136ef83ca2c9d403e8f8193775efeb995172a0d95a8e0c`；原作 https://github.com/soCzech/TransNetV2 ，MIT 见 `TRANSNET-LICENSE`。模型输入 float32 RGB `[1,100,27,48,3]`，像素值 0–255；重叠 25 帧上下文、每次保留中间 50 帧。精确文件来源、大小与哈希在共享 `shot-model.js`，运行时不上传用户视频。

运行时统一从魔塔固定依赖目录下载，完整清单为 `scripts/shot-dependencies.json`，标准同步生成 `shot-model-manifest.js` 后由客户端导入。上面的 Hugging Face 地址仅记录原始模型来源；用户端不再依赖 Hugging Face 或第三方 CDN。缺失/损坏时自动下载并校验，同哈希缓存跨应用版本复用。
