"""本机视频工作流授权。校验公钥随工作台分发，签发私钥仅由发行者保管。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
from pathlib import Path, PureWindowsPath

PURPOSE = b'MiniMax-H3/adult-video/v1\n'
DEVICE_PURPOSE = 'MiniMax-H3/device/v1\n'
LICENSE_PATH = Path('MiniMaxH3/access/adult-video-v1.sig')
DEVICE_PATTERN = re.compile(r'[0-9a-f]{64}')
PUBLIC_EXPONENT = 65537
PUBLIC_MODULUS = int(
    'ae7bbb5ee0156d4eaf1151051fa330815c7c23fe6f1bede68a1ad7495a3d6436d2'
    'ad9caa4ebee0ca264ec3f5cee307a893a2b149a38701afa42febb39abad4df9c9'
    'bff2f006b45b68f5351826b6b2490ab0b11068333b3eea2d69a036ce2a8e9f4e'
    'ff35f8a5b66c2e6b267c639486dcbe414ba81f526ded7513454da00ea9de4f438'
    'd8ab2781441d3fed7eab8e7c9bdae94fab0de0592bc42c7642bbeaa108ecd88d0'
    'ce9a3c66582d3fa3730f6fef1cb3bf109ec9397d649026fb864527247968bfeb2'
    'd7bb6324aea42ac66edf4b64ceccdbe655184f15fe24efde523169af922f46213'
    'caadcacf6f70edcc6afadbf2e54e71a0c7d4139bd2b97b8ffe98ebe17f7d8db2'
    'ea2edaa381bce5a7b402b70264aca072f296e106149ffb96c360b09a1818d55e'
    '77019903eb491d5e7e1592742a242aa29173a8875c231e3c486b11202766a4d13'
    'a21b2d6e8e14e439cfbf68f2a5771701b4375ebec77c7310f73a66e6788a8d37'
    'ffc857c1686383f6f7bf6b99f763e25d8c496c628f9befa5d3ba4399', 16,
)
SIGNATURE_BYTES = 384
WORKFLOW_IDS = frozenset({'mystic-fl-flow', 'mystic-ref-flow'})
RESOURCE_IDS = frozenset({'mystic-fl', 'mystic-ref', 'workflow-mystic-fl', 'workflow-mystic-ref'})
LOCKED_MESSAGE = '该视频工作流需要设备授权'


def device_code() -> str:
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Cryptography',
                        0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
        guid = winreg.QueryValueEx(key, 'MachineGuid')[0].strip().lower()
    if not guid:
        raise ValueError('Windows 设备标识为空')
    return hashlib.sha256((DEVICE_PURPOSE + guid).encode('utf-8')).hexdigest()


def verify(device: str, signature: bytes) -> bool:
    if not DEVICE_PATTERN.fullmatch(device) or len(signature) != SIGNATURE_BYTES:
        return False
    value = int.from_bytes(signature, 'big')
    if value >= PUBLIC_MODULUS:
        return False
    # RFC 8017 EMSA-PKCS1-v1_5：逐字节比对完整填充和 SHA-256 DigestInfo。
    digest_info = bytes.fromhex('3031300d060960864801650304020105000420')
    digest_info += hashlib.sha256(PURPOSE + device.encode('ascii')).digest()
    expected = b'\x00\x01' + b'\xff' * (SIGNATURE_BYTES - len(digest_info) - 3) + b'\x00' + digest_info
    actual = pow(value, PUBLIC_EXPONENT, PUBLIC_MODULUS).to_bytes(SIGNATURE_BYTES, 'big')
    return hmac.compare_digest(actual, expected)


def unlocked() -> bool:
    folder = os.environ.get('LOCALAPPDATA')
    if os.name != 'nt' or not folder or not Path(folder).is_absolute():
        return False
    try:
        with (Path(folder) / LICENSE_PATH).open('rb') as stream:
            token = stream.read(SIGNATURE_BYTES * 4 // 3 + 1)
        return verify(device_code(), base64.b64decode(token, validate=True))
    except (OSError, TypeError, ValueError):
        return False


def restricted_model(path) -> bool:
    name = PureWindowsPath(str(path)).name.casefold()
    return (name.startswith(('mysticxxx_mmh3', 'aftermidnight_ref2va_h3', 'sexgod_naughtytimes', 'qwen3vl_32b_heretic_minimax_h3'))
            or name in {os.environ[key].replace('\\', '/').rsplit('/', 1)[-1].strip().casefold()
                        for key in ('MINIMAX_NSFW_LORA_MODEL', 'MINIMAX_NAUGHTYTIMES_LORA_MODEL', 'MINIMAX_HERETIC_TEXT_ENCODER_MODEL')
                        if os.environ.get(key, '').strip()})


def restricted_resource(id: str, resource: dict) -> bool:
    return id in RESOURCE_IDS or any(restricted_model(resource.get(field)) for field in ('filename', 'path'))


def restricted_settings(settings: dict) -> bool:
    paths = [settings.get('path'), *settings.get('components', {}).values(),
             *(lora.get('path') for lora in settings.get('loras', []))]
    return settings.get('workflow_id') in WORKFLOW_IDS or any(restricted_model(path) for path in paths if path)
