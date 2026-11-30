"""Operator commands. The only way to create the first admin (signup never makes admins):

    uv run python -m app.cli create-admin \
        --username ... --email ... --first-name ... --last-name ...

Prompts for the password. Further admins are promoted in-app (POST /admin/users/{id}/admin).
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from getpass import getpass

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal, engine
from app.models import AuditLog
from app.services import auth


async def create_admin(
    db: AsyncSession, username: str, email: str, first_name: str, last_name: str, password: str
) -> str:
    user = await auth.signup(db, first_name, last_name, username, email, password)
    user.is_admin, user.email_verified_at = True, datetime.now(UTC)
    db.add(
        AuditLog(actor_id=None, action="user.admin", entity_id=str(user.id), detail={"via": "cli"})
    )
    await db.commit()
    return user.username


async def _run(args: argparse.Namespace, password: str) -> str:
    try:
        async with SessionLocal() as db:
            return await create_admin(
                db, args.username, args.email, args.first_name, args.last_name, password
            )
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-admin", help="create a verified admin account")
    for flag in ("--username", "--email", "--first-name", "--last-name"):
        p.add_argument(flag, required=True)
    args = parser.parse_args(argv)

    password = getpass("Password: ")
    if getpass("Repeat password: ") != password:
        print("Passwords don't match.", file=sys.stderr)
        return 1
    try:
        username = asyncio.run(_run(args, password))
    except auth.AuthError as e:
        print(f"Error: {e.code}", file=sys.stderr)  # e.g. password_weak, username_taken
        return 1
    print(f"Admin '{username}' created.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
