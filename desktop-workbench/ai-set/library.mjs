import {newTerrain,sculptTerrain,seeded} from './world.mjs';
export const extraCatalog={
  office:['办公楼','建筑'],hospital:['医院','建筑'],station:['车站','建筑'],cafe:['咖啡馆','建筑'],barn:['谷仓','建筑'],church:['教堂','建筑'],castle:['城堡','建筑'],gate:['城门','建筑'],pagoda:['宝塔','建筑'],
  bridge:['桥梁','场景'],stairs:['阶梯','场景'],arch:['拱门','场景'],fence:['围栏','场景'],river:['河道','环境'],palm:['棕榈树','环境'],bush:['灌木','环境'],flowers:['花丛','环境'],grass:['草丛','环境'],
  fountain:['喷泉','道具'],statue:['雕像','道具'],barrel:['木桶','道具'],crate:['木箱','道具'],sign:['指示牌','道具'],umbrella:['遮阳伞','道具'],trash:['垃圾桶','道具'],hydrant:['消防栓','道具'],traffic:['交通灯','道具'],flag:['旗帜','道具'],
  desk:['书桌','室内'],shelf:['书架','室内'],cabinet:['橱柜','室内'],screen:['屏风','室内'],piano:['钢琴','室内'],bath:['浴缸','室内'],kitchen:['厨房台面','室内'],plant:['盆栽','室内'],rug:['地毯','室内'],
  truck:['货车','交通'],bus:['公交车','交通'],bike:['自行车','交通'],train:['火车车厢','交通'],ship:['客轮','交通'],model:['导入的3D模型','模型']
};
const building={width:6,height:6,depth:6,floors:2};
export const extraDefaults={...Object.fromEntries(['office','hospital','station','cafe','barn','church','castle','gate','pagoda'].map(k=>[k,{...building}])),bridge:{width:5,height:2,depth:14},stairs:{width:4,height:3,depth:6},arch:{width:5,height:5,depth:.5},fence:{width:6,height:1.3,depth:.2},river:{width:6,depth:20},fountain:{width:4,height:2,depth:4}};
export const extendedTemplates={
  forest:'林间营地',island:'热带海岛',mountain:'山地公路',lake:'湖畔村落',desert:'沙漠绿洲',snow:'雪中村庄',park:'城市公园',harbour:'港口码头',viking:'峡湾聚落',mediterranean:'地中海白村',tokyo:'东京街口',newyork:'纽约街区',oldtown:'江南古镇',sect:'山中宗门',castle:'城堡广场',farm:'乡村农场',station:'车站站台',industrial:'工业仓储',cafe:'咖啡馆内景',office:'办公室内景',bedroom:'卧室内景',library:'图书馆内景',classroom:'教室内景',hospital:'诊室内景',kitchen:'厨房内景',theatre:'剧场舞台',interview:'访谈演播室',product:'商品摄影棚',rooftop:'天台',alley:'城市小巷',plaza:'市民广场',chase:'追逐街道'
};
export function extendTemplate(name,{fresh,make,base},seed=42){
  const p=fresh();p.name=extendedTemplates[name];const rand=seeded(seed),add=(k,x,z,params={},r=0,y=0)=>{const o=make(k,[x,y,z],params);o.rotation=r;p.objects.push(o);return o;};
  const people=(count=8)=>{for(let i=0;i<count;i++)add('person',(rand()-.5)*12,(rand()-.5)*18);};
  const trees=(kind='tree',count=30)=>{for(let i=0;i<count;i++)add(kind,(rand()-.5)*100,(rand()-.5)*100);};
  const indoor=['cafe','office','bedroom','library','classroom','hospital','kitchen','theatre','interview','product'].includes(name);
  if(indoor){add('floor',0,0,{width:18,depth:14});add('wall',0,-7,{width:18,height:4});add('wall',-9,0,{width:14,height:4},90);add('wall',9,0,{width:14,height:4},90);p.environment.hour=11;
    if(name==='cafe'){for(let i=0;i<6;i++){const x=(i%3-1)*4,z=Math.floor(i/3)*4-2;add('table',x,z);add('chair',x-1.5,z,{},90);add('chair',x+1.5,z,{},-90);}add('kitchen',0,-6);add('plant',7,-5);}
    if(name==='office'||name==='classroom'){for(let i=0;i<8;i++){const x=(i%4-1.5)*3.5,z=Math.floor(i/4)*4;add(name==='office'?'desk':'table',x,z);add('chair',x,z+1.2);}add('screen',0,-6);}
    if(name==='bedroom'){add('bed',-3,-3);add('cabinet',5,-5);add('rug',0,1);add('desk',5,2);add('chair',5,3.2);add('lamp',-6,-3);}
    if(name==='library'){for(let x=-6;x<=6;x+=3)for(let z of [-4,3])add('shelf',x,z);add('desk',0,-6);}
    if(name==='hospital'){add('bed',-4,0);add('desk',4,-3);add('chair',4,-1.5);add('cabinet',4,-6);add('screen',0,0);}
    if(name==='kitchen'){for(let x=-6;x<=6;x+=2)add('kitchen',x,-5);add('table',0,0);add('chair',-2,0,{},90);add('chair',2,0,{},-90);}
    if(name==='theatre'){add('floor',0,-4,{width:14,depth:5});for(let i=0;i<24;i++)add('chair',(i%8-3.5)*1.5,Math.floor(i/8)*2);add('piano',5,-4);}
    if(name==='interview'){add('sofa',-3,0,{},45);add('chair',3,0,{},-45);add('table',0,1);add('plant',-6,-4);add('screen',0,-6);}
    if(name==='product'){add('floor',0,0,{width:6,depth:5});add('table',0,-1);add('crate',0,-1,{},0,.9);}
    if(name!=='product')people(2);return p;
  }
  if(['tokyo','newyork','industrial','alley','chase','rooftop'].includes(name)){Object.assign(p,base('city',seed));p.name=extendedTemplates[name];if(name==='industrial')p.objects.forEach(o=>{if(o.kind==='tower'){o.kind='warehouse';o.params={width:7,height:5,depth:7,floors:1};}});if(name==='alley')p.objects.filter(o=>o.kind==='tower').forEach(o=>o.position[0]*=.6);if(name==='rooftop'){p.objects=[];add('floor',0,0,{width:26,depth:24});for(let x of [-13,13])add('wall',x,0,{width:24,height:1.2},90);for(let x of [-6,5])add('crate',x,-6);people(3);}if(name==='tokyo'){for(let i=0;i<8;i++)add('sign',(i%2?1:-1)*6,Math.floor(i/2)*8-12);add('bike',-5,0);}if(name==='newyork'){add('bus',0,8);add('traffic',5,0);}if(name==='chase'){people(8);p.events=[{id:'pursuit',name:'街头追逐',action:'run',actorId:p.objects.find(o=>o.kind==='person').id,target:[0,0,25],time:1,duration:8}];}return p;}
  if(['forest','island','mountain','lake','desert','snow','viking'].includes(name)){p.terrain=newTerrain(200);if(['mountain','island','viking'].includes(name))for(let i=0;i<8;i++)p.terrain=sculptTerrain(p.terrain,{x:(rand()-.5)*130,z:(rand()-.5)*130,radius:20+rand()*20,strength:3+rand()*6,mode:'raise'});
    if(name==='island'){p.terrain.waterLevel=.7;trees('palm',30);add('boat',35,20);add('house',-5,0);}
    if(name==='forest'){trees('pine',65);add('house',0,-8);add('bench',0,3);add('lamp',3,0);}
    if(name==='mountain'){add('road',0,0,{width:6,depth:80});add('car',0,3);trees('pine',24);}
    if(name==='lake'||name==='viking'){add('water',25,0,{width:35,depth:100});for(let i=0;i<7;i++)add('house',-8,i*9-25,{width:6,height:4,depth:6,floors:1});trees('pine',24);}
    if(name==='desert'){p.environment.ground='#d0b18b';add('water',8,0,{width:10,depth:15});for(let i=0;i<12;i++)add('palm',(rand()-.5)*25,(rand()-.5)*25);add('house',-12,0);}
    if(name==='snow'){p.environment.weather='snow';trees('pine',30);for(let i=0;i<5;i++)add('house',i*10-20,-10);}people(5);return p;
  }
  add('floor',0,0,{width:45,depth:45});
  if(name==='harbour'){add('water',22,0,{width:40,depth:80});add('ship',25,0);for(let z=-20;z<=20;z+=10){add('warehouse',-10,z,{width:12,height:6,depth:8,floors:1});add('crate',4,z);}add('truck',1,10);}
  if(name==='farm'){add('barn',-10,-10);add('house',12,-10);for(let i=0;i<12;i++)add('fence',i%6*6-15,Math.floor(i/6)*30-15);trees('tree',15);}
  if(name==='station'){add('station',0,-10,{width:18,height:6,depth:7,floors:1});add('road',0,8,{width:4,depth:70},90);for(let i=0;i<3;i++)add('train',i*10-10,8,{},90);add('bench',-5,-2);}
  if(name==='castle'){add('castle',0,-12,{width:20,height:13,depth:12,floors:3});add('gate',0,-2,{width:7,height:7,depth:3,floors:1});add('fountain',0,10);}
  if(name==='sect'){add('temple',0,-12,{width:12,height:6,depth:8});add('pagoda',-16,-5,{width:7,height:18,depth:7,floors:5});add('stairs',0,0,{width:8,height:4,depth:10});trees('pine',15);}
  if(name==='mediterranean'||name==='oldtown'){for(let i=0;i<10;i++)add('house',(i%2?1:-1)*(7+rand()*4),Math.floor(i/2)*9-20,{width:5,height:4+rand()*3,depth:6,floors:2});add(name==='oldtown'?'river':'road',0,0,name==='oldtown'?{width:6,depth:70}:{width:6,depth:70});if(name==='oldtown')add('bridge',0,4,{width:4,height:1,depth:12},90);}
  if(name==='park'||name==='plaza'){add('fountain',0,0);for(let i=0;i<8;i++){const a=i*Math.PI/4;add('bench',Math.cos(a)*10,Math.sin(a)*10,{},-i*45);add('tree',Math.cos(a)*17,Math.sin(a)*17);add('flowers',Math.cos(a)*5,Math.sin(a)*5);}}
  people(12);return p;
}
