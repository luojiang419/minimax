use std::{collections::HashMap, fs, time::{SystemTime, UNIX_EPOCH}};
use base64::Engine;

fn main() -> Result<(), String> {
    let key = std::env::var("MINIMAX_DEV_ACCESS_KEY").map_err(|_| "缺少开发访问口令".to_string())?;
    let ca = fs::read("desktop-workbench/src-tauri/certs/cloud-ca.der")
        .map_err(|e| format!("读取内置 CA 失败：{e}"))?;
    let response = minimax_cloud_transport::request("https://115.231.35.105:8443", &key,
        "GET", "/health", None, &HashMap::new(), "json", &ca)?;
    println!("status={} health={}", response["status"], response["body"]["status"]);
    let suffix = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|e| e.to_string())?.as_millis();
    let username = format!("rust-check-{suffix}");
    let register = serde_json::json!({"username":username,"email":format!("rust-{suffix}@example.com"),"password":"1234"}).to_string();
    let created = minimax_cloud_transport::request("https://115.231.35.105:8443", &key,
        "POST", "/auth/register", Some(&register), &HashMap::new(), "json", &ca)?;
    if created["status"] != 200 { return Err(format!("注册失败：{}", created["body"])); }
    let login = serde_json::json!({"username":username,"password":"1234"}).to_string();
    let logged = minimax_cloud_transport::request("https://115.231.35.105:8443", &key,
        "POST", "/auth/login", Some(&login), &HashMap::new(), "json", &ca)?;
    if logged["status"] != 200 { return Err(format!("登录失败：{}", logged["body"])); }
    let token = logged["body"]["access_token"].as_str().ok_or("登录未返回令牌")?;
    let headers = HashMap::from([("Authorization".to_string(), format!("Bearer {token}"))]);
    let wallet = minimax_cloud_transport::request("https://115.231.35.105:8443", &key,
        "GET", "/wallet", None, &headers, "json", &ca)?;
    if wallet["status"] != 200 { return Err(format!("钱包查询失败：{}", wallet["body"])); }
    println!("pinned register/login/wallet OK; available={}", wallet["body"]["available"]);
    let ticket_body = serde_json::json!({"subject":"专用证书联调"}).to_string();
    let ticket = minimax_cloud_transport::request("https://115.231.35.105:8443", &key,
        "POST", "/support/tickets", Some(&ticket_body), &headers, "json", &ca)?;
    if ticket["status"] != 200 { return Err(format!("创建客服会话失败：{}", ticket["body"])); }
    let ticket_id = ticket["body"]["id"].as_str().ok_or("缺少客服会话 ID")?;
    let png = fs::read("cloud-operator/src-tauri/icons/32x32.png").map_err(|e| e.to_string())?;
    let picture = format!("data:image/png;base64,{}", base64::engine::general_purpose::STANDARD.encode(png));
    let message_body = serde_json::json!({"text":"专用证书图片联调","image_data_url":picture}).to_string();
    let message = minimax_cloud_transport::request("https://115.231.35.105:8443", &key,
        "POST", &format!("/support/tickets/{ticket_id}/messages-json"), Some(&message_body), &headers, "json", &ca)?;
    if message["status"] != 200 { return Err(format!("发送截图失败：{}", message["body"])); }
    let message_id = message["body"]["id"].as_str().ok_or("缺少消息 ID")?;
    let downloaded = minimax_cloud_transport::request("https://115.231.35.105:8443", &key,
        "GET", &format!("/support/messages/{message_id}/image"), None, &headers, "base64", &ca)?;
    if downloaded["status"] != 200 { return Err(format!("读取截图失败：{}", downloaded["body"])); }
    println!("pinned support image OK; mime={}", downloaded["body"]["mime"]);
    Ok(())
}
