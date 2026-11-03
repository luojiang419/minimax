//! Older auxiliary installers carry application sources. Keep the installed
//! workbench sources authoritative while reusing their Python/FFmpeg payload.
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const SOURCE_DIRS: &[&str] = &[
    "app",
    "web",
    "workflows",
    "comfy_extensions",
    "scripts",
    "tools/clone_depth",
    "tools/image_background",
    "third_party/video-depth-anything",
    "third_party/h3-fun-control",
    "third_party/qwen-image21",
    "third_party/birefnet",
    "third_party/vosr2",
    "third_party/openjutsu",
];
const SOURCE_FILES: &[&str] = &[
    "README.md",
    "requirements.txt",
    "requirements-clone.txt",
    "requirements-image.txt",
    "THIRD_PARTY_NOTICES.md",
];

pub(crate) struct SourceSnapshot {
    directory: PathBuf,
    files: Vec<PathBuf>,
}

fn collect(root: &Path, relative: &Path, files: &mut Vec<PathBuf>) -> Result<(), String> {
    let path = root.join(relative);
    let metadata = fs::symlink_metadata(&path)
        .map_err(|e| format!("检查程序文件失败 {}: {e}", path.display()))?;
    if metadata.file_type().is_symlink() {
        return Ok(());
    }
    if metadata.is_dir() {
        for item in
            fs::read_dir(&path).map_err(|e| format!("读取程序目录失败 {}: {e}", path.display()))?
        {
            let item = item.map_err(|e| e.to_string())?;
            let name = item.file_name();
            let name = name.to_string_lossy();
            if [".git", "__pycache__", "node_modules", ".pytest_cache"].contains(&name.as_ref()) {
                continue;
            }
            collect(root, &relative.join(item.file_name()), files)?;
        }
    } else if metadata.is_file() {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        if !name.starts_with(".env")
            && ![Some("pyc"), Some("pyo"), Some("log")]
                .contains(&path.extension().and_then(|e| e.to_str()))
        {
            files.push(relative.to_path_buf());
        }
    }
    Ok(())
}

impl SourceSnapshot {
    pub(crate) fn capture(root: &Path) -> Result<Self, String> {
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(|e| e.to_string())?
            .as_nanos();
        let directory = root
            .join("outputs/runtime")
            .join(format!("workbench-source-{}-{stamp}", std::process::id()));
        let mut files = Vec::new();
        for relative in SOURCE_DIRS.iter().chain(SOURCE_FILES.iter()) {
            if root.join(relative).exists() {
                collect(root, Path::new(relative), &mut files)?;
            }
        }
        fs::create_dir_all(&directory).map_err(|e| format!("无法保存当前程序文件: {e}"))?;
        for relative in &files {
            let destination = directory.join(relative);
            fs::create_dir_all(destination.parent().unwrap()).map_err(|e| e.to_string())?;
            fs::copy(root.join(relative), &destination)
                .map_err(|e| format!("保存程序文件失败 {}: {e}", relative.display()))?;
        }
        Ok(Self { directory, files })
    }

    pub(crate) fn installer_script(
        &self,
        root: &Path,
        installer: &Path,
        log: &Path,
    ) -> Result<PathBuf, String> {
        fn quoted(path: &Path) -> String {
            format!("'{}'", path.to_string_lossy().replace('\'', "''"))
        }
        let files = self
            .files
            .iter()
            .map(|p| quoted(p))
            .collect::<Vec<_>>()
            .join(",\n");
        // Both installation and restoration run under the same elevation. A
        // normal desktop process cannot restore sources under Program Files.
        let script = format!(
            r#"$ErrorActionPreference = 'Stop'
$exitCode = 1
try {{
    $p = Start-Process -FilePath {installer} -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOCLOSEAPPLICATIONS','"/DIR={root_arg}"','"/LOG={log_arg}"') -WindowStyle Hidden -Wait -PassThru
    $exitCode = $p.ExitCode
}} catch {{
    [System.IO.File]::WriteAllText({error_log}, $_.Exception.Message)
}}
try {{
    foreach ($relative in @({files})) {{
        $source = Join-Path {snapshot} $relative
        $destination = Join-Path {root} $relative
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
        Copy-Item -LiteralPath $source -Destination $destination -Force
    }}
}} catch {{
    [System.IO.File]::WriteAllText({error_log}, $_.Exception.Message)
    exit 91
}}
exit $exitCode
"#,
            installer = quoted(installer),
            root_arg = root.to_string_lossy().replace('\'', "''"),
            log_arg = log.to_string_lossy().replace('\'', "''"),
            files = files,
            snapshot = quoted(&self.directory),
            root = quoted(root),
            error_log = quoted(&self.directory.join("install-error.txt"))
        );
        let path = self.directory.join("install-and-restore.ps1");
        // Windows PowerShell 5 reads a BOM to recognize non-ASCII paths.
        fs::write(&path, format!("\u{feff}{script}")).map_err(|e| e.to_string())?;
        Ok(path)
    }

    pub(crate) fn verify_and_cleanup(self, root: &Path) -> Result<(), String> {
        for relative in &self.files {
            let saved = fs::read(self.directory.join(relative)).map_err(|e| e.to_string())?;
            if fs::read(root.join(relative)).ok().as_deref() != Some(saved.as_slice()) {
                return Err(format!(
                    "辅助运行时安装后当前程序文件未恢复 {}；恢复副本保留在 {}",
                    relative.display(),
                    self.directory.display()
                ));
            }
        }
        fs::remove_dir_all(&self.directory)
            .map_err(|e| format!("程序已恢复，清理临时副本失败: {e}"))?;
        Ok(())
    }

    #[cfg(test)]
    pub(crate) fn restore(self, root: &Path) -> Result<(), String> {
        for relative in &self.files {
            let destination = root.join(relative);
            fs::create_dir_all(destination.parent().unwrap()).map_err(|e| e.to_string())?;
            if let Err(error) = fs::copy(self.directory.join(relative), &destination) {
                return Err(format!(
                    "恢复当前程序文件失败 {}: {error}；恢复副本保留在 {}",
                    relative.display(),
                    self.directory.display()
                ));
            }
        }
        self.verify_and_cleanup(root)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(windows)]
    #[test]
    fn elevated_wrapper_restores_sources_even_when_old_installer_fails() {
        use std::os::windows::process::CommandExt;

        let root = std::env::temp_dir().join(format!(
            "qwen-restore-'中文-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(root.join("app")).unwrap();
        fs::write(root.join("app/server.py"), "current server").unwrap();
        let snapshot = SourceSnapshot::capture(&root).unwrap();
        let fake = root.join("old-runtime.cmd");
        fs::write(
            &fake,
            format!(
                "@echo off\r\nchcp 65001 >nul\r\n> \"{}\" echo old server\r\ncopy /y \"{}\" \"{}\" >nul\r\nexit /b 23\r\n",
                root.join("app").join("server.py").display(),
                root.join("app").join("server.py").display(),
                root.join("observed-old.txt").display()
            ),
        )
        .unwrap();
        let script = snapshot
            .installer_script(&root, &fake, &root.join("install.log"))
            .unwrap();
        let status = std::process::Command::new("powershell.exe")
            .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
            .arg(&script)
            .creation_flags(0x08000000)
            .status()
            .unwrap();
        assert_eq!(status.code(), Some(23));
        assert_eq!(
            fs::read_to_string(root.join("observed-old.txt"))
                .unwrap()
                .trim(),
            "old server"
        );
        snapshot.verify_and_cleanup(&root).unwrap();
        assert_eq!(
            fs::read_to_string(root.join("app/server.py")).unwrap(),
            "current server"
        );
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn failed_restoration_keeps_recoverable_snapshot() {
        let root = std::env::temp_dir().join(format!(
            "qwen-restore-failed-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(root.join("app")).unwrap();
        fs::write(root.join("app/server.py"), "current server").unwrap();
        let snapshot = SourceSnapshot::capture(&root).unwrap();
        let saved = snapshot.directory.clone();
        fs::write(root.join("app/server.py"), "old server").unwrap();
        assert!(snapshot
            .verify_and_cleanup(&root)
            .unwrap_err()
            .contains("恢复副本保留"));
        assert_eq!(
            fs::read_to_string(saved.join("app/server.py")).unwrap(),
            "current server"
        );
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn old_runtime_cannot_replace_current_qwen_or_bootstrap_and_data_is_untouched() {
        let root = std::env::temp_dir().join(format!(
            "qwen-source-restore-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let sources = [
            "app/server.py",
            "app/image_studio.py",
            "scripts/qwen21-background-dependencies.json",
            "scripts/h3-dependencies.json",
            "tools/image_background/worker.py",
            "web/image-studio/app.js",
        ];
        for relative in sources {
            let path = root.join(relative);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, format!("current {relative}")).unwrap();
        }
        fs::create_dir_all(root.join("config")).unwrap();
        fs::create_dir_all(root.join("generated-images")).unwrap();
        fs::write(root.join("config/private-key.json"), "secret").unwrap();
        fs::write(root.join("generated-images/gallery.sqlite3"), "user data").unwrap();
        let snapshot = SourceSnapshot::capture(&root).unwrap();
        assert!(!snapshot
            .files
            .iter()
            .any(|p| p.starts_with("config") || p.starts_with("generated-images")));
        let script = snapshot
            .installer_script(
                &root,
                &root.join("old-runtime.exe"),
                &root.join("install.log"),
            )
            .unwrap();
        #[cfg(windows)]
        {
            let parse = format!("$e=$null;[System.Management.Automation.Language.Parser]::ParseFile('{}',[ref]$null,[ref]$e)|Out-Null;if($e){{exit 1}}", script.to_string_lossy().replace('\'', "''"));
            assert!(std::process::Command::new("powershell.exe")
                .args(["-NoProfile", "-Command", &parse])
                .status()
                .unwrap()
                .success());
        }
        for relative in sources {
            fs::write(root.join(relative), "old auxiliary source").unwrap();
        }
        // Runtime payloads installed by the auxiliary installer must remain installed.
        fs::create_dir_all(root.join("runtime/python")).unwrap();
        fs::write(root.join("runtime/python/python.exe"), "runtime").unwrap();
        let snapshot_directory = snapshot.directory.clone();
        snapshot.restore(&root).unwrap();
        for relative in sources {
            assert_eq!(
                fs::read_to_string(root.join(relative)).unwrap(),
                format!("current {relative}")
            );
        }
        assert_eq!(
            fs::read_to_string(root.join("config/private-key.json")).unwrap(),
            "secret"
        );
        assert_eq!(
            fs::read_to_string(root.join("generated-images/gallery.sqlite3")).unwrap(),
            "user data"
        );
        assert!(root.join("runtime/python/python.exe").is_file());
        assert!(!snapshot_directory.exists());
        fs::remove_dir_all(root).unwrap();
    }
}
