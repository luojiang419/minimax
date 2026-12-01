//! 每个应用版本首次启动时清退本安装目录的旧后台，成功后才写入迁移标记。
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

const INSPECTOR: &str = include_str!("../../../app/service_process.py");
const MARKER: &str = "config/service-upgrade-version.txt";

pub(crate) fn pending(root: &Path, version: &str) -> bool {
    fs::read_to_string(root.join(MARKER))
        .map(|saved| saved.trim() != version)
        .unwrap_or(true)
}

pub(crate) fn python(root: &Path) -> Option<PathBuf> {
    ["runtime/service-python/python.exe", "runtime/python/python.exe", ".venv/Scripts/python.exe"]
        .iter()
        .map(|name| root.join(name))
        .find(|path| path.is_file())
}

fn recover_with(
    root: &Path,
    version: &str,
    stop: impl FnOnce() -> Result<(), String>,
) -> Result<bool, String> {
    if !pending(root, version) {
        return Ok(false);
    }
    stop()?;
    let marker = root.join(MARKER);
    fs::create_dir_all(marker.parent().unwrap())
        .map_err(|error| format!("创建升级恢复目录失败：{error}"))?;
    fs::write(marker, version).map_err(|error| format!("保存升级恢复状态失败：{error}"))?;
    Ok(true)
}

pub(crate) fn recover(root: &Path, version: &str) -> Result<bool, String> {
    recover_with(root, version, || {
        let Some(python) = python(root) else {
            return Ok(());
        };
        let directory = root.join("outputs/runtime/service-upgrade");
        fs::create_dir_all(&directory)
            .map_err(|error| format!("创建升级恢复工具目录失败：{error}"))?;
        // 使用EXE内嵌的新工具，避免旧目录缺少CLI或辅助运行时携带旧源码。
        let inspector = directory.join("service_process.py");
        fs::write(&inspector, INSPECTOR)
            .map_err(|error| format!("准备升级恢复工具失败：{error}"))?;
        let mut command = Command::new(python);
        command
            .arg("-I")
            .arg(inspector)
            .arg("--stop-for-upgrade")
            .arg(root)
            .current_dir(root)
            .env_remove("PYTHONHOME")
            .env_remove("PYTHONPATH")
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000);
        }
        let output = super::service_control::output(&mut command, std::time::Duration::from_secs(30))?;
        fs::write(directory.join("last-error.txt"), &output.stderr)
            .map_err(|error| format!("保存升级恢复诊断失败：{error}"))?;
        if !output.status.success() {
            return Err("旧后台自动退出失败，未复用旧服务；请查看升级恢复日志".into());
        }
        fs::write(directory.join("last-result.json"), output.stdout)
            .map_err(|error| format!("保存升级恢复日志失败：{error}"))?;
        Ok(())
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn root(name: &str) -> PathBuf {
        let stamp = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!(
            "minimax-upgrade-{name}-{}-{stamp}",
            std::process::id()
        ))
    }
    #[test]
    fn update_repairs_once_and_next_version_repairs_again() {
        let root = root("once");
        assert!(recover_with(&root, "0.4.159", || Ok(())).unwrap());
        assert!(!recover_with(&root, "0.4.159", || panic!("同版本不能反复清退服务")).unwrap());
        assert!(recover_with(&root, "0.4.160", || Ok(())).unwrap());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn failed_cleanup_keeps_pending_for_next_start() {
        let root = root("failed");
        assert!(recover_with(&root, "0.4.159", || Err("denied".into())).is_err());
        assert!(pending(&root, "0.4.159"));
        assert!(!root.join(MARKER).exists());
    }
    #[test]
    fn pure_client_needs_no_runtime_or_downloads() {
        let root = root("client");
        assert!(recover(&root, "0.4.159").unwrap());
        assert!(!root.join("runtime").exists());
        assert!(!root.join("outputs").exists());
        fs::remove_dir_all(root).unwrap();
    }
}
