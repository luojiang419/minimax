use chrono::Local;
use std::{fs::{self, OpenOptions}, io::Write, path::{Path, PathBuf}, thread, time::{Duration, Instant, SystemTime}};

struct SequenceLock(PathBuf);
impl Drop for SequenceLock {
    fn drop(&mut self) { let _ = fs::remove_file(&self.0); }
}

fn lock_sequence(directory: &Path) -> Result<SequenceLock, String> {
    let path = directory.join(".lwai-sequence.lock");
    let deadline = Instant::now() + Duration::from_secs(15);
    loop {
        match OpenOptions::new().write(true).create_new(true).open(&path) {
            Ok(mut file) => {
                let _ = writeln!(file, "{}", std::process::id());
                return Ok(SequenceLock(path));
            }
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                let stale = path.metadata().and_then(|m| m.modified()).ok()
                    .and_then(|modified| SystemTime::now().duration_since(modified).ok())
                    .is_some_and(|age| age > Duration::from_secs(30));
                if stale { let _ = fs::remove_file(&path); continue; }
                if Instant::now() >= deadline { return Err("视频序号正在被其他任务占用".into()); }
                thread::sleep(Duration::from_millis(50));
            }
            Err(error) => return Err(format!("创建视频序号锁失败：{error}")),
        }
    }
}

pub fn canonical_number(name: &str) -> Option<u64> {
    let (prefix, rest) = name.split_once("-LWai-")?;
    if prefix.is_empty() || !prefix.bytes().all(|ch| ch.is_ascii_digit()) { return None; }
    let rest = rest.strip_suffix("-2x.mp4").or_else(|| rest.strip_suffix(".mp4"))?;
    let bytes = rest.as_bytes();
    if bytes.len() != 15 || bytes[8] != b'-' || !bytes[..8].iter().chain(bytes[9..].iter()).all(u8::is_ascii_digit) { return None; }
    prefix.parse().ok()
}

pub fn reserve_video_name(directory: &Path) -> Result<String, String> {
    fs::create_dir_all(directory).map_err(|e| format!("创建视频目录失败：{e}"))?;
    let _lock = lock_sequence(directory)?;
    let counter = directory.join(".lwai-sequence");
    let previous = fs::read_to_string(&counter).ok().and_then(|text| text.trim().parse::<u64>().ok()).unwrap_or(0);
    let existing = fs::read_dir(directory).map_err(|e| format!("读取视频目录失败：{e}"))?
        .filter_map(Result::ok)
        .filter_map(|entry| canonical_number(&entry.file_name().to_string_lossy()))
        .max().unwrap_or(0);
    let number = previous.max(existing).checked_add(1).ok_or("视频序号已达到上限")?;
    let temporary = directory.join(format!(".lwai-sequence.{}.tmp", std::process::id()));
    fs::write(&temporary, number.to_string()).map_err(|e| format!("写入视频序号失败：{e}"))?;
    fs::rename(temporary, counter).map_err(|e| format!("保存视频序号失败：{e}"))?;
    Ok(format!("{number:06}-LWai-{}.mp4", Local::now().format("%Y%m%d-%H%M%S")))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn matches_python_counter_and_suffix_rule() {
        let dir = std::env::temp_dir().join(format!("lwai-number-{}-{}", std::process::id(), chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join(".lwai-sequence"), "12").unwrap();
        fs::write(dir.join("000020-LWai-20260923-220001-2x.mp4"), "video").unwrap();
        let name = reserve_video_name(&dir).unwrap();
        assert_eq!(canonical_number(&name), Some(21));
        assert_eq!(canonical_number("cloud-h3-123.mp4"), None);
        fs::remove_dir_all(dir).unwrap();
    }
}
