// 只解释用户选取的Overpass JSON，不执行其中的文本。
export function osmObjects(data,origin,make){
  if(!data||!Array.isArray(data.elements)||data.elements.length>20000)throw new Error('需要有效的Overpass JSON');
  const nodes=new Map(data.elements.filter(e=>e.type==='node').map(n=>[n.id,n])),ways=data.elements.filter(e=>e.type==='way');let [lat,lon]=origin||[];
  if(!Number.isFinite(lat)||!Number.isFinite(lon)){const first=ways.find(w=>w.geometry?.length)?.geometry[0]||data.elements.find(n=>n.lat!==undefined);if(!first)throw new Error('文件没有坐标');lat=first.lat;lon=first.lon;}
  const convert=n=>[(n.lon-lon)*111320*Math.cos(lat*Math.PI/180),0,-(n.lat-lat)*111320],objects=[];
  for(const way of ways){const points=(way.geometry||way.nodes?.map(id=>nodes.get(id))||[]).filter(n=>Number.isFinite(n?.lat)&&Number.isFinite(n?.lon)).map(convert);if(points.length<2||points.some(p=>Math.abs(p[0])>1900||Math.abs(p[2])>1900))continue;const tags=way.tags||{};
    if(tags.building&&points.length>=3){const xs=points.map(p=>p[0]),zs=points.map(p=>p[2]),x=(Math.min(...xs)+Math.max(...xs))/2,z=(Math.min(...zs)+Math.max(...zs))/2,w=Math.max(.5,Math.max(...xs)-Math.min(...xs)),d=Math.max(.5,Math.max(...zs)-Math.min(...zs));if(w>100||d>100)continue;const levels=Math.max(1,Math.min(14,Number.parseInt(tags['building:levels'])||2)),height=Math.max(2,Math.min(100,Number.parseFloat(tags.height)||levels*3));const o=make('house',[x,0,z],{width:w,depth:d,height,floors:levels});o.name=String(tags.name||tags.building).slice(0,200);o.outline=points.map(p=>[p[0]-x,p[2]-z]);objects.push(o);}
    else if(tags.highway||tags.waterway){const kind=tags.waterway?'river':'road',width=tags.waterway?5:['motorway','trunk','primary'].includes(tags.highway)?12:['footway','path','steps'].includes(tags.highway)?2:6;const o=make(kind,[0,0,0],{width,depth:20});o.path=points.slice(0,200);o.name=String(tags.name||tags.highway||tags.waterway).slice(0,200);objects.push(o);}
    if(objects.length>=550)break;
  }
  if(!objects.length)throw new Error('区域中没有可导入的建筑或道路');return {objects,origin:[lat,lon],attribution:'© OpenStreetMap contributors · ODbL',license:'https://www.openstreetmap.org/copyright'};
}
