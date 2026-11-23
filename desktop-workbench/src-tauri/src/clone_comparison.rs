use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

pub enum ComparisonSource {
    Native(Vec<u8>),
    Depth(String),
    Asset { id: String, start: f64, end: f64 },
}

pub fn valid_id(value: &str) -> bool {
    !value.is_empty() && value.len() <= 128
        && value.bytes().all(|byte| byte.is_ascii_alphanumeric() || byte == b'-')
}

impl ComparisonSource {
    pub fn from_data_url(value: String) -> Result<Self, String> {
        use base64::Engine;
        let encoded = value.strip_prefix("data:video/mp4;base64,").ok_or("原参考视频格式无效")?;
        if encoded.len() > 67 * 1024 * 1024 { return Err("原参考视频片段过大".into()); }
        let bytes = base64::engine::general_purpose::STANDARD.decode(encoded).map_err(|_| "原参考视频编码无效")?;
        if bytes.len() < 12 || &bytes[4..8] != b"ftyp" { return Err("原参考视频不是 MP4".into()); }
        Ok(Self::Native(bytes))
    }
    pub fn new(depth_id: Option<String>, source_id: Option<String>, start: Option<f64>, end: Option<f64>) -> Result<Self, String> {
        if let Some(id) = source_id {
            if !valid_id(&id) { return Err("原视频资产 ID 无效".into()); }
            let (start, end) = start.zip(end).ok_or("原视频截取区间缺失")?;
            if !start.is_finite() || !end.is_finite() || start < 0.0 || end <= start {
                return Err("原视频截取区间无效".into());
            }
            return Ok(Self::Asset { id, start, end });
        }
        match depth_id {
            Some(id) if valid_id(&id) => Ok(Self::Depth(id)),
            _ => Err("原视频参考信息缺失或无效".into()),
        }
    }

    pub fn resolve(&self, root: &Path, base_url: &str) -> Result<SourceClip, String> {
        match self {
            Self::Native(bytes) => {
                let directory = root.join(".tmp/clone-comparison");
                fs::create_dir_all(&directory).map_err(|e| e.to_string())?;
                let unique = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|e| e.to_string())?.as_nanos();
                let clip = SourceClip {path:directory.join(format!("native-{unique}.mp4")),temporary:true};
                fs::write(&clip.path,bytes).map_err(|e| e.to_string())?;
                Ok(clip)
            }
            Self::Depth(id) => {
                let path = root.join("outputs/clone").join(id).join("clip.mp4");
                if !path.is_file() { return Err("原参考视频片段不存在，无法导出对比".into()); }
                Ok(SourceClip { path, temporary: false })
            }
            Self::Asset { id, start, end } => {
                // 使用播放器相同的原片接口，保留用户选择的区间。
                let url = format!("{base_url}/api/clone/assets/{id}/clip?start={start}&end={end}");
                let response = ureq::AgentBuilder::new().redirects(0)
                    .timeout_read(Duration::from_secs(600)).build()
                    .get(&url).call().map_err(|error| format!("读取原参考视频失败：{error}"))?;
                let directory = root.join(".tmp/clone-comparison");
                fs::create_dir_all(&directory).map_err(|error| format!("创建对比临时目录失败：{error}"))?;
                let unique = SystemTime::now().duration_since(UNIX_EPOCH).map_err(|error| error.to_string())?.as_nanos();
                let clip = SourceClip { path: directory.join(format!("{id}-{unique}.mp4")), temporary: true };
                let mut file = fs::OpenOptions::new().write(true).create_new(true).open(&clip.path)
                    .map_err(|error| format!("创建原片临时文件失败：{error}"))?;
                let bytes = std::io::copy(&mut response.into_reader(), &mut file)
                    .map_err(|error| format!("写入原参考视频失败：{error}"))?;
                if bytes == 0 { return Err("原参考视频片段为空".into()); }
                Ok(clip)
            }
        }
    }
}

pub struct SourceClip {
    pub path: PathBuf,
    temporary: bool,
}

impl Drop for SourceClip {
    fn drop(&mut self) {
        if self.temporary { let _ = fs::remove_file(&self.path); }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    use std::net::TcpListener;

    #[test]
    fn native_source_is_bounded_and_temporary() {
        use base64::Engine;
        let bytes=b"\x00\x00\x00\x18ftypmp42";
        let source=ComparisonSource::from_data_url(format!("data:video/mp4;base64,{}",base64::engine::general_purpose::STANDARD.encode(bytes))).unwrap();
        let root=std::env::temp_dir().join(format!("clone-native-export-test-{}",std::process::id()));
        let clip=source.resolve(&root,"http://unavailable").unwrap();
        let path=clip.path.clone();
        assert_eq!(fs::read(&path).unwrap(),bytes);
        drop(clip);
        assert!(!path.exists());
        fs::remove_dir_all(root).unwrap();
        assert!(ComparisonSource::from_data_url("data:video/mp4;base64,bm90IHZpZGVv".into()).is_err());
    }
    #[test]
    fn clone_comparison_validates_source_and_interval() {
        assert!(ComparisonSource::new(Some("depth-1".into()), None, None, None).is_ok());
        for (start, end) in [(None, Some(2.0)), (Some(-1.0), Some(2.0)), (Some(2.0), Some(2.0)), (Some(f64::NAN), Some(2.0))] {
            assert!(ComparisonSource::new(None, Some("asset-1".into()), start, end).is_err());
        }
        assert!(ComparisonSource::new(None, Some("../asset".into()), Some(0.0), Some(2.0)).is_err());
        assert!(ComparisonSource::new(None, None, None, None).is_err());
    }

    #[test]
    fn clone_comparison_asset_clip_preserves_interval_and_cleans_up() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        let server = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut buffer = [0; 4096];
            let count = stream.read(&mut buffer).unwrap();
            assert!(String::from_utf8_lossy(&buffer[..count]).starts_with("GET /api/clone/assets/asset-1/clip?start=1.25&end=3.75 HTTP/1.1"));
            stream.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nConnection: close\r\n\r\nclip").unwrap();
        });
        let root = std::env::temp_dir().join(format!("clone-export-test-{}", SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()));
        let source = ComparisonSource::new(Some("stale-depth".into()), Some("asset-1".into()), Some(1.25), Some(3.75)).unwrap();
        let clip = source.resolve(&root, &base).unwrap();
        let path = clip.path.clone();
        assert_eq!(fs::read(&path).unwrap(), b"clip");
        drop(clip);
        assert!(!path.exists());
        server.join().unwrap();
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn clone_comparison_depth_clip_survives_cleanup() {
        let root = std::env::temp_dir().join(format!("clone-depth-test-{}", SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()));
        let path = root.join("outputs/clone/depth-1/clip.mp4");
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, b"original").unwrap();
        let source = ComparisonSource::new(Some("depth-1".into()), None, None, None).unwrap();
        drop(source.resolve(&root, "http://unused").unwrap());
        assert!(path.is_file());
        fs::remove_dir_all(root).unwrap();
    }
}
