from __future__ import annotations

import unittest
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "desktop-workbench" / "src" / "index.html"
RUNTIME = ROOT / "desktop-workbench" / "src" / "demo-runtime.js"
WORKBENCH_TAURI = ROOT / "desktop-workbench" / "src-tauri" / "src" / "main.rs"
ASSISTANT_TAURI = ROOT / "desktop-workbench" / "src-tauri" / "src" / "assistant.rs"
CONTROL_PANEL_TAURI = ROOT / "control-panel" / "src-tauri" / "src" / "main.rs"
START_WEB = ROOT / "scripts" / "start_web.ps1"
WEB_INDEX = ROOT / "web" / "index.html"
WORKBENCH_INSTALLER = ROOT / "scripts" / "installer" / "workbench-upgrade.iss"
FULL_INSTALLER = ROOT / "scripts" / "installer" / "minimax-h3.iss"


class DesktopWorkbenchStaticTests(unittest.TestCase):
    def test_installers_do_not_warn_when_target_directory_exists(self) -> None:
        for path in (WORKBENCH_INSTALLER, FULL_INSTALLER):
            with self.subTest(installer=path):
                self.assertIn("DirExistsWarning=no", path.read_text(encoding="utf-8"))

    def test_workbench_installer_uses_a_fixed_start_menu_group(self) -> None:
        installer = WORKBENCH_INSTALLER.read_text(encoding="utf-8")
        self.assertIn("DefaultGroupName=MiniMax H3 Workbench", installer)
        self.assertIn("DisableProgramGroupPage=yes", installer)

    def test_windows_allows_frontend_asset_drag_and_drop(self) -> None:
        config = json.loads((ROOT / "desktop-workbench/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
        for window in config["app"]["windows"]:
            self.assertIs(window.get("dragDropEnabled"), False)

    def test_slow_desktop_commands_run_outside_window_thread(self) -> None:
        for path in (WORKBENCH_TAURI, CONTROL_PANEL_TAURI):
            source = path.read_text(encoding="utf-8")
            for name in ("system_resources", "api_status", "free_backend_cache", "reference_image_cache_status", "clear_reference_image_cache", "copyable_addresses"):
                with self.subTest(app=path, command=name):
                    self.assertIn(f"async fn {name}()", source)
                    self.assertIn(f"spawn_blocking({name}_blocking)", source)

    def test_demo_business_examples_are_not_shipped(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        banned = (
            "城市夜景运镜测试",
            "人物转身首尾帧",
            "产品环绕展示",
            "sk-demo-configured",
            "13.2 / 16 GB",
            "28.4 / 64 GB",
            "预计剩余 07:42",
            "生成中 · 63%",
        )

        for value in banned:
            with self.subTest(value=value):
                self.assertNotIn(value, html)
        self.assertNotIn("<script>", html)

    def test_runtime_uses_real_backend_contracts(self) -> None:
        runtime = RUNTIME.read_text(encoding="utf-8")

        for endpoint in (
            "/api/config",
            "/api/status",
            "/api/generate-upload",
            "/api/job-history",
            "/api/works",
        ):
            with self.subTest(endpoint=endpoint):
                self.assertIn(endpoint, runtime)
        self.assertIn('method: "DELETE"', runtime)
        self.assertIn("await invoke('service_status')", runtime)
        self.assertIn("async function generationServiceAvailable()", runtime)

    def test_works_can_be_browsed_from_the_local_output_directory(self) -> None:
        runtime = RUNTIME.read_text(encoding="utf-8")
        rust = WORKBENCH_TAURI.read_text(encoding="utf-8")

        self.assertIn('invoke("list_local_works"', runtime)
        self.assertIn('function localWorkUrl(work)', runtime)
        self.assertIn('async fn list_local_works(', rust)
        self.assertIn('fn local_work_items(', rust)

    def test_windows_work_path_selects_the_file_from_its_parent_folder(self) -> None:
        rust = WORKBENCH_TAURI.read_text(encoding="utf-8")

        self.assertIn("SHParseDisplayName", rust)
        self.assertIn("ILRemoveLastID", rust)
        self.assertIn("ILFindLastID", rust)
        self.assertIn("SHOpenFolderAndSelectItems(parent, 1, children.as_ptr(), 0)", rust)

    def test_prompt_assistant_sends_ordered_images_and_supports_creative_mode(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        runtime = RUNTIME.read_text(encoding="utf-8")
        assistant = ASSISTANT_TAURI.read_text(encoding="utf-8")

        self.assertNotIn('class="secondary optimize-prompt"', html)
        self.assertNotIn('class="h3-prompt-preview"', html)
        self.assertIn('class="compiled-prompt" hidden style="display:none"', html)
        self.assertIn("async function assistantImages(mode, source = assetPicker)", runtime)
        self.assertIn("async function assistantVideoFrames(mode, source = assetPicker)", runtime)
        self.assertIn("4096 / Math.max(bitmap.width, bitmap.height)", runtime)
        self.assertIn("dataUrl:canvas.toDataURL('image/jpeg', 0.86)", runtime)
        self.assertIn("normalizeUserReferences(raw, manifest)", runtime)
        self.assertIn("videoFrames:video.frames", runtime)
        self.assertIn("compileVideoSnapshot(draft)", runtime)
        self.assertNotIn("invoke('optimize_local_qwen_prompt'", runtime)
        self.assertIn("if (!providers.length) return original", runtime)
        self.assertNotIn("start_local_qwen", assistant)
        self.assertIn("assistant::optimize_local_qwen_prompt", (ROOT / "desktop-workbench/src-tauri/src/main.rs").read_text(encoding="utf-8"))
        self.assertIn("invoke('save_assistant_providers'", runtime)
        self.assertIn("assistant::save_assistant_providers", (ROOT / "desktop-workbench/src-tauri/src/main.rs").read_text(encoding="utf-8"))
        self.assertIn('class="toggle assistant-master-toggle"', html)
        self.assertIn("invoke('get_assistant_settings'", runtime)
        self.assertIn("invoke('set_assistant_enabled'", runtime)
        self.assertIn("if (draft.assistantEnabled === false)", runtime)
        self.assertIn("assistant::get_assistant_settings", (ROOT / "desktop-workbench/src-tauri/src/main.rs").read_text(encoding="utf-8"))
        self.assertIn("bypass_optimization(&request.prompt)", assistant)
        self.assertIn('object.contains_key("apiKey")', assistant)
        self.assertIn("validateH3Prompt(prompt", runtime)
        self.assertIn('"type":"image_url"', assistant)
        self.assertIn('"type":"input_image"', assistant)
        self.assertIn("用户提示词是最高优先级", assistant)
        self.assertIn("缺少{}引用", assistant)
        self.assertIn("H3_PROMPT_MAX_CHARS: usize = 7000", assistant)
        self.assertIn("自动导演与动作编排规则", assistant)
        self.assertIn("自动解析/润色结果未通过导演质检", assistant)

    def test_layout_tracks_window_and_contains_work_media(self) -> None:
        html = INDEX.read_text(encoding="utf-8")

        self.assertIn("height:100dvh", html)
        self.assertIn('#minimax-plan .page[data-page="workbench"].active', html)
        self.assertNotIn("height: 590px;", html)
        self.assertIn("#minimax-plan .work-image video", html)
        self.assertIn("object-fit: contain;", html)

    def test_high_resolution_layout_has_readable_density(self) -> None:
        html = INDEX.read_text(encoding="utf-8")

        self.assertIn("@media (min-width: 1600px) and (min-height: 900px)", html)
        self.assertIn("grid-template-columns: 360px minmax(720px, 1fr) 370px;", html)
        self.assertIn("max-width: 1100px;", html)
        self.assertIn("font-size: 30px;", html)

    def test_work_viewer_binds_real_media_controls(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        runtime = RUNTIME.read_text(encoding="utf-8")

        self.assertIn('data-inspector-action="download"', html)
        self.assertIn('media.addEventListener("dblclick"', runtime)
        self.assertIn('event.code === "Space"', runtime)
        self.assertIn('event.key === "Escape"', runtime)
        self.assertIn("media.currentTime =", runtime)
        self.assertIn("media.videoWidth", runtime)
        self.assertIn("media.naturalWidth", runtime)
        self.assertIn("fitPlayerToMedia();", runtime)
        self.assertIn("bindWorkViewer();", runtime)
        self.assertIn('class="player-tool player-download"', html)
        self.assertIn('class="workbench-generate-footer"', html)
        self.assertIn('white-space: nowrap;', html)
        self.assertIn('bindMediaViewport(qs(".fullscreen-stage"))', runtime)
        self.assertIn('bindMediaViewport(qs(".preview"))', runtime)
        self.assertIn('event.button !== 1', runtime)
        self.assertIn('event.deltaY < 0', runtime)
        self.assertIn('activePlaybackVideo()', runtime)

    def test_download_uses_native_save_policy(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        runtime = RUNTIME.read_text(encoding="utf-8")
        rust = WORKBENCH_TAURI.read_text(encoding="utf-8")

        self.assertIn('class="storage-download-mode"', html)
        self.assertIn('storage-pick-download-directory', html)
        self.assertIn('invoke("download_work"', runtime)
        self.assertNotIn("URL.createObjectURL(await response.blob())", runtime)
        self.assertIn("fn set_download_mode(", rust)
        self.assertIn("fn pick_download_directory(", rust)
        self.assertIn("async fn download_work(", rust)
        self.assertIn("available_download_path", rust)

    def test_windows_launchers_expose_the_api_to_other_hosts(self) -> None:
        for path in (WORKBENCH_TAURI, CONTROL_PANEL_TAURI):
            with self.subTest(path=path):
                source = path.read_text(encoding="utf-8")
                self.assertIn('.env("MINIMAX_WEB_HOST", "0.0.0.0")', source)
        self.assertIn('$env:MINIMAX_WEB_HOST = "0.0.0.0"', START_WEB.read_text(encoding="utf-8"))

    def test_short_drama_is_fully_decoupled_from_the_workbench(self) -> None:
        sources = (
            INDEX,
            RUNTIME,
            WORKBENCH_TAURI,
            ASSISTANT_TAURI,
            WEB_INDEX,
            ROOT / "scripts" / "installer" / "build_workbench.ps1",
            WORKBENCH_INSTALLER,
        )
        for path in sources:
            with self.subTest(path=path):
                source = path.read_text(encoding="utf-8").lower()
                for marker in ("localminidrama", "local-mini-drama", "short-drama", "短剧助手"):
                    self.assertNotIn(marker, source)
        self.assertFalse((ROOT / "desktop-workbench" / "src" / "drama-runtime.js").exists())
        self.assertFalse((ROOT / "desktop-workbench" / "src" / "drama.css").exists())

    def test_new_installations_default_to_sage_attention(self) -> None:
        stage = (ROOT / "scripts" / "installer" / "stage_runtime.py").read_text(encoding="utf-8")
        self.assertIn('"acceleration_mode": "sage_attention"', stage)
        self.assertIn('"sage_attention_enabled": True', stage)

    def test_requested_desktop_controls_are_wired(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        runtime = RUNTIME.read_text(encoding="utf-8")

        self.assertIn('class="primary start-service"', html)
        self.assertIn('class="secondary stop-service"', html)
        self.assertIn('class="secondary restart-service"', html)
        self.assertNotIn("reset-params", html)
        self.assertIn("#minimax-plan .inspector", html)
        self.assertIn("position: sticky;", html)
        self.assertIn("scrollbar-width: none;", html)
        self.assertIn('runServiceCommand("start_service"', runtime)
        self.assertIn('runServiceCommand("stop_service"', runtime)
        self.assertIn('className = "task-thumbnail"', runtime)
        self.assertIn("job.output", runtime)
        self.assertIn("job.output_available !== false", runtime)
        self.assertIn("视频文件已不存在", runtime)

    def test_overview_uses_thumbnails_and_themed_quick_action_icons(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        runtime = RUNTIME.read_text(encoding="utf-8")

        self.assertIn("#minimax-plan .activity-thumb", html)
        self.assertIn('class="quick-icon"', html)
        self.assertIn("color: var(--mm-quick-icon);", html)
        self.assertIn("thumbnail.append(createThumbnail(job))", runtime)
        self.assertIn('missingOutput ? "文件缺失"', runtime)

    def test_task_polling_preserves_unchanged_dom_and_center_playback(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        runtime = RUNTIME.read_text(encoding="utf-8")

        self.assertIn('class="preview-media"', html)
        self.assertIn("function playTaskInPreview(job)", runtime)
        self.assertIn("function fitCenterPreview()", runtime)
        self.assertIn("media.videoWidth / media.videoHeight", runtime)
        self.assertIn('media.addEventListener("loadedmetadata", fitCenterPreview)', runtime)
        self.assertIn('card.addEventListener("click"', runtime)
        self.assertIn("signature === runtime.taskSignature", runtime)
        self.assertIn("if (runtime.tasksLoading) return", runtime)

    def test_workbench_uses_center_parameters_and_task_menus(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        runtime = RUNTIME.read_text(encoding="utf-8")

        self.assertIn('class="canvas-controls"', html)
        self.assertNotIn('class="secondary preview-download"', html)
        self.assertNotIn('class="canvas-parameter seed-parameter"', html)
        self.assertIn('class="seed-input" type="hidden"', html)
        self.assertNotIn('class="mode-output"', html)
        self.assertNotIn("当前引擎配置", html)
        self.assertNotIn("data-right-tab", html)
        self.assertIn('class="task-menu-layer"', html)
        self.assertIn('action.className = "task-menu-trigger"', runtime)
        for label in ("重新编辑", "复制提示词", "下载视频", "删除视频", "取消任务"):
            with self.subTest(label=label):
                self.assertIn(label, runtime)
        self.assertIn('assetPicker.setMode(button.dataset.quickMode)', runtime)
        self.assertIn('data-quick-mode="keyframes"', html)
        self.assertIn('mode:draft.mode', runtime)
        self.assertIn('body.append(key, value)', runtime)

    def test_titlebar_exposes_update_check_and_available_glow(self) -> None:
        html = INDEX.read_text(encoding="utf-8")
        updater = (ROOT / "desktop-workbench/src/updater-ui.js").read_text(encoding="utf-8")

        self.assertIn('class="title-update-check"', html)
        self.assertIn("#minimax-plan .title-update-check.has-update", html)
        self.assertIn("@keyframes mm-update-glow", html)
        self.assertIn('pick(".title-update-check")', updater)
        self.assertIn('classList.toggle("has-update", available)', updater)
        self.assertIn("showUpdateModal(latestInfo)", updater)
        self.assertIn("if (reveal && info.available && info.downloaded)", updater)
        self.assertIn('if (settings.policy === "automatic") run(true, true)', updater)

    def test_resolution_fallback_matches_all_h3_presets(self) -> None:
        from app.h3_workflow import RESOLUTION_PRESETS

        html = INDEX.read_text(encoding="utf-8")
        runtime = RUNTIME.read_text(encoding="utf-8")
        select = re.search(r'<select class="resolution-select"[^>]*>(.*?)</select>', html, re.DOTALL)
        self.assertIsNotNone(select)
        values = re.findall(r'<option value="([^"]+)"', select.group(1))

        self.assertEqual(values, list(RESOLUTION_PRESETS))
        self.assertEqual(len(values), 82)
        self.assertIn("resolutionOptionLabel(name)", runtime)


if __name__ == "__main__":
    unittest.main()
