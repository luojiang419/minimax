use serde::{Deserialize,Serialize};
use std::collections::HashSet;

#[derive(Clone,Deserialize,Serialize,Debug,PartialEq)]
pub struct ComputeNode {
    pub address:String,
    pub sequence:u32,
    pub name:String,
    #[serde(default="enabled")]
    pub enabled:bool,
}
fn enabled()->bool {true}

pub fn normalize(mut nodes:Vec<ComputeNode>)->Result<Vec<ComputeNode>,String> {
    if nodes.len()>100 {return Err("最多配置 100 个算力节点".into());}
    let mut addresses=HashSet::new();let mut sequences=HashSet::new();
    for node in &mut nodes {
        let parsed=url::Url::parse(node.address.trim()).map_err(|_|"算力节点地址无效")?;
        if !matches!(parsed.scheme(),"http"|"https")||parsed.host_str().is_none()||!parsed.username().is_empty()
            ||parsed.password().is_some()||parsed.path()!="/"||parsed.query().is_some()||parsed.fragment().is_some() {
            return Err("算力节点地址无效".into());
        }
        node.address=parsed.origin().ascii_serialization();node.name=node.name.trim().to_string();
        if node.sequence==0||!sequences.insert(node.sequence)||!addresses.insert(node.address.clone()) {return Err("节点地址或编号重复".into());}
        if node.name.is_empty(){node.name=format!("N{:03}",node.sequence);}
        if node.name.chars().count()>60||node.name.chars().any(|c|c.is_control()){return Err("节点名称无效".into());}
    }
    Ok(nodes)
}

#[tauri::command]
pub fn set_compute_nodes(nodes:Vec<ComputeNode>,settings:tauri::State<super::SettingsState>)->Result<super::PanelSettings,String> {
    let nodes=normalize(nodes)?;
    super::update_settings(settings,|next|{
        if !nodes.iter().any(|n|n.address==next.compute_node_address&&n.enabled) {
            next.compute_node_address=nodes.iter().find(|n|n.enabled).map(|n|n.address.clone()).unwrap_or_default();
        }
        if nodes.iter().all(|n|!n.enabled){next.compute_node_enabled=Some(false);}
        next.compute_nodes=nodes;
        next.compute_nodes_configured=true;
    })
}

#[cfg(test)]
mod tests {
 use super::*;
 fn node(address:&str,sequence:u32)->ComputeNode{ComputeNode{address:address.into(),sequence,name:String::new(),enabled:true}}
 #[test]
 fn rejects_duplicate_and_credential_urls(){
  assert!(normalize(vec![node("https://node.example",1),node("https://node.example/",2)]).is_err());
  assert!(normalize(vec![node("https://user:secret@node.example",1)]).is_err());
  assert!(normalize(vec![node("https://node.example/api",1)]).is_err());
 }
 #[test]
 fn preserves_order_and_disabled_nodes(){
  let mut disabled=node("http://192.168.1.2:7890",2);disabled.enabled=false;
  let result=normalize(vec![node("https://node.example:8443",1),disabled]).unwrap();
  assert_eq!(result[0].address,"https://node.example:8443");assert_eq!(result[0].name,"N001");assert!(!result[1].enabled);
  let text=serde_json::to_string(&result).unwrap();assert_eq!(result,serde_json::from_str::<Vec<ComputeNode>>(&text).unwrap());
 }
}
