use serde_json::Value;
use std::{
    fs::{self, OpenOptions, TryLockError},
    io::ErrorKind,
    path::{Path, PathBuf},
    time::{Duration, Instant},
};

fn video_path(root: &Path, filename: &str) -> Result<PathBuf, String> {
    let path = Path::new(filename);
    if filename.contains(['/', '\\', ':'])
        || path.file_name().and_then(|name| name.to_str()) != Some(filename)
        || !path.extension().and_then(|ext| ext.to_str()).is_some_and(|ext|
            super::LOCAL_WORK_VIDEO_SUFFIXES.contains(&ext.to_ascii_lowercase().as_str()))
    {
        return Err("作品文件名无效".into());
    }
    Ok(root.join("outputs/web").join(path))
}

fn remove_file(path: &Path) -> Result<(), String> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if !metadata.is_file() => return Err("作品文件路径无效".into()),
        Ok(_) => {}
        Err(error) if error.kind() == ErrorKind::NotFound => return Ok(()),
        Err(error) => return Err(format!("读取作品文件失败：{error}")),
    }
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(error) if error.kind() == ErrorKind::NotFound => Ok(()),
        Err(error) if error.kind() == ErrorKind::PermissionDenied || error.raw_os_error() == Some(32) =>
            Err("视频被占用或无删除权限，关闭播放器后可重试".into()),
        Err(error) => Err(format!("删除作品文件失败：{error}")),
    }
}

pub fn remove_unified(root: &Path, filename: &str) -> Result<(), String> {
    remove_file(&video_path(root, filename)?)
}

pub fn delete_local(root: &Path, filename: &str) -> Result<(), String> {
    let path = video_path(root, filename)?;
    let catalogue = root.join("outputs/works.json");
    // 与 Python 作品库使用同一个锁文件，避免覆盖服务启动后写入的新作品。
    let lock = OpenOptions::new().read(true).write(true).create(true).truncate(false)
        .open(catalogue.with_extension("lock")).map_err(|error| format!("打开作品库锁失败：{error}"))?;
    let start = Instant::now();
    loop {
        match lock.try_lock() {
            Ok(()) => break,
            Err(TryLockError::WouldBlock) if start.elapsed() < Duration::from_secs(5) =>
                std::thread::sleep(Duration::from_millis(50)),
            Err(TryLockError::WouldBlock) => return Err("作品库正在更新，请稍后重试".into()),
            Err(error) => return Err(format!("锁定作品库失败：{error}")),
        }
    }
    let mut items: Vec<Value> = match fs::read(&catalogue) {
        Ok(data) => serde_json::from_slice(&data).map_err(|error| format!("作品库记录无法读取：{error}"))?,
        Err(error) if error.kind() == ErrorKind::NotFound => Vec::new(),
        Err(error) => return Err(format!("读取作品库失败：{error}")),
    };
    let previous = items.len();
    items.retain(|item| item["filename"].as_str() != Some(filename));
    if items.len() == previous {
        return remove_file(&path);
    }
    let temporary = catalogue.with_extension("delete.tmp");
    let data = serde_json::to_vec_pretty(&items).map_err(|error| error.to_string())?;
    let result = (|| {
        fs::write(&temporary, data).map_err(|error| format!("准备更新作品库失败：{error}"))?;
        remove_file(&path)?;
        fs::rename(&temporary, &catalogue).map_err(|error| format!("更新作品库失败：{error}"))
    })();
    if result.is_err() {
        let _ = fs::remove_file(temporary);
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn deletes_only_target_and_preserves_metadata_if_file_removal_fails() {
        let root = std::env::temp_dir().join(format!(
            "minimax-video-works-{}-{}",
            std::process::id(),
            chrono::Utc::now().timestamp_nanos_opt().unwrap()
        ));
        let name = "片段 %20.MOV";
        let path = video_path(&root, name).unwrap();
        let sibling = path.with_file_name("保留.webm");
        let catalogue = root.join("outputs/works.json");
        let records = json!([{"id":"target","filename":name},{"id":"other","filename":"保留.webm"}]);
        fs::create_dir_all(&path).unwrap();
        fs::write(&sibling, b"other video").unwrap();
        fs::write(&catalogue, records.to_string()).unwrap();
        assert!(delete_local(&root, "../other.mp4").is_err());
        assert!(delete_local(&root, name).is_err());
        assert_eq!(fs::read_to_string(&catalogue).unwrap(), records.to_string());

        fs::remove_dir(&path).unwrap();
        fs::write(&path, b"target video").unwrap();
        #[cfg(windows)]
        {
            use std::os::windows::fs::OpenOptionsExt;
            let occupied = OpenOptions::new().read(true).share_mode(0).open(&path).unwrap();
            assert!(delete_local(&root, name).unwrap_err().contains("视频被占用"));
            assert_eq!(fs::read_to_string(&catalogue).unwrap(), records.to_string());
            drop(occupied);
        }
        delete_local(&root, name).unwrap();
        delete_local(&root, name).unwrap();
        assert!(!path.exists());
        assert!(sibling.is_file());
        assert_eq!(serde_json::from_slice::<Value>(&fs::read(&catalogue).unwrap()).unwrap(),
                   json!([{"id":"other","filename":"保留.webm"}]));
        fs::remove_file(sibling).unwrap();
        fs::remove_file(catalogue.with_extension("lock")).unwrap();
        fs::remove_file(catalogue).unwrap();
        fs::remove_dir(path.parent().unwrap()).unwrap();
        fs::remove_dir(root.join("outputs")).unwrap();
        fs::remove_dir(root).unwrap();
    }
}
