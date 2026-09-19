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
pub struct AssistantImage {
    tag: String,
    name: String,
    data_url: String,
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
    #[serde(default)]
    images: Vec<AssistantImage>,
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

fn picture_mentioned(text: &str, number: usize) -> bool {
    let needle = format!("Picture {number}");
    text.match_indices(&needle).any(|(index, value)| text[index+value.len()..].chars().next().map(|c|!c.is_ascii_digit()).unwrap_or(true))
}

fn multimodal_body(request: &OptimizeRequest, responses: bool, system: &str, input: &str) -> Value {
    if responses {
        let mut content = vec![json!({"type":"input_text","text":input})];
        for image in &request.images {
            content.push(json!({"type":"input_text","text":format!("{}：{}。请先分析这张实际图片，再继续处理下一张。",image.tag,image.name)}));
            content.push(json!({"type":"input_image","image_url":image.data_url}));
        }
        json!({"model":request.model,"instructions":system,"input":[{"role":"user","content":content}]})
    } else {
        let mut content = vec![json!({"type":"text","text":input})];
        for image in &request.images {
            content.push(json!({"type":"text","text":format!("{}：{}。请先分析这张实际图片，再继续处理下一张。",image.tag,image.name)}));
            content.push(json!({"type":"image_url","image_url":{"url":image.data_url}}));
        }
        json!({"model":request.model,"messages":[{"role":"system","content":system},{"role":"user","content":content}]})
    }
}

fn optimize(request: OptimizeRequest) -> Result<String, String> {
    if request.model.trim().is_empty() { return Err("请选择优化模型".into()); }
    if request.prompt.trim().is_empty() && request.images.is_empty() { return Err("智能创作至少需要一张图片".into()); }
    if request.images.len() > 9 || request.images.iter().any(|image|!image.data_url.starts_with("data:image/") || !image.data_url.contains(";base64,")) {
        return Err("参考图片数据无效或超过 9 张，请重新选择".into());
    }
    let base = super::normalize_openai_base_url(&request.base_url)?;
    let responses = request.api_type == "OpenAI Responses API";
    let guide = if request.mode == "references" { include_str!("../prompts/ref-cn.txt") } else { include_str!("../prompts/base-cn.txt") };
    let creative = request.prompt.trim().is_empty();
    let task = if creative {
        "用户没有输入创意。按图片出现顺序逐张分析可见主体、动作状态、空间关系、光线和构图，推导自然的因果与过渡，创作一个连贯且有视觉亮点的短视频故事。不要把多张图写成互不相关的静态清单，也不要虚构图片无法支持的身份、对白或事实。"
    } else {
        "用户提示词是最高优先级的导演意图。先理解用户明确要求，再用图片中实际可见的信息补足主体外观、场景、动作衔接、镜头和声音；图片与用户意图有歧义时保留用户意图，不擅自改写核心剧情、对白或风格。"
    };
    let system = format!("你是 MiniMax H3 视频提示词导演与多模态图片分析器。{task} 图片按收到的顺序编号，每张图片都必须被实际分析并在最终结果中以对应的 <Picture N> 至少引用一次；不得遗漏、调换编号或声称看到了未提供的视频/音频内容。只输出最终可直接提交的英文结构化提示词，不要解释、标题或 Markdown 代码块；对白、歌词、画面文字保留原语言。素材文件名只是辅助信息，判断以实际图片为准。不要增加用户未要求且图片不能支持的品牌、真实人物身份、对白或声轨。遵循以下 H3 指南：\n{guide}");
    let prompt = if creative { "（空，由你根据图片序列智能创作）" } else { request.prompt.trim() };
    let input = format!("模式：{}\n目标时长：{} 秒\n素材清单：\n{}\n\n用户提示词：\n{}\n\n以下图片是本次提交的真实视觉输入，顺序与 Picture 编号严格一致。",request.mode,request.duration,request.assets,prompt);
    let body = multimodal_body(&request,responses,&system,&input);
    let agent = ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(10)).timeout_read(Duration::from_secs(120)).timeout_write(Duration::from_secs(30)).build();
    let endpoint = format!("{base}/{}",if responses {"responses"} else {"chat/completions"});
    let mut call = agent.post(&endpoint);
    if !request.api_key.trim().is_empty() { call = call.set("Authorization",&format!("Bearer {}",request.api_key.trim())); }
    let result = call.send_json(body).map_err(|error|match error {
        ureq::Error::Status(code,_) => format!("优化接口返回 HTTP {code}，请检查接口类型、模型与 API Key"),
        ureq::Error::Transport(_) => "优化接口连接失败或超时，原提示词已保留".to_string(),
    })?;
    let value: Value = result.into_json().map_err(|_|"优化接口返回了无效 JSON".to_string())?;
    let text = extract_text(&value,responses)?;
    let missing = (1..=request.images.len()).filter(|number|!picture_mentioned(&text,*number)).map(|number|format!("<Picture {number}>")).collect::<Vec<_>>();
    if !missing.is_empty() { return Err(format!("生成的提示词未覆盖全部参考图，缺少：{}。请重试，原提示词已保留",missing.join("、"))); }
    Ok(text)
}

#[tauri::command]
pub async fn optimize_assistant_prompt(request: OptimizeRequest) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move ||optimize(request)).await.map_err(|e|format!("优化任务异常：{e}"))?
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
        assert_eq!(extract_text(&json!({"choices":[{"message":{"content":" hello "}}]}),false).unwrap(),"hello");
        assert_eq!(extract_text(&json!({"output":[{"type":"reasoning"},{"content":[{"type":"output_text","text":"one"},{"type":"output_text","text":"two"}]}]}),true).unwrap(),"one\ntwo");
        assert!(extract_text(&json!({"error":"failed"}),true).is_err());
    }
    #[test]
    fn optimization_sends_real_request_to_local_fixture() {
        use std::io::{Read,Write};
        let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address = server.local_addr().unwrap();
        let worker = std::thread::spawn(move || {
            let (mut stream,_) = server.accept().unwrap();
            stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
            let mut received=Vec::new(); let mut buf=[0u8;4096];
            loop {
                let count=stream.read(&mut buf).unwrap(); received.extend_from_slice(&buf[..count]);
                let text=String::from_utf8_lossy(&received);
                if let Some(end)=text.find("\r\n\r\n") {
                    let length:usize=text[..end].lines().find_map(|line|line.to_lowercase().strip_prefix("content-length:").map(|v|v.trim().parse().unwrap())).unwrap();
                    if received.len()>=end+4+length { break; }
                }
            }
            let text=String::from_utf8_lossy(&received);
            assert!(text.starts_with("POST /v1/chat/completions"));
            assert!(text.contains("integrated_multimodal_description"));
            let body=r#"{"choices":[{"message":{"content":"optimized"}}]}"#;
            write!(stream,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",body.len(),body).unwrap();
        });
        let output=optimize(OptimizeRequest {base_url:format!("http://{address}"),api_key:String::new(),model:"fixture".into(),api_type:"Chat".into(),prompt:"一只猫走过".into(),mode:"keyframes".into(),duration:3.0,assets:String::new(),images:Vec::new()}).unwrap();
        assert_eq!(output,"optimized"); worker.join().unwrap();
    }
    #[test]
    fn builds_multimodal_payloads_for_both_protocols() {
        let request=OptimizeRequest {base_url:"http://localhost".into(),api_key:String::new(),model:"vision".into(),api_type:"Chat".into(),prompt:String::new(),mode:"references".into(),duration:5.0,assets:"<Picture 1>: one.jpg".into(),images:vec![AssistantImage {tag:"<Picture 1>".into(),name:"one.jpg".into(),data_url:"data:image/jpeg;base64,AAAA".into()}]};
        let chat=multimodal_body(&request,false,"system","input");
        assert_eq!(chat.pointer("/messages/1/content/2/type").and_then(Value::as_str),Some("image_url"));
        assert_eq!(chat.pointer("/messages/1/content/2/image_url/url").and_then(Value::as_str),Some("data:image/jpeg;base64,AAAA"));
        let responses=multimodal_body(&request,true,"system","input");
        assert_eq!(responses.pointer("/input/0/content/2/type").and_then(Value::as_str),Some("input_image"));
        assert!(picture_mentioned("uses <Picture 1>.",1));
        assert!(!picture_mentioned("uses <Picture 10>.",1));
    }
}
