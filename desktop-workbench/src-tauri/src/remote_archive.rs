use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{fs, io::{Read, Write}, path::Path, time::Duration};

fn valid_header(bytes: &[u8], image: bool) -> bool {
    if image { bytes.starts_with(b"\x89PNG\r\n\x1a\n") || bytes.starts_with(b"\xff\xd8\xff") || (bytes.starts_with(b"RIFF") && bytes.get(8..12)==Some(b"WEBP")) }
    else { bytes.get(4..8)==Some(b"ftyp") }
}

pub(super) fn media_response(mut url:url::Url)->Result<ureq::Response,String>{
    let agent=ureq::AgentBuilder::new().redirects(0).timeout_connect(Duration::from_secs(10)).timeout_read(Duration::from_secs(120)).build();
    for _ in 0..4 {
        let response=match agent.get(url.as_str()).call() {
            Ok(response)=>response,
            Err(ureq::Error::Status(404|410,_))=>return Err("节点成片已不存在".into()),
            Err(_)=>return Err("节点作品连接失败，连接恢复后可重试".into()),
        };
        if response.status()==200{return Ok(response);}
        if !matches!(response.status(),301|302|303|307|308){return Err("节点返回了无效的媒体响应".into());}
        let next=url.join(response.header("Location").ok_or("节点媒体跳转缺少地址")?).map_err(|_|"节点媒体跳转地址无效")?;
        if !matches!(next.scheme(),"http"|"https")||next.host_str().is_none()||!next.username().is_empty()||next.password().is_some()
            ||next.query().is_some()||next.fragment().is_some()||(url.scheme()=="https"&&next.scheme()!="https")
            || !(next.path().starts_with("/outputs/")||next.path().starts_with("/api/image-studio/images/")||next.path().starts_with("/api/cluster/image/")||next.path().starts_with("/api/lan/works/")){
            return Err("节点媒体跳转地址不受支持".into());
        }
        url=next;
    }
    Err("节点媒体跳转次数过多".into())
}

fn archive_filename(base: &str, output: &str, key: &str, image: bool) -> String {
    let digest = format!("{:x}", Sha256::digest(format!("{base}\n{key}\n{output}").as_bytes()));
    format!("node-{}.{}", &digest[..32], if image {"png"} else {"mp4"})
}

fn archived_media_exists(path: &Path, image: bool) -> bool {
    let mut header = [0u8; 12];
    fs::File::open(path).and_then(|mut file| file.read_exact(&mut header)).is_ok()
        && valid_header(&header, image)
}

// 在当前安装目录重建旧版本已登记的归档，作品库、播放器和超分共用同一文件。
pub(super) fn restore_archive(root: &Path, record: &mut Value, receipt: &Value, image: bool) {
    if record["archivedDeleted"] == true { return; }
    let Some(old) = record["localPath"].as_str() else { return };
    let Some(name) = Path::new(old).file_name().or_else(|| record["filename"].as_str().and_then(|s| Path::new(s).file_name())) else { return };
    let target = root.join("outputs/web").join(name);
    let sources = [record["downloadPath"].as_str(), Some(old)];
    let usable = archived_media_exists(&target, image) || sources.into_iter().flatten().any(|source| {
        let source = Path::new(source);
        if target.exists() || !archived_media_exists(source, image) { return false; }
        let directory = root.join("outputs/web");
        if fs::create_dir_all(&directory).is_err() { return false; }
        let temp = directory.join(format!("{}.recover", uuid::Uuid::new_v4()));
        let copied = fs::copy(source, &temp).is_ok()
            && (!receipt.is_object() || verify_transfer_copy(&temp, receipt).is_ok())
            && fs::rename(&temp, &target).is_ok();
        if !copied { let _ = fs::remove_file(&temp); }
        copied
    });
    if usable {
        record["localPath"] = json!(target);
        record["filename"] = json!(target.file_name().and_then(|part| part.to_str()));
        record["output_available"] = json!(true);
        record["mediaMissing"] = json!(false);
    } else {
        record["localPath"] = json!("");
        if record["remoteCleaned"] == true {
            record["output_available"] = json!(false);
            record["mediaMissing"] = json!(true);
        }
    }
}

pub(super) fn local_archive_filename(root: &Path, task: &Value, filename: &str) -> Result<String, String> {
    let directory = root.join("outputs/web");
    let expected = archive_filename(
        task["sourceBase"].as_str().unwrap_or_default(),
        task["output"].as_str().unwrap_or_default(),
        task["archiveKey"].as_str().unwrap_or_default(), false);
    for name in [expected.as_str(), task["filename"].as_str().unwrap_or_default(), filename] {
        if Path::new(name).file_name().and_then(|part| part.to_str()) == Some(name)
            && name.to_ascii_lowercase().ends_with(".mp4")
            && archived_media_exists(&directory.join(name), false) {
            return Ok(name.to_owned());
        }
    }
    Err("工作台的本机原片不存在，请重新同步原片".into())
}

#[cfg(test)]
fn archive(root: &Path, base: &str, output: &str, key: &str, image: bool) -> Result<String,String> {
    archive_from(root, base, base, output, key, image, false, None)
}

fn archive_from(root: &Path, base: &str, transfer_base: &str, output: &str, key: &str, image: bool, variant: bool, receipt: Option<&Value>) -> Result<String,String> {
    let (url, name) = super::node_work_url(transfer_base,output)?;
    let directory = root.join("outputs/web");
    fs::create_dir_all(&directory).map_err(|e|format!("创建本机作品目录失败：{e}"))?;
    let filename = archive_filename(base, output, key, image);
    let mut destination = directory.join(filename);
    let valid_copy = |path: &Path| archived_media_exists(path, image)
        && receipt.is_none_or(|expected| verify_transfer_copy(path, expected).is_ok());
    if valid_copy(&destination) { return Ok(destination.to_string_lossy().into()); }
    if variant {
        let stem = Path::new(&name).file_stem().and_then(|stem| stem.to_str()).unwrap_or_default();
        let suffix = super::video_names::dlss_source_stem(stem).map(|source| &stem[source.len()..]).unwrap_or("-2x");
        destination = destination.with_file_name(format!("{}{suffix}.mp4", destination.file_stem().unwrap().to_string_lossy()));
        if valid_copy(&destination) { return Ok(destination.to_string_lossy().into()); }
    }
    let response=media_response(url)?;
    let expected=response.header("Content-Length").and_then(|s|s.parse::<u64>().ok());
    let limit=if image {256*1024*1024} else {2*1024*1024*1024u64};
    if expected.is_some_and(|size|size>limit) {return Err("节点作品超过本机保存容量上限".into());}
    let temporary=destination.with_extension(format!("{}.download",uuid::Uuid::new_v4()));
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
        if let Some(expected) = receipt { verify_transfer_copy(&temporary, expected)?; }
        fs::rename(&temporary,&destination).map_err(|e|format!("完成本机作品保存失败：{e}"))?;
        Ok(())
    })();
    if result.is_err() {let _=fs::remove_file(&temporary);} result?;
    Ok(destination.to_string_lossy().into())
}

// 内部归档保持作品库可用；另按用户设置导出到下载目录。未设置时使用默认归档目录。
fn export_download(path: &Path, directory: &str) -> Result<String,String> {
    if directory.trim().is_empty() {return Ok(path.to_string_lossy().into());}
    let folder=std::path::PathBuf::from(directory);
    fs::create_dir_all(&folder).map_err(|e|format!("创建自动下载目录失败：{e}"))?;
    let filename=path.file_name().ok_or("自动下载文件名无效")?.to_string_lossy();
    let requested=folder.join(filename.as_ref());
    if requested==path {return Ok(requested.to_string_lossy().into());}
    // 相同成片重试不产生重复副本，也不覆盖目录内用户自己的文件。
    let digest=|p:&Path| -> Result<Vec<u8>,String> {
        let mut file=fs::File::open(p).map_err(|e|e.to_string())?;
        let mut hash=Sha256::new();let mut buffer=[0u8;64*1024];
        loop {let n=file.read(&mut buffer).map_err(|e|e.to_string())?;if n==0{break;}hash.update(&buffer[..n]);}
        Ok(hash.finalize().to_vec())
    };
    if requested.is_file() && digest(&requested)?==digest(path)? {return Ok(requested.to_string_lossy().into());}
    let destination=super::available_download_path(&folder,&filename);
    let temporary=destination.with_extension(format!("{}.auto-download",super::now_ms()));
    let result=(|| -> Result<(),String> {
        fs::copy(path,&temporary).map_err(|e|format!("自动保存到下载目录失败：{e}"))?;
        fs::OpenOptions::new().write(true).open(&temporary).and_then(|file|file.sync_all()).map_err(|e|format!("同步作品保存目录失败：{e}"))?;
        fs::rename(&temporary,&destination).map_err(|e|format!("完成自动下载失败：{e}"))?;Ok(())
    })();
    if result.is_err(){let _=fs::remove_file(&temporary);}result?;
    Ok(destination.to_string_lossy().into())
}

fn verify_transfer_copy(path: &Path, receipt: &Value) -> Result<(),String> {
    let mut file=fs::File::open(path).map_err(|error|format!("读取已保存作品失败：{error}"))?;
    let mut hash=Sha256::new();let mut bytes=0u64;let mut buffer=[0u8;1024*1024];
    loop {let count=file.read(&mut buffer).map_err(|error|error.to_string())?;if count==0{break;}bytes+=count as u64;hash.update(&buffer[..count]);}
    if receipt["size"].as_u64()!=Some(bytes)||receipt["sha256"].as_str()!=Some(format!("{:x}",hash.finalize()).as_str()) {
        return Err("本地作品未完整保存或与云端 SHA-256 不一致，云端文件保留".into());
    }
    Ok(())
}

fn finish_remote_transfer(base: &str, task: &mut Value, path: &Path, download: &Path, upscaled: bool) -> Result<bool,String> {
    let agent=ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(10)).timeout_read(Duration::from_secs(180)).build();
    let receipt_field=if upscaled{"upscaleTransferReceipt"}else{"remoteTransferReceipt"};
    let output=if upscaled{task["upscale"]["output"].clone()}else{task["output"].clone()};
    let kind=if upscaled{json!("video-variant")}else{task["kind"].clone()};
    let receipt=if task[receipt_field].is_object(){task[receipt_field].clone()}else{
        agent.post(&format!("{base}/api/lan/transfer/manifest"))
            .send_json(json!({"id":task["id"],"kind":kind,"output":output}))
            .map_err(|_|"云端下载确认接口暂不可用，作品已保存本机，云端暂未清理".to_string())?
            .into_json::<Value>().map_err(|error|error.to_string())?
    };
    verify_transfer_copy(path,&receipt)?;
    verify_transfer_copy(download,&receipt)?;
    task[receipt_field]=receipt.clone();
    // 收据与已保存路径先落盘；确认回包丢失时用原收据重试，不重复下载或误删新文件。
    super::state_store::upsert_workbench_task("remote-tasks".into(),task.clone())?;
    let confirmed:Value=agent.post(&format!("{base}/api/lan/transfer/confirm")).send_json(receipt)
        .map_err(|_|"作品已完整保存，等待云端确认清理".to_string())?
        .into_json().map_err(|error|error.to_string())?;
    if confirmed["deleted"]==true{return Ok(true);}
    if confirmed["retained"]==true{return Ok(false);}
    Err("云端尚未确认清理，作品已保存本机".into())
}

#[tauri::command]
pub async fn archive_node_upscale(base_url: String, work: Value) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let output = work["output"].as_str().ok_or("缺少超分作品地址")?;
        let id = work["id"].as_str().ok_or("缺少超分作品编号")?;
        archive_from(&super::project_root()?, &base_url, &base_url, output, id, false, true, Some(&work))
    }).await.map_err(|error| format!("本机超分作品保存失败：{error}"))?
}

#[tauri::command]
pub async fn archive_node_work(mut task: Value, transfer_base: Option<String>, settings: tauri::State<'_,super::SettingsState>) -> Result<Value,String> {
    let mut directory=settings.lock().map_err(|_|"无法读取工作台下载目录")?.download_directory.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let config=super::project_root()?.join("config/lan-collaboration.json");
        if config.is_file(){
            let value:Value=serde_json::from_slice(&fs::read(config).map_err(|error|error.to_string())?).map_err(|error|error.to_string())?;
            if let Some(path)=value["works_directory"].as_str().filter(|path|!path.is_empty()){directory=path.to_string();}
        }
        let base=task["sourceBase"].as_str().ok_or("缺少作品来源节点")?.to_string();
        let transfer_base = transfer_base.as_deref().unwrap_or(&base);
        let retained = task["retainRemote"] == true;
        let image = task["media_type"] == "image";
        let output=task["output"].as_str().ok_or("缺少作品路径")?.to_string();
        let key=task["archiveKey"].as_str().filter(|s|!s.is_empty() && s.len()<2048).ok_or("作品编号无效")?.to_owned();
        let root = super::project_root()?;
        let path = if !image && !task["localPath"].is_null() {
            match local_archive_filename(&root, &task, "") {
                Ok(name) => root.join("outputs/web").join(name).to_string_lossy().into_owned(),
                Err(_) => archive_from(&root, &base, transfer_base, &output, &key, image, false, None)?,
            }
        } else {
            archive_from(&root, &base, transfer_base, &output, &key, image, false, None)?
        };
        task["filename"]=json!(Path::new(&path).file_name().unwrap().to_string_lossy());
        task["localPath"]=json!(path); task["output_available"]=json!(true);
        task["archiveError"]=json!(""); task["offline"]=json!(true);
        // 原片入库后即可本机使用，导出目录和后续超分文件分别处理。
        super::state_store::upsert_workbench_task("remote-tasks".into(),task.clone())?;
        let download = if retained {
            export_download(Path::new(&path),&directory).unwrap_or_else(|_| path.clone())
        } else {
            export_download(Path::new(&path),&directory)?
        };
        task["downloadPath"]=json!(download);
        task["remoteCleanupPending"]=json!(!retained);
        task["remoteCleanupError"]=json!("");
        if !retained && matches!(task["upscale"]["status"].as_str(),Some("queued"|"running")) {
            task["remoteCleanupError"]=json!("原片已保存，等待自动超分完成后统一清理云端作品");
            return super::state_store::upsert_workbench_task("remote-tasks".into(),task);
        }
        if task["upscale"]["status"]=="done" {
            if let Some(output)=task["upscale"]["output"].as_str().map(str::to_owned) {
                let variant=archive_from(&root, &base, transfer_base, &output, &format!("{key}|upscale"), false, true, None)?;
                let exported = if retained {
                    export_download(Path::new(&variant),&directory).unwrap_or_else(|_| variant.clone())
                } else {
                    export_download(Path::new(&variant),&directory)?
                };
                task["upscale"]["localPath"]=json!(variant);task["upscale"]["downloadPath"]=json!(exported);
                task["upscale"]["localOutput"]=json!(output);
                if task["upscale"]["filename"].is_null(){task["upscale"]["filename"]=json!(super::node_work_url(&base,&output)?.1);}
                if !retained {
                    if let Err(error)=finish_remote_transfer(&base,&mut task,Path::new(&variant),Path::new(&exported),true) {
                        task["remoteCleanupError"]=json!(error);
                        return super::state_store::upsert_workbench_task("remote-tasks".into(),task);
                    }
                }
            }
        }
        if retained {
            return super::state_store::upsert_workbench_task("remote-tasks".into(),task);
        }
        match finish_remote_transfer(&base,&mut task,Path::new(&path),Path::new(&download),false) {
            Ok(deleted)=>{task["remoteCleaned"]=json!(deleted);task["remoteCleanupPending"]=json!(false);task["remoteCleanupError"]=json!("");}
            Err(error)=>{task["remoteCleanupError"]=json!(error);}
        }
        super::state_store::upsert_workbench_task("remote-tasks".into(),task)
    }).await.map_err(|e|format!("本机归档任务异常：{e}"))?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restore_export_after_upgrade_checks_receipt_and_respects_deletion() {
        let folder = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        fs::create_dir_all(&folder).unwrap();
        let export = folder.join("export.mp4");
        let bytes = include_bytes!("../../../tests/fixtures/mock-upstream-video.mp4");
        fs::write(&export, bytes).unwrap();
        let receipt = json!({"size":bytes.len(),"sha256":format!("{:x}",Sha256::digest(bytes))});
        let old = json!({"localPath":"retired/node-original.mp4","downloadPath":export,"remoteCleaned":true});
        let target = folder.join("outputs/web/node-original.mp4");
        let mut deleted = old.clone();
        deleted["archivedDeleted"] = json!(true);
        restore_archive(&folder, &mut deleted, &receipt, false);
        assert!(!target.exists());
        let mut row = old.clone();
        restore_archive(&folder, &mut row, &json!({"size":bytes.len(),"sha256":"mismatch"}), false);
        assert_eq!(row["localPath"], "");
        assert_eq!(row["output_available"], false);
        assert!(!target.exists());
        let mut row = old;
        restore_archive(&folder, &mut row, &receipt, false);
        assert_eq!(Path::new(row["localPath"].as_str().unwrap()), target);
        assert_eq!(fs::read(&target).unwrap(), bytes);
        fs::remove_file(&export).unwrap();
        restore_archive(&folder, &mut row, &receipt, false);
        assert_eq!(row["output_available"], true);
        fs::remove_dir_all(folder).unwrap();
    }
    #[test]
    fn archived_video_uses_current_installation_instead_of_retired_share() {
        let root=std::env::temp_dir().join(format!("minimax-local-video-{}", super::super::now_ms()));
        let directory=root.join("outputs/web");
        fs::create_dir_all(&directory).unwrap();
        let base="http://offline.invalid";
        let key="http://offline.invalid|video|original";
        let output="/outputs/remote.mp4";
        let filename=archive_filename(base,output,key,false);
        let task=json!({"sourceBase":base,"archiveKey":key,"output":output,
            "localPath":r"Y:\old\remote.mp4","filename":"retired.mp4"});
        fs::write(directory.join(&filename),b"\0\0\0\x18ftypisom-video").unwrap();
        fs::write(directory.join("retired.mp4"),b"\0\0\0\x18ftypisom-decoy").unwrap();
        assert_eq!(local_archive_filename(&root,&task,"retired.mp4").unwrap(),filename);
        assert!(local_archive_filename(&root,&Value::Null,"missing.mp4").is_err());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn transfer_confirmation_requires_full_local_and_exported_copies() {
        let root=std::env::temp_dir().join(format!("minimax-transfer-{}",super::super::now_ms()));
        fs::create_dir_all(&root).unwrap();
        let path=root.join("local.mp4");let exported=root.join("exported.mp4");
        let content=b"\0\0\0\x18ftypisom-transfer";
        let receipt=json!({"size":content.len(),"sha256":format!("{:x}",Sha256::digest(content))});
        fs::write(&path,content).unwrap();fs::write(&exported,content).unwrap();
        assert!(verify_transfer_copy(&path,&receipt).is_ok());
        assert!(verify_transfer_copy(&exported,&receipt).is_ok());
        fs::write(&exported,&content[..8]).unwrap();
        assert!(verify_transfer_copy(&exported,&receipt).is_err());
        fs::write(&exported,b"wrong bytes same size!!!").unwrap();
        assert!(verify_transfer_copy(&exported,&receipt).is_err());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn follows_cluster_media_redirect_and_preserves_encoded_filename() {
        use std::net::TcpListener;
        let target=TcpListener::bind("127.0.0.1:0").unwrap();let target_address=target.local_addr().unwrap();
        let target_thread=std::thread::spawn(move ||{
            let (mut stream,_)=target.accept().unwrap();let mut buffer=[0u8;4096];let n=stream.read(&mut buffer).unwrap();
            assert!(String::from_utf8_lossy(&buffer[..n]).starts_with("GET /outputs/%E4%B8%AD%E6%96%87.mp4 "));
            let body=b"\0\0\0\x18ftypisom-video";
            write!(stream,"HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",body.len()).unwrap();stream.write_all(body).unwrap();
        });
        let gateway=TcpListener::bind("127.0.0.1:0").unwrap();let base=format!("http://{}",gateway.local_addr().unwrap());
        let thread=std::thread::spawn(move ||{
            let (mut stream,_)=gateway.accept().unwrap();let mut buffer=[0u8;4096];let _=stream.read(&mut buffer);
            write!(stream,"HTTP/1.1 307 Temporary Redirect\r\nLocation: http://{}/outputs/%E4%B8%AD%E6%96%87.mp4\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",target_address).unwrap();
        });
        let root=std::env::temp_dir().join(format!("minimax-pool-redirect-{}",super::super::now_ms()));
        let result=archive(&root,&base,"/outputs/cluster-B--%E4%B8%AD%E6%96%87.mp4","redirect-test",false).unwrap();
        assert_eq!(fs::read(result).unwrap(),b"\0\0\0\x18ftypisom-video");thread.join().unwrap();target_thread.join().unwrap();
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn rejects_redirects_to_nonmedia_or_credentials() {
        use std::net::TcpListener;
        for location in ["http://127.0.0.1/api/config","http://user:secret@127.0.0.1/outputs/a.mp4","file:///outputs/a.mp4"] {
            let server=TcpListener::bind("127.0.0.1:0").unwrap();let base=format!("http://{}/outputs/clip.mp4",server.local_addr().unwrap());
            let handle=std::thread::spawn(move ||{
                let (mut stream,_)=server.accept().unwrap();let mut buffer=[0u8;4096];let _=stream.read(&mut buffer);
                write!(stream,"HTTP/1.1 307 Temporary Redirect\r\nLocation: {location}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n").unwrap();
            });
            assert!(media_response(url::Url::parse(&base).unwrap()).is_err());handle.join().unwrap();
        }
    }
    #[test]
    fn automatic_download_honors_directory_and_preserves_existing_files() {
        let root=std::env::temp_dir().join(format!("minimax-auto-export-{}",super::super::now_ms()));
        fs::create_dir_all(root.join("internal")).unwrap();let source=root.join("internal/node-fixture.mp4");
        fs::write(&source,b"\0\0\0\x18ftypisom-video").unwrap();
        assert_eq!(export_download(&source,"").unwrap(),source.to_string_lossy());
        let folder=root.join("downloads");let saved=export_download(&source,&folder.to_string_lossy()).unwrap();
        assert_eq!(fs::read(&saved).unwrap(),fs::read(&source).unwrap());
        assert_eq!(export_download(&source,&folder.to_string_lossy()).unwrap(),saved);
        fs::write(&saved,b"user file").unwrap();let another=export_download(&source,&folder.to_string_lossy()).unwrap();
        assert_ne!(saved,another);assert_eq!(fs::read(&saved).unwrap(),b"user file");
        assert_eq!(fs::read(&another).unwrap(),fs::read(&source).unwrap());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    #[ignore = "显式传入隔离目录与已有节点成片，仅验证真实下载，不提交生成"]
    fn live_node_download_to_configured_directory() {
        let spec=std::env::var("MINIMAX_LIVE_NODE_DOWNLOAD_SPEC").expect("缺少隔离验收清单");
        let input:Value=serde_json::from_str(&fs::read_to_string(spec).unwrap()).unwrap();
        let root=std::path::PathBuf::from(input["root"].as_str().unwrap());
        let internal=archive(&root,input["base"].as_str().unwrap(),input["output"].as_str().unwrap(),input["archiveKey"].as_str().unwrap(),false).unwrap();
        let folder=root.join("configured-downloads");let download=export_download(Path::new(&internal),&folder.to_string_lossy()).unwrap();
        assert!(Path::new(&download).starts_with(&folder));
        assert_eq!(fs::read(&internal).unwrap(),fs::read(&download).unwrap());
        let report=json!({"localPath":internal,"downloadPath":download,"bytes":fs::metadata(&download).unwrap().len(),"native_rust_download":true,"real_cloud_media":true});
        fs::write(root.join("verification.json"),serde_json::to_vec_pretty(&report).unwrap()).unwrap();
    }
    #[test]
    fn rejects_invalid_media_and_validates_source_paths() {
        assert!(!valid_header(b"<html>error</html>",false));
        assert!(valid_header(b"\0\0\0\x18ftypisom",false));
        assert!(valid_header(b"\x89PNG\r\n\x1a\nxxxx",true));
        assert!(super::super::node_work_url("http://example.com","/outputs/../secret").is_err());
    }
    #[test]
    fn delivered_upscale_retries_corrupt_cache_before_returning_success() {
        let server = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", server.local_addr().unwrap());
        let root = std::env::temp_dir().join(uuid::Uuid::new_v4().to_string());
        let movie = include_bytes!("../../../tests/fixtures/mock-upstream-video.mp4");
        let work = json!({"size":movie.len(), "sha256":format!("{:x}",Sha256::digest(movie))});
        let fetch = || archive_from(&root, &base, &base, "/outputs/movie.mp4", "task", false, true, Some(&work));
        let handle = std::thread::spawn(move || {
            for body in [movie.as_slice(), b"0000ftypisom-invalid", movie.as_slice()] {
                let (mut stream, _) = server.accept().unwrap();
                let mut request = [0; 2048]; stream.read(&mut request).unwrap();
                write!(stream,"HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",body.len()).unwrap();
                stream.write_all(body).unwrap();
            }
        });
        let saved = fetch().unwrap();
        fs::write(&saved, b"0000ftypisom-stale").unwrap();
        assert!(fetch().is_err());
        assert_eq!(fs::read(&saved).unwrap(), b"0000ftypisom-stale");
        assert_eq!(fetch().unwrap(), saved);
        assert_eq!(fs::read(&saved).unwrap(), movie);
        handle.join().unwrap(); fs::remove_dir_all(root).unwrap();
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
    let mut task=super::state_store::remote_task(&archive_key);
    if task.is_null() { return Err("本机归档不存在".into()); }
    if let Some(filename)=task["filename"].as_str().filter(|v|v.starts_with("node-") && Path::new(v).file_name().and_then(|n|n.to_str())==Some(*v)) {
        let path=super::project_root()?.join("outputs/web").join(filename);
        if path.is_file(){fs::remove_file(path).map_err(|e|format!("删除本机归档失败：{e}"))?;}
    }
    task["localPath"]=json!("");task["filename"]=json!("");task["archivedDeleted"]=json!(true);
    super::state_store::upsert_workbench_task("remote-tasks".into(),task)?;Ok(())
}
