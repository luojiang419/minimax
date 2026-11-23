use serde_json::{json, Value};
use std::{fs, path::PathBuf};
use tauri::{AppHandle, Manager};

#[cfg(windows)]
fn crypt(bytes: &mut [u8], encrypt: bool) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Security::Cryptography::{CryptProtectData, CryptUnprotectData, CRYPT_INTEGER_BLOB, CRYPTPROTECT_UI_FORBIDDEN};
    let input = CRYPT_INTEGER_BLOB { cbData: bytes.len().try_into().map_err(|_| "登录凭据过长")?, pbData: bytes.as_mut_ptr() };
    let mut output = CRYPT_INTEGER_BLOB { cbData: 0, pbData: std::ptr::null_mut() };
    unsafe {
        let ok = if encrypt {
            CryptProtectData(&input, std::ptr::null(), std::ptr::null(), std::ptr::null(), std::ptr::null(), CRYPTPROTECT_UI_FORBIDDEN, &mut output)
        } else {
            CryptUnprotectData(&input, std::ptr::null_mut(), std::ptr::null(), std::ptr::null(), std::ptr::null(), CRYPTPROTECT_UI_FORBIDDEN, &mut output)
        };
        if ok == 0 { return Err("无法使用当前 Windows 用户解密登录状态".into()); }
        let result = std::slice::from_raw_parts(output.pbData, output.cbData as usize).to_vec();
        windows_sys::Win32::Foundation::LocalFree(output.pbData.cast());
        Ok(result)
    }
}

#[cfg(not(windows))]
fn crypt(_bytes: &mut [u8], _encrypt: bool) -> Result<Vec<u8>, String> {
    Err("加密登录状态仅支持 Windows".into())
}

fn storage_dir(app: &AppHandle) -> Result<PathBuf, String> {
    let path = app.path().app_local_data_dir().map_err(|e| e.to_string())?;
    fs::create_dir_all(&path).map_err(|e| e.to_string())?;
    Ok(path)
}

fn session_file(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(storage_dir(app)?.join("operator-session.json"))
}

fn preferences_file(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(storage_dir(app)?.join("operator-preferences.json"))
}

fn to_hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

fn from_hex(value: &str) -> Result<Vec<u8>, String> {
    if value.len() % 2 != 0 || !value.is_ascii() { return Err("保存的登录状态无效".into()); }
    (0..value.len()).step_by(2).map(|index| u8::from_str_radix(&value[index..index + 2], 16)
        .map_err(|_| "保存的登录状态无效".to_string())).collect()
}

#[tauri::command]
pub fn operator_save_session(app: AppHandle, base_url: String, refresh_token: String) -> Result<(), String> {
    if !matches!(base_url.as_str(), minimax_cloud_transport::PUBLIC_BASE_URL | "http://127.0.0.1:8787")
        || refresh_token.len() < 32 || refresh_token.len() > 512 {
        return Err("登录状态格式无效".into());
    }
    let mut plaintext = json!({"base_url": base_url, "refresh_token": refresh_token}).to_string().into_bytes();
    let protected = to_hex(&crypt(&mut plaintext, true)?);
    let path = session_file(&app)?;
    let temporary = path.with_extension("json.tmp");
    fs::write(&temporary, json!({"encrypted": protected}).to_string()).map_err(|e| e.to_string())?;
    fs::rename(temporary, path).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn operator_load_session(app: AppHandle) -> Result<Option<Value>, String> {
    let path = session_file(&app)?;
    if !path.is_file() { return Ok(None); }
    let stored: Value = serde_json::from_slice(&fs::read(path).map_err(|e| e.to_string())?)
        .map_err(|_| "保存的登录状态无效".to_string())?;
    let ciphertext = stored["encrypted"].as_str().ok_or("保存的登录状态无效")?;
    let mut bytes = from_hex(ciphertext)?;
    let plaintext = crypt(&mut bytes, false)?;
    let mut session: Value = serde_json::from_slice(&plaintext).map_err(|_| "保存的登录状态无效".to_string())?;
    if !session["base_url"].is_string() || !session["refresh_token"].is_string() {
        return Err("保存的登录状态无效".into());
    }
    session["base_url"] = json!(minimax_cloud_transport::PUBLIC_BASE_URL);
    Ok(Some(session))
}

#[tauri::command]
pub fn operator_clear_session(app: AppHandle) -> Result<(), String> {
    let path = session_file(&app)?;
    if path.exists() { fs::remove_file(path).map_err(|e| e.to_string())?; }
    Ok(())
}

pub fn close_behavior(app: &AppHandle) -> String {
    let Ok(path) = preferences_file(app) else { return "tray".into(); };
    let Ok(data) = fs::read(path) else { return "tray".into(); };
    let Ok(value) = serde_json::from_slice::<Value>(&data) else { return "tray".into(); };
    match value["close_behavior"].as_str() {
        Some("taskbar") => "taskbar".into(),
        Some("quit") => "quit".into(),
        _ => "tray".into(),
    }
}

#[tauri::command]
pub fn operator_get_close_behavior(app: AppHandle) -> String {
    close_behavior(&app)
}

#[tauri::command]
pub fn operator_set_close_behavior(app: AppHandle, value: String) -> Result<String, String> {
    if !matches!(value.as_str(), "tray" | "taskbar" | "quit") { return Err("未知关闭行为".into()); }
    let path = preferences_file(&app)?;
    let temporary = path.with_extension("json.tmp");
    fs::write(&temporary, json!({"close_behavior": value}).to_string()).map_err(|e| e.to_string())?;
    fs::rename(temporary, path).map_err(|e| e.to_string())?;
    Ok(value)
}

#[cfg(test)]
mod tests {
    use super::{crypt, from_hex, to_hex};

    #[test]
    fn dpapi_roundtrip_does_not_save_plaintext() {
        let mut secret = b"test-only-refresh-token".to_vec();
        let protected = crypt(&mut secret, true).unwrap();
        assert!(!protected.windows(secret.len()).any(|window| window == secret));
        let encoded = to_hex(&protected);
        assert_eq!(from_hex(&encoded).unwrap(), protected);
        assert_eq!(crypt(&mut protected.clone(), false).unwrap(), secret);
        assert!(from_hex("invalid").is_err());
    }
}
