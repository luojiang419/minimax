use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::{Read, Write},
    net::{SocketAddr, TcpStream},
    path::PathBuf,
    sync::Mutex,
    time::Duration,
};
use tauri::AppHandle;

#[cfg(not(feature = "lite"))]
pub(crate) const PREFIX: &str = "MiniMax-H3-Workbench-Setup-";
#[cfg(feature = "lite")]
pub(crate) const PREFIX: &str = "MiniMax-Lite-Setup-";
#[cfg(feature = "lite")]
const MODELSCOPE_MANIFEST: &str = "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/lite/latest.json";
#[cfg(not(feature = "lite"))]
const MODELSCOPE_MANIFEST: &str =
    "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json";
const GITHUB_LATEST: &str =
    "https://api.github.com/repos/luojiang419/minimax-h3-workbench-releases/releases/latest";
#[cfg(feature = "lite")]
pub(crate) const DATA_FOLDER: &str = "MiniMax Studio Lite";
#[cfg(not(feature = "lite"))]
pub(crate) const DATA_FOLDER: &str = "MiniMax H3 Workbench";
static UPDATE_OPERATION: Mutex<()> = Mutex::new(());

#[derive(Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", default)]
pub struct UpdateSettings {
    pub policy: String,
    pub network_mode: String,
    pub manual_proxy_url: String,
    pub release_url: String,
}

impl Default for UpdateSettings {
    fn default() -> Self {
        Self {
            policy: "automatic".into(),
            network_mode: "direct".into(),
            manual_proxy_url: "http://127.0.0.1:7890".into(),
            release_url: MODELSCOPE_MANIFEST.into(),
        }
    }
}

#[derive(Deserialize)]
struct Release {
    tag_name: String,
    #[serde(default)]
    body: String,
    #[serde(default)]
    draft: bool,
    #[serde(default)]
    prerelease: bool,
    #[serde(default)]
    assets: Vec<Asset>,
}
#[derive(Deserialize)]
struct Asset {
    name: String,
    browser_download_url: String,
    size: u64,
    #[serde(default)]
    digest: String,
}

#[derive(Serialize, Deserialize)]
struct UpdateManifest {
    version: String,
    #[serde(default)]
    notes: String,
    asset: ManifestAsset,
}

#[derive(Serialize, Deserialize)]
struct ManifestAsset {
    name: String,
    url: String,
    size: u64,
    sha256: String,
}

impl UpdateManifest {
    fn validate(&self) -> Result<(), String> {
        if parse_version(&self.version).is_none()
            || self.asset.name != format!("{PREFIX}{}.exe", self.version)
            || !valid_download_url(&self.asset.url)
            || self.asset.size == 0
            || self.asset.sha256.len() != 64
            || !self.asset.sha256.bytes().all(|b| b.is_ascii_hexdigit())
        {
            return Err("已准备更新的版本或安装包信息无效，请重新检查更新".into());
        }
        Ok(())
    }
}

fn prepared_path(dir: &std::path::Path, version: &str) -> Result<PathBuf, String> {
    if parse_version(version).is_none() {
        return Err("更新版本格式无效".into());
    }
    Ok(dir.join(format!("prepared-{version}.json")))
}

fn save_prepared(dir: &std::path::Path, update: &UpdateManifest) -> Result<(), String> {
    update.validate()?;
    let target = prepared_path(dir, &update.version)?;
    let part = target.with_extension("json.part");
    fs::write(&part, serde_json::to_vec(update).map_err(|e| e.to_string())?)
        .map_err(|e| format!("保存更新信息失败：{e}"))?;
    fs::rename(part, target).map_err(|e| format!("保存更新信息失败：{e}"))
}

fn load_prepared(dir: &std::path::Path, version: &str) -> Result<UpdateManifest, String> {
    let bytes = fs::read(prepared_path(dir, version)?)
        .map_err(|_| "已准备更新的信息缺失，请重新检查更新".to_string())?;
    let update: UpdateManifest = serde_json::from_slice(&bytes)
        .map_err(|_| "已准备更新的信息损坏，请重新检查更新".to_string())?;
    update.validate()?;
    if update.version != version {
        return Err("已准备更新的版本不一致，请重新检查更新".into());
    }
    Ok(update)
}

// 下载失败时保留原文件；临时包校验通过并关闭句柄后才替换缓存。
fn ensure_installer(
    dir: &std::path::Path,
    asset: &ManifestAsset,
    agent: &ureq::Agent,
) -> Result<PathBuf, String> {
    let target = dir.join(&asset.name);
    let digest = asset.sha256.to_ascii_lowercase();
    if verified(&target, &digest, asset.size) {
        return Ok(target);
    }
    let part = target.with_extension("exe.part");
    let outcome = (|| {
        let response = agent.get(&asset.url)
            .set("User-Agent", "MiniMax-H3-Workbench")
            .call().map_err(|e| format!("下载安装包失败：{e}"))?;
        let mut file = fs::File::create(&part).map_err(|e| e.to_string())?;
        std::io::copy(&mut response.into_reader(), &mut file).map_err(|e| e.to_string())?;
        file.flush().map_err(|e| e.to_string())?;
        drop(file);
        if !verified(&part, &digest, asset.size) {
            return Err("安装包大小或 SHA-256 校验失败，请重试或手动下载安装包".into());
        }
        fs::rename(&part, &target).map_err(|e| format!("保存安装包失败：{e}"))?;
        Ok(target)
    })();
    if outcome.is_err() {
        let _ = fs::remove_file(&part);
    }
    outcome
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateInfo {
    current_version: String,
    latest_version: String,
    available: bool,
    downloaded: bool,
    notes: String,
    message: String,
}

fn directory() -> Result<PathBuf, String> {
    std::env::var_os("APPDATA")
        .map(|p| {
            PathBuf::from(p)
                .join(DATA_FOLDER)
                .join("updates")
        })
        .ok_or_else(|| "无法定位用户设置目录".into())
}

fn validate(settings: &UpdateSettings) -> Result<(), String> {
    if !matches!(
        settings.policy.as_str(),
        "automatic" | "manual" | "disabled"
    ) {
        return Err("更新策略无效".into());
    }
    if !matches!(
        settings.network_mode.as_str(),
        "automaticProxy" | "manualProxy" | "direct"
    ) {
        return Err("更新网络模式无效".into());
    }
    if settings.network_mode == "manualProxy" {
        ureq::Proxy::new(&settings.manual_proxy_url).map_err(|_| "手动代理地址无效".to_string())?;
    }
    Ok(())
}

pub fn load() -> UpdateSettings {
    let Ok(path) = directory() else {
        return UpdateSettings::default();
    };
    fs::read(path.join("settings.json"))
        .ok()
        .and_then(|v| serde_json::from_slice::<UpdateSettings>(&v).ok())
        .map(use_builtin_source)
        .filter(|s| validate(s).is_ok())
        .unwrap_or_default()
}

fn use_builtin_source(mut settings: UpdateSettings) -> UpdateSettings {
    settings.release_url = MODELSCOPE_MANIFEST.into();
    if settings.network_mode == "automaticProxy" {
        settings.network_mode = "direct".into();
    }
    settings
}

fn valid_download_url(url: &str) -> bool {
    !url.contains(['#', '@'])
        && (url.starts_with("https://github.com/")
            || (url.starts_with("https://modelscope.cn/models/") && url.contains("/resolve/")))
}

#[tauri::command]
pub fn get_update_settings() -> UpdateSettings {
    load()
}

#[tauri::command]
pub fn save_update_settings(settings: UpdateSettings) -> Result<UpdateSettings, String> {
    let settings = use_builtin_source(settings);
    validate(&settings)?;
    let dir = directory()?;
    fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let tmp = dir.join("settings.json.tmp");
    fs::write(
        &tmp,
        serde_json::to_vec_pretty(&settings).map_err(|e| e.to_string())?,
    )
    .map_err(|e| e.to_string())?;
    let target = dir.join("settings.json");
    if target.exists() {
        fs::remove_file(&target).map_err(|e| e.to_string())?;
    }
    fs::rename(tmp, target).map_err(|e| e.to_string())?;
    Ok(settings)
}

fn agents(settings: &UpdateSettings) -> Result<Vec<ureq::Agent>, String> {
    agents_with_timeout(settings, Duration::from_secs(30))
}

pub(crate) fn agents_with_timeout(settings: &UpdateSettings, timeout: Duration) -> Result<Vec<ureq::Agent>, String> {
    let mut proxies = Vec::new();
    match settings.network_mode.as_str() {
        "manualProxy" => proxies.push(settings.manual_proxy_url.clone()),
        "automaticProxy" => {
            for name in ["HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"] {
                if let Ok(value) = std::env::var(name) {
                    if ureq::Proxy::new(&value).is_ok() && !proxies.contains(&value) {
                        proxies.push(value);
                    }
                }
            }
            let address: SocketAddr = "127.0.0.1:7890".parse().unwrap();
            if TcpStream::connect_timeout(&address, Duration::from_millis(180)).is_ok() {
                let local = "http://127.0.0.1:7890".to_string();
                if !proxies.contains(&local) {
                    proxies.push(local);
                }
            }
        }
        _ => {}
    }
    let mut result = Vec::new();
    if settings.network_mode != "manualProxy" {
        result.push(
            ureq::AgentBuilder::new()
                .timeout(timeout)
                .timeout_connect(Duration::from_secs(10))
                .timeout_read(Duration::from_secs(120))
                .build(),
        );
    }
    for proxy in proxies {
        result.push(
            ureq::AgentBuilder::new()
                .timeout(timeout)
                .timeout_connect(Duration::from_secs(10))
                .timeout_read(Duration::from_secs(120))
                .proxy(ureq::Proxy::new(&proxy).map_err(|e| e.to_string())?)
                .build(),
        );
    }
    Ok(result)
}

fn release(settings: &UpdateSettings) -> Result<(Release, Asset, String, ureq::Agent), String> {
    if settings.release_url.is_empty() {
        return Err("请先配置公开更新源".into());
    }
    let mut last = String::new();
    let mut sources = vec![settings.release_url.clone()];
    if !cfg!(feature = "lite") && settings.release_url != GITHUB_LATEST {
        sources.push(GITHUB_LATEST.into());
    }
    for source in sources {
        for agent in agents(settings)? {
            let response = agent
                .get(&source)
                .set("User-Agent", "MiniMax-H3-Workbench")
                .call();
            let Ok(response) = response else {
                last = response.err().unwrap().to_string();
                continue;
            };
            let Ok(bytes) = response
                .into_reader()
                .bytes()
                .collect::<Result<Vec<_>, _>>()
            else {
                last = "读取更新源失败".into();
                continue;
            };
            let Ok(release) = parse_release(&source, &bytes) else {
                last = "更新源返回数据无效".into();
                continue;
            };
            if release.draft || release.prerelease {
                return Err("最新 Release 不是正式版本".into());
            }
            let version = release.tag_name.trim_start_matches('v').to_string();
            if parse_version(&version).is_none() {
                return Err("Release 版本格式无效".into());
            }
            let name = format!("{PREFIX}{version}.exe");
            let Some(asset) = release.assets.iter().find(|a| a.name == name) else {
                return Err(format!("Release 缺少安装包 {name}"));
            };
            let digest = asset
                .digest
                .strip_prefix("sha256:")
                .unwrap_or("")
                .to_ascii_lowercase();
            if digest.len() != 64 || !digest.bytes().all(|b| b.is_ascii_hexdigit()) {
                return Err("Release 安装包缺少 SHA-256 digest".into());
            }
            if !valid_download_url(&asset.browser_download_url) {
                return Err("安装包下载地址无效".into());
            }
            let selected = Asset {
                name: asset.name.clone(),
                browser_download_url: asset.browser_download_url.clone(),
                size: asset.size,
                digest: asset.digest.clone(),
            };
            return Ok((release, selected, digest, agent));
        }
    }
    Err(format!("无法连接更新源：{last}"))
}

fn parse_release(source: &str, bytes: &[u8]) -> Result<Release, serde_json::Error> {
    if source.starts_with("https://api.github.com/") {
        return serde_json::from_slice(bytes);
    }
    let manifest: UpdateManifest = serde_json::from_slice(bytes)?;
    Ok(Release {
        tag_name: format!("v{}", manifest.version),
        body: manifest.notes,
        draft: false,
        prerelease: false,
        assets: vec![Asset {
            name: manifest.asset.name,
            browser_download_url: manifest.asset.url,
            size: manifest.asset.size,
            digest: format!("sha256:{}", manifest.asset.sha256),
        }],
    })
}

pub(crate) fn parse_version(value: &str) -> Option<(u32, u32, u32)> {
    let parts = value
        .split('.')
        .map(str::parse::<u32>)
        .collect::<Result<Vec<_>, _>>()
        .ok()?;
    match parts.as_slice() {
        [major, minor, patch] => Some((*major, *minor, *patch)),
        _ => None,
    }
}

fn newer(version: &str) -> bool {
    parse_version(version) > parse_version(env!("CARGO_PKG_VERSION"))
}

#[tauri::command]
pub async fn check_workbench_update(download: bool) -> Result<UpdateInfo, String> {
    tauri::async_runtime::spawn_blocking(move || check_update(download))
        .await.map_err(|e| e.to_string())?
}

fn check_update(download: bool) -> Result<UpdateInfo, String> {
    let _operation = UPDATE_OPERATION.try_lock().map_err(|_| "正在准备更新，请稍后重试".to_string())?;
    let settings = load();
    if settings.policy == "disabled" {
        return Err("更新已关闭".into());
    }
    let (release, asset, digest, _) = release(&settings)?;
    let version = release.tag_name.trim_start_matches('v').to_string();
    let available = newer(&version);
    let mut downloaded = false;
    if available && download {
        let dir = directory()?;
        fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
        let update = UpdateManifest {
            version: version.clone(),
            notes: release.body.clone(),
            asset: ManifestAsset {
                name: asset.name,
                url: asset.browser_download_url,
                size: asset.size,
                sha256: digest,
            },
        };
        update.validate()?;
        let agent = agents_with_timeout(&settings, Duration::from_secs(1800))?
            .into_iter().next().ok_or("更新网络配置无效")?;
        ensure_installer(&dir, &update.asset, &agent)?;
        save_prepared(&dir, &update)?;
        downloaded = true;
    }
    Ok(UpdateInfo {
        current_version: env!("CARGO_PKG_VERSION").into(),
        latest_version: version,
        available,
        downloaded,
        notes: release.body,
        message: if !available {
            "已是最新版本".into()
        } else if downloaded {
            "更新已下载，可以安装".into()
        } else {
            "发现新版本".into()
        },
    })
}

pub(crate) fn verified(path: &PathBuf, digest: &str, size: u64) -> bool {
    let Ok(mut file) = fs::File::open(path) else {
        return false;
    };
    if file.metadata().map(|m| m.len()).unwrap_or(0) != size {
        return false;
    }
    let mut hash = Sha256::new();
    let mut buf = [0u8; 65536];
    loop {
        match file.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => hash.update(&buf[..n]),
            Err(_) => return false,
        }
    }
    format!("{:x}", hash.finalize()) == digest
}

#[tauri::command]
pub async fn install_workbench_update(app: AppHandle, expected_version: String, service: tauri::State<'_, crate::ServiceState>) -> Result<(), String> {
    let _service = std::sync::Arc::clone(service.inner());
    tauri::async_runtime::spawn_blocking(move || {
        let _operation = UPDATE_OPERATION.try_lock().map_err(|_| "正在准备更新，请稍后重试".to_string())?;
        let settings = load();
        if settings.policy == "disabled" {
            return Err("更新已关闭".into());
        }
        let dir = directory()?;
        // 安装必须使用弹窗对应的已下载版本，禁止重新读取 latest 后切换到其他版本。
        let update = load_prepared(&dir, &expected_version)?;
        if !newer(&update.version) {
            return Err("没有可安装的新版本".into());
        }
        let agent = agents_with_timeout(&settings, Duration::from_secs(1800))?
            .into_iter().next().ok_or("更新网络配置无效")?;
        let target = ensure_installer(&dir, &update.asset, &agent)?;
        // 旧服务确认退出后才交接更新器；不能只退出桌面留下旧 Python 占用端口。
        #[cfg(not(feature = "lite"))]
        crate::stop_all_services(&_service, "desktop.update")?;
        crate::updater_session::launch(&target, &update.asset.sha256.to_ascii_lowercase(), update.asset.size, &update.version)?;
        app.exit(0);
        Ok(())
    }).await.map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    struct TestDir(PathBuf);
    impl TestDir {
        fn new() -> Self {
            static NEXT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
            let dir = std::env::temp_dir().join(format!("minimax-update-{}-{}",
                std::process::id(), NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed)));
            fs::create_dir_all(&dir).unwrap();
            Self(dir)
        }
    }
    impl Drop for TestDir {
        fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
    }

    fn fixture(version: &str, bytes: &[u8]) -> UpdateManifest {
        UpdateManifest {
            version: version.into(), notes: "test".into(),
            asset: ManifestAsset {
                name: format!("{PREFIX}{version}.exe"),
                url: format!("https://modelscope.cn/models/test/repo/resolve/master/{version}.exe"),
                size: bytes.len() as u64,
                sha256: format!("{:x}", Sha256::digest(bytes)),
            },
        }
    }

    fn serve_once(bytes: &'static [u8]) -> (String, std::thread::JoinHandle<String>) {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let url = format!("http://{}/installer.exe", listener.local_addr().unwrap());
        let handle = std::thread::spawn(move || {
            let deadline = std::time::Instant::now() + Duration::from_secs(10);
            let mut stream = loop {
                if let Ok((stream, _)) = listener.accept() { break stream; }
                assert!(std::time::Instant::now() < deadline, "installer request missing");
                std::thread::sleep(Duration::from_millis(10));
            };
            stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
            let mut request = Vec::new();
            let mut byte = [0u8; 1];
            while !request.ends_with(b"\r\n\r\n") {
                stream.read_exact(&mut byte).unwrap();
                request.push(byte[0]);
            }
            write!(stream, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", bytes.len()).unwrap();
            stream.write_all(bytes).unwrap();
            String::from_utf8(request).unwrap()
        });
        (url, handle)
    }

    #[test]
    fn prepared_version_survives_a_new_release_and_restart() {
        let dir = TestDir::new();
        let old = fixture("0.4.141", b"old installer");
        save_prepared(&dir.0, &old).unwrap();
        save_prepared(&dir.0, &fixture("0.4.142", b"new installer")).unwrap();
        let selected = load_prepared(&dir.0, "0.4.141").unwrap();
        assert_eq!(selected.version, old.version);
        assert_eq!(selected.asset.sha256, old.asset.sha256);
        assert_eq!(selected.asset.url, old.asset.url);
        fs::write(dir.0.join(&old.asset.name), b"old installer").unwrap();
        let target = ensure_installer(&dir.0, &selected.asset, &ureq::agent()).unwrap();
        assert_eq!(fs::read(target).unwrap(), b"old installer");
        assert!(load_prepared(&dir.0, "0.4.143").is_err());
    }

    #[test]
    fn prepared_metadata_rejects_wrong_version_paths_and_digest() {
        let dir = TestDir::new();
        assert!(load_prepared(&dir.0, "../../bad").is_err());
        let mut update = fixture("0.4.141", b"installer");
        update.asset.name = "../../malicious.exe".into();
        assert!(save_prepared(&dir.0, &update).is_err());
        update = fixture("0.4.141", b"installer");
        save_prepared(&dir.0, &update).unwrap();
        fs::copy(prepared_path(&dir.0, "0.4.141").unwrap(), prepared_path(&dir.0, "0.4.142").unwrap()).unwrap();
        assert!(load_prepared(&dir.0, "0.4.142").is_err());
        update.asset.sha256 = "z".repeat(64);
        assert!(save_prepared(&dir.0, &update).is_err());
    }

    #[test]
    fn valid_cache_is_reused_without_network() {
        let dir = TestDir::new();
        let mut update = fixture("0.4.141", b"installer");
        update.asset.url = "http://127.0.0.1:1/unreachable".into();
        fs::write(dir.0.join(&update.asset.name), b"installer").unwrap();
        ensure_installer(&dir.0, &update.asset, &ureq::agent()).unwrap();
    }

    #[test]
    fn missing_and_same_size_corrupt_cache_are_downloaded_and_replaced() {
        for corrupt in [false, true] {
            let dir = TestDir::new();
            let mut update = fixture("0.4.141", b"installer");
            let (url, server) = serve_once(b"installer");
            update.asset.url = url;
            let target = dir.0.join(&update.asset.name);
            if corrupt { fs::write(&target, b"corrupted").unwrap(); }
            // 上次中断残留不能作为成功下载复用。
            fs::write(target.with_extension("exe.part"), b"incomplete").unwrap();
            ensure_installer(&dir.0, &update.asset, &ureq::agent()).unwrap();
            assert!(verified(&target, &update.asset.sha256, update.asset.size));
            assert!(!target.with_extension("exe.part").exists());
            let request = server.join().unwrap();
            assert!(request.starts_with("GET /installer.exe "));
        }
    }

    #[test]
    fn bad_server_content_never_replaces_cache_or_leaves_a_partial() {
        let dir = TestDir::new();
        let mut update = fixture("0.4.141", b"installer");
        let target = dir.0.join(&update.asset.name);
        fs::write(&target, b"prior cache").unwrap();
        let (url, server) = serve_once(b"corrupted");
        update.asset.url = url;
        let error = ensure_installer(&dir.0, &update.asset, &ureq::agent()).unwrap_err();
        assert!(error.contains("SHA-256"));
        assert_eq!(fs::read(&target).unwrap(), b"prior cache");
        assert!(!target.with_extension("exe.part").exists());
        server.join().unwrap();
    }

    #[test]
    fn release_version_must_be_numeric_semver() {
        assert_eq!(parse_version("0.4.2"), Some((0, 4, 2)));
        assert_eq!(parse_version("0.4.2-beta"), None);
        assert_eq!(parse_version("../../bad"), None);
    }

    #[test]
    fn update_source_is_always_builtin() {
        let mut settings = UpdateSettings::default();
        settings.release_url = "http://api.github.com/repos/example/releases/latest".into();
        let settings = use_builtin_source(settings);
        assert_eq!(settings.release_url, MODELSCOPE_MANIFEST);
        assert!(validate(&settings).is_ok());
    }

    #[test]
    fn hidden_source_can_be_omitted_by_frontend() {
        let settings: UpdateSettings = serde_json::from_str(
            r#"{"policy":"manual","networkMode":"direct","manualProxyUrl":""}"#,
        )
        .unwrap();
        assert_eq!(settings.release_url, MODELSCOPE_MANIFEST);
    }

    #[test]
    fn modelscope_manifest_is_normalized() {
        let json = br#"{"version":"0.4.11","notes":"test","asset":{"name":"MiniMax-H3-Workbench-Setup-0.4.11.exe","url":"https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.11/MiniMax-H3-Workbench-Setup-0.4.11.exe","size":42,"sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}}"#;
        let release = parse_release(MODELSCOPE_MANIFEST, json).unwrap();
        assert_eq!(release.tag_name, "v0.4.11");
        assert_eq!(release.assets[0].size, 42);
        assert!(valid_download_url(&release.assets[0].browser_download_url));
    }

    #[cfg(feature = "lite")]
    #[test]
    fn lite_channel_and_cache_are_separate_from_workbench() {
        assert!(MODELSCOPE_MANIFEST.ends_with("/updates/lite/latest.json"));
        assert_eq!(DATA_FOLDER, "MiniMax Studio Lite");
        let mut update = fixture("99.0.0", b"installer");
        assert_eq!(update.asset.name, "MiniMax-Lite-Setup-99.0.0.exe");
        assert!(update.validate().is_ok());
        update.asset.name = "MiniMax-H3-Workbench-Setup-99.0.0.exe".into();
        assert!(update.validate().is_err());
    }

    #[test]
    fn direct_download_is_the_default() {
        assert_eq!(UpdateSettings::default().network_mode, "direct");
        let mut legacy = UpdateSettings::default();
        legacy.network_mode = "automaticProxy".into();
        assert_eq!(use_builtin_source(legacy).network_mode, "direct");
    }
}
