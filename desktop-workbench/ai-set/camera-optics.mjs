// 全画幅24mm感光面高度；焦点距离为沿摄影机光轴的距离（米）。
export const APERTURES=[.7,1,1.2,1.4,1.8,2,2.8,4,5.6,8,11,16,22,32,45,64];
export const FOCAL_LENGTHS=[8,12,14,16,18,21,24,25,28,32,35,40,50,65,75,85,100,135,180,200,250,300,400,600,800,1200];
export const OPTICS_DEFAULTS={dof:false,aperture:2.8,focusDistance:10,focusTarget:''};
export const focalToFov=mm=>2*Math.atan(12/mm)*180/Math.PI;
export const fovToFocal=fov=>12/Math.tan(fov*Math.PI/360);
export const optics=view=>({...OPTICS_DEFAULTS,...Object.fromEntries(Object.keys(OPTICS_DEFAULTS).filter(k=>view[k]!==undefined).map(k=>[k,view[k]]))});
export const hasOptics=v=>Object.keys(OPTICS_DEFAULTS).some(k=>v[k]!==undefined);
export function interpolateCamera(a,b,t){
  const view={position:a.position.map((v,i)=>v+(b.position[i]-v)*t),target:a.target.map((v,i)=>v+(b.target[i]-v)*t),fov:a.fov+(b.fov-a.fov)*t};
  if(hasOptics(a)||hasOptics(b)){const x=optics(a),y=optics(b);for(const k of Object.keys(OPTICS_DEFAULTS))view[k]=typeof x[k]==='number'?x[k]+(y[k]-x[k])*t:(t<1?x[k]:y[k]);}
  return view;
}
export function validateOptics(v,ensure,num,text){
  if(v.dof!==undefined)ensure(typeof v.dof==='boolean','景深开关无效');
  if(v.aperture!==undefined)num(v.aperture,.7,64,'光圈');
  if(v.focusDistance!==undefined)num(v.focusDistance,.01,1000000,'对焦距离');
  if(v.focusTarget!==undefined)text(v.focusTarget,'焦点跟随对象',100);
}
