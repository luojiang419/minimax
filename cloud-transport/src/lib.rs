use base64::Engine;
use rustls::pki_types::CertificateDer;
use serde_json::{json, Value};
use std::{collections::HashMap, io::Read, sync::Arc, time::Duration};
use url::Url;

pub const PUBLIC_BASE_URL: &str = "https://129.204.32.182:8443";
const PUBLIC_HOST: &str = "129.204.32.182";
const PUBLIC_PORT: u16 = 8443;
const JSON_LIMIT: u64 = 10 * 1024 * 1024;
const IMAGE_LIMIT: u64 = 6 * 1024 * 1024;

fn checked_url(base_url: &str, path: &str) -> Result<Url, String> {
    let base = Url::parse(base_url).map_err(|_| "云服务地址无效".to_string())?;
    let allowed_remote = base.scheme() == "https" && base.host_str() == Some(PUBLIC_HOST)
        && base.port_or_known_default() == Some(PUBLIC_PORT);
    let allowed_local = base.as_str().trim_end_matches('/') == "http://127.0.0.1:8787";
    if (!allowed_remote && !allowed_local) || base.username() != "" || base.password().is_some()
        || base.path() != "/" || base.query().is_some() || base.fragment().is_some() {
        return Err("云服务地址必须是已配置的 IP:8443，或本机开发地址".into());
    }
    if !path.starts_with('/') || path.contains("://") || path.contains("..") || path.len() > 512 {
        return Err("云服务请求路径无效".into());
    }
    let target = base.join(path).map_err(|_| "云服务请求路径无效".to_string())?;
    if target.origin() != base.origin() { return Err("云服务请求地址越界".into()); }
    Ok(target)
}

pub fn request(
    base_url: &str,
    dev_access_key: &str,
    method: &str,
    path: &str,
    body: Option<&str>,
    headers: &HashMap<String, String>,
    response_type: &str,
    ca_der: &[u8],
) -> Result<Value, String> {
    if !matches!(method, "GET" | "POST") { return Err("不支持的云服务请求方法".into()); }
    if !matches!(response_type, "json" | "base64") { return Err("云服务响应类型无效".into()); }
    if body.is_some_and(|value| value.len() > 80 * 1024 * 1024) { return Err("云服务请求体过大".into()); }
    let target = checked_url(base_url, path)?;
    let mut roots = rustls::RootCertStore::empty();
    roots.add(CertificateDer::from(ca_der.to_vec()))
        .map_err(|_| "内置云服务证书无效".to_string())?;
    let tls = rustls::ClientConfig::builder().with_root_certificates(roots).with_no_client_auth();
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(15))
        .timeout_read(Duration::from_secs(180))
        .redirects(0)
        .tls_config(Arc::new(tls))
        .build();
    let mut call = agent.request(method, target.as_str()).set("Accept", "application/json");
    if body.is_some() { call = call.set("Content-Type", "application/json"); }
    if !dev_access_key.is_empty() {
        if dev_access_key.len() > 128 || !dev_access_key.bytes().all(|c| c.is_ascii_hexdigit()) {
            return Err("开发访问配置无效".into());
        }
        call = call.set("X-Minimax-Dev-Key", dev_access_key);
    }
    for (name, value) in headers {
        if ["authorization", "content-type", "idempotency-key"].contains(&name.to_ascii_lowercase().as_str()) {
            call = call.set(name, value);
        }
    }
    let result = if let Some(data) = body { call.send_string(data) } else { call.call() };
    let response = match result {
        Ok(response) => response,
        Err(ureq::Error::Status(_, response)) => response,
        Err(ureq::Error::Transport(_)) => return Err("无法安全连接云服务，请检查地址、证书或网络".into()),
    };
    let status = response.status();
    let mime = response.header("Content-Type").unwrap_or("application/octet-stream").to_string();
    let limit = if response_type == "base64" { IMAGE_LIMIT } else { JSON_LIMIT };
    let mut bytes = Vec::new();
    response.into_reader().take(limit + 1).read_to_end(&mut bytes)
        .map_err(|_| "读取云服务响应失败".to_string())?;
    if bytes.len() as u64 > limit { return Err("云服务响应过大".into()); }
    let data = if status == 403 && !mime.contains("json") {
        json!({"detail":"云服务访问未授权，请检查开发访问口令"})
    } else if response_type == "base64" && status < 400 {
        json!({"mime":mime,"base64":base64::engine::general_purpose::STANDARD.encode(bytes)})
    } else {
        serde_json::from_slice::<Value>(&bytes).unwrap_or_else(|_| json!({"detail":String::from_utf8_lossy(&bytes).to_string()}))
    };
    Ok(json!({"status":status,"body":data}))
}

#[cfg(test)]
mod tests {
    use super::{checked_url, PUBLIC_BASE_URL};

    #[test]
    fn only_known_cloud_or_local_development_origin() {
        assert!(checked_url(PUBLIC_BASE_URL, "/health").is_ok());
        assert!(checked_url("https://115.231.35.105:8443", "/health").is_err());
        assert!(checked_url("http://127.0.0.1:8787", "/health").is_ok());
        assert!(checked_url("http://115.231.35.105:8443", "/health").is_err());
        assert!(checked_url("https://example.com:8443", "/health").is_err());
        assert!(checked_url("https://115.231.35.105:8443", "https://example.com/").is_err());
    }

    #[test]
    fn only_the_new_production_origin_is_accepted() {
        for origin in ["https://115.231.35.105:8443.evil.test", "https://115.231.35.105:8443/private", "https://user@115.231.35.105:8443", "https://64.90.17.151:8443"] {
            assert!(checked_url(origin, "/health").is_err());
        }
    }
}
