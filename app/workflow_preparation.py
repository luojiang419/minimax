"""在生成任务中准备已核实的工作流资源；复用下载进程，不占用 GPU。"""
from pathlib import Path
import time

from .clone_depth_runtime import check_canceled
from .workflow_center import Center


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
        if task.get('message'):
            message += ' · ' + task['message']
        emit(percent, message)
        time.sleep(0.5)
