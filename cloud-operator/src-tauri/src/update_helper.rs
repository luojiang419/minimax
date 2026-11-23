use crate::updater::{self, Manifest, APP_NAME};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::{fs, io::{BufRead, Write}, os::windows::process::CommandExt, path::{Path, PathBuf},
    process::{Command, Stdio}, sync::mpsc, time::{Duration, Instant}};
use windows_sys::Win32::{Foundation::CloseHandle, System::Threading::{OpenProcess, WaitForSingleObject,
    QueryFullProcessImageNameW, PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_SYNCHRONIZE}};

const FLAG: &str = "--operator-update-helper";
const NO_WINDOW: u32 = 0x0800_0000;

#[derive(Serialize, Deserialize)]
struct Plan { root: PathBuf, manifest: Manifest, old_pid: u32 }

fn validate(plan: &Plan, dir: &Path) -> Result<PathBuf, String> {
    plan.manifest.validate()?;
    if !plan.root.is_absolute() || !plan.manifest.newer() || !plan.root.join(APP_NAME).is_file() || plan.old_pid == 0 {
        return Err("更新会话或原安装目录无效".into());
    }
    let installer = dir.join(&plan.manifest.asset.name);
    if !updater::verified(&installer,&plan.manifest.asset) { return Err("更新安装包已损坏，未执行安装".into()); }
    Ok(installer)
}

pub fn launch(dir: &Path, manifest: Manifest) -> Result<(), String> {
    let exe = std::env::current_exe().map_err(|e|e.to_string())?;
    if exe.file_name().and_then(|n|n.to_str()) != Some(APP_NAME) { return Err("请从正常安装的运营端启动更新".into()); }
    let plan = Plan {root:exe.parent().ok_or("无法定位安装目录")?.to_path_buf(),manifest,old_pid:std::process::id()};
    validate(&plan,dir)?;
    let plan_path = dir.join(format!("session-{}.json",plan.old_pid));
    updater::atomic_json(&plan_path,&plan)?;
    let helper = dir.join(format!("operator-updater-{}.exe",plan.old_pid));
    fs::copy(&exe,&helper).map_err(|e|format!("准备独立更新器失败：{e}"))?;
    let mut child = Command::new(&helper).arg(FLAG).arg(&plan_path).creation_flags(NO_WINDOW)
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn()
        .map_err(|e|format!("无法启动独立更新器：{e}"))?;
    let stdout = child.stdout.take().ok_or("无法连接独立更新器")?;
    let (send,receive) = mpsc::channel();
    std::thread::spawn(move || { let mut line=String::new();let _=std::io::BufReader::new(stdout).read_line(&mut line);let _=send.send(line); });
    match receive.recv_timeout(Duration::from_secs(10)) {
        Ok(line) if line.trim()=="READY" => Ok(()),
        _ => {let _=child.kill();Err("独立更新器未准备就绪，当前管理端继续运行，请重试".into())}
    }
}

struct Process(windows_sys::Win32::Foundation::HANDLE);
impl Drop for Process {fn drop(&mut self){unsafe{CloseHandle(self.0);}}}

fn old_process(plan: &Plan) -> Result<Process,String> {
    let handle=unsafe{OpenProcess(PROCESS_SYNCHRONIZE|PROCESS_QUERY_LIMITED_INFORMATION,0,plan.old_pid)};
    if handle.is_null(){return Err("无法确认待退出的管理端进程".into());}
    let process=Process(handle);
    let mut buffer=vec![0u16;32768];let mut size=buffer.len() as u32;
    if unsafe{QueryFullProcessImageNameW(handle,0,buffer.as_mut_ptr(),&mut size)}==0 {
        return Err("无法核对原管理端进程路径".into());
    }
    let actual=PathBuf::from(String::from_utf16_lossy(&buffer[..size as usize])).canonicalize().map_err(|e|e.to_string())?;
    let expected=plan.root.join(APP_NAME).canonicalize().map_err(|e|e.to_string())?;
    if !actual.to_string_lossy().eq_ignore_ascii_case(&expected.to_string_lossy()) {return Err("原管理端进程与安装目录不匹配".into());}
    Ok(process)
}

fn restart(root:&Path)->Result<(),String>{
    Command::new(root.join(APP_NAME)).current_dir(root).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
        .spawn().map(|_|()).map_err(|e|format!("无法重新打开管理端：{e}"))
}

fn install(plan:&Plan,dir:&Path)->Result<(),String>{
    let installer=validate(plan,dir)?;
    let log=dir.join("installer.log");
    let mut child=Command::new(&installer).creation_flags(NO_WINDOW)
        .args(["/SP-","/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/NOCANCEL","/CLOSEAPPLICATIONS"])
        .arg(format!("/DIR={}",plan.root.display())).arg(format!("/LOG={}",log.display()))
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn()
        .map_err(|e|format!("无法启动安装包：{e}"))?;
    let deadline=Instant::now()+Duration::from_secs(600);
    loop{
        if let Some(status)=child.try_wait().map_err(|e|e.to_string())?{
            if !status.success(){return Err(format!("安装失败，退出码 {}；日志：{}",status.code().unwrap_or(1),log.display()));}
            break;
        }
        if Instant::now()>deadline{return Err(format!("安装仍未完成，请查看日志后重新打开管理端：{}",log.display()));}
        std::thread::sleep(Duration::from_millis(250));
    }
    Ok(())
}

pub fn run_from_args()->Option<i32>{
    let args=std::env::args_os().collect::<Vec<_>>();
    if args.get(1).and_then(|v|v.to_str())!=Some(FLAG){return None;}
    let Some(path)=args.get(2).map(PathBuf::from) else{return Some(1);};
    let Some(dir)=path.parent() else{return Some(1);};
    let result=(||->Result<(),String>{
        let bytes=fs::read(&path).map_err(|e|e.to_string())?;
        if bytes.len()>65536{return Err("更新会话超过容量限制".into());}
        let plan:Plan=serde_json::from_slice(&bytes).map_err(|e|e.to_string())?;
        validate(&plan,dir)?;
        let old=old_process(&plan)?;
        println!("READY");std::io::stdout().flush().map_err(|e|e.to_string())?;
        if unsafe{WaitForSingleObject(old.0,90000)}!=0{return Err("等待管理端退出超时；未执行安装，请重新尝试".into());}
        drop(old);
        let outcome=install(&plan,dir);
        let message=match &outcome{Ok(())=>format!("已更新至 {}",plan.manifest.version),Err(e)=>e.clone()};
        let _=updater::atomic_json(&dir.join("last-result.json"),&json!({"success":outcome.is_ok(),"version":plan.manifest.version,"message":message}));
        // 安装器退出后再恢复运行，避免安装期间重新打开文件锁。
        if !message.starts_with("安装仍未完成"){restart(&plan.root)?;}
        outcome
    })();
    if let Err(error)=&result{
        let _=updater::atomic_json(&dir.join("last-result.json"),&json!({"success":false,"message":error}));
    }
    Some(if result.is_ok(){0}else{1})
}
