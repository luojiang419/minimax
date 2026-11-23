# Windows PowerShell 5 中文脚本使用 UTF-8 BOM

表现：执行 UTF-8 无 BOM 的 publish_modelscope_update.ps1 时，中文报错字符串乱码，解析器在后续 check_h3_release.py 或 publish_h3_dependencies.ps1 附近报 Unexpected token、Missing closing }，但脚本文本看起来没有引号或括号问题。

根因：Windows PowerShell 5 默认按本机 ANSI 代码页读取无 BOM 文件；某些 UTF-8 中文字节被错误解码后影响字符串解析。PowerShell 7 的默认 UTF-8 读取不能代表 PowerShell 5 也能正确运行。

解决：保留原 UTF-8 内容，在文件开头增加 EF BB BF；不修改发布顺序和校验逻辑，不用改写命令绕过发布门禁。供 Windows PowerShell 5 执行的中文脚本和动态安装包装脚本应明确带 BOM。

验证：2026-10-17 补标记后，同一条 powershell -NoProfile -ExecutionPolicy Bypass -File scripts/installer/publish_modelscope_update.ps1 命令成功发布 0.4.131，全部依赖、安装包完整回下载和最终公开通道回读校验通过。此前解析失败发生在执行前，未改变魔塔发布状态。
