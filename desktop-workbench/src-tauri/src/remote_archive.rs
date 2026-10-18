use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{fs, io::{Read, Write}, path::Path, time::Duration};

fn valid_header(bytes: &[u8], image: bool) -> bool {
    if image { bytes.starts_with(b"\x89PNG\r\n\x1a\n") || bytes.starts_with(b"\xff\xd8\xff") || (bytes.starts_with(b"RIFF") && bytes.get(8..12)==Some(b"WEBP")) }
    else { bytes.get(4..8)==Some(b"ftyp") }
}

fn archive(root: &Path, base: &str, output: &str, key: &str, image: bool) -> Result<String,String> {
    let (url, _) = super::node_work_url(base,output)?;
    let digest = format!("{:x}",Sha256::digest(format!("{base}\n{key}\n{output}").as_bytes()));
    let directory = root.join("outputs/web");
    fs::create_dir_all(&directory).map_err(|e|format!("创建本机作品目录失败：{e}"))?;
    let destination = directory.join(format!("node-{}.{}", &digest[..32],if image {"png"} else {"mp4"}));
    if destination.is_file() {
        let mut header=[0u8;12];
        if fs::File::open(&destination).and_then(|mut f|f.read_exact(&mut header)).is_ok() && valid_header(&header,image) {
            return Ok(destination.to_string_lossy().into());
        }
    }
    let agent=ureq::AgentBuilder::new().redirects(0).timeout_connect(Duration::from_secs(10)).timeout_read(Duration::from_secs(120)).build();
    let response=agent.get(url.as_str()).call().map_err(|_|"节点连接中断，作品尚未保存；连接恢复后将继续自动保存".to_string())?;
    let expected=response.header("Content-Length").and_then(|s|s.parse::<u64>().ok());
    let limit=if image {256*1024*1024} else {2*1024*1024*1024u64};
    if expected.is_some_and(|size|size>limit) {return Err("节点作品超过本机保存容量上限".into());}
    let temporary=destination.with_extension(format!("{}.download",super::now_ms()));
    let result=(|| -> Result<(),String> {
        let mut source=response.into_reader();
        let mut file=fs::File::create(&temporary).map_err(|e|format!("创建本机作品失败：{e}"))?;
        let mut size=0u64; let mut buffer=[0u8;64*1024]; let mut header=Vec::new();
        loop {
            let count=source.read(&mut buffer).map_err(|_|"节点作品下载中断，将在连接恢复后重试".to_string())?;
            if count==0 {break;}
            size+=count as u64; if size>limit {return Err("节点作品超过保存上限".into());}
            if header.len()<12 {header.extend_from_slice(&buffer[..count.min(12-header.len())]);}
            file.write_all(&buffer[..count]).map_err(|e|format!("写入本机作品失败：{e}"))?;
        }
        if expected.is_some_and(|length|length!=size) || !valid_header(&header,image) {return Err("节点返回的作品不完整或格式无效，未作为成片保存".into());}
        file.sync_all().map_err(|e|format!("保存本机作品失败：{e}"))?; drop(file);
        fs::rename(&temporary,&destination).map_err(|e|format!("完成本机作品保存失败：{e}"))?;
        Ok(())
    })();
    if result.is_err() {let _=fs::remove_file(&temporary);} result?;
    Ok(destination.to_string_lossy().into())
}

#[tauri::command]
pub async fn archive_node_work(mut task: Value) -> Result<Value,String> {
    tauri::async_runtime::spawn_blocking(move || {
        let base=task["sourceBase"].as_str().ok_or("缺少作品来源节点")?;
        let output=task["output"].as_str().ok_or("缺少作品路径")?;
        let key=task["archiveKey"].as_str().filter(|s|!s.is_empty() && s.len()<2048).ok_or("作品编号无效")?;
        let path=archive(&super::project_root()?,base,output,key,task["media_type"]=="image")?;
        task["filename"]=json!(Path::new(&path).file_name().unwrap().to_string_lossy());
        task["localPath"]=json!(path); task["output_available"]=json!(true);
        task["archiveError"]=json!(""); task["offline"]=json!(true);
        super::state_store::upsert_workbench_task("remote-tasks".into(),task)
    }).await.map_err(|e|format!("本机归档任务异常：{e}"))?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_invalid_media_and_validates_source_paths() {
        assert!(!valid_header(b"<html>error</html>",false));
        assert!(valid_header(b"\0\0\0\x18ftypisom",false));
        assert!(valid_header(b"\x89PNG\r\n\x1a\nxxxx",true));
        assert!(super::super::node_work_url("http://example.com","/outputs/../secret").is_err());
    }
    #[test]
    fn archives_atomically_reuses_file_and_separates_sources() {
        use std::net::TcpListener;
        let server=TcpListener::bind("127.0.0.1:0").unwrap();
        let base=format!("http://{}",server.local_addr().unwrap());
        let handle=std::thread::spawn(move || {
            for n in 0..2 {
                let (mut stream,_) = server.accept().unwrap();let mut buf=[0;2048];let _=stream.read(&mut buf);
                let body=if n==0 {b"\0\0\0\x18ftypisom".as_slice()} else {b"<html>wrong!".as_slice()};
                write!(stream,"HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",body.len()).unwrap();stream.write_all(body).unwrap();
            }
        });
        let root=std::env::temp_dir().join(format!("minimax-node-archive-{}",super::super::now_ms()));
        let first=archive(&root,&base,"/outputs/clip.mp4","task1",false).unwrap();
        assert_eq!(first,archive(&root,&base,"/outputs/clip.mp4","task1",false).unwrap());
        assert!(archive(&root,&base,"/outputs/clip.mp4","task2",false).is_err());
        handle.join().unwrap();
        assert_eq!(fs::read_dir(root.join("outputs/web")).unwrap().count(),1);
        fs::remove_dir_all(root).unwrap();
    }
}

#[tauri::command]
pub fn remote_archive_delete(archive_key: String) -> Result<(),String> {
    let state=super::state_store::restore_workbench_state();
    let mut task=state["remoteTasks"].as_array().and_then(|rows|rows.iter().find(|v|v["archiveKey"].as_str()==Some(&archive_key))).cloned().ok_or("本机归档不存在")?;
    if let Some(filename)=task["filename"].as_str().filter(|v|v.starts_with("node-") && Path::new(v).file_name().and_then(|n|n.to_str())==Some(*v)) {
        let path=super::project_root()?.join("outputs/web").join(filename);
        if path.is_file(){fs::remove_file(path).map_err(|e|format!("删除本机归档失败：{e}"))?;}
    }
    task["localPath"]=json!("");task["filename"]=json!("");task["archivedDeleted"]=json!(true);
    super::state_store::upsert_workbench_task("remote-tasks".into(),task)?;Ok(())
}
