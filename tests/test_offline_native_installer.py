"""精美原生安装器的真实编译、离线介质与安装事务回归。"""
import importlib.util
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('offline_native_builder', ROOT / 'scripts/installer/build_offline_resources.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    if os.name != 'nt':
        pytest.skip('Windows native installer')
    base = tmp_path_factory.mktemp('offline-native')
    source, stage, output = [base / name for name in ('source', 'stage', 'delivery')]
    for directory in (source, stage, output):
        directory.mkdir()
    cs = source / 'fixture.cs'
    cs.write_text('''using System;using System.IO;using System.Reflection;using System.Threading;
[assembly:AssemblyFileVersion("0.4.155.0")]
class Fixture{static void Main(string[] args){
if(Path.GetFileNameWithoutExtension(Assembly.GetExecutingAssembly().Location).Contains("Workbench")){Thread.Sleep(120000);return;}
if(args.Length>1){string d=Path.Combine(args[args.Length-1],"outputs/offline-resources");Directory.CreateDirectory(d);File.WriteAllText(Path.Combine(d,"ready.json"),"{\\"ready\\":true}");}}}''', encoding='utf-8')
    python = source / 'python.exe'
    csc = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([str(csc), '/nologo', '/target:winexe', '/out:' + str(python), str(cs)], check=True, capture_output=True)
    model = source / 'model.bin'
    model.write_bytes(b'DATA')
    files = [dict(source=str(model), path='models/' + name, size=4, model=True, sha256=b.digest(model))
             for name in ('keep.bin', 'new.bin', 'partial.bin')]
    files.append(dict(source=str(python), path='runtime/python/python.exe', size=python.stat().st_size, model=False, sha256=b.digest(python)))
    manifest = dict(schema=1, application_version='0.4.155', profile='complete', dependency_version='fixture',
                    files=[{k: v for k, v in f.items() if k != 'source'} for f in files])
    original_writer = b.MediaWriter
    b.MediaWriter = lambda folder: original_writer(folder, limit=512)
    try:
        b.package(output, stage, files, manifest, python, {})
    finally:
        b.MediaWriter = original_writer
    harness = b.compile_native(output, stage / 'offline.json.gz', python, preview=True)
    return dict(base=base, source=source, stage=stage, output=output, manifest=output / 'offline-manifest.json',
                harness=harness, python=python)


def root_fixture(path, native):
    (path / 'app').mkdir(parents=True)
    (path / 'app/server.py').write_text('# fixture')
    shutil.copyfile(native['python'], path / 'MiniMax-H3-Workbench.exe')
    return path


def run(native, operation, root):
    return subprocess.run([str(native['harness']), operation, str(root), str(native['manifest']), str(native['output'])],
                          capture_output=True, timeout=90)


def test_native_transaction_stops_only_target_and_reuses_models(native, tmp_path):
    root = root_fixture(tmp_path / '目标 工作台', native)
    foreign = root_fixture(tmp_path / '其他 工作台', native)
    (root / 'models').mkdir()
    (root / 'models/keep.bin').write_bytes(b'KEEP')
    mtime = (root / 'models/keep.bin').stat().st_mtime_ns
    (root / 'models/partial.bin').write_bytes(b'P')
    (root / 'config').mkdir()
    (root / 'config/settings.json').write_text('USER SETTINGS')
    processes = [subprocess.Popen([str(p / 'MiniMax-H3-Workbench.exe')], creationflags=subprocess.CREATE_NO_WINDOW)
                 for p in (root, foreign)]
    try:
        time.sleep(.2)
        result = run(native, 'maintain', root)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
        assert processes[0].poll() is not None
        assert processes[1].poll() is None
        assert (root / 'models/keep.bin').read_bytes() == b'KEEP'
        assert (root / 'models/keep.bin').stat().st_mtime_ns == mtime
        assert (root / 'models/new.bin').read_bytes() == b'DATA'
        assert (root / 'models/partial.bin').read_bytes() == b'DATA'
        assert (root / 'config/settings.json').read_text() == 'USER SETTINGS'
        state = json.loads((root / 'outputs/offline-resources/state.json').read_text())
        assert state['ready']
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)


def test_native_missing_media_does_not_stop_workbench(native, tmp_path):
    root = root_fixture(tmp_path / 'target', native)
    volume = next(native['output'].glob('*.bin'))
    renamed = volume.with_suffix('.missing')
    volume.rename(renamed)
    process = subprocess.Popen([str(root / 'MiniMax-H3-Workbench.exe')], creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        result = run(native, 'maintain', root)
        assert result.returncode != 0
        assert process.poll() is None
        assert not (root / 'outputs/offline-resources/state.json').exists()
    finally:
        renamed.rename(volume)
        process.terminate()
        process.wait(timeout=5)


def test_native_corrupt_media_preserves_target_model(native, tmp_path):
    root = root_fixture(tmp_path / 'target', native)
    (root / 'models').mkdir()
    (root / 'models/keep.bin').write_bytes(b'OLD')
    manifest = b.read(native['manifest'])
    part = manifest['models'][0]['parts'][0]
    path = native['output'] / part['name']
    original = path.read_bytes()
    data = bytearray(original)
    data[part['offset']] ^= 0xFF
    path.write_bytes(data)
    try:
        result = run(native, 'maintain', root)
        assert result.returncode != 0
        assert (root / 'models/keep.bin').read_bytes() == b'OLD'
        assert not (root / 'outputs/offline-resources/state.json').exists()
        assert not list(root.rglob('*.offline-installing'))
    finally:
        path.write_bytes(original)


def test_native_ui_themes_states_and_animation(native):
    preview = native['base'] / 'preview'
    result = subprocess.run([str(native['harness']), 'preview', str(preview)], capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode(errors='replace')
    assert len(list(preview.glob('*.png'))) == 14
