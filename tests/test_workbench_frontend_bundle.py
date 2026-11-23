"""Ensure Tauri rebuilds when an embedded workbench asset changes."""

from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WorkbenchFrontendBundleTests(unittest.TestCase):
    def test_build_script_watches_frontend_dist_assets(self) -> None:
        source = (ROOT / "desktop-workbench/src-tauri/build.rs").read_text(encoding="utf-8")
        self.assertIn('watch_frontend(Path::new("../src"))', source)
        self.assertIn('cargo:rerun-if-changed=', source)
        self.assertIn("tauri_build::build()", source)

    def test_workbench_refreshes_stale_assets_without_erasing_local_state(self) -> None:
        source = (ROOT / "desktop-workbench/src-tauri/src/main.rs").read_text(encoding="utf-8")
        self.assertIn("WEBVIEW_CACHE_VERSION", source)
        self.assertIn("workbench-cache", source)
        self.assertIn("window.location.replace", source)
        self.assertNotIn("window.clear_all_browsing_data()", source)

    def test_service_start_preserves_the_clone_editor(self) -> None:
        source = (ROOT / "desktop-workbench/src-tauri/src/main.rs").read_text(encoding="utf-8")
        self.assertIn("load_live_clone_center(&app)", source)
        self.assertIn("workbench-service-changed", source)
        self.assertNotIn("/clone-center/index.html?workbench=", source)


if __name__ == "__main__":
    unittest.main()
