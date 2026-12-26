"""CLI for approval-first distribution. Never publishes on ingest."""

from __future__ import annotations

import argparse
import sys

from rich.console import Console
from rich.table import Table

from src.config import REPO_ROOT, get_settings
from src.publish_queue import (
    PublishStateError,
    PublishStore,
    approve_job,
    queue_job,
    run_queue,
)
from src.publishers import PLATFORMS

console = Console()


def _parse_platforms(value: str | None) -> list[str] | None:
    if not value:
        return None
    platforms = [part.strip() for part in value.split(",") if part.strip()]
    unknown = [platform for platform in platforms if platform not in PLATFORMS]
    if unknown:
        raise ValueError(f"Unknown platform(s): {', '.join(unknown)}")
    return platforms


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.publish",
        description="Stage, approve, and dry-run BablerMedia publish packets",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    queue = sub.add_parser("queue", help="Stage 04_publish packets as pending_approval")
    queue.add_argument("job_slug")
    queue.add_argument("--platforms", help="Comma-separated platforms; default is all")

    approve = sub.add_parser("approve", help="Approve queued platforms for dry-run or publish")
    approve.add_argument("job_slug")
    approve.add_argument("--platforms", required=True, help="Comma-separated platforms to approve")

    run = sub.add_parser("run", help="Dry-run approved packets; live publish requires --live")
    run.add_argument("--dry-run", action="store_true", default=True, help="Safe default path")
    run.add_argument("--live", action="store_true", help="Attempt gated live publish")
    run.add_argument("--job", dest="job_slug", help="Limit to one job slug")

    sub.add_parser("status", help="Show pending, dry-run, and published items")
    return parser


def _print_status() -> None:
    settings = get_settings()
    store = PublishStore(settings.db_path)
    rows = store.list_jobs()
    table = Table(title="Publish queue")
    table.add_column("Job")
    table.add_column("Platform")
    table.add_column("Status")
    table.add_column("Payload")
    table.add_column("External")
    if not rows:
        console.print("No publish jobs queued.")
        return
    for row in rows:
        table.add_row(
            row.job_slug,
            row.platform,
            row.status,
            row.payload_hash[:12],
            row.external_id or "",
        )
    console.print(table)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    try:
        if args.command == "queue":
            records = queue_job(
                args.job_slug,
                ready_dir=settings.ready_dir,
                publish_dir=settings.publish_dir,
                db_path=settings.db_path,
                repo_root=REPO_ROOT,
                platforms=_parse_platforms(args.platforms),
            )
            for record in records:
                console.print(
                    f"[cyan]{record.status}[/cyan] {record.job_slug}/{record.platform} "
                    f"{record.payload_hash[:12]}"
                )
            return 0
        if args.command == "approve":
            platforms = _parse_platforms(args.platforms) or []
            records = approve_job(args.job_slug, platforms, db_path=settings.db_path)
            for record in records:
                console.print(f"[green]approved[/green] {record.job_slug}/{record.platform}")
            return 0
        if args.command == "run":
            dry_run = not args.live
            results = run_queue(
                db_path=settings.db_path,
                publish_dir=settings.publish_dir,
                dry_run=dry_run,
                job_slug=args.job_slug,
            )
            for record, result in results:
                color = "green" if result.status in {"dry_run", "published", "skipped"} else "red"
                console.print(
                    f"[{color}]{record.status}[/{color}] {record.job_slug}/{record.platform}"
                )
                for warning in result.warnings:
                    console.print(f"  [yellow]{warning}[/yellow]")
                if result.error:
                    console.print(f"  [red]{result.error}[/red]")
            return 0 if all(result.status != "failed" for _, result in results) else 1
        if args.command == "status":
            _print_status()
            return 0
        parser.error(f"Unknown command {args.command}")
        return 2
    except (FileNotFoundError, PublishStateError, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        return 1


if __name__ == "__main__":
    sys.exit(main())
