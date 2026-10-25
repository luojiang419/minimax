#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod session;
mod autostart;
mod updater;
mod update_helper;

use tauri::{Manager, menu::{Menu, MenuItem}, tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent}};
use std::collections::HashMap;
use serde_json::Value;

#[tauri::command]
fn operator_notify(app: tauri::AppHandle, title: String, body: String) -> Result<(), String> {
    if title.chars().count() > 80 || body.chars().count() > 240 { return Err("通知内容过长".into()); }
    if let Some(window) = app.get_webview_window("main") {
        window.show().map_err(|e| e.to_string())?;
        window.unminimize().map_err(|e| e.to_string())?;
        window.request_user_attention(Some(tauri::UserAttentionType::Informational)).map_err(|e| e.to_string())?;
        window.set_focus().map_err(|e| e.to_string())?;
    }
    Ok(())
}

#[tauri::command]
async fn operator_http(
    base_url: String,
    dev_access_key: String,
    path: String,
    method: String,
    body: Option<String>,
    headers: HashMap<String, String>,
    response_type: String,
) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        minimax_cloud_transport::request(&base_url, &dev_access_key, &method, &path,
            body.as_deref(), &headers, &response_type, include_bytes!("../certs/cloud-ca.der"))
    }).await.map_err(|e| e.to_string())?
}

fn main() {
    if let Some(code) = update_helper::run_from_args() { std::process::exit(code); }
    let autostart = std::env::args().any(|arg| arg == "--autostart");
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, args, _| {
            if args.iter().any(|arg| arg == "--autostart") { return; }
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .invoke_handler(tauri::generate_handler![operator_notify, operator_http,
            session::operator_save_session, session::operator_load_session, session::operator_clear_session,
            session::operator_get_close_behavior, session::operator_set_close_behavior,
            autostart::operator_set_autostart, updater::operator_get_maintenance_settings,
            updater::operator_set_auto_check, updater::operator_check_update,
            updater::operator_prepare_update, updater::operator_install_update])
        .setup(move |app| {
            let icon = app.default_window_icon().expect("operator icon missing").clone();
            if let Some(window) = app.get_webview_window("main") {
                window.set_icon(icon.clone())?;
                if !autostart { window.show()?; }
            }
            let show = MenuItem::with_id(app, "show", "打开客服端", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &quit])?;
            TrayIconBuilder::new()
                .icon(icon)
                .tooltip("MiniMax Studio 用户管理 · 运营客服端")
                .menu(&menu)
                .on_menu_event(|app, event| {
                    if event.id().as_ref() == "quit" { app.exit(0); }
                    if event.id().as_ref() == "show" {
                        if let Some(window) = app.get_webview_window("main") { let _ = window.show(); let _ = window.unminimize(); let _ = window.set_focus(); }
                    }
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                        if let Some(window) = tray.app_handle().get_webview_window("main") { let _ = window.show(); let _ = window.unminimize(); let _ = window.set_focus(); }
                    }
                })
                .build(app)?;
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                match session::close_behavior(window.app_handle()).as_str() {
                    "quit" => window.app_handle().exit(0),
                    "taskbar" => { let _ = window.minimize(); },
                    _ => { let _ = window.hide(); },
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("cloud operator startup failed");
}
