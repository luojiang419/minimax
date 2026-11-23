"""Production startup checks for real credentials and payment images."""
import base64
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from cryptography.fernet import Fernet

from cloud_service.config import Config


class ProductionConfigTest(unittest.TestCase):
    def test_manual_recovery_needs_no_smtp_but_requires_valid_totp_and_qr(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('wechat.png', 'alipay.png'):
                Image.new('RGB', (300, 300), 'white').save(root / name)
            environment = {
                'CLOUD_ENV': 'production',
                'CLOUD_UPSTREAM_MODE': 'real',
                'CLOUD_UPSTREAM_KEY': 'sk-ml-' + 'x' * 24,
                'CLOUD_JWT_SECRET': 's' * 48,
                'CLOUD_ACCOUNT_PASSWORD_KEY': Fernet.generate_key().decode(),
                'CLOUD_ADMIN_TOTP_SECRET': base64.b32encode(os.urandom(20)).decode().rstrip('='),
                'CLOUD_SMTP_PORT': '',
                'CLOUD_DATABASE_URL': 'postgresql+psycopg://test:test@localhost/test',
                'CLOUD_OBJECT_DIR': str(root / 'objects'),
                'CLOUD_WECHAT_QR': str(root / 'wechat.png'),
                'CLOUD_ALIPAY_QR': str(root / 'alipay.png'),
            }
            with patch.dict(os.environ, environment, clear=True):
                config = Config.from_env()
                self.assertTrue(config.production)
                self.assertEqual(config.balance_mode, 'real')
                self.assertEqual(config.max_recharge_yuan, 10000)
                self.assertEqual(config.smtp_host, '')
                self.assertEqual(config.smtp_port, 587)
                os.environ['CLOUD_ACCOUNT_PASSWORD_KEY'] = ''
                with self.assertRaisesRegex(RuntimeError, 'CLOUD_ACCOUNT_PASSWORD_KEY'):
                    Config.from_env()
                os.environ['CLOUD_ACCOUNT_PASSWORD_KEY'] = environment['CLOUD_ACCOUNT_PASSWORD_KEY']
                os.environ['CLOUD_MAX_RECHARGE_YUAN'] = '1'
                self.assertEqual(Config.from_env().max_recharge_yuan, 1)
                os.environ['CLOUD_MAX_RECHARGE_YUAN'] = '0'
                with self.assertRaisesRegex(RuntimeError, 'CLOUD_MAX_RECHARGE_YUAN'):
                    Config.from_env()
                os.environ['CLOUD_MAX_RECHARGE_YUAN'] = '1'
                os.environ['CLOUD_ADMIN_TOTP_SECRET'] = 'invalid'
                with self.assertRaisesRegex(RuntimeError, 'Base32'):
                    Config.from_env()
                os.environ['CLOUD_ADMIN_TOTP_SECRET'] = environment['CLOUD_ADMIN_TOTP_SECRET']
                os.environ['CLOUD_BALANCE_MODE'] = 'mock'
                with self.assertRaisesRegex(RuntimeError, 'CLOUD_UPSTREAM_KEY'):
                    Config.from_env()
                os.environ['CLOUD_BALANCE_MODE'] = 'real'
                (root / 'wechat.png').write_bytes(b'not a QR image')
                with self.assertRaisesRegex(RuntimeError, 'PNG'):
                    Config.from_env()


if __name__ == '__main__':
    unittest.main()
