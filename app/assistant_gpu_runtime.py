"""Windows 本地助手使用的 GeForce RTX Vulkan 运行时与设备探测。"""
from functools import lru_cache
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import time


ASSET_ID = "llama-runtime-vulkan"
VERSION = "b12559-win-vulkan-x64-1"
REPO = "jiangjiang419/minimaxh3"
REMOTE_DIR = f"assistant-deps/{VERSION}"
PUBLIC_BASE = f"https://modelscope.cn/models/{REPO}/resolve/master/{REMOTE_DIR}"
FILENAME = "llama-b12559-bin-win-vulkan-x64.zip"
ASSET = {
    "name": "RTX 20–50 系列 GPU 推理组件", "kind": "runtime",
    "filename": FILENAME, "size": 38701328,
    "sha256": "8456c8e5e95800017e7ab77e97be6445b0962faa962aadbba9a0a8159560a02e",
    "urls": [f"{PUBLIC_BASE}/{FILENAME}",
             f"https://github.com/ggml-org/llama.cpp/releases/download/b12559/{FILENAME}"],
    "description": "Windows x64 独立 Vulkan 推理组件，适配 RTX 20、30、40 和 50 系列。",
    "license": "MIT",
}
REQUIRED = ("llama-server.exe", "llama-server-impl.dll", "ggml-vulkan.dll",
            "ggml-base.dll", "ggml.dll", "llama.dll", "mtmd.dll", "llama-common.dll", "libomp.dll")
RTX = re.compile(r"\bRTX\s*(?:20|30|40|50)\d{2}\b", re.I)


def windows_x64():
    return os.name == "nt" and platform.machine().upper() in {"AMD64", "X86_64"}


def _run(command, *, cwd=None, timeout):
    return subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)


def _smi():
    executable = shutil.which("nvidia-smi")
    if executable:
        return executable
    candidates = [Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/nvidia-smi.exe",
                  Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NVIDIA Corporation/NVSMI/nvidia-smi.exe"]
    return next((str(path) for path in candidates if path.is_file()), None)


def supported_rtx(name, capability=""):
    return bool(RTX.search(name) or re.fullmatch(r"12\.\d+", capability.strip())
                or re.search(r"\bNVIDIA\b.*\bBlackwell\b", name, re.I))


def _display_rtx():
    # 兼容驱动诊断程序未配置 PATH 或暂时执行失败的 Windows 机器。
    import ctypes
    from ctypes import wintypes

    class DisplayDevice(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("name", wintypes.WCHAR * 32),
                    ("description", wintypes.WCHAR * 128), ("flags", wintypes.DWORD),
                    ("id", wintypes.WCHAR * 128), ("key", wintypes.WCHAR * 128)]

    try:
        enumerate_device = ctypes.WinDLL("user32").EnumDisplayDevicesW
    except (AttributeError, OSError):
        return ()
    enumerate_device.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DisplayDevice), wintypes.DWORD]
    enumerate_device.restype = wintypes.BOOL
    names = []
    for index in range(32):
        device = DisplayDevice()
        device.size = ctypes.sizeof(device)
        if not enumerate_device(None, index, ctypes.byref(device), 0):
            break
        if supported_rtx(device.description) and device.description not in names:
            names.append(device.description)
    return tuple(names)


@lru_cache(maxsize=2)
def _query_rtx(_time_bucket):
    executable = _smi()
    if not executable:
        return _display_rtx()
    try:
        report = _run([executable, "--query-gpu=name,compute_cap", "--format=csv,noheader,nounits"], timeout=5)
        if report.returncode != 0:
            report = _run([executable, "--query-gpu=name", "--format=csv,noheader"], timeout=5)
    except (OSError, subprocess.SubprocessError):
        return _display_rtx()
    if report.returncode != 0:
        return _display_rtx()
    names = []
    for line in report.stdout.splitlines():
        name, _, capability = line.strip().partition(",")
        if name and supported_rtx(name, capability):
            names.append(name)
    return tuple(names)


def rtx_names():
    return _query_rtx(int(time.monotonic() / 30)) if windows_x64() else ()


@lru_cache(maxsize=4)
def _query_vram(_time_bucket):
    executable = _smi()
    if not executable:
        return ()
    try:
        report = _run([executable, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ()
    if report.returncode != 0:
        return ()
    adapters = []
    for line in report.stdout.splitlines():
        name, _, memory = line.rpartition(",")
        if name.strip() and memory.strip().isdigit() and int(memory) > 0:
            adapters.append((name.strip(), int(memory) * 1024**2))
    return tuple(adapters)


def model_vram(device_name=None):
    adapters = _query_vram(int(time.monotonic() / 30))
    if device_name:
        adapters = tuple(adapter for adapter in adapters if _device_name(adapter[0]) == _device_name(device_name))
    eligible = [adapter for adapter in adapters if supported_rtx(adapter[0])]
    if device_name:
        eligible = list(adapters)
    if not eligible:
        return None
    # 同名多卡或推理设备尚未选定时，采用候选设备中的较小容量。
    name, total = min(eligible, key=lambda adapter: adapter[1])
    return {"device_name": name, "total_bytes": total}


def runtime_dir(root):
    return Path(root) / "gpu-runtime" / VERSION


def installed(root):
    directory = runtime_dir(root)
    return all((directory / name).is_file() for name in REQUIRED)


def _device_name(name):
    name = re.sub(r"^\s*(?:NVIDIA\s+)?(?:GeForce\s+)?", "", name, flags=re.I)
    return " ".join(name.casefold().split())


@lru_cache(maxsize=8)
def _find_device(binary, _modified, names, _time_bucket):
    try:
        result = _run([binary, "--list-devices"], cwd=Path(binary).parent, timeout=12)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode:
        return None
    expected = {_device_name(name) for name in names}
    for line in result.stdout.splitlines():
        match = re.match(r"\s*(Vulkan\d+):\s*(.+?)(?:\s+\(\d.*\))?\s*$", line, re.I)
        if match and _device_name(match[2]) in expected:
            return {"device": match[1], "device_name": match[2]}
    return None


def runtime(root, names):
    binary = runtime_dir(root) / "llama-server.exe"
    if not installed(root):
        return None
    try:
        device = _find_device(str(binary), binary.stat().st_mtime_ns, names, int(time.monotonic() / 30))
    except OSError:
        return None
    return {"path": str(binary), "source": "已下载的 Vulkan GPU 推理组件",
            "gpu": True, "require_gpu": True, **device} if device else None
