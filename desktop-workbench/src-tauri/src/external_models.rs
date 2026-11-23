//! 外部模型设置通过标准库 Python 执行，不启动生成服务或下载模型。
use serde_json::{json, Value};
use std::process::{Command, Stdio};
use super::{project_root, auxiliary_python_candidates};

async fn execute(command: &'static str, args: Value) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = project_root()?;
        let python = auxiliary_python_candidates(&root).into_iter().map(|(path, _)| path)
            .find(|path| path.is_file()).unwrap_or_else(|| "python".into());
        let mut process = Command::new(python);
        if command == "workflow_center" {
            process.args(["-m", "app.workflow_center", &args.to_string()]);
        } else {
            process.args(["-m", "app.external_models", command, &args.to_string()]);
        }
        process.current_dir(&root)
            .env("PYTHONUTF8", "1").env("PYTHONNOUSERSITE", "1")
            .stdout(Stdio::piped()).stderr(Stdio::piped());
        #[cfg(windows)] super::set_no_window(&mut process);
        let output = process.output().map_err(|e| format!("读取外部模型配置失败：{e}"))?;
        if !output.status.success() {
            return Err(String::from_utf8_lossy(&output.stderr).lines().last().unwrap_or("模型配置失败").to_string());
        }
        serde_json::from_slice(&output.stdout).map_err(|e| format!("模型配置返回无效：{e}"))
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn get_external_models() -> Result<Value, String> { execute("get_external_models", json!({})).await }

#[tauri::command]
pub async fn workflow_center(request: Value) -> Result<Value, String> { execute("workflow_center", request).await }

#[tauri::command]
pub async fn reset_external_models() -> Result<Value, String> { execute("reset_external_models", json!({})).await }

#[tauri::command]
pub async fn scan_external_models(family: String, settings: Value) -> Result<Value, String> {
    execute("scan_external_models", json!({"family":family,"settings":settings})).await
}

#[tauri::command]
pub async fn save_external_models(family: String, settings: Value) -> Result<Value, String> {
    execute("save_external_models", json!({"family":family,"settings":settings})).await
}

#[tauri::command]
pub async fn pick_external_model_path(kind: String) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let dialog = rfd::FileDialog::new().set_title("选择已有模型权重（不复制或下载）");
        let path = match kind.as_str() {
            "directory" => dialog.pick_folder(),
            "file" => dialog.add_filter("模型权重", &["safetensors", "gguf"]).pick_file(),
            _ => return Err("路径选择类型无效".into()),
        };
        Ok(path.map(|p| p.to_string_lossy().into_owned()))
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn scan_external_model_directory(path: String, settings: Option<Value>) -> Result<Value, String> {
    execute("scan_external_model_directory", json!({"path":path,"settings":settings})).await
}

#[tauri::command]
pub async fn import_external_model_paths(paths: Option<Vec<String>>, files: Option<Value>, family: Option<String>, role: Option<String>, settings: Value) -> Result<Value, String> {
    execute("import_external_model_paths", json!({"paths":paths.unwrap_or_default(),"files":files.unwrap_or(json!([])),"family":family,"role":role,"settings":settings})).await
}
