use std::path::{Path, PathBuf};
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};

pub fn directory(root: &Path) -> PathBuf {
    std::env::var_os("MINIMAX_IMAGE_STUDIO_DIR").filter(|value| !value.is_empty())
        .map(PathBuf::from).unwrap_or_else(|| root.join("outputs/image-studio"))
}

pub fn image_path(directory: &Path, id: &str) -> Result<PathBuf, String> {
    if id.len() != 32 || !id.bytes().all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)) {
        return Err("图片 ID 无效".into());
    }
    Ok(directory.join(format!("{id}.png")))
}

pub fn items(directory: &Path) -> Result<Vec<Value>, String> {
    let database = directory.join("jobs.sqlite3");
    if !database.is_file() { return Ok(vec![]); }
    let connection = Connection::open_with_flags(database, OpenFlags::SQLITE_OPEN_READ_ONLY)
        .map_err(|err| format!("读取图片作品失败：{err}"))?;
    connection.busy_timeout(std::time::Duration::from_secs(5)).map_err(|err| err.to_string())?;
    let mut statement = connection.prepare("SELECT data FROM images").map_err(|err| err.to_string())?;
    let rows = statement.query_map([], |row| row.get::<_, String>(0)).map_err(|err| err.to_string())?;
    let mut items = vec![];
    for row in rows {
        let mut item: Value = serde_json::from_str(&row.map_err(|err| err.to_string())?).map_err(|err| err.to_string())?;
        let Some(id) = item["id"].as_str().map(str::to_owned) else { continue };
        let Ok(path) = image_path(directory, &id) else { continue };
        if !path.is_file() { continue; }
        item["filename"] = json!(format!("{id}.png"));
        item["output"] = json!(format!("/api/image-studio/images/{id}/file"));
        item["resolution"] = json!(format!("{}x{}", item["width"], item["height"]));
        item["media_type"] = json!("image");
        item["mode"] = json!(if item["local_edit"].is_object() { "局部编辑" } else { "图片创作" });
        item["localPath"] = json!(path.to_string_lossy());
        item["offline"] = json!(true);
        items.push(item);
    }
    Ok(items)
}

pub fn delete(directory: &Path, id: &str) -> Result<(), String> {
    let path = image_path(directory, id)?;
    let mut connection = Connection::open_with_flags(directory.join("jobs.sqlite3"), OpenFlags::SQLITE_OPEN_READ_WRITE)
        .map_err(|err| err.to_string())?;
    connection.busy_timeout(std::time::Duration::from_secs(5)).map_err(|err| err.to_string())?;
    let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate).map_err(|err| err.to_string())?;
    let data: String = transaction.query_row("SELECT data FROM images WHERE id=?", [id], |row| row.get(0))
        .optional().map_err(|err| err.to_string())?.ok_or("图片作品不存在")?;
    let image: Value = serde_json::from_str(&data).map_err(|err| err.to_string())?;
    if let Some(job_id) = image["job_id"].as_str() {
        let row = transaction.query_row("SELECT data FROM jobs WHERE id=?", [job_id], |row| row.get::<_, String>(0)).optional().map_err(|err| err.to_string())?;
        if let Some(data) = row {
            let mut job: Value = serde_json::from_str(&data).map_err(|err| err.to_string())?;
            if let Some(images) = job["images"].as_array_mut() { images.retain(|image| image["id"].as_str() != Some(id)); }
            transaction.execute("UPDATE jobs SET data=? WHERE id=?", [job.to_string(), job_id.to_string()]).map_err(|err| err.to_string())?;
        }
    }
    transaction.execute("DELETE FROM images WHERE id=?", [id]).map_err(|err| err.to_string())?;
    if let Err(error) = std::fs::remove_file(path) {
        if error.kind() != std::io::ErrorKind::NotFound {
            return Err(format!("删除图片文件失败，请关闭预览并检查文件权限：{error}"));
        }
    }
    transaction.commit().map_err(|err| err.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reads_existing_archive_and_deletes_only_selected_image() {
        let directory = std::env::temp_dir().join(format!("minimax-image-works-{}-{}", std::process::id(), chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        std::fs::create_dir_all(&directory).unwrap();
        let db = Connection::open(directory.join("jobs.sqlite3")).unwrap();
        db.execute("CREATE TABLE images(id TEXT PRIMARY KEY,data TEXT)", []).unwrap();
        db.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY,data TEXT)", []).unwrap();
        let id = "a".repeat(32);
        let missing = "b".repeat(32);
        for id in [&id, &missing] {
            db.execute("INSERT INTO images VALUES(?,?)", [id.clone(), json!({"id":id,"job_id":"original-job","width":512,"height":768,"created_at":10,"prompt":"旧图片"}).to_string()]).unwrap();
        }
        db.execute("INSERT INTO jobs VALUES(?,?)", ["original-job".to_string(), json!({"id":"original-job","images":[{"id":id},{"id":missing}],"references":[{"name":"原参考图"}]}).to_string()]).unwrap();
        std::fs::write(image_path(&directory, &id).unwrap(), b"fixture").unwrap();
        let items = items(&directory).unwrap();
        assert_eq!(items.len(), 1);
        assert_eq!(items[0]["resolution"], "512x768");
        assert_eq!(items[0]["prompt"], "旧图片");
        assert!(delete(&directory, "../outside").is_err());
        let selected = image_path(&directory, &id).unwrap();
        std::fs::remove_file(&selected).unwrap();
        std::fs::create_dir(&selected).unwrap();
        assert!(delete(&directory, &id).is_err());
        let job: String = db.query_row("SELECT data FROM jobs", [], |row| row.get(0)).unwrap();
        assert_eq!(serde_json::from_str::<Value>(&job).unwrap()["images"].as_array().unwrap().len(), 2);
        std::fs::remove_dir(&selected).unwrap();
        std::fs::write(&selected, b"fixture").unwrap();
        delete(&directory, &id).unwrap();
        assert!(self::items(&directory).unwrap().is_empty());
        let count: i64 = db.query_row("SELECT COUNT(*) FROM images", [], |row| row.get(0)).unwrap();
        assert_eq!(count, 1);
        let job: String = db.query_row("SELECT data FROM jobs", [], |row| row.get(0)).unwrap();
        let job: Value = serde_json::from_str(&job).unwrap();
        assert_eq!(job["images"].as_array().unwrap().len(), 1);
        assert_eq!(job["references"][0]["name"], "原参考图");
        drop(db);
        std::fs::remove_dir_all(directory).unwrap();
    }
}
