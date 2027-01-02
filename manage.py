"""Small maintenance CLI for HomeworkBoard.

Usage examples::

    python manage.py hash-password            # generate a password hash (prompts)
    python manage.py reset-password 90250404  # reset a student's password to default
    python manage.py migrate-passwords        # hash any legacy plaintext rows
    python manage.py check                    # inspect configuration / data status

The app also migrates legacy plaintext passwords automatically on startup unless
``AUTO_MIGRATE_PASSWORDS=0``.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys

from homeworkboard import create_app
from homeworkboard.security import hash_password, is_password_hash
from homeworkboard.services import get_services
from homeworkboard.sessions import revoke_user_sessions


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="HomeworkBoard 管理命令")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("hash-password", help="生成配置用密码哈希（从终端或标准输入读取）")
    reset = sub.add_parser("reset-password", help="将某学号的登录密码重置为默认密码")
    reset.add_argument("student_id", help="学号，例如 90250404")
    sub.add_parser("migrate-passwords", help="把 data/password.json 中的明文迁移为哈希")
    sub.add_parser("check", help="检查当前配置与数据状态")
    return parser


def _read_secret() -> str:
    if not sys.stdin.isatty():
        value = sys.stdin.readline().rstrip("\r\n")
        return value
    first = getpass.getpass("请输入要哈希的密码: ")
    second = getpass.getpass("请再次输入确认: ")
    if first != second:
        raise SystemExit("两次输入不一致，已取消。")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    app = create_app()

    with app.app_context():
        services = get_services()
        if args.command == "hash-password":
            password = _read_secret()
            if not password:
                print("密码不能为空。", file=sys.stderr)
                return 1
            print(hash_password(password))
            return 0

        if args.command == "reset-password":
            student_id = str(args.student_id).strip()
            if not student_id:
                print("学号不能为空。", file=sys.stderr)
                return 1
            if student_id not in services.auth.students().values():
                print(f"警告：学号 {student_id} 不在 data/students.json 中，仍将写入重置记录。", file=sys.stderr)
            ok, message = services.auth.reset_password(student_id, "cli")
            if ok:
                revoked = revoke_user_sessions(app, student_id)
                message += f" 已注销该学号的 {revoked} 个登录会话。"
            print(message)
            return 0 if ok else 1

        if args.command == "migrate-passwords":
            raw = services.auth._passwords.read()
            # ``AuthService.initialize`` already migrated on startup; report state.
            if isinstance(raw, dict):
                legacy = [key for key, value in raw.items() if isinstance(value, str) and value and not is_password_hash(value)]
                hashed = len(raw) - len(legacy)
                print(f"已哈希密码条目：{hashed}；仍为明文/异常的条目：{len(legacy)}。")
                if legacy:
                    print("请检查 data/password.json 的格式或备份后重新运行本命令。", file=sys.stderr)
                    return 1
                return 0
            print("data/password.json 不是 JSON 对象，请检查文件。", file=sys.stderr)
            return 1

        if args.command == "check":
            config = app.config
            print(f"DATA_DIR           = {config['DATA_DIR']}")
            print(f"STATIC_DIR         = {config['STATIC_DIR']}")
            print(f"DEBUG              = {config.get('DEBUG')}")
            print(f"HOMEWORK_MAINTENANCE = {config.get('HOMEWORK_MAINTENANCE')}")
            print(f"HOMEWORK_REQUIRE_LOGIN = {config.get('HOMEWORK_REQUIRE_LOGIN')}")
            print(f"TRUSTED_PROXIES    = {config.get('TRUSTED_PROXIES') or '(空：忽略 X-Forwarded-For，只信任 REMOTE_ADDR)'}")
            print(f"ADMIN_IPS          = {config.get('ADMIN_IPS') or '(空)'}")
            print(f"SECRET_KEY 由环境变量配置: {bool(os.environ.get('SECRET_KEY'))}")
            print(f"AI 查看密码哈希已配置: {bool(config.get('AI_SYSTEM_SEE_PASSWORD_HASH'))}")
            print(f"AI 编辑密码哈希已配置: {bool(config.get('AI_SYSTEM_EDIT_PASSWORD_HASH'))}")
            print(f"清空作业密码哈希已配置: {bool(config.get('HOMEWORK_CLEAR_PASSWORD_HASH'))}")
            print(f"学生数: {len(services.auth.students())}")
            print(f"自定义密码（哈希/明文）条目数: {len(services.auth._passwords_data())}")
            print(f"禁言 IP 数: {len(services.access._entries('banned_ips'))}")
            print(f"管理员 IP 数: {len(services.access._entries('admin_ips'))}")
            admin_accounts = services.admin.list_admins(services.auth.students())
            print(
                "管理员账号: "
                + ("、".join(f"{item['student_id']}({item['source']})" for item in admin_accounts) or "(无)")
            )
            print(f"页面保存的站点设置项: {sorted(services.settings.overrides().keys()) or '(无)'}")
            return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
