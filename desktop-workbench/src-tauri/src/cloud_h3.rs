use serde_json::{json, Value};
use std::{fs, io::copy, path::PathBuf, time::Duration};

const BASE: &str = "https://cp.compshare.cn/minimax/v2";

fn config_path() -> Result<PathBuf, String> {
    Ok(super::project_root()?.join("config").join("compshare-h3.json"))
}

fn encrypted_key() -> Result<String, String> {
    let path = config_path()?;
    let text = fs::read_to_string(path).map_err(|_| "请先在 AI 助手中配置优云智算 H3 API Key".to_string())?;
    let value: Value = serde_json::from_str(&text).map_err(|_| "优云智算配置无效".to_string())?;
    value["encrypted_key"].as_str().filter(|s| !s.is_empty()).map(str::to_string)
        .ok_or_else(|| "请先配置优云智算 H3 API Key".to_string())
}

fn api_key() -> Result<String, String> {
    super::assistant::unprotect_assistant_key(encrypted_key()?)
}

#[tauri::command]
pub fn cloud_h3_configured() -> bool { encrypted_key().is_ok() }

#[tauri::command]
pub fn cloud_h3_save_key(key: String) -> Result<bool, String> {
    let path = config_path()?;
    if key.is_empty() {
        if path.exists() { fs::remove_file(path).map_err(|e| format!("删除配置失败：{e}"))?; }
        return Ok(false);
    }
    if !key.trim().starts_with("sk-ml-") || key.trim() != key {
        return Err("请输入以 sk-ml- 开头的模型 API Key".into());
    }
    let encrypted = super::assistant::protect_assistant_key(key)?;
    fs::create_dir_all(path.parent().unwrap()).map_err(|e| format!("创建配置目录失败：{e}"))?;
    let temp = path.with_extension("json.tmp");
    fs::write(&temp, json!({"encrypted_key": encrypted}).to_string()).map_err(|e| format!("保存配置失败：{e}"))?;
    fs::rename(&temp, &path).map_err(|e| format!("保存配置失败：{e}"))?;
    Ok(true)
}

fn request(method: &str, path: &str, body: Option<Value>) -> Result<Value, String> {
    if method == "POST" && path == "/video_generation" {
        validate_payload(body.as_ref().ok_or("缺少云端生成请求")?)?;
    }
    let key = api_key()?;
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(15))
        .timeout_read(Duration::from_secs(120))
        .timeout_write(Duration::from_secs(120))
        .build();
    let url = format!("{BASE}{path}");
    let call = agent.request(method, &url).set("Authorization", &format!("Bearer {key}"))
        .set("Accept", "application/json");
    let result = match body { Some(value) => call.send_json(value), None => call.call() };
    let response = result.map_err(|error| match error {
        ureq::Error::Status(code, response) => {
            let body = response.into_string().unwrap_or_default();
            let parsed: Value = serde_json::from_str(&body).unwrap_or(Value::Null);
            let detail = parsed.pointer("/error/message").or_else(|| parsed.get("Message"))
                .and_then(Value::as_str).unwrap_or("请求失败");
            format!("优云智算 HTTP {code}：{detail}")
        }
        ureq::Error::Transport(_) => "无法连接优云智算，请检查网络连接".into(),
    })?;
    response.into_json().map_err(|_| "优云智算返回了无效 JSON".into())
}

fn valid_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 128 && id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
}

#[tauri::command]
pub async fn cloud_h3_balance() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(|| request("GET", "/query/point_usage_summary", None))
        .await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn cloud_h3_submit(payload: Value) -> Result<Value, String> {
    validate_payload(&payload)?;
    tauri::async_runtime::spawn_blocking(move || request("POST", "/video_generation", Some(payload)))
        .await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn cloud_h3_task(task_id: String) -> Result<Value, String> {
    if !valid_id(&task_id) { return Err("任务 ID 无效".into()); }
    tauri::async_runtime::spawn_blocking(move || request("GET", &format!("/query/video_generation/{task_id}"), None))
        .await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn cloud_h3_cancel(task_id: String) -> Result<Value, String> {
    if !valid_id(&task_id) { return Err("任务 ID 无效".into()); }
    tauri::async_runtime::spawn_blocking(move || request("DELETE", &format!("/video_generation/{task_id}"), None))
        .await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn cloud_h3_download(task_id: String, url: String, filename: Option<String>) -> Result<String, String> {
    if !valid_id(&task_id) || !url.starts_with("https://") { return Err("下载地址无效".into()); }
    tauri::async_runtime::spawn_blocking(move || {
        let root = super::project_root()?;
        let directory = root.join("outputs/web");
        let filename = match filename {
            Some(name) if super::video_names::canonical_number(&name).is_some() => name,
            Some(_) => super::video_names::reserve_video_name(&directory)?,
            None => super::video_names::reserve_video_name(&directory)?,
        };
        let output = directory.join(&filename);
        fs::create_dir_all(output.parent().unwrap()).map_err(|e| format!("创建输出目录失败：{e}"))?;
        let legacy_name = format!("cloud-h3-{task_id}.mp4");
        for legacy in [directory.join(&legacy_name), root.join("outputs").join(&legacy_name)] {
            if !output.exists() && legacy.is_file() {
                fs::rename(&legacy, &output).map_err(|e| format!("迁移已保存云端原片失败：{e}"))?;
            }
        }
        if output.metadata().is_ok_and(|meta| meta.len() > 0) {
            return Ok(output.to_string_lossy().to_string());
        }
        let agent = ureq::AgentBuilder::new().timeout_read(Duration::from_secs(120)).build();
        let response = agent.get(&url).call().map_err(|_| "下载云端视频失败".to_string())?;
        let temp = output.with_extension("mp4.tmp");
        let mut file = fs::File::create(&temp).map_err(|e| format!("创建视频文件失败：{e}"))?;
        copy(&mut response.into_reader(), &mut file).map_err(|e| format!("写入视频失败：{e}"))?;
        fs::rename(temp, &output).map_err(|e| format!("保存视频失败：{e}"))?;
        Ok(output.to_string_lossy().to_string())
    }).await.map_err(|e| e.to_string())?
}

fn validate_payload(payload: &Value) -> Result<(), String> {
    let fields = payload.as_object().ok_or("云端生成请求格式无效")?;
    const ALLOWED_FIELDS: &[&str] = &[
        "model", "content", "resolution", "ratio", "duration", "use_context_ir", "aigc_watermark",
    ];
    if fields.keys().any(|key| !ALLOWED_FIELDS.contains(&key.as_str())) {
        return Err("云端生成请求包含未经确认的参数，已阻止提交".into());
    }
    if payload["model"] != "MiniMax-H3" { return Err("不支持的云端模型".into()); }
    if payload["duration"].as_u64() != Some(5) { return Err("优云智算 H3 固定使用 5 秒时长".into()); }
    if payload["resolution"].as_str() != Some("480P") || payload["ratio"].as_str() != Some("16:9") {
        return Err("优云智算 H3 固定使用 480P、16:9，不能提交 2K 或其他规格".into());
    }
    let content = payload["content"].as_array().ok_or("缺少生成内容")?;
    if content.is_empty() { return Err("缺少生成内容".into()); }
    let mut images = 0; let mut videos = 0; let mut audios = 0; let mut first = 0; let mut last = 0;
    for item in content {
        let kind = item["type"].as_str().ok_or("素材类型无效")?;
        match kind {
            "text" => { if item["text"].as_str().unwrap_or("").chars().count() > 7000 { return Err("提示词超过 7000 字符".into()); } },
            "image_url" => { let role = item["role"].as_str().unwrap_or(""); match role { "reference_image" => images += 1, "first_frame" => first += 1, "last_frame" => last += 1, _ => return Err("图片用途无效".into()) } },
            "video_url" => { if item["role"] != "reference_video" { return Err("视频用途无效".into()); } videos += 1; },
            "audio_url" => { if item["role"] != "reference_audio" { return Err("音频用途无效".into()); } audios += 1; },
            _ => return Err("素材类型无效".into()),
        }
        if kind != "text" {
            let url = item.pointer(&format!("/{kind}/url")).and_then(Value::as_str).unwrap_or("");
            if !(url.starts_with("data:") || url.starts_with("https://")) { return Err("素材需要 Data URL 或公网 HTTPS 地址".into()); }
        }
    }
    if images > 9 || videos > 3 || audios > 3 || images + videos + audios > 12 || first > 1 || last > 1 {
        return Err("参考素材超出优云智算数量限制".into());
    }
    if (first + last > 0 && images + videos + audios > 0) || (audios > 0 && images + videos == 0) {
        return Err("首尾帧不能与参考素材混用，参考音频需要图片或视频".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn validates_reference_payload() {
        let payload = json!({"model":"MiniMax-H3","duration":5,"resolution":"480P","ratio":"16:9","content":[{"type":"text","text":"hello"},{"type":"video_url","role":"reference_video","video_url":{"url":"data:video/mp4;base64,AAAA"}}]});
        assert!(validate_payload(&payload).is_ok());
        for (field, value) in [("resolution", json!("2K")), ("resolution", json!("768P")),
            ("resolution", json!("480p")), ("duration", json!(7)), ("ratio", json!("3:4")),
            ("size", json!("2K"))] {
            let mut invalid = payload.clone();
            invalid[field] = value;
            let reason = validate_payload(&invalid).expect_err("unsafe specification must be rejected");
            assert_eq!(request("POST", "/video_generation", Some(invalid)), Err(reason), "{field}");
        }
    }
}
