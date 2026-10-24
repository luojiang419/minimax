# 浏览器视频裁切依赖

mediabunny 1.61.6（MPL-2.0），完整原始源码：https://registry.npmjs.org/mediabunny/-/mediabunny-1.61.6.tgz 。
本目录发布由未修改的 npm 源码打包的浏览器模块，许可证见 LICENSE。
可复现构建：在 scripts/browser-media 执行 npm ci 和 npm run build，再运行 node desktop-workbench/scripts/sync-clone-center.mjs。
依赖随工作台静态文件发布，运行时不访问 CDN，不需要安装本地 Python 或 ffmpeg。
