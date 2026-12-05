"""Command line tools. Run from the backend folder:

    python -m app.cli seed-roles
    python -m app.cli seed-demo                                   (synthetic data, demo mode only)
    python -m app.cli seed-dev-admin [--email E] [--password P]   (demo mode only)
    python -m app.cli bootstrap-admin [--email E] [--optional]    (any mode; first admin only)
"""
import argparse
import asyncio
import getpass
import os
import sys
from collections.abc import Mapping

from app.core.config import get_settings
from app.core.db import dispose_engine, get_sessionmaker
from app.core.errors import AppError
from app.security.users import DEV_ADMIN_EMAIL, bootstrap_admin, ensure_roles, seed_dev_admin


def bootstrap_credentials(env: Mapping[str, str], email_arg: str | None = None,
                          interactive: bool = False) -> tuple[str, str] | None:
    """Find the first-admin credentials, or None if none were provided.

    The password is never accepted as a command-line argument (it would show up in process
    lists and shell history). It comes from BOOTSTRAP_ADMIN_PASSWORD, or from a hidden prompt
    when running in a terminal.
    """
    email = (email_arg or env.get("BOOTSTRAP_ADMIN_EMAIL") or "").strip()
    password = env.get("BOOTSTRAP_ADMIN_PASSWORD") or ""
    if email and not password and interactive:
        password = getpass.getpass("Password for the new administrator: ")
    if not email or not password:
        return None
    return email, password


async def _bootstrap_admin(args: argparse.Namespace) -> int:
    creds = bootstrap_credentials(os.environ, args.email, sys.stdin.isatty())
    if creds is None:
        if args.optional:
            return 0
        print("ERROR: set BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD "
              "(or pass --email and type the password when asked).", file=sys.stderr)
        return 2
    from email_validator import EmailNotValidError, validate_email
    try:
        email = validate_email(creds[0], check_deliverability=False).normalized
    except EmailNotValidError as exc:
        print(f"ERROR: administrator email is not valid: {exc}", file=sys.stderr)
        return 2
    async with get_sessionmaker()() as session:
        try:
            user, created = await bootstrap_admin(session, email, creds[1])
        except AppError as exc:  # weak password; never echo the password itself
            print(f"ERROR: {exc.message}", file=sys.stderr)
            return 2
        await session.commit()
    if created and user is not None:
        print(f"Created administrator {user.email}. Remove BOOTSTRAP_ADMIN_PASSWORD from the "
              "environment and change the password after the first sign-in.")
    else:
        print("An administrator already exists; nothing changed.")
    return 0


async def _seed_demo() -> int:
    from app.demo.seed import DemoModeRequired
    from app.runtime import get_runtime

    try:
        summary = await get_runtime().seed_demo()
    except DemoModeRequired as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"Loaded {summary['records']} synthetic records, scored {summary['scored_cells']} cells, "
          f"raised {summary['alerts_created']} alerts.")
    for category, statuses in summary["by_category"].items():
        print(f"  {category:17} {statuses}")
    return 1 if summary["rejected"] else 0


async def _run(args: argparse.Namespace) -> int:
    settings = get_settings()
    try:
        if args.command == "seed-demo":
            return await _seed_demo()
        if args.command == "bootstrap-admin":
            return await _bootstrap_admin(args)
        async with get_sessionmaker()() as session:
            if args.command == "seed-roles":
                await ensure_roles(session)
                await session.commit()
                print("Roles ready: VIEWER, OPERATOR, ADMIN")
            else:
                try:
                    user, created, generated = await seed_dev_admin(
                        session, settings, args.email, args.password)
                except RuntimeError as exc:
                    print(f"ERROR: {exc}", file=sys.stderr)
                    return 2
                await session.commit()
                if generated:
                    print(f"Created {user.email} with password: {generated}\n"
                          "(shown once; change it for anything beyond local development)")
                elif created:
                    print(f"Created {user.email} with the password you supplied.")
                else:
                    print(f"{user.email} already exists; nothing changed.")
        return 0
    finally:
        await dispose_engine()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-roles")
    sub.add_parser("seed-demo", help="load the synthetic demo scenario (demo mode only)")
    boot = sub.add_parser("bootstrap-admin", help="create the first administrator (any mode)")
    boot.add_argument("--email", default=None)
    boot.add_argument("--optional", action="store_true",
                      help="exit quietly when no credentials are provided")
    admin = sub.add_parser("seed-dev-admin")
    admin.add_argument("--email", default=DEV_ADMIN_EMAIL)
    admin.add_argument("--password", default=None)
    sys.exit(asyncio.run(_run(parser.parse_args())))


if __name__ == "__main__":
    main()
