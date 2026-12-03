#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod assistant;
mod assistant_api;
mod batch_archive;
mod aux_runtime;
mod source_restore;
mod cloud_h3;
mod clone_comparison;
mod platform_session;
mod state_store;
mod cloud_scope;
mod remote_archive;
mod compute_nodes;
mod video_names;
mod video_index;
mod video_works;
mod image_works;
mod work_ratings;
mod external_models;
mod external_browser;
mod updater;
mod updater_session;
mod service_diagnostics;
mod service_upgrade;
mod canvas;
mod service_control;
mod lan_client;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{HashSet, VecDeque};
use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Emitter, Manager, WindowEvent,
};

const WEB_HOST: &str = "127.0.0.1";
static STOP_REQUESTS: service_control::StopRequests = service_control::StopRequests::new();
static SERVICE_EPOCH: AtomicU64 = AtomicU64::new(0);
static TRAY_STARTING: AtomicBool = AtomicBool::new(false);
fn runtime_port(key: &str, default: u16) -> u16 {
    project_root().ok().and_then(|root| fs::read(root.join("outputs/runtime/service-endpoints.json")).ok())
        .and_then(|bytes| serde_json::from_slice::<serde_json::Value>(&bytes).ok())
        .and_then(|value| value.get(key).and_then(serde_json::Value::as_u64))
        .and_then(|port| u16::try_from(port).ok()).filter(|port| *port > 0).unwrap_or(default)
}
fn web_port() -> u16 { runtime_port("web_port", 7860) }
fn comfy_port() -> u16 { runtime_port("comfy_port", 8188) }
fn web_url() -> String { format!("http://127.0.0.1:{}", web_port()) }
fn comfy_url() -> String { format!("http://127.0.0.1:{}", comfy_port()) }
const CLOSE_TO_TRAY: &str = "minimize_to_tray";
const CLOSE_AND_STOP: &str = "stop_service_and_exit";
const DOWNLOAD_MANUAL: &str = "manual";
const DOWNLOAD_QUICK: &str = "quick";
const LOCAL_WORK_VIDEO_SUFFIXES: [&str; 4] = ["mp4", "webm", "mov", "mkv"];
const WEBVIEW_CACHE_VERSION: &str = "workbench-0.4.205-archive-upscale-local-20261202";

struct ManagedService {
    child: Option<Child>,
    started_at_ms: Option<u128>,
    log_root: Option<PathBuf>,
}

struct TrayActions {
    stop: MenuItem<tauri::Wry>,
    quit: MenuItem<tauri::Wry>,
}

impl ManagedService {
    fn new() -> Self {
        Self {
            child: None,
            started_at_ms: None,
            log_root: None,
        }
    }
}

#[derive(Serialize)]
struct ServiceStatus {
    running: bool,
    backend_running: bool,
    managed: bool,
    pid: Option<u32>,
    started_at_ms: Option<u128>,
    web_url: String,
    log_path: String,
    message: String,
    api_status: Option<Value>,
}

#[derive(Serialize)]
struct CommandResult {
    ok: bool,
    message: String,
    status: ServiceStatus,
}

#[derive(Serialize)]
struct CacheBucket {
    id: String,
    label: String,
    path: String,
    description: String,
    size_bytes: u64,
    file_count: u64,
    clearable: bool,
}

#[derive(Serialize)]
struct CacheStatus {
    total_bytes: u64,
    clearable_bytes: u64,
    buckets: Vec<CacheBucket>,
}

#[derive(Serialize)]
struct CacheClearResult {
    ok: bool,
    message: String,
    freed_bytes: u64,
    status: CacheStatus,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct AssistantApiRequest {
    base_url: String,
    api_key: String,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct AssistantModelsResult {
    ok: bool,
    message: String,
    normalized_base_url: String,
    models: Vec<String>,
}

fn normalize_openai_base_url(raw: &str) -> Result<String, String> {
    assistant_api::normalize_base(raw)
}

fn request_assistant_models(request: AssistantApiRequest) -> Result<AssistantModelsResult, String> {
    let base_url = normalize_openai_base_url(&request.base_url)?;
    let endpoint = format!("{base_url}/models");
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(10))
        .timeout_read(Duration::from_secs(30))
        .build();
    let mut call = agent.get(&endpoint).set("Accept", "application/json");
    if !request.api_key.trim().is_empty() {
        call = call.set(
            "Authorization",
            &format!("Bearer {}", request.api_key.trim()),
        );
    }
    let response = call.call().map_err(|error| match error {
        ureq::Error::Status(code, response) => {
            let detail = response.into_string().unwrap_or_default();
            let message = serde_json::from_str::<Value>(&detail)
                .ok()
                .and_then(|value| {
                    value
                        .pointer("/error/message")
                        .and_then(Value::as_str)
                        .map(str::to_string)
                })
                .unwrap_or_else(|| format!("接口返回 HTTP {code}"));
            format!("连接失败：{message}")
        }
        ureq::Error::Transport(error) => format!("连接失败：{error}"),
    })?;
    let value: Value = response
        .into_json()
        .map_err(|error| format!("模型响应不是有效 JSON：{error}"))?;
    let mut models: Vec<String> = value
        .get("data")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
        .filter_map(|item| item.get("id").and_then(Value::as_str))
        .map(str::to_string)
        .collect();
    models.sort_unstable();
    models.dedup();
    let message = if models.is_empty() {
        "连接成功，但接口未返回模型"
    } else {
        "连接成功"
    };
    Ok(AssistantModelsResult {
        ok: true,
        message: message.to_string(),
        normalized_base_url: base_url,
        models,
    })
}

#[tauri::command]
async fn fetch_assistant_models(
    request: AssistantApiRequest,
) -> Result<AssistantModelsResult, String> {
    tauri::async_runtime::spawn_blocking(move || request_assistant_models(request))
        .await
        .map_err(|error| format!("模型请求异常结束：{error}"))?
}

#[tauri::command]
async fn test_assistant_connection(
    request: AssistantApiRequest,
) -> Result<AssistantModelsResult, String> {
    fetch_assistant_models(request).await
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct ExternalVideoRequest {
    endpoint: String,
    api_key: String,
    model: String,
    prompt: String,
    duration: f64,
    resolution: String,
}

#[derive(Serialize)]
struct ExternalVideoResult {
    message: String,
}

fn submit_external_video_request(request: ExternalVideoRequest) -> Result<ExternalVideoResult, String> {
    let mut endpoint = request.endpoint.trim().trim_end_matches('/').to_string();
    if endpoint.is_empty() || request.model.trim().is_empty() || request.prompt.trim().is_empty() {
        return Err("请填写外部视频 API 的创建接口、模型 ID 和分镜提示词".to_string());
    }
    if !endpoint.starts_with("http://") && !endpoint.starts_with("https://") {
        endpoint = format!("https://{endpoint}");
    }
    let body = serde_json::json!({
        "model": request.model,
        "prompt": request.prompt,
        "duration": request.duration,
        "seconds": request.duration,
        "size": request.resolution,
    });
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(10))
        .timeout_read(Duration::from_secs(90))
        .timeout_write(Duration::from_secs(30))
        .build();
    let mut call = agent.post(&endpoint).set("Accept", "application/json");
    if !request.api_key.trim().is_empty() {
        call = call.set("Authorization", &format!("Bearer {}", request.api_key.trim()));
    }
    let response = call.send_json(body).map_err(|error| match error {
        ureq::Error::Status(code, _) => format!("外部视频 API 返回 HTTP {code}"),
        ureq::Error::Transport(error) => format!("外部视频 API 连接失败：{error}"),
    })?;
    let value: Value = response.into_json().map_err(|_| "外部视频 API 返回了无效 JSON".to_string())?;
    let task_id = value.pointer("/id").or_else(|| value.pointer("/task_id")).or_else(|| value.pointer("/data/0/id")).and_then(Value::as_str);
    let video_url = value.pointer("/url").or_else(|| value.pointer("/video_url")).or_else(|| value.pointer("/data/0/url")).and_then(Value::as_str);
    let message = if let Some(url) = video_url {
        format!("外部视频已返回：{url}")
    } else if let Some(id) = task_id {
        format!("外部视频任务已提交：{id}")
    } else {
        "外部视频请求已提交，请在服务商控制台查看任务状态".to_string()
    };
    Ok(ExternalVideoResult { message })
}

#[tauri::command]
async fn submit_external_video(request: ExternalVideoRequest) -> Result<ExternalVideoResult, String> {
    tauri::async_runtime::spawn_blocking(move || submit_external_video_request(request))
        .await
        .map_err(|error| format!("外部视频请求异常结束：{error}"))?
}

#[derive(Clone, Deserialize, Serialize)]
#[serde(default)]
struct PanelSettings {
    generation_engine: String,
    compute_node_enabled: Option<bool>,
    compute_node_address: String,
    compute_nodes: Vec<compute_nodes::ComputeNode>,
    compute_nodes_configured: bool,
    cloud_clone_reference_type: String,
    workbench_reference_model: String,
    close_behavior: String,
    acceleration_mode: String,
    sage_attention_enabled: bool,
    default_steps: u32,
    preflight_enabled: bool,
    free_gpu_cache_after_task: bool,
    f11_fullscreen_enabled: bool,
    reduce_motion: bool,
    nsfw_enabled: bool,
    nsfw_profile: String,
    download_mode: String,
    download_directory: String,
    #[serde(alias = "vram_headroom_gb")]
    vram_reserve_gb: f64,
}

impl Default for PanelSettings {
    fn default() -> Self {
        Self {
            generation_engine: "local".to_string(),
            compute_node_enabled: None,
            compute_node_address: String::new(),
            compute_nodes: Vec::new(),
            compute_nodes_configured: false,
            cloud_clone_reference_type: "source".to_string(),
            workbench_reference_model: "fl2va".to_string(),
            close_behavior: CLOSE_TO_TRAY.to_string(),
            acceleration_mode: "sage_attention".to_string(),
            sage_attention_enabled: true,
            default_steps: 12,
            preflight_enabled: true,
            free_gpu_cache_after_task: false,
            f11_fullscreen_enabled: true,
            reduce_motion: false,
            nsfw_enabled: false,
            nsfw_profile: "aftermidnight".to_string(),
            download_mode: DOWNLOAD_MANUAL.to_string(),
            download_directory: String::new(),
            vram_reserve_gb: 0.0,
        }
    }
}

#[derive(Serialize)]
struct DownloadResult {
    saved: bool,
    path: String,
}

type ServiceState = Arc<Mutex<ManagedService>>;
type SettingsState = Mutex<PanelSettings>;

#[tauri::command]
async fn open_work_video_path(source_filename: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let name = Path::new(&source_filename).file_name().ok_or_else(|| "作品文件名无效".to_string())?;
        let path = work_source_path(&project_root()?, &name.to_string_lossy())?;
        if !path.is_file() { return Err("作品文件不存在".to_string()); }
        #[cfg(windows)] { reveal_work_video(&path)?; }
        #[cfg(not(windows))] { open_target(&path.parent().unwrap().to_string_lossy())?; }
        Ok(())
    }).await.map_err(|err| format!("打开作品目录异常结束：{err}"))?
}

#[tauri::command]
async fn pick_works_storage_directory(current_path: String, shared: bool) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let title = if shared { "选择网络共享文件夹" } else { "选择作品保存目录" };
        let mut dialog = rfd::FileDialog::new().set_title(title);
        if !current_path.is_empty() {
            dialog = dialog.set_directory(current_path);
        }
        dialog.pick_folder().map(|path| path.to_string_lossy().into_owned())
    })
    .await
    .map_err(|error| format!("选择作品文件夹失败：{error}"))
}

#[tauri::command]
async fn open_collaboration_path(path: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let target = PathBuf::from(path);
        if !target.is_absolute() { return Err("共享作品路径必须是本地绝对路径或 UNC 路径".to_string()); }
        if target.is_dir(){
            #[cfg(windows)] {use std::os::windows::process::CommandExt;Command::new("explorer.exe").arg(&target).creation_flags(0x08000000).spawn().map_err(|error|error.to_string())?;}
            #[cfg(not(windows))] {open_target(&target.to_string_lossy())?;}
            return Ok(());
        }
        if !target.is_file() { return Err("作品共享路径不可访问，请检查共享权限或网络驱动器".to_string()); }
        #[cfg(windows)] { reveal_work_video(&target)?; }
        #[cfg(not(windows))] { open_target(&target.parent().unwrap().to_string_lossy())?; }
        Ok(())
    }).await.map_err(|error| format!("打开共享作品目录失败：{error}"))?
}

#[tauri::command]
fn lan_device_identity() -> Result<Option<String>, String> {
    let path=project_root()?.join("config/lan-collaboration.json");
    if !path.is_file(){return Ok(None);}
    let value:Value=serde_json::from_slice(&fs::read(path).map_err(|error|error.to_string())?).map_err(|error|error.to_string())?;
    Ok(value["device_id"].as_str().map(str::to_string))
}

#[cfg(windows)]
fn reveal_work_video(path: &Path) -> Result<(), String> {
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::System::Com::{CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED};
    use windows_sys::Win32::UI::Shell::{
        ILClone, ILFindLastID, ILFree, ILRemoveLastID, SHOpenFolderAndSelectItems,
        SHParseDisplayName,
    };

    // canonicalize 返回的 \\?\ 文件系统路径不能直接交给 Shell 名称解析器。
    let canonical_path = display_install_path(fs::canonicalize(path)
        .map_err(|err| format!("解析作品视频路径失败：{err}"))?);
    let wide_path = canonical_path.as_os_str().encode_wide().chain(Some(0)).collect::<Vec<_>>();
    unsafe {
        let initialized = CoInitializeEx(std::ptr::null(), COINIT_APARTMENTTHREADED as u32);
        if initialized < 0 { return Err(format!("初始化文件管理器失败：{:#010x}", initialized as u32)); }

        let mut item = std::ptr::null_mut();
        let parsed = SHParseDisplayName(
            wide_path.as_ptr(), std::ptr::null_mut(), &mut item, 0, std::ptr::null_mut(),
        );
        if parsed < 0 || item.is_null() {
            CoUninitialize();
            return Err(format!("解析作品视频路径失败：{:#010x}", parsed as u32));
        }

        let parent = ILClone(item);
        if parent.is_null() || ILRemoveLastID(parent) == 0 {
            if !parent.is_null() { ILFree(parent); }
            ILFree(item);
            CoUninitialize();
            return Err("解析作品视频目录失败".to_string());
        }
        let children = [ILFindLastID(item) as *const _];
        let result = SHOpenFolderAndSelectItems(parent, 1, children.as_ptr(), 0);
        ILFree(parent);
        ILFree(item);
        CoUninitialize();
        if result < 0 { return Err(format!("打开视频目录失败：{:#010x}", result as u32)); }
    }
    Ok(())
}

#[cfg(all(test, windows))]
#[test]
#[ignore = "需要交互式 Windows 桌面，并打开资源管理器"]
fn verify_real_work_reveal() {
    let path = std::env::var_os("WORKBENCH_REVEAL_TEST_FILE").expect("指定真实验证文件");
    reveal_work_video(Path::new(&path)).unwrap();
}

#[cfg(all(test, windows))]
#[test]
fn shell_paths_use_drive_and_unc_syntax() {
    assert_eq!(display_install_path(PathBuf::from(r"\\?\G:\作品 空格\视频.mp4")), PathBuf::from(r"G:\作品 空格\视频.mp4"));
    assert_eq!(display_install_path(PathBuf::from(r"\\?\UNC\server\share\视频.mp4")), PathBuf::from(r"\\server\share\视频.mp4"));
}

#[cfg(test)]
fn local_work_items(root: &Path, offset: usize, limit: usize, order: &str, query: &str, media_type: &str, cloud_scope: &Value) -> Result<Value, String> {
    local_work_items_rated(root, offset, limit, order, query, media_type, cloud_scope, None)
}

fn local_work_items_rated(root: &Path, offset: usize, limit: usize, order: &str, query: &str, media_type: &str, cloud_scope: &Value, rating: Option<i32>) -> Result<Value, String> {
    if limit == 0 || limit > 200 { return Err("作品分页数量必须在 1 到 200 之间".to_string()); }
    if !matches!(order, "asc" | "desc") { return Err("作品排序只支持 asc 或 desc".to_string()); }
    if !matches!(media_type, "all" | "video" | "image" | "upscaled") { return Err("作品类型无效".into()); }
    if rating.is_some_and(|r| !(-1..=5).contains(&r)) { return Err("作品星级筛选无效".into()); }

    let output_dir = root.join("outputs").join("web");
    let mut metadata_by_filename = fs::read_to_string(root.join("outputs").join("works.json"))
        .ok().and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .and_then(|value| value.as_array().cloned()).unwrap_or_default().into_iter()
        .filter_map(|item| {
            let filename = item.get("filename")?.as_str()?.to_string();
            Path::new(&filename)
                .file_name()
                .and_then(|name| name.to_str())
                .map(|name| (name.to_string(), item))
        }).collect::<std::collections::HashMap<_, _>>();
    let mut cloud_tasks = fs::read_to_string(root.join("config/cloud-h3-tasks.json"))
        .ok().and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .and_then(|value| value.as_array().cloned()).unwrap_or_default();
    let remote_tasks = fs::read_to_string(root.join("config/remote-node-tasks.json"))
        .ok().and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .and_then(|v|v.as_array().cloned()).unwrap_or_default();
    cloud_tasks.extend(remote_tasks.iter().filter(|v|v["media_type"]!="image").cloned());
    for task in cloud_tasks {
        let Some(id) = task.get("id").and_then(Value::as_str) else { continue };
        let Some(filename) = task.get("filename").and_then(Value::as_str) else { continue };
        if Path::new(filename).file_name().and_then(|name| name.to_str()) != Some(filename) { continue; }
        let metadata = serde_json::json!({
            "id":id, "filename":filename, "prompt":task.get("prompt"),
            "userBrief":task.get("userBrief"), "promptPlan":task.get("promptPlan"),
            "resolution":task.get("resolution"), "duration":task.get("duration"),
            "mode":task.get("mode"), "created_at":task.get("created_at"),
            "provider":task.get("provider"),"ownerId":task.get("ownerId"),"personalScope":task.get("personalScope"),"localReceipt":task.get("localReceipt"),"requestId":task.get("requestId"),
            "cloud":task.get("cloud").and_then(Value::as_bool).unwrap_or(false), "engine":task.get("engine"), "sourceBase":task.get("sourceBase"), "remoteNode":task.get("remoteNode"), "archiveKey":task.get("archiveKey"),
            "source_name":task.get("source_name"),"source_code":task.get("source_code"),"source_node":task.get("source_node"),"source_filename":task.get("source_filename")
        });
        metadata_by_filename.insert(filename.to_string(), metadata);
    }
    let originals = metadata_by_filename.clone();
    for (filename, source) in originals {
        let Some(stem) = filename.strip_suffix(".mp4") else { continue };
        let variant_name = format!("{stem}-2x.mp4");
        let mut variant = source.as_object().cloned().unwrap_or_default();
        let source_id = source.get("id").and_then(Value::as_str).unwrap_or("");
        variant.insert("id".into(), Value::String(format!("{source_id}:2x")));
        variant.insert("sourceId".into(), Value::String(source_id.to_string()));
        variant.insert("isUpscaleVariant".into(), Value::Bool(true));
        variant.insert("filename".into(), Value::String(variant_name.clone()));
        metadata_by_filename.entry(variant_name).or_insert(Value::Object(variant));
    }
    let upscale_records = fs::read_to_string(root.join("config/workbench-upscales.json"))
        .ok().and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .and_then(|value| value.as_array().cloned()).unwrap_or_default();
    for record in upscale_records {
        if record["status"] != "done" { continue; }
        let Some(name) = record["name"].as_str() else { continue };
        if Path::new(name).file_name().and_then(|part| part.to_str()) != Some(name) { continue; }
        let Some(source_id) = record["sourceId"].as_str() else { continue };
        let source = metadata_by_filename.values().find(|value| value["id"].as_str() == Some(source_id));
        let Some(source) = source else { continue };
        let mut variant = source.as_object().cloned().unwrap_or_default();
        variant.insert("id".into(), Value::String(format!("{source_id}:2x")));
        variant.insert("sourceId".into(), Value::String(source_id.to_string()));
        variant.insert("isUpscaleVariant".into(), Value::Bool(true));
        variant.insert("filename".into(), Value::String(name.to_string()));
        metadata_by_filename.insert(name.to_string(), Value::Object(variant));
    }
    let query = query.trim().to_lowercase();
    let mut files = Vec::new();
    for (path,filename,modified_at) in if media_type == "image" { vec![] } else { video_index::files(&output_dir,false) } {
        if media_type == "upscaled" && !path.file_stem().and_then(|s| s.to_str()).is_some_and(video_names::is_upscaled_stem) { continue; }
        let metadata=metadata_by_filename.get(&filename);
        if !cloud_scope::visible(&metadata.cloned().unwrap_or_else(||serde_json::json!({"filename":filename})),cloud_scope){continue;}
        let prompt=metadata.and_then(|v|v.get("prompt")).and_then(Value::as_str).unwrap_or("");
        let brief=metadata.and_then(|v|v.get("user_brief").or_else(||v.get("userBrief"))).and_then(Value::as_str).unwrap_or("");
        let id=metadata.and_then(|v|v.get("id")).and_then(Value::as_str).unwrap_or("");
        if !query.is_empty() && !filename.to_lowercase().contains(&query) && !prompt.to_lowercase().contains(&query) && !brief.to_lowercase().contains(&query) && !id.to_lowercase().contains(&query) {continue}
        files.push((path,filename,modified_at));
    }
    let mut items = files.into_iter().map(|(path, filename, modified_at)| {
        let metadata = metadata_by_filename
            .get(&filename)
            .cloned()
            .unwrap_or_else(|| serde_json::json!({}));
        let mut item = metadata.as_object().cloned().unwrap_or_default();
        item.insert("isUpscaleVariant".into(), Value::Bool(path.file_stem().and_then(|s| s.to_str()).is_some_and(video_names::is_upscaled_stem)));
        item.insert("id".to_string(), item.get("id").cloned().unwrap_or_else(|| Value::String(format!("file:{filename}"))));
        item.insert("filename".to_string(), Value::String(filename));
        item.insert("output".to_string(), Value::String(format!("/outputs/{}", path.file_name().unwrap().to_string_lossy())));
        item.insert("localPath".to_string(), Value::String(path.to_string_lossy().to_string()));
        item.insert("offline".to_string(), Value::Bool(true));
        item.insert("media_type".to_string(), Value::String("video".into()));
        item.insert("sort_time".to_string(), serde_json::json!(modified_at));
        item.insert("thumbnail_version".to_string(), Value::String(modified_at.to_string()));
        item.entry("created_at".to_string()).or_insert_with(|| serde_json::json!(modified_at));
        Value::Object(item)
    }).collect::<Vec<_>>();
    if matches!(media_type, "all" | "image") && cloud_scope["engine"]!="platform_h3" {
        items.extend(remote_tasks.into_iter().filter(|v| v["media_type"]=="image"
            && v["localPath"].as_str().is_some_and(|p|Path::new(p).is_file())
            && (query.is_empty() || ["filename","prompt","id"].iter().any(|key|v[*key].as_str().unwrap_or("").to_lowercase().contains(&query)))));
        items.extend(image_works::items(&image_works::directory(&root))?.into_iter().filter(|item| {
            query.is_empty() || ["filename", "prompt", "id", "job_id"].iter().any(|key| item[*key].as_str().unwrap_or("").to_lowercase().contains(&query))
        }));
    }
    let ratings = work_ratings::snapshot(root)?;
    for item in &mut items {
        let value = ratings.get(item["filename"].as_str().unwrap_or("")).copied().unwrap_or(0);
        item["rating"] = serde_json::json!(value);
    }
    if let Some(filter) = rating { items.retain(|item| { let value=item["rating"].as_i64().unwrap_or(0); if filter == -1 { value > 0 } else { value == filter as i64 } }); }
    items.sort_by(|left, right| {
        let timestamp = |item: &Value| item["sort_time"].as_f64().or_else(|| item["created_at"].as_f64()).unwrap_or(0.0);
        let comparison = timestamp(left).partial_cmp(&timestamp(right)).unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| left["filename"].as_str().unwrap_or("").to_lowercase().cmp(&right["filename"].as_str().unwrap_or("").to_lowercase()));
        if order == "desc" { comparison.reverse() } else { comparison }
    });
    let total = items.len();
    let items = items.into_iter().skip(offset).take(limit).map(|mut item| { item.as_object_mut().unwrap().remove("sort_time"); item }).collect::<Vec<_>>();
    Ok(serde_json::json!({"items": items, "total": total, "offset": offset, "limit": limit, "order": order}))
}

#[tauri::command]
async fn list_local_works(offset: usize, limit: usize, order: String, query: String, refresh: Option<bool>, media_type: Option<String>, cloud_scope: Option<Value>, rating: Option<i32>) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        if refresh.unwrap_or(false) { video_index::files(&project_root()?.join("outputs/web"),true); }
        local_work_items_rated(&project_root()?, offset, limit, &order, &query, media_type.as_deref().unwrap_or("video"), &cloud_scope.unwrap_or(Value::Null), rating)
    })
        .await.map_err(|err| format!("读取本地作品异常结束：{err}"))?
}

#[tauri::command]
async fn persist_work_ratings(filenames: Vec<String>, rating: u8) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || work_ratings::save(&project_root()?, &filenames, rating))
        .await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn delete_local_image_work(image_id: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || image_works::delete(&image_works::directory(&project_root()?), &image_id))
        .await.map_err(|err| err.to_string())?
}

#[tauri::command]
async fn delete_local_video_work(filename: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || video_works::delete_local(&project_root()?, &filename))
        .await.map_err(|err| format!("删除本地视频异常结束：{err}"))?
}

#[tauri::command]
async fn start_service(
    app: tauri::AppHandle,
    state: tauri::State<'_, ServiceState>,
) -> Result<CommandResult, String> {
    let state = Arc::clone(state.inner());
    let result = tauri::async_runtime::spawn_blocking(move || start_service_blocking(&state))
        .await
        .map_err(|err| format!("启动任务异常结束：{err}"))??;
    load_live_clone_center(&app);
    Ok(result)
}

fn load_live_clone_center(app: &tauri::AppHandle) {
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    // 服务恢复只同步连接状态，保留静态功能页及尚未提交的草稿。
    let _ = window.eval("window.dispatchEvent(new Event('workbench-service-changed'));");
}

fn start_service_blocking(
    state: &ServiceState,
) -> Result<CommandResult, String> {
    if STOP_REQUESTS.busy() { return Err("正在停止服务，请稍后再启动".into()); }
    let epoch = SERVICE_EPOCH.load(Ordering::SeqCst);
    let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
    reap_finished_child(&mut service);

    let root = project_root()?;
    if service_upgrade::recover(&root, env!("CARGO_PKG_VERSION"))? {
        reap_finished_child(&mut service);
        service_diagnostics::record(&root, "upgrade_services_recovered", serde_json::json!({"version": env!("CARGO_PKG_VERSION")}));
    }
    if SERVICE_EPOCH.load(Ordering::SeqCst) != epoch { return Err("启动已被停止或退出请求取消".into()); }
    if service.child.is_none() && !tcp_ready() {
        let root = project_root()?;
        let bundled_python = root.join("runtime").join("python").join("python.exe");
        let python = if bundled_python.is_file() {
            bundled_python
        } else {
            root.join(".venv").join("Scripts").join("python.exe")
        };
        if !python.is_file() {
            return Err(format!(
                "未找到 Python：{}，安装版请重新安装；开发版请运行 scripts\\prepare_env.ps1",
                python.display()
            ));
        }

        let log_path = service_log_path(&root);
        if let Some(parent) = log_path.parent() {
            fs::create_dir_all(parent).map_err(|err| format!("创建日志目录失败：{err}"))?;
        }
        let log = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&log_path)
            .map_err(|err| format!("打开服务日志失败：{err}"))?;
        let log_err = log
            .try_clone()
            .map_err(|err| format!("复制服务日志句柄失败：{err}"))?;

        let mut command = Command::new(python);
        let tools_dir = root.join("runtime").join("ffmpeg");
        if tools_dir.is_dir() {
            let mut paths = vec![tools_dir];
            paths.extend(std::env::split_paths(
                &std::env::var_os("PATH").unwrap_or_default(),
            ));
            let path = std::env::join_paths(paths)
                .map_err(|err| format!("配置内置工具路径失败：{err}"))?;
            command.env("PATH", path);
        }
        command
            .arg("-u")
            .args(["-X", "faulthandler"])
            .arg("-m")
            .arg("app.server")
            .current_dir(&root)
            .env_remove("PYTHONHOME")
            .env_remove("PYTHONPATH")
            .env("PYTHONNOUSERSITE", "1")
            .env("MINIMAX_WEB_HOST", "0.0.0.0")
            .env_remove("HTTP_PROXY")
            .env_remove("HTTPS_PROXY")
            .env_remove("ALL_PROXY")
            .env_remove("http_proxy")
            .env_remove("https_proxy")
            .env_remove("all_proxy")
            .env("HF_ENDPOINT", "https://hf-mirror.com")
            .env("PIP_INDEX_URL", "https://pypi.tuna.tsinghua.edu.cn/simple")
            .stdin(Stdio::null())
            .stdout(Stdio::from(log))
            .stderr(Stdio::from(log_err));

        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000);
        }

        let child = command
            .spawn()
            .map_err(|err| format!("启动 MiniMax H3 Web 服务失败：{err}"))?;
        service.started_at_ms = Some(now_ms());
        service.log_root = Some(root.clone());
        service_diagnostics::record(&root, "service_started", serde_json::json!({
            "pid": child.id(), "source": "desktop.start_service", "started_at_ms": service.started_at_ms,
        }));
        service.child = Some(child);
        if SERVICE_EPOCH.load(Ordering::SeqCst) != epoch {
            stop_managed_service(&mut service, "startup.cancelled");
            return Err("启动已被停止或退出请求取消".into());
        }
    }
    drop(service);

    wait_for_web_ready(Duration::from_secs(30), epoch)?;
    let backend_message = "ComfyUI 将在首次生成时按需启动";

    let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
    reap_finished_child(&mut service);
    Ok(CommandResult {
        ok: true,
        message: format!("MiniMax H3 Web 已运行；{backend_message}"),
        status: build_status(&mut service),
    })
}

#[tauri::command]
async fn stop_service(state: tauri::State<'_, ServiceState>) -> Result<CommandResult, String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || stop_service_blocking(&state))
        .await
        .map_err(|err| format!("停止任务异常结束：{err}"))?
}

fn stop_service_blocking(state: &ServiceState) -> Result<CommandResult, String> {
    let stopped_pids = stop_all_services(state, "desktop.stop_service")?;
    let message = if stopped_pids.is_empty() {
        "服务未运行".to_string()
    } else {
        format!(
            "已停止服务进程：{}",
            stopped_pids
                .iter()
                .map(u32::to_string)
                .collect::<Vec<_>>()
                .join("、")
        )
    };

    Ok(CommandResult {
        ok: true,
        message,
        status: service_status_snapshot(state)?,
    })
}

#[tauri::command]
async fn restart_service(
    state: tauri::State<'_, ServiceState>,
) -> Result<CommandResult, String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        stop_all_services(&state, "desktop.restart_service")?;
        start_service_blocking(&state)
    })
    .await
    .map_err(|err| format!("重启任务异常结束：{err}"))?
}

#[tauri::command]
fn service_endpoint() -> Value {
    // 地址发现只读当前端口文件；图片读取不应等待端口归属和后端进程诊断。
    serde_json::json!({"web_url": web_url()})
}

#[tauri::command]
async fn service_status(state: tauri::State<'_, ServiceState>) -> Result<ServiceStatus, String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        service_status_snapshot(&state)
    })
    .await
    .map_err(|err| format!("读取服务状态异常结束：{err}"))?
}

#[tauri::command]
async fn system_resources() -> Result<Option<Value>, String> {
    tauri::async_runtime::spawn_blocking(system_resources_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn system_resources_blocking() -> Result<Option<Value>, String> {
    Ok(get_json("/api/resources", Duration::from_secs(2)))
}

#[tauri::command]
async fn api_status() -> Result<Option<Value>, String> {
    tauri::async_runtime::spawn_blocking(api_status_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn api_status_blocking() -> Result<Option<Value>, String> {
    Ok(get_json("/api/status", Duration::from_secs(10)))
}

#[tauri::command]
async fn free_backend_cache() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(free_backend_cache_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn free_backend_cache_blocking() -> Result<Value, String> {
    post_json("/api/comfy/free", "{}")
}

#[tauri::command]
async fn request_comfy_start() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(|| post_json("/api/comfy/start", "{}"))
        .await
        .map_err(|err| format!("后端启动请求异常结束：{err}"))?
}

#[tauri::command]
async fn request_comfy_restart() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(|| post_json("/api/comfy/restart", "{}"))
        .await
        .map_err(|err| format!("后端重启请求异常结束：{err}"))?
}

#[tauri::command]
async fn reference_image_cache_status() -> Result<CacheStatus, String> {
    tauri::async_runtime::spawn_blocking(reference_image_cache_status_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn reference_image_cache_status_blocking() -> Result<CacheStatus, String> {
    build_cache_status()
}

#[tauri::command]
async fn clear_reference_image_cache() -> Result<CacheClearResult, String> {
    tauri::async_runtime::spawn_blocking(clear_reference_image_cache_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn clear_reference_image_cache_blocking() -> Result<CacheClearResult, String> {
    let before = build_cache_status()?;
    let root = project_root()?;

    clear_stale_reference_images(&root)?;

    let after = build_cache_status()?;
    let freed_bytes = before.clearable_bytes.saturating_sub(after.clearable_bytes);
    Ok(CacheClearResult {
        ok: true,
        message: format!("已清理可再生缓存，释放 {}", format_bytes(freed_bytes)),
        freed_bytes,
        status: after,
    })
}

#[tauri::command]
async fn open_workbench() -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(|| open_target(&web_url()))
        .await
        .map_err(|err| format!("打开 Web 工作台异常结束：{err}"))?
}
#[tauri::command]
async fn open_canvas(settings: tauri::State<'_, SettingsState>) -> Result<(), String> {
    let acceleration_mode = settings.lock()
        .map_err(|_| "设置状态锁定失败".to_string())?.acceleration_mode.clone();
    tauri::async_runtime::spawn_blocking(move || {
        // 打开页面是只读操作，不等待 PowerShell/CIM 的进程归属诊断。
        if !port_ready(web_port()) {
            return Err("Web 服务尚未运行，请先点击“启动”后再打开画布".to_string());
        }
        canvas::ensure_backend(
            || port_ready(comfy_port()),
            || {
                let result = post_json("/api/comfy/start", "{}")?;
                if result.get("ok").and_then(Value::as_bool) == Some(false) {
                    return Err(result.get("message").and_then(Value::as_str)
                        .unwrap_or("ComfyUI 启动请求失败，请查看服务日志").to_string());
                }
                Ok(())
            },
            Duration::from_secs(180),
        )?;
        open_target(&canvas_url(&acceleration_mode))
    }).await.map_err(|err| format!("打开画布异常结束：{err}"))?
}

fn canvas_url(acceleration_mode: &str) -> String {
    let workflow = match acceleration_mode {
        "turbo_8step" => "turbo",
        "turbo_8step_sage" => "turbo_sage",
        "sage_attention" => "sage",
        _ => "standard",
    };
    format!("{}/?minimax_workflow={workflow}", comfy_url())
}

#[tauri::command]
async fn open_service_log() -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(open_service_log_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn open_service_log_blocking() -> Result<(), String> {
    let log_dir = project_root()?.join("logs");
    fs::create_dir_all(&log_dir).map_err(|err| format!("创建日志目录失败：{err}"))?;
    #[cfg(windows)]
    {
        let mut command = Command::new("explorer.exe");
        command.arg(&log_dir);
        set_no_window(&mut command);
        command.spawn().map_err(|err| format!("打开日志文件夹失败：{err}"))?;
        return Ok(());
    }
    #[cfg(not(windows))]
    {
        open_target(&log_dir.to_string_lossy())
    }
}

#[tauri::command]
async fn open_generated_directory() -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(open_generated_directory_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn open_generated_directory_blocking() -> Result<(), String> {
    let root = project_root()?;
    let output_dir = root.join("outputs").join("web");
    fs::create_dir_all(&output_dir).map_err(|err| format!("创建生成目录失败：{err}"))?;
    open_target(&output_dir.to_string_lossy())
}

#[tauri::command]
async fn open_data_directory() -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(open_data_directory_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn open_data_directory_blocking() -> Result<(), String> {
    let root = project_root()?;
    let output_dir = root.join("outputs");
    fs::create_dir_all(&output_dir).map_err(|err| format!("创建数据目录失败：{err}"))?;
    open_target(&output_dir.to_string_lossy())
}

#[tauri::command]
fn storage_paths() -> Result<Value, String> {
    let root = project_root()?;
    Ok(serde_json::json!({
        "output": root.join("outputs").join("web").to_string_lossy(),
        "database": root.join("outputs").join("jobs.sqlite3").to_string_lossy(),
    }))
}

#[tauri::command]
async fn copyable_addresses() -> Result<Vec<String>, String> {
    tauri::async_runtime::spawn_blocking(copyable_addresses_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn copyable_addresses_blocking() -> Result<Vec<String>, String> {
    let web_port = web_port();
    let mut addresses = vec![web_url()];
    let mut command = Command::new("ipconfig");
    set_no_window(&mut command);
    if let Ok(output) = command.output() {
        let text = String::from_utf8_lossy(&output.stdout);
        for line in text.lines() {
            if !line.contains("IPv4") {
                continue;
            }
            if let Some((_, value)) = line.split_once(':') {
                let ip = value.trim();
                if !ip.starts_with("127.") && !ip.starts_with("169.254.") && !ip.is_empty() {
                    addresses.push(format!("http://{ip}:{web_port}"));
                }
            }
        }
    }
    addresses.sort();
    addresses.dedup();
    Ok(addresses)
}

#[tauri::command]
fn get_panel_settings(settings: tauri::State<SettingsState>) -> Result<PanelSettings, String> {
    let mut settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?;
    if let Ok(root) = project_root() {
        if let Ok(text) = fs::read_to_string(settings_path(&root)) {
            if serde_json::from_str::<Value>(&text).is_ok() { *settings = load_settings(); }
        }
    }
    Ok(settings.clone())
}

#[tauri::command]
async fn start_aux_service(
    app: tauri::AppHandle,
    state: tauri::State<'_, ServiceState>,
) -> Result<CommandResult, String> {
    let state = Arc::clone(state.inner());
    let result = tauri::async_runtime::spawn_blocking(move || start_service_blocking(&state))
        .await.map_err(|error| format!("启动辅助服务异常结束：{error}"))??;
    load_live_clone_center(&app);
    Ok(result)
}

#[tauri::command]
fn delete_unified_work(filename: String) -> Result<(), String> {
    video_works::remove_unified(&project_root()?, &filename)
}

#[tauri::command]
fn set_generation_engine(engine: String, node_enabled: Option<bool>, node_address: Option<String>, settings: tauri::State<SettingsState>) -> Result<PanelSettings, String> {
    if !matches!(engine.as_str(), "local" | "compshare_h3" | "platform_h3") { return Err("生成引擎无效".into()); }
    if engine == "compshare_h3" && !cloud_h3::cloud_h3_configured() {
        return Err("请先在 AI 助手中配置优云智算 H3 API Key".into());
    }
    let enabled = node_enabled.unwrap_or(false) && engine == "local";
    if enabled {
        node_work_url(node_address.as_deref().ok_or("请输入算力节点地址")?, "/outputs/check.mp4")?;
    }
    update_settings(settings, |next| {
        next.generation_engine = engine;
        next.compute_node_enabled = Some(enabled);
        if let Some(address) = node_address { next.compute_node_address = address; }
    })
}

#[tauri::command]
fn set_cloud_clone_reference_type(reference_type: String, settings: tauri::State<SettingsState>) -> Result<PanelSettings, String> {
    if !matches!(reference_type.as_str(), "source" | "depth") {
        return Err("云端克隆视频参考类型无效".into());
    }
    update_settings(settings, |next| next.cloud_clone_reference_type = reference_type)
}

#[tauri::command]
fn set_workbench_reference_model(model: String, settings: tauri::State<SettingsState>) -> Result<PanelSettings, String> {
    if !matches!(model.as_str(), "fl2va" | "ref2va") {
        return Err("工作台多参考权重选项无效".into());
    }
    update_settings(settings, |next| next.workbench_reference_model = model)
}

#[tauri::command]
fn set_close_behavior(
    behavior: String,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    if behavior != CLOSE_TO_TRAY && behavior != CLOSE_AND_STOP {
        return Err("未知关闭行为".to_string());
    }

    let mut settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?;
    let mut next = settings.clone();
    next.close_behavior = behavior;
    save_settings(&next)?;
    *settings = next;
    Ok(settings.clone())
}

#[tauri::command]
fn set_sage_attention_enabled(
    enabled: bool,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    let mut settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?;
    let mut next = settings.clone();
    next.sage_attention_enabled = enabled;
    next.acceleration_mode = if enabled {
        "sage_attention".to_string()
    } else {
        "standard".to_string()
    };
    save_settings(&next)?;
    *settings = next;
    Ok(settings.clone())
}

#[tauri::command]
fn set_acceleration_mode(
    mode: String,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    if !valid_acceleration_mode(&mode) {
        return Err("未知生成加速方案".to_string());
    }

    let mut settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?;
    let mut next = settings.clone();
    next.acceleration_mode = mode.clone();
    next.sage_attention_enabled = mode == "sage_attention" || mode == "turbo_8step_sage";
    save_settings(&next)?;
    *settings = next;
    Ok(settings.clone())
}

#[tauri::command]
fn set_nsfw_enabled(
    enabled: bool,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    let mut settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?;
    let mut next = settings.clone();
    next.nsfw_enabled = enabled;
    save_settings(&next)?;
    *settings = next;
    Ok(settings.clone())
}

#[tauri::command]
fn set_nsfw_profile(
    profile: String,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    if !valid_nsfw_profile(&profile) {
        return Err("未知 NSFW 模型方案".to_string());
    }
    let mut settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?;
    let mut next = settings.clone();
    next.nsfw_profile = profile;
    save_settings(&next)?;
    *settings = next;
    Ok(settings.clone())
}

#[tauri::command]
fn set_vram_reserve(
    reserve_gb: f64,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    if !valid_vram_reserve(reserve_gb) {
        return Err("显存预留仅支持 0、1、2、3 或 4GB".to_string());
    }

    let mut settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?;
    let mut next = settings.clone();
    next.vram_reserve_gb = 0.0;
    save_settings(&next)?;
    *settings = next;
    Ok(settings.clone())
}

#[tauri::command]
fn set_default_steps(
    steps: u32,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    if steps < 4 {
        return Err("默认采样步数必须是不小于 4 的整数".to_string());
    }
    update_settings(settings, |next| next.default_steps = steps)
}

#[tauri::command]
fn set_preflight_enabled(
    enabled: bool,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    update_settings(settings, |next| next.preflight_enabled = enabled)
}

#[tauri::command]
fn set_free_gpu_cache_after_task(
    enabled: bool,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    update_settings(settings, |next| next.free_gpu_cache_after_task = enabled)
}

#[tauri::command]
fn set_f11_fullscreen_enabled(
    enabled: bool,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    update_settings(settings, |next| next.f11_fullscreen_enabled = enabled)
}

#[tauri::command]
fn set_reduce_motion(
    enabled: bool,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    update_settings(settings, |next| next.reduce_motion = enabled)
}

fn update_settings(
    settings: tauri::State<SettingsState>,
    update: impl FnOnce(&mut PanelSettings),
) -> Result<PanelSettings, String> {
    let mut settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?;
    let mut next = settings.clone();
    update(&mut next);
    save_settings(&next)?;
    *settings = next;
    Ok(settings.clone())
}

fn build_status(service: &mut ManagedService) -> ServiceStatus {
    let managed = service.child.is_some();
    let pid = service.child.as_ref().map(|child| child.id());
    let running = managed || port_ready(web_port());
    let root = project_root().unwrap_or_else(|_| PathBuf::from("."));
    let message = if managed {
        "服务由一体化工作台托管运行".to_string()
    } else if running {
        "本地服务已连接（由外部进程启动，可停止本项目服务）".to_string()
    } else {
        "服务未运行".to_string()
    };

    ServiceStatus {
        running,
        // 高频状态只读取监听状态；停止/重启仍在操作入口严格核验进程归属。
        backend_running: port_ready(comfy_port()),
        managed,
        pid,
        started_at_ms: service.started_at_ms,
        web_url: web_url(),
        log_path: service_log_path(&root).to_string_lossy().to_string(),
        message,
        api_status: None,
    }
}

fn service_status_snapshot(state: &ServiceState) -> Result<ServiceStatus, String> {
    match state.try_lock() {
        Ok(mut service) => { reap_finished_child(&mut service); Ok(build_status(&mut service)) },
        Err(std::sync::TryLockError::WouldBlock) => {
            let mut status = build_status(&mut ManagedService::new());
            status.message = "正在执行服务操作".into();
            Ok(status)
        },
        Err(_) => Err("服务状态锁定失败".into()),
    }
}

fn service_helper_json(arguments: &[&str], timeout: Duration) -> Result<Value, String> {
    let root = project_root()?;
    let python = service_upgrade::python(&root).ok_or("缺少本地服务控制所需的 Python")?;
    let helper = root.join("outputs/runtime/service-control/service_process.py");
    static HELPER_WRITE: Mutex<()> = Mutex::new(());
    {
        let _guard = HELPER_WRITE.lock().map_err(|_| "服务控制工具锁定失败")?;
        let source = include_bytes!("../../../app/service_process.py");
        if fs::read(&helper).ok().as_deref() != Some(source.as_slice()) {
            fs::create_dir_all(helper.parent().unwrap()).map_err(|e| e.to_string())?;
            fs::write(&helper, source).map_err(|e| e.to_string())?;
        }
    }
    let mut command = Command::new(python);
    command.arg("-I").arg(helper).args(arguments).current_dir(&root)
        .env_remove("PYTHONHOME").env_remove("PYTHONPATH");
    let output = service_control::output(&mut command, timeout)?;
    if !output.status.success() {
        return Err(format!("服务控制未完成：{}", String::from_utf8_lossy(&output.stderr).trim()));
    }
    serde_json::from_slice(&output.stdout).map_err(|e| format!("服务控制结果无效：{e}"))
}

fn stop_all_services(state: &ServiceState, source: &str) -> Result<Vec<u32>, String> {
    stop_services_for_root(state, source, &project_root()?)
}

fn stop_services_for_root(state: &ServiceState, source: &str, root: &Path) -> Result<Vec<u32>, String> {
    SERVICE_EPOCH.fetch_add(1, Ordering::SeqCst);
    service_diagnostics::record(&root, "stop_requested", serde_json::json!({"source": source}));
    // 独立扫描实际服务入口，不等待可能被启动/诊断占住的状态锁，也覆盖孤儿后端。
    let result = if service_upgrade::python(&project_root()?).is_some() {
        service_helper_json(&["--stop-services", &root.to_string_lossy()], Duration::from_secs(15))
    } else { Ok(serde_json::json!({"stopped":[],"remaining":[]})) };
    let result = result.map_err(|error| {
        service_diagnostics::record(&root, "service_stop_failed", serde_json::json!({"source":source,"error":error}));
        error
    })?;
    if result.get("remaining").and_then(Value::as_array).is_none_or(|pids| !pids.is_empty()) {
        return Err("本项目后台仍有进程未停止，请查看服务日志".into());
    }
    if let Ok(mut service) = state.try_lock() {
        let exit = service.child.as_mut().and_then(|child| child.try_wait().ok().flatten().map(|status| (child.id(),status)));
        if let Some((pid,status)) = exit {
            service_diagnostics::record(&root,"service_exit",service_diagnostics::exit_details(pid,status,service.started_at_ms,Some(source)));
            service.child = None;
            service.started_at_ms = None;
        }
    }
    let stopped: Vec<u32> = result.get("stopped").and_then(Value::as_array).into_iter().flatten()
        .filter_map(|pid| pid.as_u64().and_then(|pid| u32::try_from(pid).ok())).collect();
    service_diagnostics::record(&root,"service_stop_completed",serde_json::json!({"source":source,"stopped":stopped}));
    Ok(stopped)
}

fn stop_managed_service(service: &mut ManagedService, source: &str) -> Vec<u32> {
    reap_finished_child(service);
    if let Some(mut child) = service.child.take() {
        let pid = child.id();
        if let Some(root) = &service.log_root {
            service_diagnostics::record(root, "process_stop_requested", serde_json::json!({"pid": pid, "source": source, "method": "taskkill_tree"}));
        }
        if !kill_process_tree(pid) {
            let _ = child.kill();
        }
        let deadline = Instant::now() + Duration::from_secs(5);
        let status = loop {
            match child.try_wait() {
                Ok(Some(status)) => break Some(status),
                Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(10)),
                _ => break None,
            }
        };
        match status {
            Some(status) => if let Some(root) = &service.log_root {
                service_diagnostics::record(root, "service_exit", service_diagnostics::exit_details(pid, status, service.started_at_ms, Some(source)));
            },
            None => {
                if let Some(root) = &service.log_root {
                    service_diagnostics::record(root, "exit_observation_failed", serde_json::json!({"pid": pid, "error":"停止进程等待超时"}));
                }
                service.child = Some(child);
                return Vec::new();
            }
        }
        service.started_at_ms = None;
        return vec![pid];
    }
    Vec::new()
}



fn process_belongs_to_project(pid: u32, root: &Path) -> Result<bool, String> {
    process_working_directory_matches_project(pid, root)
}

fn process_working_directory_matches_project(pid: u32, root: &Path) -> Result<bool, String> {
    let snapshot = service_helper_json(&[&pid.to_string(), &root.to_string_lossy()], Duration::from_secs(3))?;
    Ok(snapshot.get("pid").and_then(Value::as_u64) == Some(pid as u64)
        && snapshot.get("matches").and_then(Value::as_bool) == Some(true))
}

#[cfg(test)]

fn command_matches_project(command_line: &str, root: &Path) -> bool {
    let command_line_lower = command_line.replace('/', "\\").to_lowercase();
    let root_lower = format!("{}\\", root.to_string_lossy().replace('/', "\\").trim_end_matches('\\').to_lowercase());
    command_line_lower.contains(&root_lower)
        && (command_line_lower.contains("app.server") || command_line_lower.contains("comfyui"))
}



fn wait_for_web_ready(timeout: Duration, epoch: u64) -> Result<(), String> {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if SERVICE_EPOCH.load(Ordering::SeqCst) != epoch { return Err("启动已被停止或退出请求取消".into()); }
        if tcp_ready() && get_json("/api/node-info", Duration::from_secs(1))
            .and_then(|v| v.get("api").and_then(serde_json::Value::as_str).map(str::to_owned))
            .as_deref() == Some("minimax-compute-node") { return Ok(()); }
        std::thread::sleep(Duration::from_millis(250));
    }
    Err("MiniMax H3 Web 服务启动超时，请查看工作台服务日志".to_string())
}

#[cfg(test)]
fn wait_for_port_ready(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if port_ready(port) {
            return true;
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    port_ready(port)
}

fn reap_finished_child(service: &mut ManagedService) {
    let exit = match service.child.as_mut() {
        Some(child) => child.try_wait().ok().flatten().map(|status| (child.id(), status)),
        None => None,
    };
    if let Some((pid, status)) = exit {
        if let Some(root) = &service.log_root {
            service_diagnostics::record(root, "service_exit", service_diagnostics::exit_details(pid, status, service.started_at_ms, None));
        }
        service.child = None;
        service.started_at_ms = None;
    }
}

fn monitor_service(state: ServiceState, app: AppHandle) {
    let _ = std::thread::Builder::new().name("service-exit-monitor".into()).spawn(move || loop {
        std::thread::sleep(Duration::from_secs(1));
        refresh_tray_service_action(&app, &state);
    });
}

fn tcp_ready() -> bool {
    let Ok(root) = project_root() else { return false; };
    project_port_ready(web_port(), &root)
}

fn project_port_ready(port: u16, root: &Path) -> bool {
    if !port_ready(port) { return false; }
    pids_listening_on_port(port).unwrap_or_default().into_iter()
        .any(|pid| process_belongs_to_project(pid, root).unwrap_or(false))
}

fn port_ready(port: u16) -> bool {
    let addr = format!("{WEB_HOST}:{port}");
    let Ok(mut addrs) = addr.to_socket_addrs() else {
        return false;
    };
    let Some(socket) = addrs.next() else {
        return false;
    };
    TcpStream::connect_timeout(&socket, Duration::from_millis(250)).is_ok()
}

#[cfg(windows)]
fn pids_listening_on_port(port: u16) -> Result<Vec<u32>, String> {
    let result = service_helper_json(&["--listening", &port.to_string()], Duration::from_secs(3))?;
    Ok(result.get("pids").and_then(Value::as_array).into_iter().flatten()
        .filter_map(|pid| pid.as_u64().and_then(|pid| u32::try_from(pid).ok())).collect())
}

#[cfg(not(windows))]
fn pids_listening_on_port(_port: u16) -> Result<Vec<u32>, String> {
    Ok(Vec::new())
}



#[cfg(windows)]
fn kill_process_tree(pid: u32) -> bool {
    let mut command = Command::new("taskkill");
    command.args(["/PID", &pid.to_string(), "/T", "/F"]);
    service_control::output(&mut command, Duration::from_secs(4)).is_ok_and(|output| output.status.success())
}

#[cfg(not(windows))]
fn kill_process_tree(_pid: u32) -> bool {
    false
}



#[cfg(windows)]
fn set_no_window(command: &mut Command) {
    use std::os::windows::process::CommandExt;
    command.creation_flags(0x08000000);
}

fn get_json(path: &str, timeout: Duration) -> Option<Value> {
    let web_port = web_port();
    let mut stream = TcpStream::connect((WEB_HOST, web_port)).ok()?;
    stream.set_read_timeout(Some(timeout)).ok()?;
    stream
        .set_write_timeout(Some(Duration::from_secs(2)))
        .ok()?;
    let request =
        format!("GET {path} HTTP/1.1\r\nHost: {WEB_HOST}:{web_port}\r\nConnection: close\r\n\r\n");
    stream.write_all(request.as_bytes()).ok()?;
    let mut response = String::new();
    stream.read_to_string(&mut response).ok()?;
    let (_, body) = response.split_once("\r\n\r\n")?;
    serde_json::from_str(body).ok()
}

fn post_json(path: &str, body: &str) -> Result<Value, String> {
    let web_port = web_port();
    let mut stream = TcpStream::connect((WEB_HOST, web_port))
        .map_err(|_| "Web 服务未运行，无法连接后端".to_string())?;
    stream
        .set_read_timeout(Some(Duration::from_secs(10)))
        .map_err(|err| format!("设置读取超时失败：{err}"))?;
    stream
        .set_write_timeout(Some(Duration::from_secs(5)))
        .map_err(|err| format!("设置写入超时失败：{err}"))?;
    let request = format!(
        "POST {path} HTTP/1.1\r\nHost: {WEB_HOST}:{web_port}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.as_bytes().len()
    );
    stream
        .write_all(request.as_bytes())
        .map_err(|err| format!("发送请求失败：{err}"))?;
    let mut response = String::new();
    stream
        .read_to_string(&mut response)
        .map_err(|err| format!("读取响应失败：{err}"))?;
    let (head, body) = response
        .split_once("\r\n\r\n")
        .ok_or_else(|| "Web 服务响应格式异常".to_string())?;
    let status_ok = head
        .lines()
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|code| code.parse::<u16>().ok())
        .is_some_and(|code| (200..300).contains(&code));
    if !status_ok {
        let detail = serde_json::from_str::<Value>(body)
            .ok()
            .and_then(|value| value.get("detail").cloned())
            .and_then(|value| value.as_str().map(str::to_string))
            .unwrap_or_else(|| body.trim().to_string());
        return Err(if detail.is_empty() {
            "释放后端缓存失败".to_string()
        } else {
            detail
        });
    }
    if body.trim().is_empty() {
        return Ok(serde_json::json!({"ok": true}));
    }
    serde_json::from_str(body).map_err(|err| format!("解析响应失败：{err}"))
}

fn build_cache_status() -> Result<CacheStatus, String> {
    let root = project_root()?;
    let referenced_refs = referenced_h3_refs(&root);
    let h3_refs = root
        .join("vendor")
        .join("ComfyUI")
        .join("input")
        .join("h3_refs");
    let (total_bytes, total_files) = directory_size(&h3_refs);
    let (clearable_bytes, clearable_files) = stale_h3_refs_size(&h3_refs, &referenced_refs);
    let buckets = vec![
        CacheBucket {
            id: "h3-refs-total".to_string(),
            label: "提交参考图片总量".to_string(),
            path: h3_refs.to_string_lossy().to_string(),
            description: "Web 上传和 API 提交的参考图片缓存，用于作品重新编辑时回填参考图。"
                .to_string(),
            size_bytes: total_bytes,
            file_count: total_files,
            clearable: false,
        },
        CacheBucket {
            id: "h3-refs-stale".to_string(),
            label: "可安全清理的未引用参考图".to_string(),
            path: h3_refs.to_string_lossy().to_string(),
            description:
                "没有被作品记录或当前队列引用的提交参考图片；清理后不影响已有作品视频和可回填作品。"
                    .to_string(),
            size_bytes: clearable_bytes,
            file_count: clearable_files,
            clearable: true,
        },
    ];
    Ok(CacheStatus {
        total_bytes,
        clearable_bytes,
        buckets,
    })
}

fn directory_size(path: &Path) -> (u64, u64) {
    if !path.exists() {
        return (0, 0);
    }
    let Ok(metadata) = fs::metadata(path) else {
        return (0, 0);
    };
    if metadata.is_file() {
        return (metadata.len(), 1);
    }

    let mut size = 0;
    let mut count = 0;
    let Ok(entries) = fs::read_dir(path) else {
        return (0, 0);
    };
    for entry in entries.flatten() {
        let (child_size, child_count) = directory_size(&entry.path());
        size += child_size;
        count += child_count;
    }
    (size, count)
}

fn stale_h3_refs_size(path: &Path, referenced_refs: &HashSet<String>) -> (u64, u64) {
    let mut size = 0;
    let mut count = 0;
    let Ok(entries) = fs::read_dir(path) else {
        return (0, 0);
    };
    for entry in entries.flatten() {
        let file_path = entry.path();
        if !file_path.is_file() || !is_supported_image_file(&file_path) {
            continue;
        }
        let Some(name) = file_path.file_name().and_then(|value| value.to_str()) else {
            continue;
        };
        let ref_name = format!("h3_refs/{name}");
        if referenced_refs.contains(&ref_name) {
            continue;
        }
        if let Ok(metadata) = entry.metadata() {
            size += metadata.len();
            count += 1;
        }
    }
    (size, count)
}

fn clear_stale_reference_images(root: &Path) -> Result<(), String> {
    let h3_refs = root
        .join("vendor")
        .join("ComfyUI")
        .join("input")
        .join("h3_refs");
    if !h3_refs.exists() {
        fs::create_dir_all(&h3_refs).map_err(|err| format!("创建参考图缓存目录失败：{err}"))?;
        return Ok(());
    }
    ensure_inside_project(&h3_refs, root)?;
    let referenced_refs = referenced_h3_refs(root);
    let entries = fs::read_dir(&h3_refs).map_err(|err| format!("读取参考图缓存失败：{err}"))?;
    for entry in entries {
        let entry = entry.map_err(|err| format!("读取参考图条目失败：{err}"))?;
        let target = entry.path();
        ensure_inside_project(&target, root)?;
        if !target.is_file() || !is_supported_image_file(&target) {
            continue;
        }
        let Some(name) = target.file_name().and_then(|value| value.to_str()) else {
            continue;
        };
        let ref_name = format!("h3_refs/{name}");
        if !referenced_refs.contains(&ref_name) {
            fs::remove_file(&target).map_err(|err| format!("删除未引用参考图失败：{err}"))?;
        }
    }
    Ok(())
}

fn referenced_h3_refs(root: &Path) -> HashSet<String> {
    let mut refs = HashSet::new();
    let works_path = root.join("outputs").join("works.json");
    if let Ok(text) = fs::read_to_string(works_path) {
        if let Ok(value) = serde_json::from_str::<Value>(&text) {
            collect_h3_refs(&value, &mut refs);
        }
    }
    if let Some(value) = get_json("/api/jobs", Duration::from_secs(2)) {
        collect_h3_refs(&value, &mut refs);
    }
    refs
}

fn collect_h3_refs(value: &Value, refs: &mut HashSet<String>) {
    match value {
        Value::String(text) => {
            let normalized = text.trim().replace('\\', "/");
            if normalized.starts_with("h3_refs/") && !normalized.contains("..") {
                refs.insert(normalized);
            }
        }
        Value::Array(items) => {
            for item in items {
                collect_h3_refs(item, refs);
            }
        }
        Value::Object(map) => {
            for value in map.values() {
                collect_h3_refs(value, refs);
            }
        }
        _ => {}
    }
}

fn is_supported_image_file(path: &Path) -> bool {
    path.extension()
        .and_then(|value| value.to_str())
        .map(|ext| {
            matches!(
                ext.to_ascii_lowercase().as_str(),
                "png" | "jpg" | "jpeg" | "webp"
            )
        })
        .unwrap_or(false)
}

fn ensure_inside_project(path: &Path, root: &Path) -> Result<(), String> {
    let root = root
        .canonicalize()
        .map_err(|err| format!("解析项目根目录失败：{err}"))?;
    let path = if path.exists() {
        path.canonicalize()
            .map_err(|err| format!("解析缓存路径失败：{err}"))?
    } else {
        path.parent()
            .ok_or_else(|| "缓存路径无效".to_string())?
            .canonicalize()
            .map_err(|err| format!("解析缓存父目录失败：{err}"))?
    };
    if path.starts_with(&root) {
        Ok(())
    } else {
        Err("拒绝清理项目目录之外的路径".to_string())
    }
}

fn format_bytes(bytes: u64) -> String {
    const UNITS: [&str; 5] = ["B", "KB", "MB", "GB", "TB"];
    let mut value = bytes as f64;
    let mut unit_index = 0;
    while value >= 1024.0 && unit_index < UNITS.len() - 1 {
        value /= 1024.0;
        unit_index += 1;
    }
    if unit_index == 0 {
        format!("{bytes} {}", UNITS[unit_index])
    } else {
        format!("{value:.2} {}", UNITS[unit_index])
    }
}

fn project_root() -> Result<PathBuf, String> {
    let exe = std::env::current_exe().map_err(|err| format!("读取程序路径失败：{err}"))?;
    if let Some(directory) = exe.parent() {
        if directory.join("MiniMax-H3-Workbench.exe").is_file()
            && !directory.join("app/server.py").is_file() {
            return Ok(directory.to_path_buf());
        }
    }
    if let Some(root) = saved_install_root() {
        return Ok(root);
    }
    if let Ok(root) = std::env::var("MINIMAX_ROOT") {
        let path = PathBuf::from(root);
        if valid_install_root(&path) {
            return Ok(path);
        }
    }

    for parent in exe.ancestors() {
        if let Some(root) = find_project_root(parent) {
            return Ok(root);
        }
    }
    let cwd = std::env::current_dir().map_err(|err| format!("读取当前目录失败：{err}"))?;
    if let Some(root) = find_project_root(&cwd) {
        return Ok(root);
    }
    if let Some(root) = detect_legacy_install_root() {
        let _ = save_install_root(&root);
        return Ok(root);
    }

    Err("未找到 MiniMax H3 工作台安装目录".to_string())
}

fn valid_download_mode(value: &str) -> bool {
    matches!(value, DOWNLOAD_MANUAL | DOWNLOAD_QUICK)
}

#[tauri::command]
fn set_download_mode(
    mode: String,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    if !valid_download_mode(&mode) {
        return Err("未知下载保存方式".to_string());
    }
    update_settings(settings, |next| next.download_mode = mode)
}

#[tauri::command]
fn pick_download_directory(
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    let current = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?
        .download_directory
        .clone();
    let mut dialog = rfd::FileDialog::new().set_title("选择作品快速保存目录");
    if !current.is_empty() {
        dialog = dialog.set_directory(current);
    }
    let Some(path) = dialog.pick_folder() else {
        return get_panel_settings(settings);
    };
    let text = path.to_string_lossy().to_string();
    update_settings(settings, |next| next.download_directory = text)
}

fn available_download_path(directory: &Path, filename: &str) -> PathBuf {
    let requested = directory.join(filename);
    if !requested.exists() {
        return requested;
    }
    let path = Path::new(filename);
    let stem = path.file_stem().and_then(|value| value.to_str()).unwrap_or("作品");
    let extension = path.extension().and_then(|value| value.to_str());
    for index in 1..10_000 {
        let candidate = match extension {
            Some(value) => directory.join(format!("{stem} ({index}).{value}")),
            None => directory.join(format!("{stem} ({index})")),
        };
        if !candidate.exists() {
            return candidate;
        }
    }
    directory.join(format!("{stem}-{}", now_ms()))
}

fn work_source_path(root: &Path, filename: &str) -> Result<PathBuf, String> {
    if filename.starts_with("node-") && filename.len()==41 && filename.ends_with(".png")
        && filename[5..37].bytes().all(|b|b.is_ascii_hexdigit()) {return Ok(root.join("outputs/web").join(filename));}
    if let Some(id) = filename.strip_suffix(".png") {
        return image_works::image_path(&image_works::directory(root), id);
    }
    Ok(root.join("outputs/web").join(filename))
}

fn download_work_blocking(
    source_filename: String,
    suggested_filename: String,
    settings: PanelSettings,
) -> Result<DownloadResult, String> {
    let source_name = Path::new(&source_filename)
        .file_name()
        .and_then(|value| value.to_str())
        .ok_or_else(|| "作品源文件名无效".to_string())?;
    let save_name = Path::new(&suggested_filename)
        .file_name()
        .and_then(|value| value.to_str())
        .filter(|value| !value.is_empty())
        .unwrap_or(source_name);
    let source = work_source_path(&project_root()?, source_name)?;
    if !source.is_file() {
        return Err(format!("作品文件不存在：{}", source.display()));
    }

    let destination = if settings.download_mode == DOWNLOAD_QUICK {
        if settings.download_directory.is_empty() {
            return Err("请先在设置中选择快速保存目录".to_string());
        }
        let directory = PathBuf::from(&settings.download_directory);
        fs::create_dir_all(&directory).map_err(|err| format!("创建快速保存目录失败：{err}"))?;
        available_download_path(&directory, save_name)
    } else {
        let Some(path) = rfd::FileDialog::new()
            .set_title("保存作品")
            .set_file_name(save_name)
            .save_file()
        else {
            return Ok(DownloadResult { saved: false, path: String::new() });
        };
        path
    };

    fs::copy(&source, &destination).map_err(|err| format!("保存作品失败：{err}"))?;
    Ok(DownloadResult {
        saved: true,
        path: destination.to_string_lossy().to_string(),
    })
}

#[tauri::command]
async fn download_work(
    source_filename: String,
    suggested_filename: String,
    settings: tauri::State<'_, SettingsState>,
) -> Result<DownloadResult, String> {
    let settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?
        .clone();
    tauri::async_runtime::spawn_blocking(move || {
        download_work_blocking(source_filename, suggested_filename, settings)
    })
    .await
    .map_err(|err| format!("下载任务异常结束：{err}"))?
}

fn auxiliary_python_candidates(root: &Path) -> [(PathBuf, PathBuf); 2] {
    [
        (root.join("runtime/python/python.exe"), root.join("runtime/python/Lib/site-packages")),
        (root.join(".venv/Scripts/python.exe"), root.join(".venv/Lib/site-packages")),
    ]
}

fn valid_clone_export_id(value: &str) -> bool {
    clone_comparison::valid_id(value)
}

fn clone_export_video_path(root: &Path, value: &str) -> Result<PathBuf, String> {
    let directory = root.join("outputs/web").canonicalize()
        .map_err(|_| "作品目录不可用".to_string())?;
    let candidate = if let Some(name) = value.strip_prefix("/outputs/") {
        if name.is_empty() || name.chars().any(|ch| matches!(ch, '/' | '\\' | '?' | '#'))
            || matches!(name, "." | "..") {
            return Err("克隆视频路径无效".into());
        }
        directory.join(name)
    } else {
        PathBuf::from(value)
    };
    let resolved = candidate.canonicalize().map_err(|_| "克隆视频文件不存在".to_string())?;
    if !resolved.starts_with(&directory) || !resolved.is_file() {
        return Err("克隆视频必须位于当前工作台作品目录".into());
    }
    Ok(resolved)
}

fn export_clone_comparison_blocking(
    root: PathBuf, source: clone_comparison::ComparisonSource, result_video: String, destination: PathBuf,
    comparison_view: Option<serde_json::Value>, upscale_only: bool, upscaled: bool, upscale_scheme: Option<String>,
) -> Result<DownloadResult, String> {
    let source = source.resolve(&root, &web_url())?;
    let generated = clone_export_video_path(&root, &result_video)?;
    let script = root.join("app/clone_compare_export.py");
    if !script.is_file() { return Err("对比视频导出组件缺失".into()); }
    let python = [root.join("runtime/python/python.exe"), root.join(".venv/Scripts/python.exe")]
        .into_iter().find(|path| path.is_file()).unwrap_or_else(|| PathBuf::from("python"));
    let ffmpeg = cloud_h3::ffmpeg_path(&root);
    let ffprobe = {
        let sibling = ffmpeg.with_file_name(if cfg!(windows) { "ffprobe.exe" } else { "ffprobe" });
        if sibling.is_file() { sibling } else { PathBuf::from("ffprobe") }
    };
    let mut command = Command::new(python);
    command.args([script.as_os_str(), source.path.as_os_str(), generated.as_os_str(),
        destination.as_os_str(), ffmpeg.as_os_str(), ffprobe.as_os_str()])
        .current_dir(&root).stdout(Stdio::null()).stderr(Stdio::piped());
    if let Some(view) = comparison_view {
        command.arg("--view").arg(view.to_string());
    }
    if upscale_only {
        command.arg("--upscale-only");
    }
    if upscaled {
        command.arg("--upscaled");
    }
    if let Some(scheme) = upscale_scheme {
        command.arg("--upscale-scheme").arg(scheme);
    }
    #[cfg(windows)] set_no_window(&mut command);
    let output = command.output().map_err(|err| format!("启动对比视频合成失败：{err}"))?;
    if !output.status.success() {
        let detail = String::from_utf8_lossy(&output.stderr);
        return Err(format!("导出对比视频失败：{}", detail.chars().rev().take(900).collect::<String>().chars().rev().collect::<String>()));
    }
    if !destination.metadata().is_ok_and(|meta| meta.len() > 0) {
        return Err("对比视频导出后文件为空".into());
    }
    Ok(DownloadResult { saved: true, path: destination.to_string_lossy().to_string() })
}

#[tauri::command]
async fn export_clone_comparison(
    depth_id: Option<String>, source_id: Option<String>, source_data_url: Option<String>,
    start: Option<f64>, end: Option<f64>, task_id: String, result_video: String,
    comparison_view: Option<serde_json::Value>, upscale_only: Option<bool>, upscaled: Option<bool>, upscale_scheme: Option<String>,
) -> Result<DownloadResult, String> {
    if !valid_clone_export_id(&task_id) {
        return Err("克隆任务 ID 无效".into());
    }
    let root = project_root()?;
    let source = if let Some(data) = source_data_url { clone_comparison::ComparisonSource::from_data_url(data)? }
        else { clone_comparison::ComparisonSource::new(depth_id, source_id, start, end)? };
    let suggested = format!("复刻-{}-对比.mp4", task_id.chars().take(8).collect::<String>());
    let selected = tauri::async_runtime::spawn_blocking(move ||
        rfd::FileDialog::new().set_title("导出对比视频").add_filter("MP4 视频", &["mp4"])
            .set_file_name(&suggested).save_file()
    ).await.map_err(|err| format!("保存窗口异常结束：{err}"))?;
    let Some(destination) = selected else {
        return Ok(DownloadResult { saved: false, path: String::new() });
    };
    let destination = destination.with_extension("mp4");
    let local_video = if result_video.starts_with("https://") {
        cloud_h3::cloud_h3_download(task_id, result_video, None).await?
    } else {
        result_video
    };
    tauri::async_runtime::spawn_blocking(move ||
        export_clone_comparison_blocking(root, source, local_video, destination, comparison_view,
            upscale_only.unwrap_or(false), upscaled.unwrap_or(false), upscale_scheme)
    ).await.map_err(|err| format!("对比视频任务异常结束：{err}"))?
}

fn node_work_url(base_url: &str, output: &str) -> Result<(url::Url, String), String> {
    let base = url::Url::parse(base_url).map_err(|_| "算力节点地址无效".to_string())?;
    if !matches!(base.scheme(), "http" | "https") || base.host_str().is_none()
        || !base.username().is_empty() || base.password().is_some()
        || base.path() != "/" || base.query().is_some() || base.fragment().is_some() {
        return Err("算力节点地址无效".into());
    }
    if let Some(id) = output.strip_prefix("/api/image-studio/images/").and_then(|value| value.strip_suffix("/file")) {
        image_works::image_path(Path::new(""), id)?;
        return Ok((base.join(output).map_err(|_| "节点图片地址无效")?, format!("{id}.png")));
    }
    if let Some(id) = output.strip_prefix("/api/lan/upscale/results/").and_then(|name| name.strip_suffix(".mp4")) {
        if id.len()!=36 || !id.chars().all(|ch| ch.is_ascii_hexdigit() || ch=='-') {
            return Err("超分结果编号无效".into());
        }
        return Ok((base.join(output).map_err(|_| "超分结果地址无效")?, format!("{id}.mp4")));
    }
    if let Some(id) = output.strip_prefix("/api/lan/works/").and_then(|value| value.strip_suffix("/file")) {
        if id.is_empty() || !id.chars().all(|ch| ch.is_ascii_hexdigit() || ch=='-') { return Err("局域网作品编号无效".into()); }
        return Ok((base.join(output).map_err(|_| "局域网作品地址无效")?, format!("{id}.mp4")));
    }
    let filename = output.strip_prefix("/outputs/").ok_or("节点作品路径无效")?;
    if filename.is_empty() || filename.chars().any(|ch| matches!(ch, '/' | '\\' | '?' | '#')) || filename == "." || filename == ".." {
        return Err("节点作品文件名无效".into());
    }
    let url = base.join(output).map_err(|_| "节点作品地址无效".to_string())?;
    Ok((url, filename.to_string()))
}

fn download_node_work_blocking(base_url: String, output: String, suggested_filename: String, settings: PanelSettings) -> Result<DownloadResult, String> {
        let (url, filename) = node_work_url(&base_url, &output)?;
        let save_name = Path::new(&suggested_filename).file_name().and_then(|name| name.to_str())
            .filter(|name| !name.is_empty() && *name != "." && *name != "..").unwrap_or(&filename);
        let destination = if settings.download_mode == DOWNLOAD_QUICK {
            if settings.download_directory.is_empty() { return Err("请先选择快速保存目录".into()); }
            let directory = PathBuf::from(&settings.download_directory);
            fs::create_dir_all(&directory).map_err(|e| format!("创建保存目录失败：{e}"))?;
            available_download_path(&directory, save_name)
        } else {
            let Some(path) = rfd::FileDialog::new().set_title("保存节点作品").set_file_name(save_name).save_file() else {
                return Ok(DownloadResult { saved:false, path:String::new() });
            };
            path
        };
        let response = remote_archive::media_response(url)?;
        let temporary = destination.with_extension(format!("{}.{}.download", destination.extension().and_then(|e| e.to_str()).unwrap_or("file"), now_ms()));
        let result = (|| -> Result<(), String> {
            let mut file = fs::File::create(&temporary).map_err(|e| format!("创建临时作品失败：{e}"))?;
            std::io::copy(&mut response.into_reader(), &mut file).map_err(|e| format!("写入节点作品失败：{e}"))?;
            fs::copy(&temporary, &destination).map_err(|e| format!("保存节点作品失败：{e}"))?;
            Ok(())
        })();
        let _ = fs::remove_file(&temporary);
        result?;
        Ok(DownloadResult { saved:true, path:destination.to_string_lossy().to_string() })
}

#[tauri::command]
async fn download_node_work(
    base_url: String,
    output: String,
    suggested_filename: String,
    settings: tauri::State<'_, SettingsState>,
) -> Result<DownloadResult, String> {
    let settings = settings.lock().map_err(|_| "设置状态锁定失败".to_string())?.clone();
    tauri::async_runtime::spawn_blocking(move || download_node_work_blocking(base_url, output, suggested_filename, settings))
        .await.map_err(|e| format!("节点下载任务异常结束：{e}"))?
}

fn auxiliary_cuda_python(root: &Path, probe_kernel: bool) -> Option<PathBuf> {
    // 生成模型可能仍驻留显存；常规检查只确认 CUDA 能力，实际运算在 GPU 交接后执行。
    let probe = if probe_kernel {
        "import torch; assert torch.cuda.is_available(); x=torch.ones((1,3,8,8),device='cuda'); y=torch.nn.Conv2d(3,3,3).cuda()(x); assert y.is_cuda; torch.cuda.synchronize()"
    } else {
        "import torch; assert torch.version.cuda and torch.cuda.is_available()"
    };
    auxiliary_python_candidates(root)
        .into_iter()
        .filter(|(path, site)| path.is_file() && ["torch/__init__.py", "cv2/__init__.py", "spandrel/__init__.py"]
            .iter().all(|name| site.join(name).is_file()))
        .find(|(path, _)| {
            let mut command = Command::new(path);
            command.args(["-s", "-c", probe]).current_dir(root)
                .stdout(Stdio::null()).stderr(Stdio::null());
            #[cfg(windows)] set_no_window(&mut command);
            command.status().is_ok_and(|status| status.success())
        })
        .map(|(path, _)| path)
}

fn auxiliary_runtime_ready(root: &Path) -> bool {
    auxiliary_python_candidates(root)
        .into_iter().any(|(python, site)| {
            python.is_file() && ["torch/__init__.py", "cv2/__init__.py", "spandrel/__init__.py"]
                .iter().all(|name| site.join(name).is_file())
        })
        && root.join("scripts/clone-models.json").is_file()
        &&
        (root.join("runtime/ffmpeg/ffmpeg.exe").is_file() || {
            let mut command = Command::new("ffmpeg");
            command.arg("-version").stdout(Stdio::null()).stderr(Stdio::null());
            #[cfg(windows)] set_no_window(&mut command);
            command.status().is_ok()
        })
}

#[tauri::command]
async fn aux_runtime_available() -> bool {
    tauri::async_runtime::spawn_blocking(|| {
        project_root().ok().as_deref().is_some_and(|root| auxiliary_runtime_ready(root) && auxiliary_cuda_python(root, false).is_some())
    }).await.unwrap_or(false)
}

// Web API 的启动不依赖本机 CUDA、超分包或模型权重。
#[tauri::command]
fn service_runtime_available() -> bool {
    project_root().ok().is_some_and(|root| {
        auxiliary_python_candidates(&root).iter().any(|(python, _)| python.is_file())
    })
}

#[tauri::command]
async fn install_service_runtime(app: AppHandle) -> Result<bool, String> {
    tauri::async_runtime::spawn_blocking(move || install_aux_runtime_blocking(app, false))
        .await.map_err(|e| e.to_string())?
}

fn install_aux_runtime_blocking(app: AppHandle, require_cuda: bool) -> Result<bool, String> {
    static INSTALL_LOCK: Mutex<()> = Mutex::new(());
    let _install_guard = INSTALL_LOCK.lock().map_err(|_| "辅助运行时安装锁定失败".to_string())?;
    let root = project_root()?;
    let python_ready = auxiliary_python_candidates(&root).iter().any(|(path, _)| path.is_file());
    if python_ready && (!require_cuda || auxiliary_runtime_ready(&root) && auxiliary_cuda_python(&root, false).is_some()) { return Ok(true); }
    let mut gpu_probe = Command::new("nvidia-smi");
    gpu_probe.arg("-L").stdout(Stdio::null()).stderr(Stdio::null());
    #[cfg(windows)] set_no_window(&mut gpu_probe);
    if require_cuda && !gpu_probe.status().is_ok_and(|status| status.success()) {
        return Err("未检测到可用的 NVIDIA 显卡或驱动；辅助运行时不会使用 CPU 进行超分，请先安装显卡驱动".into());
    }
    let installer = aux_runtime::prepare(&app)?;
    aux_runtime::trace("下载完成，准备启动辅助运行时安装器");
    let _ = app.emit("aux-runtime-progress", serde_json::json!({"phase": "installing"}));
    let log = installer.with_extension("install.log");
    let snapshot = source_restore::SourceSnapshot::capture(&root)?;
    let wrapper = snapshot.installer_script(&root, &installer, &log)?;
    let wrapper_text = wrapper.to_string_lossy().replace('\'', "''");
    // The published auxiliary installer has CloseApplications=yes. Without this
    // override, Inno Setup may close the workbench that is awaiting its result.
    let script = format!("$ErrorActionPreference='Stop'; $p = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-WindowStyle','Hidden','-File','\"{wrapper_text}\"') -Verb RunAs -WindowStyle Hidden -Wait -PassThru; exit $p.ExitCode");
    let mut command = Command::new("powershell.exe");
    command.args(["-NoProfile", "-WindowStyle", "Hidden", "-Command", &script]);
    #[cfg(windows)] set_no_window(&mut command);
    // Published older runtimes include app/scripts/web. Restore this workbench's
    // sources even when the installer fails after partially copying old files.
    let output = command.output();
    snapshot.verify_and_cleanup(&root)?;
    let output = output.map_err(|e| format!("启动辅助运行时安装失败：{e}"))?;
    if !output.status.success() {
        let detail = String::from_utf8_lossy(&output.stderr);
        let detail = detail.trim();
        let reason = if detail.is_empty() { String::new() } else { format!("；{detail}") };
        let message = format!("辅助运行时安装失败（退出码 {}）{reason}；日志：{}", output.status.code().unwrap_or(-1), log.display());
        aux_runtime::trace(&message);
        return Err(message);
    }
    let python_ready = auxiliary_python_candidates(&root).iter().any(|(path, _)| path.is_file());
    if !python_ready || require_cuda && (!auxiliary_runtime_ready(&root) || auxiliary_cuda_python(&root, true).is_none()) {
        let message = format!("辅助运行时安装后 Python 或 CUDA 运算预检未通过；请检查运行时和显卡驱动；日志：{}", log.display());
        aux_runtime::trace(&message);
        return Err(message);
    }
    aux_runtime::trace("辅助运行时安装完成");
    Ok(true)
}

#[tauri::command]
async fn install_aux_runtime(app: AppHandle) -> Result<bool, String> {
    tauri::async_runtime::spawn_blocking(move || install_aux_runtime_blocking(app, true))
        .await.map_err(|e| e.to_string())?
}

fn local_upscale_engine(root: &Path) -> Result<&'static str, String> {
    let path = root.join("config/upscale-settings.json");
    let settings: Value = match fs::read_to_string(path) {
        Ok(text) => serde_json::from_str(&text).map_err(|error| format!("超分配置无效：{error}"))?,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok("realesrgan"),
        Err(error) => return Err(format!("读取本机超分配置失败：{error}")),
    };
    if !settings.is_object() {
        return Err("超分配置必须是对象".into());
    }
    let engine = match settings.get("engine").map(|value| value.as_str().unwrap_or_default()) {
        Some("topaz") => "topaz",
        Some("moody_fps") => "moody_fps",
        Some("dlss") => "dlss",
        None | Some("realesrgan" | "vosr2" | "seedvr2") => "realesrgan",
        Some(_) => return Err("不支持的超分引擎".into()),
    };
    Ok(engine)
}

#[tauri::command]
async fn get_upscale_settings(path: Option<String>, settings_only: Option<bool>) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = project_root()?;
        if settings_only == Some(true) {
            return Ok(serde_json::json!({"settings":{"engine":local_upscale_engine(&root)?}}));
        }
        let mut args = vec!["--inspect".to_string()];
        if let Some(path) = path { args.extend(["--path".into(), path]); }
        run_upscale_command(&root, &args, false)
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn save_upscale_settings(settings: Value) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = project_root()?;
        run_upscale_command(&root, &["--save-settings".into(), settings.to_string()], false)
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
async fn pick_topaz_directory() -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(|| {
        Ok(rfd::FileDialog::new().set_title("选择 Topaz Video 安装目录（包含 ffmpeg.exe）")
            .pick_folder().map(|path| path.to_string_lossy().into_owned()))
    }).await.map_err(|e| e.to_string())?
}

fn run_upscale_command(root: &Path, args: &[String], require_cuda: bool) -> Result<Value, String> {
    let python = if require_cuda {
        if !auxiliary_runtime_ready(root) { return Err("请先安装可选辅助运行时".into()); }
        auxiliary_cuda_python(root, false).ok_or("辅助 Python 无法使用 CUDA，请检查显卡驱动或重新安装辅助运行时")?
    } else {
        auxiliary_python_candidates(root).into_iter().map(|(path, _)| path)
            .find(|path| path.is_file()).unwrap_or_else(|| PathBuf::from("python"))
    };
    let mut command = Command::new(python);
    let ffmpeg = root.join("runtime/ffmpeg");
    if ffmpeg.is_dir() {
        let mut paths = vec![ffmpeg];
        paths.extend(std::env::split_paths(&std::env::var_os("PATH").unwrap_or_default()));
        command.env("PATH", std::env::join_paths(paths).map_err(|e| e.to_string())?);
    }
    command.args(["-m", "app.upscale_task"]).args(args).current_dir(root)
        .env("PYTHONNOUSERSITE", "1").env("PYTHONUTF8", "1")
        .stdout(Stdio::piped()).stderr(Stdio::piped());
    #[cfg(windows)] set_no_window(&mut command);
    let output = command.output().map_err(|e| format!("启动超分组件失败：{e}"))?;
    if !output.status.success() {
        let detail = String::from_utf8_lossy(&output.stderr);
        return Err(format!("超分组件失败：{}", detail.lines().last().unwrap_or("未知错误")));
    }
    let stdout = String::from_utf8_lossy(&output.stdout);
    serde_json::from_str(stdout.lines().last().unwrap_or(""))
        .map_err(|e| format!("超分组件返回数据无效：{e}"))
}

#[tauri::command]
fn local_archive_video(source_filename: String, archive_key: String) -> Result<String, String> {
    let root = project_root()?;
    let filename = remote_archive::local_archive_filename(&root, &state_store::remote_task(&archive_key), &source_filename)?;
    Ok(root.join("outputs/web").join(filename).to_string_lossy().into_owned())
}

#[tauri::command]
async fn upscale_video(source_filename: String, archive_key: Option<String>) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let root = project_root()?;
        let source_filename = match archive_key {
            Some(key) => remote_archive::local_archive_filename(&root, &state_store::remote_task(&key), &source_filename)?,
            None => source_filename,
        };
        if Path::new(&source_filename).file_name().and_then(|name| name.to_str()) != Some(source_filename.as_str())
            || !source_filename.to_ascii_lowercase().ends_with(".mp4") {
            return Err("视频文件名无效".into());
        }
        let require_cuda = local_upscale_engine(&root)? == "realesrgan";
        run_upscale_command(&root, &[source_filename], require_cuda)
    }).await.map_err(|e| e.to_string())?
}

fn resolve_install_candidates(selected: &Path) -> Result<Vec<PathBuf>, String> {
    let selected = display_install_path(fs::canonicalize(selected).map_err(|_| "所选目录不存在".to_string())?);
    if !selected.is_dir() {
        return Err("请选择目录".to_string());
    }
    for parent in selected.ancestors() {
        if valid_install_root(parent) {
            return Ok(vec![parent.to_path_buf()]);
        }
    }

    let mut queue = VecDeque::from([(selected, 0usize)]);
    let mut seen = HashSet::new();
    let mut matches = Vec::new();
    let mut nearest_depth = None;
    while let Some((directory, depth)) = queue.pop_front() {
        if nearest_depth.is_some_and(|nearest| depth > nearest) || seen.len() >= 750 {
            break;
        }
        let Ok(canonical) = fs::canonicalize(&directory) else { continue };
        if !seen.insert(canonical.clone()) { continue; }
        if valid_install_root(&directory) {
            nearest_depth = Some(depth);
            matches.push(directory);
            continue;
        }
        if depth >= 3 || nearest_depth.is_some() { continue; }
        let Ok(entries) = fs::read_dir(&directory) else { continue };
        let mut children = entries.filter_map(Result::ok).filter_map(|entry| {
            let file_type = entry.file_type().ok()?;
            if !file_type.is_dir() || file_type.is_symlink() { return None; }
            let name = entry.file_name().to_string_lossy().to_ascii_lowercase();
            if matches!(name.as_str(), ".git" | ".venv" | "runtime" | "vendor" | "models" | "node_modules" | "backup" | "outputs" | "logs") {
                return None;
            }
            Some((name, entry.path()))
        }).collect::<Vec<_>>();
        children.sort_by(|(left, _), (right, _)| {
            let rank = |name: &str| if name.contains("minimax") || name.contains("mini max") { 0 } else { 1 };
            rank(left).cmp(&rank(right)).then_with(|| left.cmp(right))
        });
        queue.extend(children.into_iter().map(|(_, path)| (path, depth + 1)));
    }
    Ok(matches)
}

fn display_install_path(path: PathBuf) -> PathBuf {
    #[cfg(windows)]
    {
        let value = path.to_string_lossy();
        if let Some(rest) = value.strip_prefix(r"\\?\") {
            if let Some(unc) = rest.strip_prefix("UNC\\") {
                return PathBuf::from(format!(r"\\{}", unc));
            }
            return PathBuf::from(rest);
        }
    }
    path
}

fn same_install_root(left: &Path, right: &Path) -> bool {
    match (fs::canonicalize(left), fs::canonicalize(right)) {
        (Ok(left), Ok(right)) => left == right,
        _ => false,
    }
}

#[tauri::command]
async fn inspect_install_directory(path: String) -> Result<Vec<String>, String> {
    tauri::async_runtime::spawn_blocking(move || {
        resolve_install_candidates(Path::new(&path))
            .map(|roots| roots.into_iter().map(|root| root.to_string_lossy().into_owned()).collect())
    }).await.map_err(|err| err.to_string())?
}

#[tauri::command]
async fn pick_install_directory() -> Option<String> {
    tauri::async_runtime::spawn_blocking(|| {
        #[cfg(windows)]
        { choose_install_root().map(|root| root.to_string_lossy().into_owned()) }
        #[cfg(not(windows))]
        { None }
    }).await.ok().flatten()
}

#[tauri::command]
async fn detect_install_directories() -> Vec<String> {
    tauri::async_runtime::spawn_blocking(|| {
        let mut roots = Vec::new();
        if let Some(root) = detect_legacy_install_root() { roots.push(root); }
        if let Ok(exe) = std::env::current_exe() {
            if let Some(root) = find_project_root(&exe) { roots.push(root); }
        }
        if let Ok(cwd) = std::env::current_dir() {
            if let Some(root) = find_project_root(&cwd) { roots.push(root); }
        }
        let mut seen = HashSet::new();
        roots.retain(|root| fs::canonicalize(root).ok().is_some_and(|path| seen.insert(path)));
        roots.into_iter().map(|root| root.to_string_lossy().into_owned()).collect()
    }).await.unwrap_or_default()
}

#[tauri::command]
fn install_directory_status() -> Value {
    let manual = saved_install_root();
    let root = project_root().ok();
    serde_json::json!({
        "path": root.as_ref().map(|path| path.to_string_lossy().into_owned()).unwrap_or_default(),
        "source": if manual.is_some() { "manual" } else if root.is_some() { "auto" } else { "missing" },
    })
}

#[tauri::command]
async fn bind_install_directory(
    path: String,
    settings: tauri::State<'_, SettingsState>,
    service: tauri::State<'_, ServiceState>,
) -> Result<Value, String> {
    let roots = tauri::async_runtime::spawn_blocking(move || resolve_install_candidates(Path::new(&path)))
        .await.map_err(|err| err.to_string())??;
    let [root] = roots.as_slice() else {
        return Err(if roots.is_empty() { "未找到有效的 MiniMax 安装目录" } else { "找到多个安装目录，请选择其中一个具体目录" }.to_string());
    };
    let managed = service.lock().map_err(|_| "服务状态锁定失败".to_string())?.child.is_some();
    if !project_root().ok().as_ref().is_some_and(|current| same_install_root(current, root))
        && (managed || tcp_ready() || port_ready(comfy_port())) {
        return Err("请先停止当前服务，再切换 MiniMax 安装目录".to_string());
    }
    save_install_root(root)?;
    *settings.lock().map_err(|_| "设置状态锁定失败".to_string())? = load_settings();
    Ok(install_directory_status())
}

fn valid_install_root(root: &Path) -> bool {
    root.join("MiniMax-H3-Workbench.exe").is_file()
        || (root.join("app/server.py").is_file()
            && root.join("scripts/start_web.ps1").is_file()
            && (root.join("runtime/python/python.exe").is_file()
                || root.join(".venv/Scripts/python.exe").is_file()))
}

fn binding_file() -> Option<PathBuf> {
    std::env::var_os("APPDATA").map(|dir| PathBuf::from(dir).join("MiniMax H3 Workbench/install-root.txt"))
}

fn saved_install_root() -> Option<PathBuf> {
    let root = PathBuf::from(fs::read_to_string(binding_file()?).ok()?.trim());
    valid_install_root(&root).then_some(root)
}

fn save_install_root(root: &Path) -> Result<(), String> {
    if !valid_install_root(root) {
        return Err("所选目录不是 MiniMax H3 工作台安装目录".to_string());
    }
    let file = binding_file().ok_or("无法定位用户配置目录")?;
    fs::create_dir_all(file.parent().unwrap()).map_err(|err| err.to_string())?;
    fs::write(file, root.to_string_lossy().as_bytes()).map_err(|err| err.to_string())
}

#[cfg(windows)]
fn detect_legacy_install_root() -> Option<PathBuf> {
    let key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{A6522A82-D14F-4844-B805-E61F8C423E69}_is1";
    for (hive, view) in [("LocalMachine", "Registry64"), ("LocalMachine", "Registry32"), ("CurrentUser", "Default")] {
        let script = format!("[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); $base=[Microsoft.Win32.RegistryKey]::OpenBaseKey([Microsoft.Win32.RegistryHive]::{hive},[Microsoft.Win32.RegistryView]::{view}); $entry=$base.OpenSubKey('{key}'); if ($entry) {{ [Console]::Write($entry.GetValue('InstallLocation')) }}");
        let mut command = Command::new("powershell.exe");
        command.args(["-NoProfile", "-Command", &script]);
        set_no_window(&mut command);
        let Ok(output) = command.output() else { continue };
        let root = PathBuf::from(String::from_utf8_lossy(&output.stdout).trim());
        if valid_install_root(&root) {
            return Some(root);
        }
    }
    None
}

#[cfg(not(windows))]
fn detect_legacy_install_root() -> Option<PathBuf> { None }


#[cfg(windows)]
fn choose_install_root() -> Option<PathBuf> {
    let script = "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); Add-Type -AssemblyName System.Windows.Forms; $dialog = New-Object System.Windows.Forms.FolderBrowserDialog; $dialog.Description = '选择 MiniMax H3 工作台安装目录或上级目录'; if ($dialog.ShowDialog() -eq 'OK') { [Console]::Write($dialog.SelectedPath) }";
    let mut command = Command::new("powershell.exe");
    command.args(["-NoProfile", "-STA", "-Command", script]);
    set_no_window(&mut command);
    let output = command.output().ok()?;
    let root = PathBuf::from(String::from_utf8_lossy(&output.stdout).trim());
    (!root.as_os_str().is_empty()).then_some(root)
}

#[cfg(windows)]
fn show_invalid_install_root() {
    let script = "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show('该目录及附近未找到 MiniMax H3 工作台，请重新选择。', 'MiniMax H3 工作台')";
    let mut command = Command::new("powershell.exe");
    command.args(["-NoProfile", "-STA", "-Command", script]);
    set_no_window(&mut command);
    let _ = command.status();
}

fn find_project_root(start: &Path) -> Option<PathBuf> {
    for parent in start.ancestors() {
        if valid_install_root(parent) {
            return Some(parent.to_path_buf());
        }
    }
    None
}

fn service_log_path(root: &Path) -> PathBuf {
    root.join("logs").join("control-panel-service.log")
}

fn settings_path(root: &Path) -> PathBuf {
    root.join("config").join("control-panel-settings.json")
}

fn load_settings() -> PanelSettings {
    let Ok(root) = project_root() else {
        return PanelSettings::default();
    };
    let path = settings_path(&root);
    let Ok(text) = fs::read_to_string(path) else {
        return PanelSettings::default();
    };
    let Ok(raw) = serde_json::from_str::<Value>(&text) else {
        return PanelSettings::default();
    };
    let Ok(mut settings) = serde_json::from_value::<PanelSettings>(raw.clone()) else {
        return PanelSettings::default();
    };
    if !matches!(settings.generation_engine.as_str(), "local" | "compshare_h3" | "platform_h3") {
        settings.generation_engine = "local".to_string();
    }
    if !matches!(settings.cloud_clone_reference_type.as_str(), "source" | "depth") {
        settings.cloud_clone_reference_type = "source".to_string();
    }
    if !matches!(settings.workbench_reference_model.as_str(), "fl2va" | "ref2va") {
        settings.workbench_reference_model = "fl2va".to_string();
    }
    if raw.get("acceleration_mode").is_none()
        || !valid_acceleration_mode(&settings.acceleration_mode)
    {
        settings.acceleration_mode = if settings.sage_attention_enabled {
            "sage_attention".to_string()
        } else {
            "standard".to_string()
        };
    }
    settings.sage_attention_enabled = matches!(
        settings.acceleration_mode.as_str(),
        "sage_attention" | "turbo_8step_sage"
    );
    // 旧配置仍可反序列化，但办公显存预留已停用。
    settings.vram_reserve_gb = 0.0;
    if settings.default_steps < 4 {
        settings.default_steps = PanelSettings::default().default_steps;
    }
    if !valid_nsfw_profile(&settings.nsfw_profile) {
        settings.nsfw_profile = PanelSettings::default().nsfw_profile;
    }
    if !valid_download_mode(&settings.download_mode) {
        settings.download_mode = DOWNLOAD_MANUAL.to_string();
    }
    if settings.close_behavior == CLOSE_TO_TRAY || settings.close_behavior == CLOSE_AND_STOP {
        settings
    } else {
        PanelSettings::default()
    }
}

fn valid_vram_reserve(value: f64) -> bool {
    [0.0, 1.0, 2.0, 3.0, 4.0].contains(&value)
}

fn valid_acceleration_mode(value: &str) -> bool {
    matches!(
        value,
        "standard" | "sage_attention" | "turbo_8step" | "turbo_8step_sage" | "vsa_4step"
    )
}

fn valid_nsfw_profile(value: &str) -> bool {
    matches!(
        value,
        "aftermidnight" | "naughtytimes_standard" | "naughtytimes"
    )
}

fn save_settings(settings: &PanelSettings) -> Result<(), String> {
    let root = project_root()?;
    let path = settings_path(&root);
    save_settings_at(&path, settings)
}

fn save_settings_at(path: &Path, settings: &PanelSettings) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|err| format!("创建设置目录失败：{err}"))?;
    }
    let text =
        serde_json::to_string_pretty(settings).map_err(|err| format!("序列化设置失败：{err}"))?;
    // Same-directory rename replaces the complete file; API readers must never
    // observe the empty/partial JSON produced by fs::write on the live path.
    let temporary = path.with_extension(format!("{}.tmp", std::process::id()));
    let result = (|| -> std::io::Result<()> {
        let mut file = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .open(&temporary)?;
        file.write_all(text.as_bytes())?;
        file.sync_all()?;
        drop(file);
        for attempt in 0..5 {
            match fs::rename(&temporary, path) {
                Ok(()) => return Ok(()),
                Err(err) if attempt < 4 && err.kind() == std::io::ErrorKind::PermissionDenied => {
                    std::thread::sleep(Duration::from_millis(10));
                }
                Err(err) => return Err(err),
            }
        }
        unreachable!()
    })();
    if result.is_err() {
        let _ = fs::remove_file(&temporary);
    }
    result.map_err(|err| format!("保存设置失败：{err}"))
}

fn show_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn setup_tray(app: &mut tauri::App) -> tauri::Result<()> {
    let show = MenuItem::with_id(app, "show", "显示一体化工作台", true, None::<&str>)?;
    let open = MenuItem::with_id(app, "open_workbench", "打开 Web 工作台", true, None::<&str>)?;
    let state = Arc::clone(app.state::<ServiceState>().inner());
    let stop = MenuItem::with_id(app, "stop_service", current_tray_service_action(&state).1, true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show, &open, &stop, &quit])?;
    app.manage(TrayActions { stop: stop.clone(), quit: quit.clone() });

    let mut builder = TrayIconBuilder::new()
        .tooltip("MiniMax H3 一体化工作台")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id.as_ref() {
            "show" => show_main_window(app),
            "open_workbench" => {
                let _ = open_target(&web_url());
            }
            "stop_service" => {
                let state = Arc::clone(app.state::<ServiceState>().inner());
                if !TRAY_STARTING.load(Ordering::SeqCst) && !STOP_REQUESTS.busy() {
                    if current_tray_service_action(&state).0 { stop_from_shell(app.clone(), false, "tray.stop"); }
                    else { start_from_shell(app.clone()); }
                }
            },
            "quit" => stop_from_shell(app.clone(), true, "tray.quit"),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                show_main_window(tray.app_handle());
            }
        });

    if let Some(icon) = app.default_window_icon() {
        builder = builder.icon(icon.clone());
    }
    builder.build(app)?;
    Ok(())
}

// 托盘和窗口事件在主线程触发，停止进程树必须在后台等待。
fn current_tray_service_action(state: &ServiceState) -> (bool, &'static str) {
    let managed = state.try_lock().ok().is_some_and(|mut service| {
        reap_finished_child(&mut service);
        service.child.is_some()
    });
    service_control::local_service_action(port_ready(web_port()), port_ready(comfy_port()), managed)
}

fn refresh_tray_service_action(app: &AppHandle, state: &ServiceState) {
    if STOP_REQUESTS.busy() || TRAY_STARTING.load(Ordering::SeqCst) { return; }
    let action = current_tray_service_action(state);
    if let Some(actions) = app.try_state::<TrayActions>() {
        let _ = actions.stop.set_text(action.1);
        let _ = actions.stop.set_enabled(true);
    }
}

fn start_from_shell(app: AppHandle) {
    if TRAY_STARTING.swap(true, Ordering::SeqCst) { return; }
    if let Some(actions) = app.try_state::<TrayActions>() {
        let _ = actions.stop.set_text("正在启动本地服务…");
        let _ = actions.stop.set_enabled(false);
    }
    let state = Arc::clone(app.state::<ServiceState>().inner());
    if let Ok(root) = project_root() {
        service_diagnostics::record(&root,"shell_action_requested",serde_json::json!({"source":"tray.start","exit":false}));
    }
    let _ = app.emit("service-operation-state",serde_json::json!({"running":true,"message":"正在启动本地服务…"}));
    tauri::async_runtime::spawn_blocking(move || {
        let result = start_service_blocking(&state);
        TRAY_STARTING.store(false, Ordering::SeqCst);
        refresh_tray_service_action(&app, &state);
        let message = result.as_ref().map(|value| value.message.clone()).unwrap_or_else(|error| error.clone());
        let stopping = STOP_REQUESTS.busy();
        let _ = app.emit("service-operation-state",serde_json::json!({"running":stopping,"ok":result.is_ok(),
            "message":if stopping { "正在停止本地服务…" } else { message.as_str() }}));
        if result.is_err() && !stopping {
            let _ = app.emit("service-operation-error", &message);
            show_main_window(&app);
        }
        if let Ok(root) = project_root() {
            service_diagnostics::record(&root,"shell_action_completed",serde_json::json!({"source":"tray.start","ok":result.is_ok(),"message":message}));
        }
    });
}

fn stop_from_shell(app: AppHandle, exit_after: bool, source: &'static str) {
    let first = STOP_REQUESTS.request(exit_after);
    if let Some(actions) = app.try_state::<TrayActions>() {
        if first {
            let _ = actions.stop.set_text("正在停止本地服务…");
            let _ = actions.stop.set_enabled(false);
        }
        if exit_after { let _ = actions.quit.set_text("正在退出…"); }
    }
    if let Ok(root) = project_root() {
        service_diagnostics::record(&root,"shell_action_requested",serde_json::json!({"source":source,"exit":exit_after,"merged":!first}));
    }
    if !first { return; }
    let state = Arc::clone(app.state::<ServiceState>().inner());
    let _ = app.emit("service-operation-state", serde_json::json!({"running":true,"message":"正在停止本地服务…"}));
    tauri::async_runtime::spawn_blocking(move || {
        let result = stop_all_services(&state, source);
        let exit = STOP_REQUESTS.finish();
        if !exit {
            refresh_tray_service_action(&app, &state);
        }
        let message = result.as_ref().map(|_| "本地服务已停止".to_string()).unwrap_or_else(|error| error.clone());
        let _ = app.emit("service-operation-state",serde_json::json!({"running":false,"ok":result.is_ok(),"message":message}));
        if let Err(error) = &result {
            let _ = app.emit("service-operation-error", error);
            if !exit { show_main_window(&app); }
        }
        if let Ok(root) = project_root() {
            service_diagnostics::record(&root,"shell_action_completed",serde_json::json!({"source":source,"exit":exit,"ok":result.is_ok(),"message":message}));
        }
        // 明确退出请求必须结束桌面进程；清理失败有独立日志，不能无限困在托盘。
        if exit { app.exit(if result.is_ok() { 0 } else { 1 }); }
    });
}

fn handle_close_requested(window: &tauri::Window, event: &WindowEvent) {
    let WindowEvent::CloseRequested { api, .. } = event else {
        return;
    };
    let app = window.app_handle();
    let behavior = app
        .state::<SettingsState>()
        .lock()
        .map(|settings| settings.close_behavior.clone())
        .unwrap_or_else(|_| CLOSE_TO_TRAY.to_string());

    if behavior == CLOSE_AND_STOP {
        api.prevent_close();
        stop_from_shell(app.clone(), true, "window.close");
        return;
    }

    api.prevent_close();
    let _ = window.hide();
}

fn now_ms() -> u128 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis()
}

fn open_target(target: &str) -> Result<(), String> {
    #[cfg(windows)]
    {
        let mut command = Command::new("cmd");
        command.args(["/C", "start", "", target]);
        set_no_window(&mut command);
        command.spawn()
            .map_err(|err| format!("打开失败：{err}"))?;
        return Ok(());
    }

    #[cfg(target_os = "macos")]
    {
        Command::new("open")
            .arg(target)
            .spawn()
            .map_err(|err| format!("打开失败：{err}"))?;
        return Ok(());
    }

    #[cfg(all(unix, not(target_os = "macos")))]
    {
        Command::new("xdg-open")
            .arg(target)
            .spawn()
            .map_err(|err| format!("打开失败：{err}"))?;
        return Ok(());
    }
}

fn main() {
    if updater_session::run_from_args() {
        return;
    }
    let mut context = tauri::generate_context!();
    let main_window = context.config().app.windows[0].clone();
    // 先取得单实例所有权，再创建 WebView；重复启动不创建一闪而过的新窗口。
    context.config_mut().app.windows.clear();
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_main_window(app);
        }))
        .manage(Arc::new(Mutex::new(ManagedService::new())))
        .manage(Mutex::new(PanelSettings::default()))
        .setup(move |app| {
            tauri::WebviewWindowBuilder::from_config(app, &main_window)?.build()?;
            #[cfg(windows)]
            if project_root().is_err() {
                while let Some(root) = choose_install_root() {
                    if let Ok(roots) = resolve_install_candidates(&root) {
                        if let [candidate] = roots.as_slice() {
                            if save_install_root(candidate).is_ok() { break; }
                        }
                    }
                    show_invalid_install_root();
                }
            }
            if let Ok(mut settings) = app.state::<SettingsState>().lock() {
                *settings = load_settings();
            }
            lan_client::initialize();
            if let (Some(window), Some(icon)) =
                (app.get_webview_window("main"), app.default_window_icon())
            {
                window.set_icon(icon.clone())?;
            }
            refresh_webview_cache(app);
            if let Ok(root) = project_root() {
                service_diagnostics::record(&root, "desktop_started", serde_json::json!({"version": env!("CARGO_PKG_VERSION")}));
            }
            monitor_service(Arc::clone(app.state::<ServiceState>().inner()), app.handle().clone());
            setup_tray(app)?;
            // 升级首次启动自动恢复；后续同版本启动维持原行为。
            let upgrade_pending = project_root().ok().is_some_and(|root| service_upgrade::pending(&root, env!("CARGO_PKG_VERSION")));
            if upgrade_pending || std::env::args().any(|argument| argument == "--start-local-service") {
                let state = Arc::clone(app.state::<ServiceState>().inner());
                let handle = app.handle().clone();
                tauri::async_runtime::spawn_blocking(move || {
                    let explicit_start = std::env::args().any(|argument| argument == "--start-local-service");
                    let settings = load_settings();
                    let local = settings.generation_engine == "local" && !settings.compute_node_enabled.unwrap_or(false);
                    if !explicit_start && (!local || project_root().ok().and_then(|root| service_upgrade::python(&root)).is_none()) {
                        let recovery = (|| {
                            let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
                            let root = project_root()?;
                            service_upgrade::recover(&root, env!("CARGO_PKG_VERSION"))?;
                            reap_finished_child(&mut service);
                            Ok::<(), String>(())
                        })();
                        if let Err(error) = recovery {
                            if let Ok(root) = project_root() {
                                service_diagnostics::record(&root, "service_upgrade_failed", serde_json::json!({"error": error}));
                            }
                        }
                        return;
                    }
                    match start_service_blocking(&state) {
                        Ok(_) => load_live_clone_center(&handle),
                        Err(error) => {
                            if let Ok(root) = project_root() {
                                service_diagnostics::record(&root, "service_start_failed", serde_json::json!({"source": "command_line", "error": error}));
                            }
                        }
                    }
                });
            }
            Ok(())
        })
        .on_window_event(handle_close_requested)
        .invoke_handler(tauri::generate_handler![
            start_service,
            start_aux_service,
            stop_service,
            restart_service,
            service_status,
            service_endpoint,
            system_resources,
            api_status,
            free_backend_cache,
            request_comfy_start,
            request_comfy_restart,
            reference_image_cache_status,
            clear_reference_image_cache,
            open_workbench,
            external_browser::open_external_url,
            open_canvas,
            open_service_log,
            open_generated_directory,
            open_data_directory,
            storage_paths,
            set_download_mode,
            pick_download_directory,
            download_work,
            export_clone_comparison,
            download_node_work,
            compute_nodes::set_compute_nodes,
            inspect_install_directory,
            pick_install_directory,
            detect_install_directories,
            install_directory_status,
            bind_install_directory,
            copyable_addresses,
            get_panel_settings,
            batch_archive::sync_batch_archive,
            set_generation_engine,
            set_cloud_clone_reference_type,
            set_workbench_reference_model,
            cloud_h3::cloud_h3_configured,
            cloud_h3::cloud_h3_identity,
            cloud_h3::cloud_h3_save_key,
            cloud_h3::cloud_h3_balance,
            cloud_h3::cloud_h3_submit,
            cloud_h3::cloud_h3_transcode_video,
            cloud_h3::cloud_clone_capabilities,
            cloud_h3::cloud_h3_clip_video,
            cloud_h3::cloud_h3_task,
            cloud_h3::cloud_h3_cancel,
            cloud_h3::cloud_h3_download,
            cloud_h3::cloud_h3_history,
            remote_archive::archive_node_work,
            remote_archive::archive_node_upscale,
            remote_archive::remote_archive_delete,
            state_store::upsert_workbench_task,
            platform_session::platform_service_config,
            platform_session::platform_http,
            platform_session::platform_save_refresh_token,
            platform_session::platform_load_refresh_token,
            platform_session::platform_clear_refresh_token,
            platform_session::platform_save_login,
            platform_session::platform_load_login,
            platform_session::platform_clear_login,
            state_store::restore_workbench_state,
            state_store::persist_workbench_state,
            aux_runtime_available,
            install_aux_runtime,
            service_runtime_available,
            install_service_runtime,
            upscale_video,
            local_archive_video,
            get_upscale_settings,
            external_models::get_external_models,
            external_models::workflow_center,
            external_models::reset_external_models,
            external_models::scan_external_models,
            external_models::scan_external_model_directory,
            external_models::import_external_model_paths,
            external_models::save_external_models,
            external_models::pick_external_model_path,
            save_upscale_settings,
            pick_topaz_directory,
            updater::get_update_settings,
            updater::save_update_settings,
            updater::check_workbench_update,
            updater::install_workbench_update,
            set_close_behavior,
            set_sage_attention_enabled,
            set_acceleration_mode,
            set_nsfw_enabled,
            set_nsfw_profile,
            set_vram_reserve,
            set_default_steps,
            set_preflight_enabled,
            set_free_gpu_cache_after_task,
            set_f11_fullscreen_enabled,
            set_reduce_motion,
            assistant::optimize_assistant_prompt,
            assistant::optimize_local_qwen_prompt,
            assistant::protect_assistant_key,
            assistant::unprotect_assistant_key,
            assistant::save_assistant_providers,
            assistant::companion_integration,
            assistant::get_assistant_settings,
            assistant::set_assistant_enabled,
            open_work_video_path,
            pick_works_storage_directory,
            open_collaboration_path,
            lan_device_identity,
            lan_client::lan_client_endpoint,
            lan_client::lan_client_state,
            list_local_works,
            persist_work_ratings,
            delete_local_image_work,
            delete_unified_work,
            delete_local_video_work,
            fetch_assistant_models,
            assistant_api::chat_assistant_api,
            test_assistant_connection,
            submit_external_video
        ])
        .run(context)
        .expect("启动 MiniMax H3 一体化工作台失败");
    lan_client::shutdown();
}

fn refresh_webview_cache<R: tauri::Runtime>(app: &tauri::App<R>) {
    let Ok(root) = project_root() else {
        return;
    };
    let marker = root.join("config").join("workbench-web-cache-version.txt");
    let stale = fs::read_to_string(&marker)
        .map(|value| value.trim() != WEBVIEW_CACHE_VERSION)
        .unwrap_or(true);
    if !stale {
        return;
    }
    let Some(window) = app.get_webview_window("main") else {
        return;
    };
    if let Some(parent) = marker.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let _ = fs::write(&marker, WEBVIEW_CACHE_VERSION);
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(350));
        let version = serde_json::to_string(WEBVIEW_CACHE_VERSION).unwrap_or_default();
        let script = format!("(() => {{ const url = new URL(window.location.href); url.searchParams.set('workbench-cache', {version}); window.location.replace(url.href); }})()");
        let _ = window.eval(&script);
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_upscale_profile_reads_only_the_current_installation() {
        let root = std::env::temp_dir().join(format!("minimax-upscale-profile-{}", now_ms()));
        let folder = root.join("config");
        fs::create_dir_all(&folder).unwrap();
        assert_eq!(local_upscale_engine(&root).unwrap(), "realesrgan");
        let config = folder.join("upscale-settings.json");
        for engine in ["dlss", "topaz", "moody_fps"] {
            fs::write(&config, serde_json::json!({"engine":engine,"topaz_path":r"Q:\unavailable\Topaz"}).to_string()).unwrap();
            assert_eq!(local_upscale_engine(&root).unwrap(), engine);
        }
        fs::write(&config, r#"{"engine":"seedvr2"}"#).unwrap();
        assert_eq!(local_upscale_engine(&root).unwrap(), "realesrgan");
        fs::write(&config, r#"{"engine":null}"#).unwrap();
        assert!(local_upscale_engine(&root).is_err());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn service_control_status_does_not_wait_for_busy_lifecycle_lock() {
        let state = Arc::new(Mutex::new(ManagedService::new()));
        let _guard = state.lock().unwrap();
        let started = Instant::now();
        let status = service_status_snapshot(&state).unwrap();
        assert_eq!(status.message, "正在执行服务操作");
        assert!(started.elapsed() < Duration::from_secs(2));
    }

    #[test]
    fn service_control_stop_cancels_pending_startup_wait() {
        let epoch = SERVICE_EPOCH.load(Ordering::SeqCst);
        SERVICE_EPOCH.fetch_add(1, Ordering::SeqCst);
        let error = wait_for_web_ready(Duration::from_secs(1), epoch).unwrap_err();
        assert!(error.contains("取消"));
    }

    #[cfg(windows)]
    #[test]
    fn service_control_stops_real_owned_service_even_when_status_lock_is_held() {
        use std::io::BufRead;
        let root = std::env::temp_dir().join(format!("minimax-tray-test-{}-{}",std::process::id(),now_ms()));
        fs::create_dir_all(root.join("app")).unwrap();
        fs::write(root.join("app/__init__.py"), "").unwrap();
        fs::write(root.join("app/server.py"), "import socket,time,os\ns=socket.socket();s.bind(('127.0.0.1',0));s.listen();print(os.getpid(),flush=True);time.sleep(60)\n").unwrap();
        let project = project_root().unwrap();
        let mut command = Command::new(service_upgrade::python(&project).unwrap());
        command.args(["-u","-m","app.server"]).current_dir(&root).stdout(Stdio::piped()).stderr(Stdio::null());
        set_no_window(&mut command);
        let mut child = command.spawn().unwrap();
        let mut line = String::new();
        std::io::BufReader::new(child.stdout.take().unwrap()).read_line(&mut line).unwrap();
        let pid: u32 = line.trim().parse().unwrap();
        let state = Arc::new(Mutex::new(ManagedService::new()));
        let _guard = state.lock().unwrap();
        let started = Instant::now();
        let stopped = stop_services_for_root(&state,"test.tray.stop",&root).unwrap();
        assert!(stopped.contains(&pid));
        assert!(started.elapsed() < Duration::from_secs(10));
        child.wait().unwrap();
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn local_works_accepts_upscaled_and_rating_filters_before_pagination() {
        let root = std::env::temp_dir().join(format!("minimax-local-ratings-{}", chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        std::fs::create_dir_all(root.join("outputs/web")).unwrap();
        for name in ["a.mp4", "a-2x.mp4", "a-vosr2-2x.mp4", "b.mp4"] {
            std::fs::write(root.join("outputs/web").join(name), b"video").unwrap();
        }
        work_ratings::save(&root, &["a.mp4".into(), "a-vosr2-2x.mp4".into()], 5).unwrap();
        work_ratings::save(&root, &["b.mp4".into()], 4).unwrap();
        let scope = serde_json::json!({"engine":"local"});
        let variants = local_work_items_rated(&root,0,200,"desc","","upscaled",&scope,Some(5)).unwrap();
        assert_eq!(variants["total"],1);
        assert_eq!(variants["items"][0]["filename"],"a-vosr2-2x.mp4");
        assert_eq!(variants["items"][0]["isUpscaleVariant"],true);
        let first = local_work_items_rated(&root,0,1,"asc","","all",&scope,Some(5)).unwrap();
        let next = local_work_items_rated(&root,1,1,"asc","","all",&scope,Some(5)).unwrap();
        assert_eq!(first["total"],2);
        assert_ne!(first["items"][0]["filename"],next["items"][0]["filename"]);
        assert_eq!(local_work_items_rated(&root,0,200,"desc","","all",&scope,Some(0)).unwrap()["total"],1);
        let target = root.canonicalize().unwrap();
        assert!(target.starts_with(std::env::temp_dir().canonicalize().unwrap()));
        std::fs::remove_dir_all(target).unwrap();
    }

    #[test]
    fn runtime_mode_survives_settings_file_roundtrip_and_legacy_migration() {
        let legacy: PanelSettings = serde_json::from_str(r#"{"generation_engine":"platform_h3"}"#).unwrap();
        assert_eq!(legacy.compute_node_enabled, None);
        assert_eq!(legacy.generation_engine, "platform_h3");
        let folder = std::env::temp_dir().join(format!("minimax-mode-{}", now_ms()));
        let path = folder.join("settings.json");
        for (engine, enabled) in [("local", true), ("platform_h3", false), ("local", false)] {
            let settings = PanelSettings {
                generation_engine: engine.into(), compute_node_enabled: Some(enabled),
                compute_node_address: "https://node.example:8443".into(), ..PanelSettings::default()
            };
            save_settings_at(&path, &settings).unwrap();
            let restored: PanelSettings = serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
            assert_eq!(restored.generation_engine, engine);
            assert_eq!(restored.compute_node_enabled, Some(enabled));
            assert_eq!(restored.compute_node_address, "https://node.example:8443");
        }
        fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn unrelated_listener_is_not_a_project_service() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        assert!(!project_port_ready(listener.local_addr().unwrap().port(), &project_root().unwrap()));
    }
    #[test]
    fn clone_comparison_export_rejects_path_traversal() {
        assert!(valid_clone_export_id("01a0cf1e-bd94-7066-9d48-35943f2448ff"));
        assert!(!valid_clone_export_id("../other"));
        assert!(!valid_clone_export_id(""));
        let root = project_root().unwrap();
        assert!(clone_export_video_path(&root, "/outputs/../secret.mp4").is_err());
        assert!(clone_export_video_path(&root, "/outputs/folder/clip.mp4").is_err());
    }

    #[test]
    fn ownership_requires_project_path_and_service_identity() {
        let root = Path::new(r"G:\app\minimax");
        assert!(command_matches_project(r"G:\app\minimax\.venv\Scripts\python.exe -m app.server", root));
        assert!(command_matches_project(r"python G:\app\minimax\vendor\ComfyUI\main.py", root));
        assert!(!command_matches_project(r"G:\other\python.exe -m app.server", root));
        assert!(!command_matches_project(r"G:\app\minimax-other\python.exe -m app.server", root));
        assert!(!command_matches_project(r"G:\app\minimax\python.exe unrelated.py", root));
    }

    #[cfg(windows)]
    #[test]
    fn service_diagnostics_reaps_real_exit_once_and_records_stop_source() {
        let root = std::env::temp_dir().join(format!("h3-service-events-{}-{}", std::process::id(), now_ms()));
        let mut command = Command::new("cmd");
        command.args(["/C", "exit", "7"]);
        set_no_window(&mut command);
        let mut service = ManagedService::new();
        service.child = Some(command.spawn().unwrap());
        service.started_at_ms = Some(now_ms());
        service.log_root = Some(root.clone());
        let deadline = Instant::now() + Duration::from_secs(10);
        while service.child.is_some() && Instant::now() < deadline {
            reap_finished_child(&mut service);
            std::thread::sleep(Duration::from_millis(10));
        }
        assert!(service.child.is_none());
        reap_finished_child(&mut service);
        let log = fs::read_to_string(root.join("logs/desktop-service-events.jsonl")).unwrap();
        assert_eq!(log.lines().count(), 1);
        let event: Value = serde_json::from_str(log.trim()).unwrap();
        assert_eq!(event["event"], "service_exit");
        assert_eq!(event["details"]["exit_code"], 7);
        assert_eq!(event["details"]["stop_requested"], false);
        service_diagnostics::record(&root, "stop_requested", serde_json::json!({"source": "desktop.restart_service"}));
        assert!(fs::read_to_string(root.join("logs/desktop-service-events.jsonl")).unwrap().contains("desktop.restart_service"));
        fs::remove_dir_all(root).unwrap();
    }

    #[cfg(windows)]
    #[test]
    fn service_diagnostics_records_actual_targeted_stop() {
        let root = std::env::temp_dir().join(format!("h3-service-stop-{}-{}", std::process::id(), now_ms()));
        let project = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().parent().unwrap();
        let mut command = Command::new(project.join(".venv/Scripts/python.exe"));
        command.args(["-c", "import time; time.sleep(30)"])
            .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
        set_no_window(&mut command);
        let mut service = ManagedService::new();
        let child = command.spawn().unwrap();
        let pid = child.id();
        service.child = Some(child);
        service.started_at_ms = Some(now_ms());
        service.log_root = Some(root.clone());
        assert_eq!(stop_managed_service(&mut service, "desktop.restart_service"), vec![pid]);
        let log = fs::read_to_string(root.join("logs/desktop-service-events.jsonl")).unwrap();
        let rows: Vec<Value> = log.lines().map(|line| serde_json::from_str(line).unwrap()).collect();
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0]["event"], "process_stop_requested");
        assert_eq!(rows[1]["event"], "service_exit");
        assert_eq!(rows[1]["details"]["stop_source"], "desktop.restart_service");
        assert_eq!(rows[1]["details"]["stop_requested"], true);
        fs::remove_dir_all(root).unwrap();
    }

    #[cfg(windows)]
    #[test]
    fn working_directory_probe_rejects_non_service_process() {
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().parent().unwrap();
        assert!(!process_working_directory_matches_project(std::process::id(), root).unwrap());
    }

    #[cfg(windows)]
    #[test]
    #[ignore = "需要指定当前本项目服务 PID，仅做只读核验"]
    fn working_directory_probe_identifies_live_service() {
        let pid: u32 = std::env::var("MINIMAX_READ_ONLY_TEST_SERVICE_PID").unwrap().parse().unwrap();
        let root = Path::new(env!("CARGO_MANIFEST_DIR")).parent().unwrap().parent().unwrap();
        assert!(process_working_directory_matches_project(pid, root).unwrap());
        assert!(process_belongs_to_project(pid, root).unwrap());
    }

    #[test]
    fn invalid_binding_does_not_accept_empty_directory() {
        assert!(!valid_install_root(Path::new(r"G:\not-installed-minimax")));
    }

    #[test]
    fn cloud_only_install_root_needs_workbench_and_server_but_no_python() {
        let root = std::env::temp_dir().join(format!("minimax-cloud-root-{}-{}", std::process::id(), now_ms()));
        fs::create_dir_all(root.join("app")).unwrap();
        fs::write(root.join("app/server.py"), "").unwrap();
        assert!(!valid_install_root(&root));
        fs::write(root.join("MiniMax-H3-Workbench.exe"), "").unwrap();
        assert!(valid_install_root(&root));
        assert!(!auxiliary_runtime_ready(&root));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn node_client_install_root_needs_only_desktop_executable() {
        let root = std::env::temp_dir().join(format!("minimax-node-root-{}-{}", std::process::id(), now_ms()));
        fs::create_dir_all(&root).unwrap();
        fs::write(root.join("MiniMax-H3-Workbench.exe"), "").unwrap();
        assert!(valid_install_root(&root));
        assert!(!root.join("app/server.py").exists());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn node_download_uses_external_mapped_port_and_rejects_other_paths() {
        let (url, name) = node_work_url("http://203.0.113.8:45678", "/outputs/clip.mp4").unwrap();
        assert_eq!(url.as_str(), "http://203.0.113.8:45678/outputs/clip.mp4");
        assert_eq!(name, "clip.mp4");
        let image_id = "a".repeat(32);
        let image_output = format!("/api/image-studio/images/{image_id}/file");
        let (image_url, image_name) = node_work_url("http://203.0.113.8:45678", &image_output).unwrap();
        assert_eq!(image_url.as_str(), format!("http://203.0.113.8:45678{image_output}"));
        assert_eq!(image_name, format!("{image_id}.png"));
        assert!(node_work_url("http://203.0.113.8:45678", "/api/image-studio/images/../../secret/file").is_err());
        assert!(node_work_url("http://203.0.113.8:45678", "/outputs/../secret.mp4").is_err());
        assert!(node_work_url("http://user:pass@203.0.113.8:45678", "/outputs/clip.mp4").is_err());
        assert!(node_work_url("http://203.0.113.8:45678/other", "/outputs/clip.mp4").is_err());
    }

    #[test]
    fn node_download_saves_media_from_the_selected_port() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address = listener.local_addr().unwrap();
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0_u8; 1024];
            let size = stream.read(&mut request).unwrap();
            assert!(String::from_utf8_lossy(&request[..size]).starts_with("GET /outputs/clip.mp4 HTTP/1.1"));
            stream.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\n\r\nvideo").unwrap();
        });
        let directory = std::env::temp_dir().join(format!("minimax-node-download-{}-{}", std::process::id(), now_ms()));
        fs::create_dir_all(&directory).unwrap();
        let mut settings = PanelSettings::default();
        settings.download_mode = DOWNLOAD_QUICK.to_string();
        settings.download_directory = directory.to_string_lossy().to_string();
        let result = download_node_work_blocking(format!("http://{address}"), "/outputs/clip.mp4".into(), "clip.mp4".into(), settings).unwrap();
        server.join().unwrap();
        assert!(result.saved);
        assert_eq!(fs::read(result.path).unwrap(), b"video");
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn image_download_saves_original_png_and_keeps_existing_files() {
        use std::io::{Read, Write};
        let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address = server.local_addr().unwrap();
        let bytes = base64::Engine::decode(&base64::engine::general_purpose::STANDARD,
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=").unwrap();
        let expected = bytes.clone();
        let image_id = "a".repeat(32);
        let expected_path = format!("GET /api/image-studio/images/{image_id}/file ");
        let thread = std::thread::spawn(move || {
            let (mut stream, _) = server.accept().unwrap();
            let mut request = [0u8; 4096];
            let length = stream.read(&mut request).unwrap();
            assert!(String::from_utf8_lossy(&request[..length]).starts_with(&expected_path));
            write!(stream, "HTTP/1.1 200 OK\r\nContent-Type: image/png\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", bytes.len()).unwrap();
            stream.write_all(&bytes).unwrap();
        });
        let directory = std::env::temp_dir().join(format!("minimax-image-save-{}-{}", std::process::id(), now_ms()));
        fs::create_dir_all(&directory).unwrap();
        fs::write(directory.join("original.png"), b"user-file").unwrap();
        let mut settings = PanelSettings::default();
        settings.download_mode = DOWNLOAD_QUICK.into();
        settings.download_directory = directory.to_string_lossy().into();
        let result = download_node_work_blocking(format!("http://{address}"),
            format!("/api/image-studio/images/{image_id}/file"), "original.png".into(), settings).unwrap();
        thread.join().unwrap();
        assert!(result.saved);
        assert_eq!(fs::read(result.path).unwrap(), expected);
        assert_eq!(fs::read(directory.join("original.png")).unwrap(), b"user-file");
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn fuzzy_install_path_finds_nearest_roots_and_keeps_ambiguous_candidates() {
        let unique = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let base = std::env::temp_dir().join(format!("minimax-install-scan-{}-{unique}", std::process::id()));
        let venv_root = base.join("MiniMax H3");
        let runtime_root = base.join("minimax-alt");
        for root in [&venv_root, &runtime_root] {
            fs::create_dir_all(root.join("app")).unwrap();
            fs::create_dir_all(root.join("scripts")).unwrap();
            fs::write(root.join("app/server.py"), "").unwrap();
            fs::write(root.join("scripts/start_web.ps1"), "").unwrap();
        }
        fs::create_dir_all(venv_root.join(".venv/Scripts")).unwrap();
        fs::write(venv_root.join(".venv/Scripts/python.exe"), "").unwrap();
        fs::create_dir_all(runtime_root.join("runtime/python")).unwrap();
        fs::write(runtime_root.join("runtime/python/python.exe"), "").unwrap();
        fs::create_dir_all(venv_root.join("vendor/ComfyUI")).unwrap();

        assert_eq!(resolve_install_candidates(&venv_root.join("vendor/ComfyUI")).unwrap(), vec![venv_root.clone()]);
        let found = resolve_install_candidates(&base).unwrap().into_iter().collect::<HashSet<_>>();
        assert_eq!(found, HashSet::from([venv_root, runtime_root]));
        fs::remove_dir_all(base).unwrap();
    }

    #[cfg(windows)]
    #[test]
    fn empty_listening_port_is_not_an_error() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        assert!(pids_listening_on_port(port).unwrap().contains(&std::process::id()));
        drop(listener);
        assert!(pids_listening_on_port(port).unwrap().is_empty());
    }

    #[cfg(windows)]
    #[test]
    fn virtualenv_listener_can_be_identified_and_stopped() {
        use std::io::BufRead;
        let root = std::env::temp_dir().join(format!("minimax-owned-port-{}-{}",std::process::id(),now_ms()));
        fs::create_dir_all(root.join("app")).unwrap();
        fs::write(root.join("app/__init__.py"), "").unwrap();
        fs::write(root.join("app/server.py"), "import socket,time\ns=socket.socket();s.bind(('127.0.0.1',0));s.listen();print(s.getsockname()[1],flush=True);time.sleep(30)\n").unwrap();
        let mut command = Command::new(service_upgrade::python(&project_root().unwrap()).unwrap());
        command.args(["-u", "-m", "app.server"]).current_dir(&root)
            .stdout(Stdio::piped()).stderr(Stdio::null());
        set_no_window(&mut command);
        let mut child = command.spawn().unwrap();
        let mut line = String::new();
        std::io::BufReader::new(child.stdout.take().unwrap()).read_line(&mut line).unwrap();
        let port: u16 = line.trim().parse().unwrap();
        let pids = pids_listening_on_port(port).unwrap();
        assert!(!pids.is_empty());
        for pid in &pids {
            assert!(process_belongs_to_project(*pid, &root).unwrap());
        }
        let state = Arc::new(Mutex::new(ManagedService::new()));
        let stopped = stop_services_for_root(&state, "test.owned.port.stop", &root).unwrap();
        assert!(pids.iter().all(|pid| stopped.contains(pid)));
        child.wait().unwrap();
        assert!(!port_ready(port));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn atomic_settings_save_replaces_existing_file_without_partial_json() {
        let dir = std::env::temp_dir().join(format!(
            "minimax-settings-{}-{}",
            std::process::id(),
            now_ms()
        ));
        fs::create_dir_all(&dir).unwrap();
        let path = dir.join("settings.json");
        let mut settings = PanelSettings::default();
        settings.default_steps = 27;
        settings.workbench_reference_model = "ref2va".to_string();
        settings.cloud_clone_reference_type = "depth".to_string();
        settings.preflight_enabled = false;
        settings.free_gpu_cache_after_task = true;
        save_settings_at(&path, &settings).unwrap();
        let reader_path = path.clone();
        let reader = std::thread::spawn(move || {
            for _ in 0..500 {
                let text = fs::read_to_string(&reader_path).unwrap();
                let _: PanelSettings = serde_json::from_str(&text).unwrap();
            }
        });
        for i in 0..30 {
            settings.acceleration_mode = if i % 2 == 0 {
                "turbo_8step"
            } else {
                "turbo_8step_sage"
            }
            .to_string();
            save_settings_at(&path, &settings).unwrap();
        }
        reader.join().unwrap();
        let saved: PanelSettings =
            serde_json::from_str(&fs::read_to_string(&path).unwrap()).unwrap();
        assert_eq!(saved.acceleration_mode, "turbo_8step_sage");
        assert_eq!(saved.default_steps, 27);
        assert_eq!(saved.workbench_reference_model, "ref2va");
        assert_eq!(saved.cloud_clone_reference_type, "depth");
        assert!(!saved.preflight_enabled);
        assert!(saved.free_gpu_cache_after_task);
        fs::remove_file(path).unwrap();
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn old_settings_default_sage_attention_to_enabled() {
        let settings: PanelSettings =
            serde_json::from_str(r#"{"close_behavior":"stop_service_and_exit"}"#)
                .expect("old settings should remain compatible");

        assert_eq!(settings.close_behavior, CLOSE_AND_STOP);
        assert_eq!(settings.acceleration_mode, "sage_attention");
        assert_eq!(settings.workbench_reference_model, "fl2va");
        assert_eq!(settings.cloud_clone_reference_type, "source");
        assert!(settings.sage_attention_enabled);
        assert_eq!(settings.default_steps, 12);
        assert!(settings.preflight_enabled);
        assert!(!settings.free_gpu_cache_after_task);
        assert!(serde_json::to_value(&settings).unwrap().get("prestart_comfyui").is_none());
        assert!(settings.f11_fullscreen_enabled);
        assert!(!settings.reduce_motion);
        assert!(!settings.nsfw_enabled);
        assert_eq!(settings.nsfw_profile, "aftermidnight");
        assert_eq!(settings.vram_reserve_gb, 0.0);
        assert_eq!(settings.download_mode, DOWNLOAD_MANUAL);
        assert!(settings.download_directory.is_empty());
    }

    #[test]
    fn quick_download_keeps_existing_files() {
        let directory = std::env::temp_dir().join(format!(
            "minimax-download-path-{}-{}",
            std::process::id(),
            now_ms()
        ));
        fs::create_dir_all(&directory).unwrap();
        fs::write(directory.join("work.mp4"), "original").unwrap();
        fs::write(directory.join("work (1).mp4"), "first copy").unwrap();
        assert_eq!(
            available_download_path(&directory, "work.mp4"),
            directory.join("work (2).mp4")
        );
        assert_eq!(
            available_download_path(&directory, "new.mp4"),
            directory.join("new.mp4")
        );
        fs::remove_dir_all(directory).unwrap();
    }

    #[test]
    fn vram_headroom_accepts_control_panel_choices_only() {
        for value in [0.0, 1.0, 2.0, 3.0, 4.0] {
            assert!(valid_vram_reserve(value));
        }
        for value in [-1.0, 0.5, 5.0, f64::NAN] {
            assert!(!valid_vram_reserve(value));
        }
    }

    #[test]
    fn nsfw_profiles_are_strict_and_default_to_aftermidnight() {
        assert!(valid_nsfw_profile("aftermidnight"));
        assert!(valid_nsfw_profile("naughtytimes_standard"));
        assert!(valid_nsfw_profile("naughtytimes"));
        assert!(!valid_nsfw_profile("naughty_times"));
        assert_eq!(PanelSettings::default().nsfw_profile, "aftermidnight");
    }

    #[test]
    fn canvas_url_tracks_acceleration_setting() {
        assert_eq!(
            canvas_url("sage_attention"),
            format!("{}/?minimax_workflow=sage", comfy_url())
        );
        assert_eq!(
            canvas_url("standard"),
            format!("{}/?minimax_workflow=standard", comfy_url())
        );
        assert_eq!(
            canvas_url("turbo_8step"),
            format!("{}/?minimax_workflow=turbo", comfy_url())
        );
    }

    #[test]
    fn ready_port_is_detected_before_startup_timeout() {
        let listener = std::net::TcpListener::bind((WEB_HOST, 0))
            .expect("test listener should bind to an available port");
        let port = listener
            .local_addr()
            .expect("test listener should expose its address")
            .port();

        assert!(wait_for_port_ready(port, Duration::from_millis(50)));
    }

    #[test]
    fn assistant_base_url_is_normalized_for_common_inputs() {
        assert_eq!(
            normalize_openai_base_url("api.example.com").unwrap(),
            "https://api.example.com/v1"
        );
        assert_eq!(
            normalize_openai_base_url("https://api.example.com/v1/responses").unwrap(),
            "https://api.example.com/v1"
        );
        assert_eq!(
            normalize_openai_base_url("https://api.example.com/v1/models/").unwrap(),
            "https://api.example.com/v1"
        );
        assert!(normalize_openai_base_url("  ").is_err());
    }

    #[test]
    fn assistant_models_request_sends_auth_and_parses_models() {
        let listener = std::net::TcpListener::bind((WEB_HOST, 0)).unwrap();
        let address = listener.local_addr().unwrap();
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0_u8; 2048];
            let read = stream.read(&mut request).unwrap();
            let request = String::from_utf8_lossy(&request[..read]);
            assert!(request.starts_with("GET /v1/models HTTP/1.1"));
            assert!(request
                .to_ascii_lowercase()
                .contains("authorization: bearer test-key"));
            let body = r#"{"data":[{"id":"model-b"},{"id":"model-a"},{"id":"model-a"}]}"#;
            write!(
                stream,
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                body.len(),
                body
            )
            .unwrap();
        });

        let result = request_assistant_models(AssistantApiRequest {
            base_url: address.to_string(),
            api_key: "test-key".to_string(),
        })
        .unwrap();
        server.join().unwrap();

        assert_eq!(result.normalized_base_url, format!("http://{address}/v1"));
        assert_eq!(result.models, ["model-a", "model-b"]);
    }
}

#[cfg(test)]
mod cloud_local_scope_tests {
    use super::*;
    #[test]
    fn local_file_pagination_excludes_other_accounts_and_legacy_unknown_cloud_files() {
        let root=std::env::temp_dir().join(format!("minimax-owner-files-{}",now_ms()));
        fs::create_dir_all(root.join("outputs/web")).unwrap();fs::create_dir_all(root.join("config")).unwrap();
        for file in ["alice.mp4","bob.mp4","local.mp4","优云H3-unknown.mp4"]{fs::write(root.join("outputs/web").join(file),b"fixture").unwrap();}
        fs::write(root.join("config/cloud-h3-tasks.json"),serde_json::json!([
            {"id":"a","filename":"alice.mp4","cloud":true,"provider":"platform","ownerId":"alice"},
            {"id":"b","filename":"bob.mp4","cloud":true,"provider":"platform","ownerId":"bob"}
        ]).to_string()).unwrap();
        let data=local_work_items(&root,0,1,"desc","","video",&serde_json::json!({"engine":"platform_h3","ownerId":"alice"})).unwrap();
        assert_eq!(data["total"],1);assert_eq!(data["items"][0]["filename"],"alice.mp4");
        let logged_out=local_work_items(&root,0,100,"desc","","all",&serde_json::json!({"engine":"platform_h3"})).unwrap();
        assert_eq!(logged_out["total"],0);
        fs::remove_dir_all(root).unwrap();
    }
}
