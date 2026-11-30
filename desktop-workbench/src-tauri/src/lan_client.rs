//! 免 Python 客户端的发现、配置及流式服务器转发；本机生成仍由完整后端负责。
use axum::{
    body::{Body, Bytes},
    extract::{Request, State},
    http::{HeaderMap, StatusCode},
    response::{IntoResponse, Response},
    routing::any,
    Router,
};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    fs,
    io::Write,
    net::{Ipv4Addr, SocketAddr, UdpSocket},
    path::PathBuf,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    time::{Duration, Instant},
};

const GROUP: Ipv4Addr = Ipv4Addr::new(239, 255, 77, 63);
static CLIENT: Mutex<Option<Arc<NativeClient>>> = Mutex::new(None);

pub struct NativeClient {
    root: PathBuf,
    config_lock: Mutex<()>,
    peers: Mutex<HashMap<String, (Instant, Value)>>,
    stop: AtomicBool,
    base: String,
    http: reqwest::Client,
    discovery_port: u16,
    discovery_error: Mutex<String>,
}

fn io_error(error: impl std::fmt::Display) -> String {
    error.to_string()
}

impl NativeClient {
    pub fn start(root: PathBuf, discovery_port: u16) -> Result<Arc<Self>, String> {
        let listener = std::net::TcpListener::bind(("127.0.0.1", 0)).map_err(io_error)?;
        listener.set_nonblocking(true).map_err(io_error)?;
        let base = format!("http://{}", listener.local_addr().map_err(io_error)?);
        let client = Arc::new(Self {
            root,
            config_lock: Mutex::new(()),
            peers: Mutex::new(HashMap::new()),
            stop: AtomicBool::new(false),
            base,
            http: reqwest::Client::builder()
                .no_proxy()
                .redirect(reqwest::redirect::Policy::none())
                .timeout(Duration::from_secs(180))
                .build()
                .map_err(io_error)?,
            discovery_port,
            discovery_error: Mutex::new(String::new()),
        });
        client.config()?;
        let server = client.clone();
        std::thread::Builder::new()
            .name("native-lan-http".into())
            .spawn(move || {
                let runtime = tokio::runtime::Builder::new_multi_thread()
                    .worker_threads(2)
                    .enable_all()
                    .build()
                    .unwrap();
                runtime.block_on(async move {
                    let socket = tokio::net::TcpListener::from_std(listener).unwrap();
                    let app = Router::new()
                        .fallback(any(handle))
                        .with_state(server.clone());
                    let shutdown = server.clone();
                    let _ = axum::serve(socket, app)
                        .with_graceful_shutdown(async move {
                            while !shutdown.stop.load(Ordering::Relaxed) {
                                tokio::time::sleep(Duration::from_millis(200)).await;
                            }
                        })
                        .await;
                });
            })
            .map_err(io_error)?;
        let discovery = client.clone();
        std::thread::Builder::new()
            .name("native-lan-discovery".into())
            .spawn(move || {
                if let Err(error) = discovery.discover() {
                    *discovery.discovery_error.lock().unwrap() = error;
                }
            })
            .map_err(io_error)?;
        Ok(client)
    }

    pub fn stop(&self) {
        self.stop.store(true, Ordering::Relaxed);
    }
    fn config_path(&self) -> PathBuf {
        self.root.join("config/lan-collaboration.json")
    }
    fn cache(&self) -> PathBuf {
        self.root.join("outputs/upload-cache/lan")
    }

    fn config(&self) -> Result<Value, String> {
        let _lock = self.config_lock.lock().map_err(io_error)?;
        self.load_config()
    }

    fn load_config(&self) -> Result<Value, String> {
        let path = self.config_path();
        if path.is_file() {
            return serde_json::from_slice(&fs::read(path).map_err(io_error)?).map_err(io_error);
        }
        let device = uuid::Uuid::new_v4();
        let name = std::env::var("COMPUTERNAME")
            .or_else(|_| std::env::var("HOSTNAME"))
            .unwrap_or_else(|_| "工作台客户端".into());
        let user = std::env::var("USERNAME")
            .or_else(|_| std::env::var("USER"))
            .unwrap_or_else(|_| name.clone());
        let value = json!({"device_id":device.simple().to_string(),"device_name":name,"user_name":user,
            "access_code":format!("{:06}",device.as_u128()%1_000_000),"compute_enabled":false,"server_enabled":false,
            "server":null,"works_directory":"","shared_directory":""});
        self.write_config(&value)?;
        Ok(value)
    }

    fn write_config(&self, value: &Value) -> Result<(), String> {
        let path = self.config_path();
        fs::create_dir_all(path.parent().unwrap()).map_err(io_error)?;
        let temporary = path.with_extension("json.native-new");
        let mut file = fs::File::create(&temporary).map_err(io_error)?;
        file.write_all(&serde_json::to_vec_pretty(value).map_err(io_error)?)
            .map_err(io_error)?;
        file.sync_all().map_err(io_error)?;
        drop(file);
        fs::rename(temporary, path).map_err(io_error)
    }

    fn save(&self, changes: Value) -> Result<Value, String> {
        let _lock = self.config_lock.lock().map_err(io_error)?;
        let mut cfg = self.load_config()?;
        for (key, value) in changes.as_object().ok_or("配置必须是对象")? {
            cfg[key] = value.clone();
        }
        self.write_config(&cfg)?;
        Ok(cfg)
    }

    fn python_base(&self) -> String {
        let port = fs::read(self.root.join("outputs/runtime/service-endpoints.json"))
            .ok()
            .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
            .and_then(|value| value["web_port"].as_u64())
            .unwrap_or(7860);
        format!("http://127.0.0.1:{port}")
    }

    async fn owned_python(&self) -> Option<String> {
        let cfg = self.config().ok()?;
        let base = self.python_base();
        let response = self
            .http
            .get(format!("{base}/api/lan/info"))
            .timeout(Duration::from_millis(600))
            .send()
            .await
            .ok()?;
        let info = response.json::<Value>().await.ok()?;
        (info["device_id"] == cfg["device_id"]).then_some(base)
    }

    pub async fn endpoint(&self) -> Value {
        if let Some(base) = self.owned_python().await {
            json!({"web_url":base,"native_client":false})
        } else {
            json!({"web_url":self.base,"native_client":true})
        }
    }

    fn device_info(&self) -> Result<Value, String> {
        let cfg = self.config()?;
        Ok(
            json!({"device_id":cfg["device_id"],"device_name":cfg["device_name"],"user_name":cfg["user_name"],
            "compute_enabled":false,"server_enabled":false,"assistant_available":false,"busy":false,"port":0,"address":""}),
        )
    }

    fn devices(&self) -> Vec<Value> {
        self.peers
            .lock()
            .unwrap()
            .values()
            .filter(|(at, _)| at.elapsed() < Duration::from_secs(8))
            .map(|(_, value)| value.clone())
            .collect()
    }

    fn refresh_server(&self) -> Result<Value, String> {
        let _lock = self.config_lock.lock().map_err(io_error)?;
        let mut cfg = self.load_config()?;
        if let Some(peer) = self.devices().iter().find(|peer| {
            peer["device_id"] == cfg["server"]["device_id"] && !cfg["server"].is_null()
        }) {
            if cfg["server"]["base_url"] != peer["base_url"] {
                cfg["server"]["base_url"] = peer["base_url"].clone();
                self.write_config(&cfg)?;
            }
        }
        Ok(cfg)
    }

    async fn server_json(
        &self,
        server: &Value,
        path: &str,
        body: Option<Value>,
    ) -> Result<Value, String> {
        let base = server["base_url"].as_str().ok_or("尚未连接服务器")?;
        let builder = if body.is_some() {
            self.http.post(format!("{base}{path}"))
        } else {
            self.http.get(format!("{base}{path}"))
        };
        let mut request = builder.header(
            "X-Minimax-Lan-Session",
            server["token"].as_str().unwrap_or(""),
        );
        if let Some(body) = body {
            request = request.json(&body);
        }
        let response = request
            .timeout(Duration::from_secs(5))
            .send()
            .await
            .map_err(io_error)?;
        let status = response.status();
        let value = response.json::<Value>().await.map_err(io_error)?;
        if !status.is_success() {
            return Err(value["detail"].as_str().unwrap_or("服务器请求失败").into());
        }
        Ok(value)
    }

    pub async fn state(&self) -> Result<Value, String> {
        if let Some(base) = self.owned_python().await {
            let mut value = self
                .http
                .get(format!("{base}/api/lan/local/state"))
                .send()
                .await
                .map_err(io_error)?
                .json::<Value>()
                .await
                .map_err(io_error)?;
            value["native_client"] = json!(false);
            return Ok(value);
        }
        let mut cfg = self.refresh_server()?;
        let mut error = String::new();
        let assistant = if cfg["server"].is_null() {
            json!({"enabled":false})
        } else {
            match self
                .server_json(&cfg["server"], "/api/lan/assistant/info", None)
                .await
            {
                Ok(value) => value,
                Err(message) => {
                    error = message;
                    json!({"enabled":false,"offline":true})
                }
            }
        };
        if let Some(server) = cfg["server"].as_object_mut() {
            server.remove("token");
        }
        cfg["compute_enabled"] = json!(false);
        cfg["server_enabled"] = json!(false);
        cfg["native_client"] = json!(true);
        cfg["self"] = self.device_info()?;
        cfg["devices"] = json!(self.devices());
        cfg["assistant"] = assistant;
        cfg["server_error"] = json!(error);
        cfg["discovery_error"] = json!(self.discovery_error.lock().unwrap().clone());
        cfg["effective_works_directory"] = if cfg["works_directory"]
            .as_str()
            .is_some_and(|path| !path.is_empty())
        {
            cfg["works_directory"].clone()
        } else {
            json!(self.root.join("outputs/web").to_string_lossy())
        };
        Ok(cfg)
    }

    fn discover(&self) -> Result<(), String> {
        let socket = socket2::Socket::new(
            socket2::Domain::IPV4,
            socket2::Type::DGRAM,
            Some(socket2::Protocol::UDP),
        )
        .map_err(io_error)?;
        socket.set_reuse_address(true).map_err(io_error)?;
        socket
            .bind(&SocketAddr::from(([0, 0, 0, 0], self.discovery_port)).into())
            .map_err(io_error)?;
        let socket: UdpSocket = socket.into();
        super::lan_interfaces::configure_socket(&socket)?;
        let interfaces=super::lan_interfaces::interfaces()?;
        for interface in &interfaces { socket.join_multicast_v4(&GROUP,&interface.address).map_err(io_error)?; }
        socket.set_broadcast(true).map_err(io_error)?;
        socket.set_multicast_ttl_v4(1).map_err(io_error)?;
        socket
            .set_read_timeout(Some(Duration::from_millis(400)))
            .map_err(io_error)?;
        let probe = ureq::AgentBuilder::new()
            .timeout(Duration::from_millis(500))
            .build();
        let mut sent = Instant::now() - Duration::from_secs(3);
        let mut buffer = [0u8; 8192];
        while !self.stop.load(Ordering::Relaxed) {
            if sent.elapsed() >= Duration::from_secs(2) {
                let own = self.device_info()?;
                let python = probe
                    .get(&format!("{}/api/lan/info", self.python_base()))
                    .call()
                    .ok()
                    .and_then(|reply| reply.into_json::<Value>().ok());
                if !python.is_some_and(|info| info["device_id"] == own["device_id"]) {
                    let mut value = own;
                    value["protocol"] = json!("minimax-lan-v1");
                    value["discovery_query"]=json!(true);
                    let bytes=serde_json::to_vec(&value).map_err(io_error)?;
                    for interface in &interfaces {
                        socket2::SockRef::from(&socket).set_multicast_if_v4(&interface.address).map_err(io_error)?;
                        socket.send_to(&bytes,(GROUP,self.discovery_port)).map_err(io_error)?;
                        if let Some(address)=interface.broadcast {socket.send_to(&bytes,(address,self.discovery_port)).map_err(io_error)?;}
                    }
                }
                sent = Instant::now();
            }
            match socket.recv_from(&mut buffer) {
                Ok((count, address)) => {
                    let Ok(mut value) = serde_json::from_slice::<Value>(&buffer[..count]) else {
                        continue;
                    };
                    if value["protocol"] != "minimax-lan-v1"
                        || value["device_id"] == self.config()?["device_id"]
                    {
                        continue;
                    }
                    let Some(id) = value["device_id"].as_str().map(str::to_string) else {
                        continue;
                    };
                    value["address"] = json!(address.ip().to_string());
                    value["base_url"] = json!(format!(
                        "http://{}:{}",
                        address.ip(),
                        value["port"].as_u64().unwrap_or(0)
                    ));
                    self.peers
                        .lock()
                        .unwrap()
                        .insert(id, (Instant::now(), value));
                }
                Err(error)
                    if matches!(
                        error.kind(),
                        std::io::ErrorKind::TimedOut | std::io::ErrorKind::WouldBlock
                    ) => {}
                Err(error) => return Err(error.to_string()),
            }
        }
        Ok(())
    }

    fn cache_info(&self) -> Result<Value, String> {
        let mut count = 0;
        let mut size = 0;
        if self.cache().is_dir() {
            for entry in fs::read_dir(self.cache()).map_err(io_error)? {
                let meta = entry.map_err(io_error)?.metadata().map_err(io_error)?;
                if meta.is_file() {
                    count += 1;
                    size += meta.len();
                }
            }
        }
        Ok(json!({"directory":self.cache(),"count":count,"bytes":size}))
    }

    fn local_works(&self, query: &str) -> Result<Value, String> {
        let path = self.root.join("outputs/lan-collaboration.sqlite3");
        if !path.is_file() {
            return Ok(json!({"items":[],"excluded_filenames":[]}));
        }
        let db =
            rusqlite::Connection::open_with_flags(path, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)
                .map_err(io_error)?;
        let mut statement = db
            .prepare(
                "SELECT kind,data FROM documents WHERE kind IN ('works','workers') ORDER BY rowid",
            )
            .map_err(io_error)?;
        let rows = statement
            .query_map([], |row| {
                Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
            })
            .map_err(io_error)?;
        let params: HashMap<_, _> = url::form_urlencoded::parse(query.as_bytes())
            .into_owned()
            .collect();
        let media = params
            .get("media_type")
            .map(String::as_str)
            .unwrap_or("all");
        let search = params
            .get("query")
            .map(|s| s.to_lowercase())
            .unwrap_or_default();
        let owner = self.config()?["device_id"].clone();
        let mut items = Vec::new();
        let mut excluded = Vec::new();
        for row in rows {
            let (kind, data) = row.map_err(io_error)?;
            let mut work: Value = serde_json::from_str(&data).map_err(io_error)?;
            if kind == "workers" {
                if let Some(name) = work["temporary_source"].as_str() {
                    excluded.push(name.to_string());
                }
                continue;
            }
            if work["owner_id"] != owner {
                if let Some(name) = work["filename"].as_str() {
                    excluded.push(name.to_string());
                }
            }
            if work["source_node"].as_str().is_none_or(str::is_empty) {
                if let Some(name) = work["source_filename"].as_str() {
                    excluded.push(name.to_string());
                }
            }
            if work["owner_id"] != owner
                || (media == "upscaled" && work["isUpscaleVariant"] != true)
                || (media != "all" && media != "upscaled" && work["media_type"] != media)
                || (!search.is_empty() && !data.to_lowercase().contains(&search))
            {
                continue;
            }
            work["clientLocal"] = json!(true);
            work["clientLocalPath"] = work["local_path"].clone();
            work["localPath"] = work["local_path"].clone();
            items.push(work);
        }
        Ok(json!({"items":items,"excluded_filenames":excluded}))
    }
}

fn failure(status: StatusCode, message: impl std::fmt::Display) -> Response {
    (status, axum::Json(json!({"detail":message.to_string()}))).into_response()
}
fn json_response(value: Value) -> Response {
    axum::Json(value).into_response()
}

async fn local_request(
    rt: &Arc<NativeClient>,
    path: &str,
    method: &str,
    body: Bytes,
) -> Result<Response, String> {
    let payload: Value = if body.is_empty() {
        json!({})
    } else {
        serde_json::from_slice(&body).map_err(io_error)?
    };
    match (method, path) {
        ("GET", "/api/lan/info") => Ok(json_response(rt.device_info()?)),
        ("GET", "/api/lan/local/state") => Ok(json_response(rt.state().await?)),
        ("POST", "/api/lan/local/settings") => {
            if payload["compute_enabled"] == true || payload["server_enabled"] == true {
                return Err("请先在连接与服务中启动本机生成服务，再开启算力或服务器角色".into());
            }
            let mut changes = json!({});
            for key in ["device_name", "user_name"] {
                if let Some(value) = payload.get(key) {
                    if value.as_str().is_none_or(|name| name.trim().is_empty()) {
                        return Err("设备或用户名称不能为空".into());
                    }
                    changes[key] = value.clone();
                }
            }
            if let Some(code) = payload.get("access_code") {
                if code
                    .as_str()
                    .is_none_or(|code| code.is_empty() || !code.bytes().all(|c| c.is_ascii_digit()))
                {
                    return Err("访问码请输入数字，可保留前导零".into());
                }
                changes["access_code"] = code.clone();
            }
            let cfg = rt.config()?;
            if !cfg["server"].is_null()
                && (changes.get("device_name").is_some() || changes.get("user_name").is_some())
            {
                rt.server_json(&cfg["server"],"/api/lan/session/identity",Some(json!({"device_id":cfg["device_id"],"device_name":changes.get("device_name").unwrap_or(&cfg["device_name"]),"user_name":changes.get("user_name").unwrap_or(&cfg["user_name"])}))).await?;
            }
            rt.save(changes)?;
            Ok(json_response(rt.state().await?))
        }
        ("POST", "/api/lan/local/connect") => {
            let base = payload["base_url"]
                .as_str()
                .ok_or("请选择服务器")?
                .trim_end_matches('/')
                .to_string();
            super::node_work_url(&base, "/outputs/probe.mp4")?;
            #[cfg(feature = "lite")]
            {
                let host = url::Url::parse(&base).map_err(io_error)?.host_str().unwrap_or("").to_string();
                let address: Ipv4Addr = host.parse().map_err(|_| "Lite 请输入局域网 IPv4 地址")?;
                if !(address.is_private() || address.is_loopback() || address.is_link_local()) {
                    return Err("Lite 仅连接局域网服务器".into());
                }
            }
            let cfg = rt.config()?;
            let reply=rt.http.post(format!("{base}/api/lan/session")).json(&json!({"device_id":cfg["device_id"],"device_name":cfg["device_name"],"user_name":cfg["user_name"],"access_code":payload["access_code"]})).send().await.map_err(io_error)?;
            let status = reply.status();
            let mut server = reply.json::<Value>().await.map_err(io_error)?;
            if !status.is_success() {
                return Ok(failure(
                    status,
                    server["detail"].as_str().unwrap_or("连接失败"),
                ));
            }
            if server["device_id"] == cfg["device_id"] {
                return Err("不能连接自己的服务器".into());
            }
            server["base_url"] = json!(base);
            rt.save(json!({"server":server,"server_enabled":false}))?;
            Ok(json_response(rt.state().await?))
        }
        ("POST", "/api/lan/local/disconnect") => {
            rt.save(json!({"server":null}))?;
            Ok(json_response(rt.state().await?))
        }
        ("GET", "/api/lan/local/storage") => {
            let cfg = rt.config()?;
            Ok(json_response(
                json!({"works_directory":cfg["works_directory"],"shared_directory":cfg["shared_directory"]}),
            ))
        }
        ("POST", "/api/lan/local/storage") => {
            for key in ["works_directory", "shared_directory"] {
                if !payload[key].is_string() {
                    return Err("保存路径必须是文本".into());
                }
            }
            let directory = payload["works_directory"].as_str().unwrap();
            let folder = if directory.is_empty() {
                rt.root.join("outputs/web")
            } else {
                PathBuf::from(directory)
            };
            if !folder.is_absolute() {
                return Err("作品目录必须是绝对路径".into());
            }
            if !payload["shared_directory"].as_str().unwrap().is_empty()
                && !payload["shared_directory"]
                    .as_str()
                    .unwrap()
                    .starts_with("\\\\")
            {
                return Err("其他设备访问路径请填写 UNC 共享目录".into());
            }
            fs::create_dir_all(&folder).map_err(io_error)?;
            let probe = folder.join(format!(
                ".workbench-write-{}",
                rt.config()?["device_id"].as_str().unwrap()
            ));
            let mut file = fs::File::create(&probe).map_err(io_error)?;
            file.write_all(b"workbench").map_err(io_error)?;
            file.sync_all().map_err(io_error)?;
            drop(file);
            fs::remove_file(probe).map_err(io_error)?;
            rt.save(
                json!({"works_directory":directory,"shared_directory":payload["shared_directory"]}),
            )?;
            Ok(json_response(payload))
        }
        ("GET", "/api/lan/local/cache") => Ok(json_response(rt.cache_info()?)),
        ("DELETE", "/api/lan/local/cache") => {
            if rt.cache().is_dir() {
                for item in fs::read_dir(rt.cache()).map_err(io_error)? {
                    let path = item.map_err(io_error)?.path();
                    if path.is_file() {
                        fs::remove_file(path).map_err(io_error)?;
                    }
                }
            }
            Ok(json_response(rt.cache_info()?))
        }
        _ => Err("原生客户端不执行本机生成或本机后端操作".into()),
    }
}

async fn handle(State(rt): State<Arc<NativeClient>>, request: Request) -> Response {
    let origin = request
        .headers()
        .get("origin")
        .and_then(|value| value.to_str().ok())
        .unwrap_or("")
        .to_string();
    if !origin.is_empty()
        && origin != rt.base
        && !matches!(
            origin.as_str(),
            "tauri://localhost" | "http://tauri.localhost" | "https://tauri.localhost"
        )
    {
        return failure(StatusCode::FORBIDDEN, "请求来源不属于当前工作台");
    }
    let preflight = request.method() == axum::http::Method::OPTIONS;
    let mut response = if preflight {
        StatusCode::NO_CONTENT.into_response()
    } else {
        match dispatch(rt.clone(), request).await {
            Ok(reply) => reply,
            Err(error) => failure(StatusCode::BAD_GATEWAY, error),
        }
    };
    if !origin.is_empty() {
        response
            .headers_mut()
            .insert("Access-Control-Allow-Origin", origin.parse().unwrap());
        response
            .headers_mut()
            .insert("Access-Control-Allow-Credentials", "true".parse().unwrap());
    }
    response.headers_mut().insert(
        "Access-Control-Allow-Methods",
        "GET, HEAD, POST, PUT, DELETE, OPTIONS".parse().unwrap(),
    );
    response.headers_mut().insert(
        "Access-Control-Allow-Headers",
        "Content-Type, Range, Authorization".parse().unwrap(),
    );
    response.headers_mut().insert(
        "Access-Control-Expose-Headers",
        "Content-Length, Content-Range, Content-Disposition, Accept-Ranges"
            .parse()
            .unwrap(),
    );
    response
}

async fn dispatch(rt: Arc<NativeClient>, request: Request) -> Result<Response, String> {
    let path = request.uri().path().to_string();
    let target = request.uri().path_and_query().unwrap().as_str().to_string();
    let method = request.method().clone();
    #[cfg(feature = "lite")]
    if path == "/api/lan/client/media-client.js" {
        return Ok(Response::builder().header("Content-Type","text/javascript; charset=utf-8")
            .body(Body::from(include_str!("../../lite/media-client.js"))).map_err(io_error)?);
    }
    if path.starts_with("/api/lan/local/") || path == "/api/lan/info" {
        if path == "/api/lan/local/works" && method == axum::http::Method::GET {
            return Ok(json_response(
                rt.local_works(request.uri().query().unwrap_or(""))?,
            ));
        }
        let body = axum::body::to_bytes(request.into_body(), usize::MAX)
            .await
            .map_err(io_error)?;
        return local_request(&rt, &path, method.as_str(), body).await;
    }
    let cfg = rt.refresh_server()?;
    let server = &cfg["server"];
    let base = server["base_url"].as_str().ok_or("请先连接局域网服务器")?;
    let mut headers = HeaderMap::new();
    for (name, value) in request.headers() {
        if !matches!(
            name.as_str(),
            "host"
                | "connection"
                | "content-length"
                | "authorization"
                | "cookie"
                | "origin"
                | "x-minimax-cluster-key"
                | "x-minimax-lan-execute"
                | "x-minimax-lan-session"
                | "accept-encoding"
        ) {
            headers.append(name, value.clone());
        }
    }
    if let Some(length) = request.headers().get("content-length") {
        headers.insert("content-length", length.clone());
    }
    headers.insert("accept-encoding", "identity".parse().unwrap());
    headers.insert(
        "x-minimax-lan-session",
        server["token"]
            .as_str()
            .ok_or("服务器连接令牌缺失")?
            .parse()
            .map_err(io_error)?,
    );
    let mut builder = rt
        .http
        .request(method.clone(), format!("{base}{target}"))
        .headers(headers);
    #[cfg(feature = "lite")]
    if path.starts_with("/api/lan/client/") {
        // 镜头检测与片场渲染在服务器执行，覆盖这些任务的服务端处理时限。
        builder = builder.timeout(Duration::from_secs(1200));
    }
    if method != axum::http::Method::GET && method != axum::http::Method::HEAD {
        if method == axum::http::Method::PUT && path.starts_with("/api/lan/materials/") {
            let bytes = axum::body::to_bytes(request.into_body(), usize::MAX)
                .await
                .map_err(io_error)?;
            let digest = format!("{:x}", Sha256::digest(&bytes));
            if path.rsplit('/').next() != Some(digest.as_str()) {
                return Err("上传内容SHA-256不一致".into());
            }
            fs::create_dir_all(rt.cache()).map_err(io_error)?;
            let file = rt.cache().join(&digest);
            fs::write(file, &bytes).map_err(io_error)?;
            builder = builder.body(bytes);
        } else {
            builder = builder.body(reqwest::Body::wrap_stream(
                request.into_body().into_data_stream(),
            ));
        }
    }
    let upstream = builder.send().await.map_err(io_error)?;
    #[cfg(feature = "lite")]
    if ["/clone-center/","/image-studio/","/ai-set/"].iter().any(|part|path.contains(*part))
        && upstream.headers().get("content-type").is_some_and(|value|value.to_str().unwrap_or("").contains("text/html")) {
        let status = upstream.status();
        let html = upstream.text().await.map_err(io_error)?;
        let injection = "<head><script>window.MinimaxLite={apiBase:location.origin};</script><script type=\"module\" src=\"/api/lan/client/media-client.js\"></script>";
        return Response::builder().status(status).header("Content-Type","text/html; charset=utf-8")
            .body(Body::from(html.replacen("<head>",injection,1))).map_err(io_error);
    }
    let status = upstream.status();
    let mut response = Response::builder().status(status);
    for (name, value) in upstream.headers() {
        if matches!(
            name.as_str(),
            "content-type"
                | "content-length"
                | "content-range"
                | "accept-ranges"
                | "content-disposition"
                | "cache-control"
                | "content-encoding"
        ) {
            response = response.header(name, value);
        }
    }
    if let Some(location) = upstream
        .headers()
        .get("location")
        .and_then(|value| value.to_str().ok())
    {
        let server_url = url::Url::parse(base).map_err(io_error)?;
        let destination = server_url.join(location).map_err(io_error)?;
        let redirect = if destination.origin() == server_url.origin() {
            format!(
                "{}{}{}",
                rt.base,
                destination.path(),
                destination
                    .query()
                    .map(|query| format!("?{query}"))
                    .unwrap_or_default()
            )
        } else {
            destination.to_string()
        };
        response = response.header("Location", redirect);
    }
    response
        .body(Body::from_stream(upstream.bytes_stream()))
        .map_err(io_error)
}

fn instance() -> Result<Arc<NativeClient>, String> {
    let mut client = CLIENT.lock().map_err(io_error)?;
    if let Some(client) = client.as_ref() {
        return Ok(client.clone());
    }
    let discovery_port = std::env::var("MINIMAX_LAN_DISCOVERY_PORT")
        .ok().and_then(|value| value.parse().ok()).unwrap_or(47863);
    let started = NativeClient::start(super::project_root()?, discovery_port)?;
    *client = Some(started.clone());
    Ok(started)
}

pub fn initialize() {
    let _ = instance();
}
pub fn shutdown() {
    if let Some(client) = CLIENT.lock().unwrap().as_ref() {
        client.stop();
    }
}

#[tauri::command]
pub async fn lan_client_endpoint() -> Result<Value, String> {
    Ok(instance()?.endpoint().await)
}

#[tauri::command]
pub async fn lan_client_state() -> Result<Value, String> {
    instance()?.state().await
}

#[cfg(test)]
mod tests {
    use super::*;

    fn root(name: &str) -> PathBuf {
        let path = std::env::temp_dir().join(format!("lan-native-{name}-{}", uuid::Uuid::new_v4()));
        fs::create_dir_all(path.join("outputs/runtime")).unwrap();
        let listener = std::net::TcpListener::bind(("127.0.0.1", 0)).unwrap();
        fs::write(
            path.join("outputs/runtime/service-endpoints.json"),
            json!({"web_port":listener.local_addr().unwrap().port()}).to_string(),
        )
        .unwrap();
        path
    }
    fn port() -> u16 {
        UdpSocket::bind(("127.0.0.1", 0))
            .unwrap()
            .local_addr()
            .unwrap()
            .port()
    }

    #[test]
    fn concurrent_settings_updates_preserve_other_fields() {
        let directory=root("parallel-settings");
        let client=NativeClient::start(directory,port()).unwrap();
        let workers=(0..16).map(|index|{
            let client=client.clone();
            std::thread::spawn(move ||{
                let mut change=json!({});change[format!("test-setting-{index}")]=json!(index);
                client.save(change).unwrap();
            })
        }).collect::<Vec<_>>();
        for worker in workers {worker.join().unwrap();}
        let saved=client.config().unwrap();
        for index in 0..16 {assert_eq!(saved[format!("test-setting-{index}")],json!(index));}
        client.stop();
    }

    #[test]
    fn creates_identity_and_local_controls_without_python() {
        let root = root("identity");
        let client = NativeClient::start(root.clone(), port()).unwrap();
        let runtime = tokio::runtime::Runtime::new().unwrap();
        runtime.block_on(async {
            let state = client.state().await.unwrap();
            assert_eq!(state["native_client"], true);
            assert_eq!(state["compute_enabled"], false);
            assert!(state["server"].is_null());
            assert_eq!(state["device_id"].as_str().unwrap().len(), 32);
            assert!(client.endpoint().await["web_url"]
                .as_str()
                .unwrap()
                .starts_with("http://127.0.0.1:"));
        });
        assert!(!root.join(".venv").exists());
        assert!(!root.join("vendor").exists());
        client.stop();
    }

    #[test]
    fn numerical_code_and_cache_are_local_only() {
        let root = root("settings");
        let client = NativeClient::start(root.clone(), port()).unwrap();
        let runtime = tokio::runtime::Runtime::new().unwrap();
        runtime.block_on(async {
            local_request(
                &client,
                "/api/lan/local/settings",
                "POST",
                Bytes::from(json!({"access_code":"0000001","device_name":"办公台"}).to_string()),
            )
            .await
            .unwrap();
            assert_eq!(client.config().unwrap()["access_code"], "0000001");
            assert!(local_request(
                &client,
                "/api/lan/local/settings",
                "POST",
                Bytes::from("{\"compute_enabled\":true}")
            )
            .await
            .is_err());
            fs::create_dir_all(client.cache()).unwrap();
            fs::write(client.cache().join("upload"), b"cache").unwrap();
            local_request(&client, "/api/lan/local/cache", "DELETE", Bytes::new())
                .await
                .unwrap();
            assert_eq!(client.cache_info().unwrap()["count"], 0);
        });
        client.stop();
    }

    #[test]
    #[ignore = "由隔离集成驱动传入独立根目录，不调用Python或生成模型"]
    fn isolated_client_fixture() {
        let spec: Value = serde_json::from_slice(
            &fs::read(std::env::var("MINIMAX_NATIVE_LAN_SPEC").unwrap()).unwrap(),
        )
        .unwrap();
        let root = PathBuf::from(spec["root"].as_str().unwrap());
        let client = NativeClient::start(
            root.clone(),
            spec["discovery_port"].as_u64().unwrap() as u16,
        )
        .unwrap();
        fs::write(
            root.join("native-ready.json"),
            json!({"base_url":client.base,"device_id":client.config().unwrap()["device_id"]})
                .to_string(),
        )
        .unwrap();
        let until = Instant::now() + Duration::from_secs(180);
        while !root.join("native-stop").exists() && Instant::now() < until {
            std::thread::sleep(Duration::from_millis(100));
        }
        client.stop();
        assert!(!root.join(".venv").exists());
        assert!(!root.join("vendor").exists());
    }
}
