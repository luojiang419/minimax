# 魔塔更新清单的UTF-8与LF一致性

表现：Windows发布Linux更新时，读取中文latest.json出现GBK解码错误；明确UTF-8后，魔塔清单JSON内容一致，但匿名下载大小及SHA256与本地不同，发布校验仍失败。

根因：Python的Path.read_text默认依赖系统编码；Windows的write_text默认会把换行转成CRLF，而魔塔Git仓库规范化文本为LF。此次首个Linux清单本地586字节、公开570字节，差值正好为16个换行，JSON字段及应用包大小/哈希完全一致。

解决：读取发布清单和构建凭据一律encoding='utf-8'；生成用于逐字节校验的文本采用UTF-8编码后write_bytes，固定LF。已发布版本包保持不可变，不为文本换行问题覆盖ZIP；规范化本地latest后重新核对并更新可变的Linux latest即可。

验证：Linux0.1.0应用包1418212字节，公开下载SHA256与本地一致；规范化后的570字节latest也逐字节一致。已在真实节点通过网页按钮完成0.0.0→0.1.0下载、API重启和自动页面恢复。Windows旧updates/latest.json哈希未变。

0.4.189 发布复现：公开 DLSS 5 清单和新 Windows 工作树中的 JSON 内容完全一致，但 Git 自动转换了 58 个行尾，导致发布脚本的字节哈希检查停止。对 `scripts/dlss5-runtime.json` 设置 `text eol=lf`，核对本地与公开原始字节的 SHA-256 后重新构建安装器。沿用已发布依赖的版本、地址和内容。
