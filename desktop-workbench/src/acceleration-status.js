export function accelerationSaveFeedback(mode, status) {
  if (!status) {
    return { state: "已保存，待确认", message: "方案已保存；服务尚未返回状态，下次启动后确认实际生效模式。" };
  }
  if (status.acceleration_error) {
    return { state: "配置读取失败", message: status.acceleration_error };
  }
  const transition = backendTransition(status);
  if (transition) return {state: transition.title, message: transition.message};
  if (status.acceleration_mode !== mode) {
    return {
      state: "已保存但未生效",
      message: `方案已保存，但服务实际模式为 ${status.acceleration_mode || "未知"}。请检查启动环境变量或服务使用的配置目录；当前不能按所选 Turbo 方案生成。`
    };
  }
  if (!status.ready) {
    return { state: "已保存，待启动", message: "方案已保存，后端启动后会检查并自动加载所需模型。" };
  }
  if (!status.h3_nodes?.ok) {
    return { state: "依赖未就绪", message: `方案已保存，但生成依赖未就绪：${(status.h3_nodes?.missing || []).join("；") || "请检查后端节点"}` };
  }
  return {
    state: "已生效",
    message: mode.startsWith("turbo_")
      ? "Turbo 方案已生效，新提交任务将自动加载 Turbo LoRA 并使用 8 步；已排队任务保留提交时的方案。"
      : mode === 'vsa_4step'
        ? 'FastH3 VSA 四步方案已生效，仅支持文生音视频；首次提交会校验并准备专用模型。'
        : "方案已生效，将用于新提交任务；已排队任务保留提交时的方案。"
  };
}

export function backendTransition(status) {
  const start = status?.backend_start;
  if (!start) return null;
  if (start.state === 'failed') return {title:'后端启动失败', message:start.error || start.message};
  if (start.restarting || ['waiting_restart','restarting'].includes(start.state)) {
    return {title:start.state === 'waiting_restart' ? '等待切换加速方案' : 'ComfyUI 重启中',
      message:start.message || '正在重启后端以应用加速方案，请稍候'};
  }
  return null;
}
