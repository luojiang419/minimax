use std::{collections::HashMap, fs};

fn main() -> Result<(), String> {
    let ca = fs::read("desktop-workbench/src-tauri/certs/cloud-ca.der").map_err(|error| error.to_string())?;
    let result = minimax_cloud_transport::request(
        minimax_cloud_transport::PUBLIC_BASE_URL, "", "GET", "/health", None,
        &HashMap::new(), "json", &ca,
    )?;
    if result["status"] != 200 || result["body"]["status"] != "ok" {
        return Err("新服务器健康检查失败".into());
    }
    println!("固定新地址与内置 CA 实测通过");
    Ok(())
}
