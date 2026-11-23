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
    runtime_text = source / 'runtime-license.txt'
    runtime_text.write_bytes(b'RUNTIME COMPLETE')
    files.append(dict(source=str(runtime_text), path='runtime/ffmpeg/license.txt', size=runtime_text.stat().st_size, model=False, sha256=b.digest(runtime_text)))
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
        assert not list(root.rglob('.*.tmp'))
    finally:
        path.write_bytes(original)


def test_native_ui_themes_states_and_animation(native):
    preview = native['base'] / 'preview'
    result = subprocess.run([str(native['harness']), 'preview', str(preview)], capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode(errors='replace')
    assert len(list(preview.glob('*.png'))) == 14


def test_direct_offline_shortcuts_preserve_other_installation(native, tmp_path):
    desktop = tmp_path / '桌面'
    first = root_fixture(tmp_path / 'first', native)
    second = root_fixture(tmp_path / 'second', native)
    def create(root):
        result = subprocess.run([str(native['harness']), 'shortcut', str(root), str(native['manifest']),
                                 str(native['output']), str(desktop)], capture_output=True, timeout=20)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
    create(first)
    original = next(desktop.glob('*.lnk'))
    original_bytes = original.read_bytes()
    create(second)
    assert len(list(desktop.glob('*.lnk'))) == 2
    assert original.read_bytes() == original_bytes
    create(first)
    assert len(list(desktop.glob('*.lnk'))) == 2


def test_native_long_filename_uses_short_atomic_temporary(native):
    import uuid
    base = ROOT / '.tmp' / ('offline-long-' + uuid.uuid4().hex[:8])
    # An ordinary destination below 260 characters must not fail solely because
    # an installer appends a long suffix to the file name.
    root = base / ('r' * max(1, 58-len(str(base))-1))
    root_fixture(root, native)
    relative = 'models/' + ('d' * 65) + '/' + ('x' * 105) + '.bin'
    manifest = b.read(native['manifest'])
    previous = manifest['models'][0]['path']
    manifest['models'][0]['path'] = relative
    next(f for f in manifest['files'] if f['path'] == previous)['path'] = relative
    path = base / 'long-manifest.json'
    b.write(path, manifest)
    try:
        result = subprocess.run([str(native['harness']), 'maintain', str(root), str(path), str(native['output'])],
                                capture_output=True, timeout=90)
        assert result.returncode == 0, result.stderr.decode(errors='replace')
        assert (root / relative).read_bytes() == b'DATA'
        assert not list(root.rglob('.*.tmp'))
    finally:
        assert base.resolve().is_relative_to((ROOT / '.tmp').resolve())
        shutil.rmtree(base)


@pytest.fixture(scope='module')
def complete(native):
    import zipfile
    files = []
    archive = native['stage'] / 'application.zip'
    payload = {'MiniMax-H3-Workbench.exe': native['python'].read_bytes(), 'app/server.py': b'# full snapshot',
               'web/index.html': b'<html>offline</html>', 'runtime/python/python.exe': native['python'].read_bytes()}
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
        for relative, data in payload.items():
            import hashlib
            zipped.writestr(relative, data)
            files.append(dict(path=relative, size=len(data), sha256=hashlib.sha256(data).hexdigest(), model=False, application=True))
    writer = b.MediaWriter(native['output'], limit=512, prefix='application-fixture')
    asset = writer.add(archive, b.digest(archive))
    writer.close_volume()
    manifest = b.read(native['manifest'])
    manifest.update(applicationArchive=asset, applicationFiles=files, applicationBytes=sum(f['size'] for f in files),
                    volumes=manifest['volumes']+writer.volumes)
    path = native['stage'] / 'complete.json'
    b.write(path, manifest)
    return path


def test_complete_install_into_empty_directory(native, complete, tmp_path):
    root = tmp_path / '全新工作台'
    result = subprocess.run([str(native['harness']), 'maintain', str(root), str(complete), str(native['output'])],
                            capture_output=True, timeout=90)
    assert result.returncode == 0, result.stderr.decode(errors='replace')
    assert (root / 'MiniMax-H3-Workbench.exe').is_file()
    assert (root / 'app/server.py').read_bytes() == b'# full snapshot'
    assert (root / 'web/index.html').read_bytes() == b'<html>offline</html>'
    assert (root / 'models/new.bin').read_bytes() == b'DATA'
    assert (root / 'config').is_dir()
    assert json.loads((root / 'outputs/offline-resources/state.json').read_text())['ready']


def test_complete_update_preserves_user_settings(native, complete, tmp_path):
    root = root_fixture(tmp_path / 'existing', native)
    (root / 'config').mkdir()
    (root / 'config/settings.json').write_text('USER SETTINGS')
    (root / 'outputs').mkdir()
    (root / 'outputs/user-video.mp4').write_bytes(b'USER VIDEO')
    result = subprocess.run([str(native['harness']), 'maintain', str(root), str(complete), str(native['output'])],
                            capture_output=True, timeout=90)
    assert result.returncode == 0, result.stderr.decode(errors='replace')
    assert (root / 'config/settings.json').read_text() == 'USER SETTINGS'
    assert (root / 'outputs/user-video.mp4').read_bytes() == b'USER VIDEO'
    assert (root / 'app/server.py').read_bytes() == b'# full snapshot'


def test_complete_refuses_unrelated_nonempty_directory(native, complete, tmp_path):
    root = tmp_path / 'unrelated'
    root.mkdir()
    (root / 'important.txt').write_text('KEEP')
    result = subprocess.run([str(native['harness']), 'maintain', str(root), str(complete), str(native['output'])],
                            capture_output=True, timeout=20)
    assert result.returncode != 0
    assert list(root.iterdir()) == [root / 'important.txt']


def test_smart_repair_changes_only_missing_or_bad_files(native, complete, tmp_path):
    root = tmp_path / 'smart'
    command = [str(native['harness']), 'maintain', str(root), str(complete), str(native['output'])]
    installed = subprocess.run(command, capture_output=True, timeout=90)
    assert installed.returncode == 0, installed.stderr
    kept = [root / p for p in ('MiniMax-H3-Workbench.exe', 'runtime/python/python.exe', 'models/new.bin')]
    before = {str(p): p.stat().st_mtime_ns for p in kept}
    (root / 'runtime/ffmpeg/license.txt').unlink()
    (root / 'web/index.html').unlink()
    server = root / 'app/server.py'
    server.write_bytes(b'X' * server.stat().st_size)
    # Existing installations from other installers do not have our markers.
    (root / 'outputs/offline-resources/runtime-ready.json').unlink()
    (root / 'outputs/offline-resources/application-ready.json').unlink()
    checked = subprocess.run([str(native['harness']), 'inspect', str(root), str(complete), str(native['output'])], capture_output=True, timeout=90)
    assert checked.returncode == 0, checked.stderr
    plan = json.loads(checked.stdout.splitlines()[-1].decode('utf-8', errors='replace'))
    assert [f['path'] for f in plan['runtimeFiles']] == ['runtime/ffmpeg/license.txt']
    assert {f['path'] for f in plan['applicationFiles']} == {'app/server.py', 'web/index.html'}
    assert plan['models'] == []
    repaired = subprocess.run(command, capture_output=True, timeout=90)
    assert repaired.returncode == 0, repaired.stderr
    assert (root / 'runtime/ffmpeg/license.txt').read_bytes() == b'RUNTIME COMPLETE'
    assert server.read_bytes() == b'# full snapshot'
    assert {str(p): p.stat().st_mtime_ns for p in kept} == before
    machine = b.read(root / 'outputs/launcher/cache/machine.json')
    assert machine['cpu'] and machine['memory_gib'] > 0 and machine['gpus']


def test_ready_install_without_markers_does_not_close_or_need_media(native, complete, tmp_path):
    root = tmp_path / 'ready'
    command = [str(native['harness']), 'maintain', str(root), str(complete), str(native['output'])]
    installed = subprocess.run(command, capture_output=True, timeout=90)
    assert installed.returncode == 0, installed.stderr
    for name in ('runtime-ready.json', 'application-ready.json'):
        (root / 'outputs/offline-resources' / name).unlink()
    paths = [root / 'runtime/python/python.exe', root / 'MiniMax-H3-Workbench.exe']
    before = [p.stat().st_mtime_ns for p in paths]
    media = []
    for p in native['output'].glob('*.bin'):
        renamed = p.with_suffix('.unavailable')
        p.rename(renamed)
        media.append((p, renamed))
    process = subprocess.Popen([str(root / 'MiniMax-H3-Workbench.exe')], creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        checked = subprocess.run(command, capture_output=True, timeout=90)
        assert checked.returncode == 0, checked.stderr
        assert process.poll() is None
        assert [p.stat().st_mtime_ns for p in paths] == before
    finally:
        for p, renamed in media:
            renamed.rename(p)
        process.terminate()
        process.wait(timeout=5)


def test_existing_install_automatically_inspects_when_form_opens(native, complete, tmp_path):
    root = tmp_path / 'auto-detect'
    installed = subprocess.run([str(native['harness']), 'maintain', str(root), str(complete), str(native['output'])], capture_output=True, timeout=90)
    assert installed.returncode == 0, installed.stderr
    result = subprocess.run([str(native['harness']), 'auto-inspect', str(root), str(complete), str(native['output'])], capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr.decode(errors='replace')
    assert (root / 'outputs/launcher/cache/machine.json').is_file()
