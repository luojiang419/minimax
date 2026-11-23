use serde_json::{json, Value};
use std::collections::HashMap;
use std::fs;
use std::path::Path;

const DEFAULT_CLOUD_URL: &str = minimax_cloud_transport::PUBLIC_BASE_URL;

fn base_url() -> Result<String, String> {
    if !cfg!(debug_assertions) { return Ok(DEFAULT_CLOUD_URL.into()); }
    let path = super::project_root()?.join("config/platform-cloud.json");
    configured_base_url(&path)
}

fn configured_base_url(path: &Path) -> Result<String, String> {
    let local_development = if path.exists() {
        let value: Value = serde_json::from_str(&fs::read_to_string(path).map_err(|e| e.to_string())?)
            .map_err(|_| "云服务配置无效".to_string())?;
        value["base_url"].as_str().unwrap_or("").trim_end_matches('/') == "http://127.0.0.1:8787"
    } else { false };
    Ok(if local_development { "http://127.0.0.1:8787".into() } else { DEFAULT_CLOUD_URL.into() })
}

#[cfg(test)]
mod tests {
    use super::{configured_base_url, DEFAULT_CLOUD_URL};

    #[test]
    fn missing_config_uses_production_cloud() {
        let missing = std::env::temp_dir().join(format!("minimax-cloud-missing-{}.json", std::process::id()));
        assert!(!missing.exists());
        assert_eq!(configured_base_url(&missing).unwrap(), DEFAULT_CLOUD_URL);
    }

    #[test]
    fn production_is_fixed_and_local_development_is_explicit() {
        let path = std::env::temp_dir().join(format!("minimax-cloud-migration-{}.json", std::process::id()));
        std::fs::write(&path, r#"{"base_url":"https://115.231.35.105:8443/"}"#).unwrap();
        assert_eq!(configured_base_url(&path).unwrap(), DEFAULT_CLOUD_URL);
        std::fs::write(&path, r#"{"base_url":"https://example.com:8443"}"#).unwrap();
        assert_eq!(configured_base_url(&path).unwrap(), DEFAULT_CLOUD_URL);
        std::fs::write(&path, r#"{"base_url":"http://127.0.0.1:8787"}"#).unwrap();
        assert_eq!(configured_base_url(&path).unwrap(), "http://127.0.0.1:8787");
        std::fs::remove_file(path).unwrap();
    }
}

fn token_path() -> Result<std::path::PathBuf, String> {
    Ok(super::project_root()?.join("config/platform-cloud-session.json"))
}

fn login_path() -> Result<std::path::PathBuf, String> {
    Ok(super::project_root()?.join("config/platform-cloud-login.json"))
}

#[tauri::command]
pub fn platform_service_config() -> Result<Value, String> {
    Ok(json!({"base_url": base_url()?}))
}

#[tauri::command]
pub async fn platform_http(
    path: String,
    method: String,
    body: Option<String>,
    headers: HashMap<String, String>,
    response_type: String,
    task_context: Option<Value>,
) -> Result<Value, String> {
    let base = base_url()?;
    let config = super::project_root()?.join("config/platform-cloud.json");
    let dev_key = if cfg!(debug_assertions) && config.exists() {
        let value: Value = serde_json::from_str(&fs::read_to_string(config).map_err(|e| e.to_string())?)
            .map_err(|_| "云服务配置无效".to_string())?;
        value["dev_access_key"].as_str().unwrap_or("").to_string()
    } else { String::new() };
    tauri::async_runtime::spawn_blocking(move || {
        let result = minimax_cloud_transport::request(&base, &dev_key, &method, &path, body.as_deref(),
            &headers, &response_type, include_bytes!("../certs/cloud-ca.der"))?;
        if method=="POST" && path=="/jobs" && result["status"].as_u64().is_some_and(|v|v<300) {
            let job=&result["body"];
            if let Some(id)=job["id"].as_str() {
                let payload=body.as_deref().and_then(|b|serde_json::from_str::<Value>(b).ok()).unwrap_or(Value::Null);
                // 提交时的账号/克隆上下文只用于本机回执，不发送给云服务。
                let mut receipt=task_context.and_then(|v|v.as_object().cloned()).unwrap_or_default();
                receipt.extend(json!({
                    "id":id,"cloud":true,"provider":"platform","status":job["status"],
                    "created_at":job["created_at"],"resolution":job["resolution"],"duration":job["duration"],"ratio":job["ratio"],
                    "prompt":payload.pointer("/payload/content/0/text").and_then(Value::as_str).unwrap_or("")
                }).as_object().unwrap().clone());
                let _=super::state_store::upsert_workbench_task("cloud-tasks".into(),Value::Object(receipt));
            }
        }
        Ok(result)
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub fn platform_save_refresh_token(token: String) -> Result<(), String> {
    if token.len() < 32 || token.len() > 512 { return Err("登录凭据无效".into()); }
    let encrypted = super::assistant::protect_assistant_key(token)?;
    let path = token_path()?;
    fs::create_dir_all(path.parent().unwrap()).map_err(|e| e.to_string())?;
    let temp = path.with_extension("json.tmp");
    fs::write(&temp, json!({"encrypted_token":encrypted}).to_string()).map_err(|e| e.to_string())?;
    fs::rename(temp, path).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn platform_load_refresh_token() -> Result<Option<String>, String> {
    let path = token_path()?;
    if !path.exists() { return Ok(None); }
    let value: Value = serde_json::from_str(&fs::read_to_string(path).map_err(|e| e.to_string())?)
        .map_err(|_| "保存的登录凭据无效".to_string())?;
    let encrypted = value["encrypted_token"].as_str().ok_or("保存的登录凭据无效")?;
    Ok(Some(super::assistant::unprotect_assistant_key(encrypted.to_string())?))
}

#[tauri::command]
pub fn platform_clear_refresh_token() -> Result<(), String> {
    let path = token_path()?;
    if path.exists() { fs::remove_file(path).map_err(|e| e.to_string())?; }
    Ok(())
}

#[tauri::command]
pub fn platform_save_login(username: String, password: String) -> Result<(), String> {
    if username.len() > 80 || password.len() > 128 || password.is_empty() { return Err("账号或密码无效".into()); }
    let path = login_path()?;
    fs::create_dir_all(path.parent().unwrap()).map_err(|e| e.to_string())?;
    let encrypted = super::assistant::protect_assistant_key(password)?;
    let temp = path.with_extension("json.tmp");
    fs::write(&temp, json!({"username":username,"encrypted_password":encrypted}).to_string()).map_err(|e| e.to_string())?;
    fs::rename(temp, path).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn platform_load_login() -> Result<Option<Value>, String> {
    let path = login_path()?;
    if !path.exists() { return Ok(None); }
    let value: Value = serde_json::from_str(&fs::read_to_string(path).map_err(|e| e.to_string())?)
        .map_err(|_| "记住的账号无效".to_string())?;
    let encrypted = value["encrypted_password"].as_str().ok_or("记住的账号无效")?;
    let password = super::assistant::unprotect_assistant_key(encrypted.to_string())?;
    Ok(Some(json!({"username":value["username"],"password":password})))
}

#[tauri::command]
pub fn platform_clear_login() -> Result<(), String> {
    let path = login_path()?;
    if path.exists() { fs::remove_file(path).map_err(|e| e.to_string())?; }
    Ok(())
}
