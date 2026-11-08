//! 有界子进程执行和托盘请求合并；不依赖状态锁或 WMI。
use std::io::Read;
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicU8, Ordering};
use std::sync::mpsc;
use std::time::{Duration, Instant};

pub fn local_service_action(web: bool, backend: bool, managed: bool) -> (bool, &'static str) {
    let running = web || backend || managed;
    (running, if running { "停止本地服务" } else { "启动本地服务" })
}

pub struct StopRequests(AtomicU8);
impl StopRequests {
    pub const fn new() -> Self { Self(AtomicU8::new(0)) }
    pub fn request(&self, exit: bool) -> bool {
        self.0.fetch_or(1 | if exit { 2 } else { 0 }, Ordering::SeqCst) & 1 == 0
    }
    pub fn busy(&self) -> bool { self.0.load(Ordering::SeqCst) & 1 != 0 }
    pub fn finish(&self) -> bool { self.0.swap(0, Ordering::SeqCst) & 2 != 0 }
}

pub fn output(command: &mut Command, timeout: Duration) -> Result<Output, String> {
    command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    #[cfg(windows)] {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x08000000);
    }
    let mut child = command.spawn().map_err(|err| format!("启动服务控制工具失败：{err}"))?;
    let pid = child.id();
    let deadline = Instant::now() + timeout;
    let (tx, rx) = mpsc::channel();
    for (stderr, pipe) in [(false, child.stdout.take().map(|p| Box::new(p) as Box<dyn Read + Send>)),
                           (true, child.stderr.take().map(|p| Box::new(p) as Box<dyn Read + Send>))] {
        let tx = tx.clone();
        std::thread::spawn(move || {
            let mut bytes = Vec::new();
            let result = pipe.ok_or_else(|| "子进程输出管道缺失".to_string())
                .and_then(|p| p.take(1024 * 1024).read_to_end(&mut bytes).map(|_| bytes).map_err(|e| e.to_string()));
            let _ = tx.send((stderr, result));
        });
    }
    let status = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status,
            Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(10)),
            Ok(None) => {
                let _ = child.kill();
                let _ = child.try_wait();
                return Err(format!("服务控制工具超时（PID {pid}），已取消本次查询"));
            },
            Err(err) => { let _ = child.kill(); return Err(format!("读取服务控制工具状态失败：{err}")); }
        }
    };
    let mut result = Output { status, stdout: Vec::new(), stderr: Vec::new() };
    for _ in 0..2 {
        let (stderr, bytes) = rx.recv_timeout(deadline.saturating_duration_since(Instant::now()))
            .map_err(|_| "服务控制工具输出超时".to_string())?;
        if stderr { result.stderr = bytes?; } else { result.stdout = bytes?; }
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn local_action_matches_actual_web_backend_and_managed_process_state() {
        assert_eq!(local_service_action(false,false,false), (false,"启动本地服务"));
        for state in [(true,false,false),(false,true,false),(false,false,true),(true,true,true)] {
            assert_eq!(local_service_action(state.0,state.1,state.2), (true,"停止本地服务"));
        }
    }
    #[test]
    fn repeated_stop_is_merged_and_quit_upgrades_inflight_stop() {
        let requests = StopRequests::new();
        assert!(requests.request(false));
        assert!(!requests.request(false));
        assert!(!requests.request(true));
        assert!(!requests.request(false));
        assert!(requests.busy());
        assert!(requests.finish());
        assert!(!requests.busy());
        assert!(requests.request(false));
        assert!(!requests.finish());
    }
    #[test]
    fn output_collects_real_stdout_and_stderr() {
        let mut command = Command::new("python");
        command.args(["-c", "import sys; print('ready'); print('diagnostic',file=sys.stderr)"]);
        let result = output(&mut command, Duration::from_secs(5)).unwrap();
        assert!(result.status.success());
        assert_eq!(String::from_utf8_lossy(&result.stdout).trim(), "ready");
        assert_eq!(String::from_utf8_lossy(&result.stderr).trim(), "diagnostic");
    }
    #[test]
    fn hung_process_has_a_real_deadline() {
        let mut command = Command::new("python");
        command.args(["-c", "import time; time.sleep(60)"]);
        let started = Instant::now();
        assert!(output(&mut command, Duration::from_millis(150)).unwrap_err().contains("超时"));
        assert!(started.elapsed() < Duration::from_secs(3));
    }
}
