"""用当前worker配合已校验的冻结依赖，避免运行时包内旧CLI限制。

仅支持发布清单中的CPython 3.12包；归档布局参考PyInstaller CArchive/PYZ格式。
https://github.com/pyinstaller/pyinstaller/blob/develop/PyInstaller/archive/readers.py
"""

import importlib.util
import marshal
import os
import re
import runpy
import struct
import sys
import zlib
from pathlib import Path


def unpack_dependencies(executable, destination, canceled=lambda: False):
    blob = Path(executable).read_bytes()
    cookie = blob.rfind(b"MEI\x0c\x0b\x0a\x0b\x0e")
    if cookie < 0:
        raise ValueError("运行时不是受支持的冻结归档")
    _, package_size, toc_offset, toc_size, version, _ = struct.unpack_from("!8sIIII64s", blob, cookie)
    if version != sys.version_info.major * 100 + sys.version_info.minor:
        raise RuntimeError("独立深度依赖需要Python 3.12，请使用完整工作台安装包")
    start = cookie + 88 - package_size
    cursor, end = start + toc_offset, start + toc_offset + toc_size
    if start < 0 or end > cookie:
        raise ValueError("无效的运行时归档目录")
    pyz = None
    while cursor < end:
        size, offset, length, _, compressed, kind = struct.unpack_from("!IIIIBc", blob, cursor)
        if size < 18 or cursor + size > end:
            raise ValueError("无效的运行时条目")
        if kind == b"z":
            pyz = blob[start + offset:start + offset + length]
            if compressed:
                pyz = zlib.decompress(pyz)
            break
        cursor += size
    if pyz is None or pyz[:4] != b"PYZ\0" or pyz[4:8] != importlib.util.MAGIC_NUMBER:
        raise ValueError("运行时Python字节码版本不兼容")
    table_offset = struct.unpack_from("!I", pyz, 8)[0]
    table = dict(marshal.loads(pyz[table_offset:]))
    destination = Path(destination)
    for name, (kind, offset, length) in table.items():
        if canceled():
            raise InterruptedError("资源准备已取消")
        # PyInstaller can archive importlib-loaded data modules whose final
        # component contains hyphens (for example rich unicode10-0-0).
        # Hyphens are safe path characters; separators and traversal remain
        # rejected by requiring every dotted component to be non-empty.
        if not re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", name):
            raise ValueError("运行时模块路径无效")
        path = destination.joinpath(*name.split("."))
        if kind == 3:
            path.mkdir(parents=True, exist_ok=True)
            continue
        if kind not in (0, 1) or offset < 12 or offset + length > len(pyz):
            raise ValueError("运行时模块条目无效")
        path = path / "__init__.pyc" if kind == 1 else path.with_suffix(".pyc")
        path.parent.mkdir(parents=True, exist_ok=True)
        code = zlib.decompress(pyz[offset:offset + length])
        path.write_bytes(importlib.util.MAGIC_NUMBER + b"\0" * 12 + code)


def main():
    internal = Path(sys.argv[1]).resolve()
    worker = Path(sys.argv[2]).resolve()
    # -I -S启动后只加入所选独立运行时，避免混入宿主不兼容的torch/numpy。
    sys.path.insert(0, str(internal))
    dll_handles = []
    if hasattr(os, "add_dll_directory"):
        for folder in (internal, internal / "torch/lib", internal / "numpy.libs"):
            if folder.is_dir():
                dll_handles.append(os.add_dll_directory(str(folder)))
    sys.argv = [str(worker), *sys.argv[3:]]
    runpy.run_path(str(worker), run_name="__main__")


if __name__ == "__main__":
    main()
