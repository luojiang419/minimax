//! 模型下载在独立持久化工作进程执行，命令返回不会中断下载。
use serde_json::Value;
use std::process::{Command, Stdio};
use super::{auxiliary_python_candidates, project_root};

#[tauri::command]
pub async fn workflow_manager(action: String, args: Option<Value>) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = project_root()?;
        let python = auxiliary_python_candidates(&root).into_iter().map(|(path, _)| path)
            .find(|path| path.is_file()).unwrap_or_else(|| "python".into());
        let mut process = Command::new(python);
        process.args(["-m", "app.model_library_api", &action, &args.unwrap_or_else(|| serde_json::json!({})).to_string()])
            .current_dir(&root).env("PYTHONUTF8", "1").env("PYTHONNOUSERSITE", "1")
            .stdout(Stdio::piped()).stderr(Stdio::piped());
        #[cfg(windows)] super::set_no_window(&mut process);
        let output = process.output().map_err(|error| format!("模型管理调用失败：{error}"))?;
        if !output.status.success() {
            return Err(String::from_utf8_lossy(&output.stderr).lines().last().unwrap_or("模型管理失败").to_string());
        }
        serde_json::from_slice(&output.stdout).map_err(|error| format!("模型管理返回无效：{error}"))
    }).await.map_err(|error| error.to_string())?
}
