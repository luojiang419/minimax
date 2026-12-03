"""累计功能和安装载荷凭据：标准构建与发布共用，拒绝旧实现与构建后换件。"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import re
from pathlib import Path


# 只增加已集成能力；具体行为由对应浏览器/后端回归验证。
FEATURES = {
    'upscale-execution-delivery': {
        'app/lan.py': ('/local/upscale-executions', 'acknowledge_upscale', 'awaiting_requester'),
        'app/server.py': ('/api/upscale/{task_id}/received', 'upscale-deliveries'),
        **{name: ('upscale-execution|', '成片已就绪 · 待请求机取回', 'result.delivery_ack')
           for name in ('desktop-workbench/src/demo-runtime.js', 'web/studio/demo-runtime.js')},
    },
    'archive-recovery-and-client-history-identity': {
        'desktop-workbench/src-tauri/src/state_store.rs': ('remote_archive::restore_archive',),
        'app/lan_storage.py': ('def archive_sources(', "self._archives_by_job"),
        **{name: ('runtime.visibleHistoryBase', 'submitted.has(row.id)')
           for name in ('desktop-workbench/src/demo-runtime.js', 'web/studio/demo-runtime.js')},
    },
    'archived-video-local-gpu-fallback': {
        'app/lan.py': ('/upscale/availability', 'remote_available', 'runtime.execution_nodes()'),
        'desktop-workbench/src-tauri/src/remote_archive.rs': ('fn local_archive_filename(', 'archived_media_exists'),
        **{name: ('archivedUpscaleEndpoint(signal)', 'idle_only=true', 'archiveKey: job.archiveKey', "localCommand('upscale_video'")
           for name in ('desktop-workbench/src/demo-runtime.js', 'web/studio/demo-runtime.js')},
    },
    'stable-work-refresh-and-lan-history-aliases': {
        'app/lan.py': ("aliases.add('file:' + work['filename'])", "history = [item for item in history if item['id'] not in aliases]"),
        'desktop-workbench/src/remote-tasks.js': ('const files = new Map(), workIds = new Map()', 'works:raw.works?.map'),
        'desktop-workbench/src/demo-runtime.js': ('const workCardSnapshots = new WeakMap()', 'grid.insertBefore(card'),
        'web/studio/demo-runtime.js': ('const workCardSnapshots = new WeakMap()', 'grid.insertBefore(card'),
    },
    'local-upscale-engine-without-device-inspection': {
        'app/topaz_video.py': ('GetLogicalDrives', 'GetDriveTypeW'),
        'app/browser_settings.py': ('settingsOnly', 'load_upscale_settings(root)'),
        'desktop-workbench/src-tauri/src/main.rs': ('fn local_upscale_engine(', 'if settings_only == Some(true)'),
        'desktop-workbench/src/demo-runtime.js': ('{settingsOnly:true}', 'ensureServiceRuntime(localCommand)'),
    },
    'private-archive-upscale-offload': {
        'app/lan.py': ("@router.post('/upscale/local-archive')", '/upscale/results/{filename}', "not info.get('busy')"),
        'app/lan_tasks.py': ('def private_upscale_path(', 'return_to_client'),
        'desktop-workbench/src-tauri/src/main.rs': ('fn local_archive_video(',),
        'desktop-workbench/src/demo-runtime.js': ("invoke('local_archive_video'", 'acknowledgeReturnedUpscale'),
    },
    'server-video-upscale-variant-sync': {
        'app/lan_tasks.py': ('def video_upscales(', 'def attach_video_upscale('),
        'app/jobs.py': ('def enrich_job_outputs(',),
        'desktop-workbench/src-tauri/src/remote_archive.rs': ('["localOutput"]', 'if retained {'),
        **{f'{prefix}/remote-tasks.js': ('const needsVariant =', 'mergeUpscale(previous.upscale', 'transferBase')
           for prefix in ('desktop-workbench/src', 'web/studio')},
    },
    'restored-video-editor-navigation': {
        path: ('const generationVideoPicker = bindGenerationPicker(', '\ninstallVideoIntervals();')
        for path in ('desktop-workbench/src/demo-runtime.js', 'web/studio/demo-runtime.js')
    },
    'video-task-views-and-elapsed-badges': {
        **{path: ('id="videoTaskViews"', 'data-task-view-option="metadata"', 'data-task-view-option="thumbnails"',
                  'data-task-view-option="list"', '.task-elapsed:not(.has-task-time)', 'aria-label="清理失败任务"')
           for path in ('desktop-workbench/src/index.html', 'web/index.html')},
        **{path: ('function applyTaskView(', 'minimax-video-task-view', 'function setTaskElapsed(')
           for path in ('desktop-workbench/src/demo-runtime.js', 'web/studio/demo-runtime.js')},
    },
    'workflow-lora-file-import-and-strength': {
        'app/browser_workbench.py': ("@router.post('/api/workbench/workflow-lora')", 'def import_workflow_lora('),
        'desktop-workbench/src/workflow-center.js': ('function saveLoras(', 'function attachLora(', 'async function addLora(', '/api/workbench/workflow-lora'),
        'web/studio/workflow-center.js': ('function saveLoras(', 'function attachLora(', 'async function addLora(', '/api/workbench/workflow-lora'),
    },
    'stable-h3-resolution-presets': {
        'app/h3_workflow.py': ('SELECTABLE_RESOLUTION_PRESETS = tuple(',),
        'desktop-workbench/src/resolution-selectors.js': ('function isSelectableResolution(', 'return !value.endsWith(retiredResolutionNote)'),
        'web/studio/resolution-selectors.js': ('function isSelectableResolution(', 'return !value.endsWith(retiredResolutionNote)'),
    },
    'low-vram-standard-video-choice': {
        'desktop-workbench/src/workflow-center.js': ("legacy.hidden=policy.effective_mode==='vsa_4step'||!id||id==='__legacy__'||id==='h3-default'",),
        'web/studio/workflow-center.js': ("legacy.hidden=policy.effective_mode==='vsa_4step'||!id||id==='__legacy__'||id==='h3-default'",),
    },
    'resident-local-assistant-and-generation-handoff': {
        'app/local_assistant_runtime.py': ('def load(model_id):', "phase='resident'", 'residency.register(OUTPUT_DIR'),
        'app/local_assistant_residency.py': ('def release(directory):', 'process.wait(timeout=8)', 'release_requested'),
        'app/gpu_scheduler.py': ('def check_handoff():', 'release_assistant(directory)'),
        'app/local_assistant.py': ("action == 'load'", "action == 'status'"),
        'desktop-workbench/src/local-assistant.js': ('data-la-lifecycle', "action:'load'", "action:'release'"),
        'web/studio/local-assistant.js': ('data-la-lifecycle', "action:'load'", "action:'release'"),
    },
    'atlas-in-place-gallery': {
        'app/atlas_workbench.py': ('uuid.NAMESPACE_URL, work_key', 'atlas_revision={state["revision"]}', "old['atlas_internal'] = True"),
        'desktop-workbench/src/image-studio/app.js': ("thumbnail.getAttribute('src')!==image.url", "syncListOrder($('gallery'), nodes)", 'const images=[...nextJobs.flatMap(job=>job.images),'),
        'web/image-studio/app.js': ("thumbnail.getAttribute('src')!==image.url", "syncListOrder($('gallery'), nodes)", 'const images=[...nextJobs.flatMap(job=>job.images),'),
    },
    'video-task-history-and-selected-path': {
        'app/job_store.py': ('_HISTORY_FILTER', 'is_upscaled_output(output)', 'item.get("isUpscaleVariant")'),
        'desktop-workbench/src/demo-runtime.js': ('async function openWorkPath(', 'openWorkPath(selectedTaskWork(job))', 'const tasks=hideLanExecutions(rows).filter(row=>!row.isUpscaleVariant'),
        'web/studio/demo-runtime.js': ('async function openWorkPath(', 'openWorkPath(selectedTaskWork(job))', 'const tasks=hideLanExecutions(rows).filter(row=>!row.isUpscaleVariant'),
    },
    'local-assistant-unified-test': {
        'desktop-workbench/src/demo-runtime.js': ('return local ? [local] : withCompanionProviders(apiProviders());', "qs('.test-api-chat').disabled = false"),
        'desktop-workbench/src/assistant-chat.js': ("providers[0].baseUrl === 'local://assistant'", '测试本地模型'),
        'web/studio/demo-runtime.js': ('return local ? [local] : withCompanionProviders(apiProviders());', "qs('.test-api-chat').disabled = false"),
    },
    'single-featured-assistant-recommendation': {
        'desktop-workbench/src/local-assistant-downloads.js': ('const recommendedFamily = families[0]?.base.id', "fit !== 'recommended' || showRecommendation", 'base.id === recommendedFamily'),
        'web/studio/local-assistant-downloads.js': ('const recommendedFamily = families[0]?.base.id', "fit !== 'recommended' || showRecommendation", 'base.id === recommendedFamily'),
    },
    'zero-office-vram-and-unified-desktop-nodes': {
        'app/config.py': ('DEFAULT_COMFY_VRAM_RESERVE_GB = 0.0', 'Office VRAM reservation is retired'),
        'app/comfy_client.py': ('command.extend(["--reserve-vram", _format_cli_float(vram_reserve_gb)])',),
        'desktop-workbench/src/cluster-settings.js': ('{pool=null}', 'await pool.save(', 'function poolData()'),
        'desktop-workbench/src/demo-runtime.js': ("if (group === 'cluster') clusterSettingsUI.load();", 'pool:window.MinimaxBrowser ? null : computePool'),
        'web/studio/cluster-settings.js': ('function poolData()',),
    },
    'image-output-reuse-and-background-preparation': {
        'desktop-workbench/src/image-studio/index.html': ('id="reuseImages"', 'id="modelPreparation"'),
        'desktop-workbench/src/image-studio/app.js': ("$('reuseImages').onclick", "modelPreparing===base", 'referencesLoading>0||Boolean(error)'),
        'web/image-studio/index.html': ('id="reuseImages"', 'id="modelPreparation"'),
        'web/image-studio/app.js': ("$('reuseImages').onclick", "modelPreparing===base", 'referencesLoading>0||Boolean(error)'),
    },
    'creative-tools-modelscope-recovery': {
        'app/creative_resources.py': ('def sam_path(', 'def install_web_recovery(', 'download_verified(', 'valid_tree('),
        'app/atlas_upstream/local_masks.py': ('from ..creative_resources import sam_path', 'return sam_path('),
        'app/atlas_workbench.py': ('install_web_recovery(app, ROOT_DIR, WEB_DIR)',),
        'app/ai_set.py': ('install_web_recovery(app,',),
        'scripts/creative-tools-resources.json': ('"feature": "creative-tools"', '"sam":', '"web":'),
        'scripts/installer/publish_modelscope_update.ps1': ('-Feature creative-tools',),
    },
    'assistant-model-variants-and-vram': {
        'app/local_assistant_variants.py': ('FAMILIES = {', 'VARIANTS = (', 'PROJECTORS = ('),
        'app/local_assistant_models.py': ('def _mirror_matches(', 'def _is_modelscope(', 'probe_modelscope'),
        'app/assistant_gpu_runtime.py': ('def model_vram(', 'memory.total'),
        'app/local_assistant.py': ("'vram_fit'", "'estimated_bytes'"),
        'desktop-workbench/src/local-assistant-downloads.js': ('function versionPicker(', "document.createElement('dialog')", 'menu.showModal(', 'menu.close(', '.lad-variant-menu[open]', 'window.confirm('),
        'web/studio/local-assistant-downloads.js': ('function versionPicker(', "document.createElement('dialog')", 'menu.showModal(', 'menu.close(', '.lad-variant-menu[open]', 'window.confirm('),
    },
    'minimax-image-official-prompt-templates': {
        'app/minimax_image_prompt.py': ('def messages(', 'def reference_ratios(', 'task_prompt.txt', '35603d4b63949afa12cb098227fffefedf081afa'),
        'app/workflow_resources/minimax-image-pe/prompt/manifest.json': ('prompt/t2i/task_prompt.txt', 'prompt/edit/task_prompt.txt'),
    },
    'original-image-clipboard': {
        'desktop-workbench/src/image-studio/index.html': ('id="copyImage"',),
        'desktop-workbench/src/image-studio/app.js': ('fetchOriginalImage(image.url)', 'navigator.clipboard.write([new ClipboardItem('),
        'web/image-studio/index.html': ('id="copyImage"',),
        'web/image-studio/app.js': ('fetchOriginalImage(image.url)', 'navigator.clipboard.write([new ClipboardItem('),
    },
    'local-image-edit-resize-and-focus': {
        'desktop-workbench/src/image-studio/local-edit.js': ('function resizeOperations(', 'this.commitResize(', 'this.regionAt(first)',
                                                            'moveBounds(before,', "event.key === 'Delete'"),
        'desktop-workbench/src/image-studio/index.html': ('id="localEditHandles"',),
        'web/image-studio/local-edit.js': ('function resizeOperations(', 'this.commitResize(', 'this.regionAt(first)',
                                                            'moveBounds(before,', "event.key === 'Delete'"),
        'web/image-studio/index.html': ('id="localEditHandles"',),
    },
    'assistant-managed-model-lifecycle': {
        'app/local_assistant.py': ("action == 'delete'", 'models.delete_copy('),
        'app/local_assistant_models.py': ('def delete_copy(', 'def cancel_bundle('),
        'desktop-workbench/src/local-assistant-downloads.js': ('取消下载', '删除模型'),
        'web/studio/local-assistant-downloads.js': ('取消下载', '删除模型'),
    },
    'rtx-local-assistant-gpu-only': {
        'app/assistant_gpu_runtime.py': ('def rtx_names(', '--list-devices', 'assistant-deps/', 'ggml-vulkan.dll'),
        'app/local_assistant_models.py': ('def _prepare_existing_models(', 'def ensure_runtime(', 'gpu_runtime.runtime_dir(ROOT)'),
        'app/local_assistant_runtime.py': ('def _confirmed_gpu_layers(', 'layers = [999] if require_gpu',
                                          '"--device", runtime["device"], "--fit", "off"'),
        'scripts/installer/publish_modelscope_update.ps1': ('assistant-gpu-runtime-verification.json',),
        'desktop-workbench/src/local-assistant-downloads.js': ('data.runtime.asset_id',),
        'web/studio/local-assistant-downloads.js': ('data.runtime.asset_id',),
    },
    'configurable-dlss-video-upscale': {
        'app/dlss_upscale.py': ('output_width, output_height', 'DLSS_DEFAULT_SCALE', 'session.feature_report()'),
        'app/upscale_settings.py': ('dlss_scale_percent', 'dlss_scale'),
        'app/dlss5_vendor/session.py': ('def submit(', 'def feature_report('),
        'app/dlss5_vendor/motion.py': ('DISOpticalFlow_create',),
        'app/dlss5_vendor/LICENSE': ('MIT License', 'Blueforcer'),
        'scripts/install_dlss5_runtime.py': ('install_runtime', '--archive'),
        'desktop-workbench/src/index.html': ('class="dlss-scale"', 'NVIDIA DLSS 5 Neural Rendering'),
        'web/index.html': ('class="dlss-scale"', 'NVIDIA DLSS 5 Neural Rendering'),
        'scripts/installer/workbench-upgrade.iss': ('dlss5_vendor', 'install_dlss5_runtime.py'),
    },
    'dlss5-first-use-runtime': {
        'app/dlss5_runtime.py': ('def install_runtime(', 'download_verified(', 'verify_hash=True', 'InterProcessLock('),
        'app/workflow_preparation.py': ("settings.get('engine') == 'dlss'", 'prepare_runtime('),
        'app/upscale_settings.py': ('dlss.get("can_prepare")',),
        'scripts/dlss5-runtime.json': ('nvngx_dlssnr.dll', 'renodx-dlss5.addon64', 'sha256'),
        'scripts/installer/workbench-upgrade.iss': ('runtime\\dlss5-v3.0', 'scripts\\dlss5-runtime.json'),
        'desktop-workbench/src/upscale-settings.js': ('首次超分自动补齐',),
        'web/studio/upscale-settings.js': ('首次超分自动补齐',),
    },
    'assistant-mode-exclusion': {
        'app/prompt_optimizer.py': ('local_enabled = True', 'if local_enabled:'),
        'desktop-workbench/src/assistant-providers.js': ('activeLocalAssistant', 'assistantModeProviders'),
        'desktop-workbench/src/demo-runtime.js': ("qs('.add-provider').disabled = local", 'assistantModeProviders(savedProviders())'),
        'desktop-workbench/src/local-assistant.js': ('data-la-toggle', 'data-la-test'),
        'web/studio/demo-runtime.js': ("qs('.add-provider').disabled = local", 'assistantModeProviders(savedProviders())'),
        'web/studio/local-assistant.js': ('data-la-toggle', 'data-la-test'),
    },
    'local-assistant-download-selection': {
        'app/local_assistant_models.py': ('download_requested', 'start_download(key, owner=asset_id)', 'owners.remove(asset_id)'),
        'desktop-workbench/src/local-assistant-downloads.js': ('row.download_requested', '由其他任务下载'),
        'web/studio/local-assistant-downloads.js': ('row.download_requested', '由其他任务下载'),
    },
    'local-assistant-model-downloads': {
        'app/local_assistant_runtime.py': ('def ',),
        'app/local_assistant_models.py': ('def ',),
        'desktop-workbench/src/local-assistant-downloads.js': ('export ',),
        'web/studio/local-assistant-downloads.js': ('export ',),
    },
    'offline-work-deletion': {
        'desktop-workbench/src/demo-runtime.js': ('delete_local_video_work', 'pendingWorkDeletes', 'requestWorkDelete'),
        'desktop-workbench/src-tauri/src/main.rs': ('delete_local_video_work', 'video_works::delete_local'),
        'desktop-workbench/src-tauri/src/video_works.rs': ('catalogue.with_extension("lock")', 'fs::rename(&temporary, &catalogue)'),
        'app/server.py': ('class DesktopCors', '@app.delete("/api/works/{work_id}")'),
        'app/image_studio.py': ('def _delete_image', 'BEGIN IMMEDIATE'),
    },
    'responsive-model-download-progress': {
        'app/workflow_center.py': ('def download_status(', 'def queue_downloads(', "min(downloaded, item['bytes'])"),
        'desktop-workbench/src/workflow-center.js': ('download_status', 'queue_downloads', '--wc-progress'),
        'desktop-workbench/src/workflow-center.css': ('@container (max-width: 980px)', '[data-setting-pane="model-downloads"] .wc-table-wrap tbody tr', '--wc-progress'),
        'web/studio/workflow-center.js': ('download_status', 'queue_downloads', '--wc-progress'),
    },
    'verified-model-reference-recovery': {
        'app/workflow_center.py': ('def apply_recovery_sources(', 'def relink(', '恢复文件 SHA-256 与原记录不符'),
        'desktop-workbench/src/workflow-center.js': ('定位原文件', "action:'relink'"),
        'web/studio/workflow-center.js': ('定位原文件', "action:'relink'"),
    },
    'clear-qwen-image-workflow-label': {
        'app/workflow_labels.py': ('Qwen 2.1 图片生成',),
        'desktop-workbench/src/image-studio/workflow-selector.js': ('Qwen 2.1 图片生成',),
        'web/image-studio/workflow-selector.js': ('Qwen 2.1 图片生成',),
    },
    'windows-arm64-x64-compatibility': {
        'app/arm_compat.py': ('def windows_arm_host(', 'def arm_compat_enabled(', 'def preserved_backend(', 'def prepare_optional_dependencies('),
        'app/python_runtime.py': ('sysconfig.get_platform()',),
        'app/comfy_client.py': ('install_compat_node(ROOT_DIR, COMFY_DIR)', "env['MINIMAX_ARM_COMPAT'] = '1'", "'--disable-dynamic-vram' if arm_compat_enabled() else '--lowvram'"),
        'app/config.py': ('def compatible_acceleration_mode(', "'turbo_8step' if mode == 'turbo_8step_sage' else 'standard'"),
        'comfy_extensions/minimax_arm_compat/__init__.py': ('SDPBackend.CUDNN_ATTENTION', '/minimax/arm-compat'),
        'scripts/configure_hardware.ps1': ('Get-H3HostArchitecture', 'Get-H3PEArchitecture', 'hardware-profile.json'),
        'scripts/installer/workbench-upgrade.iss': ('configure_hardware.ps1', 'CurStep = ssPostInstall'),
    },
    'video-comparison-export-after-preview': {
        'desktop-workbench/src/video-comparison.js': ("fetch(source.url,{cache:'no-store'})", "invoke('export_clone_comparison'", '/comparison'),
        'web/studio/video-comparison.js': ("fetch(source.url,{cache:'no-store'})", '/comparison'),
        'app/browser_workbench.py': ("@router.post('/api/workbench/video/{task_id}/comparison')", 'export_comparison(source, generated, destination'),
    },
    'video-upscale-automatic-comparison': {
        'desktop-workbench/src/demo-runtime.js': ('function taskUpscaledWork(', 'upscaledWork:taskUpscaledWork', 'downloadWork(selectedTaskWork(job))'),
        'desktop-workbench/src/video-comparison.js': ("const upscaleOnly = pair === 'generated-upscaled'", 'upscaleOnly ? {url:originalUrl} : sources[selected]'),
        'desktop-workbench/src/clone-center/comparison.js': ("selected = hasUpscale ? (hasSource ? 'source-upscaled' : 'generated-upscaled')", '原片 · 未超分'),
        'web/studio/demo-runtime.js': ('function taskUpscaledWork(', 'upscaledWork:taskUpscaledWork', 'downloadWork(selectedTaskWork(job))'),
        'web/studio/video-comparison.js': ("const upscaleOnly = pair === 'generated-upscaled'", 'upscaleOnly ? {url:originalUrl} : sources[selected]'),
        'web/studio/clone-center/comparison.js': ("selected = hasUpscale ? (hasSource ? 'source-upscaled' : 'generated-upscaled')", '原片 · 未超分'),
    },
    'video-comparison-pairs-and-zoom': {
        'desktop-workbench/src/video-comparison-dialog.js': ('videoComparePair', 'videoCompareZoom'),
        'desktop-workbench/src/clone-center/comparison.js': ('生成视频 / 超分视频', '[1, 2, 4, 6, 8]', 'zoom.snapshot()'),
        'web/studio/video-comparison-dialog.js': ('videoComparePair', 'videoCompareZoom'),
        'app/clone_compare_export.py': ('_axis_crop(', 'ComparisonView', 'DLSS 5', '原片 · 未超分'),
        'desktop-workbench/src-tauri/src/main.rs': ('comparison_view', 'command.arg("--view")'),
    },
    'video-automatic-upscale-after-generation': {
        'app/server.py': ('def _submit_upscale(', 'JobManager(queue_upscale='),
        'app/jobs.py': ("settings.get('auto_upscale') is True",),
        'app/upscale_settings.py': ('"auto_upscale": False',),
        'desktop-workbench/src/upscale-settings.js': ('settings.auto_upscale === true', 'auto_upscale:'),
        'web/studio/upscale-settings.js': ('settings.auto_upscale === true', 'auto_upscale:'),
    },
    'workflow-settings-wide-layout': {
        'desktop-workbench/src/workflow-center.js': ('wc-model-components', 'wc-sampling', "toolbarGroup('fields'"),
        'desktop-workbench/src/workflow-center.css': ('.wc-toolbar-fields', '.wc-model-components'),
        'web/studio/workflow-center.js': ('wc-model-components', 'wc-sampling', "toolbarGroup('fields'"),
        'web/studio/workflow-center.css': ('.wc-toolbar-fields', '.wc-model-components'),
    },
    'service-process-uptime': {
        'app/server.py': ('def service_uptime(', '"uptime_seconds": service_uptime()'),
        'app/cluster.py': ("view['uptime_seconds'] = service_uptime()",),
        'desktop-workbench/src/demo-runtime.js': ('function renderServiceUptime(', 'apiStatus?.uptime_seconds'),
        'web/studio/demo-runtime.js': ('function renderServiceUptime(', 'apiStatus?.uptime_seconds'),
    },
    'selected-image-workflow-auto-preparation': {
        'app/workflow_center.py': ("kind in {'图片', '视频'}", "w['style'] = 'krea-style'"),
        'app/image_model_api.py': ("'图片', mode=mode, prepare_missing=True",),
        'app/image_studio.py': ("external_settings.get('pending_workflow_resources')", 'prepare_workflow_resources(ROOT_DIR', 'resource_progress', "'auto_prepare': True", 'static_prefix = asset_prefix(WEB_DIR)', '{static_prefix}/image-studio/'),
        'desktop-workbench/src/image-studio/workflow-selector.js': ('new Option(workflowChoiceLabel(row)', 'option.disabled=!row.supported'),
        'web/image-studio/workflow-selector.js': ('new Option(workflowChoiceLabel(row)', 'option.disabled=!row.supported'),
        'desktop-workbench/src/workflow-choices.js': ('首次生成自动补齐',),
        'web/workflow-choices.js': ('首次生成自动补齐',),
    },
    'complete-workflow-resource-downloads': {
        'app/model_download_network.py': ('def valid_partial_response(',),
        'app/workflow_center.py': ('valid_partial_response(response.status_code', "items[id]['urls'] = list(dict.fromkeys", 'def _piece_sha256(', '资源分卷 SHA-256 校验失败'),
        'app/workflow_preparation.py': ('MB/s', "elif task.get('error')"),
        'scripts/verify_workflow_resources.py': ('def collect(', 'def verify_remote(', 'def verify_asset_range(', '可用预设引用了未公开资源'),
        'scripts/installer/build_workbench.ps1': ('scripts/verify_workflow_resources.py',),
        'scripts/installer/publish_modelscope_update.ps1': ('workflow-resources-verification.json',),
    },
    'compact-image-panel-layout': {
        'desktop-workbench/src/image-studio/styles.css': ('grid-template-columns: minmax(0, 1fr); grid-template-rows: 44px', '.composer-scroll, .composer-bottom { min-width:0; overflow-wrap:anywhere; }', '.field-grid label { margin: 0; min-width:0; }', 'grid-template-rows:44px minmax(0,1fr) auto;', '.preview-actions { width:100%; flex-wrap:wrap; }'),
        'web/image-studio/styles.css': ('grid-template-columns: minmax(0, 1fr); grid-template-rows: 44px', '.composer-scroll, .composer-bottom { min-width:0; overflow-wrap:anywhere; }', '.field-grid label { margin: 0; min-width:0; }', 'grid-template-rows:44px minmax(0,1fr) auto;', '.preview-actions { width:100%; flex-wrap:wrap; }'),
    },
    'minimax-reference-auto-resize-and-click-help': {
        'app/minimax_image_workflow.py': ('REFERENCE_MAX_SHORT_EDGE = 2048',),
        'app/qwen_workflow.py': ('max_short_edge: int | None = None', 'max_short_edge / min(image.size)', 'Image.Resampling.LANCZOS', 'max_short_edge=max_short_edge'),
        'app/image_studio.py': ('resolve_workflow(request, ROOT_DIR, len(values))', "max_short_edge = REFERENCE_MAX_SHORT_EDGE if family == 'minimax-image' else None", 'decode_reference(value, max_short_edge=max_short_edge)', 'base64.b64encode(raw).decode()'),
        'desktop-workbench/src/workflow-picker.js': ('选择工作流 · 点击 ? 看教程', 'info.onclick=()=>tutorial(option)', 'document.body.append(menu);'),
        'web/workflow-picker.js': ('选择工作流 · 点击 ? 看教程', 'info.onclick=()=>tutorial(option)', 'document.body.append(menu);'),
        'web/studio/workflow-picker.js': ('选择工作流 · 点击 ? 看教程', 'info.onclick=()=>tutorial(option)', 'document.body.append(menu);'),
    },
    'video-reference-memory-and-image-handoff': {
        'app/jobs.py': ('if req.reference_videos or (', 'sage_images = (', "configured_mode in {'sage_attention', 'turbo_8step_sage'}"),
        'app/h3_workflow.py': ('"class_type": "H3MemoryOptimization"', '"qkv_streaming_mode": "Forced"', '"residency": "0 blocks"'),
        'app/gpu_scheduler.py': ('def _release_standalone_image_models(', '"workflow-backend", "app.workflow_runtime"', '"moss-backend", "app.moss_runtime"', 'client.release_models_for_switch()'),
    },
    'source-video-io-selection': {
        'desktop-workbench/src/video-source-editor.js': ('选择参考视频范围', 'bindClipTimeline(', 'durationInput.disabled=false', '视频参考时长不足', 'end:Math.min(seconds,15)', 'export async function prepareVideoSourceDraft(', '&audio=true'),
        'web/studio/video-source-editor.js': ('选择参考视频范围', 'bindClipTimeline(', 'durationInput.disabled=false', '视频参考时长不足', 'end:Math.min(seconds,15)', 'export async function prepareVideoSourceDraft(', '&audio=true'),
        'desktop-workbench/src/demo-runtime.js': ('sourceClip:videoSourceEditor?.snapshot()', 'draft = await prepareVideoSourceDraft(draft,{invoke,context})'),
        'app/clone_center.py': ('include_audio=False', 'include_audio=audio'),
    },
    'selected-upscale-resource-auto-preparation': {
        'app/upscale_settings.py': ('RETIRED_ENGINES',),
        'app/workflow_preparation.py': ('def prepare_upscale_resources(', "'moody_fps': ('rife49',) if sys.platform == 'linux' else ('rife49', 'workflow-runtime')", 'prepare_workflow_resources(root, pending, emit, canceled)'),
        'app/upscale_task.py': ('prepare_upscale_resources(root, settings',),
        'app/clone_worker.py': ('prepare_upscale_resources(ROOT, settings',),
    },
    'single-standard-video-workflow-entry': {
        'desktop-workbench/src/workflow-center.js': ('option[value="h3-default"]', 'standard.hidden=true'),
        'web/studio/workflow-center.js': ('option[value="h3-default"]', 'standard.hidden=true'),
    },
    'maximized-preview-play-hitbox': {
        'desktop-workbench/src/page-layout.css': ('#minimax-plan .preview-video-controls input{min-width:0;min-height:0;',),
        'web/studio/page-layout.css': ('#minimax-plan .preview-video-controls input{min-width:0;min-height:0;',),
    },
    'editor-generation-and-fixed-playback-controls': {
        'desktop-workbench/src/demo-runtime.js': ('function syncVideoGenerationButton(', 'syncVideoGenerationButton(editor)', 'syncVideoGenerationButton();', 'bindPreviewVideoControls('),
        'web/studio/demo-runtime.js': ('function syncVideoGenerationButton(', 'syncVideoGenerationButton(editor)', 'syncVideoGenerationButton();', 'bindPreviewVideoControls('),
        'desktop-workbench/src/preview-video-controls.js': ('media.controls=false', 'preview-playback-progress', 'progress.oninput', 'controls.dataset.previewControls'),
        'web/studio/preview-video-controls.js': ('media.controls=false', 'preview-playback-progress', 'progress.oninput', 'controls.dataset.previewControls'),
        'desktop-workbench/src/interval-creation.js': ('export function intervalCreationDraft(',),
        'web/studio/interval-creation.js': ('export function intervalCreationDraft(',),
    },
    'minimax-image-on-demand': {
        'app/minimax_image_dependencies.py': ('complete_backend_files', 'cache_base', 'download_verified'),
        'app/minimax_image_runtime.py': ('class Preparation', 'prepare_models', 'threading.Thread'),
        'app/image_studio.py': ('/api/image-studio/minimax-image/prepare', 'self.minimax_preparation'),
        'desktop-workbench/src/image-studio/app.js': ('prepareSelectedModel', 'modelPreparation', 'modelPreparing'),
        'scripts/minimax-image-models.json': ('qwen3vl_32b_minimax_h3_int8_convrot.safetensors', 'minimax_h3_image_pruned_w4a8.safetensors'),
        'scripts/minimax-image-dependencies.json': ('complete_backend_files', 'complete_node_files'),
    },
    'external-image-workflow-api': {
        'app/image_model_api.py': ('def workflow_models(', 'def resolve_workflow(', 'def sampling_settings(', 'normalize_advanced('),
        'app/image_studio.py': ('resolve_workflow(request, ROOT_DIR, len(values))', 'workflow_models(ROOT_DIR)', 'sampling_settings(', 'generation_endpoint'),
        'app/browser_settings.py': ("command == 'set_default_steps'", 'type(value) is int and value >= 4'),
    },
    'desktop-multi-compute-load-balancing': {
        'desktop-workbench/src/compute-pool.js': ('class ComputePool', 'async select(requestId)', 'this.assignments[requestId]', 'await this.refresh()', 'normalizedNodes'),
        'desktop-workbench/src/demo-runtime.js': ('computePool.select(context.requestId)', 'draft.selectedNode', 'request_id:context.requestId'),
        'web/studio/compute-pool.js': ('class ComputePool', 'async select(requestId)'),
        'desktop-workbench/src-tauri/src/compute_nodes.rs': ('pub fn set_compute_nodes', 'pub fn normalize'),
        'desktop-workbench/src-tauri/src/main.rs': ('mod compute_nodes;', 'compute_nodes_configured', 'compute_nodes::set_compute_nodes'),
        'desktop-workbench/src-tauri/src/remote_archive.rs': ('fn media_response(', '301|302|303|307|308'),
        'desktop-workbench/src/remote-tasks.js': ('source_code:raw.source_code', 'if(raw.cluster)'),
    },
    'decentralized-cluster-directory': {
        'app/cluster.py': ('def federated_records(', 'def execute(', '执行槽已满', 'ClusterCors'),
        'app/cluster_management.py': ('class ClusterDirectory', 'def adopt_public_identity(', 'def merge(', 'def enroll('),
        'app/cluster_config.py': ('def coordinator_only(',),
        'desktop-workbench/src/cluster-settings.js': ('bindClusterSettings', 'clusterLabel', 'generated_count'),
        'web/studio/cluster-settings.js': ('bindClusterSettings', 'clusterLabel'),
    },
    'canvas-status-and-tray-lifecycle': {
        'desktop-workbench/src-tauri/src/canvas.rs': ('pub fn ',),
        'desktop-workbench/src-tauri/src/service_control.rs': ('pub struct StopRequests',),
        'desktop-workbench/src-tauri/src/main.rs': ('mod canvas;', 'STOP_REQUESTS', 'TRAY_STARTING', 'service_status_snapshot'),
        'app/service_process.py': ('WaitForSingleObject',),
        'app/comfy_client.py': ('"/prompt"',),
        'comfy_extensions/minimax_external_models/__init__.py': ('OSError',),
    },
    'service-clean-update-handoff': {
        'desktop-workbench/src-tauri/src/updater.rs': ('crate::stop_all_services(&service, "desktop.update")?',),
        'desktop-workbench/src-tauri/src/updater_session.rs': ('identifier.push_str(".updater")', '.data_directory(app.path().app_local_data_dir()?.join("update-webview"))'),
        'desktop-workbench/src-tauri/src/main.rs': ('let main_window = context.config().app.windows[0].clone()', 'context.config_mut().app.windows.clear()', 'WebviewWindowBuilder::from_config(app, &main_window)', '.manage(Mutex::new(PanelSettings::default()))'),
    },
    'image-cancel-and-delete': {
        'app/image_studio.py': ('def cancel(self, job_id):', 'def stop_prompt(', 'def delete_job(', 'self._executions', "@router.post('/api/image-studio/jobs/{job_id}/cancel')"),
        'app/process_lock.py': ('self.check()',),
        'app/gpu_scheduler.py': ('timeout=6 * 3600, check=',),
        'app/workflow_runtime.py': ('return super().cancel_prompt(prompt_id)',),
        'desktop-workbench/src/image-studio/app.js': ("$('deleteSelected').onclick", 'async function taskAction(', '/cancel`,', '确认取消这个图片生成任务', 'refreshRevision++'),
        'web/image-studio/app.js': ("$('deleteSelected').onclick", 'async function taskAction(', '/cancel`,', '确认取消这个图片生成任务', 'refreshRevision++'),
        'desktop-workbench/src/image-studio/index.html': ('id="deleteSelected"', 'id="cancelGeneration"'),
        'web/image-studio/index.html': ('id="deleteSelected"', 'id="cancelGeneration"'),
    },
    'image-editable-steps': {
        'app/image_studio.py': ('workflow and request.steps is None', "workflow['steps'] = external_settings['workflow_steps'] = steps"),
        'desktop-workbench/src/image-studio/app.js': ('imageWorkflowPicker.apply(reset)',),
        'desktop-workbench/src/image-studio/workflow-selector.js': ("steps.disabled=base.model==='minimax-image'", 'lastKey', 'steps.value=w?.steps??base.steps'),
        'web/image-studio/app.js': ('imageWorkflowPicker.apply(reset)',),
        'web/image-studio/workflow-selector.js': ("steps.disabled=base.model==='minimax-image'", 'lastKey', 'steps.value=w?.steps??base.steps'),
    },
    'video-editable-steps': {
        'app/jobs.py': ("workflow['steps'] if data.get('steps') is None else data['steps']", "workflow['steps'] = workflow['settings']['workflow_steps'] = req.steps"),
        'desktop-workbench/src/demo-runtime.js': ('function renderVideoSteps()', "root.addEventListener('video-workflow-selected'"),
        'web/studio/demo-runtime.js': ('function renderVideoSteps()', "root.addEventListener('video-workflow-selected'"),
    },
    'workflow-stage-controls': {
        'app/workflow_center.py': ('workflow_overrides', "action == 'update'"),
        'app/workflow_recipes.py': ('def normalize_advanced(',),
        'app/image_studio.py': ('sampling_settings(',),
        'app/image_model_api.py': ('normalize_advanced(',),
        'app/jobs.py': ('normalize_advanced(',),
        'desktop-workbench/src/workflow-center.js': ('保存修改', '分块放大'),
    },
    'author-workflow-resources': {
        'app/workflow_prompt_resources.py': ('def for_request(', 'sha256'),
        'app/workflow_wildcards.py': ('def expand(',),
        'app/moss_workflow.py': ('def ',),
        'app/moss_dependencies.py': ('def load(',),
        'app/favorite_director.py': ('def adapt(',),
        'app/seedvr_video.py': ('def ',),
        'app/moody_video.py': ('def ',),
        'scripts/installer/publish_modelscope_update.ps1': ('-Feature moss', '-Feature workflow'),
    },
    'persistent-batch-versions': {
        'app/batch_versions.py': ('class VersionedBatchTasks(',),
        'desktop-workbench/src/batch-draft-store.js': ('indexedDB.open',),
        'app/batch_tasks.py': ('from .batch_versions import VersionedBatchTasks',),
    },
    'native-original-image-save': {
        'desktop-workbench/src/image-download.js': ("invoke('download_node_work'",),
        'desktop-workbench/src-tauri/src/main.rs': ('fn download_node_work_blocking(', 'image_works'),
    },
    'versioned-browser-modules': {
        'app/browser_assets.py': ('def asset_prefix(', '/assets/releases/'),
        'app/server.py': ('browser_assets',),
        'web/desktop-bridge.js': ('import.meta.url',),
    },
    'service-runtime-separation': {
        'desktop-workbench/src-tauri/src/main.rs': ('fn service_runtime_available(', 'fn install_service_runtime('),
        'desktop-workbench/src/demo-runtime.js': ('service_runtime_available',),
        'web/desktop-bridge.js': ('service_runtime_available',),
    },
    'assistant-failure-feedback': {
        'app/prompt_optimizer.py': ('failed_attempts',),
        'app/submission_prompt.py': ('def prepare_submission_prompt(',),
        'desktop-workbench/src/demo-runtime.js': ("['passthrough','disabled'].includes", 'assistant_prepared:compiled.optimized'),
    },
    'gpu-upscale-residency': {
        'app/vosr_worker.py': ('def select_runtime_profile(', 'keep_models_loaded', 'tile_batch_size'),
        'third_party/vosr2/tiled_vae.py': ('batch_size',),
    },
    'hardware-auto-acceleration-and-vsa-retirement': {
        'app/h3_auto_acceleration.py': ('POLICY_VERSION = 2', '7.5 <= vram_gb <= 12.5',
            'cleanup_retired_vsa', 'user-selected-vsa', 'prepare_workflow_resources'),
        'app/workflow_preparation.py': ('center.start(id)', 'check_canceled', 'center.check_component'),
        'app/jobs.py': ('automatic_default(', 'prepare_missing=True', 'prepare_workflow_resources('),
        'app/server.py': ('startup_maintenance',),
        'app/h3_dependencies.py': ('include_vsa',),
        'app/h3_vsa.py': ('def prepare_dependencies(',),
        'desktop-workbench/src/workflow-center.js': ('setPolicy:', '多参考视频 · 四步快速预览', 'new Option(workflowChoiceLabel(w)', 'video-generation-mode-changed'),
        'web/studio/workflow-center.js': ('setPolicy:', '多参考视频 · 四步快速预览', 'new Option(workflowChoiceLabel(w)', 'video-generation-mode-changed'),
        'desktop-workbench/src/workflow-choices.js': ('首次生成自动补齐',),
        'web/studio/workflow-choices.js': ('首次生成自动补齐',),
        'scripts/workflow-model-catalog.json': ('h3-ref-turbo4-flow', 'https://modelscope.cn/models/lightx2v/Minimax-h3-Turbo/resolve/'),
    },
}
FEATURES.update({
    'lan-discovery-server-and-idle-compute': {
        'app/lan.py': ('def install_lan(', "@router.post('/local/connect')"),
        'app/lan_tasks.py': ('class LanTaskBroker',),
        'app/lan_config.py': ('class LanDiscovery', '239.255.77.63'),
        'web/studio/lan-settings.js': ('#server-toggle', '#compute-toggle'),
    },
    'lan-server-managed-balanced-assistants': {
        'app/lan_assistant.py': ('class AssistantBalancer', 'def optimize(', 'def optimize_image('),
        'desktop-workbench/src/lan-client.js': ('server-managed', 'lanAssistantCommand'),
        'web/studio/lan-client.js': ('server-managed', 'lanAssistantCommand'),
    },
    'verified-result-receipt-and-remote-cleanup': {
        'app/lan_transfer.py': ("@router.post('/confirm')", "ack['sha256']"),
        'desktop-workbench/src-tauri/src/remote_archive.rs': ('remoteCleanupPending', '/api/lan/transfer/confirm'),
    },
    'lan-shared-storage-reference-dedup-and-cache': {
        'app/lan_storage.py': ('class LanStorage', 'def clear_cache(', 'def upload('),
        'desktop-workbench/src/demo-runtime.js': ('attachCreationReference', 'lanMyWorks'),
        'web/studio/demo-runtime.js': ('attachCreationReference', 'lanMyWorks'),
    },
    'python-free-native-lan-client': {
        'desktop-workbench/src-tauri/src/lan_client.rs': ('struct NativeClient', 'MINIMAX_LAN_DISCOVERY_PORT', 'lan_client_endpoint'),
        'desktop-workbench/src/lan-native.js': ('createNativeLanBridge', 'native_client'),
        'web/studio/lan-native.js': ('createNativeLanBridge', 'native_client'),
    },
    'works-ctrl-select-and-batch-delete': {
        'desktop-workbench/src/works-batch.js': ('works-delete-selected', 'ctrlKey'),
        'web/studio/works-batch.js': ('works-delete-selected', 'ctrlKey'),
    },
    'assistant-aware-generation-queue-scheduling': {
        'app/lan_assistant.py': ('class AssistantBusy', 'def _reserved_for_queue(', "'retry_after'"),
        'app/lan.py': ("'assistant_local': uses_local_model(self.root)", 'def generation_busy(self):'),
        **{f'{prefix}/submission-queue.js': ('schedulePrefetch()', 'await this.gate(item.data')
           for prefix in ('desktop-workbench/src', 'web/studio')},
        **{f'{prefix}/compute-pool.js': ('async acquireIdle(', 'settle(requestId)')
           for prefix in ('desktop-workbench/src', 'web/studio')},
        **{f'{prefix}/lan-client.js': ('Number(data.retry_after) > 0',)
           for prefix in ('desktop-workbench/src', 'web/studio')},
        **{f'{prefix}/demo-runtime.js': ('function assistantRoute(', 'async function waitLocalGenerationIdle(',
                                         'submissionQueue.prefetch =', '/api/workbench/command/optimize_server_prompt')
           for prefix in ('desktop-workbench/src', 'web/studio')},
    },
    'lan-shared-work-retention-after-download': {
        'app/lan_transfer.py': ("runtime.config.data['server_enabled']", "'retained': True"),
        'desktop-workbench/src-tauri/src/remote_archive.rs': ('confirmed["retained"]', 'Ok(deleted)'),
    },
    'lite-server-media-and-scene-adapter': {
        'app/browser_workbench.py': ("'liteClientVersion':1",),
        'app/lan.py': ('install_client_routes(router, runtime)',),
        'app/lite_client_api.py': ('def render_scene(', '/client/transcode', '/client/shots', '/client/scene-render'),
        'scripts/lite_scene_worker.py': ('window.LiteSceneRenderer',),
        'scripts/setup_lite_render.py': ('runtime/lite-render', 'requirements-lite-server.txt'),
        'scripts/installer/workbench-upgrade.iss': ('lite_scene_worker.py', 'setup_lite_render.py', 'requirements-lite-server.txt'),
        'web/lite/ai-set/lite-workbench.js': ('LiteSceneRenderer',),
    },
    'film-toolbox-ai-set-secondary-entry': {
        'desktop-workbench/src/index.html': ('film-toolbox-trigger', 'data-tool-target="ai-set"'),
        'web/index.html': ('film-toolbox-trigger', 'data-tool-target="ai-set"'),
    },
    'lan-video-state-and-archive-recovery': {
        'app/jobs.py': ('def _mark_canceled(', 'cancel_prompt(prompt_id)'),
        'app/lan.py': ("path == '/api/job-history/failed'", 'runtime.storage.work_file(work)'),
        'app/lan_storage.py': ('def local_video_source(', 'def save_checked_copy('),
        'app/lan_tasks.py': ('def clear_abnormal_videos(', "'acceleration_mode'"),
        **{f'{prefix}/remote-tasks.js': ('acceleration_mode:raw.acceleration_mode',)
           for prefix in ('desktop-workbench/src', 'web/studio')},
    },
    'lan-video-upscale-and-linked-deletion': {
        'app/lan.py': ('def upscale_source(', 'include_upscale: bool = False', 'resume_upscale=False'),
        'app/lan_tasks.py': ('def worker_status(self, identifier, *, resume_upscale=True)',),
        **{f'{prefix}/demo-runtime.js': ('function lanVideoWorkId(', 'request_id:record.requestId', 'include_upscale=true')
           for prefix in ('desktop-workbench/src', 'web/studio')},
    },
    'lan-cluster-priority-and-cluster-only': {
        'app/lan_config.py': ("'cluster_only': False", 'def cluster_only(self):'),
        'app/lan.py': ('return nodes if self.config.cluster_only else [*nodes, own]', "'generation_api': True"),
        'app/lan_tasks.py': ('def allocate(self, rows):', 'def generation_api_task(self, row):', 'runtime.config.cluster_only'),
        **{f'{prefix}/lan-settings.js': ("$('#cluster-only-toggle')", 'cluster_only:!state.cluster_only')
           for prefix in ('desktop-workbench/src', 'web/studio')},
    },
    'versioned-startup-dependency-validation': {
        'app/h3_dependencies.py': ('h3-startup-check.json', 'h3-startup-check.lock'),
        **{f'{prefix}/demo-runtime.js': ('const sharedVideo = lanVideoWorkId(work)',)
           for prefix in ('desktop-workbench/src', 'web/studio')},
    },
})
# 累计能力保留原检查；整体移植时可用同等能力的原版实现验收。
FEATURE_ALTERNATIVES = {
    'local-image-edit-resize-and-focus': {
        **{f'{prefix}/image-studio/local-edit.js': ('export class LocalImageEditor', 'atlas/index.html', 'minimax-atlas-visible')
           for prefix in ('desktop-workbench/src', 'web')},
        **{f'{prefix}/image-studio/index.html': ('id="localEditFrame"',)
           for prefix in ('desktop-workbench/src', 'web')},
        **{f'{prefix}/image-studio/atlas/minimax-bootstrap.js': ('openDocuments(documents)', "getAll('source')", '/save-work', 'atlas-local-updated')
           for prefix in ('desktop-workbench/src', 'web')},
        **{f'{prefix}/image-studio/atlas/index.html': ('function dragHotspot(', 'function moveHotspot(', 'resize-handle', 'data-corner="se"')
           for prefix in ('desktop-workbench/src', 'web')},
        **{f'{prefix}/image-studio/atlas/workspace.js': ('focusSlotFromCard=function', 'fitSlotFromCard(', 'animateView(')
           for prefix in ('desktop-workbench/src', 'web')},
        **{f'{prefix}/image-studio/atlas/ai.js': ("event.key!=='Delete'", 'deleteSlot(', 'atlas-history-restored')
           for prefix in ('desktop-workbench/src', 'web')},
        'app/atlas_workbench.py': ('class AtlasWorkbench:', 'CONTEXT = ContextVar(', 'install_routes('),
        'app/image_studio.py': ('install_atlas_routes(app, studio, browser_session)', 'atlas_internal'),
        'app/atlas_upstream/local_edits.py': ('def generation_worker(', 'def commit_active('),
        'app/atlas_upstream/layer_edits.py': ('def update_layers(', 'def upload_mask('),
        'app/atlas_upstream/local_masks.py': ('def source_mask(',),
        'scripts/installer/workbench-upgrade.iss': (r'\app\atlas_upstream\*', r'DestDir: "{app}\app\atlas_upstream"'),
    },
}
FEATURE_FILES = tuple(sorted({name for files in [*FEATURES.values(), *FEATURE_ALTERNATIVES.values()] for name in files}))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_features(root: Path) -> dict:
    published = root / 'scripts/workbench-release-state.json'
    if published.is_file():
        required = json.loads(published.read_text(encoding='utf-8-sig')).get('feature_groups', [])
        missing = set(required) - FEATURES.keys()
        if missing:
            raise ValueError('累计检查不得删除已发布能力：' + '、'.join(sorted(missing)))
    result = {}
    for feature, files in FEATURES.items():
        evidence = {}
        failure = None
        for name, required in files.items():
            path = root / name
            if not path.is_file():
                failure = f'累计功能缺失：{feature} / {name}'
                break
            text = path.read_text(encoding='utf-8-sig')
            if any(token not in text for token in required):
                failure = f'累计功能回退：{feature} / {name}'
                break
            evidence[name] = digest(path)
        if failure:
            alternative = FEATURE_ALTERNATIVES.get(feature)
            if not alternative:
                raise ValueError(failure)
            evidence = {}
            for name, required in alternative.items():
                path = root / name
                if not path.is_file() or any(token not in path.read_text(encoding='utf-8-sig') for token in required):
                    raise ValueError(f'累计功能回退：{feature} / {name}')
                evidence[name] = digest(path)
        result[feature] = evidence
    for name in ('desktop-workbench/src/workflow-center.js', 'web/studio/workflow-center.js'):
        selector = (root/name).read_text(encoding='utf-8').split('export function bindVideoWorkflowSelector', 1)[1]
        if re.search(r'steps\.disabled\s*=', selector):
            raise ValueError(f'累计功能回退：视频步数须由统一运行时控制 / {name}')
    for name in ('desktop-workbench/src/workflow-picker.js', 'web/workflow-picker.js', 'web/studio/workflow-picker.js'):
        text = (root/name).read_text(encoding='utf-8')
        if any(token in text for token in ('workflow-picker-tooltip', 'showTip(', 'trigger.title=')):
            raise ValueError(f'累计功能回退：工作流介绍须通过问号查看 / {name}')
    for name, (picker, editor) in FEATURES['restored-video-editor-navigation'].items():
        text = (root/name).read_text(encoding='utf-8')
        if text.index(picker) > text.index(editor):
            raise ValueError(f'累计功能回退：恢复编辑器前须先绑定生成 API 选择器 / {name}')
    return result


def payload_snapshot(root: Path) -> dict[str, str]:
    """按 Inno 实际 Source/递归/排除规则记录应用载荷，EXE 由原凭据单独校验。"""
    files = {}
    for script in ('workbench-upgrade.iss', 'h3-bootstrap-files.iss'):
        text = (root/'scripts/installer'/script).read_text(encoding='utf-8')
        for line in text.splitlines():
            match = re.match(r'Source:\s*"\{#ProjectRoot\}\\([^"\n]+)";(.*)', line)
            if not match:
                continue
            pattern, options = match.groups()
            pattern = pattern.replace('\\', '/')
            exclusion = re.search(r'Excludes:\s*"([^"]+)"', options)
            excludes = exclusion[1].replace('\\', '/').split(',') if exclusion else []
            parent, mask = pattern.rsplit('/', 1) if '/' in pattern else ('', pattern)
            directory = root/parent
            candidates = directory.rglob('*') if 'recursesubdirs' in options else directory.glob(mask)
            for path in candidates:
                if not path.is_file() or not fnmatch.fnmatch(path.name, mask):
                    continue
                relative = path.relative_to(directory).as_posix()
                if any(fnmatch.fnmatch(relative, rule) or fnmatch.fnmatch(path.name, rule)
                       or rule == '__pycache__/*' and '__pycache__' in path.parts for rule in excludes):
                    continue
                name = path.relative_to(root).as_posix()
                if path.name.startswith('.env') or path.suffix.lower() in {'.zip', '.whl', '.safetensors', '.bin'}:
                    raise ValueError(f'应用载荷含不应分发的文件：{name}')
                files[name] = digest(path)
    return dict(sorted(files.items()))
