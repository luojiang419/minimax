import {waveAngle} from './world.mjs';
export function applyRigPose(g,pose,time,options={}){
  const {transition}=options;
  if(!transition||!g.userData.joints){setRigPose(g,pose,time,options);return;}
  const initialY=g.position.y;
  setRigPose(g,transition.from.pose,transition.from.animationTime??transition.time,transition.from);
  const fromY=g.position.y;
  const before=Object.values(g.userData.joints).map(joint=>[joint,joint.rotation.x,joint.rotation.y,joint.rotation.z]);
  g.position.y=initialY;
  setRigPose(g,pose,time,options);
  const {blend}=transition;
  g.position.y=fromY+(g.position.y-fromY)*blend;
  for(const [joint,x,y,z] of before)joint.rotation.set(x+(joint.rotation.x-x)*blend,y+(joint.rotation.y-y)*blend,z+(joint.rotation.z-z)*blend);
}

function setRigPose(g,pose,time,{moving=false,drawing=false,manual=false,jointPose={}}={}){
  const l=g.userData.limbs;if(!l)return;for(const x of Object.values(l))x.rotation.set(0,0,0);if(moving||['walk','run','dance'].includes(pose)){const swing=Math.sin(time*(pose==='run'?11:7))*(pose==='run'?.9:.55);l['arm-1'].rotation.x=swing;l.arm1.rotation.x=-swing;l['leg-1'].rotation.x=-swing;l.leg1.rotation.x=swing;}if(pose==='sit')l['leg-1'].rotation.x=l.leg1.rotation.x=-Math.PI/2;if(pose==='wave')l.arm1.rotation.z=waveAngle(time);const joints=g.userData.joints;if(joints){for(const name of ['head','torso','leftElbow','rightElbow','leftKnee','rightKnee'])joints[name]?.rotation.set(0,0,0);if(pose==='sit'){joints.leftKnee.rotation.x=joints.rightKnee.rotation.x=Math.PI/2;if(!drawing&&!manual)g.position.y-=.35;}if(pose==='point')l.arm1.rotation.x=-Math.PI/2;for(const [name,v]of Object.entries(jointPose))joints[name]?.rotation.fromArray(v);}
}
