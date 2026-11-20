"""OEM 未提供 nvidia-smi 时仍根据真实硬件信息识别 NVIDIA。"""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import psutil
from scripts import repair_arm64 as repair


@pytest.mark.parametrize('devices,accepted', [('[{"Name":"NVIDIA RTX Spark N1X","DriverVersion":"1.0"}]',True),('[]',False)])
def test_nvidia_wmi_fallback(tmp_path, monkeypatch, devices, accepted):
    monkeypatch.setattr(repair,'validate_root',lambda root:root)
    monkeypatch.setattr(repair,'is_windows_arm64',lambda:True)
    monkeypatch.setattr(psutil,'process_iter',lambda *args:[])
    run=Mock(side_effect=[FileNotFoundError('nvidia-smi'),SimpleNamespace(stdout=devices)])
    monkeypatch.setattr(repair.subprocess,'run',run)
    if accepted:
        assert repair.preflight(tmp_path)['gpu_driver'][0]['Name']=='NVIDIA RTX Spark N1X'
    else:
        with pytest.raises(RuntimeError,match='NVIDIA GPU'):repair.preflight(tmp_path)
    assert run.call_count==2
