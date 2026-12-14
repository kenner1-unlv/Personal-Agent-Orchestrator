"""Operator-only PostgreSQL provisioning. No Telegram imports, token use or model calls."""

import argparse
from pathlib import Path

import psycopg
from psycopg import sql

from pao.chat_config import private_text
from pao.schema import apply_migrations, connect, plan_migrations


def provision(admin_dsn: str, deploy_password: str, runtime_password: str):
    # Reserved names: refuse collisions rather than taking over an unrelated project/database.
    with connect(admin_dsn, autocommit=True) as c:
        if (
            c.execute("SELECT 1 FROM pg_database WHERE datname='pao'").fetchone()
            or c.execute(
                "SELECT 1 FROM pg_roles WHERE rolname IN ('pao_deployer','pao_bot')"
            ).fetchone()
        ):
            raise ValueError("pao_already_provisioned")
        with c.transaction():
            for name, password in (
                ("pao_deployer", deploy_password),
                ("pao_bot", runtime_password),
            ):
                if not password or len(password) > 256 or any(ch in password for ch in "\r\n"):
                    raise ValueError("invalid_password_file")
                c.execute(
                    sql.SQL(
                        "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                        "NOREPLICATION PASSWORD {}"
                    ).format(sql.Identifier(name), sql.Literal(password))
                )
        c.execute("CREATE DATABASE pao OWNER pao_deployer")
        c.execute("REVOKE ALL ON DATABASE pao FROM PUBLIC")
        c.execute("GRANT CONNECT ON DATABASE pao TO pao_bot")


def grant_chat(dsn: str):
    """Run by the schema owner AFTER explicit chat schema installation, not by the bot."""
    with connect(dsn) as c:
        c.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        c.execute("REVOKE ALL ON SCHEMA pao_chat FROM PUBLIC")
        c.execute("GRANT USAGE ON SCHEMA pao_chat TO pao_bot")
        c.execute("GRANT SELECT ON pao_chat.migrations TO pao_bot")
        c.execute("GRANT SELECT, UPDATE(paused,next_offset) ON pao_chat.settings TO pao_bot")
        c.execute("GRANT SELECT,INSERT,UPDATE ON pao_chat.inbox TO pao_bot")


def main():
    parser = argparse.ArgumentParser(description="Private operator database setup; no bot traffic")
    parser.add_argument("--database-file", type=Path, required=True)
    parser.add_argument("--action", choices=["provision", "migrate", "grant-chat"], required=True)
    parser.add_argument("--deploy-password-file", type=Path)
    parser.add_argument("--runtime-password-file", type=Path)
    args = parser.parse_args()
    try:
        dsn = private_text(args.database_file)
        if args.action == "provision":
            if args.deploy_password_file is None or args.runtime_password_file is None:
                raise ValueError("password_files_required")
            provision(
                dsn,
                private_text(args.deploy_password_file),
                private_text(args.runtime_password_file),
            )
        elif args.action == "migrate":
            apply_migrations(dsn, plan_migrations(dsn))
        else:
            grant_chat(dsn)
        print("database_operation_verified", flush=True)
    except (OSError, ValueError, psycopg.Error):
        raise SystemExit("database_operation_failed; private diagnostics withheld") from None


if __name__ == "__main__":
    main()
