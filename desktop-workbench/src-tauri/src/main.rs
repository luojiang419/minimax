#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod assistant;
mod updater;
mod updater_session;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::{HashSet, VecDeque};
use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager, WindowEvent,
};

const WEB_HOST: &str = "127.0.0.1";
const WEB_PORT: u16 = 7860;
const COMFY_PORT: u16 = 8188;
const WEB_URL: &str = "http://127.0.0.1:7860";
const COMFY_URL: &str = "http://127.0.0.1:8188";
const CLOSE_TO_TRAY: &str = "minimize_to_tray";
const CLOSE_AND_STOP: &str = "stop_service_and_exit";
const DOWNLOAD_MANUAL: &str = "manual";
const DOWNLOAD_QUICK: &str = "quick";
const LOCAL_WORK_VIDEO_SUFFIXES: [&str; 4] = ["mp4", "webm", "mov", "mkv"];

struct ManagedService {
    child: Option<Child>,
    started_at_ms: Option<u128>,
}

impl ManagedService {
    fn new() -> Self {
        Self {
            child: None,
            started_at_ms: None,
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
    let mut url = raw.trim().trim_end_matches('/').to_string();
    if url.is_empty() {
        return Err("请填写服务地址".to_string());
    }
    if !url.starts_with("http://") && !url.starts_with("https://") {
        url = format!("http://{url}");
    }
    for suffix in ["/responses", "/chat/completions", "/models"] {
        if url.to_ascii_lowercase().ends_with(suffix) {
            url.truncate(url.len() - suffix.len());
            break;
        }
    }
    if !url.to_ascii_lowercase().ends_with("/v1") {
        url.push_str("/v1");
    }
    Ok(url)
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

struct ManagedDramaService {
    child: Option<Child>,
}

impl ManagedDramaService {
    fn new() -> Self { Self { child: None } }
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
    close_behavior: String,
    acceleration_mode: String,
    sage_attention_enabled: bool,
    default_steps: u32,
    preflight_enabled: bool,
    free_gpu_cache_after_task: bool,
    prestart_comfyui: bool,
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
            close_behavior: CLOSE_TO_TRAY.to_string(),
            acceleration_mode: "sage_attention".to_string(),
            sage_attention_enabled: true,
            default_steps: 12,
            preflight_enabled: true,
            free_gpu_cache_after_task: false,
            prestart_comfyui: true,
            f11_fullscreen_enabled: true,
            reduce_motion: false,
            nsfw_enabled: false,
            nsfw_profile: "aftermidnight".to_string(),
            download_mode: DOWNLOAD_MANUAL.to_string(),
            download_directory: String::new(),
            vram_reserve_gb: 2.0,
        }
    }
}

#[derive(Serialize)]
struct DownloadResult {
    saved: bool,
    path: String,
}

type ServiceState = Arc<Mutex<ManagedService>>;
type DramaServiceState = Arc<Mutex<ManagedDramaService>>;
type SettingsState = Mutex<PanelSettings>;

fn local_drama_runtime_root() -> Result<PathBuf, String> {
    let exe = std::env::current_exe().map_err(|err| format!("读取程序路径失败：{err}"))?;
    let installed = exe.parent().ok_or_else(|| "读取安装目录失败".to_string())?.join("LocalMiniDrama");
    if installed.join("runtime/node.exe").is_file() && installed.join("backend/server.js").is_file() { return Ok(installed); }
    let dev = project_root()?.join("LocalMiniDrama");
    if dev.join("backend-node/src/server.js").is_file() { return Ok(dev); }
    Err("短剧助手运行时不完整，请重新安装工作台".to_string())
}

fn local_drama_paths(_app: &AppHandle) -> Result<(PathBuf, PathBuf, PathBuf, PathBuf), String> {
    let runtime = local_drama_runtime_root()?;
    let install_root = runtime.parent().ok_or_else(|| "读取短剧安装目录失败".to_string())?;
    let user_root = install_root.join("data").join("local-mini-drama");
    let backend = if runtime.join("backend/server.js").is_file() { runtime.join("backend") } else { runtime.join("backend-node") };
    let node = if runtime.join("runtime/node.exe").is_file() { runtime.join("runtime/node.exe") } else { PathBuf::from("node") };
    Ok((user_root, backend, runtime.join("frontweb/dist"), node))
}

fn ensure_local_drama_user_data(user_root: &Path, backend: &Path) -> Result<(), String> {
    for directory in [user_root.to_path_buf(), user_root.join("configs"), user_root.join("data"), user_root.join("logs")] {
        fs::create_dir_all(directory).map_err(|err| format!("创建短剧数据目录失败：{err}"))?;
    }
    let config = user_root.join("configs/config.yaml");
    if !config.is_file() { fs::copy(backend.join("configs/config.yaml"), config).map_err(|err| format!("初始化短剧配置失败：{err}"))?; }
    Ok(())
}

fn local_drama_ready() -> bool {
    TcpStream::connect_timeout(&"127.0.0.1:5679".parse().unwrap(), Duration::from_millis(300)).is_ok()
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct DramaH3Settings {
    base_url: String,
    model: String,
    configured: bool,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct SaveDramaH3Settings {
    base_url: String,
    api_key: String,
    model: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct WorkbenchDramaProvider {
    id: String,
    #[serde(default)]
    name: String,
    base_url: String,
    api_type: String,
    models: Vec<String>,
    default_model: String,
    api_key: String,
}

#[derive(Deserialize)]
struct SyncDramaAssistantProviders {
    providers: Vec<WorkbenchDramaProvider>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct UpdateDramaAssistantProvider {
    id: i64,
    provider: WorkbenchDramaProvider,
}

fn drama_api_value(method: &str, path: &str, body: Option<Value>) -> Result<Value, String> {
    let url = format!("http://127.0.0.1:5679/api/v1{path}");
    let request = match method {
        "GET" => ureq::get(&url),
        "POST" => ureq::post(&url),
        "PUT" => ureq::put(&url),
        "DELETE" => ureq::delete(&url),
        _ => return Err("短剧配置请求方法无效".to_string()),
    };
    let response = if let Some(body) = body {
        request.set("Content-Type", "application/json").send_json(body)
    } else {
        request.call()
    }.map_err(|err| format!("访问短剧配置失败：{err}"))?;
    response.into_json::<Value>().map_err(|err| format!("解析短剧配置失败：{err}"))
}

fn h3_config_from_api() -> Result<(Option<i64>, DramaH3Settings), String> {
    let value = drama_api_value("GET", "/ai-configs?service_type=video", None)?;
    let configs = value.pointer("/data").and_then(Value::as_array).ok_or_else(|| "短剧配置响应无效".to_string())?;
    let config = configs.iter().find(|item| item.get("provider").and_then(Value::as_str) == Some("minimax_h3"));
    let Some(config) = config else {
        return Ok((None, DramaH3Settings { base_url: "https://api.minimaxi.com".to_string(), model: "MiniMax-H3".to_string(), configured: false }));
    };
    Ok((
        config.get("id").and_then(Value::as_i64),
        DramaH3Settings {
            base_url: config.get("base_url").and_then(Value::as_str).unwrap_or("https://api.minimaxi.com").to_string(),
            model: config.get("default_model").and_then(Value::as_str).unwrap_or("MiniMax-H3").to_string(),
            configured: !config.get("api_key").and_then(Value::as_str).unwrap_or("").trim().is_empty(),
        },
    ))
}

fn ensure_local_drama_h3_config() -> Result<(), String> {
    if h3_config_from_api()?.0.is_some() { return Ok(()); }
    drama_api_value("POST", "/ai-configs", Some(serde_json::json!({
        "service_type": "video", "name": "MiniMax H3", "provider": "minimax_h3", "api_protocol": "minimax_h3",
        "base_url": "https://api.minimaxi.com", "api_key": "", "model": ["MiniMax-H3"], "default_model": "MiniMax-H3",
        "endpoint": "/v2/video_generation", "query_endpoint": "/v2/query/video_generation?task_id={taskId}", "is_default": true
    })))?;
    Ok(())
}

fn sync_workbench_assistant_providers(request: SyncDramaAssistantProviders) -> Result<(), String> {
    let value = drama_api_value("GET", "/ai-configs?service_type=text", None)?;
    let existing = value.pointer("/data").and_then(Value::as_array).ok_or_else(|| "短剧配置响应无效".to_string())?;
    let providers: Vec<_> = request.providers.into_iter()
        .filter(|item| !item.id.trim().is_empty() && !item.base_url.trim().is_empty() && !item.default_model.trim().is_empty())
        .collect();
    let managed_names: HashSet<String> = providers.iter()
        .map(|provider| format!("工作台 AI 助手 · {}", provider.id))
        .collect();

    for provider in providers {
        let name = format!("工作台 AI 助手 · {}", provider.id);
        let models: Vec<String> = provider.models.into_iter().filter(|model| !model.trim().is_empty()).collect();
        let mut body = serde_json::json!({
            "service_type": "text", "provider": "openai", "name": name, "base_url": provider.base_url.trim(),
            "model": models, "default_model": provider.default_model.trim(),
            "endpoint": "/chat/completions", "is_default": false,
            "settings": serde_json::json!({"workbench_api_type": provider.api_type}).to_string()
        });
        if !provider.api_key.trim().is_empty() {
            body["api_key"] = Value::String(provider.api_key.trim().to_string());
        }
        if let Some(id) = existing.iter().find(|item| item.get("name").and_then(Value::as_str) == Some(name.as_str())).and_then(|item| item.get("id").and_then(Value::as_i64)) {
            drama_api_value("PUT", &format!("/ai-configs/{id}"), Some(body))?;
        } else {
            drama_api_value("POST", "/ai-configs", Some(body))?;
        }
    }

    // 工作台是这些托管配置的唯一来源，已删除的本机配置也必须从短剧端移除。
    for id in existing.iter()
        .filter(|item| item.get("name").and_then(Value::as_str).is_some_and(|name| name.starts_with("工作台 AI 助手 · ")))
        .filter(|item| !item.get("name").and_then(Value::as_str).is_some_and(|name| managed_names.contains(name)))
        .filter_map(|item| item.get("id").and_then(Value::as_i64)) {
        drama_api_value("DELETE", &format!("/ai-configs/{id}"), None)?;
    }
    Ok(())
}

fn drama_assistant_providers() -> Result<Vec<Value>, String> {
    let value = drama_api_value("GET", "/ai-configs?service_type=text", None)?;
    let configs = value.pointer("/data").and_then(Value::as_array).ok_or_else(|| "短剧配置响应无效".to_string())?;
    Ok(configs.iter().filter_map(|config| {
        let id = config.get("id").and_then(Value::as_i64)?;
        let name = config.get("name").and_then(Value::as_str)?.trim();
        if name.starts_with("工作台 AI 助手 · ") { return None; }
        let base_url = config.get("base_url").and_then(Value::as_str)?.trim();
        let default_model = config.get("default_model").and_then(Value::as_str)?.trim();
        if base_url.is_empty() || default_model.is_empty() { return None; }
        let models = config.get("model").and_then(Value::as_array).cloned().unwrap_or_default();
        Some(serde_json::json!({
            "id": format!("drama-{id}"), "dramaId": id, "source": "drama", "name": name,
            "baseUrl": base_url, "apiKey": config.get("api_key").and_then(Value::as_str).unwrap_or(""),
            "apiType": "OpenAI Chat Completions API", "models": models, "defaultModel": default_model,
            "enabled": config.get("is_active").and_then(Value::as_bool).unwrap_or(true)
        }))
    }).collect())
}

#[tauri::command]
async fn update_drama_assistant_provider(app: AppHandle, state: tauri::State<'_, DramaServiceState>, request: UpdateDramaAssistantProvider) -> Result<(), String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || update_drama_assistant_provider_blocking(&app, &state, request)).await.map_err(|err| format!("更新短剧 AI 助手异常结束：{err}"))?
}

fn update_drama_assistant_provider_blocking(app: &AppHandle, state: &DramaServiceState, request: UpdateDramaAssistantProvider) -> Result<(), String> {
    start_local_drama_blocking(app, state)?;
    let provider = request.provider;
    let mut body = serde_json::json!({
        "name": provider.name.trim(), "base_url": provider.base_url.trim(), "model": provider.models,
        "default_model": provider.default_model.trim(), "is_active": true, "endpoint": "/chat/completions"
    });
    if !provider.api_key.trim().is_empty() { body["api_key"] = Value::String(provider.api_key); }
    drama_api_value("PUT", &format!("/ai-configs/{}", request.id), Some(body))?;
    Ok(())
}

#[tauri::command]
async fn delete_drama_assistant_provider(app: AppHandle, state: tauri::State<'_, DramaServiceState>, id: i64) -> Result<(), String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        start_local_drama_blocking(&app, &state)?;
        drama_api_value("DELETE", &format!("/ai-configs/{id}"), None).map(|_| ())
    }).await.map_err(|err| format!("删除短剧 AI 助手异常结束：{err}"))?
}

fn start_local_drama_blocking(app: &AppHandle, state: &DramaServiceState) -> Result<(), String> {
    let mut service = state.lock().map_err(|_| "短剧服务状态锁定失败".to_string())?;
    if let Some(child) = service.child.as_mut() {
        if child.try_wait().map_err(|err| format!("检查短剧服务失败：{err}"))?.is_some() { service.child = None; }
    }
    if service.child.is_some() || local_drama_ready() {
        drop(service);
        ensure_local_drama_h3_config()?;
        return Ok(());
    }
    let (user_root, backend, web_dist, node) = local_drama_paths(app)?;
    ensure_local_drama_user_data(&user_root, &backend)?;
    if !web_dist.join("index.html").is_file() { return Err("短剧助手前端资源不完整，请重新安装工作台".to_string()); }
    let log = OpenOptions::new().create(true).append(true).open(user_root.join("logs/server.log")).map_err(|err| format!("打开短剧服务日志失败：{err}"))?;
    let log_err = log.try_clone().map_err(|err| format!("复制短剧服务日志句柄失败：{err}"))?;
    let mut command = Command::new(node);
    let server = if backend.join("server.js").is_file() { backend.join("server.js") } else { backend.join("src/server.js") };
    command.arg(server).current_dir(&user_root).env("WEB_DIST_PATH", web_dist).env("PORT", "5679").env_remove("NODE_OPTIONS").stdin(Stdio::null()).stdout(Stdio::from(log)).stderr(Stdio::from(log_err));
    #[cfg(windows)]
    { use std::os::windows::process::CommandExt; command.creation_flags(0x08000000); }
    service.child = Some(command.spawn().map_err(|err| format!("启动完整短剧服务失败：{err}"))?);
    drop(service);
    let deadline = Instant::now() + Duration::from_secs(20);
    while Instant::now() < deadline {
        if local_drama_ready() { ensure_local_drama_h3_config()?; return Ok(()); }
        std::thread::sleep(Duration::from_millis(200));
    }
    Err("短剧服务启动超时，请查看用户数据目录中的 local-mini-drama\\logs\\server.log".to_string())
}

#[tauri::command]
async fn get_drama_h3_settings(app: AppHandle, state: tauri::State<'_, DramaServiceState>) -> Result<DramaH3Settings, String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        start_local_drama_blocking(&app, &state)?;
        h3_config_from_api().map(|(_, settings)| settings)
    }).await.map_err(|err| format!("读取短剧 H3 配置异常结束：{err}"))?
}

#[tauri::command]
async fn save_drama_h3_settings(app: AppHandle, state: tauri::State<'_, DramaServiceState>, request: SaveDramaH3Settings) -> Result<DramaH3Settings, String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        start_local_drama_blocking(&app, &state)?;
        let (id, current) = h3_config_from_api()?;
        let base_url = if request.base_url.trim().is_empty() { "https://api.minimaxi.com" } else { request.base_url.trim() };
        let model = if request.model.trim().is_empty() { "MiniMax-H3" } else { request.model.trim() };
        let mut body = serde_json::json!({"name":"MiniMax H3", "provider":"minimax_h3", "api_protocol":"minimax_h3", "base_url":base_url, "model":[model], "default_model":model, "endpoint":"/v2/video_generation", "query_endpoint":"/v2/query/video_generation?task_id={taskId}", "is_default":true});
        if !request.api_key.trim().is_empty() { body["api_key"] = Value::String(request.api_key.trim().to_string()); }
        if let Some(id) = id { drama_api_value("PUT", &format!("/ai-configs/{id}"), Some(body))?; } else {
            if body.get("api_key").is_none() { body["api_key"] = Value::String(String::new()); }
            body["service_type"] = Value::String("video".to_string());
            drama_api_value("POST", "/ai-configs", Some(body))?;
        }
        let (_, mut saved) = h3_config_from_api()?;
        if request.api_key.trim().is_empty() { saved.configured = current.configured; }
        Ok(saved)
    }).await.map_err(|err| format!("保存短剧 H3 配置异常结束：{err}"))?
}

#[tauri::command]
async fn sync_drama_assistant_providers(app: AppHandle, state: tauri::State<'_, DramaServiceState>, request: SyncDramaAssistantProviders) -> Result<(), String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        start_local_drama_blocking(&app, &state)?;
        sync_workbench_assistant_providers(request)
    }).await.map_err(|err| format!("同步 AI 助手异常结束：{err}"))?
}

#[tauri::command]
async fn list_drama_assistant_providers(app: AppHandle, state: tauri::State<'_, DramaServiceState>) -> Result<Vec<Value>, String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || { start_local_drama_blocking(&app, &state)?; drama_assistant_providers() }).await.map_err(|err| format!("读取短剧 AI 助手异常结束：{err}"))?
}

fn drama_video_items() -> Result<Vec<Value>, String> {
    let value = drama_api_value("GET", "/videos?status=completed&page_size=100", None)?;
    let items = value.pointer("/data/items").and_then(Value::as_array).ok_or_else(|| "短剧视频响应无效".to_string())?;
    Ok(items.iter().filter_map(|item| {
        let id = item.get("id").and_then(Value::as_i64)?;
        let local_path = item.get("local_path").and_then(Value::as_str)?.replace('\\', "/");
        if local_path.is_empty() || local_path.split('/').any(|part| part == "..") { return None; }
        let video_url = item.get("video_url").and_then(Value::as_str).unwrap_or("");
        let filename = Path::new(&local_path).file_name()?.to_string_lossy().to_string();
        Some(serde_json::json!({"id": format!("drama-video-{id}"), "filename": filename, "prompt": item.get("prompt").and_then(Value::as_str).unwrap_or(""), "output": video_url, "externalUrl": video_url, "localPath": local_path, "source": "drama", "duration": "短剧", "resolution": "短剧助手", "completed_at": item.get("completed_at").and_then(Value::as_str).unwrap_or(""), "created_at": item.get("created_at").and_then(Value::as_str).unwrap_or("")}))
    }).collect())
}

#[tauri::command]
async fn list_drama_video_works(app: AppHandle, state: tauri::State<'_, DramaServiceState>) -> Result<Vec<Value>, String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || { start_local_drama_blocking(&app, &state)?; drama_video_items() }).await.map_err(|err| format!("读取短剧作品异常结束：{err}"))?
}

#[tauri::command]
async fn open_drama_video_path(app: AppHandle, local_path: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let (user_root, _, _, _) = local_drama_paths(&app)?;
        let relative = Path::new(&local_path);
        if relative.is_absolute() || relative.components().any(|part| matches!(part, std::path::Component::ParentDir)) { return Err("短剧视频路径无效".to_string()); }
        let path = user_root.join("data/storage").join(relative);
        if !path.is_file() { return Err("短剧视频文件不存在".to_string()); }
        #[cfg(windows)] { Command::new("explorer.exe").arg(format!("/select,{}", path.display())).spawn().map_err(|err| format!("打开视频目录失败：{err}"))?; }
        #[cfg(not(windows))] { open_target(&path.to_string_lossy())?; }
        Ok(())
    }).await.map_err(|err| format!("打开短剧视频目录异常结束：{err}"))?
}

#[tauri::command]
async fn open_work_video_path(source_filename: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let name = Path::new(&source_filename).file_name().ok_or_else(|| "作品文件名无效".to_string())?;
        let path = project_root()?.join("outputs/web").join(name);
        if !path.is_file() { return Err("作品视频文件不存在".to_string()); }
        #[cfg(windows)] { Command::new("explorer.exe").arg(format!("/select,{}", path.display())).spawn().map_err(|err| format!("打开视频目录失败：{err}"))?; }
        #[cfg(not(windows))] { open_target(&path.to_string_lossy())?; }
        Ok(())
    }).await.map_err(|err| format!("打开作品视频目录异常结束：{err}"))?
}

fn local_work_items(offset: usize, limit: usize, order: &str, query: &str) -> Result<Value, String> {
    if limit == 0 || limit > 100 { return Err("作品分页数量必须在 1 到 100 之间".to_string()); }
    if !matches!(order, "asc" | "desc") { return Err("作品排序只支持 asc 或 desc".to_string()); }

    let root = project_root()?;
    let output_dir = root.join("outputs").join("web");
    let metadata_by_filename = fs::read_to_string(root.join("outputs").join("works.json"))
        .ok().and_then(|text| serde_json::from_str::<Value>(&text).ok())
        .and_then(|value| value.as_array().cloned()).unwrap_or_default().into_iter()
        .filter_map(|item| {
            let filename = item.get("filename")?.as_str()?.to_string();
            Path::new(&filename)
                .file_name()
                .and_then(|name| name.to_str())
                .map(|name| (name.to_string(), item))
        }).collect::<std::collections::HashMap<_, _>>();
    let query = query.trim().to_lowercase();
    let mut files = Vec::new();
    if let Ok(entries) = fs::read_dir(&output_dir) {
        for entry in entries.flatten() {
            let path = entry.path();
            if !path.is_file() || !path.extension().and_then(|ext| ext.to_str()).map(|ext| LOCAL_WORK_VIDEO_SUFFIXES.contains(&ext.to_ascii_lowercase().as_str())).unwrap_or(false) { continue; }
            let filename = entry.file_name().to_string_lossy().to_string();
            let metadata = metadata_by_filename.get(&filename);
            let prompt = metadata.and_then(|item| item.get("prompt")).and_then(Value::as_str).unwrap_or("");
            if !query.is_empty() && !filename.to_lowercase().contains(&query) && !prompt.to_lowercase().contains(&query) { continue; }
            let modified_at = path.metadata().and_then(|value| value.modified()).ok()
                .and_then(|value| value.duration_since(UNIX_EPOCH).ok()).map(|value| value.as_secs_f64()).unwrap_or(0.0);
            files.push((path, filename, modified_at));
        }
    }
    files.sort_by(|left, right| {
        let comparison = left.2.partial_cmp(&right.2).unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| left.1.to_lowercase().cmp(&right.1.to_lowercase()));
        if order == "desc" { comparison.reverse() } else { comparison }
    });
    let total = files.len();
    let items = files.into_iter().skip(offset).take(limit).map(|(path, filename, modified_at)| {
        let metadata = metadata_by_filename
            .get(&filename)
            .cloned()
            .unwrap_or_else(|| serde_json::json!({}));
        let mut item = metadata.as_object().cloned().unwrap_or_default();
        item.insert("id".to_string(), item.get("id").cloned().unwrap_or_else(|| Value::String(format!("file:{filename}"))));
        item.insert("filename".to_string(), Value::String(filename));
        item.insert("localPath".to_string(), Value::String(path.to_string_lossy().to_string()));
        item.insert("offline".to_string(), Value::Bool(true));
        item.insert("thumbnail_version".to_string(), Value::String(modified_at.to_string()));
        item.entry("created_at".to_string()).or_insert_with(|| serde_json::json!(modified_at));
        Value::Object(item)
    }).collect::<Vec<_>>();
    Ok(serde_json::json!({"items": items, "total": total, "offset": offset, "limit": limit, "order": order}))
}

#[tauri::command]
async fn list_local_works(offset: usize, limit: usize, order: String, query: String) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || local_work_items(offset, limit, &order, &query))
        .await.map_err(|err| format!("读取本地作品异常结束：{err}"))?
}

#[tauri::command]
async fn open_local_drama(app: AppHandle, state: tauri::State<'_, DramaServiceState>) -> Result<(), String> {
    let state = Arc::clone(state.inner());
    let app_for_start = app.clone();
    tauri::async_runtime::spawn_blocking(move || start_local_drama_blocking(&app_for_start, &state)).await.map_err(|err| format!("短剧服务启动任务异常结束：{err}"))??;
    if let Some(window) = app.get_webview_window("local-mini-drama") {
        window.show().map_err(|err| format!("显示短剧窗口失败：{err}"))?;
        window.set_focus().map_err(|err| format!("聚焦短剧窗口失败：{err}"))?;
        return Ok(());
    }
    let url = "http://127.0.0.1:5679".parse().map_err(|err| format!("短剧地址无效：{err}"))?;
    tauri::WebviewWindowBuilder::new(&app, "local-mini-drama", tauri::WebviewUrl::External(url)).title("本地短剧助手").inner_size(1440.0, 920.0).min_inner_size(900.0, 620.0).build().map_err(|err| format!("创建短剧窗口失败：{err}"))?;
    Ok(())
}

#[tauri::command]
async fn open_local_drama_config(app: AppHandle, state: tauri::State<'_, DramaServiceState>) -> Result<(), String> {
    let state = Arc::clone(state.inner());
    let app_for_start = app.clone();
    tauri::async_runtime::spawn_blocking(move || start_local_drama_blocking(&app_for_start, &state)).await.map_err(|err| format!("短剧服务启动任务异常结束：{err}"))??;
    if let Some(window) = app.get_webview_window("local-mini-drama-config") {
        window.show().map_err(|err| format!("显示短剧配置窗口失败：{err}"))?;
        window.set_focus().map_err(|err| format!("聚焦短剧配置窗口失败：{err}"))?;
        return Ok(());
    }
    let url = "http://127.0.0.1:5679/ai-config".parse().map_err(|err| format!("短剧配置地址无效：{err}"))?;
    tauri::WebviewWindowBuilder::new(&app, "local-mini-drama-config", tauri::WebviewUrl::External(url)).title("本地短剧助手 AI 配置").inner_size(1180.0, 860.0).min_inner_size(820.0, 620.0).build().map_err(|err| format!("创建短剧配置窗口失败：{err}"))?;
    Ok(())
}

#[tauri::command]
async fn start_service(
    state: tauri::State<'_, ServiceState>,
    settings: tauri::State<'_, SettingsState>,
) -> Result<CommandResult, String> {
    let state = Arc::clone(state.inner());
    let prestart_comfyui = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?
        .prestart_comfyui;
    tauri::async_runtime::spawn_blocking(move || start_service_blocking(&state, prestart_comfyui))
        .await
        .map_err(|err| format!("启动任务异常结束：{err}"))?
}

fn start_service_blocking(
    state: &ServiceState,
    prestart_comfyui: bool,
) -> Result<CommandResult, String> {
    let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
    reap_finished_child(&mut service);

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
        service.child = Some(child);
    }
    drop(service);

    wait_for_web_ready(Duration::from_secs(30))?;
    let backend_message = if prestart_comfyui {
        let backend = post_json("/api/comfy/start", "{}")?;
        backend
            .get("message")
            .and_then(Value::as_str)
            .unwrap_or("ComfyUI 已启动并就绪")
            .to_string()
    } else {
        "ComfyUI 将在首次生成时按需启动".to_string()
    };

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
    let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
    reap_finished_child(&mut service);

    let stopped_pids = stop_all_services(&mut service)?;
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
        status: build_status(&mut service),
    })
}

#[tauri::command]
async fn restart_service(
    state: tauri::State<'_, ServiceState>,
    settings: tauri::State<'_, SettingsState>,
) -> Result<CommandResult, String> {
    let state = Arc::clone(state.inner());
    let prestart_comfyui = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?
        .prestart_comfyui;
    tauri::async_runtime::spawn_blocking(move || {
        {
            let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
            reap_finished_child(&mut service);
            let _ = stop_all_services(&mut service)?;
        }
        start_service_blocking(&state, prestart_comfyui)
    })
    .await
    .map_err(|err| format!("重启任务异常结束：{err}"))?
}

#[tauri::command]
async fn service_status(state: tauri::State<'_, ServiceState>) -> Result<ServiceStatus, String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
        reap_finished_child(&mut service);
        Ok(build_status(&mut service))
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
async fn open_workbench(app: AppHandle, state: tauri::State<'_, DramaServiceState>) -> Result<(), String> {
    let state = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || {
        start_local_drama_blocking(&app, &state)?;
        open_target(WEB_URL)
    }).await.map_err(|err| format!("打开 Web 工作台异常结束：{err}"))?
}

#[tauri::command]
async fn open_canvas(settings: tauri::State<'_, SettingsState>) -> Result<(), String> {
    let acceleration_mode = settings.lock()
        .map_err(|_| "设置状态锁定失败".to_string())?.acceleration_mode.clone();
    tauri::async_runtime::spawn_blocking(move || {
        if !tcp_ready() {
            return Err("Web 服务尚未运行，请先点击“启动”后再打开画布".to_string());
        }
        let backend_ready = get_json("/api/status", Duration::from_secs(2))
            .and_then(|status| status.get("ready").and_then(Value::as_bool)).unwrap_or(false);
        if !backend_ready {
            return Err("ComfyUI 尚未就绪，请等待启动完成".to_string());
        }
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
    format!("{COMFY_URL}/?minimax_workflow={workflow}")
}

#[tauri::command]
async fn open_service_log() -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(open_service_log_blocking)
        .await
        .map_err(|err| format!("后台任务异常结束：{err}"))?
}

fn open_service_log_blocking() -> Result<(), String> {
    let root = project_root()?;
    let log_path = service_log_path(&root);
    if let Some(parent) = log_path.parent() {
        fs::create_dir_all(parent).map_err(|err| format!("创建日志目录失败：{err}"))?;
    }
    if !log_path.exists() {
        fs::write(&log_path, "").map_err(|err| format!("创建日志文件失败：{err}"))?;
    }
    open_target(&log_path.to_string_lossy())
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
    let mut addresses = vec![WEB_URL.to_string()];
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
                    addresses.push(format!("http://{ip}:{WEB_PORT}"));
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
    let settings = settings
        .lock()
        .map_err(|_| "设置状态锁定失败".to_string())?;
    Ok(settings.clone())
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
    next.vram_reserve_gb = reserve_gb;
    save_settings(&next)?;
    *settings = next;
    Ok(settings.clone())
}

#[tauri::command]
fn set_default_steps(
    steps: u32,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    if !matches!(steps, 8 | 12 | 16) {
        return Err("默认采样步数仅支持 8、12 或 16".to_string());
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
fn set_prestart_comfyui(
    enabled: bool,
    settings: tauri::State<SettingsState>,
) -> Result<PanelSettings, String> {
    update_settings(settings, |next| next.prestart_comfyui = enabled)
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
    let running = managed || tcp_ready();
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
        backend_running: port_ready(COMFY_PORT),
        managed,
        pid,
        started_at_ms: service.started_at_ms,
        web_url: WEB_URL.to_string(),
        log_path: service_log_path(&root).to_string_lossy().to_string(),
        message,
        api_status: None,
    }
}

fn stop_all_services(service: &mut ManagedService) -> Result<Vec<u32>, String> {
    let root = project_root()?;
    let mut stopped = stop_managed_service(service);
    stopped.extend(stop_project_port_processes(&root)?);
    stopped.sort_unstable();
    stopped.dedup();
    wait_for_ports_down(&[WEB_PORT, COMFY_PORT]);
    let remaining: Vec<String> = [WEB_PORT, COMFY_PORT].into_iter()
        .filter(|port| port_ready(*port)).map(|port| port.to_string()).collect();
    if !remaining.is_empty() {
        return Err(format!("端口 {} 仍在运行：进程可能不属于本项目或当前权限不足，未能完成停止，请查看服务日志", remaining.join("、")));
    }
    Ok(stopped)
}

fn stop_managed_service(service: &mut ManagedService) -> Vec<u32> {
    reap_finished_child(service);
    if let Some(mut child) = service.child.take() {
        let pid = child.id();
        if !kill_process_tree(pid) {
            let _ = child.kill();
        }
        let _ = child.wait();
        service.started_at_ms = None;
        return vec![pid];
    }
    Vec::new()
}

fn stop_project_port_processes(root: &Path) -> Result<Vec<u32>, String> {
    let mut stopped = Vec::new();
    let mut pids = pids_listening_on_port(WEB_PORT)?;
    pids.extend(pids_listening_on_port(COMFY_PORT)?);
    pids.sort_unstable();
    pids.dedup();

    for pid in pids {
        if process_belongs_to_project(pid, root)? && kill_process_tree(pid) {
            stopped.push(pid);
        }
    }

    Ok(stopped)
}

fn process_belongs_to_project(pid: u32, root: &Path) -> Result<bool, String> {
    let command_line = process_command_line(pid)?;
    Ok(command_matches_project(&command_line, root))
}

fn command_matches_project(command_line: &str, root: &Path) -> bool {
    let command_line_lower = command_line.replace('/', "\\").to_lowercase();
    let root_lower = format!("{}\\", root.to_string_lossy().replace('/', "\\").trim_end_matches('\\').to_lowercase());
    command_line_lower.contains(&root_lower)
        && (command_line_lower.contains("app.server") || command_line_lower.contains("comfyui"))
}

fn wait_for_ports_down(ports: &[u16]) {
    for _ in 0..20 {
        if ports.iter().all(|port| !port_ready(*port)) {
            return;
        }
        std::thread::sleep(Duration::from_millis(250));
    }
}

fn wait_for_web_ready(timeout: Duration) -> Result<(), String> {
    if wait_for_port_ready(WEB_PORT, timeout) {
        return Ok(());
    }
    Err("MiniMax H3 Web 服务启动超时，请查看工作台服务日志".to_string())
}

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
    let finished = match service.child.as_mut() {
        Some(child) => matches!(child.try_wait(), Ok(Some(_))),
        None => false,
    };
    if finished {
        service.child = None;
        service.started_at_ms = None;
    }
}

fn tcp_ready() -> bool {
    port_ready(WEB_PORT)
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
    let script = format!(
        "Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object LocalPort -eq {port} | Select-Object -ExpandProperty OwningProcess -Unique"
    );
    let output = powershell_output(&script)?;
    Ok(output
        .lines()
        .filter_map(|line| line.trim().parse::<u32>().ok())
        .collect())
}

#[cfg(not(windows))]
fn pids_listening_on_port(_port: u16) -> Result<Vec<u32>, String> {
    Ok(Vec::new())
}

#[cfg(windows)]
fn process_command_line(pid: u32) -> Result<String, String> {
    let script = format!(
        "$candidate = {pid}; for ($i = 0; $i -lt 8 -and $candidate -gt 0; $i++) {{ $proc = Get-CimInstance Win32_Process -Filter \"ProcessId = $candidate\" -ErrorAction Stop; if (-not $proc) {{ break }}; if ($i -gt 0 -and $proc.Name -notmatch '^python(w)?([0-9.]+)?\\.exe$') {{ break }}; $proc.ExecutablePath; $proc.CommandLine; $candidate = $proc.ParentProcessId }}"
    );
    powershell_output(&script)
}

#[cfg(not(windows))]
fn process_command_line(_pid: u32) -> Result<String, String> {
    Ok(String::new())
}

#[cfg(windows)]
fn kill_process_tree(pid: u32) -> bool {
    let mut command = Command::new("taskkill");
    command
        .args(["/PID", &pid.to_string(), "/T", "/F"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    set_no_window(&mut command);
    command
        .status()
        .map(|status| status.success())
        .unwrap_or(false)
}

#[cfg(not(windows))]
fn kill_process_tree(_pid: u32) -> bool {
    false
}

#[cfg(windows)]
fn powershell_output(script: &str) -> Result<String, String> {
    let mut command = Command::new("powershell");
    command
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ])
        .stdin(Stdio::null())
        .stderr(Stdio::piped())
        .stdout(Stdio::piped());
    set_no_window(&mut command);
    let output = command
        .output()
        .map_err(|err| format!("执行 PowerShell 失败：{err}"))?;
    if output.status.success() {
        Ok(String::from_utf8_lossy(&output.stdout).to_string())
    } else {
        let detail = String::from_utf8_lossy(&output.stderr).trim().to_string();
        Err(if detail.is_empty() { format!("PowerShell 查询失败（退出状态 {}）", output.status) } else { detail })
    }
}

#[cfg(windows)]
fn set_no_window(command: &mut Command) {
    use std::os::windows::process::CommandExt;
    command.creation_flags(0x08000000);
}

fn get_json(path: &str, timeout: Duration) -> Option<Value> {
    let mut stream = TcpStream::connect((WEB_HOST, WEB_PORT)).ok()?;
    stream.set_read_timeout(Some(timeout)).ok()?;
    stream
        .set_write_timeout(Some(Duration::from_secs(2)))
        .ok()?;
    let request =
        format!("GET {path} HTTP/1.1\r\nHost: {WEB_HOST}:{WEB_PORT}\r\nConnection: close\r\n\r\n");
    stream.write_all(request.as_bytes()).ok()?;
    let mut response = String::new();
    stream.read_to_string(&mut response).ok()?;
    let (_, body) = response.split_once("\r\n\r\n")?;
    serde_json::from_str(body).ok()
}

fn post_json(path: &str, body: &str) -> Result<Value, String> {
    let mut stream = TcpStream::connect((WEB_HOST, WEB_PORT))
        .map_err(|_| "Web 服务未运行，无法连接后端".to_string())?;
    stream
        .set_read_timeout(Some(Duration::from_secs(10)))
        .map_err(|err| format!("设置读取超时失败：{err}"))?;
    stream
        .set_write_timeout(Some(Duration::from_secs(5)))
        .map_err(|err| format!("设置写入超时失败：{err}"))?;
    let request = format!(
        "POST {path} HTTP/1.1\r\nHost: {WEB_HOST}:{WEB_PORT}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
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
    if let Some(root) = saved_install_root() {
        return Ok(root);
    }
    if let Ok(root) = std::env::var("MINIMAX_ROOT") {
        let path = PathBuf::from(root);
        if valid_install_root(&path) {
            return Ok(path);
        }
    }

    let exe = std::env::current_exe().map_err(|err| format!("读取程序路径失败：{err}"))?;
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

    Err("未找到旧版 MiniMax H3 安装目录，请选择原控制面板的安装目录".to_string())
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
    let source = project_root()?.join("outputs").join("web").join(source_name);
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
        && (managed || tcp_ready() || port_ready(COMFY_PORT)) {
        return Err("请先停止当前服务，再切换 MiniMax 安装目录".to_string());
    }
    save_install_root(root)?;
    *settings.lock().map_err(|_| "设置状态锁定失败".to_string())? = load_settings();
    Ok(install_directory_status())
}

fn valid_install_root(root: &Path) -> bool {
    root.join("app/server.py").is_file()
        && root.join("scripts/start_web.ps1").is_file()
        && (root.join("runtime/python/python.exe").is_file()
            || root.join(".venv/Scripts/python.exe").is_file())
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
        return Err("所选目录缺少 MiniMax H3 服务或 Python 运行环境".to_string());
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
        let Ok(output) = Command::new("powershell.exe")
            .args(["-NoProfile", "-Command", &script]).output() else { continue };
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
    let script = "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); Add-Type -AssemblyName System.Windows.Forms; $dialog = New-Object System.Windows.Forms.FolderBrowserDialog; $dialog.Description = '选择 MiniMax H3 目录或上级目录'; if ($dialog.ShowDialog() -eq 'OK') { [Console]::Write($dialog.SelectedPath) }";
    let output = Command::new("powershell.exe")
        .args(["-NoProfile", "-STA", "-Command", script]).output().ok()?;
    let root = PathBuf::from(String::from_utf8_lossy(&output.stdout).trim());
    (!root.as_os_str().is_empty()).then_some(root)
}

#[cfg(windows)]
fn show_invalid_install_root() {
    let script = "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.MessageBox]::Show('该目录及附近未找到 MiniMax H3 服务和 Python，请重新选择。', 'MiniMax H3 工作台')";
    let _ = Command::new("powershell.exe")
        .args(["-NoProfile", "-STA", "-Command", script]).status();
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
    if !valid_vram_reserve(settings.vram_reserve_gb) {
        settings.vram_reserve_gb = PanelSettings::default().vram_reserve_gb;
    }
    if !matches!(settings.default_steps, 8 | 12 | 16) {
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
        "standard" | "sage_attention" | "turbo_8step" | "turbo_8step_sage"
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
    let stop = MenuItem::with_id(app, "stop_service", "停止本地服务", true, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show, &open, &stop, &quit])?;

    let mut builder = TrayIconBuilder::new()
        .tooltip("MiniMax H3 一体化工作台")
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, event| match event.id.as_ref() {
            "show" => show_main_window(app),
            "open_workbench" => {
                let _ = open_target(WEB_URL);
            }
            "stop_service" => stop_from_shell(app.clone(), false),
            "quit" => stop_from_shell(app.clone(), true),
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
fn stop_from_shell(app: AppHandle, exit_after: bool) {
    let state = Arc::clone(app.state::<ServiceState>().inner());
    tauri::async_runtime::spawn_blocking(move || {
        let result = state.lock().map_err(|_| "服务状态锁定失败".to_string())
            .and_then(|mut service| stop_all_services(&mut service));
        match result {
            Ok(_) if exit_after => app.exit(0),
            Ok(_) => {},
            Err(error) => {
                use tauri::Emitter;
                let _ = app.emit("service-operation-error", &error);
                show_main_window(&app);
            }
        }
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
        stop_from_shell(app.clone(), true);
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
        Command::new("cmd")
            .args(["/C", "start", "", target])
            .spawn()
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
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            show_main_window(app);
        }))
        .manage(Arc::new(Mutex::new(ManagedService::new())))
        .manage(Arc::new(Mutex::new(ManagedDramaService::new())))
        .manage(Mutex::new(load_settings()))
        .setup(|app| {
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
            if let (Some(window), Some(icon)) =
                (app.get_webview_window("main"), app.default_window_icon())
            {
                window.set_icon(icon.clone())?;
            }
            setup_tray(app)?;
            Ok(())
        })
        .on_window_event(handle_close_requested)
        .invoke_handler(tauri::generate_handler![
            start_service,
            stop_service,
            restart_service,
            service_status,
            system_resources,
            api_status,
            free_backend_cache,
            request_comfy_start,
            reference_image_cache_status,
            clear_reference_image_cache,
            open_workbench,
            open_canvas,
            open_service_log,
            open_generated_directory,
            open_data_directory,
            storage_paths,
            set_download_mode,
            pick_download_directory,
            download_work,
            inspect_install_directory,
            pick_install_directory,
            detect_install_directories,
            install_directory_status,
            bind_install_directory,
            copyable_addresses,
            get_panel_settings,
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
            set_prestart_comfyui,
            set_f11_fullscreen_enabled,
            set_reduce_motion,
            assistant::optimize_assistant_prompt,
            assistant::generate_drama_text,
            assistant::protect_assistant_key,
            assistant::unprotect_assistant_key,
            open_local_drama,
            open_local_drama_config,
            get_drama_h3_settings,
            save_drama_h3_settings,
            sync_drama_assistant_providers,
            list_drama_assistant_providers,
            update_drama_assistant_provider,
            delete_drama_assistant_provider,
            list_drama_video_works,
            open_drama_video_path,
            open_work_video_path,
            list_local_works,
            fetch_assistant_models,
            test_assistant_connection,
            submit_external_video
        ])
        .run(tauri::generate_context!())
        .expect("启动 MiniMax H3 一体化工作台失败");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ownership_requires_project_path_and_service_identity() {
        let root = Path::new(r"G:\app\minimax");
        assert!(command_matches_project(r"G:\app\minimax\.venv\Scripts\python.exe -m app.server", root));
        assert!(command_matches_project(r"python G:\app\minimax\vendor\ComfyUI\main.py", root));
        assert!(!command_matches_project(r"G:\other\python.exe -m app.server", root));
        assert!(!command_matches_project(r"G:\app\minimax-other\python.exe -m app.server", root));
        assert!(!command_matches_project(r"G:\app\minimax\python.exe unrelated.py", root));
    }

    #[test]
    fn invalid_binding_does_not_accept_empty_directory() {
        assert!(!valid_install_root(Path::new(r"G:\not-installed-minimax")));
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
        let root = project_root().unwrap();
        let mut command = Command::new(root.join(".venv/Scripts/python.exe"));
        command.args(["-u", "-c", "import socket,time; s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(); print(s.getsockname()[1],flush=True); time.sleep(30)", "app.server"])
            .stdout(Stdio::piped()).stderr(Stdio::null());
        set_no_window(&mut command);
        let mut child = command.spawn().unwrap();
        let mut line = String::new();
        std::io::BufReader::new(child.stdout.take().unwrap()).read_line(&mut line).unwrap();
        let port: u16 = line.trim().parse().unwrap();
        let pids = pids_listening_on_port(port).unwrap();
        assert!(!pids.is_empty());
        for pid in pids {
            assert!(process_belongs_to_project(pid, &root).unwrap());
            assert!(kill_process_tree(pid));
        }
        child.wait().unwrap();
        assert!(!port_ready(port));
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
        settings.default_steps = 16;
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
        assert_eq!(saved.default_steps, 16);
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
        assert!(settings.sage_attention_enabled);
        assert_eq!(settings.default_steps, 12);
        assert!(settings.preflight_enabled);
        assert!(!settings.free_gpu_cache_after_task);
        assert!(settings.prestart_comfyui);
        assert!(settings.f11_fullscreen_enabled);
        assert!(!settings.reduce_motion);
        assert!(!settings.nsfw_enabled);
        assert_eq!(settings.nsfw_profile, "aftermidnight");
        assert_eq!(settings.vram_reserve_gb, 2.0);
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
            "http://127.0.0.1:8188/?minimax_workflow=sage"
        );
        assert_eq!(
            canvas_url("standard"),
            "http://127.0.0.1:8188/?minimax_workflow=standard"
        );
        assert_eq!(
            canvas_url("turbo_8step"),
            "http://127.0.0.1:8188/?minimax_workflow=turbo"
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
            "http://api.example.com/v1"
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
