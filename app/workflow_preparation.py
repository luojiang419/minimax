"""在生成任务中准备已核实的工作流资源；复用下载进程，不占用 GPU。"""
from pathlib import Path
import time

from .clone_depth_runtime import check_canceled
from .workflow_center import Center


def prepare_upscale_resources(root, settings, emit=lambda *_: None, canceled=lambda: False):
    """点击超分即准备所选引擎，手动资源管理与此入口共用下载任务。"""
    if settings.get('engine') == 'dlss':
        from .dlss5_runtime import prepare_runtime

        prepare_runtime(Path(root), emit=emit, canceled=canceled)
        return
    required = {
        'moody_fps': ('rife49', 'workflow-runtime'),
        'seedvr2': ('seed3fp8', 'seed-vae', 'moss-runtime'),
    }.get(settings.get('engine'))
    if not required:
        # 其他引擎沿用各自既有的模型/运行时准备入口。
        return
    center = Center(Path(root))
    resources = center.resources()
    pending = {}
    for id in required:
        check_canceled(canceled)
        item = resources.get(id)
        if item and item.get('ready'):
            continue
        if not item or not item.get('downloadable'):
            raise ValueError('超分资源没有已核实的下载来源，请导入已有文件：' + (item or {}).get('name', id))
        path = item['path'] if item.get('kind') in {'workflow-runtime', 'moss-runtime'} else str(center.download_target(item))
        pending[id] = {**{key: item.get(key) for key in ('sha256', 'bytes', 'version', 'kind')}, 'path': path}
    if pending:
        emit(0, '正在自动补齐所选超分方式的模型与运行环境')
        prepare_workflow_resources(root, pending, emit, canceled)
        emit(100, '超分资源已就绪，正在继续处理')


def prepare_workflow_resources(root, pending, emit, canceled):
    center = Center(Path(root))

    def validate(id, expected, resources):
        item = resources.get(id)
        if not item or any(item.get(key) != expected.get(key) for key in ('sha256', 'bytes', 'version', 'kind')):
            raise ValueError('工作流资源版本已变化，请重新提交任务：' + id)
        if item['ready']:
            if not item.get('path') or Path(item['path']).resolve() != Path(expected['path']).resolve():
                raise ValueError('工作流资源准备位置已变化，请重新提交任务：' + item['name'])
        else:
            target = item['path'] if item.get('kind') in {'workflow-runtime', 'moss-runtime'} else center.download_target(item)
            if Path(target).resolve() != Path(expected['path']).resolve():
                raise ValueError('工作流资源准备位置已变化，请重新提交任务：' + item['name'])
        return item

    resources = center.resources()
    # 完整检查快照后才启动下载；失败/中断的旧下载由本次提交恢复。
    for id, expected in pending.items():
        check_canceled(canceled)
        validate(id, expected, resources)
    for id in pending:
        check_canceled(canceled)
        center.start(id)
    completed = set()
    while True:
        check_canceled(canceled)
        resources = center.resources()
        total = downloaded = 0
        waiting = []
        for id, expected in pending.items():
            item = validate(id, expected, resources)
            task = item.get('task') or {}
            size = max(1, expected.get('bytes') or 1)
            total += size
            if item['ready']:
                if id not in completed:
                    for role in expected.get('component_roles', []):
                        center.check_component(item, expected['family'], role, expected.get('route'))
                    completed.add(id)
                downloaded += size
                continue
            if task.get('state') in {'failed', 'interrupted', 'paused', 'completed'}:
                raise ValueError(f'工作流资源准备失败：{item["name"]}；' + (task.get('error') or item['state']))
            downloaded += min(size, task.get('downloaded', 0))
            waiting.append(item)
        percent = min(100, int(downloaded * 100 / max(1, total)))
        if not waiting:
            emit(100, '工作流资源已就绪，正在继续生成')
            return
        item = waiting[0]
        task = item.get('task') or {}
        phase = '校验' if task.get('state') == 'verifying' else '下载'
        message = f'正在自动{phase}工作流资源（{len(completed)}/{len(pending)}）：{item["name"]}'
        if task.get('total'):
            message += f' · {task.get("downloaded", 0) / 1048576:.1f}/{task["total"] / 1048576:.1f} MB'
            if task.get('speed', 0) > 0:
                message += f' · {task["speed"] / 1048576:.1f} MB/s'
        if task.get('message'):
            message += ' · ' + task['message']
        elif task.get('error'):
            message += ' · ' + task['error']
        emit(percent, message)
        time.sleep(0.5)
