//! Open public documentation in the user's default browser without a command shell.

fn web_url(value: &str) -> Result<String, String> {
    let url = url::Url::parse(value).map_err(|_| "网页地址无效".to_string())?;
    if !matches!(url.scheme(), "https" | "http")
        || url.host_str().is_none()
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return Err("只支持 HTTP 或 HTTPS 网页地址".to_string());
    }
    Ok(url.into())
}

fn launch(url: &str) -> Result<(), String> {
    #[cfg(windows)]
    {
        use windows_sys::Win32::UI::Shell::ShellExecuteW;
        let verb: Vec<u16> = "open".encode_utf16().chain(Some(0)).collect();
        let target: Vec<u16> = url.encode_utf16().chain(Some(0)).collect();
        let result = unsafe {
            ShellExecuteW(
                std::ptr::null_mut(), verb.as_ptr(), target.as_ptr(),
                std::ptr::null(), std::ptr::null(), 1,
            )
        } as isize;
        if result <= 32 {
            return Err(format!("无法启动默认浏览器（系统返回 {result}）"));
        }
        Ok(())
    }
    #[cfg(not(windows))]
    {
        let program = if cfg!(target_os = "macos") { "open" } else { "xdg-open" };
        std::process::Command::new(program).arg(url).spawn()
            .map(|_| ())
            .map_err(|error| format!("无法启动默认浏览器：{error}"))
    }
}

#[tauri::command]
pub async fn open_external_url(url: String) -> Result<(), String> {
    let target = web_url(&url)?;
    tauri::async_runtime::spawn_blocking(move || launch(&target))
        .await.map_err(|error| format!("打开浏览器异常结束：{error}"))?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preserves_version_and_query_parameters() {
        let value = "https://civitai.com/models/2856467?modelVersionId=3416478&foo=bar";
        assert_eq!(web_url(value).unwrap(), value);
    }

    #[test]
    fn rejects_non_web_targets_and_credentials() {
        for value in ["file:///C:/Windows/notepad.exe", "javascript:alert(1)",
            "cmd:/c/start", "https://user:secret@example.com/", "invalid"] {
            assert!(web_url(value).is_err(), "{value}");
        }
    }
}
