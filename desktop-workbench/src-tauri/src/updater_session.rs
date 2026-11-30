use serde::Serialize;
use std::os::windows::process::CommandExt;
use std::{
    fs,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::Mutex,
    thread,
    time::{Duration, Instant},
};
use tauri::{AppHandle, Emitter, Manager, State, WebviewUrl, WebviewWindowBuilder};
use windows_sys::Win32::{
    Foundation::CloseHandle,
    System::Threading::{OpenProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE},
};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const UPDATE_FLAG: &str = "--workbench-update-session";
#[cfg(feature = "lite")]
const APP_NAME: &str = "MiniMax-Lite.exe";
#[cfg(not(feature = "lite"))]
const APP_NAME: &str = "MiniMax-H3-Workbench.exe";
const WAIT_OBJECT_0: u32 = 0;
const WAIT_TIMEOUT: u32 = 258;

#[derive(Clone)]
struct Session {
    root: PathBuf,
    installer: PathBuf,
    version: String,
    digest: String,
    size: u64,
    old_pid: u32,
}

struct SessionState(Mutex<Option<Session>>);

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
struct Progress {
    step_index: u8,
    progress_percent: u8,
    step_label: String,
    message: String,
    is_error: bool,
    is_success: bool,
}

fn emit(
    app: &AppHandle,
    step: u8,
    percent: u8,
    label: &str,
    message: &str,
    error: bool,
    success: bool,
) {
    let _ = app.emit(
        "workbench-update-progress",
        Progress {
            step_index: step,
            progress_percent: percent,
            step_label: label.into(),
            message: message.into(),
            is_error: error,
            is_success: success,
        },
    );
}

fn value(args: &[String], name: &str) -> Option<String> {
    args.iter()
        .find_map(|arg| arg.strip_prefix(name).map(str::to_string))
}

fn parse(args: &[String]) -> Option<Session> {
    if !args.iter().any(|arg| arg == UPDATE_FLAG) {
        return None;
    }
    Some(Session {
        root: PathBuf::from(value(args, "--root=")?),
        installer: PathBuf::from(value(args, "--installer=")?),
        version: value(args, "--version=")?,
        digest: value(args, "--sha256=")?,
        size: value(args, "--size=")?.parse().ok()?,
        old_pid: value(args, "--old-pid=")?.parse().ok()?,
    })
}

fn validate(session: &Session) -> Result<(), String> {
    let expected = format!("{}{}.exe", crate::updater::PREFIX, session.version);
    if session.installer.file_name().and_then(|name| name.to_str()) != Some(&expected)
        || session.root.join(APP_NAME).is_file() == false
        || (!cfg!(feature = "lite") && !session.root.join("app/server.py").is_file())
        || crate::updater::parse_version(&session.version)
            <= crate::updater::parse_version(env!("CARGO_PKG_VERSION"))
        || session.digest.len() != 64
        || !session.digest.bytes().all(|byte| byte.is_ascii_hexdigit())
        || !crate::updater::verified(
            &session.installer,
            &session.digest.to_ascii_lowercase(),
            session.size,
        )
    {
        return Err("更新会话校验失败，未修改当前软件".into());
    }
    Ok(())
}

pub fn launch(installer: &PathBuf, digest: &str, size: u64, version: &str) -> Result<(), String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    if exe
        .file_name()
        .and_then(|name| name.to_str())
        .map(|name| !name.eq_ignore_ascii_case(APP_NAME))
        .unwrap_or(true)
    {
        return Err("请从已安装的工作台启动更新".into());
    }
    let root = exe.parent().ok_or("无法定位工作台安装目录")?.to_path_buf();
    let session = Session {
        root: root.clone(),
        installer: installer.clone(),
        version: version.into(),
        digest: digest.into(),
        size,
        old_pid: std::process::id(),
    };
    validate(&session)?;
    let helper_dir = std::env::var_os("APPDATA")
        .map(PathBuf::from)
        .ok_or("无法定位用户更新目录")?
        .join(crate::updater::DATA_FOLDER)
        .join("updates");
    fs::create_dir_all(&helper_dir).map_err(|e| e.to_string())?;
    let helper = helper_dir.join(format!(
        "workbench-updater-{}.exe",
        env!("CARGO_PKG_VERSION")
    ));
    fs::copy(&exe, &helper).map_err(|e| format!("准备独立更新器失败：{e}"))?;
    let mut command = Command::new(&helper);
    command
        .creation_flags(CREATE_NO_WINDOW)
        .arg(UPDATE_FLAG)
        .arg(format!("--root={}", root.display()))
        .arg(format!("--installer={}", installer.display()))
        .arg(format!("--version={version}"))
        .arg(format!("--sha256={digest}"))
        .arg(format!("--size={size}"))
        .arg(format!("--old-pid={}", session.old_pid))
        .current_dir(&root)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    command
        .spawn()
        .map_err(|e| format!("启动独立更新器失败：{e}"))?;
    Ok(())
}

pub fn run_from_args() -> bool {
    let args: Vec<String> = std::env::args().collect();
    let Some(session) = parse(&args) else {
        return false;
    };
    let mut context = tauri::generate_context!();
    context.config_mut().app.windows.clear();
    // 更新窗口与主工作台同时存在，必须使用不同的 WebView2 用户数据目录。
    context.config_mut().identifier.push_str(".updater");
    let result = tauri::Builder::default()
        .manage(SessionState(Mutex::new(Some(session))))
        .setup(|app| {
            WebviewWindowBuilder::new(app, "update", WebviewUrl::App("updater.html".into()))
                .data_directory(app.path().app_local_data_dir()?.join("update-webview"))
                .title(if cfg!(feature = "lite") { "MiniMax Lite 正在更新" } else { "MiniMax H3 正在更新" })
                .inner_size(620.0, 430.0)
                .min_inner_size(520.0, 390.0)
                .build()?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![run_update_session])
        .run(context);
    if let Err(error) = result {
        eprintln!("独立更新器启动失败：{error}");
    }
    true
}

#[tauri::command]
fn run_update_session(app: AppHandle, state: State<'_, SessionState>) -> Result<(), String> {
    let session = state
        .0
        .lock()
        .map_err(|_| "更新会话状态异常".to_string())?
        .take()
        .ok_or("更新会话已启动")?;
    tauri::async_runtime::spawn_blocking(move || {
        if let Err(error) = install(&app, &session) {
            emit(&app, 2, 30, "更新失败", &error, true, false);
        }
    });
    Ok(())
}

fn wait_for_old_process(pid: u32) -> Result<(), String> {
    unsafe {
        let handle = OpenProcess(PROCESS_SYNCHRONIZE, 0, pid);
        if handle.is_null() {
            return Ok(());
        }
        let result = WaitForSingleObject(handle, 120_000);
        CloseHandle(handle);
        match result {
            WAIT_OBJECT_0 => Ok(()),
            WAIT_TIMEOUT => Err("旧版本退出超时，请关闭工作台后重试".into()),
            _ => Err("等待旧版本退出失败".into()),
        }
    }
}

fn read_progress(path: &Path) -> Option<(u64, u64)> {
    let raw = fs::read_to_string(path).ok()?;
    let (current, total) = raw.trim().split_once('|')?;
    let (current, total) = (current.parse::<u64>().ok()?, total.parse::<u64>().ok()?);
    (total > 0 && current <= total).then_some((current, total))
}

fn install(app: &AppHandle, session: &Session) -> Result<(), String> {
    emit(app, 0, 3, "准备安装", "正在校验版本和安装包", false, false);
    validate(session)?;
    emit(app, 1, 14, "关闭旧版本", "正在等待工作台退出", false, false);
    wait_for_old_process(session.old_pid)?;
    emit(app, 2, 30, "安装新版本", "正在启动静默安装", false, false);
    let progress = session.installer.with_extension("progress.txt");
    let log = session.installer.with_extension("installer.log");
    let _ = fs::remove_file(&progress);
    let script = r#"$arguments = @('/SP-', '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOCANCEL', '/CLOSEAPPLICATIONS', '/FORCECLOSEAPPLICATIONS', ('/DIR="' + $env:WORKBENCH_UPDATE_ROOT + '"'), ('/LOG="' + $env:WORKBENCH_UPDATE_LOG + '"'), ('/UPDATEPROGRESS="' + $env:WORKBENCH_UPDATE_PROGRESS + '"')); $p = Start-Process -FilePath $env:WORKBENCH_UPDATE_INSTALLER -ArgumentList $arguments -Verb RunAs -Wait -PassThru; exit $p.ExitCode"#;
    #[cfg(feature = "lite")]
    let script = script.replace("-Verb RunAs ", "-WindowStyle Hidden ");
    let mut command = Command::new("powershell.exe");
    let mut child = command
        .creation_flags(CREATE_NO_WINDOW)
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script.as_ref(),
        ])
        .env("WORKBENCH_UPDATE_ROOT", &session.root)
        .env("WORKBENCH_UPDATE_INSTALLER", &session.installer)
        .env("WORKBENCH_UPDATE_PROGRESS", &progress)
        .env("WORKBENCH_UPDATE_LOG", &log)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("启动静默安装失败：{e}"))?;
    let mut last = None;
    let deadline = Instant::now() + Duration::from_secs(600);
    loop {
        if let Some((current, total)) = read_progress(&progress) {
            if last != Some((current, total)) {
                last = Some((current, total));
                let percent = 30 + (current.saturating_mul(62) / total) as u8;
                emit(
                    app,
                    2,
                    percent,
                    "安装新版本",
                    &format!("正在安装更新 {current}/{total}"),
                    false,
                    false,
                );
            }
        }
        if let Some(status) = child.try_wait().map_err(|e| e.to_string())? {
            if !status.success() {
                return Err(format!(
                    "安装器退出码 {}；日志：{}",
                    status.code().unwrap_or(1),
                    log.display()
                ));
            }
            break;
        }
        if Instant::now() >= deadline {
            return Err("安装超时，请检查更新日志".into());
        }
        thread::sleep(Duration::from_millis(150));
    }
    emit(
        app,
        3,
        96,
        "启动新版本",
        "安装完成，正在重新打开工作台",
        false,
        false,
    );
    let exe = session.root.join(APP_NAME);
    if !exe.is_file() {
        return Err("安装完成但未找到新版工作台".into());
    }
    Command::new(&exe)
        .current_dir(&session.root)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("更新完成但无法重启：{e}"))?;
    emit(
        app,
        4,
        100,
        "完成",
        &format!("已启动 v{}", session.version),
        false,
        true,
    );
    thread::sleep(Duration::from_millis(900));
    app.exit(0);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use sha2::{Digest, Sha256};

    #[test]
    fn progress_file_requires_valid_bounds() {
        let path =
            std::env::temp_dir().join(format!("workbench-progress-{}.txt", std::process::id()));
        fs::write(&path, "3|10").unwrap();
        assert_eq!(read_progress(&path), Some((3, 10)));
        fs::write(&path, "11|10").unwrap();
        assert_eq!(read_progress(&path), None);
        let _ = fs::remove_file(path);
    }

    #[test]
    fn session_argument_parser_requires_all_fields() {
        assert!(parse(&[UPDATE_FLAG.into()]).is_none());
    }

    #[test]
    fn installer_session_rejects_modified_download() {
        let root = std::env::temp_dir().join(format!("workbench-session-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(root.join("app")).unwrap();
        fs::write(root.join(APP_NAME), b"old app").unwrap();
        #[cfg(not(feature = "lite"))]
        fs::write(root.join("app/server.py"), b"server").unwrap();
        let installer = root.join(format!("{}99.0.0.exe", crate::updater::PREFIX));
        fs::write(&installer, b"verified installer").unwrap();
        let digest = format!("{:x}", Sha256::digest(b"verified installer"));
        let session = Session {
            root: root.clone(),
            installer: installer.clone(),
            version: "99.0.0".into(),
            digest,
            size: 18,
            old_pid: 0,
        };
        assert!(validate(&session).is_ok());
        fs::write(&installer, b"modified installer").unwrap();
        assert!(validate(&session).is_err());
        fs::remove_dir_all(root).unwrap();
    }
}
