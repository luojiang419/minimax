from scripts.audit_node_parity import snapshot, compare, required_payload, supervisor_digest
from scripts.build_linux_update import REQUIRED


def test_full_payload_includes_openjutsu_templates_and_plaintext_resources(tmp_path):
    for name in ('app/main.py','third_party/openjutsu/LICENSE','third_party/openjutsu/workflows/simple.api.json','third_party/fasth3-vsa/patches/fix.patch'):
        path=tmp_path/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('test')
    data=snapshot(tmp_path)
    assert 'third_party/openjutsu/LICENSE' in data['files']
    assert 'third_party/fasth3-vsa/patches/fix.patch' in data['files']
    assert 'third_party/openjutsu/workflows/advanced.api.json' in data['missing_required']
    assert 'config/cluster.json' not in data['files']


def test_only_hardware_startup_flags_are_normalized(tmp_path):
    a=tmp_path/'a.ini';b=tmp_path/'b.ini'
    a.write_text('[program:minimax-comfy]\nautostart=false\nautorestart=false\ncommand=python main.py\n')
    b.write_text('[program:minimax-comfy]\nautostart=true\nautorestart=true\ncommand=python main.py\n')
    assert supervisor_digest(a)==supervisor_digest(b)
    b.write_text(b.read_text().replace('python main.py','python old.py'))
    assert supervisor_digest(a)!=supervisor_digest(b)


def test_release_contract_requires_every_openjutsu_workflow():
    assert required_payload().issubset(REQUIRED)
    workflows=[name for name in required_payload() if name.endswith('.api.json')]
    assert len(workflows)==14
    assert {'scripts/audit_node_parity.py','scripts/prepare_cluster_image.py'}.issubset(REQUIRED)


def test_comparison_exposes_missing_and_extra_files():
    result=compare({'files':{'a':1,'b':2}},{'files':{'a':3,'c':4}})
    assert result=={'missing':['b'],'extra':['c'],'changed':['a']}
