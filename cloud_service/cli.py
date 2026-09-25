"""Create or update a cloud administrator without default credentials."""
from __future__ import annotations

import argparse
from getpass import getpass
from uuid import uuid4

from sqlalchemy import select

from .config import Config
from .db import User, Wallet, make_session_factory
from .security import hash_password


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate")
    admin_command = commands.add_parser("create-admin")
    admin_command.add_argument("--email", required=True)
    admin_command.add_argument("--name", default="管理员")
    args = parser.parse_args()
    config = Config.from_env()
    if args.command == "migrate":
        make_session_factory(config.database_url)
        print("云服务数据库结构已迁移到版本 4。")
        return
    password = getpass("管理员密码（至少 10 位）：")
    if len(password) < 10:
        parser.error("管理员密码至少 10 位")
    factory = make_session_factory(config.database_url)
    with factory() as session:
        existing = session.scalar(select(User).where(User.email == args.email.lower()))
        if existing and existing.role != "admin":
            parser.error("该邮箱已有普通用户账号，禁止直接提权")
        if existing:
            existing.password_hash = hash_password(password)
            existing.active = True
        else:
            user_id = str(uuid4())
            session.add(User(id=user_id, email=args.email.lower(), name=args.name, password_hash=hash_password(password), role="admin"))
            session.add(Wallet(user_id=user_id, available=0, reserved=0))
        session.commit()
    print("管理员账号已保存；生产登录还需要动态验证码。")


if __name__ == "__main__":
    main()
