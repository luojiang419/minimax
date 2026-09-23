use serde_json::{json, Value};
use std::{fs, path::PathBuf, sync::{Mutex, OnceLock}};

static WRITE_LOCK: OnceLock<Mutex<()>> = OnceLock::new();

fn path(kind: &str) -> Result<PathBuf, String> {
    let name = match kind {
        "cloud-tasks" => "cloud-h3-tasks.json",
        "upscales" => "workbench-upscales.json",
        _ => return Err("未知的工作台状态类型".into()),
    };
    Ok(super::project_root()?.join("config").join(name))
}

fn read(kind: &str) -> Value {
    path(kind).ok().and_then(|path| fs::read_to_string(path).ok())
        .and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .filter(Value::is_array).unwrap_or_else(|| json!([]))
}

#[tauri::command]
pub fn restore_workbench_state() -> Value {
    json!({"cloudTasks":read("cloud-tasks"),"upscales":read("upscales")})
}

#[tauri::command]
pub fn persist_workbench_state(kind: String, data: Value) -> Result<(), String> {
    if !data.is_array() { return Err("工作台状态格式无效".into()); }
    let text = serde_json::to_string(&data).map_err(|e| e.to_string())?;
    if text.len() > 8 * 1024 * 1024 { return Err("工作台状态超过存储上限".into()); }
    let file = path(&kind)?;
    let _guard = WRITE_LOCK.get_or_init(|| Mutex::new(())).lock().map_err(|_| "状态存储锁定失败")?;
    fs::create_dir_all(file.parent().unwrap()).map_err(|e| format!("创建状态目录失败：{e}"))?;
    let temporary = file.with_extension("json.tmp");
    fs::write(&temporary, text).map_err(|e| format!("写入工作台状态失败：{e}"))?;
    fs::rename(&temporary, &file).map_err(|e| format!("保存工作台状态失败：{e}"))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn kind_is_fixed_and_payload_is_array() {
        assert!(path("unknown").is_err());
        assert!(persist_workbench_state("cloud-tasks".into(), json!({})).is_err());
    }
}
