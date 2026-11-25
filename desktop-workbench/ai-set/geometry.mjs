import * as THREE from '/static/vendor/js/three-0.160.0.module.js';
export function buildingShell(o,{w,h,d,group,material,box,palette}){
  if(o.outline){const shape=new THREE.Shape(o.outline.map(p=>new THREE.Vector2(p[0],-p[1]))),mesh=new THREE.Mesh(new THREE.ExtrudeGeometry(shape,{depth:h,bevelEnabled:false}),material(palette.body));mesh.rotation.x=-Math.PI/2;mesh.castShadow=mesh.receiveShadow=true;group.add(mesh);return;}
  box(0,0,0,w,.14,d);const defaults=[];defaults.push({side:'front',x:0,y:0,width:1.1,height:Math.min(2.2,h*.7)});
  const rows=Math.max(1,Math.min(14,o.params.floors||Math.floor(h/3)));
  for(const side of ['front','back','left','right']){const width=['front','back'].includes(side)?w:d;for(let row=0;row<rows;row++)for(let i=0;i<3;i++){const x=(i-1)*width*.27,y=(row+.38)*h/rows;if(side==='front'&&row===0&&i===1)continue;defaults.push({side,x,y,width:Math.min(.9,width/5),height:Math.min(1,h/rows*.45)});}}
  const openings=o.openings??defaults;
  for(const side of ['front','back','left','right']){const width=['front','back'].includes(side)?w:d,shape=new THREE.Shape();shape.moveTo(-width/2,0);shape.lineTo(width/2,0);shape.lineTo(width/2,h);shape.lineTo(-width/2,h);shape.closePath();
    for(const a of openings.filter(a=>a.side===side)){const left=Math.max(-width/2+.02,a.x-a.width/2),right=Math.min(width/2-.02,a.x+a.width/2),bottom=Math.max(.01,a.y),top=Math.min(h-.02,a.y+a.height);if(right<=left||top<=bottom)continue;const hole=new THREE.Path();hole.moveTo(left,bottom);hole.lineTo(left,top);hole.lineTo(right,top);hole.lineTo(right,bottom);hole.closePath();shape.holes.push(hole);}
    const mesh=new THREE.Mesh(new THREE.ExtrudeGeometry(shape,{depth:.16,bevelEnabled:false}),material(palette.body));if(side==='front')mesh.position.z=d/2;if(side==='back'){mesh.position.z=-d/2;mesh.rotation.y=Math.PI;}if(side==='left'){mesh.position.x=-w/2;mesh.rotation.y=-Math.PI/2;}if(side==='right'){mesh.position.x=w/2;mesh.rotation.y=Math.PI/2;}mesh.castShadow=mesh.receiveShadow=true;group.add(mesh);
  }
  if(!o.params.cutaway)box(0,h,0,w+.25,.18,d+.25,palette.dark);
}
export function extraGeometry(o,{group,box,cyl,sphere,add,palette,material,w,h,d}){
  const k=o.kind;
  if(['office','hospital','station','cafe','barn','church','castle','gate','pagoda'].includes(k)){
    if(k==='pagoda'){for(let i=0;i<Math.min(8,o.params.floors||4);i++){const y=i*h/(o.params.floors||4),f=1-i*.07;box(0,y,0,w*f,h/(o.params.floors||4),d*f);const roof=add(new THREE.ConeGeometry(Math.max(w,d)*f*.85,1.2,4),0,y+h/(o.params.floors||4),0,palette.dark);roof.rotation.y=Math.PI/4;}return true;}
    if(k==='gate'){box(-w*.36,0,0,w*.27,h,d);box(w*.36,0,0,w*.27,h,d);box(0,h*.7,0,w,h*.3,d);return true;}
    buildingShell(o,{w,h,d,group,material,box,palette});
    if(['cafe','station'].includes(k)){for(let x=-w/2;x<=w/2;x+=2)cyl(x,0,d/2+1,.08,.08,2.8,palette.wood);box(0,2.8,d/2+.6,w+1,.2,2,palette.wood);}
    if(k==='hospital'){box(0,h*.65,d/2+.22,1.2,.3,.1,'#d1a5a0');box(0,h*.65-.45,d/2+.24,.3,1.2,.1,'#d1a5a0');}
    if(k==='church'){cyl(0,h,-d/3,1.3,1.6,h*.7);cyl(0,h*1.7,-d/3,0,1.7,2,palette.dark);box(0,h*1.7+1.7,-d/3,.14,1.8,.14);box(0,h*1.7+2.6,-d/3,1.2,.14,.14);}
    if(k==='castle'){for(let x of [-1,1])for(let z of [-1,1]){cyl(x*w/2,0,z*d/2,1.6,1.8,h*1.3);for(let i=0;i<8;i++){const a=i*Math.PI/4;box(x*w/2+Math.cos(a)*1.6,h*1.3,z*d/2+Math.sin(a)*1.6,.45,.7,.45);}}}
    if(k==='barn'){const roof=add(new THREE.ConeGeometry(Math.hypot(w,d)*.6,2,4),0,h+1,0,palette.dark);roof.rotation.y=Math.PI/4;}return true;
  }
  if(k==='bridge'){for(let i=0;i<14;i++){const z=(i/13-.5)*d,y=Math.sin(i/13*Math.PI)*h;box(0,y,z,w,.2,d/13+.05);for(let side of [-1,1])box(side*w/2,y,z,.12,1.1,.12);}return true;}
  if(k==='stairs'){for(let i=0;i<10;i++)box(0,0,(i/10-.5)*d,w,h*(i+1)/10,d/10+.02);return true;}
  if(k==='arch'){box(-w/2+.3,0,0,.6,h-.5,d);box(w/2-.3,0,0,.6,h-.5,d);const arch=add(new THREE.TorusGeometry(w/2-.3,.3,8,24,Math.PI),0,h-w/2,0);return true;}
  if(k==='fence'){for(let i=0;i<=Math.ceil(w);i++)box(i/Math.ceil(w)*w-w/2,0,0,.1,h,.1,palette.wood);for(let y of [h*.3,h*.8])box(0,y,0,w,.1,.1,palette.wood);return true;}
  if(k==='river'){box(0,-.12,0,w,.08,d,'#8ab9ca');return true;}
  if(k==='palm'){cyl(0,0,0,.14,.3,5,palette.wood);for(let i=0;i<7;i++){const a=i*Math.PI*2/7,leaf=box(Math.cos(a),4.6,Math.sin(a),.35,.1,3,palette.green);leaf.rotation.set(.3,a,0);}return true;}
  if(k==='bush'||k==='flowers'||k==='grass'){for(let i=0;i<12;i++){const a=i*2.4,r=(i%4+1)*.3;if(k==='grass'){const blade=box(Math.cos(a)*r,0,Math.sin(a)*r,.04,.3+i%3*.12,.04,palette.green);blade.rotation.z=(i%3-1)*.2;}else{sphere(Math.cos(a)*r,.3,Math.sin(a)*r,k==='bush'?.55:.12,k==='bush'?palette.green:i%2?'#ded4bb':'#cfbac7');}}return true;}
  if(k==='fountain'){cyl(0,0,0,w/2,w/2,.5);cyl(0,.5,0,w/2-.2,w/2-.2,.05,'#8ebcca');cyl(0,.5,0,.2,.4,h);sphere(0,h+.6,0,.3,'#b7d7df');return true;}
  if(k==='statue'){box(0,0,0,1.2,1,1.2,palette.dark);cyl(0,1,0,.25,.3,.8);sphere(0,2,0,.3);return true;}
  if(k==='barrel'){cyl(0,0,0,.45,.45,1.2,palette.wood);for(let y of [.15,.9])cyl(0,y,0,.47,.47,.08,palette.dark);return true;}
  if(k==='crate'){box(0,0,0,1.2,1.2,1.2,palette.wood);for(let side of [-1,1])for(let y of [.1,.95])box(0,y,side*.61,1.25,.12,.06,palette.dark);return true;}
  if(k==='sign'||k==='traffic'||k==='flag'){cyl(0,0,0,.05,.06,k==='flag'?5:3,palette.dark);if(k==='flag')box(.8,3.6,0,1.6,1,.04,palette.wood);else if(k==='sign')box(0,2.1,0,1.8,.7,.1,palette.wood);else {box(0,2.3,0,.4,1,.3,palette.dark);for(let i=0;i<3;i++)sphere(0,2.5+i*.27,.2,.1,['#b56460','#d3c06f','#7da888'][i]);}return true;}
  if(k==='umbrella'){cyl(0,0,0,.035,.04,2.8,palette.wood);cyl(0,2.5,0,0,2,.6,palette.body,12);return true;}
  if(k==='trash'||k==='hydrant'){cyl(0,0,0,k==='trash'?.4:.16,k==='trash'?.35:.2,k==='trash'?1:.8,palette.dark);sphere(0,k==='trash'?1:.85,0,k==='trash'?.4:.2);return true;}
  if(k==='desk'||k==='kitchen'||k==='cabinet'){box(0,0,0,2,.9,k==='desk'?1:.7,palette.wood);if(k==='desk'){box(0,.91,-.3,.9,.55,.08,palette.dark);box(0,.91,.25,.9,.02,.2,palette.dark);}if(k==='kitchen'){for(let x of [-.55,.55])cyl(x,.92,0,.23,.23,.02,palette.dark);}if(k==='cabinet')for(let x of [-.5,.5])box(x,0,.37,.94,1,.04);return true;}
  if(k==='shelf'){box(-1,0,0,.12,2.4,.5,palette.wood);box(1,0,0,.12,2.4,.5,palette.wood);for(let i=0;i<5;i++){box(0,i*.5,0,2,.1,.5,palette.wood);for(let j=0;j<9;j++)box(-.8+j*.2,i*.5+.1,0,.14,.32,.32,j%2?palette.dark:palette.body);}return true;}
  if(k==='screen'){box(0,0,0,2.4,2,.1,palette.wood);for(let x of [-1,1])box(x,0,0,.1,.15,.8);return true;}
  if(k==='piano'){box(0,0,0,1.7,1.3,.8,palette.dark);box(0,.8,.65,1.65,.1,.5,'#f4f0e4');for(let x of [-.7,.7])box(x,0,.55,.1,.8,.1);for(let i=0;i<12;i++)box(-.7+i*.12,.9,.6,.04,.03,.22,palette.dark);return true;}
  if(k==='bath'){box(0,0,0,2,.5,1);box(0,.5,-.45,2,.3,.1);for(let x of [-.95,.95])box(x,.5,0,.1,.3,1);return true;}
  if(k==='plant'){cyl(0,0,0,.3,.23,.5,palette.wood);sphere(0,1,0,.6,palette.green);return true;}
  if(k==='rug'){box(0,.01,0,3,.015,2,palette.wood);return true;}
  if(['truck','bus','train'].includes(k)){const length=k==='bus'?9:k==='train'?9:6;box(0,.5,0,2.4,k==='truck'?2.5:2.3,length);box(0,1.5,length/2+.02,2,1,.03,palette.glass);for(let z=-length/2+.8;z<length/2;z+=1.5){if(k!=='truck'){for(let x of [-1,1])box(x*1.22,1.7,z,.04,.8,1,palette.glass);}for(let x of [-1,1]){const wheel=cyl(x*1.2,.2,z,.36,.36,.15,palette.dark);wheel.rotation.z=Math.PI/2;}}return true;}
  if(k==='bike'){for(let z of [-.7,.7]){const wheel=add(new THREE.TorusGeometry(.4,.045,8,20),0,.5,z,palette.dark);wheel.rotation.y=Math.PI/2;}box(0,.7,0,.08,.5,1.1,palette.wood);box(0,1.1,.6,.6,.06,.08,palette.dark);box(0,1.2,-.3,.4,.08,.3,palette.dark);return true;}
  if(k==='ship'){const hull=sphere(0,.4,0,1,palette.body);hull.scale.set(3,1.2,8);box(0,1.5,0,4,2,10);box(0,3.5,-1,3,1.8,6);for(let z=-4;z<=4;z+=1)for(let side of [-1,1])sphere(side*2.05,2.4,z,.25,palette.glass);return true;}
  return false;
}
export function lineGeometry(o,helpers){
  if(!o.path?.length)return false;const {group,box,cyl,palette}=helpers,width=o.params.width||1,height=o.params.height||2;
  for(let i=1;i<o.path.length;i++){const a=o.path[i-1],b=o.path[i],length=Math.hypot(b[0]-a[0],b[2]-a[2]);if(length<.01)continue;const segment=new THREE.Group(),x=(a[0]+b[0])/2-o.position[0],z=(a[2]+b[2])/2-o.position[2],y=(a[1]+b[1])/2-o.position[1];
    // 将沿Z的线段变换到世界端点，编辑保留所有控制点。
    const material=helpers.material(o.kind==='road'?palette.dark:o.kind==='river'?'#8ab9ca':palette.body),mesh=new THREE.Mesh(new THREE.BoxGeometry(width,o.kind==='wall'?height:.12,length),material);mesh.position.y=o.kind==='wall'?height/2:0;mesh.castShadow=mesh.receiveShadow=true;segment.add(mesh);segment.position.set(x,y,z);segment.rotation.y=Math.atan2(b[0]-a[0],b[2]-a[2]);group.add(segment);
    if(o.kind==='fence'){mesh.visible=false;for(let q=0;q<=Math.ceil(length);q++){const post=new THREE.Mesh(new THREE.BoxGeometry(.12,height,.12),material);post.position.set(0,height/2,q/Math.ceil(length)*length-length/2);segment.add(post);}for(let f of [.3,.8]){const rail=new THREE.Mesh(new THREE.BoxGeometry(.1,.1,length),material);rail.position.y=height*f;segment.add(rail);}}
  }return true;
}
