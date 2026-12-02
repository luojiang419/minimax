# 051 - JS 语法检查无法发现 TDZ 错误

## 现象

`node --check control-panel/src/main.js` 通过，但页面加载后立即抛出 `ReferenceError: Cannot access ... before initialization`，控制面板状态区域无法正常更新。

## 原因

`node --check` 只检查 JavaScript 语法是否合法，不执行代码。`let` 和 `const` 变量在声明前被读取属于运行时暂时性死区（TDZ）错误，因此纯语法检查不会报告。

## 解决方法

- 把共享状态变量声明移到所有初始化函数和事件绑定之前。
- 在模拟 Tauri 桥接的真实 DOM 环境中加载页面，覆盖脚本初始化和状态渲染路径。
- 同时检查浏览器控制台，不能把 `node --check` 通过当作前端运行正常。

## 后续规避

- 新增顶层状态变量后，确认声明顺序早于任何函数调用和初始化副作用。
- 前端改动至少执行“语法检查 + DOM 加载冒烟测试”。
- 对启动中、失败、就绪等关键状态分别构造数据进行渲染验证。


## MiniMax 工作台进阶编辑启动复现

- 表现：用户保存「进阶编辑」后重启，桌面页能显示静态框架，但导航和按钮无法点击。Web 入口可能显示连接失败。
- 根因：`IntervalEditor` 在构造期间同步调用 `onUpdate`，生成按钮回调读到了尚未初始化的 `generationVideoPicker`，模块在绑定导航之前中断。
- 修复：在桌面源码里先绑定生成 API 选择器，再构造分段编辑器。Web 资源由同一份源码生成并同步 manifest。桌面升级重新构建内嵌资源并更新 WebView 缓存标识，保留用户原有编辑模式与草稿。
- 验证：浏览器在加载前预置 `minimax.editor-mode.v1.video=advanced`，修复前可复现导航无效，修复后可进入视频创作、设置和作品管理且页面无异常。回归用例位于 `tests/test_interval_controls_browser.py`。

本机 0.4.203 构建源码为 `a495bf6e`，安装包和本机服务均用预置「进阶编辑」的浏览器会话复测通过。已核验 723 个应用文件、303 项 Web 哈希、内嵌脚本缓存标识及桌面窗口启动。旧 EXE 和 Web 资源备份在 `backup/v072`。
