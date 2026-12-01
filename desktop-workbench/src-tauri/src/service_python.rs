//! 服务 Python 的修复入口本身不需要 Python，避免 ARM 机器的自举循环。
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::Duration;

pub(crate) fn windows_arm64() -> bool {
    if !cfg!(windows) { return false; }
    ["PROCESSOR_ARCHITEW6432", "PROCESSOR_ARCHITECTURE"].iter()
        .filter_map(|name| std::env::var(name).ok())
        .any(|value| value.eq_ignore_ascii_case("arm64"))
}

pub(crate) fn ready(root: &Path) -> bool {
    let Some(python) = super::service_upgrade::python(root) else { return false; };
    let mut command = Command::new(python);
    command.args(["-X", "utf8", "-c", "import fastapi,uvicorn,psutil,numpy,PIL,requests,aiohttp,websockets; print('SERVICE_PYTHON_OK')"])
        .current_dir(root).env_remove("PYTHONHOME").env_remove("PYTHONPATH")
        .stdout(Stdio::piped()).stderr(Stdio::piped());
    #[cfg(windows)] { use std::os::windows::process::CommandExt; command.creation_flags(0x08000000); }
    super::service_control::output(&mut command, Duration::from_secs(30))
        .is_ok_and(|result| result.status.success() && String::from_utf8_lossy(&result.stdout).contains("SERVICE_PYTHON_OK"))
}

pub(crate) fn prepare(root: &Path) -> Result<(), String> {
    let mut command=Command::new("powershell.exe");
    command.args(["-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File"])
        .arg(root.join("scripts/bootstrap_service_python.ps1")).arg("-InstallRoot").arg(root).arg("-PrepareOnly")
        .env_remove("PYTHONHOME").env_remove("PYTHONPATH").stdout(Stdio::piped()).stderr(Stdio::piped());
    #[cfg(windows)] { use std::os::windows::process::CommandExt; command.creation_flags(0x08000000); }
    let output=super::service_control::output(&mut command,Duration::from_secs(1800))?;
    if !output.status.success() {
        return Err(format!("服务Python自动修复失败；请查看 logs/service-python-bootstrap-error.txt：{}",String::from_utf8_lossy(&output.stderr).trim()));
    }
    if !ready(root) { return Err("服务Python已补齐但API模块导入未通过，请查看修复日志".into()); }
    Ok(())
}
