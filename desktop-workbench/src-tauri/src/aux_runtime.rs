use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
use tauri::{AppHandle, Emitter};

const REPO: &str = "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/aux-runtime";
// This runtime release contains the Python/FFmpeg payload required by workbench 0.4.67.
const AUX_RUNTIME_VERSION: &str = "0.4.66";

#[derive(Deserialize)]
struct Manifest {
    version: String,
    files: Vec<Asset>,
}

#[derive(Deserialize)]
struct Asset {
    name: String,
    size: u64,
    sha256: String,
}

fn base_url() -> String { format!("{REPO}/{AUX_RUNTIME_VERSION}") }

fn expected_names() -> Vec<String> {
    let base = format!("MiniMax-H3-{AUX_RUNTIME_VERSION}-Runtime-Setup");
    vec![format!("{base}.exe"), format!("{base}-1.bin"), format!("{base}-2.bin"), format!("{base}-3.bin")]
}

fn validate(manifest: &Manifest) -> Result<(), String> {
    if manifest.version != AUX_RUNTIME_VERSION { return Err("辅助运行时版本与客户端不兼容".into()); }
    let mut names: Vec<_> = manifest.files.iter().map(|asset| asset.name.clone()).collect();
    names.sort();
    let mut expected = expected_names();
    expected.sort();
    if names != expected { return Err("辅助运行时清单文件不完整".into()); }
    for asset in &manifest.files {
        if asset.size == 0 || asset.size > 2_100_000_000 || asset.sha256.len() != 64
            || !asset.sha256.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(format!("辅助运行时清单校验信息无效：{}", asset.name));
        }
    }
    Ok(())
}

fn cache_dir() -> Result<PathBuf, String> {
    let appdata = std::env::var_os("APPDATA").ok_or("无法定位用户数据目录")?;
    Ok(PathBuf::from(appdata).join("MiniMax H3 Workbench").join("aux-runtime").join(AUX_RUNTIME_VERSION))
}

pub(crate) fn trace(message: &str) {
    let Ok(dir) = cache_dir() else { return; };
    if fs::create_dir_all(&dir).is_err() { return; }
    let Ok(mut file) = OpenOptions::new().create(true).append(true).open(dir.join("last-attempt.log")) else { return; };
    let time = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs();
    let _ = writeln!(file, "{time} {message}");
}

fn fetch_manifest() -> Result<(Manifest, ureq::Agent), String> {
    let mut last = String::new();
    for agent in crate::updater::agents_with_timeout(&crate::updater::load(), Duration::from_secs(3600))? {
        match agent.get(&format!("{}/manifest.json", base_url())).set("User-Agent", "MiniMax-H3-Workbench").call() {
            Ok(response) => {
                let manifest: Manifest = serde_json::from_reader(response.into_reader())
                    .map_err(|e| format!("辅助运行时清单无效：{e}"))?;
                validate(&manifest)?;
                return Ok((manifest, agent));
            }
            Err(error) => last = error.to_string(),
        }
    }
    Err(format!("无法从魔塔获取辅助运行时清单：{last}"))
}

fn verified(path: &Path, asset: &Asset) -> bool {
    let Ok(mut file) = fs::File::open(path) else { return false; };
    if file.metadata().map(|m| m.len()).unwrap_or(0) != asset.size { return false; }
    let mut hash = Sha256::new();
    let mut buf = vec![0u8; 1024 * 1024];
    loop {
        match file.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => hash.update(&buf[..n]),
            Err(_) => return false,
        }
    }
    format!("{:x}", hash.finalize()).eq_ignore_ascii_case(&asset.sha256)
}

fn progress(app: Option<&AppHandle>, asset: &Asset, index: usize, total: usize, done: u64) {
    if let Some(app) = app {
        let _ = app.emit("aux-runtime-progress", serde_json::json!({
            "name": asset.name, "index": index, "total": total, "downloaded": done, "size": asset.size
        }));
    }
}

fn download_asset(app: Option<&AppHandle>, agent: &ureq::Agent, dir: &Path, asset: &Asset, index: usize, total: usize) -> Result<(), String> {
    let target = dir.join(&asset.name);
    if verified(&target, asset) {
        trace(&format!("已校验缓存：{}", asset.name));
        progress(app, asset, index, total, asset.size);
        return Ok(());
    }
    if target.exists() { fs::remove_file(&target).map_err(|e| e.to_string())?; }
    let part = dir.join(format!("{}.part", asset.name));
    if verified(&part, asset) {
        fs::rename(&part, &target).map_err(|e| e.to_string())?;
        progress(app, asset, index, total, asset.size);
        return Ok(());
    }
    let mut offset = fs::metadata(&part).map(|m| m.len()).unwrap_or(0);
    if offset >= asset.size { fs::remove_file(&part).map_err(|e| e.to_string())?; offset = 0; }
    trace(&format!("开始下载：{}，续传偏移 {offset}", asset.name));
    let url = format!("{}/{}", base_url(), asset.name);
    let mut request = agent.get(&url).set("User-Agent", "MiniMax-H3-Workbench");
    if offset > 0 { request = request.set("Range", &format!("bytes={offset}-")); }
    let response = request.call().map_err(|e| format!("下载 {} 失败：{e}", asset.name))?;
    if offset > 0 && response.status() == 206
        && !response.header("Content-Range").is_some_and(|range| range.starts_with(&format!("bytes {offset}-"))) {
        return Err(format!("{} 续传范围无效，请重试", asset.name));
    }
    let append = offset > 0 && response.status() == 206
        && response.header("Content-Range").is_some_and(|range| range.starts_with(&format!("bytes {offset}-")));
    if !append { offset = 0; }
    let mut file = OpenOptions::new().create(true).write(true).append(append).truncate(!append)
        .open(&part).map_err(|e| e.to_string())?;
    let mut reader = response.into_reader();
    let mut buf = vec![0u8; 1024 * 1024];
    let mut last = Instant::now();
    progress(app, asset, index, total, offset);
    loop {
        let count = reader.read(&mut buf).map_err(|e| format!("下载 {} 中断：{e}", asset.name))?;
        if count == 0 { break; }
        file.write_all(&buf[..count]).map_err(|e| e.to_string())?;
        offset += count as u64;
        if last.elapsed() >= Duration::from_secs(1) { progress(app, asset, index, total, offset); last = Instant::now(); }
    }
    file.flush().map_err(|e| e.to_string())?;
    if !verified(&part, asset) { return Err(format!("{} 下载不完整或 SHA-256 校验失败，可重试续传", asset.name)); }
    fs::rename(&part, &target).map_err(|e| e.to_string())?;
    trace(&format!("下载并校验完成：{}", asset.name));
    progress(app, asset, index, total, asset.size);
    Ok(())
}

pub fn prepare(app: &AppHandle) -> Result<PathBuf, String> {
    trace("开始获取辅助运行时清单");
    let _ = app.emit("aux-runtime-progress", serde_json::json!({"phase": "manifest"}));
    let result = (|| {
        let (manifest, agent) = fetch_manifest()?;
        trace("辅助运行时清单校验完成");
        let dir = cache_dir()?;
        fs::create_dir_all(&dir).map_err(|e| format!("创建辅助运行时下载目录失败：{e}"))?;
        let total = manifest.files.len();
        for (index, asset) in manifest.files.iter().enumerate() {
            download_asset(Some(app), &agent, &dir, asset, index + 1, total)?;
        }
        Ok(dir.join(expected_names().remove(0)))
    })();
    if let Err(error) = &result { trace(&format!("下载准备失败：{error}")); }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn manifest_requires_exact_version_and_assets() {
        let files = expected_names().into_iter().map(|name| Asset { name, size: 100, sha256: "a".repeat(64) }).collect();
        let mut manifest = Manifest { version: AUX_RUNTIME_VERSION.into(), files };
        assert!(validate(&manifest).is_ok());
        manifest.files.pop();
        assert!(validate(&manifest).is_err());
    }

    #[test]
    #[ignore = "需要访问公开魔塔下载清单"]
    fn public_manifest_can_be_fetched_by_the_desktop_client() {
        let (manifest, agent) = fetch_manifest().unwrap();
        assert_eq!(manifest.version, AUX_RUNTIME_VERSION);
        assert_eq!(manifest.files.len(), 4);
        let first = manifest.files.iter().find(|asset| asset.name.ends_with(".exe")).unwrap();
        let dir = std::env::temp_dir().join(format!("minimax-aux-download-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let result = download_asset(None, &agent, &dir, first, 1, 4);
        let _ = fs::remove_dir_all(&dir);
        result.unwrap();
    }
}
