# Inno 中文语言文件下载成 HTML 导致编译失败

## 问题表现

ISCC 报 ChineseSimplified.isl 第一行 `Text is not inside a section`。

## 触发条件与根本原因

系统已存在同名语言文件，但内容实际是旧下载地址返回的 404 HTML，而非 Inno 的 [LangOptions]/[Messages] 文件。

## 正确解决方案

从 Inno Setup 官方 jrsoftware/issrc 仓库的 Files/Languages/ChineseSimplified.isl 获取文件，下载使用 curl -fL 校验 HTTP 错误，将验证后的副本保存在 scripts/installer，并让安装脚本引用项目副本。

## 验证方法

检查文件起始注释与 INI 分节，并实际运行 ISCC。不要仅检查“文件存在”。

## 如何避免

不依赖机器上来源未知的同名语言文件；固定构建资源并纳入版本管理。

## 影响模块

Windows 离线安装包构建。
