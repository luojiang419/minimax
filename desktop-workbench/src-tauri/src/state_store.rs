use serde_json::{json, Value};
use std::io::Write;
use std::{fs, path::PathBuf, sync::{Mutex, OnceLock}};

static WRITE_LOCK: OnceLock<Mutex<()>> = OnceLock::new();

fn path(kind: &str) -> Result<PathBuf, String> {
    let name = match kind {
        "cloud-tasks" => "cloud-h3-tasks.json",
        "remote-tasks" => "remote-node-tasks.json",
        "node-sources" => "remote-node-sources.json",
        "upscales" => "workbench-upscales.json",
        _ => return Err("未知的工作台状态类型".into()),
    };
    Ok(super::project_root()?.join("config").join(name))
}

fn read(kind: &str) -> Value {
    path(kind).ok().and_then(|file| read_file(&file)).unwrap_or_else(||json!([]))
}
fn read_file(file: &std::path::Path) -> Option<Value> {
    [file.to_path_buf(),file.with_extension("json.bak")].iter().find_map(|path|
        fs::read_to_string(path).ok().and_then(|s|serde_json::from_str::<Value>(&s).ok()).filter(Value::is_array))
}

pub(super) fn remote_task(archive_key: &str) -> Value {
    read("remote-tasks").as_array().and_then(|rows| rows.iter().find(|row| row["archiveKey"] == archive_key)).cloned().unwrap_or(Value::Null)
}

#[tauri::command]
pub async fn restore_workbench_state() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(|| {
        let root = super::project_root()?;
        let mut tasks = read("remote-tasks");
        if let Some(rows) = tasks.as_array_mut() {
            for row in rows {
                if row["archivedDeleted"] == true { continue; }
                let receipt = row["remoteTransferReceipt"].clone();
                let image = row["media_type"] == "image";
                super::remote_archive::restore_archive(&root, row, &receipt, image);
                let variant_receipt = row["upscaleTransferReceipt"].clone();
                if let Some(variant) = row.get_mut("upscale") {
                    super::remote_archive::restore_archive(&root, variant, &variant_receipt, false);
                }
            }
        }
        Ok(json!({"cloudTasks":read("cloud-tasks"),"upscales":read("upscales"),"remoteTasks":tasks,"nodeSources":read("node-sources")}))
    }).await.map_err(|error|error.to_string())?
}

#[tauri::command]
pub fn persist_workbench_state(kind: String, data: Value) -> Result<(), String> {
    if !data.is_array() { return Err("工作台状态格式无效".into()); }
    let text = serde_json::to_string(&data).map_err(|e| e.to_string())?;
    if text.len() > 32 * 1024 * 1024 { return Err("工作台状态超过存储上限".into()); }
    let file = path(&kind)?;
    let _guard = WRITE_LOCK.get_or_init(|| Mutex::new(())).lock().map_err(|_| "状态存储锁定失败")?;
    write_file(&file, &text)
}

fn write_file(file: &std::path::Path, text: &str) -> Result<(), String> {
    fs::create_dir_all(file.parent().unwrap()).map_err(|e| format!("创建状态目录失败：{e}"))?;
    let temporary = file.with_extension("json.tmp");
    let mut stream=fs::File::create(&temporary).map_err(|e|format!("创建状态文件失败：{e}"))?;
    stream.write_all(text.as_bytes()).and_then(|_|stream.sync_all()).map_err(|e|format!("写入工作台状态失败：{e}"))?;
    drop(stream);
    if fs::read_to_string(file).ok().and_then(|s|serde_json::from_str::<Value>(&s).ok()).is_some_and(|v|v.is_array()) {
        fs::copy(file,file.with_extension("json.bak")).map_err(|e|format!("备份任务记录失败：{e}"))?;
    }
    fs::rename(&temporary, &file).map_err(|e| format!("保存工作台状态失败：{e}"))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn state_file_is_replaced_and_corrupt_primary_recovers_backup() {
        let folder=std::env::temp_dir().join(format!("minimax-state-{}",chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir_all(&folder).unwrap();let file=folder.join("state.json");
        write_file(&file,r#"[{"id":"first"}]"#).unwrap();
        write_file(&file,r#"[{"id":"second"}]"#).unwrap();
        assert_eq!(read_file(&file).unwrap()[0]["id"],"second");
        fs::write(&file,"incomplete").unwrap();
        assert_eq!(read_file(&file).unwrap()[0]["id"],"first");
        fs::remove_dir_all(folder).unwrap();
    }
    #[test]
    fn kind_is_fixed_and_payload_is_array() {
        assert!(path("unknown").is_err());
        assert!(persist_workbench_state("cloud-tasks".into(), json!({})).is_err());
    }
}


// 提交回执和后台归档在原生侧落盘，再向页面返回；逐条合并避免并发覆盖。
#[tauri::command]
pub fn upsert_workbench_task(kind: String, task: Value) -> Result<Value, String> {
    if !matches!(kind.as_str(), "cloud-tasks" | "remote-tasks" | "node-sources") { return Err("任务类型无效".into()); }
    let key = if kind == "remote-tasks" {"archiveKey"} else {"id"};
    let id = task[key].as_str().filter(|s| !s.is_empty()).ok_or("任务编号缺失")?;
    let _guard = WRITE_LOCK.get_or_init(|| Mutex::new(())).lock().map_err(|_| "状态存储锁定失败")?;
    let mut rows = read(&kind).as_array().cloned().unwrap_or_default();
    let mut merged = rows.iter().find(|v| v[key].as_str() == Some(id)).and_then(Value::as_object).cloned().unwrap_or_default();
    let hidden = merged.get("historyHidden").and_then(Value::as_bool) == Some(true) || task["historyHidden"] == true;
    merged.extend(task.as_object().ok_or("任务格式无效")?.clone());
    if hidden { merged.insert("historyHidden".into(), json!(true)); }
    let task = Value::Object(merged);
    rows.retain(|v| v[key].as_str() != Some(id));
    rows.push(task.clone());
    let text = serde_json::to_string(&rows).map_err(|e| e.to_string())?;
    if text.len()>32*1024*1024 {return Err("任务记录超过容量上限，请整理历史记录".into());}
    write_file(&path(&kind)?, &text)?;
    Ok(task)
}
