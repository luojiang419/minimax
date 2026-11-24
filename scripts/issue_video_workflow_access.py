"""构建设备码程序，或为指定设备签发独立 Windows 解锁程序。"""
from __future__ import annotations

import argparse
import base64
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.adult_video_access import DEVICE_PATTERN, PUBLIC_EXPONENT, PUBLIC_MODULUS, PURPOSE, SIGNATURE_BYTES, verify

SOURCE = ROOT / 'scripts/installer/workflow_access/Program.cs'


def sign(device: str, key_path: Path) -> bytes:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    numbers = key.public_key().public_numbers()
    if (getattr(numbers, 'n', None), getattr(numbers, 'e', None)) != (PUBLIC_MODULUS, PUBLIC_EXPONENT):
        raise ValueError('签名私钥与工作台内置公钥不匹配')
    signature = key.sign(PURPOSE + device.encode('ascii'), padding.PKCS1v15(), hashes.SHA256())
    if not verify(device, signature):
        raise ValueError('签发结果校验失败')
    return signature


def build(output: Path, device: str = '', signature: bytes = b'') -> None:
    framework = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319'
    compiler = framework / 'csc.exe'
    with TemporaryDirectory(prefix='minimax-video-access-') as work:
        directory = Path(work)
        exe = directory / output.name
        args = [str(compiler), '/nologo', '/target:winexe', '/platform:anycpu', '/optimize+', '/codepage:65001',
                '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll', '/out:' + str(exe), str(SOURCE)]
        if device:
            grant = directory / 'Grant.cs'
            modulus = base64.b64encode(PUBLIC_MODULUS.to_bytes(SIGNATURE_BYTES, 'big')).decode('ascii')
            encoded = base64.b64encode(signature).decode('ascii')
            grant.write_text('internal static class Grant {\n'
                             f'    internal const string Device = "{device}";\n'
                             f'    internal const string PublicModulus = "{modulus}";\n'
                             f'    internal const string Signature = "{encoded}";\n'
                             '}\n', encoding='ascii')
            args.extend(['/define:UNLOCK', str(grant)])
        subprocess.run(args, check=True)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open('xb') as stream:
            stream.write(exe.read_bytes())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    device_tool = commands.add_parser('device-tool', help='构建设备码程序')
    device_tool.add_argument('output', type=Path)
    issue = commands.add_parser('issue', help='按设备码签发解锁程序')
    issue.add_argument('device', help='用户设备码程序显示的 64 位设备码')
    issue.add_argument('output', type=Path)
    issue.add_argument('--key', type=Path, help='签发私钥 PEM 文件')
    args = parser.parse_args()
    if os.name != 'nt' or args.output.suffix.lower() != '.exe':
        parser.error('请在 Windows 上指定 .exe 输出文件')
    if args.output.exists():
        parser.error('输出文件已存在，请指定新的文件名')
    try:
        if args.command == 'device-tool':
            build(args.output)
        else:
            device = args.device.strip().lower()
            if not DEVICE_PATTERN.fullmatch(device):
                parser.error('设备码应为 64 位十六进制字符')
            key = args.key or Path(os.environ['LOCALAPPDATA']) / 'MiniMaxH3-Issuer/adult-video-signing.pem'
            build(args.output, device, sign(device, key))
    except (ImportError, KeyError, OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    print(args.output.resolve())


if __name__ == '__main__':
    main()
