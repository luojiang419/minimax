import json
from pathlib import Path
import zipfile

import pytest

from scripts.build_linux_update import build as build_update, validate_cluster_capabilities
from scripts.build_portable_linux import build

ROOT=Path(__file__).resolve().parents[1]
FILES=['app/cluster.py','app/cluster_images.py','web/studio/demo-runtime.js',
       'app/cluster_management.py','scripts/prepare_cluster_image.py','app/portable_models.py']


def test_cumulative_cluster_capabilities_are_present():
    assert len(validate_cluster_capabilities({name:(ROOT/name).read_bytes() for name in FILES}))==6


@pytest.mark.parametrize('missing',FILES)
def test_missing_verified_capability_stops_linux_build(missing):
    files={name:(ROOT/name).read_bytes() for name in FILES if name!=missing}
    with pytest.raises(ValueError,match='累计能力缺失'):
        validate_cluster_capabilities(files)


def test_portable_installer_version_mismatch_is_rejected_before_writing(tmp_path):
    application=tmp_path/'application.zip'
    with zipfile.ZipFile(application,'w') as archive:
        archive.writestr('linux-release.json',json.dumps({'version':'0.0.1','files':{}}))
        archive.writestr('scripts/h3-linux-dependencies.json','{}')
    output=tmp_path/'bad.tar.gz'
    with pytest.raises(ValueError,match='便携安装器不一致'):
        build(application,tmp_path,output)
    assert not output.exists()


def test_update_packages_repair_under_a_path_supported_by_linux_013(tmp_path):
    output = tmp_path / 'update'
    manifest = build_update(output, '0.1.22', '测试升级包')
    with zipfile.ZipFile(output / manifest['asset']['name']) as archive:
        assert 'deployment/repair-node.py' not in archive.namelist()
        assert archive.read('scripts/repair-node.py') == (
            ROOT / 'deploy/compute-node/runtime/repair-node.py'
        ).read_bytes()
        assert '"$ROOT/scripts/repair-node.py"' in archive.read('deployment/start-node.sh').decode()
