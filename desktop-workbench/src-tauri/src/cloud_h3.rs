use base64::Engine;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{fs, io::{Read, Write}, path::{Path, PathBuf}, process::Command, time::{Duration, SystemTime, UNIX_EPOCH}};

const BASE: &str = "https://cp.compshare.cn/minimax/v2";
const VIDEO_MAX_BYTES: u64 = 50 * 1024 * 1024;
const RESULT_VIDEO_MAX_BYTES: u64 = 2 * 1024 * 1024 * 1024;

fn download_video_with_agent(agent: &ureq::Agent, url: &str, output: &Path) -> Result<(), String> {
    let response = agent.get(url).call().map_err(|_| "下载云端视频失败".to_string())?;
    let nonce = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|e| e.to_string())?.as_nanos();
    let temp = output.with_extension(format!("mp4.{nonce}.tmp"));
    let result = (|| -> Result<(), String> {
        let mut source = response.into_reader();
        let mut file = fs::File::create(&temp).map_err(|e| format!("创建视频文件失败：{e}"))?;
        let mut buffer = [0u8; 1024 * 1024];
        let mut size = 0u64;
        loop {
            let count = source.read(&mut buffer).map_err(|e| format!("读取视频失败：{e}"))?;
            if count == 0 { break; }
            size += count as u64;
            if size > RESULT_VIDEO_MAX_BYTES { return Err("云端视频超过下载上限".into()); }
            file.write_all(&buffer[..count]).map_err(|e| format!("写入视频失败：{e}"))?;
        }
        drop(file);
        let mut header = [0u8; 12];
        fs::File::open(&temp).map_err(|e| e.to_string())?.read_exact(&mut header)
            .map_err(|_| "云端视频不完整".to_string())?;
        if &header[4..8] != b"ftyp" { return Err("云端返回内容不是 MP4 视频".into()); }
        fs::rename(&temp, output).map_err(|e| format!("保存视频失败：{e}"))
    })();
    if result.is_err() { let _ = fs::remove_file(&temp); }
    result
}

pub(crate) fn ffmpeg_path(root: &std::path::Path) -> PathBuf {
    let direct = root.join("runtime/ffmpeg/ffmpeg.exe");
    if direct.is_file() { return direct; }
    if let Ok(variants) = fs::read_dir(root.join("runtime/clone-depth")) {
        for variant in variants.flatten() {
            let bundled = variant.path().join("runtime/bin/ffmpeg.exe");
            if bundled.is_file() { return bundled; }
        }
    }
    PathBuf::from("ffmpeg")
}

#[tauri::command]
pub fn cloud_clone_capabilities() -> Value { json!({"native_materials":true}) }

#[tauri::command]
pub async fn cloud_h3_clip_video(data_url: String, start: f64, end: f64, max_bytes: Option<u64>) -> Result<Value, String> {
    if !start.is_finite() || !end.is_finite() || start < 0.0 || !(2.0..=15.001).contains(&(end-start)) {
        return Err("请选择 2–15 秒的视频区间".into());
    }
    tauri::async_runtime::spawn_blocking(move || transcode_video_budget(data_url, Some((start,end)),max_bytes.unwrap_or(VIDEO_MAX_BYTES)))
        .await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn cloud_h3_transcode_video(data_url: String, max_bytes: Option<u64>) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || transcode_video_budget(data_url,None,max_bytes.unwrap_or(VIDEO_MAX_BYTES)))
        .await.map_err(|e| e.to_string())?
}

#[cfg(test)]
fn transcode_video(data_url: String) -> Result<Value, String> {
    transcode_video_range(data_url, None)
}
#[cfg(test)]
fn transcode_video_range(data_url: String, range: Option<(f64,f64)>) -> Result<Value, String> {
    transcode_video_budget(data_url,range,VIDEO_MAX_BYTES)
}
fn transcode_video_budget(data_url: String, range: Option<(f64,f64)>, max_bytes: u64) -> Result<Value, String> {
    if !(256 * 1024..=VIDEO_MAX_BYTES).contains(&max_bytes) { return Err("参考视频容量预算无效，单文件最多 50 MiB".into()); }
    let (header, encoded) = data_url.split_once(',').ok_or("参考视频格式无效")?;
    if !header.starts_with("data:video/") || !header.ends_with(";base64") {
        return Err("参考视频需要 base64 Data URL".into());
    }
    if encoded.len() > 512 * 1024 * 1024 { return Err("参考视频过大，无法在工作台中转码".into()); }
    let source = base64::engine::general_purpose::STANDARD.decode(encoded)
        .map_err(|_| "参考视频编码无效".to_string())?;
    let root = super::project_root()?;
    let ffmpeg = ffmpeg_path(&root);
    let nonce = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|e| e.to_string())?.as_nanos();
    let folder = std::env::temp_dir().join(format!("minimax-cloud-video-{}-{nonce}", std::process::id()));
    fs::create_dir(&folder).map_err(|e| format!("创建转码目录失败：{e}"))?;
    let result = (|| {
        let input = folder.join("input.mp4");
        let output = folder.join("output.mp4");
        fs::write(&input, source).map_err(|e| format!("保存参考视频失败：{e}"))?;
        let ffprobe = ffmpeg.with_file_name(if cfg!(windows) {"ffprobe.exe"} else {"ffprobe"});
        let mut probe_command=Command::new(ffprobe);
        probe_command.args(["-v","error","-show_entries","format=duration:stream=codec_type","-of","json"]).arg(&input);
        #[cfg(windows)] {use std::os::windows::process::CommandExt;probe_command.creation_flags(0x08000000);}
        let probe=probe_command.output().map_err(|_| "无法读取参考视频信息，请检查 FFprobe 组件".to_string())?;
        if !probe.status.success() { return Err("无法读取参考视频时长".into()); }
        let info:Value=serde_json::from_slice(&probe.stdout).map_err(|_| "参考视频信息无效")?;
        let original_duration=info["format"]["duration"].as_str().and_then(|v|v.parse::<f64>().ok()).ok_or("参考视频时长无效")?;
        let duration=range.map(|(start,end)| (end.min(original_duration)-start).max(0.0)).unwrap_or(original_duration);
        if !duration.is_finite() || duration<=0.0 {return Err("参考视频区间无效".into());}
        let has_audio=info["streams"].as_array().is_some_and(|streams|streams.iter().any(|s|s["codec_type"]=="audio"));
        let scale="scale=w='if(gte(iw,ih),-2,max(2,trunc(min(720,iw)/2)*2))':h='if(gte(iw,ih),max(2,trunc(min(720,ih)/2)*2),-2)'";
        let make_command=|| {
            let mut command = Command::new(&ffmpeg);
            command.args(["-v", "error", "-y"]);
            if let Some((start,_)) = range { command.args(["-ss", &start.to_string()]); }
            command.arg("-i").arg(&input);
            if let Some((start,end)) = range { command.args(["-t", &(end-start).to_string()]); }
            command.args(["-map", "0:v:0", "-map", "0:a:0?",
                "-vf",scale,"-r","24","-c:v","libx264","-preset","slow","-pix_fmt","yuv420p","-map_metadata","-1"]);
            #[cfg(windows)] { use std::os::windows::process::CommandExt; command.creation_flags(0x08000000); }
            command
        };
        let run=|mut command:Command| -> Result<(),String> {
            let process = command.output().map_err(|e| format!("启动 ffmpeg 失败：{e}"))?;
            if !process.status.success() {
                return Err(format!("参考视频转码失败：{}", String::from_utf8_lossy(&process.stderr).chars().rev().take(1000).collect::<String>().chars().rev().collect::<String>()));
            }
            Ok(())
        };
        // 先保留近乎透明的视觉质量；只有超出预算才按时长计算双遍码率。
        let mut quality=make_command();
        quality.args(["-crf","17","-c:a","aac","-b:a","192k","-movflags","+faststart"]).arg(&output);
        run(quality)?;
        let mut strategy="crf17";
        if output.metadata().map_err(|e|e.to_string())?.len()>max_bytes {
            strategy="two_pass";
            let total_rate=((max_bytes.saturating_sub(64*1024)) as f64*8.0/duration*0.97) as u64;
            let audio_rate=if has_audio {if total_rate<500_000 {64_000} else {192_000}} else {0};
            let mut video_rate=total_rate.saturating_sub(audio_rate);
            if video_rate<100_000 {return Err("剩余容量不足以保留有效的视频质量，请减少其他参考素材".into());}
            let passlog=folder.join("encode-pass");
            for _ in 0..3 {
                let rate=video_rate.to_string();
                let mut first=make_command();
                first.args(["-b:v",&rate,"-pass","1","-passlogfile"]).arg(&passlog).args(["-an","-f","null",if cfg!(windows) {"NUL"} else {"/dev/null"}]);
                run(first)?;
                let mut second=make_command();
                second.args(["-b:v",&rate,"-pass","2","-passlogfile"]).arg(&passlog)
                    .args(["-c:a","aac","-b:a",&audio_rate.max(64_000).to_string(),"-movflags","+faststart"]).arg(&output);
                run(second)?;
                let actual=output.metadata().map_err(|e|e.to_string())?.len();
                if actual<=max_bytes {break;}
                video_rate=(video_rate as f64*max_bytes as f64/actual as f64*0.96) as u64;
            }
        }
        let bytes=fs::read(&output).map_err(|e|e.to_string())?;
        if bytes.is_empty() || bytes.len() as u64>max_bytes {return Err("参考视频无法压缩到本次请求的容量预算，请减少素材".into());}
        Ok(json!({"data_url":format!("data:video/mp4;base64,{}",base64::engine::general_purpose::STANDARD.encode(&bytes)),
            "size":bytes.len(),"max_bytes":max_bytes,"quality_strategy":strategy}))
    })();
    let _ = fs::remove_dir_all(folder);
    result
}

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
pub fn cloud_h3_identity() -> Value {
    api_key().map(|key|json!({"scope":format!("{:x}",Sha256::digest(key.as_bytes()))})).unwrap_or_else(|_|json!({"scope":""}))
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
    request_with_key(method,path,body,&api_key()?)
}
fn request_with_key(method: &str, path: &str, body: Option<Value>, key: &str) -> Result<Value, String> {
    if method == "POST" && path == "/video_generation" {
        validate_payload(body.as_ref().ok_or("缺少云端生成请求")?)?;
    }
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
            let detail = parsed.pointer("/error/message").or_else(|| parsed.get("Message")).or_else(||parsed.get("message")).or_else(||parsed.get("detail"))
                .and_then(Value::as_str).unwrap_or("请求失败");
            format!("优云智算 HTTP {code}：{detail}")
        }
        ureq::Error::Transport(_) => "无法连接优云智算，请检查网络连接".into(),
    })?;
    let data:Value=response.into_json().map_err(|_| "优云智算返回了无效 JSON".to_string())?;
    if data["type"]=="error" {return Err(data.pointer("/error/message").and_then(Value::as_str).unwrap_or("优云智算请求失败").to_string());}
    Ok(data)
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
pub async fn cloud_h3_submit(payload: Value, context: Option<Value>) -> Result<Value, String> {
    validate_payload(&payload)?;
    tauri::async_runtime::spawn_blocking(move || {
        let key=api_key()?;
        let scope=format!("{:x}",Sha256::digest(key.as_bytes()));
        if context.as_ref().and_then(|v|v["personalScope"].as_str()).is_some_and(|expected|expected!=scope) {
            return Err("优云 Key 已变化，请使用原 Key 重新检查提交任务".into());
        }
        let mut result = request_with_key("POST", "/video_generation", Some(payload.clone()), &key)?;
        result["personal_scope"]=json!(scope);
        if let Some(id) = result["task_id"].as_str().filter(|id| valid_id(id)) {
            let mut task = context.and_then(|v| v.as_object().cloned()).unwrap_or_default();
            task.insert("id".into(), json!(id)); task.insert("provider".into(),json!("personal"));
            task.insert("cloud".into(),json!(true));task.insert("personalScope".into(),json!(scope));task.insert("localReceipt".into(),json!(true)); task.insert("status".into(),json!("queued"));
            task.entry("created_at".to_string()).or_insert(json!(chrono::Utc::now().timestamp()));
            for field in ["resolution","ratio","duration"] { task.insert(field.into(),payload[field].clone()); }
            // 不记录密钥或大体积素材请求体。
            if let Err(error) = super::state_store::upsert_workbench_task("cloud-tasks".into(),Value::Object(task)) {
                let mut result = result.clone(); result["persistence_warning"] = json!(error); return Ok(result);
            }
        }
        Ok(result)
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn cloud_h3_history(page: Option<u32>) -> Result<Value, String> {
    let page = page.unwrap_or(1).max(1);
    tauri::async_runtime::spawn_blocking(move || request("GET", &format!("/query/video_generation?page_num={page}&page_size=100"), None))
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
            Some(name) if super::video_names::reusable_cloud_name(&name) => name,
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
            let mut header = [0u8; 12];
            fs::File::open(&output).map_err(|e| e.to_string())?.read_exact(&mut header)
                .map_err(|_| "已保存的视频文件不完整".to_string())?;
            if &header[4..8] != b"ftyp" { return Err("已保存的文件不是 MP4 视频".into()); }
            return record_saved_video(&task_id, &output);
        }
        let agent = ureq::AgentBuilder::new().timeout_read(Duration::from_secs(120)).build();
        download_video_with_agent(&agent, &url, &output)?;
        record_saved_video(&task_id, &output)
    }).await.map_err(|e| e.to_string())?
}

fn record_saved_video(id: &str, output: &Path) -> Result<String,String> {
    let path=output.to_string_lossy().to_string();
    super::state_store::upsert_workbench_task("cloud-tasks".into(),json!({"id":id,"localPath":path,"filename":output.file_name().unwrap().to_string_lossy()}))?;
    Ok(path)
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
    if !matches!(payload["duration"].as_u64(), Some(4..=30)) { return Err("云端时长须为 4–30 秒整数".into()); }
    if !["480P", "768P", "1080P", "2K", "4K"].contains(&payload["resolution"].as_str().unwrap_or("")) {
        return Err("云端分辨率无效".into());
    }
    if !["21:9", "16:9", "4:3", "1:1", "3:4", "9:16"].contains(&payload["ratio"].as_str().unwrap_or("")) {
        return Err("云端画幅比例无效".into());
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
    use std::{io::{Read, Write}, net::TcpListener, thread};

    fn fixture_server(body: &'static [u8]) -> (String, thread::JoinHandle<()>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}/result.mp4", listener.local_addr().unwrap());
        let worker = thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0u8; 1024];
            let _ = stream.read(&mut request).unwrap();
            let header = format!("HTTP/1.1 200 OK\r\nContent-Type: video/mp4\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len());
            stream.write_all(header.as_bytes()).unwrap();
            stream.write_all(body).unwrap();
        });
        (url, worker)
    }

    #[test]
    fn downloads_upstream_video_to_client_without_server_archive() {
        let fixture = include_bytes!("../../../tests/fixtures/mock-upstream-video.mp4");
        let (url, server) = fixture_server(fixture);
        let nonce = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let target = std::env::temp_dir().join(format!("minimax-direct-video-{}-{nonce}.mp4", std::process::id()));
        let agent = ureq::AgentBuilder::new().redirects(0).build();
        download_video_with_agent(&agent, &url, &target).unwrap();
        server.join().unwrap();
        assert_eq!(fs::read(&target).unwrap(), fixture);
        fs::remove_file(&target).unwrap();

        let (bad_url, bad_server) = fixture_server(b"not a video");
        assert!(download_video_with_agent(&agent, &bad_url, &target).is_err());
        bad_server.join().unwrap();
        assert!(!target.exists());
    }

    #[test]
    fn transcodes_reference_video_to_bounded_mp4() {
        let root = super::super::project_root().unwrap();
        let ffmpeg = ffmpeg_path(&root);
        let sample = std::env::temp_dir().join(format!("minimax-cloud-test-{}.mp4", std::process::id()));
        let status = Command::new(&ffmpeg).args(["-v", "error", "-y", "-f", "lavfi", "-i",
            "testsrc2=size=640x360:rate=24", "-t", "1", "-c:v", "libx264"])
            .arg(&sample).status().unwrap();
        assert!(status.success());
        let encoded = base64::engine::general_purpose::STANDARD.encode(fs::read(&sample).unwrap());
        let _ = fs::remove_file(sample);
        let result = transcode_video(format!("data:video/mp4;base64,{encoded}")).unwrap();
        assert!(result["size"].as_u64().unwrap() <= VIDEO_MAX_BYTES);
        assert!(result["data_url"].as_str().unwrap().starts_with("data:video/mp4;base64,"));
    }
    #[test]
    fn compresses_with_two_pass_when_quality_encode_exceeds_budget() {
        let root=super::super::project_root().unwrap();
        let encoded=base64::engine::general_purpose::STANDARD.encode(fs::read(root.join("prototypes/clone-center/assets/sample.mp4")).unwrap());
        let budget=256*1024;
        let result=transcode_video_budget(format!("data:video/mp4;base64,{encoded}"),Some((1.0,7.0)),budget).unwrap();
        assert_eq!(result["quality_strategy"],"two_pass");
        assert!(result["size"].as_u64().unwrap()<=budget);
        assert!(result["size"].as_u64().unwrap()>budget/2);
    }
    #[test]
    fn clips_cloud_reference_without_python() {
        let root = super::super::project_root().unwrap();
        let sample = root.join("prototypes/clone-center/assets/sample.mp4");
        let encoded = base64::engine::general_purpose::STANDARD.encode(fs::read(sample).unwrap());
        let result = transcode_video_range(format!("data:video/mp4;base64,{encoded}"),Some((1.0,3.0))).unwrap();
        let bytes = base64::engine::general_purpose::STANDARD.decode(result["data_url"].as_str().unwrap().split_once(',').unwrap().1).unwrap();
        let output = std::env::temp_dir().join(format!("minimax-cloud-clip-test-{}.mp4",std::process::id()));
        fs::write(&output,bytes).unwrap();
        let ffmpeg = ffmpeg_path(&root);
        let ffprobe = ffmpeg.with_file_name(if cfg!(windows) {"ffprobe.exe"} else {"ffprobe"});
        let probe = Command::new(ffprobe).args(["-v","error","-show_entries","format=duration","-of","default=nw=1:nk=1"]).arg(&output).output().unwrap();
        let _ = fs::remove_file(output);
        assert!(probe.status.success());
        let duration:f64=String::from_utf8_lossy(&probe.stdout).trim().parse().unwrap();
        assert!((duration-2.0).abs()<0.15,"{duration}");
    }
    #[test]
    fn validates_reference_payload() {
        let payload = json!({"model":"MiniMax-H3","duration":5,"resolution":"480P","ratio":"16:9","content":[{"type":"text","text":"hello"},{"type":"video_url","role":"reference_video","video_url":{"url":"data:video/mp4;base64,AAAA"}}]});
        assert!(validate_payload(&payload).is_ok());
        for (resolution, ratio, duration) in [("768P", "3:4", 7), ("1080P", "21:9", 4), ("2K", "9:16", 30), ("4K", "1:1", 15)] {
            let mut selected = payload.clone();
            selected["resolution"] = json!(resolution);
            selected["ratio"] = json!(ratio);
            selected["duration"] = json!(duration);
            assert!(validate_payload(&selected).is_ok());
        }
        let mut exact_limit = payload.clone();
        exact_limit["content"][0]["text"] = json!("字".repeat(7000));
        assert!(validate_payload(&exact_limit).is_ok());
        exact_limit["content"][0]["text"] = json!("字".repeat(7001));
        assert_eq!(validate_payload(&exact_limit), Err("提示词超过 7000 字符".into()));
        for (field, value) in [("resolution", json!("480p")), ("resolution", json!("8K")),
            ("duration", json!(3)), ("duration", json!(31)), ("duration", json!(5.5)), ("ratio", json!("2:3")),
            ("size", json!("2K"))] {
            let mut invalid = payload.clone();
            invalid[field] = value;
            let reason = validate_payload(&invalid).expect_err("unsafe specification must be rejected");
            assert_eq!(request("POST", "/video_generation", Some(invalid)), Err(reason), "{field}");
        }
    }
}
