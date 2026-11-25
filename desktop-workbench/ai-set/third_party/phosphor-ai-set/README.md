# AI片场双色图标固定资源

Phosphor Icons 2.1.1 Duotone，MIT许可，8个菜单图标及2个摄影机视角锁状态图标，均为上游原始SVG。来源和SHA256见 [manifest.json](manifest.json)，许可见 [LICENSE](LICENSE)。

入口与文件按环境、场景、角色、场次、拍摄、素材、时间轴、版本分享对应；菜单图标由 `src/ai-set/dock-icons.mjs` 引用，锁状态图标由 `src/ai-set/workbench.mjs` 引用，通过 `tools/build-ai-set.mjs` 内联到主脚本，不依赖在线CDN。界面配色由 `src/ai-set/appearance.css` 控制，标签和点击区域保持原样。
