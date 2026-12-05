"""Command line tools. Run from the backend folder:

    python -m app.cli seed-roles
    python -m app.cli seed-demo                                   (synthetic data, demo mode only)
    python -m app.cli seed-dev-admin [--email E] [--password P]   (demo mode only)
"""
import argparse
import asyncio
import sys

from app.core.config import get_settings
from app.core.db import dispose_engine, get_sessionmaker
from app.security.users import DEV_ADMIN_EMAIL, ensure_roles, seed_dev_admin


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
    admin = sub.add_parser("seed-dev-admin")
    admin.add_argument("--email", default=DEV_ADMIN_EMAIL)
    admin.add_argument("--password", default=None)
    sys.exit(asyncio.run(_run(parser.parse_args())))


if __name__ == "__main__":
    main()
