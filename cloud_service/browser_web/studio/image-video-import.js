import {submissionBase} from './service-endpoint.js';

// 只恢复图片读取；整个批次成功后才交给素材选择器。
export async function readImageVideoFiles(ids, {source, endpoint, prepareLocal, fetchResource = fetch}) {
  const currentEndpoint = async () => {
    const current = await endpoint();
    return {...current, apiBase:submissionBase(source, current)};
  };
  let current;
  for (let attempt = 0; attempt < 2; attempt++) {
    current = await currentEndpoint();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 30000);
    try {
      const files = await Promise.all(ids.map(async id => {
        // 图库的 <img> 可能留下不含 CORS 头的缓存，不能直接复用为文件读取响应。
        const response = await fetchResource(`${current.apiBase}/api/image-studio/images/${id}/file`, {signal:controller.signal,cache:'no-store'});
        if (!response.ok) {
          const reason = response.status === 404 ? '来源图片不存在，请刷新图片列表后重新选择'
            : [401,403].includes(response.status) ? '无权读取来源图片，请检查图片服务连接权限'
            : `来源图片读取失败（状态码 ${response.status}），请检查图片服务`;
          const error = new Error(reason);
          error.permanent = ![502,503,504].includes(response.status);
          throw error;
        }
        return new File([await response.blob()], `qwen-${id}.png`, {type:'image/png'});
      }));
      await currentEndpoint();
      return files;
    } catch (error) {
      if (attempt || error.permanent || current.endpointMode !== 'local' || !prepareLocal) throw error;
    } finally {
      clearTimeout(timer);
      controller.abort();
    }
    // 恢复前再检查来源；节点/模式切换不能被当成本地端口迁移。
    await currentEndpoint();
    await prepareLocal(true);
  }
}
