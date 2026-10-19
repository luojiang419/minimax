//! 服务生命周期记录；不记录命令行、环境变量或生成内容。
use serde_json::{json, Value};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::Path;
use std::process::ExitStatus;

pub fn record(root: &Path, event: &str, details: Value) {
    let result = (|| -> std::io::Result<()> {
        let directory = root.join("logs");
        fs::create_dir_all(&directory)?;
        let mut data = serde_json::to_vec(&json!({
            "time": chrono::Local::now().to_rfc3339(),
            "observer_pid": std::process::id(), "event": event, "details": details,
        }))?;
        data.push(b'\n');
        OpenOptions::new().create(true).append(true)
            .open(directory.join("desktop-service-events.jsonl"))?.write_all(&data)
    })();
    if let Err(error) = result {
        eprintln!("服务诊断日志写入失败：{error}");
    }
}

pub fn exit_details(pid: u32, status: ExitStatus, started_at_ms: Option<u128>, source: Option<&str>) -> Value {
    json!({
        "pid": pid, "exit_code": status.code(),
        "exit_code_hex": status.code().map(|code| format!("0x{:08X}", code as u32)),
        "success": status.success(), "status": status.to_string(),
        "uptime_ms": started_at_ms.map(|start| super::now_ms().saturating_sub(start)),
        "stop_source": source, "stop_requested": source.is_some(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(windows)]
    #[test]
    fn native_status_is_recorded_without_claiming_a_cause() {
        use std::os::windows::process::ExitStatusExt;
        let details = exit_details(123, ExitStatus::from_raw(0xC0000005), None, None);
        assert_eq!(details["exit_code_hex"], "0xC0000005");
        assert_eq!(details["stop_requested"], false);
        assert!(details["stop_source"].is_null());
        let stopped = exit_details(123, ExitStatus::from_raw(1), None, Some("tray.stop"));
        assert_eq!(stopped["stop_source"], "tray.stop");
        assert_eq!(stopped["stop_requested"], true);
    }

    #[test]
    fn unavailable_log_directory_does_not_panic() {
        let path = std::env::temp_dir().join(format!("h3-log-blocked-{}", std::process::id()));
        fs::write(&path, b"file").unwrap();
        record(&path, "test", json!({}));
        fs::remove_file(path).unwrap();
    }
}
