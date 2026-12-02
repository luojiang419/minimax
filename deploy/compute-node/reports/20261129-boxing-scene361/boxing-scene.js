// 拳击场六镜头预演：基于任务360模型分镜，修正为已验证的片场SDK程序。
scene.project.name = '擂台逆转 · 30秒动作预演';
scene.project.objects = [];
scene.project.shots = [];
scene.project.scenes = [];
scene.project.events = [];
scene.project.script = [];
scene.duration(30);
scene.environment({hour:16,weather:'clear',ground:'#11151e',whitebox:false,shadows:true,fog:0.002,wind:0,exposure:1.15});
scene.project.settings={...(scene.project.settings||{}),resolution:'1280x720',burnSubtitles:true,pathsVisible:false,monitorCamera:'',cameraInterpolation:'smooth'};

const box=(size,position,color,extra={})=>({type:'box',size,position,color,...extra});
const cyl=(radius,height,position,color,rotation=[0,0,0])=>({type:'cylinder',radiusTop:radius,radiusBottom:radius,height,position,color,rotation});
const ring=[];
ring.push(box([8.4,.5,8.4],[0,.25,0],'#192c49',{support:true}));
ring.push(box([7.7,.045,7.7],[0,.5225,0],'#b7c5cc',{support:true}));
// 清晰可读的蓝白画布与中央徽记。
ring.push(box([2.4,.008,.07],[0,.55,0],'#263c60'));
ring.push(box([.07,.008,2.4],[0,.55,0],'#263c60'));
for(const x of [-3.8,3.8])for(const z of [-3.8,3.8]){
  const color=x<0?'#c82e43':'#2470b5';
  ring.push(cyl(.13,2.25,[x,1.55,z],color));
  for(const h of [.95,1.35,1.75])ring.push(box([.26,.25,.2],[x,h,z],color));
}
for(const h of [.95,1.35,1.75]){
  for(const z of [-3.8,3.8])ring.push(cyl(.025,7.6,[0,h,z],h===1.35?'#e8edf0':'#314467',[0,0,90]));
  for(const x of [-3.8,3.8])ring.push(cyl(.025,7.6,[x,h,0],h===1.35?'#e8edf0':'#314467',[90,0,0]));
}
scene.mesh('比赛擂台',{type:'group',children:ring},{id:'boxing-ring',position:[0,0,0]});
scene.mesh('室内地坪',{type:'box',size:[32,.1,30],color:'#131923',support:true},{id:'arena-floor',position:[0,-.08,0]});
// 台阶、看台、顶灯框架，保持机位移动范围无遮挡。
for(let i=0;i<3;i++)scene.mesh('擂台台阶'+i,{type:'box',size:[1.4,.17*(i+1),.5],color:'#384759',support:true},{id:'steps-'+i,position:[-4.5,.085*(i+1),-1.5+i*.45]});
for(const side of [-1,1]){
  for(let row=0;row<3;row++){
    const arena=[];
    arena.push(box([12,.25+.32*row,1.2],[0,(.25+.32*row)/2,side*(6+row*1.5)],'#252c3a'));
    for(let k=0;k<12;k++){
      const x=-5.5+k, y=.25+.32*row;
      arena.push(box([.4,.6,.25],[x,y+.52,side*(6+row*1.5)],['#394652','#43505e','#293646','#514c51'][k%4]));
      arena.push(cyl(.14,.25,[x,y+1.02,side*(6+row*1.5)],'#9a8c80'));
    }
    scene.mesh('观众席'+side+'-'+row,{type:'group',children:arena},{id:'stands-'+side+'-'+row,position:[0,0,0]});
  }
}
const rig=[];
for(const x of [-5,5]){
  rig.push(box([.15,7.5,.15],[x,3.75,-5],'#262e3a'));
  rig.push(box([.15,7.5,.15],[x,3.75,5],'#262e3a'));
  rig.push(box([.16,.16,10],[x,7.5,0],'#364151'));
}
for(const z of [-4,4]){
  rig.push(box([10,.16,.16],[0,7.5,z],'#364151'));
  for(const x of [-3,0,3])rig.push(box([.7,.09,.45],[x,7.35,z],'#f5ecd2'));
}
scene.mesh('竞技场灯架',{type:'group',children:rig},{id:'arena-lights',position:[0,0,0]});

const A=scene.add({id:'fighter-A',kind:'person',name:'A · 红方',position:[-1.4,.55,0],rotation:90,color:'#df3548',showName:true,scale:[1.08,1.08,1.08]});
const B=scene.add({id:'fighter-B',kind:'person',name:'B · 蓝方',position:[.1,.55,0],rotation:-90,color:'#267bc8',showName:true,scale:[1.08,1.08,1.08]});
const lerp=(a,b,t)=>a+(b-a)*t;
const clamp=t=>Math.max(0,Math.min(1,t));
const smooth=t=>{t=clamp(t);return t*t*(3-2*t);};
const vec=(a,b,t)=>a.map((x,i)=>lerp(x,b[i],t));
const pose=()=>({head:[0,0,0],torso:[0,0,0],leftArm:[-.5,0,.12],rightArm:[-.5,0,-.12],leftElbow:[-1.5,0,0],rightElbow:[-1.5,0,0],leftLeg:[0,0,0],rightLeg:[0,0,0],leftKnee:[0,0,0],rightKnee:[0,0,0]});
function aFrame(t){
  const p=pose();let position=[-1.4,.55,0],rotation=90,rotationX=0,rotationZ=0;
  if(t<5){
    const c=Math.sin(t*11),s=Math.sin(t*5.5);
    position=[-1.35-.13*t,.55+.035*Math.sin(t*11),.22*s];
    rotation=90+7*s;p.torso=[-.08,.1*s,.12*c];p.head=[.12,.08*s,.04*c];
    p.leftArm=[-.8+.1*c,0,.2];p.rightArm=[-.8-.1*c,0,-.2];
    p.leftElbow=[-1.7,0,0];p.rightElbow=[-1.7,0,0];
    p.leftLeg=[.2*s,0,0];p.rightLeg=[-.2*s,0,0];p.leftKnee=[.15,0,0];p.rightKnee=[.15,0,0];
  }else if(t<10){
    const u=(t-5)/5,angle=Math.PI+u*Math.PI*1.48,r=1.5-.15*u;
    position=[-.35+r*Math.cos(angle),.55+.055*Math.abs(Math.sin(t*16)),r*Math.sin(angle)];
    rotation=(Math.atan2(-Math.sin(angle),Math.cos(angle))*180/Math.PI);
    const run=Math.sin(t*16);p.torso=[-.17,0,0];p.leftArm=[-.5-.4*run,0,.14];p.rightArm=[-.5+.4*run,0,-.14];
    p.leftLeg=[.7*run,0,0];p.rightLeg=[-.7*run,0,0];p.leftKnee=[Math.max(0,-run)*.85,0,0];p.rightKnee=[Math.max(0,run)*.85,0,0];
  }else if(t<12){
    const u=smooth((t-10)/2),angle=Math.PI+Math.PI*1.48;
    position=vec([-.35+1.35*Math.cos(angle),.55,1.35*Math.sin(angle)],[-1.7,.48,-.3],u);
    rotation=lerp(-86,80,u);p.torso=[-.25,0,.05];p.head=[-.08,0,0];p.leftLeg=[-.2,0,0];p.rightLeg=[.2,0,0];p.leftKnee=[.35,0,0];p.rightKnee=[.35,0,0];
  }else if(t<13.2){
    const u=smooth((t-12)/1.2);position=vec([-1.7,.48,-.3],[-.38,.34,-.15],u);rotation=80;
    const run=Math.sin(t*20);p.torso=[-.4,0,0];p.leftLeg=[.9*run,0,0];p.rightLeg=[-.9*run,0,0];p.leftKnee=[.4,0,0];p.rightKnee=[.4,0,0];
  }else if(t<14.4){
    const u=smooth((t-13.2)/1.2);position=[-.38,.34,-.15];rotation=80+200*u;rotationZ=lerp(0,-9,u);
    p.torso=[-.45,0,0];p.leftLeg=[-.35,0,-1.25*Math.sin(u*Math.PI)];p.rightLeg=[-.25,0,.35];p.leftKnee=[1.25,0,0];p.rightKnee=[.5,0,0];
    p.leftArm=[-.65,0,.6];p.rightArm=[-.65,0,-.6];
  }else if(t<17){
    const u=smooth((t-14.4)/2.6);position=vec([-.38,.34,-.15],[.59,-.04,0],u);rotation=lerp(280,90,u);rotationZ=lerp(-9,0,u);
    p.torso=[lerp(-.45,.55,u),0,0];p.leftLeg=[lerp(-1,-2.1,u),0,.1];p.rightLeg=[lerp(-1,-2.1,u),0,-.1];p.leftKnee=[1.7,0,0];p.rightKnee=[1.7,0,0];
    p.leftArm=[-.85,0,.4];p.rightArm=[-.85,0,-.4];p.leftElbow=[0,0,0];p.rightElbow=[0,0,0];
  }else{
    const breath=Math.sin((t-17)*8),strain=Math.sin((t-17)*2.8);
    position=[.59-.008*strain,-.04+.006*breath,0];rotation=90;rotationZ=.4*strain;
    p.torso=[.55+.012*breath,0,0];p.head=[.12+.02*strain,0,0];
    p.leftLeg=[-2.1,0,.1];p.rightLeg=[-2.1,0,-.1];p.leftKnee=[1.7,0,0];p.rightKnee=[1.7,0,0];
    p.leftArm=[-.85+.008*strain,0,.4];p.rightArm=[-.85-.008*strain,0,-.4];p.leftElbow=[0,0,0];p.rightElbow=[0,0,0];
  }
  return {position,rotation,rotationX,rotationZ,pose:p};
}
function bFrame(t){
  const p=pose();let position=[.1,.55,0],rotation=-90,rotationX=0,rotationZ=0;
  if(t<5){
    const phase=t*11,jab=Math.max(0,Math.sin(phase)),cross=Math.max(0,Math.sin(phase+Math.PI));
    position=[.05-.13*t,.55+.025*Math.cos(phase),.08*Math.sin(t*5.5)];rotation=-90;
    p.torso=[-.12,.16*Math.sin(phase),0];p.head=[.04,0,0];
    p.leftArm=[-.55-.95*jab,0,.05];p.leftElbow=[-1.5+1.4*jab,0,0];
    p.rightArm=[-.55-.95*cross,0,-.05];p.rightElbow=[-1.5+1.4*cross,0,0];
    p.leftLeg=[-.2,0,0];p.rightLeg=[.2,0,0];p.leftKnee=[.2,0,0];p.rightKnee=[.15,0,0];
  }else if(t<10){
    const u=(t-5)/5,angle=Math.PI+u*Math.PI*1.48;
    position=[-.35+.24*Math.cos(angle),.55,.24*Math.sin(angle)];rotation=Math.atan2(Math.cos(angle),Math.sin(angle))*180/Math.PI;
    const foot=Math.sin(t*12);p.torso=[-.13,0,.08*Math.sin(t*6)];p.leftLeg=[.25*foot,0,0];p.rightLeg=[-.25*foot,0,0];
  }else if(t<13.55){
    const u=smooth((t-10)/3.55);position=vec([-.35,.55,0],[.4,.55,0],u);rotation=-90;p.torso=[-.15,0,0];
    p.leftArm=[-.85,0,.2];p.leftElbow=[-1.4,0,0];
  }else if(t<15.4){
    const u=smooth((t-13.55)/1.85);position=[.4+.55*u,.55+.27*u+.18*Math.sin(Math.PI*u),0];rotation=lerp(-90,90,u);rotationX=90*u;rotationZ=6*Math.sin(Math.PI*u);
    p.torso=[-.1*(1-u),0,0];p.leftArm=[-.7+.5*u,0,.6*u];p.rightArm=[-.7+.5*u,0,-.6*u];
    p.leftElbow=[-1.5+1.3*u,0,0];p.rightElbow=[-1.5+1.3*u,0,0];p.leftLeg=[-.45*Math.sin(Math.PI*u),0,0];p.rightLeg=[.4*Math.sin(Math.PI*u),0,0];p.leftKnee=[.8*Math.sin(Math.PI*u),0,0];p.rightKnee=[.7*Math.sin(Math.PI*u),0,0];
  }else{
    const u=smooth((t-15.4)/1.6),struggle=Math.sin(t*7);
    position=[.95,.82+.006*struggle,0];rotation=90;rotationX=90;rotationZ=.5*struggle;
    p.torso=[.025*struggle,0,0];p.head=[.14,0,.15*Math.sin(t*3)];
    p.leftArm=[-.1,0,.9];p.rightArm=[-.1,0,-.9];p.leftElbow=[0,0,0];p.rightElbow=[0,0,0];
    p.leftLeg=[-.06*struggle,0,.06];p.rightLeg=[.06*struggle,0,-.06];p.leftKnee=[.10+.05*struggle,0,0];p.rightKnee=[.10-.05*struggle,0,0];
  }
  return {position,rotation,rotationX,rotationZ,pose:p};
}
scene.animate(A,{start:0,end:30,frames:300},aFrame);
scene.animate(B,{start:0,end:30,frames:300},bFrame);

function camera(id,name,start,duration,views,handheld,prompt){
  const keys=views.map(v=>({time:v[0],interpolation:'smooth',value:{position:v[1],target:v[2],fov:v[3]}}));
  scene.shot({id,name,start,duration,trackId:'boxing-main',from:keys[0].value,to:keys[keys.length-1].value,keys,handheld,prompt});
}
camera('shot-01','01 · 重拳压制 / 肩后呼吸',0,5,[
  [0,[-4.3,2.6,2.8],[-.65,1.5,0],50],
  [1.7,[-4.0,2.4,2.6],[-1.0,1.45,0],49],
  [3.4,[-4.3,2.6,2.4],[-1.2,1.5,0],50],
  [5,[-4.7,2.4,2.7],[-1.35,1.45,0],49]
],.48,'B连续重拳压制，A格挡后退；低机位肩后跟拍，小幅呼吸式晃动，保持出拳可见。');
camera('shot-02','02 · 绕圈闪避 / 高空俯拍',5,5,[
  [0,[-.2,8.0,2.1],[-.35,.65,0],52],
  [2.5,[1.2,8.0,.8],[-.35,.65,0],52],
  [5,[.6,7.4,-1.4],[-.35,.65,0],50]
],.04,'高处俯拍清楚交代A绕B快速弧线闪避，保持红蓝身份与位置关系。');
camera('shot-03','03 · 突然拉近 / 反击蓄势',10,2,[
  [0,[.6,7.4,-1.4],[-.35,.65,0],50],
  [.35,[-3.0,2.5,-2.0],[-1.2,1.55,-.4],44],
  [1.1,[-2.8,2.1,-1.65],[-1.25,1.65,-.3],38],
  [2,[-2.6,2.0,-1.4],[-1.1,1.6,-.2],40]
],.28,'从高处急速下压推近A的蓄势，短促停顿后爆发；保留冲刺方向。');
camera('shot-04','04 · 冲刺扫腿 / 低位追击',12,3,[
  [0,[-2.9,1.55,2.4],[-.9,1.2,0],48],
  [1.2,[-1.5,1.2,2.0],[-.1,.95,0],47],
  [2.1,[-.2,1.0,2.2],[.6,.85,0],48],
  [3,[.65,1.05,2.6],[.9,.85,0],48]
],.4,'镜头低位横移追随A的冲刺与扫堂腿；B重心失衡倒地时跟随下摇，动作接触点清楚。');
camera('shot-05','05 · 锁住双脚 / 力量对抗',15,7,[
  [0,[-1.1,2.4,3.1],[1.0,1.0,0],48],
  [2,[-.6,2.2,2.9],[1.1,1.0,0],47],
  [4.5,[0,2.0,2.8],[1.2,1.0,0],48],
  [7,[.3,2.2,3.0],[1.25,1.0,0],48]
],.16,'A抓扣B两脚踝并下沉重心；贴近双手与脚踝，缓慢小弧环绕，身体持续发力起伏。');
camera('shot-06','06 · 僵持不下 / 拉开悬念',22,8,[
  [0,[1.0,1.6,2.8],[.8,.95,0],43],
  [3,[1.7,2.1,3.8],[.8,.9,0],45],
  [8,[3.1,4.8,5.1],[.7,.75,0],48]
],.12,'从红蓝双方锁脚对抗缓慢拉远升高，仍保留微弱呼吸感；不分胜负结束。');
scene.project.script=[
 {time:0,duration:5,who:'01',text:'B压制进攻 · A格挡后退'},
 {time:5,duration:5,who:'02',text:'A绕圈闪避 · 高处俯拍'},
 {time:10,duration:2,who:'03',text:'突然拉近 · 蓄势反击'},
 {time:12,duration:3,who:'04',text:'A冲刺扫腿 · B失衡倒地'},
 {time:15,duration:7,who:'05',text:'A锁住B双脚 · 发力压制'},
 {time:22,duration:8,who:'06',text:'双方僵持 · 悬念收尾'}
];
scene.expect({type:'color',id:A.id,value:'#df3548'});
scene.expect({type:'color',id:B.id,value:'#267bc8'});
scene.assert(scene.project.shots.length===6,'六个连续镜头');
scene.assert(scene.project.objects.length>=9,'完整擂台与角色');
scene.log('30秒擂台预演：红方A被压制→绕圈→急推近→扫倒蓝方B→锁双脚→僵持。');
