use serde::Deserialize;
use serde_json::{json, Value};
use std::time::Duration;

fn crypt_key(bytes: &mut [u8], encrypt: bool) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Security::Cryptography::{CryptProtectData, CryptUnprotectData, CRYPT_INTEGER_BLOB, CRYPTPROTECT_UI_FORBIDDEN};
    let input = CRYPT_INTEGER_BLOB {cbData:bytes.len().try_into().map_err(|_| "API Key 过长")?, pbData:bytes.as_mut_ptr()};
    let mut output = CRYPT_INTEGER_BLOB {cbData:0, pbData:std::ptr::null_mut()};
    // DPAPI 输出由系统分配；复制后使用 LocalFree 释放，密文绑定当前 Windows 用户。
    unsafe {
        let ok = if encrypt { CryptProtectData(&input,std::ptr::null(),std::ptr::null(),std::ptr::null(),std::ptr::null(),CRYPTPROTECT_UI_FORBIDDEN,&mut output) }
        else { CryptUnprotectData(&input,std::ptr::null_mut(),std::ptr::null(),std::ptr::null(),std::ptr::null(),CRYPTPROTECT_UI_FORBIDDEN,&mut output) };
        if ok == 0 { return Err("无法使用当前 Windows 账户读取或保存 API Key，请重新填写".into()); }
        let result = std::slice::from_raw_parts(output.pbData,output.cbData as usize).to_vec();
        windows_sys::Win32::Foundation::LocalFree(output.pbData.cast());
        Ok(result)
    }
}

#[tauri::command]
pub fn protect_assistant_key(key: String) -> Result<String,String> {
    if key.is_empty() { return Ok(String::new()); }
    Ok(crypt_key(&mut key.into_bytes(),true)?.iter().map(|b|format!("{b:02x}")).collect())
}
#[tauri::command]
pub fn unprotect_assistant_key(encrypted: String) -> Result<String,String> {
    if encrypted.is_empty() { return Ok(String::new()); }
    if encrypted.len() % 2 != 0 || !encrypted.is_ascii() { return Err("API Key 密文无效".into()); }
    let mut bytes: Vec<u8> = (0..encrypted.len()).step_by(2).map(|i|u8::from_str_radix(&encrypted[i..i+2],16).map_err(|_| "API Key 密文无效".to_string())).collect::<Result<_,_>>()?;
    String::from_utf8(crypt_key(&mut bytes,false)?).map_err(|_| "API Key 密文无效".into())
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct OptimizeRequest {
    base_url: String,
    api_key: String,
    model: String,
    api_type: String,
    prompt: String,
    mode: String,
    duration: f64,
    assets: String,
}

fn extract_text(value: &Value, responses: bool) -> Result<String, String> {
    let text = if responses {
        value.get("output").and_then(Value::as_array).into_iter().flatten()
            .filter_map(|item| item.get("content").and_then(Value::as_array)).flatten()
            .filter(|item| item.get("type").and_then(Value::as_str) == Some("output_text"))
            .filter_map(|item| item.get("text").and_then(Value::as_str)).collect::<Vec<_>>().join("\n")
    } else {
        value.pointer("/choices/0/message/content").and_then(Value::as_str).unwrap_or("").to_string()
    };
    if text.trim().is_empty() { return Err("接口没有返回可用文本，原提示词已保留".into()); }
    Ok(text.trim().to_string())
}

fn optimize(request: OptimizeRequest) -> Result<String, String> {
    if request.prompt.trim().is_empty() || request.model.trim().is_empty() {
        return Err("请填写提示词并选择优化模型".into());
    }
    let base = super::normalize_openai_base_url(&request.base_url)?;
    let responses = request.api_type == "OpenAI Responses API";
    let guide = if request.mode == "references" { include_str!("../prompts/ref-cn.txt") } else { include_str!("../prompts/base-cn.txt") };
    let system = format!("你是 MiniMax H3 提示词编辑器。只输出最终英文结构化提示词，对话、歌词、画面文字保留原语言。保留用户意图与素材编号。不要虚构已看到参考文件；本次仅收到用户描述及素材清单。不要增加不存在的素材或声轨。遵循以下指南：\n{guide}");
    let input = format!("模式：{}\n时长：{} 秒\n素材清单（不是画面识别结果）：{}\n用户提示词：\n{}", request.mode, request.duration, request.assets, request.prompt);
    let body = if responses {
        json!({"model":request.model,"instructions":system,"input":input})
    } else {
        json!({"model":request.model,"messages":[{"role":"system","content":system},{"role":"user","content":input}]})
    };
    let agent = ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(10)).timeout_read(Duration::from_secs(120)).timeout_write(Duration::from_secs(30)).build();
    let endpoint = format!("{base}/{}", if responses { "responses" } else { "chat/completions" });
    let mut call = agent.post(&endpoint);
    if !request.api_key.trim().is_empty() { call = call.set("Authorization", &format!("Bearer {}", request.api_key.trim())); }
    let result = call.send_json(body).map_err(|error| match error {
        ureq::Error::Status(code, _) => format!("优化接口返回 HTTP {code}，请检查接口类型、模型与 API Key"),
        ureq::Error::Transport(_) => "优化接口连接失败或超时，原提示词已保留".to_string(),
    })?;
    let value: Value = result.into_json().map_err(|_| "优化接口返回了无效 JSON".to_string())?;
    extract_text(&value, responses)
}

#[tauri::command]
pub async fn optimize_assistant_prompt(request: OptimizeRequest) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || optimize(request)).await.map_err(|e| format!("优化任务异常：{e}"))?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn key_encryption_roundtrips_without_plaintext_storage() {
        let encrypted = protect_assistant_key("test-only-secret".into()).unwrap();
        assert!(!encrypted.contains("test-only-secret"));
        assert_eq!(unprotect_assistant_key(encrypted).unwrap(),"test-only-secret");
        assert!(unprotect_assistant_key("bad".into()).is_err());
    }
    #[test]
    fn extracts_both_protocols_and_rejects_empty_results() {
        assert_eq!(extract_text(&json!({"choices":[{"message":{"content":" hello "}}]}),false).unwrap(), "hello");
        assert_eq!(extract_text(&json!({"output":[{"type":"reasoning"},{"content":[{"type":"output_text","text":"one"},{"type":"output_text","text":"two"}]}]}),true).unwrap(), "one\ntwo");
        assert!(extract_text(&json!({"error":"failed"}),true).is_err());
    }
    #[test]
    fn optimization_sends_real_request_to_local_fixture() {
        use std::io::{Read, Write};
        let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address = server.local_addr().unwrap();
        let worker = std::thread::spawn(move || {
            let (mut stream, _) = server.accept().unwrap();
            stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
            let mut received = Vec::new(); let mut buf = [0u8;4096];
            loop {
                let count = stream.read(&mut buf).unwrap(); received.extend_from_slice(&buf[..count]);
                let text = String::from_utf8_lossy(&received);
                if let Some(end) = text.find("\r\n\r\n") {
                    let length: usize = text[..end].lines().find_map(|line| line.to_lowercase().strip_prefix("content-length:").map(|v|v.trim().parse().unwrap())).unwrap();
                    if received.len() >= end+4+length { break; }
                }
            }
            let text = String::from_utf8_lossy(&received);
            assert!(text.starts_with("POST /v1/chat/completions"));
            assert!(text.contains("integrated_multimodal_description"));
            let body = r#"{"choices":[{"message":{"content":"optimized"}}]}"#;
            write!(stream,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",body.len(),body).unwrap();
        });
        let output = optimize(OptimizeRequest {base_url:format!("http://{address}"), api_key:String::new(), model:"fixture".into(),api_type:"Chat".into(),prompt:"一只猫走过".into(),mode:"keyframes".into(),duration:3.0,assets:String::new()}).unwrap();
        assert_eq!(output,"optimized"); worker.join().unwrap();
    }
}
