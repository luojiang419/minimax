use std::time::{Duration, Instant};

/// 画布只依赖 HTTP 服务监听，不依赖 H3 节点、作品扫描或生成就绪检查。
/// 显式打开画布时才按需启动；启动接口负责依赖补齐与单实例保护。
pub fn ensure_backend(
    mut listening: impl FnMut() -> bool,
    start: impl FnOnce() -> Result<(), String>,
    timeout: Duration,
) -> Result<(), String> {
    if listening() {
        return Ok(());
    }
    start()?;
    let deadline = Instant::now() + timeout;
    loop {
        if listening() {
            return Ok(());
        }
        if Instant::now() >= deadline {
            return Err("ComfyUI 启动仍未完成，请查看服务日志，稍后再打开画布".to_string());
        }
        std::thread::sleep(Duration::from_millis(250).min(deadline.saturating_duration_since(Instant::now())));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    #[test]
    fn running_backend_opens_without_status_or_start() {
        assert_eq!(ensure_backend(|| true, || panic!("不能重启已有后端"), Duration::ZERO), Ok(()));
    }

    #[test]
    fn stopped_backend_starts_once_and_waits_for_listener() {
        let probes = Cell::new(0);
        let starts = Cell::new(0);
        let result = ensure_backend(|| {
            probes.set(probes.get() + 1);
            probes.get() >= 3
        }, || {
            starts.set(starts.get() + 1);
            Ok(())
        }, Duration::from_secs(1));
        assert_eq!(result, Ok(()));
        assert_eq!(starts.get(), 1);
        assert_eq!(probes.get(), 3);
    }

    #[test]
    fn start_error_is_preserved() {
        assert_eq!(ensure_backend(|| false, || Err("依赖补齐失败".into()), Duration::ZERO), Err("依赖补齐失败".into()));
    }

    #[test]
    fn startup_timeout_is_bounded() {
        let error = ensure_backend(|| false, || Ok(()), Duration::ZERO).unwrap_err();
        assert!(error.contains("服务日志"));
    }

    #[test]
    fn actual_listener_is_reused_without_starting_another_backend() {
        let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address = server.local_addr().unwrap();
        assert_eq!(ensure_backend(|| std::net::TcpStream::connect_timeout(&address, Duration::from_millis(250)).is_ok(),
            || panic!("不能重复启动"), Duration::ZERO), Ok(()));
    }
}
