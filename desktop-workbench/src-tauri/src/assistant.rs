use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use regex::Regex;
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::time::Duration;

#[derive(Serialize, Deserialize)]
#[serde(default)]
pub(crate) struct AssistantSettings {
    enabled: bool,
}

impl Default for AssistantSettings {
    fn default() -> Self { Self { enabled: true } }
}

fn load_assistant_settings_at(path: &std::path::Path) -> Result<AssistantSettings, String> {
    match fs::read_to_string(path) {
        Ok(text) => serde_json::from_str(&text).map_err(|error| format!("读取 AI 助手开关失败：{error}")),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(AssistantSettings::default()),
        Err(error) => Err(format!("读取 AI 助手开关失败：{error}")),
    }
}

#[tauri::command]
pub(crate) fn get_assistant_settings() -> Result<AssistantSettings, String> {
    load_assistant_settings_at(&super::project_root()?.join("config/assistant-settings.json"))
}

#[tauri::command]
pub(crate) fn set_assistant_enabled(enabled: bool) -> Result<AssistantSettings, String> {
    let settings = AssistantSettings { enabled };
    let path = super::project_root()?.join("config/assistant-settings.json");
    write_assistant_config(&path, &json!({"enabled":enabled}))?;
    Ok(settings)
}

fn bypass_optimization(prompt: &str) -> Result<Option<OptimizeResult>, String> {
    if get_assistant_settings()?.enabled { return Ok(None); }
    if prompt.trim().is_empty() { return Err("AI 助手已关闭，请填写生成提示词".into()); }
    Ok(Some(OptimizeResult { prompt: prompt.to_string(), plan: json!({}) }))
}


fn crypt_key(bytes: &mut [u8], encrypt: bool) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Security::Cryptography::{CryptProtectData, CryptUnprotectData, CRYPT_INTEGER_BLOB, CRYPTPROTECT_UI_FORBIDDEN};
    let input = CRYPT_INTEGER_BLOB {cbData:bytes.len().try_into().map_err(|_| "API Key 过长")?, pbData:bytes.as_mut_ptr()};
    let mut output = CRYPT_INTEGER_BLOB {cbData:0, pbData:std::ptr::null_mut()};
    // DPAPI 输出由系统分配；复制后使用 LocalFree 释放，密文绑定当前 Windows 用户。
    unsafe {
        let ok = if encrypt { CryptProtectData(&input,std::ptr::null(),std::ptr::null(),std::ptr::null(),std::ptr::null(),CRYPTPROTECT_UI_FORBIDDEN,&mut output) }
        else { CryptUnprotectData(&input,std::ptr::null_mut(),std::ptr::null(),std::ptr::null(),std::ptr::null(),CRYPTPROTECT_UI_FORBIDDEN,&mut output) };
        if ok == 0 { return Err("无法使用当前 Windows 账户读取或保存 API Key，请重新填写".into()); }
        let result = std::slice::from_raw_parts(output.pbData,output.cbData as usize).to_vec();
        windows_sys::Win32::Foundation::LocalFree(output.pbData.cast());
        Ok(result)
    }
}

#[tauri::command]
pub(crate) fn protect_assistant_key(key: String) -> Result<String,String> {
    if key.is_empty() { return Ok(String::new()); }
    Ok(crypt_key(&mut key.into_bytes(),true)?.iter().map(|b|format!("{b:02x}")).collect())
}
#[tauri::command]
pub(crate) fn unprotect_assistant_key(encrypted: String) -> Result<String,String> {
    if encrypted.is_empty() { return Ok(String::new()); }
    if encrypted.len() % 2 != 0 || !encrypted.is_ascii() { return Err("API Key 密文无效".into()); }
    let mut bytes: Vec<u8> = (0..encrypted.len()).step_by(2).map(|i|u8::from_str_radix(&encrypted[i..i+2],16).map_err(|_| "API Key 密文无效".to_string())).collect::<Result<_,_>>()?;
    String::from_utf8(crypt_key(&mut bytes,false)?).map_err(|_| "API Key 密文无效".into())
}

#[tauri::command]
pub(crate) fn save_assistant_providers(providers: Value) -> Result<usize, String> {
    let list = providers.as_array().ok_or("AI 助手配置必须是数组")?;
    if list.len() > 20 { return Err("AI 助手配置不能超过 20 个".into()); }
    let mut sanitized = Vec::with_capacity(list.len());
    for item in list {
        let object = item.as_object().ok_or("AI 助手配置项无效")?;
        if object.contains_key("apiKey") { return Err("AI 助手配置不能保存明文 API Key".into()); }
        let text = |key: &str, max: usize| -> Result<String, String> {
            let value = object.get(key).and_then(Value::as_str).unwrap_or("").trim();
            if value.len() > max { return Err(format!("AI 助手配置字段 {key} 过长")); }
            Ok(value.to_string())
        };
        let id = text("id", 100)?;
        let name = text("name", 100)?;
        let base_url = text("baseUrl", 2048)?;
        let api_type = text("apiType", 100)?;
        let default_model = text("defaultModel", 300)?;
        let encrypted_key = text("encryptedKey", 8192)?;
        if id.is_empty() || base_url.is_empty() || default_model.is_empty() { return Err("AI 助手配置缺少 ID、服务地址或默认模型".into()); }
        if !encrypted_key.is_empty() && (encrypted_key.len() % 2 != 0 || !encrypted_key.bytes().all(|byte| byte.is_ascii_hexdigit())) {
            return Err("AI 助手 API Key 密文无效".into());
        }
        let models = object.get("models").and_then(Value::as_array).into_iter().flatten()
            .filter_map(Value::as_str).filter(|model| !model.trim().is_empty() && model.len() <= 300)
            .map(str::to_string).take(100).collect::<Vec<_>>();
        sanitized.push(json!({
            "id":id,"name":name,"baseUrl":base_url,"apiType":api_type,
            "enabled":object.get("enabled").and_then(Value::as_bool).unwrap_or(true),
            "models":models,"defaultModel":default_model,"encryptedKey":encrypted_key
        }));
    }
    let root = super::project_root()?;
    let path = root.join("config").join("assistant-providers.json");
    write_assistant_config(&path, &json!(sanitized))?;
    Ok(sanitized.len())
}

#[tauri::command]
pub(crate) fn companion_integration() -> Result<Value, String> {
    let root = super::project_root()?;
    let local = std::env::var_os("LOCALAPPDATA").map(std::path::PathBuf::from).unwrap_or_default();
    let video_studio = local.join("H3 Video Studio/h3-video-studio.exe").is_file()
        || companion_installed(&["h3 video studio"], &["h3-video-studio.exe"]);
    let audio_names = ["VoxCPM Studio.exe", "JVOX Studio配音系统.exe"];
    let audio = audio_names.iter().any(|name| root.with_file_name("VoxCPM-2.0.2").join(name).is_file())
        || companion_installed(&["voxcpm", "jvox"], &audio_names);
    let path = root.join("config/video-studio-assistant-providers.json");
    let providers = match fs::read_to_string(path) {
        Ok(data) => serde_json::from_str::<Value>(&data).map_err(|error| error.to_string())?,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => json!([]),
        Err(error) => return Err(error.to_string()),
    };
    Ok(json!({"videoStudio": video_studio, "audio": audio, "providers": providers}))
}

fn companion_installed(products: &[&str], executables: &[&str]) -> bool {
    use winreg::{enums::*, RegKey};
    let uninstall = r"Software\Microsoft\Windows\CurrentVersion\Uninstall";
    for hive in [HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE] {
        for view in [KEY_WOW64_32KEY, KEY_WOW64_64KEY] {
            let Ok(catalog) = RegKey::predef(hive).open_subkey_with_flags(uninstall, KEY_READ | view) else {
                continue;
            };
            for key in catalog.enum_keys().flatten() {
                let Ok(entry) = catalog.open_subkey(key) else { continue };
                let Ok(name) = entry.get_value::<String, _>("DisplayName") else { continue };
                if !products.iter().any(|product| name.to_lowercase().contains(product)) {
                    continue;
                }
                let Ok(root) = entry.get_value::<String, _>("InstallLocation") else { continue };
                let directory = std::path::Path::new(root.trim().trim_matches('"'));
                if executables.iter().any(|exe| directory.join(exe).is_file()) {
                    return true;
                }
            }
        }
    }
    false
}

fn write_assistant_config(path: &std::path::Path, value: &Value) -> Result<(), String> {
    fs::create_dir_all(path.parent().unwrap()).map_err(|error| format!("创建 AI 助手配置目录失败：{error}"))?;
    let temporary = path.with_extension(format!("{}.tmp",std::process::id()));
    let text = serde_json::to_string_pretty(value).map_err(|error| format!("序列化 AI 助手配置失败：{error}"))?;
    let result = (|| -> std::io::Result<()> {
        let mut file = OpenOptions::new().write(true).create(true).truncate(true).open(&temporary)?;
        file.write_all(text.as_bytes())?; file.sync_all()?; drop(file);
        for attempt in 0..5 {
            match fs::rename(&temporary,&path) {
                Ok(()) => return Ok(()),
                Err(error) if attempt < 4 && error.kind() == std::io::ErrorKind::PermissionDenied => std::thread::sleep(Duration::from_millis(10)),
                Err(error) => return Err(error),
            }
        }
        unreachable!()
    })();
    if result.is_err() { let _ = fs::remove_file(&temporary); }
    result.map_err(|error| format!("保存 AI 助手共享配置失败：{error}"))?;
    Ok(())
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct AssistantImage {
    tag: String,
    name: String,
    data_url: String,
    #[serde(default)]
    time_seconds: Option<f64>,
}

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AssistantAsset {
    id: String,
    tag: String,
    kind: String,
    name: String,
    #[serde(default)]
    role: Option<String>,
    #[serde(default)]
    duration: Option<f64>,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct OptimizeRequest {
    #[serde(default)]
    workflow_id: String,
    #[serde(default)]
    workflow_skill_id: String,
    #[serde(default)]
    workflow_skill_sha256: String,
    base_url: String,
    api_key: String,
    model: String,
    api_type: String,
    prompt: String,
    mode: String,
    duration: f64,
    assets: String,
    #[serde(default)]
    images: Vec<AssistantImage>,
    #[serde(default)]
    video_frames: Vec<AssistantImage>,
    #[serde(default)]
    manifest: Vec<AssistantAsset>,
}

#[derive(Serialize)]
pub struct OptimizeResult {
    prompt: String,
    plan: Value,
}

fn extract_text(value: &Value, responses: bool) -> Result<String, String> {
    let text = if responses {
        value.get("output").and_then(Value::as_array).into_iter().flatten()
            .filter_map(|item| item.get("content").and_then(Value::as_array)).flatten()
            .filter(|item| item.get("type").and_then(Value::as_str) == Some("output_text"))
            .filter_map(|item| item.get("text").and_then(Value::as_str)).collect::<Vec<_>>().join("\n")
    } else {
        value.pointer("/choices/0/message/content").and_then(Value::as_str).unwrap_or("").to_string()
    };
    if text.trim().is_empty() { return Err("接口没有返回可用文本，原提示词已保留".into()); }
    Ok(text.trim().to_string())
}

fn picture_mentioned(text: &str, number: usize) -> bool {
    let needle = format!("Picture {number}");
    text.match_indices(&needle).any(|(index, value)| text[index+value.len()..].chars().next().map(|c|!c.is_ascii_digit()).unwrap_or(true))
}

const H3_PROMPT_MAX_CHARS: usize = 7000;

fn character_count(text: &str) -> usize { text.chars().count() }

fn duration_directing_plan(duration: f64, image_count: usize) -> String {
    let shots = "未指定镜头时可按内容合理规划；只锁定用户明确要求的部分，其余可自由创作";
    let image_rule = if image_count == 1 { "仅一张图片时保持同一主体、空间和时间的连续动作，不得无依据改变机位、地点或时段。" }
        else if image_count>1 { "多张图片按顺序建立连续关系，但不能机械按图片数量切镜。" }
        else { "本次未提供图片，不得假设存在参考图；依据用户文字创作。" };
    format!("目标时长为 {duration} 秒：{shots}。{image_rule} 所有 H3 时间点、首尾帧对齐和切镜必须落在该总时长内。")
}

fn has_explicit_static_request(text: &str) -> bool {
    let mut text = intent_visual_text(text);
    for term in intent_policy()["static_negated"].as_array().unwrap() {
        text = text.replace(term.as_str().unwrap(), "");
    }
    intent_contains(&text,"static") && !intent_positive_clauses(&text).iter().any(|part|intent_contains(part,"motion_output"))
}

fn intent_policy() -> &'static Value {
    static POLICY: std::sync::OnceLock<Value> = std::sync::OnceLock::new();
    POLICY.get_or_init(|| serde_json::from_str(include_str!("../../../app/prompt_rules/user-intent.json")).expect("用户指令策略必须有效"))
}

fn intent_visual_text(text: &str) -> String {
    let text = Regex::new(r"(?s)((?:口播文案|口播|台词|对白|文案)\s*[:：]\s*)【.*?】").unwrap().replace_all(text, "$1").into_owned();
    let mut result = String::new();
    let mut remaining = text.as_str();
    while let Some(start) = remaining.find("<d>") {
        result.push_str(&remaining[..start]);
        let Some(end) = remaining[start..].find("</d>") else { return result.to_lowercase(); };
        remaining = &remaining[start+end+4..];
    }
    result.push_str(remaining);
    result.to_lowercase()
}

fn intent_contains(text: &str, key: &str) -> bool {
    intent_policy()[key].as_array().unwrap().iter().any(|term|text.contains(term.as_str().unwrap()))
}

fn intent_positive_clauses(text: &str) -> Vec<String> {
    let text=intent_visual_text(text);
    let negative=Regex::new(r"\b(?:no|not|never|without)\b|不要|禁止|不得|不切").unwrap();
    let item=Regex::new(&format!("^(?:{})$",intent_policy()["negative_camera_list_item"].as_str().unwrap())).unwrap();
    let separator=Regex::new(r"[.,;!?，。；！？\n]").unwrap();
    let mut result=Vec::new(); let mut cursor=0; let mut negative_list=false;
    for end in separator.find_iter(&text).map(|m|(m.start(),m.end(),m.as_str())).chain(std::iter::once((text.len(),text.len(),""))) {
        let part=&text[cursor..end.0];
        if negative.is_match(part) { negative_list=true; }
        else if !(negative_list && item.is_match(part.trim())) {result.push(part.to_string());negative_list=false;}
        if ![",","，"].contains(&end.2) {negative_list=false;}
        cursor=end.1;
    }
    result
}

fn intent_single_shot(text: &str, source_edit: bool) -> bool {
    let mut raw = intent_visual_text(text);
    for term in intent_policy()["single_negated"].as_array().unwrap() {raw=raw.replace(term.as_str().unwrap(),"");}
    intent_contains(&raw,"single") || (!source_edit && has_explicit_static_request(text)
        && !intent_positive_clauses(text).iter().any(|part|intent_contains(part,"cuts")))
}

#[cfg(test)]
fn compact_reference_request(request: &OptimizeRequest) -> bool {
    if request.mode != "references" || request.duration != 15.0 || request.manifest.len() != 1 {
        return false;
    }
    let asset = &request.manifest[0];
    if asset.kind != "Picture" || matches!(asset.role.as_deref(), Some("first_frame" | "last_frame"))
        || !has_explicit_static_request(&request.prompt) || !intent_single_shot(&request.prompt, false) {
        return false;
    }
    true
}

#[cfg(test)]
fn compact_walking_request(request: &OptimizeRequest) -> bool {
    if !compact_reference_request(request) { return false; }
    let clauses = intent_positive_clauses(&request.prompt);
    if clauses.iter().any(|part| intent_contains(part, "compact_walk_secondary_actions")) { return false; }
    clauses.iter().any(|part| {
        if !intent_contains(part, "compact_walk_actions") { return false; }
        let mut route = part.clone();
        for pair in intent_policy()["compact_walk_normalizations"].as_array().unwrap() {
            route = route.replace(pair[0].as_str().unwrap(), pair[1].as_str().unwrap());
        }
        intent_policy()["compact_walk_starts"].as_array().unwrap().iter().any(|start| {
            intent_policy()["compact_walk_ends"].as_array().unwrap().iter().any(|end| {
                matches!((route.find(start.as_str().unwrap()), route.find(end.as_str().unwrap())), (Some(a), Some(b)) if a < b)
            })
        })
    })
}

#[cfg(test)]
fn compact_stationary_request(request: &OptimizeRequest) -> bool {
    if !compact_reference_request(request) { return false; }
    let clauses = intent_positive_clauses(&request.prompt);
    !clauses.iter().any(|part| intent_contains(part, "compact_stationary_motion"))
        && clauses.iter().any(|part| intent_contains(part, "compact_stationary_terms"))
}

fn presenter_camera_request(request: &OptimizeRequest) -> bool {
    if request.mode!="references" || request.manifest.len()!=1 {return false;}
    let asset=&request.manifest[0];
    if asset.kind!="Picture" || asset.tag!="<Picture 1>" || matches!(asset.role.as_deref(),Some("first_frame"|"last_frame"))
        || !has_explicit_static_request(&request.prompt) || !intent_single_shot(&request.prompt,false) {return false;}
    let brief = intent_visual_text(&request.prompt);
    let clauses=intent_positive_clauses(&brief);
    !clauses.iter().any(|part|intent_contains(part,"compact_stationary_motion")) && clauses.iter().any(|part|intent_contains(part,"compact_stationary_terms"))
        && intent_contains(&brief,"presenter_on_camera_terms") && intent_contains(&brief,"presenter_full_body_terms")
        && intent_contains(&brief,"presenter_single_subject_terms") && intent_contains(&brief,"presenter_explicit_limit_terms") && intent_contains(&brief,"presenter_micro_action_terms")
        && !intent_contains(&brief,"presenter_silent_terms")
        && !intent_positive_clauses(&brief).iter().any(|part|intent_contains(part,"presenter_excluded_terms"))
}

fn outside_dialogue(text: &str, transform: impl Fn(&str) -> String) -> String {
    let mut result=String::new(); let mut cursor=0;
    for item in Regex::new(r"(?s)<d>.*?</d>").unwrap().find_iter(text) {
        result.push_str(&transform(&text[cursor..item.start()]));
        result.push_str(item.as_str()); cursor=item.end();
    }
    result.push_str(&transform(&text[cursor..])); result
}

fn compile_presenter_camera(text: &str, request: &OptimizeRequest) -> String {
    if !presenter_camera_request(request) { return text.into(); }
    let contract=&intent_policy()["presenter_contract"];
    let fields=contract["fields"].as_array().unwrap();
    let headers=Regex::new(r"(?m)^(subject_definitions|summary|retention_analysis|detailed_description|overall_soundscape|non_diegetic_music):").unwrap();
    let matches=headers.captures_iter(text).collect::<Vec<_>>();
    if matches.len()!=fields.len() || matches.iter().zip(fields).any(|(m,name)| &m[1]!=name.as_str().unwrap())
        || text.matches("<d>").count()!=text.matches("</d>").count() { return text.into(); }
    let mut sections=matches.iter().enumerate().map(|(i,m)| {
        text[m.get(0).unwrap().end()..matches.get(i+1).map(|n|n.get(0).unwrap().start()).unwrap_or(text.len())].to_string()
    }).collect::<Vec<_>>();
    if Regex::new(r"\[Shot (\d+)\]").unwrap().captures_iter(&sections[3]).any(|m|&m[1]!="1") { return text.into(); }
    let brief=intent_visual_text(&request.prompt);
    let mut pairs=contract["normalizations"].as_array().unwrap().clone();
    if !intent_contains(&brief,"presenter_hand_terms") { pairs.extend(contract["hand_normalizations"].as_array().unwrap().clone()); }
    if !intent_contains(&brief,"presenter_explicit_style_terms") { pairs.extend(contract["style_normalizations"].as_array().unwrap().clone()); }
    for value in &mut sections {
        *value=outside_dialogue(value,|part| {
            let mut result=part.to_string();
            for pair in &pairs { result=result.replace(pair[0].as_str().unwrap(),pair[1].as_str().unwrap()); }
            result
        }).trim().to_string();
    }
    let prefix=contract["prefix"].as_str().unwrap().replace("{duration}",&request.duration.to_string());
    let footer=contract["footer"].as_str().unwrap();
    let mut visual=sections[3].replace("[Shot 1]","").trim().to_string();
    if visual.starts_with(&prefix) { visual=visual[prefix.len()..].to_string(); }
    if visual.ends_with(footer) { visual.truncate(visual.len()-footer.len()); }
    sections[3]=format!("[Shot 1] {prefix}{}{footer}",visual.trim());
    if !sections[2].contains("<Subject 1>") {
        sections[2]=format!("<Subject 1> (appears in [Shot 1]): fully_preserved - the referenced speaker identity and wardrobe.\n{}",sections[2]);
    }
    fields.iter().zip(sections).map(|(name,value)|format!("{}:\n{value}",name.as_str().unwrap())).collect::<Vec<_>>().join("\n\n")+"\n"
}

fn presenter_camera_issues(text: &str, request: &OptimizeRequest) -> Vec<String> {
    let visual=text.split("detailed_description:").nth(1).unwrap_or("").split("overall_soundscape:").next().unwrap_or("");
    let prose=intent_positive_clauses(text).join(" "); let mut issues=Vec::new();
    if !prose.contains("the camera holds a static shot") || !visual.contains("(S1)") { issues.push("固定画内口播必须明确Static Shot与(S1)说话人".into()); }
    if Regex::new(r"voice[ -]?over|off-screen narration").unwrap().is_match(&prose) { issues.push("用户要求画内嘴型口播，不能改成画外音".into()); }
    if Regex::new(r"\(S[2-9]\d*\)").unwrap().is_match(visual) { issues.push("单人画内口播不能增加其他说话人".into()); }
    if Regex::new(r"[A-Za-z]+(?:-[A-Za-z]+)*").unwrap().find_iter(&intent_visual_text(visual)).count() as u64 > intent_policy()["presenter_contract"]["word_limit"].as_u64().unwrap() {
        issues.push("固定画内口播正文过长，保留原话并精简重复画面约束".into());
    }
    let spoken=Regex::new(r"(?s)<d>\[[^]]+\]\s*(.*?)</d>").unwrap().captures_iter(text).map(|m|m[1].trim().to_string()).collect::<Vec<_>>();
    if spoken.is_empty() || text.matches("<d>").count()!=text.matches("</d>").count() { issues.push("画内口播必须使用闭合的<d>语言标签段".into()); }
    else if let Some(expected)=Regex::new(r"(?s)(?:口播文案|口播|台词|对白|文案)\s*[:：]\s*【(.*?)】").unwrap().captures(&request.prompt) {
        if spoken.join("")!=expected[1].trim() { issues.push("用户原始口播与标点必须逐字保留".into()); }
    }
    issues
}

fn camera_motion_issues(text:&str,request:&OptimizeRequest)->Vec<String> {
    if has_explicit_static_request(&request.prompt) || is_source_edit(request) {return Vec::new();}
    let clauses=intent_positive_clauses(&request.prompt);let prose=intent_positive_clauses(text).join(" ");
    intent_policy()["camera_motion_contracts"].as_array().unwrap().iter().filter_map(|rule| {
        let pattern=Regex::new(rule["request_pattern"].as_str().unwrap()).unwrap();
        if clauses.iter().any(|part|pattern.is_match(part)) &&
            (!Regex::new(rule["required_pattern"].as_str().unwrap()).unwrap().is_match(&prose)
             || (Regex::new(rule["conflict_pattern"].as_str().unwrap()).unwrap().is_match(&prose)
                 && !clauses.iter().any(|part|Regex::new(rule["allow_conflict_request_pattern"].as_str().unwrap()).unwrap().is_match(part)))) {
            Some(rule["message"].as_str().unwrap().into())
        } else {None}
    }).collect()
}

#[cfg(test)]
fn compact_camera_issues(text: &str) -> Vec<String> {
    let visual = intent_visual_text(text.split("detailed_description:").nth(1).unwrap_or("").split("overall_soundscape:").next().unwrap_or(""));
    let summary = intent_visual_text(text.split("summary:").nth(1).unwrap_or("").split("retention_analysis:").next().unwrap_or(""));
    let prose = format!("{visual} {summary}");
    let word_char = |c: char| c.is_alphanumeric() || c == '_';
    let forbidden = intent_policy()["compact_walk_disallowed_camera_words"].as_array().unwrap().iter().any(|term| {
        let term = term.as_str().unwrap();
        prose.match_indices(term).any(|(start, _)| {
            !prose[..start].chars().next_back().is_some_and(word_char)
                && !prose[start+term.len()..].chars().next().is_some_and(word_char)
        })
    });
    let mut issues = Vec::new();
    if forbidden { issues.push("相机约束须正向表达静态机位，不重复否定运镜词列表".into()); }
    let mut chars = visual.chars().peekable();
    let (mut words, mut inside) = (0, false);
    while let Some(c) = chars.next() {
        if c.is_ascii_alphabetic() {
            if !inside { words += 1; }
            inside = true;
        } else if !(c == '-' && inside && chars.peek().is_some_and(|next| next.is_ascii_alphabetic())) {
            inside = false;
        }
    }
    if words > intent_policy()["compact_walk_visual_word_limit"].as_u64().unwrap() {
        issues.push("简单固定镜头画面正文不得超过180英文词，保留用户动作与全部对白".into());
    }
    if !visual.contains("<subject 1>") { issues.push("主画面演员首次出现必须引用<Subject 1>".into()); }
    issues
}

fn user_intent_rules(request: &OptimizeRequest) -> String {
    let direction = if presenter_camera_request(request) {"presenter_direction"} else {"static_direction"};
    format!("{}\n{}\n{}\n{}",intent_policy()["rules"].as_str().unwrap(),
        if has_explicit_static_request(&request.prompt) {"本次最终正文必须明确全程固定机位、固定构图，不得增加相机运动。"} else {""},
        if has_explicit_static_request(&request.prompt) {intent_policy()[direction].as_str().unwrap()} else {""},
        if intent_single_shot(&request.prompt,is_source_edit(request)) {"本次只允许连续[Shot 1]，不得新增切镜、产品特写、反打或转场。"} else {""})
}

fn user_intent_issues(text: &str, request: &OptimizeRequest) -> Vec<String> {
    let mut issues=Vec::new();
    let clauses=intent_positive_clauses(text);
    if has_explicit_static_request(&request.prompt) {
        if !has_explicit_static_request(text) {issues.push("未落实用户固定拍摄要求".into());}
        if clauses.iter().any(|part|intent_contains(part,"motion_output")) {issues.push("固定拍摄要求被新增运镜覆盖".into());}
    }
    if intent_single_shot(&request.prompt,is_source_edit(request)) &&
        (text.split("[Shot ").skip(1).any(|part|!part.starts_with("1]")) || clauses.iter().any(|part|intent_contains(part,"cuts_output"))) {
        issues.push("连续单镜头要求被新增切镜或转场覆盖".into());
    }
    issues
}

fn required_sections(mode: &str) -> &'static [&'static str] {
    if mode == "references" {
        &["subject_definitions:", "summary:", "retention_analysis:", "detailed_description:", "overall_soundscape:", "non_diegetic_music:"]
    } else {
        &["integrated_multimodal_description:", "overall_soundscape:", "non_diegetic_music:"]
    }
}

fn media_tags(text: &str) -> Vec<String> {
    text.split('<').skip(1).filter_map(|part| {
        let inside = part.split_once('>')?.0;
        let (kind, number) = inside.split_once(' ')?;
        if !["Picture", "Video", "Audio"].contains(&kind) || number.parse::<usize>().ok()? == 0 { return None; }
        Some(format!("<{inside}>"))
    }).collect()
}

fn subject_tags(text: &str) -> Vec<String> {
    let mut tags = Vec::new();
    for part in text.split("<Subject ").skip(1) {
        if let Some(number) = part.split_once('>').and_then(|(number,_)| number.parse::<usize>().ok()) {
            let tag = format!("<Subject {number}>");
            if !tags.contains(&tag) { tags.push(tag); }
        }
    }
    tags
}

fn has_reference_assets(request: &OptimizeRequest) -> bool {
    !request.manifest.is_empty() || !request.images.is_empty() || !request.video_frames.is_empty()
}

fn is_source_edit(request: &OptimizeRequest) -> bool {
    request.mode == "references" && request.manifest.iter().any(|asset| asset.kind == "Video" && asset.role.as_deref() == Some("edit_source"))
}

const TEXT_ONLY_RULE: &str = "本次没有上传任何图片、视频或音频素材。禁止输出 Picture、Video、Audio、Subject 标签或任何首尾帧对齐前言；直接从 integrated_multimodal_description: 开始，按三段 H3 格式描述用户要求的场景。指南中的带素材示例不代表本次存在素材。";

fn normalize_text_only_prompt(text: &str, request: &OptimizeRequest) -> String {
    // 仅清理助手输出；兼容未传 manifest、但实际含 images 的旧请求。
    if has_reference_assets(request) || request.mode == "references" { return compile_presenter_camera(text.trim(),request); }
    let body = text.find("integrated_multimodal_description:").map(|start| &text[start..]).unwrap_or(text);
    let mut normalized = body.to_string();
    for tag in media_tags(body).into_iter().chain(subject_tags(body)) {
        normalized = normalized.replace(&tag, "the described scene");
    }
    normalized.trim().to_string()
}

fn prompt_issues(text: &str, request: &OptimizeRequest) -> Vec<String> {
    let mut issues = Vec::new();
    if character_count(text) > H3_PROMPT_MAX_CHARS { issues.push(format!("长度为 {}，超过 {} 字符",character_count(text),H3_PROMPT_MAX_CHARS)); }
    let sections = required_sections(&request.mode);
    let header_positions = sections.iter().map(|field| text.lines().enumerate().filter_map(|(index,line)| line.starts_with(field).then_some(index)).collect::<Vec<_>>()).collect::<Vec<_>>();
    let missing_sections = sections.iter().zip(&header_positions).filter_map(|(field,positions)| positions.is_empty().then_some(*field)).collect::<Vec<_>>();
    if !missing_sections.is_empty() { issues.push(format!("缺少 H3 字段：{}",missing_sections.join("、"))); }
    if header_positions.iter().any(|positions| positions.len() > 1) || header_positions.iter().all(|positions| positions.len() == 1) && header_positions.windows(2).any(|pair| pair[0][0] >= pair[1][0]) {
        issues.push("H3 字段重复或顺序错误".into());
    }
    let missing_images = if request.manifest.is_empty() {
        (1..=request.images.len()).filter(|number| !picture_mentioned(text,*number)).map(|number|format!("<Picture {number}>")).collect::<Vec<_>>()
    } else { request.manifest.iter().filter(|asset| !text.contains(&asset.tag)).map(|asset|asset.tag.clone()).collect::<Vec<_>>() };
    if !missing_images.is_empty() { issues.push(format!("缺少{}引用：{}",if request.manifest.is_empty() {"图片"} else {"素材"},missing_images.join("、"))); }
    let no_assets = !has_reference_assets(request);
    for tag in media_tags(text) {
        if no_assets || !request.manifest.is_empty() && !request.manifest.iter().any(|asset|asset.tag == tag) {
            issues.push(format!("引用 {tag} 没有对应素材"));
        }
    }
    if no_assets {
        for tag in subject_tags(text) { issues.push(format!("纯文本提示词不得引用 {tag}")); }
        if text.trim_start().starts_with("For the target video,") || text.trim_start().starts_with("How the reference pictures align with the target video") {
            issues.push("纯文本提示词不得包含首尾帧对齐前言".into());
        }
    }
    if !request.manifest.is_empty() {
        if request.mode != "references" {
            let first = request.manifest.iter().any(|asset|asset.role.as_deref() == Some("first_frame"));
            let last = request.manifest.iter().any(|asset|asset.role.as_deref() == Some("last_frame"));
            if first && !last && !text.trim_start().starts_with("For the target video, at 0.00 seconds into the target video, <Picture 1>") {
                issues.push("缺少首帧对齐指令".into());
            }
            if last && (!text.trim_start().starts_with("How the reference pictures align with the target video") || !text.contains(&format!("{:.2}-second mark",request.duration))) {
                issues.push("缺少正确的尾帧对齐指令".into());
            }
        }
    }
    if request.mode == "references" {
        let definitions = text.split("summary:").next().unwrap_or("");
        if request.manifest.iter().any(|asset|asset.kind != "Audio") && subject_tags(text).is_empty() { issues.push("多参考提示词未归纳 <Subject 1> 可见主体".into()); }
        let summary = text.split("summary:").nth(1).unwrap_or("").split("retention_analysis:").next().unwrap_or("").trim_start();
        if !["reference generation","keyframe completion","video editing","video continuation","audio reuse","audio reference"].iter().any(|kind|summary.starts_with(&format!("[{kind}"))) {
            issues.push("summary 缺少 H3 任务类型".into());
        }
        let retention = text.split("retention_analysis:").nth(1).unwrap_or("").split("detailed_description:").next().unwrap_or("");
        for tag in subject_tags(text) {
            if !definitions.contains(&tag) || !retention.contains(&tag) {
                issues.push(format!("{tag} 缺少定义或保留关系"));
            }
        }
    }
    let timeline_key = if request.mode == "references" {"detailed_description:"} else {"integrated_multimodal_description:"};
    let timeline = text.split(timeline_key).nth(1).unwrap_or("").split("overall_soundscape:").next().unwrap_or("");
    if !timeline.contains("[Shot 1]") { issues.push("缺少 [Shot 1] 时间线".into()); }
    let mut previous_time = 0.0;
    for (index, part) in timeline.split("[Shot ").skip(1).enumerate() {
        let Some((number,description)) = part.split_once(']') else { issues.push("镜头标记不完整".into()); break; };
        if number.parse::<usize>().ok() != Some(index+1) { issues.push("镜头编号不连续".into()); break; }
        let description = description.trim_start();
        if index == 0 {
            if description.starts_with("At ") { issues.push("首镜不应添加切镜时间".into()); }
        } else {
            let timestamp = description.strip_prefix("At ").and_then(|value|value.get(..9));
            let time = timestamp.and_then(|value| { let (mm,rest)=value.split_once(':')?; let (ss,ms)=rest.split_once('.')?; Some(mm.parse::<f64>().ok()? * 60.0 + ss.parse::<f64>().ok()? + ms.parse::<f64>().ok()? / 1000.0) });
            match time {
                Some(seconds) if seconds > previous_time && seconds < request.duration => previous_time = seconds,
                _ => { issues.push("切镜时间无效或超出总时长".into()); break; }
            }
        }
    }
    issues.extend(user_intent_issues(text,request));
    if presenter_camera_request(request) { issues.extend(presenter_camera_issues(text,request)); }
    issues.extend(camera_motion_issues(text,request));
    issues
}

fn request_completion(base: &str, request: &OptimizeRequest, responses: bool, body: Value) -> Result<String, String> {
    let read_timeout = if request.model == "Qwen3-VL-4B-Q4_K_M" { 300 } else { 120 };
    let agent = ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(10)).timeout_read(Duration::from_secs(read_timeout)).timeout_write(Duration::from_secs(30)).build();
    let endpoint = format!("{base}/{}",if responses {"responses"} else {"chat/completions"});
    let mut call = agent.post(&endpoint);
    if !request.api_key.trim().is_empty() { call = call.set("Authorization",&format!("Bearer {}",request.api_key.trim())); }
    let result = call.send_json(body).map_err(|error|match error {
        ureq::Error::Status(code,_) => format!("优化接口返回 HTTP {code}，请检查接口类型、模型与 API Key"),
        ureq::Error::Transport(_) => "优化接口连接失败或超时，原提示词已保留".to_string(),
    })?;
    let value: Value = result.into_json().map_err(|_|"优化接口返回了无效 JSON".to_string())?;
    let text=extract_text(&value,responses);
    #[cfg(test)]
    if let (Ok(folder),Ok(output))=(std::env::var("MINIMAX_ASSISTANT_VALIDATION_DIR"),&text) {
        let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let _=fs::write(std::path::Path::new(&folder).join(format!("raw-completion-{stamp}.txt")),output);
    }
    text
}

fn multimodal_body(request: &OptimizeRequest, responses: bool, system: &str, input: &str) -> Value {
    if responses {
        let mut content = vec![json!({"type":"input_text","text":input})];
        for image in &request.images {
            content.push(json!({"type":"input_text","text":format!("{}：{}。请先分析这张实际图片，再继续处理下一张。",image.tag,image.name)}));
            content.push(json!({"type":"input_image","image_url":image.data_url}));
        }
        for frame in &request.video_frames {
            content.push(json!({"type":"input_text","text":format!("{}：{} 在 {:.2} 秒的实际抽帧。只根据抽帧和时间顺序判断可见动作，不要声称已经听到音轨。",frame.tag,frame.name,frame.time_seconds.unwrap_or(0.0))}));
            content.push(json!({"type":"input_image","image_url":frame.data_url}));
        }
        json!({"model":request.model,"instructions":system,"input":[{"role":"user","content":content}]})
    } else {
        let mut content = vec![json!({"type":"text","text":input})];
        for image in &request.images {
            content.push(json!({"type":"text","text":format!("{}：{}。请先分析这张实际图片，再继续处理下一张。",image.tag,image.name)}));
            content.push(json!({"type":"image_url","image_url":{"url":image.data_url}}));
        }
        for frame in &request.video_frames {
            content.push(json!({"type":"text","text":format!("{}：{} 在 {:.2} 秒的实际抽帧。只根据抽帧和时间顺序判断可见动作，不要声称已经听到音轨。",frame.tag,frame.name,frame.time_seconds.unwrap_or(0.0))}));
            content.push(json!({"type":"image_url","image_url":{"url":frame.data_url}}));
        }
        json!({"model":request.model,"messages":[{"role":"system","content":system},{"role":"user","content":content}]})
    }
}

fn parse_reference_plan(raw: &str, request: &OptimizeRequest) -> Result<Value, String> {
    let start = raw.find('{').ok_or("引用规划未返回 JSON 对象")?;
    let end = raw.rfind('}').ok_or("引用规划 JSON 不完整")?;
    let mut plan: Value = serde_json::from_str(&raw[start..=end]).map_err(|_| "引用规划 JSON 格式无效，请换用支持视觉理解的模型重试")?;
    let roles = plan.get("asset_roles").and_then(Value::as_array).ok_or("引用规划缺少 asset_roles")?;
    for asset in &request.manifest {
        let matching = roles.iter().filter(|row| row.get("tag").and_then(Value::as_str) == Some(asset.tag.as_str())).collect::<Vec<_>>();
        if matching.len() != 1 {
            return Err(format!("引用规划未明确 {} 的唯一用途，请补充素材说明后重试", asset.tag));
        }
        if matching[0].get("role").and_then(Value::as_str).unwrap_or("").trim().is_empty() || matching[0].get("target_use").and_then(Value::as_str).unwrap_or("").trim().is_empty() {
            return Err(format!("引用规划没有说明 {} 的具体用途", asset.tag));
        }
    }
    if roles.len() != request.manifest.len() || roles.iter().any(|row| !request.manifest.iter().any(|asset| row.get("tag").and_then(Value::as_str) == Some(asset.tag.as_str()))) {
        return Err("引用规划出现未上传素材，已停止自动编译".into());
    }
    let subjects = plan.get("subjects").and_then(Value::as_array).ok_or("引用规划缺少 subjects")?;
    for (index, subject) in subjects.iter().enumerate() {
        let label = format!("<Subject {}>",index+1);
        if subject.get("label").and_then(Value::as_str) != Some(label.as_str()) || subject.get("identity").and_then(Value::as_str).unwrap_or("").trim().is_empty() {
            return Err(format!("引用规划中的 {label} 缺少连续编号或身份描述"));
        }
        let sources = subject.get("sources").and_then(Value::as_array).ok_or("主体缺少来源素材")?;
        if sources.iter().any(|tag| !request.manifest.iter().any(|asset| tag.as_str() == Some(asset.tag.as_str()))) {
            return Err(format!("{label} 引用了未上传素材"));
        }
    }
    if subjects.is_empty() && request.manifest.iter().any(|asset| asset.kind != "Audio") { return Err("引用规划未归纳可见主体".into()); }
    if is_source_edit(request) {
        plan["shot_plan"] = json!([]);
        plan["motion_policy"] = json!("preserve_source");
        return Ok(plan);
    }
    let shots = plan.get("shot_plan").and_then(Value::as_array).ok_or("引用规划缺少 shot_plan")?;
    if intent_single_shot(&request.prompt,false) && shots.len()>1 {return Err("引用规划违反用户连续单镜头要求".into());}
    let mut last = -1.0;
    for shot in shots {
        let start = shot.get("start_seconds").and_then(Value::as_f64).ok_or("镜头计划缺少时间")?;
        if start <= last || start >= request.duration || shot.get("action").and_then(Value::as_str).unwrap_or("").trim().is_empty() {
            return Err("镜头计划时间或动作无效".into());
        }
        last = start;
    }
    if shots.is_empty() || shots[0].get("start_seconds").and_then(Value::as_f64) != Some(0.0) { return Err("镜头计划必须从 0 秒开始".into()); }
    Ok(plan)
}

fn fallback_reference_plan(request: &OptimizeRequest, reason: &str) -> Value {
    // 规划格式偶发不合规时保留真实素材绑定；仍由已响应的助手完成正文优化。
    let roles = request.manifest.iter().map(|asset| json!({
        "tag":asset.tag,"role":asset.role.as_deref().unwrap_or("reference"),
        "observed":"以实际上传素材为准，不虚构未观察信息",
        "target_use":"遵循用户要求，仅使用该素材实际支持的外观、动作或声音参考"
    })).collect::<Vec<_>>();
    let subjects = request.manifest.iter().filter(|asset| asset.kind != "Audio").enumerate().map(|(index,asset)|json!({
        "label":format!("<Subject {}>",index+1),"sources":[asset.tag],
        "identity":format!("以 {} 中实际可见的主体、物体或场景为准",asset.tag)
    })).collect::<Vec<_>>();
    let mut plan = json!({"asset_roles":roles,"subjects":subjects,"task_types":["reference generation"],
        "story_goal":request.prompt,"shot_plan":[{"start_seconds":0,"action":if request.prompt.trim().is_empty() {"依据真实素材创作连续动作"} else {&request.prompt}}],
        "planning_fallback":true,"planning_issues":reason});
    if is_source_edit(request) {
        plan["shot_plan"] = json!([]);
        plan["motion_policy"] = json!("preserve_source");
    }
    plan
}

fn workflow_prompt_resource(request: &OptimizeRequest) -> Result<Option<(String, Value)>, String> {
    if request.workflow_skill_id.is_empty() { return Ok(None); }
    if request.workflow_skill_id != "skill-h3" { return Err("提示词技巧与视频工作流架构不兼容".into()); }
    use sha2::{Digest, Sha256};
    let manifest: Value = serde_json::from_str(include_str!("../../../app/workflow_resources/manifest.json")).map_err(|e|e.to_string())?;
    let raw = include_str!("../../../app/workflow_resources/moodyMinimaxH3Prompt_v10.txt");
    let mut metadata = manifest["skill-h3"].clone();
    let digest = format!("{:x}", Sha256::digest(raw.as_bytes()));
    if metadata["sha256"].as_str() != Some(&digest) { return Err("工作流配套技巧 SHA-256 校验失败".into()); }
    if !request.workflow_skill_sha256.is_empty() && request.workflow_skill_sha256 != digest { return Err("队列中的工作流提示词技巧版本已变化，请重新提交".into()); }
    let contract = if request.mode == "references" { include_str!("../../../app/workflow_resources/h3-references-contract.txt") }
        else { include_str!("../../../app/workflow_resources/h3-keyframes-contract.txt") };
    metadata["id"] = json!(request.workflow_skill_id);
    metadata["workflow_id"] = json!(request.workflow_id);
    metadata["adapter_version"] = json!("workflow-encoder-v1");
    Ok(Some((format!("{raw}\n\n工作台编码器适配契约（优先于原资源的输出格式示例）：\n{contract}"), metadata)))
}

fn optimize(request: OptimizeRequest) -> Result<OptimizeResult, String> {
    if request.model.trim().is_empty() { return Err("请选择优化模型".into()); }
    if request.prompt.trim().is_empty() && request.images.is_empty() && request.video_frames.is_empty() { return Err("智能创作至少需要一张可解析的图片或视频".into()); }
    if request.images.len() > 9 || request.images.iter().any(|image|!image.data_url.starts_with("data:image/") || !image.data_url.contains(";base64,")) {
        return Err("参考图片数据无效或超过 9 张，请重新选择".into());
    }
    if request.video_frames.len() > 15 || request.video_frames.iter().any(|frame| !frame.tag.starts_with("<Video ") || !frame.data_url.starts_with("data:image/") || !frame.data_url.contains(";base64,")) {
        return Err("视频抽帧数据无效，请重新选择参考视频".into());
    }
    let base = super::normalize_openai_base_url(&request.base_url)?;
    let responses = request.api_type == "OpenAI Responses API";
    let workflow_resource = workflow_prompt_resource(&request)?;
    let guide = if let Some((guide, _)) = &workflow_resource { guide.as_str() } else if presenter_camera_request(&request) { intent_policy()["presenter_ref_guide"].as_str().unwrap() } else if request.mode == "references" { include_str!("../prompts/ref-cn.txt") } else { include_str!("../prompts/base-cn.txt") };
    let director_rules = if workflow_resource.is_some() { "遵循本工作流配套技巧的连续性与空间规则，保留用户明确动作和机位。" } else if presenter_camera_request(&request) { intent_policy()["walking_director_rules"].as_str().unwrap() } else if is_source_edit(&request) { include_str!("../prompts/clone-cn.txt") } else { include_str!("../prompts/director-cn.txt") };
    let mut plan = if request.manifest.is_empty() { Value::Null } else {
        let planning_system = "你是 MiniMax H3 素材引用规划器。先依据用户原话和真实图片/带时间戳视频抽帧，按实际用途建立主体与引用关系。只输出 JSON 对象，不要 Markdown：{\"asset_roles\":[{\"tag\":\"<Picture 1>\",\"role\":\"identity/wardrobe/environment/first_frame/last_frame/motion/edit_source/continuation/audio_reference 等具体用途\",\"observed\":\"可见事实或未观察到\",\"target_use\":\"目标画面中如何使用\"}],\"subjects\":[{\"label\":\"<Subject 1>\",\"sources\":[\"<Picture 1>\"],\"identity\":\"可见身份特征与用途\"}],\"task_types\":[\"reference generation\"],\"story_goal\":\"用户目标\",\"shot_plan\":[{\"start_seconds\":0,\"action\":\"可执行动作与镜头\"}]}。asset_roles 必须按素材清单为每个实际素材恰好一项，禁止新增不存在的标签；同一个人物的多图可合并为一个 Subject，但必须有用户说明或可见证据。视频只能根据收到的抽帧推断动作顺序，不得虚构未观察的片段；音频未提供可听内容，不得臆造台词或音色。图片仅提供外观时写入 Subject 来源，仅作为实际帧锚点时单独使用 Picture。用户明确要求优先，保留原文对白和否定约束。";
        let planning_system = format!("{planning_system}\n{}",user_intent_rules(&request));
        let planning_input = format!("模式：{}\n目标时长：{} 秒\n素材清单：\n{}\n\n用户原始需求：\n{}", request.mode, request.duration, request.assets, request.prompt);
        // 克隆只解析素材用途，移除创作页使用的动作/镜头规划字段。
        let planning_system = if is_source_edit(&request) {
            planning_system.replace(r#""shot_plan":[{"start_seconds":0,"action":"可执行动作与镜头"}]"#, r#""motion_policy":"preserve_source""#)
        } else { planning_system.to_string() };
        let planning_system = format!("{planning_system}\n{director_rules}");
        let raw = request_completion(&base, &request, responses, multimodal_body(&request, responses, &planning_system, &planning_input))?;
        match parse_reference_plan(&raw, &request) {
            Ok(plan) => plan,
            Err(reason) => fallback_reference_plan(&request,&reason),
        }
    };
    let creative = request.prompt.trim().is_empty();
    let task = if creative {
        "用户没有输入创意。按图片出现顺序逐张分析可见主体、动作状态、空间关系、光线和构图，推导自然的因果与过渡，创作一个连贯且有视觉亮点的短视频故事。不要把多张图写成互不相关的静态清单，也不要虚构图片无法支持的身份、对白或事实。"
    } else {
        "用户提示词是最高优先级的导演意图。先理解用户明确要求，再用图片中实际可见的信息补足主体外观、场景、动作衔接、镜头和声音；图片与用户意图有歧义时保留用户意图，不擅自改写核心剧情、对白或风格。"
    };
    let directing_plan = if is_source_edit(&request) { format!("目标时长 {} 秒。用户明确要求优先，未指定改变的动作、机位与镜头沿用源视频，不添加创作节拍。",request.duration) }
        else if workflow_resource.is_some() { format!("目标时长 {} 秒。遵循本工作流配套技巧的连续动作、镜头与声音规则；不按固定时长自动增加切镜。",request.duration) }
        else if intent_single_shot(&request.prompt,false) { format!("目标时长 {} 秒，只允许一个连续镜头[Shot 1]，{}不按时长增加分镜。主体动作仍按用户要求。",request.duration,if has_explicit_static_request(&request.prompt) {"保持用户固定机位，"} else {"镜头运动仍按用户的方向、路径、速度和时序，"}) }
        else { duration_directing_plan(request.duration,request.images.len().max(request.manifest.iter().filter(|asset|asset.kind=="Picture").count())) };
    let asset_rule = if has_reference_assets(&request) { "仅可使用实际上传素材的标签，禁止新增素材编号。" } else { TEXT_ONLY_RULE };
    let system = format!("你是 MiniMax H3 视频提示词导演与多模态素材分析器。{task} 依据已核对的引用规划建立稳定的 Subject 与 Picture/Video/Audio 关系；所有上传素材都要在最终文本中按实际用途引用，不得新增或调换编号。视频动作只可依据实际带时间戳抽帧描述，不能把未提供的音轨当作已听到。只输出最终可直接提交的英文结构化提示词，不要解释、标题或 Markdown 代码块；对白、歌词、画面文字保留原语言。素材文件名只是辅助信息，判断以实际画面为准。不要增加用户未要求且素材不能支持的品牌、真实人物身份、对白或声轨。{directing_plan}\n\n已核对的结构化引用规划：\n{plan}\n\n以下是从无限画布视频节点复用的自动导演与动作编排规则，必须执行：\n{director_rules}\n\n遵循以下完整 H3 指南：\n{guide}\n\n本次素材约束：{asset_rule}");
    let system = format!("{system}\n{}",user_intent_rules(&request));
    let prompt = if creative { "（空，由你根据图片序列智能创作）" } else { request.prompt.trim() };
    let visual_note = if has_reference_assets(&request) { "素材仅以本次清单及实际视觉输入为准，顺序与 Picture/Video 编号严格一致。" } else { TEXT_ONLY_RULE };
    let input = format!("模式：{}\n目标时长：{} 秒\n素材清单：\n{}\n\n用户提示词：\n{}\n\n{visual_note}",request.mode,request.duration,request.assets,prompt);
    let body = multimodal_body(&request,responses,&system,&input);
    // 用户关闭输出质检：保留助手正文，不发起返修或语义拦截。
    let text = normalize_text_only_prompt(&request_completion(&base,&request,responses,body)?,&request);
    if let Some((_, metadata)) = workflow_resource {
        if plan.is_null() { plan = json!({}); }
        plan["workflow_prompt"] = metadata;
    }
    if presenter_camera_request(&request) {
        plan["camera_contract"]=json!({"version":intent_policy()["presenter_contract"]["version"],"scope":"stationary_full_body_on_camera","extra_visual_inputs":false});
    }
    Ok(OptimizeResult {prompt:text, plan})
}

#[tauri::command]
pub async fn optimize_assistant_prompt(request: OptimizeRequest) -> Result<OptimizeResult, String> {
    if let Some(result) = bypass_optimization(&request.prompt)? { return Ok(result); }
    tauri::async_runtime::spawn_blocking(move ||optimize(request)).await.map_err(|e|format!("优化任务异常：{e}"))?
}

#[tauri::command]
pub async fn optimize_local_qwen_prompt(request: OptimizeRequest) -> Result<OptimizeResult, String> {
    // 兼容旧命令；不再安装或启动本地 Qwen 做提示词优化。
    if request.prompt.trim().is_empty() { return Err("未配置 AI 助手，请填写生成提示词".into()); }
    if character_count(&request.prompt) > H3_PROMPT_MAX_CHARS { return Err("提示词超过 7000 字符".into()); }
    Ok(OptimizeResult { prompt:request.prompt, plan:json!({}) })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn presenter_fixture() -> OptimizeRequest {
        let value:Value=serde_json::from_str(include_str!("../../../tests/fixtures/camera-presenter/request.json")).unwrap();
        OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:String::new(),api_key:String::new(),model:"fixture".into(),api_type:"Chat".into(),prompt:value["prompt"].as_str().unwrap().into(),mode:"references".into(),duration:15.0,assets:value["assets"].as_str().unwrap().into(),images:Vec::new(),video_frames:Vec::new(),manifest:vec![AssistantAsset {id:"p".into(),tag:"<Picture 1>".into(),kind:"Picture".into(),name:"p.png".into(),role:Some("visual_reference".into()),duration:None}]}
    }

    #[test]
    fn presenter_contract_matches_python_bytes_and_preserves_user_intent() {
        let mut request=presenter_fixture();
        let draft=include_str!("../../../tests/fixtures/camera-presenter/draft.txt");
        let expected=include_str!("../../../tests/fixtures/camera-presenter/expected.txt");
        assert!(presenter_camera_request(&request));
        assert_eq!(compile_presenter_camera(draft,&request),expected);
        assert_eq!(compile_presenter_camera(expected,&request),expected);
        assert!(presenter_camera_issues(expected,&request).is_empty());
        assert!(prompt_issues(expected,&request).is_empty());
        assert!(!presenter_camera_issues(&expected.replace("家里洗衣机该换了","改写的台词"),&request).is_empty());
        request.duration=6.5;
        assert!(presenter_camera_request(&request));
        assert!(compile_presenter_camera(draft,&request).contains("entire 6.5-second duration"));
        request.duration=15.0;
        assert!(user_intent_issues("[Shot 1] Static camera. No cuts, dissolves, insert shots, close-ups, or transitions.",&request).is_empty());
        assert!(!user_intent_issues("[Shot 1] Static camera. No cuts, but the camera pans right.",&request).is_empty());
        for brief in [
            "不要定机位，镜头环绕人物。",
            "固定机位，全身演员保持原地，以画外音旁白介绍。",
            "固定机位，全身演员保持原地，嘴部口播，画中画演示功能。",
            "固定机位，全身两人保持原地，互相说话。",
            "固定机位，全身人物从左走到右并讲话。",
            "先固定机位，随后镜头推进，人物保持原地全身口播。",
            "固定机位，两个镜头，全身演员保持原地口播。",
        ] {
            request.prompt=brief.into();
            assert!(!presenter_camera_request(&request),"误锁定:{brief}");
            assert_eq!(compile_presenter_camera(draft,&request),draft);
        }
        request.prompt="固定机位，同一位全身人物保持原地口播，只用自然口型、微表情和小手势。台词：【现在镜头推进，然后人物从左走到右。】".into();
        assert!(presenter_camera_request(&request));
        assert!(!compact_walking_request(&request));
    }

    #[test]
    fn compact_walk_keeps_direction_scope_and_shared_text_contract() {
        let mut request = OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:String::new(),api_key:String::new(),model:"fixture".into(),api_type:"Chat".into(),prompt:"固定机位，演员从画面左侧走到右侧后停下。".into(),mode:"references".into(),duration:15.0,assets:String::new(),images:Vec::new(),video_frames:Vec::new(),manifest:vec![AssistantAsset {id:"p".into(),tag:"<Picture 1>".into(),kind:"Picture".into(),name:"p.png".into(),role:Some("visual_reference".into()),duration:None}]};
        assert!(compact_walking_request(&request));
        assert!(user_intent_rules(&request).contains(intent_policy()["static_direction"].as_str().unwrap()));
        for brief in ["固定机位，演员用左右脚交替迈步从右侧走到左侧。", "固定机位，左右脚原地踏步。", "固定机位，推着车从左走到右。", "固定机位，两个镜头，演员从左走到右。"] {
            request.prompt=brief.into();
            assert!(!compact_walking_request(&request), "误选简单向右行走：{brief}");
        }
        request.prompt="Static camera, she walks from screen-left to screen-right.".into();
        assert!(compact_walking_request(&request));
        request.duration=10.0;
        assert!(!compact_walking_request(&request));
        request.duration=15.0;
        for phrase in ["固定镜头", "固定拍摄", "固定机位", "镜头不动", "定机位"] {
            request.prompt=format!("{phrase}，演员保持原地，只用口型和小手势讲解。");
            assert!(compact_stationary_request(&request));
            assert!(user_intent_rules(&request).contains(intent_policy()["static_direction"].as_str().unwrap()));
        }
        request.prompt="固定机位，演员保持原地转身。".into();
        assert!(!compact_stationary_request(&request));
        let valid="summary:\n[reference generation] A static-camera walk.\ndetailed_description:\n[Shot 1] Static camera. <Subject 1> walks from left to right, then stops.\noverall_soundscape:\nQuiet.";
        assert!(compact_camera_issues(valid).is_empty());
        assert!(!compact_camera_issues(&valid.replace("Static camera.", "Static camera, no pan.")).is_empty());
        assert!(compact_camera_issues(&format!("{valid}\n<d>[English] No pan or zoom.</d>")).is_empty());
        assert!(compact_camera_issues(&valid.replace("then stops.", &"word ".repeat(181))).iter().any(|message| message.contains("180")));
    }
    #[test]
    fn user_camera_constraints_allow_free_unspecified_choices() {
        assert!(has_explicit_static_request("固定拍摄，轻微动作"));
        assert!(!has_explicit_static_request("不要固定拍摄，镜头前推"));
        assert!(intent_single_shot("固定拍摄，轻微动作",false));
        assert!(!intent_single_shot("固定机位，两个镜头，3秒切到特写",false));
        assert!(!intent_single_shot("随意创作",false));
        assert!(!intent_single_shot("固定机位，保留源片切镜",true));
        assert!(!intent_contains("static camera, no cuts","cuts_output"));
        assert!(intent_positive_clauses("no camera pans. The camera pans.").iter().any(|p|intent_contains(p,"motion_output")));
    }
    #[test]
    fn source_edit_accepts_static_pose_without_inventing_motion() {
        let mut request = OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:"http://localhost".into(),api_key:String::new(),model:"fixture".into(),api_type:"Chat".into(),prompt:"只调整光线，保留源视频动作和机位".into(),mode:"references".into(),duration:4.0,assets:"<Video 1> source.mp4".into(),images:Vec::new(),video_frames:Vec::new(),manifest:vec![AssistantAsset {id:"source".into(),tag:"<Video 1>".into(),kind:"Video".into(),name:"source.mp4".into(),role:Some("edit_source".into()),duration:Some(4.0)}]};
        let prompt = "subject_definitions:\n<Subject 1> is the person in <Video 1>.\nsummary:\n[video editing] Adjust the lighting of <Video 1>.\nretention_analysis:\n<Subject 1>: fully_preserved - preserve identity.\n<Video 1>: partially_preserved - change only lighting.\ndetailed_description:\n[Shot 1] <Subject 1> holds the source pose while the static camera holds the source framing.\noverall_soundscape:\nN/A\nnon_diegetic_music:\nN/A";
        assert!(prompt_issues(prompt,&request).is_empty());
        let raw = r#"{"asset_roles":[{"tag":"<Video 1>","role":"edit_source","target_use":"source edit"}],"subjects":[{"label":"<Subject 1>","sources":["<Video 1>"],"identity":"source actor"}],"motion_policy":"preserve_source"}"#;
        let plan = parse_reference_plan(raw,&request).unwrap();
        assert_eq!(plan["shot_plan"],json!([]));
        assert_eq!(plan["motion_policy"],json!("preserve_source"));
        request.manifest[0].role = None;
        assert!(parse_reference_plan(raw,&request).is_err());
        assert!(!prompt_issues(prompt,&request).iter().any(|issue|issue.contains("静止机位")));
    }
    #[test]
    #[ignore = "使用本机真实助手，需要显式执行"]
    fn live_configured_assistant() {
        let root = super::super::project_root().unwrap();
        let providers: Value = serde_json::from_slice(&fs::read(root.join("config/assistant-providers.json")).unwrap()).unwrap();
        let index=std::env::var("MINIMAX_ASSISTANT_PROVIDER_INDEX").ok().and_then(|v|v.parse::<usize>().ok()).unwrap_or(0);
        let provider = &providers.as_array().unwrap()[index];
        let folder=std::env::var_os("MINIMAX_ASSISTANT_VALIDATION_DIR").map(std::path::PathBuf::from).unwrap_or_else(||root.join(".tmp"));
        let mut request: Value = serde_json::from_slice(&fs::read(folder.join("assistant-live-request.json")).unwrap()).unwrap();
        for key in ["baseUrl", "apiType"] { request[key] = provider[key].clone(); }
        request["model"] = provider["defaultModel"].clone();
        request["apiKey"] = json!(unprotect_assistant_key(provider["encryptedKey"].as_str().unwrap().into()).unwrap());
        let result = optimize(serde_json::from_value(request).unwrap()).unwrap();
        fs::write(folder.join("assistant-live-result.json"), serde_json::to_vec_pretty(&result).unwrap()).unwrap();
        println!("真实助手优化成功，{} 字符", result.prompt.chars().count());
    }
    #[test]
    fn assistant_switch_defaults_on_and_persists_both_states() {
        let directory = std::env::temp_dir().join(format!(
            "minimax-assistant-settings-{}-{}",
            std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
        ));
        let path = directory.join("assistant-settings.json");
        assert!(load_assistant_settings_at(&path).unwrap().enabled);
        write_assistant_config(&path, &json!({"enabled":false})).unwrap();
        assert!(!load_assistant_settings_at(&path).unwrap().enabled);
        write_assistant_config(&path, &json!({"enabled":true})).unwrap();
        assert!(load_assistant_settings_at(&path).unwrap().enabled);
        fs::remove_dir_all(directory).unwrap();
    }
    #[test]
    fn key_encryption_roundtrips_without_plaintext_storage() {
        let encrypted = protect_assistant_key("test-only-secret".into()).unwrap();
        assert!(!encrypted.contains("test-only-secret"));
        assert_eq!(unprotect_assistant_key(encrypted).unwrap(),"test-only-secret");
        assert!(unprotect_assistant_key("bad".into()).is_err());
    }
    #[test]
    fn extracts_both_protocols_and_rejects_empty_results() {
        assert_eq!(extract_text(&json!({"choices":[{"message":{"content":" hello "}}]}),false).unwrap(),"hello");
        assert_eq!(extract_text(&json!({"output":[{"type":"reasoning"},{"content":[{"type":"output_text","text":"one"},{"type":"output_text","text":"two"}]}]}),true).unwrap(),"one\ntwo");
        assert!(extract_text(&json!({"error":"failed"}),true).is_err());
    }
    #[test]
    fn optimization_sends_real_request_to_local_fixture() {
        use std::io::{Read,Write};
        let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address = server.local_addr().unwrap();
        let worker = std::thread::spawn(move || {
            let (mut stream,_) = server.accept().unwrap();
            stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
            let mut received=Vec::new(); let mut buf=[0u8;4096];
            loop {
                let count=stream.read(&mut buf).unwrap(); received.extend_from_slice(&buf[..count]);
                let text=String::from_utf8_lossy(&received);
                if let Some(end)=text.find("\r\n\r\n") {
                    let length:usize=text[..end].lines().find_map(|line|line.to_lowercase().strip_prefix("content-length:").map(|v|v.trim().parse().unwrap())).unwrap();
                    if received.len()>=end+4+length { break; }
                }
            }
            let text=String::from_utf8_lossy(&received);
            assert!(text.starts_with("POST /v1/chat/completions"));
            assert!(text.contains("integrated_multimodal_description"));
            assert!(text.contains(TEXT_ONLY_RULE));
            let body=r#"{"choices":[{"message":{"content":"For the target video, at 0.00 seconds into the target video, <Picture 1> is fully referenced.\n\nintegrated_multimodal_description: [Shot 1] A cat from <Subject 1> lowers its shoulders, then steps toward the window as the camera tracks left at a slow pace, finally holding on its alert gaze.\noverall_soundscape: Soft pawsteps and a quiet room tone.\nnon_diegetic_music: N/A"}}]}"#;
            write!(stream,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",body.len(),body).unwrap();
        });
        let output=optimize(OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:format!("http://{address}"),api_key:String::new(),model:"fixture".into(),api_type:"Chat".into(),prompt:"一只猫走过".into(),mode:"keyframes".into(),duration:3.0,assets:String::new(),images:Vec::new(),video_frames:Vec::new(),manifest:Vec::new()}).unwrap();
        assert!(output.prompt.starts_with("integrated_multimodal_description:"));
        assert!(media_tags(&output.prompt).is_empty());
        assert!(subject_tags(&output.prompt).is_empty());
        assert!(output.prompt.contains("camera tracks left")); worker.join().unwrap();
    }
    #[test]
    fn builds_multimodal_payloads_for_both_protocols() {
        let request=OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:"http://localhost".into(),api_key:String::new(),model:"vision".into(),api_type:"Chat".into(),prompt:String::new(),mode:"references".into(),duration:5.0,assets:"<Picture 1>: one.jpg".into(),images:vec![AssistantImage {tag:"<Picture 1>".into(),name:"one.jpg".into(),data_url:"data:image/jpeg;base64,AAAA".into(),time_seconds:None}],video_frames:Vec::new(),manifest:Vec::new()};
        let chat=multimodal_body(&request,false,"system","input");
        assert_eq!(chat.pointer("/messages/1/content/2/type").and_then(Value::as_str),Some("image_url"));
        assert_eq!(chat.pointer("/messages/1/content/2/image_url/url").and_then(Value::as_str),Some("data:image/jpeg;base64,AAAA"));
        let responses=multimodal_body(&request,true,"system","input");
        assert_eq!(responses.pointer("/input/0/content/2/type").and_then(Value::as_str),Some("input_image"));
        assert!(picture_mentioned("uses <Picture 1>.",1));
        assert!(!picture_mentioned("uses <Picture 10>.",1));
    }
    #[test]
    fn video_frames_and_reference_plan_keep_asset_bindings() {
        let request=OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:"http://localhost".into(),api_key:String::new(),model:"vision".into(),api_type:"Chat".into(),prompt:"图1的人参考视频1动作".into(),mode:"references".into(),duration:5.0,assets:"<Picture 1> person; <Video 1> walk".into(),images:Vec::new(),
            video_frames:vec![AssistantImage {tag:"<Video 1>".into(),name:"walk.mp4".into(),data_url:"data:image/jpeg;base64,AAAA".into(),time_seconds:Some(2.5)}],
            manifest:vec![AssistantAsset {id:"p".into(),tag:"<Picture 1>".into(),kind:"Picture".into(),name:"p.png".into(),role:None,duration:None},
                AssistantAsset {id:"v".into(),tag:"<Video 1>".into(),kind:"Video".into(),name:"walk.mp4".into(),role:None,duration:Some(5.0)}]};
        let body=multimodal_body(&request,true,"system","input");
        assert!(body.pointer("/input/0/content/1/text").and_then(Value::as_str).unwrap().contains("2.50 秒"));
        assert_eq!(body.pointer("/input/0/content/2/type").and_then(Value::as_str),Some("input_image"));
        let plan=r#"{"asset_roles":[{"tag":"<Picture 1>","role":"identity","target_use":"face"},{"tag":"<Video 1>","role":"motion","target_use":"walking"}],"subjects":[{"label":"<Subject 1>","identity":"the walker","sources":["<Picture 1>","<Video 1>"]}],"shot_plan":[{"start_seconds":0,"action":"walk"}]}"#;
        assert!(parse_reference_plan(plan,&request).is_ok());
        assert!(parse_reference_plan(r#"{"asset_roles":[{"tag":"<Picture 1>"}]}"#,&request).is_err());
        assert!(parse_reference_plan(r#"{"asset_roles":[{"tag":"<Picture 1>"},{"tag":"<Video 2>"}]}"#,&request).is_err());
    }
    #[test]
    fn reference_optimization_plans_before_writing_h3_prompt() {
        use std::io::{Read,Write};
        for invalid_plan in [false, true] {
        let server=std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address=server.local_addr().unwrap();
        let worker=std::thread::spawn(move || {
            let mut responses=vec![
                r#"{"asset_roles":[{"tag":"<Picture 1>","role":"identity","target_use":"cat appearance"}],"subjects":[{"label":"<Subject 1>","sources":["<Picture 1>"],"identity":"black cat"}],"shot_plan":[{"start_seconds":0,"action":"walk toward window"}]}"#,
                "subject_definitions:\n<Subject 1> is the black cat from <Picture 1>.\nsummary:\n[reference generation] <Subject 1> walks to the window.\nretention_analysis:\n<Subject 1>: fully_preserved — keep the cat's appearance.\ndetailed_description:\n[Shot 1] The black cat shifts its weight, then walks toward the window as the camera tracks right and finally settles beside the glass.\noverall_soundscape:\nSoft pawsteps.\nnon_diegetic_music:\nN/A",
            ];
            if invalid_plan {
                let invalid = r#"{"asset_roles":[{"tag":"<Picture 1>","role":"identity","target_use":"cat appearance"}],"subjects":[{"label":"<Subject 1>","sources":["<Picture 1>"],"identity":"black cat"}],"shot_plan":[{"start_seconds":0,"action":"start"},{"start_seconds":5,"action":"finish"}]}"#;
                responses[0] = invalid;
            }
            for content in responses {
                let (mut stream,_)=server.accept().unwrap(); stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
                let mut received=Vec::new(); let mut buf=[0u8;4096];
                loop { let count=stream.read(&mut buf).unwrap(); received.extend_from_slice(&buf[..count]); let text=String::from_utf8_lossy(&received); if let Some(end)=text.find("\r\n\r\n") { let length:usize=text[..end].lines().find_map(|line|line.to_lowercase().strip_prefix("content-length:").map(|v|v.trim().parse().unwrap())).unwrap(); if received.len()>=end+4+length { break; } } }
                assert!(String::from_utf8_lossy(&received).contains("data:image/jpeg;base64,AAAA"));
                let body=json!({"choices":[{"message":{"content":content}}]}).to_string();
                write!(stream,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",body.len(),body).unwrap();
            }
        });
        let result=optimize(OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:format!("http://{address}"),api_key:String::new(),model:"fixture".into(),api_type:"Chat".into(),prompt:"图1的猫走向窗边".into(),mode:"references".into(),duration:5.0,assets:"<Picture 1>: cat.png".into(),
            images:vec![AssistantImage {tag:"<Picture 1>".into(),name:"cat.png".into(),data_url:"data:image/jpeg;base64,AAAA".into(),time_seconds:None}],video_frames:Vec::new(),
            manifest:vec![AssistantAsset {id:"cat".into(),tag:"<Picture 1>".into(),kind:"Picture".into(),name:"cat.png".into(),role:None,duration:None}]}).unwrap();
        assert!(result.prompt.starts_with("subject_definitions:"));
        assert_eq!(result.plan["subjects"][0]["label"],"<Subject 1>");
        assert_eq!(result.plan["planning_fallback"].as_bool().unwrap_or(false), invalid_plan);
        worker.join().unwrap();
        }
    }
    #[test]
    fn text_only_phantoms_are_normalized_but_real_assets_are_preserved() {
        let mut request=OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:String::new(),api_key:String::new(),model:"fixture".into(),api_type:"Chat".into(),prompt:"一只猴子在吃香蕉".into(),mode:"keyframes".into(),duration:3.0,assets:String::new(),images:Vec::new(),video_frames:Vec::new(),manifest:Vec::new()};
        let valid="integrated_multimodal_description: [Shot 1] A monkey peels a banana, then takes a bite as the camera pushes in, finally holding on its chewing face.\noverall_soundscape: Rustling peel.\nnon_diegetic_music: N/A";
        assert!(prompt_issues(valid,&request).is_empty());
        for tag in ["<Picture 1>", "<Video 1>", "<Audio 1>", "<Subject 1>"] {
            let phantom = valid.replace("A monkey", &format!("A monkey from {tag}"));
            assert!(!prompt_issues(&phantom,&request).is_empty(), "漏检虚构引用：{tag}");
            assert!(prompt_issues(&normalize_text_only_prompt(&phantom,&request),&request).is_empty());
        }
        let phantom = format!("For the target video, at 0.00 seconds into the target video, <Picture 1> is fully referenced.\n\n{valid}");
        assert_eq!(normalize_text_only_prompt(&phantom,&request),valid);
        // 首帧、尾帧和多参考模式均不清理实际素材，缺失编号仍报错。
        for role in ["first_frame", "last_frame"] {
            request.manifest = vec![AssistantAsset {id:"p".into(),tag:"<Picture 1>".into(),kind:"Picture".into(),name:"p.png".into(),role:Some(role.into()),duration:None}];
            assert_eq!(normalize_text_only_prompt(&phantom,&request),phantom);
            assert!(prompt_issues(&phantom.replace("<Picture 1>","<Picture 2>"),&request).iter().any(|issue|issue.contains("没有对应素材")));
        }
        request.mode = "references".into();
        assert_eq!(normalize_text_only_prompt(&phantom,&request),phantom);
        request.manifest.clear();
        request.images.push(AssistantImage {tag:"<Picture 1>".into(),name:"p.png".into(),data_url:"data:image/png;base64,AAAA".into(),time_seconds:None});
        request.mode = "keyframes".into();
        assert_eq!(normalize_text_only_prompt(&phantom,&request),phantom);
    }
    #[test]
    fn legacy_qwen_command_returns_raw_prompt_without_runtime() {
        let request=OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:String::new(),api_key:String::new(),model:String::new(),api_type:String::new(),prompt:"  一只猴子在吃香蕉\n".into(),mode:"keyframes".into(),duration:3.0,assets:String::new(),images:Vec::new(),video_frames:Vec::new(),manifest:Vec::new()};
        let output=tauri::async_runtime::block_on(optimize_local_qwen_prompt(request)).unwrap();
        assert_eq!(output.prompt,"  一只猴子在吃香蕉\n");
        assert_eq!(output.plan,json!({}));
    }
    #[test]
    fn text_only_quality_gate_rejects_phantom_assets() {
        let request=OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:String::new(),api_key:String::new(),model:"fixture".into(),api_type:"Chat".into(),prompt:"一只猴子在吃香蕉".into(),mode:"keyframes".into(),duration:3.0,assets:String::new(),images:Vec::new(),video_frames:Vec::new(),manifest:Vec::new()};
        let valid="integrated_multimodal_description: [Shot 1] A monkey peels a banana, then takes a bite as the camera pushes in, finally holding on its chewing face.\noverall_soundscape: Rustling peel.\nnon_diegetic_music: N/A";
        assert!(prompt_issues(valid,&request).is_empty());
        for tag in ["<Picture 1>", "<Video 1>", "<Audio 1>", "<Subject 1>"] {
            let phantom = valid.replace("A monkey", &format!("A monkey from {tag}"));
            assert!(!prompt_issues(&phantom,&request).is_empty(), "漏检虚构引用：{tag}");
        }
    }
    #[test]
    fn director_quality_gate_requires_structure_and_limit_but_allows_unspecified_camera() {
        let mut request=OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:String::new(),api_key:String::new(),model:"vision".into(),api_type:"Chat".into(),prompt:String::new(),mode:"keyframes".into(),duration:5.0,assets:String::new(),images:Vec::new(),video_frames:Vec::new(),manifest:Vec::new()};
        let direction=intent_policy()["static_direction"].as_str().unwrap();
        assert!(!user_intent_rules(&request).contains(direction));
        request.prompt="固定机位，轻微手势".into();
        assert!(user_intent_rules(&request).contains(direction));
        request.prompt="先固定机位，3秒后镜头推进".into();
        assert!(!user_intent_rules(&request).contains(direction));
        request.prompt=String::new();
        let valid="integrated_multimodal_description: [Shot 1] A woman shifts her weight, then turns toward the door while the camera pushes in slowly, finally settling as her hand reaches the handle.\noverall_soundscape: Footsteps and fabric movement.\nnon_diegetic_music: N/A";
        assert!(prompt_issues(valid,&request).is_empty());
        assert!(prompt_issues("integrated_multimodal_description: A woman stands still.\noverall_soundscape: N/A\nnon_diegetic_music: N/A",&request).iter().any(|issue|issue.contains("[Shot 1]")));
        let static_camera=valid.replace("camera pushes in slowly","static camera holds");
        assert!(prompt_issues(&static_camera,&request).is_empty());
        let oversized=format!("{}{}",valid,"x".repeat(H3_PROMPT_MAX_CHARS));
        assert!(prompt_issues(&oversized,&request).iter().any(|issue|issue.contains("超过")));
    }
    #[test]
    fn model_output_is_delivered_without_quality_repair() {
        use std::io::{Read,Write};
        let server=std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let address=server.local_addr().unwrap();
        let worker=std::thread::spawn(move || {
            for content in [
                "integrated_multimodal_description: A woman stands still.\noverall_soundscape: N/A\nnon_diegetic_music: N/A",
            ] {
                let (mut stream,_)=server.accept().unwrap(); stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
                let mut received=Vec::new(); let mut buf=[0u8;4096];
                loop { let count=stream.read(&mut buf).unwrap(); received.extend_from_slice(&buf[..count]); let text=String::from_utf8_lossy(&received); if let Some(end)=text.find("\r\n\r\n") { let length:usize=text[..end].lines().find_map(|line|line.to_lowercase().strip_prefix("content-length:").map(|v|v.trim().parse().unwrap())).unwrap(); if received.len()>=end+4+length { break; } } }
                let body=json!({"choices":[{"message":{"content":content}}]}).to_string();
                write!(stream,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",body.len(),body).unwrap();
            }
        });
        let output=optimize(OptimizeRequest {workflow_id:String::new(),workflow_skill_id:String::new(),workflow_skill_sha256:String::new(),base_url:format!("http://{address}"),api_key:String::new(),model:"fixture".into(),api_type:"Chat".into(),prompt:"让她走向门口".into(),mode:"keyframes".into(),duration:5.0,assets:String::new(),images:Vec::new(),video_frames:Vec::new(),manifest:Vec::new()}).unwrap();
        assert!(output.prompt.starts_with("integrated_multimodal_description:"));
        assert!(media_tags(&output.prompt).is_empty());
        assert!(output.prompt.contains("A woman stands still."));
        assert!(!output.prompt.contains("[Shot 1]")); worker.join().unwrap();
    }
}
