use chrono::Local;
use std::{fs::{self, OpenOptions}, io::Write, path::{Path, PathBuf}, thread, time::{Duration, Instant, SystemTime}};
use std::sync::LazyLock;

pub fn dlss_source_stem(stem: &str) -> Option<&str> {
    static SUFFIX: LazyLock<regex::Regex> = LazyLock::new(|| {
        regex::Regex::new(r"(?i)-dlss5?-[0-9]+(?:\.[0-9]{1,2})?x$").unwrap()
    });
    SUFFIX.find(stem).map(|suffix| &stem[..suffix.start()])
}

pub fn is_upscaled_stem(stem: &str) -> bool {
    stem.to_ascii_lowercase().ends_with("-2x") || dlss_source_stem(stem).is_some()
}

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
    static DATED_NAME: LazyLock<regex::Regex> = LazyLock::new(|| {
        regex::Regex::new(r"^H3-[0-9]{8}-[0-9]{6}-([0-9]+)(?:-cloud)?(?:-dlss5?-[0-9]+(?:\.[0-9]{1,2})?x|(?:-topaz-[a-z0-9-]+|-vosr2|-seedvr2)?-2x)?\.mp4$").unwrap()
    });
    if let Some(parts) = DATED_NAME.captures(name) {
        return parts[1].parse().ok();
    }
    let name = name.strip_prefix("本地H3-").or_else(|| name.strip_prefix("优云H3-")).unwrap_or(name);
    let (prefix, rest) = name.split_once("-LWai-")?;
    if prefix.is_empty() || !prefix.bytes().all(|ch| ch.is_ascii_digit()) { return None; }
    let rest = rest.strip_suffix(".mp4")?;
    let rest = if let Some(timestamp) = dlss_source_stem(rest) {
        timestamp
    } else if let Some(stem) = rest.strip_suffix("-2x") {
        if let Some((timestamp, model)) = stem.split_once("-topaz-") {
            if model.is_empty() || !model.bytes().all(|ch| ch.is_ascii_lowercase() || ch.is_ascii_digit() || ch == b'-') { return None; }
            timestamp
        } else {
            stem.strip_suffix("-vosr2").or_else(|| stem.strip_suffix("-seedvr2")).unwrap_or(stem)
        }
    } else {
        rest
    };
    let bytes = rest.as_bytes();
    if bytes.len() != 15 || bytes[8] != b'-' || !bytes[..8].iter().chain(bytes[9..].iter()).all(u8::is_ascii_digit) { return None; }
    prefix.parse().ok()
}

pub fn cloud_archive_name(name: &str) -> bool {
    name.starts_with("优云H3-") || name.starts_with("cloud-h3-")
        || name.starts_with("H3-") && name.contains("-cloud") && canonical_number(name).is_some()
}

pub fn reusable_cloud_name(name: &str) -> bool {
    canonical_number(name).is_some() && !name.starts_with("本地H3-")
        && (!name.starts_with("H3-") || cloud_archive_name(name))
        && !name.strip_suffix(".mp4").is_some_and(is_upscaled_stem)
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
    Ok(format!("H3-{}-{number:03}-cloud.mp4", Local::now().format("%Y%m%d-%H%M%S")))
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
        fs::write(dir.join("本地H3-000025-LWai-20260923-220001.mp4"), "video").unwrap();
        let name = reserve_video_name(&dir).unwrap();
        assert!(name.starts_with("H3-") && name.ends_with("-026-cloud.mp4"));
        assert!(reusable_cloud_name(&name));
        assert_eq!(canonical_number("H3-20260923-220001-052-dlss5-2x.mp4"), Some(52));
        assert!(cloud_archive_name("H3-20260923-220001-052-cloud-dlss5-2x.mp4"));
        assert!(!reusable_cloud_name("H3-20260923-220001-052.mp4"));
        assert_eq!(canonical_number(&name), Some(26));
        assert_eq!(canonical_number("000020-LWai-20260923-220001-2x.mp4"), Some(20));
        assert_eq!(canonical_number("本地H3-000025-LWai-20260923-220001.mp4"), Some(25));
        assert_eq!(canonical_number("优云H3-000026-LWai-20260923-220001-2x.mp4"), Some(26));
        assert_eq!(canonical_number("优云H3-000027-LWai-20260923-220001-topaz-prob-4-2x.mp4"), Some(27));
        assert_eq!(canonical_number("优云H3-000028-LWai-20260923-220001-dlss-1.67x.mp4"), Some(28));
        assert!(!reusable_cloud_name("优云H3-000028-LWai-20260923-220001-dlss-1.67x.mp4"));
        assert_eq!(canonical_number("优云H3-000028-LWai-20260923-220001-dlss5-1.67x.mp4"), Some(28));
        assert!(!reusable_cloud_name("优云H3-000028-LWai-20260923-220001-dlss5-1.67x.mp4"));
        assert!(reusable_cloud_name("优云H3-000026-LWai-20260923-220001.mp4"));
        assert!(reusable_cloud_name("000020-LWai-20260923-220001.mp4"));
        assert!(!reusable_cloud_name("本地H3-000025-LWai-20260923-220001.mp4"));
        assert!(!reusable_cloud_name("优云H3-000026-LWai-20260923-220001-2x.mp4"));
        assert_eq!(canonical_number("cloud-h3-123.mp4"), None);
        fs::write(dir.join(".lwai-sequence"), "999").unwrap();
        assert!(reserve_video_name(&dir).unwrap().ends_with("-1000-cloud.mp4"));
        fs::remove_dir_all(dir).unwrap();
    }
}
