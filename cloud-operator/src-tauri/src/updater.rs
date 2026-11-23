use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{fs, io::{Read, Write}, path::{Path, PathBuf}, sync::Mutex, time::Duration};
use tauri::{AppHandle, Manager};

pub const SOURCE: &str = "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/cloud-operator/latest.json";
pub const PREFIX: &str = "MiniMax-Studio-Cloud-Operator-Setup-";
pub const APP_NAME: &str = "minimax-cloud-operator.exe";
const MAX_INSTALLER: u64 = 128 * 1024 * 1024;
static OPERATION: Mutex<()> = Mutex::new(());

#[derive(Clone, Serialize, Deserialize)]
pub struct Asset { pub name: String, pub url: String, pub size: u64, pub sha256: String }
#[derive(Clone, Serialize, Deserialize)]
pub struct Manifest { pub version: String, #[serde(default)] pub notes: String, pub asset: Asset }

pub fn version(value: &str) -> Option<(u32, u32, u32)> {
    let p = value.split('.').collect::<Vec<_>>();
    if p.len() != 3 || p.iter().any(|s| s.is_empty() || !s.bytes().all(|b| b.is_ascii_digit()) || (s.len() > 1 && s.starts_with('0'))) { return None; }
    Some((p[0].parse().ok()?, p[1].parse().ok()?, p[2].parse().ok()?))
}

impl Manifest {
    pub fn validate(&self) -> Result<(), String> {
        let name = format!("{PREFIX}{}.exe", self.version);
        let url = format!("https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/cloud-operator/releases/{}/{name}", self.version);
        if version(&self.version).is_none() || self.asset.name != name || self.asset.url != url
            || self.asset.size < 2 || self.asset.size > MAX_INSTALLER || self.notes.len() > 32768
            || self.asset.sha256.len() != 64 || !self.asset.sha256.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err("管理端更新清单无效，未下载安装包".into());
        }
        Ok(())
    }
    pub fn newer(&self) -> bool { version(&self.version) > version(env!("CARGO_PKG_VERSION")) }
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateInfo {
    pub current_version: String, pub latest_version: String, pub available: bool,
    pub downloaded: bool, pub notes: String, pub source: String, pub message: String,
}

pub fn directory(app: &AppHandle) -> Result<PathBuf, String> {
    let path = app.path().app_local_data_dir().map_err(|e| e.to_string())?.join("updates");
    fs::create_dir_all(&path).map_err(|e| e.to_string())?;
    Ok(path)
}

fn preferences(app: &AppHandle) -> Result<PathBuf, String> {
    Ok(directory(app)?.parent().ok_or("无法定位管理端设置目录")?.join("maintenance.json"))
}

pub fn atomic_json<T: Serialize>(path: &Path, value: &T) -> Result<(), String> {
    let part = path.with_extension("json.part");
    fs::write(&part, serde_json::to_vec(value).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    fs::rename(&part, path).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn operator_get_maintenance_settings(app: AppHandle) -> Result<Value, String> {
    let auto_check = fs::read(preferences(&app)?).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok())
        .and_then(|v| v["autoCheck"].as_bool()).unwrap_or(true);
    let result = fs::read(directory(&app)?.join("last-result.json")).ok()
        .and_then(|b| serde_json::from_slice::<Value>(&b).ok());
    Ok(json!({"autostart":crate::autostart::enabled()?, "autoCheck":auto_check,
        "currentVersion":env!("CARGO_PKG_VERSION"), "source":SOURCE,"lastResult":result}))
}

#[tauri::command]
pub fn operator_set_auto_check(app: AppHandle, enabled: bool) -> Result<bool, String> {
    atomic_json(&preferences(&app)?, &json!({"autoCheck":enabled}))?;
    Ok(enabled)
}

fn agent() -> ureq::Agent {
    ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(15))
        .timeout_read(Duration::from_secs(60)).timeout_write(Duration::from_secs(30)).redirects(5).build()
}

pub fn verified(path: &Path, asset: &Asset) -> bool {
    let Ok(mut file) = fs::File::open(path) else { return false; };
    if file.metadata().map(|m| m.len()).ok() != Some(asset.size) { return false; }
    let mut signature = [0u8; 2];
    if file.read_exact(&mut signature).is_err() || signature != *b"MZ" { return false; }
    let mut hash = Sha256::new(); hash.update(signature);
    let mut buffer = [0u8; 65536];
    loop {
        match file.read(&mut buffer) { Ok(0) => break, Ok(n) => hash.update(&buffer[..n]), Err(_) => return false }
    }
    format!("{:x}", hash.finalize()).eq_ignore_ascii_case(&asset.sha256)
}

fn manifest_path(dir: &Path, version_name: &str) -> Result<PathBuf, String> {
    if version(version_name).is_none() { return Err("更新版本格式无效".into()); }
    Ok(dir.join(format!("checked-{version_name}.json")))
}

pub fn prepared(dir: &Path, expected_version: &str) -> Result<Manifest, String> {
    let manifest: Manifest = serde_json::from_slice(&fs::read(manifest_path(dir, expected_version)?)
        .map_err(|_| "请先检查并下载此版本更新".to_string())?).map_err(|_| "已保存的更新清单损坏，请重新检查".to_string())?;
    manifest.validate()?;
    if manifest.version != expected_version || !manifest.newer() { return Err("没有可安装的新版本，请重新检查更新".into()); }
    Ok(manifest)
}

fn info(manifest: &Manifest, dir: &Path) -> UpdateInfo {
    let available = manifest.newer();
    let downloaded = available && verified(&dir.join(&manifest.asset.name), &manifest.asset);
    UpdateInfo { current_version:env!("CARGO_PKG_VERSION").into(),latest_version:manifest.version.clone(),
        available,downloaded,notes:manifest.notes.clone(),source:SOURCE.into(),
        message:if !available {"已是最新版本"} else if downloaded {"更新已下载并校验，可以安装"} else {"发现管理端新版本"}.into() }
}

fn fetch_manifest() -> Result<Manifest, String> {
    let nonce = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_millis();
    let response = agent().get(&format!("{SOURCE}?check={nonce}")).set("Cache-Control","no-cache")
        .set("User-Agent","MiniMax-Studio-Cloud-Operator").call().map_err(|e| format!("暂时无法检查魔塔更新：{e}"))?;
    if !response.get_url().starts_with("https://") { return Err("更新源必须使用 HTTPS".into()); }
    let mut bytes = Vec::new();
    response.into_reader().take(65537).read_to_end(&mut bytes).map_err(|e| e.to_string())?;
    if bytes.len() > 65536 { return Err("更新清单超过容量限制".into()); }
    let manifest: Manifest = serde_json::from_slice(&bytes).map_err(|_| "魔塔更新清单格式无效".to_string())?;
    manifest.validate()?;
    Ok(manifest)
}

fn download_with(dir: &Path, manifest: &Manifest, agent: &ureq::Agent) -> Result<(), String> {
    let target = dir.join(&manifest.asset.name);
    if verified(&target, &manifest.asset) { return Ok(()); }
    let part = target.with_extension("exe.part");
    let outcome = (|| {
        let response = agent.get(&manifest.asset.url).call().map_err(|e| format!("下载安装包失败：{e}"))?;
        if !response.get_url().starts_with("https://") && !cfg!(test) { return Err("安装包必须通过 HTTPS 下载".into()); }
        let mut output = fs::File::create(&part).map_err(|e| e.to_string())?;
        let bytes = std::io::copy(&mut response.into_reader().take(manifest.asset.size + 1), &mut output).map_err(|e| e.to_string())?;
        output.flush().map_err(|e| e.to_string())?; drop(output);
        if bytes != manifest.asset.size || !verified(&part, &manifest.asset) { return Err("安装包大小或 SHA-256 校验失败，未安装，请重试".into()); }
        fs::rename(&part, &target).map_err(|e| e.to_string())?;
        Ok(())
    })();
    if outcome.is_err() { let _ = fs::remove_file(part); }
    outcome
}

#[tauri::command]
pub async fn operator_check_update(app: AppHandle) -> Result<UpdateInfo, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = OPERATION.try_lock().map_err(|_| "正在处理更新，请稍后重试")?;
        let manifest = fetch_manifest()?; let dir = directory(&app)?;
        if manifest.newer() { atomic_json(&manifest_path(&dir,&manifest.version)?, &manifest)?; }
        Ok(info(&manifest, &dir))
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn operator_prepare_update(app: AppHandle, expected_version: String) -> Result<UpdateInfo, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = OPERATION.try_lock().map_err(|_| "正在处理更新，请稍后重试")?;
        let dir = directory(&app)?; let manifest = prepared(&dir, &expected_version)?;
        download_with(&dir, &manifest, &agent())?;
        Ok(info(&manifest, &dir))
    }).await.map_err(|e| e.to_string())?
}

#[tauri::command]
pub async fn operator_install_update(app: AppHandle, expected_version: String) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let _guard = OPERATION.try_lock().map_err(|_| "正在处理更新，请稍后重试")?;
        let dir = directory(&app)?; let manifest = prepared(&dir, &expected_version)?;
        if !verified(&dir.join(&manifest.asset.name), &manifest.asset) { return Err("安装包已变化，请重新下载并校验更新".into()); }
        crate::update_helper::launch(&dir, manifest)?;
        app.exit(0);
        Ok(())
    }).await.map_err(|e| e.to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fixture() -> Manifest {
        let version="9.0.0";
        let name=format!("{PREFIX}{version}.exe");
        Manifest {version:version.into(),notes:"测试版本".into(),asset:Asset {name:name.clone(),
            url:format!("https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/cloud-operator/releases/{version}/{name}"),
            size:10,sha256:"a".repeat(64)}}
    }
    #[test]
    fn manifest_rejects_foreign_sources_and_version_path_traversal() {
        let manifest = fixture();
        manifest.validate().unwrap();
        for change in ["../0.1.9", "0.1", "0.01.9", "+0.1.9", "0.1.9?x"] { assert!(version(change).is_none()); }
        let mut bad = manifest.clone(); bad.asset.url = bad.asset.url.replace("cloud-operator/releases", "releases"); assert!(bad.validate().is_err());
        let mut bad = manifest.clone(); bad.asset.url += "?redirect=x"; assert!(bad.validate().is_err());
        let mut bad = manifest.clone(); bad.asset.name = "../installer.exe".into(); assert!(bad.validate().is_err());
        assert!(manifest_path(Path::new("test"), "../version").is_err());
    }

    #[test]
    fn checksum_rejects_tampering_wrong_size_and_non_executable() {
        let path = std::env::temp_dir().join(format!("operator-hash-{}.exe",std::process::id()));
        let bytes = b"MZoperator-test";
        let mut asset = Asset {name:"fixture.exe".into(),url:String::new(),size:bytes.len() as u64,sha256:format!("{:x}",Sha256::digest(bytes))};
        fs::write(&path,bytes).unwrap(); assert!(verified(&path,&asset));
        fs::write(&path,b"MZoperator-fake").unwrap(); assert!(!verified(&path,&asset));
        fs::write(&path,b"XXoperator-test").unwrap();asset.sha256=format!("{:x}",Sha256::digest(b"XXoperator-test")); assert!(!verified(&path,&asset));
        let _ = fs::remove_file(path);
    }

    struct TestDir(PathBuf);
    impl TestDir {
        fn new(label:&str)->Self{
            let path=std::env::temp_dir().join(format!("operator-updater-{label}-{}",std::process::id()));
            fs::create_dir_all(&path).unwrap();Self(path)
        }
    }
    impl Drop for TestDir{fn drop(&mut self){let _=fs::remove_dir_all(&self.0);}}
    fn serve(body:&'static [u8])->(String,std::thread::JoinHandle<()>){
        let listener=std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url=format!("http://{}/installer",listener.local_addr().unwrap());
        let thread=std::thread::spawn(move||{
            let (mut socket,_)=listener.accept().unwrap();let mut request=[0;2048];let _=socket.read(&mut request);
            write!(socket,"HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",body.len()).unwrap();
            socket.write_all(body).unwrap();
        });(url,thread)
    }

    #[test]
    fn download_validates_before_replacing_cache_and_removes_partial_on_failure(){
        let dir=TestDir::new("download");let bytes=b"MZtest-installer";
        let mut manifest=fixture();manifest.asset.size=bytes.len() as u64;manifest.asset.sha256=format!("{:x}",Sha256::digest(bytes));
        let target=dir.0.join(&manifest.asset.name);fs::write(&target,b"original-cache").unwrap();
        let (url,thread)=serve(b"MZwrong-installer");manifest.asset.url=url;
        assert!(download_with(&dir.0,&manifest,&agent()).is_err());thread.join().unwrap();
        assert_eq!(fs::read(&target).unwrap(),b"original-cache");assert!(!target.with_extension("exe.part").exists());
        let (url,thread)=serve(bytes);manifest.asset.url=url;
        download_with(&dir.0,&manifest,&agent()).unwrap();thread.join().unwrap();
        assert!(verified(&target,&manifest.asset));
        manifest.asset.url="http://127.0.0.1:1/never-fetch".into();
        download_with(&dir.0,&manifest,&agent()).unwrap();
    }

    #[test]
    fn prepared_update_stays_bound_to_selected_version_and_rejects_mismatched_metadata(){
        let dir=TestDir::new("pinned");let manifest=fixture();
        atomic_json(&manifest_path(&dir.0,"9.0.0").unwrap(),&manifest).unwrap();
        assert_eq!(prepared(&dir.0,"9.0.0").unwrap().version,"9.0.0");
        assert!(prepared(&dir.0,"9.0.1").is_err());
        let mut wrong=manifest;wrong.version="9.0.1".into();
        atomic_json(&manifest_path(&dir.0,"9.0.0").unwrap(),&wrong).unwrap();
        assert!(prepared(&dir.0,"9.0.0").is_err());
    }
}
