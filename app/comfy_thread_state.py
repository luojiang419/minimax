"""ComfyUI 0.43.0 的逐执行线程状态。只转换哈希已核验的上游文件。"""
from __future__ import annotations

import ast
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
from importlib.abc import MetaPathFinder
from importlib.machinery import SourceFileLoader
from importlib.util import spec_from_file_location
from pathlib import Path
import threading
from types import ModuleType


@dataclass
class Lane:
    uuid: str
    port: int
    device: object
    output: Path
    state: dict = field(default_factory=dict)
    server: object = None


CURRENT: ContextVar[Lane | None] = ContextVar('minimax_comfy_lane', default=None)
SCOPED = {
    'comfy.model_management': frozenset({
        'current_loaded_models', 'vram_state', 'DIRTY_MMAPS', 'STREAMS', 'stream_counters',
        'STREAM_CAST_BUFFERS', 'STREAM_AIMDO_CAST_BUFFERS', 'LARGEST_CASTED_WEIGHT',
        'LARGEST_AIMDO_CASTED_WEIGHT', 'CROSS_STEP_STATE', 'PINNED_MEMORY',
        'TOTAL_PINNED_MEMORY', 'LORA_COMPUTE_DTYPES', 'interrupt_processing',
        'interrupt_processing_mutex',
    }),
    'comfy.memory_management': frozenset({'extra_ram_release_callback', 'RAM_CACHE_HEADROOM'}),
    'comfy_execution.progress': frozenset({'global_progress_registry'}),
    'comfy.utils': frozenset({'PROGRESS_BAR_HOOK'}),
    'folder_paths': frozenset({'output_directory','temp_directory','previews_directory',
                              'user_directory','filename_list_cache','cache_helper'}),
    'latent_preview': frozenset(),
    'comfy.sample': frozenset(),
    'comfy.samplers': frozenset(),
}
FIXED_CORE = (
    'main.py', 'server.py', 'execution.py', 'nodes.py',
    *(name.replace('.', '/') + '.py' for name in SCOPED),
)


@contextmanager
def use_lane(lane):
    token = CURRENT.set(lane)
    try:
        yield
    finally:
        CURRENT.reset(token)


def file_matches(path, digest):
    return hashlib.sha256(path.read_bytes()).hexdigest() == digest


def verify_core(comfy, files):
    for name in FIXED_CORE:
        digest = files.get('comfy/' + name)
        if not digest or not file_matches(comfy / name, digest):
            raise RuntimeError('线程模式依赖未通过 ComfyUI 快照校验：' + name)


def state_for(module_name, defaults):
    lane = CURRENT.get()
    if lane is None:
        return defaults
    if module_name not in lane.state:
        lane.state[module_name] = {
            key: threading.RLock() if key == 'interrupt_processing_mutex' else deepcopy(value)
            for key, value in defaults.items()
        }
    return lane.state[module_name]


class Rewrite(ast.NodeTransformer):
    def __init__(self, module_name):
        self.module_name = module_name
        self.names = SCOPED[module_name]
        self.seed_calls = 0

    def reference(self, name, ctx):
        return ast.Subscript(ast.Call(ast.Name('_minimax_lane_state', ast.Load()), [], []),
                             ast.Constant(name), ctx)

    def visit_Name(self, node):
        if node.id in self.names:
            return ast.copy_location(self.reference(node.id, node.ctx), node)
        return node

    def visit_Global(self, node):
        other = [name for name in node.names if name not in self.names]
        if other:
            node.names = other
            return node
        return None

    def visit_AnnAssign(self, node):
        if isinstance(node.target, ast.Name) and node.target.id in self.names:
            if node.value is None:
                return None
            return ast.copy_location(ast.Assign([self.visit(node.target)], self.visit(node.value)), node)
        return self.generic_visit(node)

    def visit_Attribute(self, node):
        if (self.module_name == 'latent_preview' and isinstance(node.value, ast.Name)
                and node.value.id == 'args' and node.attr == 'preview_method'):
            return ast.copy_location(self.reference('preview_method', node.ctx), node)
        return self.generic_visit(node)

    def visit_Call(self, node):
        self.generic_visit(node)
        if self.module_name in {'comfy.sample', 'comfy.samplers'} and (
                isinstance(node.func, ast.Attribute) and node.func.attr == 'manual_seed'
                and isinstance(node.func.value, ast.Name) and node.func.value.id == 'torch'):
            self.seed_calls += 1
            node.func.value = ast.Call(
                ast.Attribute(ast.Name('torch',ast.Load()),'Generator',ast.Load()),
                [], [ast.keyword('device',ast.Constant('cpu'))],
            )
        return node


class LaneModule(ModuleType):
    def __getattribute__(self, name):
        namespace = ModuleType.__getattribute__(self, '__dict__')
        if name in namespace['_minimax_lane_names']:
            return namespace['_minimax_lane_state']()[name]
        return ModuleType.__getattribute__(self, name)

    def __setattr__(self, name, value):
        namespace = ModuleType.__getattribute__(self, '__dict__')
        if name in namespace['_minimax_lane_names']:
            namespace['_minimax_lane_state']()[name] = value
        else:
            ModuleType.__setattr__(self, name, value)


def scope_devices(module):
    get_device, all_devices, empty_cache = (
        module.get_torch_device, module.get_all_torch_devices, module.soft_empty_cache,
    )

    def scoped_device():
        lane = CURRENT.get()
        return lane.device if lane else get_device()

    def scoped_devices(exclude_current=False):
        lane = CURRENT.get()
        return ([] if exclude_current else [lane.device]) if lane else all_devices(exclude_current)

    def scoped_empty_cache(force=False):
        # torch.cuda.empty_cache 的范围是整个进程。每卡卸载仍由模型管理器执行。
        if CURRENT.get() is None:
            return empty_cache(force)

    module.get_torch_device = scoped_device
    module.get_all_torch_devices = scoped_devices
    module.soft_empty_cache = scoped_empty_cache


class CheckedLoader(SourceFileLoader):
    def __init__(self, fullname, path, digest):
        super().__init__(fullname, str(path))
        self.digest = digest

    def exec_module(self, module):
        data = Path(self.path).read_bytes()
        if hashlib.sha256(data).hexdigest() != self.digest:
            raise ImportError('线程模式检测到上游模块在校验后变化：' + self.name)
        tree = ast.parse(data, filename=self.path)
        rewrite = Rewrite(self.name)
        tree = rewrite.visit(tree)
        if self.name in {'comfy.sample','comfy.samplers'} and rewrite.seed_calls != 1:
            raise ImportError('采样随机数入口与预期版本不一致')
        defaults = {}
        if self.name == 'latent_preview':
            from comfy.cli_args import args
            defaults['preview_method'] = args.preview_method
        module._minimax_lane_state = lambda: state_for(self.name, defaults)
        module._minimax_lane_names = SCOPED[self.name]
        exec(compile(ast.fix_missing_locations(tree), self.path, 'exec'), module.__dict__)
        if SCOPED[self.name]:
            module.__class__ = LaneModule
        if self.name == 'comfy.model_management':
            scope_devices(module)


class CheckedModules(MetaPathFinder):
    def __init__(self, comfy, files):
        self.root, self.files = comfy, files

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in SCOPED:
            return None
        name = fullname.replace('.', '/') + '.py'
        source = self.root / name
        return spec_from_file_location(fullname, source,
            loader=CheckedLoader(fullname, source, self.files['comfy/' + name]))
