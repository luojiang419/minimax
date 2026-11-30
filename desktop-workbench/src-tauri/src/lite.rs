//! Lite 仅注册局域网通信和本地作品命令。
use super::*;
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| show_main_window(app)))
        .manage(Mutex::new(load_settings()))
        .setup(|_| { lan_client::initialize(); Ok(()) })
        .invoke_handler(tauri::generate_handler![
            lan_client::lan_client_endpoint, lan_client::lan_client_state,
            get_panel_settings, pick_download_directory,
            state_store::restore_workbench_state, state_store::upsert_workbench_task,
            remote_archive::archive_node_work, open_lite_path
        ])
        .run(tauri::generate_context!())
        .expect("启动 MiniMax Studio Lite 失败");
    lan_client::shutdown();
}
#[tauri::command]
fn open_lite_path(path: String) -> Result<(), String> {
    Command::new("explorer.exe").arg(path).spawn().map_err(|e| e.to_string())?;
    Ok(())
}
