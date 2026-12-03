use std::{
    path::{Path, PathBuf},
    sync::{Mutex, OnceLock},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

type Entry = (PathBuf, String, f64);
struct Index {
    directory: PathBuf,
    stamp: Option<SystemTime>,
    loaded: Instant,
    files: Vec<Entry>,
    watch: DirectoryWatch,
}
static INDEX: OnceLock<Mutex<Option<Index>>> = OnceLock::new();

#[cfg(windows)]
struct DirectoryWatch(usize);
#[cfg(windows)]
#[link(name = "kernel32")]
extern "system" {
    fn FindFirstChangeNotificationW(
        path: *const u16,
        subtree: i32,
        filter: u32,
    ) -> *mut std::ffi::c_void;
    fn FindNextChangeNotification(handle: *mut std::ffi::c_void) -> i32;
    fn FindCloseChangeNotification(handle: *mut std::ffi::c_void) -> i32;
    fn WaitForSingleObject(handle: *mut std::ffi::c_void, milliseconds: u32) -> u32;
}
#[cfg(windows)]
impl DirectoryWatch {
    fn new(path: &Path) -> Self {
        use std::os::windows::ffi::OsStrExt;
        let path = path
            .as_os_str()
            .encode_wide()
            .chain(Some(0))
            .collect::<Vec<_>>();
        let handle = unsafe { FindFirstChangeNotificationW(path.as_ptr(), 0, 0x19) } as usize;
        Self(if handle == usize::MAX { 0 } else { handle })
    }
    fn changed(&self) -> bool {
        if self.0 != 0 && unsafe { WaitForSingleObject(self.0 as _, 0) } == 0 {
            unsafe {
                FindNextChangeNotification(self.0 as _);
            }
            return true;
        }
        false
    }
}
#[cfg(windows)]
impl Drop for DirectoryWatch {
    fn drop(&mut self) {
        if self.0 != 0 {
            unsafe {
                FindCloseChangeNotification(self.0 as _);
            }
        }
    }
}
#[cfg(not(windows))]
struct DirectoryWatch;
#[cfg(not(windows))]
impl DirectoryWatch {
    fn new(_path: &Path) -> Self {
        Self
    }
    fn changed(&self) -> bool {
        false
    }
}

pub fn files(directory: &Path, refresh: bool) -> Vec<Entry> {
    let mut cache = INDEX
        .get_or_init(|| Mutex::new(None))
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    let stamp = directory.metadata().and_then(|m| m.modified()).ok();
    if !refresh {
        if let Some(index) = cache.as_ref() {
            if index.directory == directory
                && !index.watch.changed()
                && index.stamp == stamp
                && index.loaded.elapsed() < Duration::from_secs(30)
            {
                return index.files.clone();
            }
        }
    }
    let watch = cache
        .take()
        .filter(|index| index.directory == directory)
        .map(|index| index.watch)
        .unwrap_or_else(|| DirectoryWatch::new(directory));
    watch.changed();
    let files = std::fs::read_dir(directory)
        .into_iter()
        .flatten()
        .filter_map(Result::ok)
        .filter_map(|entry| {
            let path = entry.path();
            if !path
                .extension()
                .and_then(|e| e.to_str())
                .map(|e| {
                    super::LOCAL_WORK_VIDEO_SUFFIXES.contains(&e.to_ascii_lowercase().as_str())
                })
                .unwrap_or(false)
            {
                return None;
            }
            let name = path.file_name()?.to_str()?;
            if let Some(tail) = name.strip_prefix("lan-upscale-input-") {
                if tail.get(..64).is_some_and(|hash| hash.bytes().all(|byte| byte.is_ascii_hexdigit()))
                    && tail.get(64..).is_some_and(|rest| rest == ".mp4" || rest.starts_with('-') && rest.ends_with(".mp4")) {
                    return None;
                }
            }
            let metadata = entry.metadata().ok()?;
            if !metadata.is_file() {
                return None;
            }
            let modified = metadata
                .modified()
                .ok()
                .and_then(|v| v.duration_since(UNIX_EPOCH).ok())
                .map(|v| v.as_secs_f64())
                .unwrap_or(0.0);
            Some((
                path,
                entry.file_name().to_string_lossy().into_owned(),
                modified,
            ))
        })
        .collect::<Vec<_>>();
    *cache = Some(Index {
        directory: directory.to_path_buf(),
        stamp,
        loaded: Instant::now(),
        files: files.clone(),
        watch,
    });
    files
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cache_reuses_snapshot_and_detects_external_changes() {
        let dir = std::env::temp_dir().join(format!("minimax-video-index-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let first = dir.join("first.mp4");
        std::fs::write(&first, b"video").unwrap();
        assert_eq!(files(&dir, true).len(), 1);
        let before = INDEX
            .get()
            .unwrap()
            .lock()
            .unwrap()
            .as_ref()
            .unwrap()
            .loaded;
        assert_eq!(files(&dir, false).len(), 1);
        assert_eq!(
            INDEX
                .get()
                .unwrap()
                .lock()
                .unwrap()
                .as_ref()
                .unwrap()
                .loaded,
            before
        );
        let added = dir.join("external.WEBM");
        std::fs::write(&added, b"video").unwrap();
        assert_eq!(files(&dir, false).len(), 2);
        std::fs::remove_file(&added).unwrap();
        assert_eq!(files(&dir, false).len(), 1);
        std::fs::remove_file(&first).unwrap();
        std::fs::remove_dir(&dir).unwrap();
        assert!(files(&dir, true).is_empty());
    }
}
