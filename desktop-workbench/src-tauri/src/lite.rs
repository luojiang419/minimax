//! Lite 仅注册局域网通信和本地作品命令。
use super::*;
pub fn run() {
    if updater_session::run_from_args() { return; }
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| show_main_window(app)))
        .manage(Mutex::new(load_settings()))
        .manage(Arc::new(Mutex::new(ManagedService::new())))
        .setup(|app| {
            lan_client::initialize();
            let root=project_root()?;
            if let Ok(content)=fs::read(root.join("config/lan-collaboration.json")) {
                if let Ok(config)=serde_json::from_slice::<Value>(&content) {
                    if let Some(path)=config["works_directory"].as_str().filter(|path|!path.is_empty()) {
                        let state=app.state::<SettingsState>();
                        let mut settings=state.lock().unwrap();
                        settings.download_directory=path.into();settings.download_mode=DOWNLOAD_QUICK.into();
                        save_settings(&settings)?;
                    }
                }
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            lan_client::lan_client_endpoint, lan_client::lan_client_state,
            get_panel_settings, pick_download_directory, pick_works_directory, set_download_directory, set_download_mode,
            set_close_behavior, set_f11_fullscreen_enabled, set_reduce_motion,
            open_generated_directory, open_data_directory, open_collaboration_path,
            open_work_video_path, list_local_works, persist_work_ratings,
            delete_local_image_work, delete_local_video_work, delete_unified_work,
            download_node_work, batch_archive::sync_batch_archive,
            remote_archive::remote_archive_delete, external_browser::open_external_url,
            state_store::persist_workbench_state, lan_device_identity, lite_save_file,
            state_store::restore_workbench_state, state_store::upsert_workbench_task,
            remote_archive::archive_node_work, open_lite_path,
            updater::get_update_settings, updater::save_update_settings,
            updater::check_workbench_update, updater::install_workbench_update
        ])
        .run(tauri::generate_context!())
        .expect("启动 MiniMax Lite 失败");
    lan_client::shutdown();
}
#[tauri::command]
fn open_lite_path(path: String) -> Result<(), String> {
    Command::new("explorer.exe").arg(path).spawn().map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command]
async fn lite_save_file(data: String, filename: String, settings: tauri::State<'_, SettingsState>) -> Result<Value,String> {
    let directory = settings.lock().map_err(|e|e.to_string())?.download_directory.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let folder = if directory.is_empty() { project_root()?.join("outputs/web") } else { PathBuf::from(directory) };
        fs::create_dir_all(&folder).map_err(|e|e.to_string())?;
        let name = Path::new(&filename).file_name().ok_or("缺少文件名称")?.to_string_lossy();
        let destination = available_download_path(&folder,&name);
        fs::write(&destination,base64::Engine::decode(&base64::engine::general_purpose::STANDARD,data).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
        Ok(serde_json::json!({"saved":true,"path":destination.to_string_lossy()}))
    }).await.map_err(|e|e.to_string())?
}
