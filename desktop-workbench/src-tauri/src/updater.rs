use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::{
    fs,
    io::{Read, Write},
    net::{SocketAddr, TcpStream},
    path::PathBuf,
    time::Duration,
};
use tauri::AppHandle;

const PREFIX: &str = "MiniMax-H3-Workbench-Setup-";
const MODELSCOPE_MANIFEST: &str =
    "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json";
const GITHUB_LATEST: &str =
    "https://api.github.com/repos/luojiang419/minimax-h3-workbench-releases/releases/latest";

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

#[derive(Deserialize)]
struct UpdateManifest {
    version: String,
    #[serde(default)]
    notes: String,
    asset: ManifestAsset,
}

#[derive(Deserialize)]
struct ManifestAsset {
    name: String,
    url: String,
    size: u64,
    sha256: String,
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
                .join("MiniMax H3 Workbench")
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
    if settings.release_url != GITHUB_LATEST {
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
pub fn check_workbench_update(download: bool) -> Result<UpdateInfo, String> {
    let settings = load();
    if settings.policy == "disabled" {
        return Err("更新已关闭".into());
    }
    let (release, asset, digest, agent) = release(&settings)?;
    let version = release.tag_name.trim_start_matches('v').to_string();
    let available = newer(&version);
    let mut downloaded = false;
    if available && download {
        let dir = directory()?;
        fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
        let target = dir.join(&asset.name);
        if !verified(&target, &digest, asset.size) {
            let part = target.with_extension("exe.part");
            let response = agent
                .get(&asset.browser_download_url)
                .set("User-Agent", "MiniMax-H3-Workbench")
                .call()
                .map_err(|e| e.to_string())?;
            let mut file = fs::File::create(&part).map_err(|e| e.to_string())?;
            std::io::copy(&mut response.into_reader(), &mut file).map_err(|e| e.to_string())?;
            file.flush().map_err(|e| e.to_string())?;
            if !verified(&part, &digest, asset.size) {
                return Err("安装包大小或 SHA-256 校验失败".into());
            }
            fs::rename(part, &target).map_err(|e| e.to_string())?;
        }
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
pub fn install_workbench_update(app: AppHandle) -> Result<(), String> {
    let settings = load();
    let (release, asset, digest, _) = release(&settings)?;
    if !newer(release.tag_name.trim_start_matches('v')) {
        return Err("没有可安装的新版本".into());
    }
    let target = directory()?.join(asset.name);
    if !verified(&target, &digest, asset.size) {
        return Err("已下载的安装包校验失败".into());
    }
    crate::updater_session::launch(
        &target,
        &digest,
        asset.size,
        release.tag_name.trim_start_matches('v'),
    )?;
    app.exit(0);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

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

    #[test]
    fn direct_download_is_the_default() {
        assert_eq!(UpdateSettings::default().network_mode, "direct");
        let mut legacy = UpdateSettings::default();
        legacy.network_mode = "automaticProxy".into();
        assert_eq!(use_builtin_source(legacy).network_mode, "direct");
    }
}
