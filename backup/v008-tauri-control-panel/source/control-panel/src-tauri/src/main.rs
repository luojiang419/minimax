use serde::Serialize;
use serde_json::Value;
use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::net::{TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const WEB_HOST: &str = "127.0.0.1";
const WEB_PORT: u16 = 7860;
const WEB_URL: &str = "http://127.0.0.1:7860";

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

type ServiceState = Mutex<ManagedService>;

#[tauri::command]
fn start_service(state: tauri::State<ServiceState>) -> Result<CommandResult, String> {
    let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
    reap_finished_child(&mut service);

    if service.child.is_some() {
        return Ok(CommandResult {
            ok: true,
            message: "服务已经由控制面板托管运行".to_string(),
            status: build_status(&mut service),
        });
    }

    if tcp_ready() {
        return Ok(CommandResult {
            ok: true,
            message: "检测到 MiniMax H3 Web 服务已经在运行".to_string(),
            status: build_status(&mut service),
        });
    }

    let root = project_root()?;
    let python = root.join(".venv").join("Scripts").join("python.exe");
    if !python.is_file() {
        return Err(format!(
            "未找到虚拟环境 Python：{}，请先运行 scripts\\prepare_env.ps1",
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
    command
        .arg("-m")
        .arg("app.server")
        .current_dir(&root)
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

    Ok(CommandResult {
        ok: true,
        message: "已启动 MiniMax H3 Web 服务".to_string(),
        status: build_status(&mut service),
    })
}

#[tauri::command]
fn stop_service(state: tauri::State<ServiceState>) -> Result<CommandResult, String> {
    let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
    reap_finished_child(&mut service);

    if let Some(mut child) = service.child.take() {
        let pid = child.id();
        let _ = child.kill();
        let _ = child.wait();
        service.started_at_ms = None;
        return Ok(CommandResult {
            ok: true,
            message: format!("已停止控制面板托管的服务进程：{pid}"),
            status: build_status(&mut service),
        });
    }

    if tcp_ready() {
        return Ok(CommandResult {
            ok: false,
            message: "检测到服务正在运行，但不是由当前控制面板托管，本次未强制结束外部进程".to_string(),
            status: build_status(&mut service),
        });
    }

    Ok(CommandResult {
        ok: true,
        message: "服务未运行".to_string(),
        status: build_status(&mut service),
    })
}

#[tauri::command]
fn restart_service(state: tauri::State<ServiceState>) -> Result<CommandResult, String> {
    {
        let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
        reap_finished_child(&mut service);
        if let Some(mut child) = service.child.take() {
            let _ = child.kill();
            let _ = child.wait();
            service.started_at_ms = None;
        }
    }
    start_service(state)
}

#[tauri::command]
fn service_status(state: tauri::State<ServiceState>) -> Result<ServiceStatus, String> {
    let mut service = state.lock().map_err(|_| "服务状态锁定失败".to_string())?;
    reap_finished_child(&mut service);
    Ok(build_status(&mut service))
}

#[tauri::command]
fn system_resources() -> Result<Option<Value>, String> {
    Ok(get_json("/api/resources"))
}

#[tauri::command]
fn open_workbench() -> Result<(), String> {
    open_target(WEB_URL)
}

#[tauri::command]
fn open_service_log() -> Result<(), String> {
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
fn copyable_addresses() -> Result<Vec<String>, String> {
    let mut addresses = vec![WEB_URL.to_string()];
    if let Ok(output) = Command::new("ipconfig").output() {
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

fn build_status(service: &mut ManagedService) -> ServiceStatus {
    let managed = service.child.is_some();
    let pid = service.child.as_ref().map(|child| child.id());
    let running = managed || tcp_ready();
    let root = project_root().unwrap_or_else(|_| PathBuf::from("."));
    let api_status = if running { get_json("/api/status") } else { None };
    let message = if managed {
        "服务由控制面板托管运行".to_string()
    } else if running {
        "服务已运行，但不是由当前控制面板托管".to_string()
    } else {
        "服务未运行".to_string()
    };

    ServiceStatus {
        running,
        managed,
        pid,
        started_at_ms: service.started_at_ms,
        web_url: WEB_URL.to_string(),
        log_path: service_log_path(&root).to_string_lossy().to_string(),
        message,
        api_status,
    }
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
    let addr = format!("{WEB_HOST}:{WEB_PORT}");
    let Ok(mut addrs) = addr.to_socket_addrs() else {
        return false;
    };
    let Some(socket) = addrs.next() else {
        return false;
    };
    TcpStream::connect_timeout(&socket, Duration::from_millis(250)).is_ok()
}

fn get_json(path: &str) -> Option<Value> {
    let mut stream = TcpStream::connect((WEB_HOST, WEB_PORT)).ok()?;
    stream
        .set_read_timeout(Some(Duration::from_secs(2)))
        .ok()?;
    stream
        .set_write_timeout(Some(Duration::from_secs(2)))
        .ok()?;
    let request = format!(
        "GET {path} HTTP/1.1\r\nHost: {WEB_HOST}:{WEB_PORT}\r\nConnection: close\r\n\r\n"
    );
    stream.write_all(request.as_bytes()).ok()?;
    let mut response = String::new();
    stream.read_to_string(&mut response).ok()?;
    let (_, body) = response.split_once("\r\n\r\n")?;
    serde_json::from_str(body).ok()
}

fn project_root() -> Result<PathBuf, String> {
    if let Ok(root) = std::env::var("MINIMAX_ROOT") {
        let path = PathBuf::from(root);
        if path.join("app").join("server.py").is_file() {
            return Ok(path);
        }
    }

    let cwd = std::env::current_dir().map_err(|err| format!("读取当前目录失败：{err}"))?;
    if let Some(root) = find_project_root(&cwd) {
        return Ok(root);
    }

    let exe = std::env::current_exe().map_err(|err| format!("读取程序路径失败：{err}"))?;
    for parent in exe.ancestors() {
        if let Some(root) = find_project_root(parent) {
            return Ok(root);
        }
    }

    Err("未能定位 minimax 项目根目录，请设置 MINIMAX_ROOT 环境变量".to_string())
}

fn find_project_root(start: &Path) -> Option<PathBuf> {
    for parent in start.ancestors() {
        if parent.join("app").join("server.py").is_file()
            && parent.join("scripts").join("start_web.ps1").is_file()
        {
            return Some(parent.to_path_buf());
        }
    }
    None
}

fn service_log_path(root: &Path) -> PathBuf {
    root.join("logs").join("control-panel-service.log")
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
    tauri::Builder::default()
        .manage(Mutex::new(ManagedService::new()))
        .invoke_handler(tauri::generate_handler![
            start_service,
            stop_service,
            restart_service,
            service_status,
            system_resources,
            open_workbench,
            open_service_log,
            copyable_addresses
        ])
        .run(tauri::generate_context!())
        .expect("启动 MiniMax H3 控制面板失败");
}
