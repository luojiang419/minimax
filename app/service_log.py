"""有界读取已知服务日志；Web 与手机共用，不接受任意文件路径。"""
from pathlib import Path


def service_log(directory: Path) -> str:
    paths = [directory / name for name in ('desktop-service-events.jsonl', 'python-process-events.jsonl',
                                           'control-panel-service.log', 'comfyui.log')]
    def modified(path):
        try:
            return path.stat().st_mtime
        except OSError:
            return 0
    paths.extend(sorted(directory.glob('web-fault-*.log'), key=modified, reverse=True)[:2])
    sections = []
    for path in paths:
        try:
            with path.open('rb') as stream:
                stream.seek(max(0, path.stat().st_size - 32 * 1024))
                data = stream.read(32 * 1024).decode('utf-8', errors='replace')
            if data.strip():
                sections.append(f'===== {path.name} =====\n{data}')
        except OSError:
            continue
    return '\n\n'.join(sections) or '暂无服务日志'
