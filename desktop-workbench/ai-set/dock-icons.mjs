import environment from './third_party/phosphor-ai-set/environment.svg';
import scene from './third_party/phosphor-ai-set/scene.svg';
import actor from './third_party/phosphor-ai-set/actor.svg';
import scenes from './third_party/phosphor-ai-set/scenes.svg';
import shoot from './third_party/phosphor-ai-set/shoot.svg';
import assets from './third_party/phosphor-ai-set/assets.svg';
import timeline from './third_party/phosphor-ai-set/timeline.svg';
import collaboration from './third_party/phosphor-ai-set/collaboration.svg';

// 固定的 Phosphor Duotone 资源，随主脚本打包，离线可用。
const icons={environment,scene,actor,scenes,shoot,assets,timeline,collaboration};
export function dockIcon(mode){
  return `<span class="dock-icon" aria-hidden="true">${icons[mode].replace('<svg ','<svg focusable="false" ')}</span>`;
}
