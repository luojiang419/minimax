import hashlib
import json

import pytest

from scripts.build_linux_update import refresh_web_manifest


def test_final_payload_hashes_follow_linux_entry_cache_rewrite():
    files={'web/index.html':b'<script src="/assets/desktop-bridge.js?v=linux-0.1.18"></script>',
           'web/clone-center/region-editor.js':b'actual-region-editor',
           'web/studio/manifest.json':json.dumps({'index.html':'old-desktop-hash','clone-center/region-editor.js':'old-hash'}).encode()}
    refresh_web_manifest(files)
    manifest=json.loads(files['web/studio/manifest.json'])
    assert all(manifest[name]==hashlib.sha256(files['web/'+name]).hexdigest() for name in manifest)


def test_missing_manifest_asset_prevents_build():
    with pytest.raises(ValueError,match='资源缺失'):
        refresh_web_manifest({'web/studio/manifest.json':b'{"clone-center/region-editor.js":"hash"}'})
