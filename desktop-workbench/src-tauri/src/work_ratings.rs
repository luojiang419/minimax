use rusqlite::{params, Connection, OpenFlags};
use std::{collections::HashMap, path::Path};

pub fn snapshot(root: &Path) -> Result<HashMap<String, u8>, String> {
    let path = root.join("config/work-ratings.sqlite3");
    if !path.is_file() { return Ok(HashMap::new()); }
    let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY).map_err(|e| e.to_string())?;
    db.busy_timeout(std::time::Duration::from_secs(15)).map_err(|e| e.to_string())?;
    let mut statement = db.prepare("SELECT filename,rating FROM ratings").map_err(|e| e.to_string())?;
    let rows = statement.query_map([], |row| Ok((row.get::<_, String>(0)?, row.get::<_, u8>(1)?))).map_err(|e| e.to_string())?;
    rows.collect::<Result<HashMap<_, _>, _>>().map_err(|e| e.to_string())
}

pub fn save(root: &Path, names: &[String], rating: u8) -> Result<(), String> {
    if rating > 5 || names.is_empty() || names.len() > 10000 || names.iter().any(|n| n.is_empty() || n.contains(['/', '\\', '\0'])) {
        return Err("作品星级或文件名无效".into());
    }
    let directory = root.join("config");
    std::fs::create_dir_all(&directory).map_err(|e| e.to_string())?;
    let mut db = Connection::open(directory.join("work-ratings.sqlite3")).map_err(|e| e.to_string())?;
    db.busy_timeout(std::time::Duration::from_secs(15)).map_err(|e| e.to_string())?;
    let transaction = db.transaction().map_err(|e| e.to_string())?;
    transaction.execute("CREATE TABLE IF NOT EXISTS ratings (filename TEXT PRIMARY KEY, rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5))", []).map_err(|e| e.to_string())?;
    for name in names {
        if rating == 0 {
            transaction.execute("DELETE FROM ratings WHERE filename=?", [name]).map_err(|e| e.to_string())?;
        } else {
            transaction.execute("INSERT INTO ratings VALUES (?,?) ON CONFLICT(filename) DO UPDATE SET rating=excluded.rating", params![name, rating]).map_err(|e| e.to_string())?;
        }
    }
    transaction.commit().map_err(|e| e.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn native_cache_matches_web_schema_and_preserves_other_ratings() {
        let root = std::env::temp_dir().join(format!("minimax-ratings-{}", chrono::Utc::now().timestamp_nanos_opt().unwrap()));
        assert!(snapshot(&root).unwrap().is_empty());
        save(&root, &["a.mp4".into(), "b.png".into()], 5).unwrap();
        save(&root, &["a.mp4".into()], 2).unwrap();
        assert_eq!(snapshot(&root).unwrap().get("a.mp4"), Some(&2));
        assert_eq!(snapshot(&root).unwrap().get("b.png"), Some(&5));
        save(&root, &["a.mp4".into()], 0).unwrap();
        assert!(!snapshot(&root).unwrap().contains_key("a.mp4"));
        assert!(save(&root, &["../outside.mp4".into()], 4).is_err());
        let target = root.canonicalize().unwrap();
        assert!(target.starts_with(std::env::temp_dir().canonicalize().unwrap()));
        std::fs::remove_dir_all(target).unwrap();
    }
}
