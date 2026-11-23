use serde_json::Value;
pub fn visible(work: &Value, scope: &Value) -> bool {
    if work["cloud"].as_bool()!=Some(true) {
        let filename=work["filename"].as_str().unwrap_or("");
        return scope["engine"]!="platform_h3" && !filename.starts_with("优云H3-") && !filename.starts_with("cloud-h3-");
    }
    let owner=scope["ownerId"].as_str().unwrap_or("");
    if work["provider"]=="platform" {return !owner.is_empty() && work["ownerId"].as_str()==Some(owner);}
    let key=scope["personalScope"].as_str().unwrap_or("");
    if scope["engine"]=="platform_h3" || key.is_empty() || work["personalScope"].as_str()!=Some(key)
        || !(work["localReceipt"]==true || work["requestId"].as_str().is_some_and(|s|!s.is_empty())) {return false;}
    if owner.is_empty(){work["ownerId"].as_str().unwrap_or("").is_empty()}else{work["ownerId"].as_str()==Some(owner)}
}
#[cfg(test)]
mod tests {
    use super::*;use serde_json::json;
    #[test]
    fn cached_files_require_current_owner_and_personal_receipt() {
        let platform=json!({"cloud":true,"provider":"platform","ownerId":"alice"});
        assert!(visible(&platform,&json!({"ownerId":"alice","engine":"platform_h3"})));
        for owner in ["bob", ""] {assert!(!visible(&platform,&json!({"ownerId":owner,"engine":"platform_h3"})));}
        let personal=json!({"cloud":true,"provider":"personal","localReceipt":true,"personalScope":"key-a"});
        assert!(visible(&personal,&json!({"personalScope":"key-a","engine":"compshare_h3"})));
        assert!(!visible(&personal,&json!({"personalScope":"key-b","engine":"compshare_h3"})));
        assert!(!visible(&personal,&json!({"personalScope":"key-a","engine":"platform_h3"})));
        assert!(!visible(&json!({"cloud":true,"provider":"personal","recovered":true}),&json!({"engine":"compshare_h3"})));
        assert!(!visible(&json!({"filename":"优云H3-legacy.mp4"}),&json!({})));
    }
}
