"""完整Linux依赖快照验证与缺失/损坏补齐，不使用正式环境。"""
import hashlib
import json
import zipfile

import pytest

from app.linux_dependencies import dependency_plan, prepare_linux_dependencies


def test_python_overlay_installs_in_versioned_folder_without_changing_existing_site(dependencies):
    from app.linux_dependencies import dependency_environment
    root,comfy,site,_,_=dependencies
    path=root/'scripts/h3-linux-dependencies.json';manifest=json.loads(path.read_text())
    manifest['python_overlay']='outputs/runtime/openjutsu-linux/test-1/site-packages';path.write_text(json.dumps(manifest))
    old=site/'test_linux_deps/p.py';old.parent.mkdir();old.write_bytes(b'old-native-package')
    assert prepare_linux_dependencies(root,comfy,site=site)
    overlay=root/manifest['python_overlay']
    assert (overlay/'test_linux_deps/p.py').read_bytes()==b'valid-python'
    assert old.read_bytes()==b'old-native-package'
    assert not dependency_plan(root,comfy,site)[1]
    env=dependency_environment(root,{'PYTHONPATH':'existing-path','KEEP':'value'})
    assert env['PYTHONPATH'].split(__import__('os').pathsep)[0]==str(overlay.resolve()) and env['KEEP']=='value'


@pytest.mark.parametrize('value',['/tmp/site-packages','outputs/runtime/../../../site-packages','config/site-packages','outputs\\runtime\\site-packages'])
def test_python_overlay_rejects_external_or_ambiguous_paths(dependencies,value):
    root,comfy,site,_,_=dependencies
    path=root/'scripts/h3-linux-dependencies.json';manifest=json.loads(path.read_text());manifest['python_overlay']=value;path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError,match='路径非法'):dependency_plan(root,comfy,site)


def test_staged_update_tracks_final_python_overlay_for_backup_and_rollback(dependencies):
    root,comfy,site,_,_=dependencies
    path=root/'scripts/h3-linux-dependencies.json';manifest=json.loads(path.read_text());manifest['python_overlay']='outputs/runtime/openjutsu-linux/test-1/site-packages';path.write_text(json.dumps(manifest))
    installed=root.parent/'installed'
    _,targets=dependency_plan(root,comfy,site,python_root=installed)
    target=next(p for name,p in targets['backend'] if name.startswith('python/'))
    assert target==installed/manifest['python_overlay']/'test_linux_deps/p.py'
    assert not target.is_relative_to(root)


@pytest.fixture
def dependencies(tmp_path,monkeypatch):
    root=tmp_path/'node';comfy=tmp_path/'comfy';site=tmp_path/'site'
    (root/'scripts').mkdir(parents=True);comfy.mkdir();site.mkdir()
    files={'nodes':{'custom_nodes/test/__init__.py':b'valid-node'},
           'backend':{'comfy/main.py':b'valid-core','python/test_linux_deps/p.py':b'valid-python'}}
    manifest={'schema':1,'platform':'linux_x86_64','version':'linux-test-1'}
    archives={}
    for bundle,contents in files.items():
        path=tmp_path/(bundle+'.zip');archives[bundle]=path
        with zipfile.ZipFile(path,'w') as archive:
            for name,data in contents.items():archive.writestr(name,data)
        manifest[bundle]={'files':{name:hashlib.sha256(data).hexdigest() for name,data in contents.items()},
                          'urls':[bundle],'size':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    (root/'scripts/h3-linux-dependencies.json').write_text(json.dumps(manifest))
    downloads=[]

    def download(urls,*args):
        downloads.append(urls[0]);return archives[urls[0]]

    monkeypatch.setattr('app.clone_depth_runtime.download_verified',download)
    return root,comfy,site,downloads,archives


def test_missing_dependencies_are_fully_verified_then_installed(dependencies):
    root,comfy,site,downloads,_=dependencies;stops=[]
    assert prepare_linux_dependencies(root,comfy,before_install=lambda:stops.append('idle'),site=site)
    assert set(downloads)=={'nodes','backend'} and stops==['idle']
    assert (comfy/'custom_nodes/test/__init__.py').read_bytes()==b'valid-node'
    assert (comfy/'main.py').read_bytes()==b'valid-core'
    assert (site/'test_linux_deps/p.py').read_bytes()==b'valid-python'
    downloads.clear()
    assert not prepare_linux_dependencies(root,comfy,site=site)
    assert not downloads


def test_corrupt_dependency_never_replaces_installed_files(dependencies):
    root,comfy,site,_,archives=dependencies
    (comfy/'main.py').write_bytes(b'old-core')
    with zipfile.ZipFile(archives['nodes'],'w') as archive:archive.writestr('custom_nodes/test/__init__.py',b'corrupt')
    with pytest.raises(ValueError,match='校验失败'):prepare_linux_dependencies(root,comfy,site=site)
    assert (comfy/'main.py').read_bytes()==b'old-core'


def test_dependency_manifest_rejects_traversal(dependencies):
    root,comfy,site,_,_=dependencies
    path=root/'scripts/h3-linux-dependencies.json';manifest=json.loads(path.read_text())
    manifest['nodes']['files']={'../outside':'0'*64};path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError,match='路径非法'):dependency_plan(root,comfy,site)


@pytest.mark.parametrize('name,original,prefix,replacement', [
    ('comfy/comfy_extras/nodes_string.py', 'f_string.format(**values)',
     'from minimax_input_safety import safe_format\n', 'safe_format(f_string, values)'),
    ('custom_nodes/ComfyUI-KJNodes/nodes/model_optimization_nodes.py', 'snapshot = pickle.load(f)',
     'from minimax_input_safety import load_snapshot\n', 'snapshot = load_snapshot(f)'),
    ('custom_nodes/ComfyUI-KJNodes/nodes/model_optimization_nodes.py', 'snapshot = _safe_load_cuda_snapshot(f)',
     'from minimax_input_safety import load_snapshot\n', 'snapshot = load_snapshot(f)'),
])
def test_known_runtime_safety_patch_is_reused_but_other_edits_need_repair(dependencies,name,original,prefix,replacement):
    root,comfy,site,downloads,_=dependencies
    prepare_linux_dependencies(root,comfy,site=site);downloads.clear()
    manifest_path=root/'scripts/h3-linux-dependencies.json';manifest=json.loads(manifest_path.read_text())
    raw=(original+'\n').encode();bundle='backend' if name.startswith('comfy/') else 'nodes'
    manifest[bundle]['files'][name]=hashlib.sha256(raw).hexdigest();manifest_path.write_text(json.dumps(manifest))
    relative=name.removeprefix('comfy/');target=comfy/relative;target.parent.mkdir(parents=True,exist_ok=True)
    patched=prefix+replacement+'\n';target.write_bytes(patched.encode())
    assert not prepare_linux_dependencies(root,comfy,site=site)
    assert not downloads and target.read_text()==patched
    target.write_bytes((patched+'unexpected_edit = True\n').encode())
    _,missing=dependency_plan(root,comfy,site)
    assert (name,target) in missing[bundle]


@pytest.mark.parametrize('node', ['h3_generation_diagnostics', 'minimax_external_models'])
def test_current_application_node_overlay_is_reused(dependencies, node):
    root,comfy,site,downloads,_=dependencies
    prepare_linux_dependencies(root,comfy,site=site);downloads.clear()
    name=f'custom_nodes/{node}/__init__.py'
    path=root/'scripts/h3-linux-dependencies.json';manifest=json.loads(path.read_text())
    manifest['nodes']['files'][name]=hashlib.sha256(b'old-diagnostics').hexdigest();path.write_text(json.dumps(manifest))
    source=root/f'comfy_extensions/{node}/__init__.py';source.parent.mkdir(parents=True);source.write_bytes(b'current-diagnostics')
    target=comfy/name;target.parent.mkdir(parents=True);target.write_bytes(source.read_bytes())
    assert not prepare_linux_dependencies(root,comfy,site=site) and not downloads
    target.write_bytes(b'unexpected-diagnostics')
    _,missing=dependency_plan(root,comfy,site)
    assert (name,target) in missing['nodes']


def test_portable_node_supplement_is_verified_repaired_and_reused(dependencies):
    root,comfy,site,downloads,archives=dependencies
    name='custom_nodes/minimax_fasth3_vsa/__init__.py';content=b'portable-source'
    archive=root/'portable.zip'
    with zipfile.ZipFile(archive,'w') as output:output.writestr(name,content)
    archives['portable_nodes']=archive
    path=root/'scripts/h3-linux-dependencies.json';manifest=json.loads(path.read_text())
    manifest['portable_nodes']={'files':{name:hashlib.sha256(content).hexdigest()},
        'urls':['portable_nodes'],'size':archive.stat().st_size,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}
    path.write_text(json.dumps(manifest))
    assert prepare_linux_dependencies(root,comfy,site=site)
    assert (comfy/name).read_bytes()==content
    downloads.clear();assert not prepare_linux_dependencies(root,comfy,site=site);assert not downloads
    (comfy/name).write_bytes(b'broken')
    assert prepare_linux_dependencies(root,comfy,site=site)
    assert downloads==['portable_nodes'] and (comfy/name).read_bytes()==content
