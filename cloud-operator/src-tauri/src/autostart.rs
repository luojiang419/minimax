use std::{path::Path, ptr};
use windows_sys::Win32::{Foundation::{ERROR_FILE_NOT_FOUND, ERROR_SUCCESS}, System::Registry::*};

const RUN_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
const VALUE_NAME: &str = "MiniMaxStudioCloudOperator";

fn wide(value: &str) -> Vec<u16> { value.encode_utf16().chain(Some(0)).collect() }
fn command(exe: &Path) -> String { format!("\"{}\" --autostart", exe.display()) }

fn read_at(key: &str) -> Result<Option<String>, String> {
    let (key, name) = (wide(key), wide(VALUE_NAME));
    let mut size = 0;
    let result = unsafe { RegGetValueW(HKEY_CURRENT_USER, key.as_ptr(), name.as_ptr(), RRF_RT_REG_SZ,
                                     ptr::null_mut(), ptr::null_mut(), &mut size) };
    if result == ERROR_FILE_NOT_FOUND { return Ok(None); }
    if result != ERROR_SUCCESS || size > 32768 { return Err(format!("读取开机自启状态失败：{result}")); }
    let mut data = vec![0u16; size as usize / 2 + 1];
    let result = unsafe { RegGetValueW(HKEY_CURRENT_USER, key.as_ptr(), name.as_ptr(), RRF_RT_REG_SZ,
                                     ptr::null_mut(), data.as_mut_ptr().cast(), &mut size) };
    if result != ERROR_SUCCESS { return Err(format!("读取开机自启状态失败：{result}")); }
    let end = data.iter().position(|v| *v == 0).unwrap_or(data.len());
    Ok(Some(String::from_utf16_lossy(&data[..end])))
}

fn write_at(key: &str, exe: &Path, enabled: bool) -> Result<(), String> {
    let (key, name) = (wide(key), wide(VALUE_NAME));
    let mut handle = ptr::null_mut();
    let result = unsafe { RegCreateKeyExW(HKEY_CURRENT_USER, key.as_ptr(), 0, ptr::null(),
        REG_OPTION_NON_VOLATILE, KEY_SET_VALUE, ptr::null(), &mut handle, ptr::null_mut()) };
    if result != ERROR_SUCCESS { return Err(format!("无法设置当前用户开机自启：{result}")); }
    let result = unsafe {
        let result = if enabled {
            let data = wide(&command(exe));
            RegSetValueExW(handle, name.as_ptr(), 0, REG_SZ, data.as_ptr().cast(), (data.len() * 2) as u32)
        } else { RegDeleteValueW(handle, name.as_ptr()) };
        RegCloseKey(handle);
        result
    };
    if result != ERROR_SUCCESS && !(result == ERROR_FILE_NOT_FOUND && !enabled) {
        return Err(format!("保存开机自启失败：{result}"));
    }
    Ok(())
}

pub fn enabled() -> Result<bool, String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    Ok(read_at(RUN_KEY)?.as_deref() == Some(command(&exe).as_str()))
}

#[tauri::command]
pub fn operator_set_autostart(enabled: bool) -> Result<bool, String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    write_at(RUN_KEY, &exe, enabled)?;
    self::enabled()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn current_user_registry_round_trip_keeps_quoted_path_and_only_removes_own_value() {
        let key = format!(r"Software\MiniMaxStudioCloudOperator\Tests\{}", std::process::id());
        let exe = Path::new(r"C:\Operator App 测试\minimax-cloud-operator.exe");
        write_at(&key, exe, true).unwrap();
        assert_eq!(read_at(&key).unwrap(), Some(command(exe)));
        write_at(&key, exe, false).unwrap();
        assert_eq!(read_at(&key).unwrap(), None);
        write_at(&key, exe, false).unwrap();
        unsafe { RegDeleteTreeW(HKEY_CURRENT_USER, wide(&key).as_ptr()); }
    }
}
