use serde_json::{json,Value};
use sha2::{Digest,Sha256};
use std::fs::{self,File};
use std::io::{Read,Write};
use std::path::{Component,Path,PathBuf};
use std::time::Duration;

fn component(value:&str)->Result<&str,String>{
    if value.is_empty()||value.len()>500||value.ends_with('.')||value.ends_with(' ')||value.chars().any(|c|c<' '||"\\/:*?\"<>|".contains(c))||matches!(value,"."|".."){
        return Err("批次文件名无效".into());
    }
    let stem=value.split('.').next().unwrap_or("").to_ascii_uppercase();
    if matches!(stem.as_str(),"CON"|"PRN"|"AUX"|"NUL")||["COM","LPT"].iter().any(|p|stem.starts_with(p)&&stem.len()==4&&stem.as_bytes()[3].is_ascii_digit()){
        return Err("批次文件名使用了系统保留名称".into());
    }
    Ok(value)
}

fn relative(value:&str)->Result<PathBuf,String>{
    let path=Path::new(value);
    if path.components().any(|part|!matches!(part,Component::Normal(_))){return Err("批次文件路径无效".into());}
    for part in value.split('/'){component(part)?;}
    if !["图片/","视频/","文档/","提示词/"].iter().any(|prefix|value.starts_with(prefix)){return Err("批次文件不属于归档目录".into());}
    Ok(path.to_owned())
}

fn digest(path:&Path)->Result<String,String>{
    let mut file=File::open(path).map_err(|e|e.to_string())?;let mut hash=Sha256::new();let mut buffer=[0u8;65536];
    loop{let size=file.read(&mut buffer).map_err(|e|e.to_string())?;if size==0{break;}hash.update(&buffer[..size]);}
    Ok(format!("{:x}",hash.finalize()))
}

fn download(agent:&ureq::Agent,base:&str,id:&str,folder:&Path,path:&str,expected:Option<&str>)->Result<(),String>{
    let destination=folder.join(relative(path)?);
    if destination.is_file()&&expected.is_some_and(|sha|digest(&destination).ok().as_deref()==Some(sha)){return Ok(());}
    let mut url=url::Url::parse(&format!("{base}/api/batch-tasks/{id}/file")).map_err(|e|e.to_string())?;
    url.query_pairs_mut().append_pair("path",path);
    let response=agent.get(url.as_str()).call().map_err(|e|format!("下载批次文件失败：{e}"))?;
    if let Some(parent)=destination.parent(){fs::create_dir_all(parent).map_err(|e|e.to_string())?;if !parent.canonicalize().map_err(|e|e.to_string())?.starts_with(folder.canonicalize().map_err(|e|e.to_string())?){return Err("批次目录不能指向外部路径".into());}}
    let temporary=destination.with_file_name(format!("{}.download",destination.file_name().unwrap().to_string_lossy()));
    let mut reader=response.into_reader();let mut output=File::create(&temporary).map_err(|e|e.to_string())?;let mut buffer=[0u8;65536];let mut total=0u64;
    loop{let size=reader.read(&mut buffer).map_err(|e|e.to_string())?;if size==0{break;}total+=size as u64;if total>16*1024*1024*1024{return Err("单个批次文件超过16GB".into());}output.write_all(&buffer[..size]).map_err(|e|e.to_string())?;}
    output.sync_all().map_err(|e|e.to_string())?;drop(output);
    if let Some(sha)=expected{if digest(&temporary)?!=sha{let _=fs::remove_file(&temporary);return Err("批次文件 SHA256 校验失败".into());}}
    if destination.exists(){fs::remove_file(&destination).map_err(|e|e.to_string())?;}
    fs::rename(&temporary,&destination).map_err(|e|e.to_string())?;Ok(())
}

fn save_manifest(folder:&Path,batch:&Value,base:&str)->Result<(),String>{
    let mut value=batch.clone();value["remote_base"]=json!(base);value["local_directory"]=json!(folder.to_string_lossy());
    let target=folder.join("批次信息.json");let temporary=folder.join("批次信息.json.new");
    fs::write(&temporary,serde_json::to_vec_pretty(&value).map_err(|e|e.to_string())?).map_err(|e|e.to_string())?;
    if target.exists(){fs::remove_file(&target).map_err(|e|e.to_string())?;}
    fs::rename(temporary,target).map_err(|e|e.to_string())
}

fn synchronize(root:&Path,base:&str,id:&str)->Result<Value,String>{
    if id.len()!=36||!id.bytes().enumerate().all(|(i,c)|if [8,13,18,23].contains(&i){c==b'-'}else{c.is_ascii_hexdigit()}){return Err("批次编号无效".into());}
    let base=super::assistant_api::normalize_base(base)?;
    // normalize_base 为供应商补 /v1；节点接口仅接受根地址。
    let mut origin=url::Url::parse(&base).map_err(|_|"节点地址无效")?;origin.set_path("");
    let origin=origin.as_str().trim_end_matches('/');
    let agent=ureq::AgentBuilder::new().timeout_connect(Duration::from_secs(15)).timeout(Duration::from_secs(900)).build();
    let batch:Value=agent.get(&format!("{origin}/api/batch-tasks/{id}")).call().map_err(|e|e.to_string())?.into_json().map_err(|e|e.to_string())?;
    if batch["id"].as_str()!=Some(id){return Err("节点返回了不同批次".into());}
    let name=component(batch["folder"].as_str().ok_or("批次目录缺失")?)?;
    #[cfg(feature="lite")]
    let directory={
        let saved=fs::read(root.join("config/lan-collaboration.json")).ok().and_then(|bytes|serde_json::from_slice::<Value>(&bytes).ok());
        saved.as_ref().and_then(|value|value["works_directory"].as_str()).filter(|path|!path.is_empty())
            .map(PathBuf::from).unwrap_or_else(||root.join("outputs/web")).join("批量任务")
    };
    #[cfg(not(feature="lite"))]
    let directory=root.join("outputs").join("批量任务");
    fs::create_dir_all(&directory).map_err(|e|e.to_string())?;
    let mut folder=directory.join(name);
    if folder.exists(){
        let previous=fs::read(folder.join("批次信息.json")).ok().and_then(|b|serde_json::from_slice::<Value>(&b).ok());
        if previous.as_ref().and_then(|v|v["id"].as_str())!=Some(id){folder=directory.join(format!("{name}-node-{}",&id[..8]));}
    }
    if folder.exists(){
        let previous:Value=serde_json::from_slice(&fs::read(folder.join("批次信息.json")).map_err(|_|"目标目录已有其他文件，不能覆盖")?).map_err(|_|"目标目录已有其他文件，不能覆盖")?;
        if previous["id"].as_str()!=Some(id){return Err("本机批次目录已被其他任务使用".into());}
    }
    fs::create_dir_all(&folder).map_err(|e|e.to_string())?;
    if folder.canonicalize().map_err(|e|e.to_string())?.parent()!=Some(directory.canonicalize().map_err(|e|e.to_string())?.as_path()){return Err("批次目录不能指向外部路径".into());}
    for name in ["图片","视频","文档","提示词"]{fs::create_dir_all(folder.join(name)).map_err(|e|e.to_string())?;}
    save_manifest(&folder,&batch,origin)?;
    if let Some(files)=batch["archive_files"].as_array(){
        for file in files{
            download(&agent,origin,id,&folder,file["path"].as_str().ok_or("批次文件路径缺失")?,file["sha256"].as_str())?;
        }
        save_manifest(&folder,&batch,origin)?;
        return Ok(json!({"path":folder.to_string_lossy(),"batch_id":id}));
    }
    for asset in batch["assets"].as_array().ok_or("批次素材缺失")?{
        download(&agent,origin,id,&folder,asset["path"].as_str().ok_or("素材路径缺失")?,asset["sha256"].as_str())?;
    }
    if let Some(path)=batch["document_path"].as_str(){download(&agent,origin,id,&folder,path,None)?;}
    fs::write(folder.join("文档/需求原文.txt"),batch["document_text"].as_str().unwrap_or("")).map_err(|e|e.to_string())?;
    for item in batch["items"].as_array().ok_or("批次条目缺失")?{
        let label=component(item["label"].as_str().ok_or("需求编号缺失")?)?;
        fs::write(folder.join("提示词").join(format!("{label}-原始需求.txt")),item["prompt"].as_str().unwrap_or("")).map_err(|e|e.to_string())?;
        if let Some(prompt)=item["optimized"].as_str(){fs::write(folder.join("提示词").join(format!("{label}-优化提示词.txt")),prompt).map_err(|e|e.to_string())?;}
        if let Some(path)=item["artifacts"]["video"].as_str(){download(&agent,origin,id,&folder,path,item["artifacts"]["sha256"].as_str())?;}
    }
    save_manifest(&folder,&batch,origin)?;
    Ok(json!({"path":folder.to_string_lossy(),"batch_id":id}))
}

#[tauri::command]
pub async fn sync_batch_archive(base_url:String,batch_id:String)->Result<Value,String>{
    let root=super::project_root()?;
    tauri::async_runtime::spawn_blocking(move||synchronize(&root,&base_url,&batch_id)).await.map_err(|_|"批次保存任务异常结束".to_string())?
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn rejects_traversal_absolute_and_reserved_file_paths(){
        for value in ["../视频/a.mp4","/视频/a.mp4","C:/a.mp4","图片/../a","文档/CON.txt","文档/a\\b"]{assert!(relative(value).is_err(),"{value}");}
        assert!(relative("视频/01.mp4").is_ok());assert!(relative("文档/原始文件/需求.docx").is_ok());
    }
    #[test]
    fn saves_server_files_and_reuses_hash_verified_files(){
        use std::net::TcpListener;
        let listener=TcpListener::bind("127.0.0.1:0").unwrap();let base=format!("http://{}",listener.local_addr().unwrap());
        let id="11111111-2222-4333-8444-555555555555";
        let image_hash=format!("{:x}",Sha256::digest(b"image"));let video_hash=format!("{:x}",Sha256::digest(b"video"));
        let batch=json!({"id":id,"folder":"测试批次","document_text":"需求","assets":[{"id":"image","path":"图片/a.png","sha256":image_hash}],"items":[{"label":"1","prompt":"需求","optimized":"<Picture 1>","artifacts":{"video":"视频/1.mp4","sha256":video_hash}}]});
        let worker=std::thread::spawn(move||{
            for _ in 0..4{
                let(mut socket,_)=listener.accept().unwrap();let mut request=Vec::new();let mut buffer=[0u8;4096];
                while !request.windows(4).any(|w|w==b"\r\n\r\n"){let size=socket.read(&mut buffer).unwrap();if size==0{break;}request.extend_from_slice(&buffer[..size]);}
                let text=String::from_utf8_lossy(&request);let body=if text.contains("/file?"){if text.contains("a.png"){b"image".to_vec()}else{b"video".to_vec()}}else{serde_json::to_vec(&batch).unwrap()};
                write!(socket,"HTTP/1.1 200 OK\r\nContent-Length: {}\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n",body.len()).unwrap();socket.write_all(&body).unwrap();
            }
        });
        let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();let root=std::env::temp_dir().join(format!("minimax-batch-save-{stamp}"));
        let saved=synchronize(&root,&base,id).unwrap();let folder=PathBuf::from(saved["path"].as_str().unwrap());
        assert_eq!(fs::read(folder.join("视频/1.mp4")).unwrap(),b"video");assert!(folder.join("提示词/1-优化提示词.txt").is_file());
        synchronize(&root,&base,id).unwrap();worker.join().unwrap();
        assert!(root.starts_with(std::env::temp_dir())&&root.file_name().unwrap().to_string_lossy().starts_with("minimax-batch-save-"));fs::remove_dir_all(root).unwrap();
    }
}
