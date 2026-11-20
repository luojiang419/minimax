"""读取 Linux 内核的进程启动标识，识别 PID 复用和系统校时。"""
from pathlib import Path


def linux_start_ticks(pid):
    stat = Path(f'/proc/{pid}/stat').read_bytes()
    # comm 可以包含空格和右括号，starttime 是第 22 栏。
    return int(stat.rsplit(b')', 1)[1].split()[19])
