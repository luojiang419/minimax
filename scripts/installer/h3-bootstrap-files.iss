; 所有后续升级持续携带，用户无需先安装任何中间版本。
Source: "{#ProjectRoot}\scripts\repair_arm64.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\h3-arm64-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\favorite_director.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_wildcards.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_prompt_resources.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\moody_video.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_resources\manifest.json"; DestDir: "{app}\app\workflow_resources"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\h3-arm-compat.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\validate_h3_minimal_generation.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\openjutsu_center.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\openjutsu_region.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\openjutsu_workflow.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\openjutsu-models.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\openjutsu-runtime.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\third_party\openjutsu\*"; DestDir: "{app}\third_party\openjutsu"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\app\prompt_intent.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\prompt_rules\user-intent.json"; DestDir: "{app}\app\prompt_rules"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\shot-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\shot_dependencies.py"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\h3_models.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\h3-models.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
; 大型节点和 Python/ComfyUI 兼容依赖由该清单在启动时从魔塔补齐。
Source: "{#ProjectRoot}\app\workflow_dependencies.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\model_download_network.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\workflow-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\external_models.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_center.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\job_store.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\zimage_workflow.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_recipes.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_runtime.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_templates\krea.json"; DestDir: "{app}\app\workflow_templates"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_templates\zit-i2i.json"; DestDir: "{app}\app\workflow_templates"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_templates\zib-zit.json"; DestDir: "{app}\app\workflow_templates"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_templates\moody-fps.json"; DestDir: "{app}\app\workflow_templates"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_templates\krea-v5.json"; DestDir: "{app}\app\workflow_templates"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_templates\zit.json"; DestDir: "{app}\app\workflow_templates"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_resources\*"; DestDir: "{app}\app\workflow_resources"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\scripts\workflow-model-catalog.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\krea_workflow.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\comfy_extensions\minimax_external_models\__init__.py"; DestDir: "{app}\comfy_extensions\minimax_external_models"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\h3_dependencies.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\clone_depth_runtime.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\process_lock.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\h3-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\qwen_dependencies.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\qwen21-models.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\qwen21-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\third_party\qwen-image21\*"; DestDir: "{app}\third_party\qwen-image21"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "{#ProjectRoot}\app\image_background.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\image_background_runtime.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\tools\image_background\worker.py"; DestDir: "{app}\tools\image_background"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\qwen21-background-model.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\qwen21-background-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\third_party\birefnet\LICENSE"; DestDir: "{app}\third_party\birefnet"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\requirements-image.txt"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\vosr2-models.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\vosr_runtime.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\vosr_upscale.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\vosr_worker.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\third_party\vosr2\*"; DestDir: "{app}\third_party\vosr2"; Excludes: "__pycache__\*,*.pyc"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall

Source: "{#ProjectRoot}\app\h3_vsa.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\h3-vsa-models.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\assistant_settings.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall

Source: "{#ProjectRoot}\app\moss_runtime.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\moss_workflow.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\moss_dependencies.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_templates\moss.json"; DestDir: "{app}\app\workflow_templates"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\app\workflow_templates\moss-hd.json"; DestDir: "{app}\app\workflow_templates"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\moss-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall

Source: "{#ProjectRoot}\app\seedvr_video.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall

; MiniMax Image按需补齐；不携带权重或后端兼容归档。
Source: "{#ProjectRoot}\scripts\minimax-image-models.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\minimax-image-dependencies.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall

; 局部编辑与 AI 片场完整资源清单；大型权重按需从魔塔下载。
Source: "{#ProjectRoot}\app\creative_resources.py"; DestDir: "{app}\app"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\scripts\creative-tools-resources.json"; DestDir: "{app}\scripts"; Flags: ignoreversion uninsneveruninstall
Source: "{#ProjectRoot}\third_party\sam\*"; DestDir: "{app}\third_party\sam"; Flags: ignoreversion uninsneveruninstall
