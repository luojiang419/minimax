use std::fs;
use std::path::Path;

fn watch_frontend(path: &Path) {
    let entries = fs::read_dir(path).unwrap_or_else(|error| {
        panic!("无法读取前端资源目录 {}: {error}", path.display())
    });
    for entry in entries {
        let entry = entry.expect("无法读取前端资源条目");
        let path = entry.path();
        if path.is_dir() {
            watch_frontend(&path);
        } else {
            println!("cargo:rerun-if-changed={}", path.display());
        }
    }
}

fn main() {
    // frontendDist is embedded in the Windows executable. Cargo otherwise does
    // not notice edits under ../src and can silently ship stale UI assets.
    let frontend = if std::env::var_os("CARGO_FEATURE_LITE").is_some() { "../lite-dist" } else { "../src" };
    watch_frontend(Path::new(frontend));
    tauri_build::build()
}
