; 所有后续升级持续携带，用户无需先安装任何中间版本。
; 大型节点和 Python/ComfyUI 兼容依赖由该清单在启动时从魔塔补齐。
Source: "{#ProjectRoot}\app\h3_dependencies.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\clone_depth_runtime.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\process_lock.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\h3-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\qwen_dependencies.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\qwen21-models.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\qwen21-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\third_party\qwen-image21\*"; DestDir: "{app}\third_party\qwen-image21"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
