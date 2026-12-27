"""Navity CLI — queue downloads for the background service or run one immediately.

The library path lives in the service config (set via ``navity service install``), not
on individual queue commands.

Commands:
    add URL               enqueue a YouTube playlist / album / song URL
    list                  show queued, running, completed and failed jobs
    status [JOB_ID]       show queue / worker status or one job
    remove JOB_ID...      remove jobs that are not running
    retry JOB_ID...       requeue failed jobs
    run URL               resolve, download and write immediately (foreground, Rich bars)
    worker                foreground worker loop used by the systemd service
    discover on|off       toggle automatic related-album discovery when idle
    service ACTION        install / control the systemd user (or system) service
"""

from __future__ import annotations

import argparse
import json
import sys

from rich.console import Console

from navity import config as service_config
from navity import paths
from navity import queue as queue_store
from navity import systemd, worker
from navity.errors import NavityError, ServiceError
from navity.log import configure_logging
from navity.phases import download, library, resolve
from navity.progress import ProgressTracker, make_progress


def _add_verbose(parser: argparse.ArgumentParser, *, suppress_default: bool = False) -> None:
    kwargs = {"default": argparse.SUPPRESS} if suppress_default else {"default": 0}
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        help="enable debug logging (repeat for more detail)",
        **kwargs,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="navity",
        description="Queue YouTube Music downloads and write them to a Navidrome library.",
    )
    _add_verbose(parser)
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    add = subparsers.add_parser(
        "add",
        aliases=["enqueue"],
        help="enqueue a YouTube playlist, album or song URL",
        description=(
            "Enqueue a download. A song URL resolves to the album it belongs to; "
            "the whole album is saved."
        ),
    )
    add.add_argument("url", help="YouTube playlist, album or song URL")
    _add_verbose(add, suppress_default=True)

    listing = subparsers.add_parser("list", aliases=["ls"], help="list queue jobs")
    listing.add_argument(
        "--status",
        choices=["queued", "running", "completed", "failed"],
        help="only show jobs with this status",
    )
    listing.add_argument("--json", action="store_true", dest="as_json", help="JSON output")
    _add_verbose(listing, suppress_default=True)

    status = subparsers.add_parser("status", help="show queue/worker status or one job")
    status.add_argument("job_id", nargs="?", help="job id to inspect")
    status.add_argument("--json", action="store_true", dest="as_json", help="JSON output")
    _add_verbose(status, suppress_default=True)

    remove = subparsers.add_parser(
        "remove", aliases=["rm"], help="remove queued/completed/failed jobs"
    )
    remove.add_argument("job_ids", nargs="+", metavar="JOB_ID")
    _add_verbose(remove, suppress_default=True)

    retry = subparsers.add_parser("retry", help="requeue failed jobs")
    retry.add_argument("job_ids", nargs="+", metavar="JOB_ID")
    _add_verbose(retry, suppress_default=True)

    run = subparsers.add_parser(
        "run",
        help="run one URL immediately in the foreground (no queue)",
        description=(
            "Resolve a playlist, download tagged audio and write it into a Navidrome "
            "library right now, showing Rich progress bars."
        ),
    )
    run.add_argument("url", help="YouTube playlist, album or song URL")
    _add_verbose(run, suppress_default=True)

    worker_parser = subparsers.add_parser(
        "worker", help="run the background queue worker (normally via systemd)"
    )
    worker_parser.add_argument(
        "--once",
        action="store_true",
        help="process all currently queued jobs, then exit",
    )
    worker_parser.add_argument(
        "--poll-interval",
        type=float,
        default=2.0,
        metavar="SECONDS",
        help="fallback polling interval when waiting for new jobs (default: 2)",
    )
    worker_parser.add_argument(
        "--progress",
        action="store_true",
        help="show Rich progress bars while processing jobs",
    )
    _add_verbose(worker_parser, suppress_default=True)

    discover = subparsers.add_parser(
        "discover",
        help="turn automatic related-album discovery on or off",
        description=(
            "When enabled, the worker discovers albums related to the existing library "
            "whenever its queue drains."
        ),
    )
    discover.add_argument(
        "state",
        nargs="?",
        default="status",
        choices=["on", "off", "status"],
        help="enable, disable, or show the current discovery setting",
    )
    _add_verbose(discover, suppress_default=True)

    service = subparsers.add_parser("service", help="manage the systemd service")
    service.add_argument(
        "action",
        choices=["install", "uninstall", "unit", "start", "stop", "restart", "status"],
        help="action to perform",
    )
    service.add_argument(
        "library_path",
        nargs="?",
        metavar="LIBRARY",
        help="Navidrome library directory (required for install; optional for unit)",
    )
    service.add_argument(
        "--library",
        dest="library_option",
        metavar="PATH",
        help="Navidrome library directory (alias for LIBRARY)",
    )
    service.add_argument(
        "--system",
        action="store_true",
        help="use the system systemd unit instead of the user unit",
    )
    service.add_argument(
        "--no-start",
        action="store_true",
        help="with install: enable the service but do not start it now",
    )
    _add_verbose(service, suppress_default=True)

    return parser


def _print_jobs(jobs, console: Console, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps([job.model_dump(mode="json") for job in jobs], indent=2))
        return
    if not jobs:
        console.print("No jobs.")
        return
    for job in jobs:
        stage = job.stage or "-"
        console.print(f"{job.id}  {job.status:<9}  {stage:<13}  {job.url}")
        if job.error:
            console.print(f"    error: {job.error}")


def _print_job(job, console: Console) -> None:
    rows = [
        ("ID", job.id),
        ("Status", job.status),
        ("Stage", job.stage or ""),
        ("URL", job.url),
        ("Created", job.created_at),
        ("Started", job.started_at or ""),
        ("Finished", job.finished_at or ""),
        ("Attempts", str(job.attempts)),
        ("Title", job.title or ""),
        ("Tracks", "" if job.total_tracks is None else str(job.total_tracks)),
        ("Error", job.error or ""),
    ]
    for key, value in rows:
        console.print(f"{key}: {value}")


def _cmd_run(args, console: Console, err_console: Console) -> None:
    library_path = service_config.configured_library_path(paths.SERVICE_CONFIG_FILE)
    progress = make_progress(err_console)
    tracker = ProgressTracker(progress)
    with progress:
        resolution = resolve.phase_resolve(args.url, progress=tracker)
        download.phase_download(resolution, progress=tracker)
        lib = library.phase_library(resolution, library_path, progress=tracker)
    console.print(f"Navidrome library written → {lib}")


def _service_library_arg(args) -> str | None:
    positional = getattr(args, "library_path", None)
    option = getattr(args, "library_option", None)
    if positional and option and positional != option:
        raise ServiceError("Pass the library path once (positional or --library)")
    return option or positional


def _cmd_service(args, console: Console) -> None:
    user = not args.system
    library_path = _service_library_arg(args)
    if args.action == "unit":
        if library_path is None:
            try:
                config = service_config.load_config(paths.SERVICE_CONFIG_FILE)
            except NavityError:
                config = None
            if config is not None:
                library_path = config.library_path
        sys.stdout.write(systemd.render_unit(system=args.system, library_path=library_path))
        return
    if args.action == "install":
        if not library_path:
            raise ServiceError("A library path is required: navity service install <library_path>")
        path = systemd.install_service(
            library_path=library_path,
            user=user,
            start=not args.no_start,
        )
        console.print(f"Installed systemd unit → {path}")
        return
    if args.action == "uninstall":
        path = systemd.uninstall_service(user=user)
        console.print(f"Removed systemd unit → {path}")
        return
    result = systemd.control_service(args.action, user=user)
    output = getattr(result, "stdout", "") or ""
    errors = getattr(result, "stderr", "") or ""
    if output:
        sys.stdout.write(output)
    if errors:
        sys.stderr.write(errors)
    if args.action != "status":
        console.print(f"Service {args.action}: ok")


def run(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    err_console = Console(stderr=True)
    console = Console()
    logger = configure_logging(verbose=args.verbose > 0, console=err_console)

    if not getattr(args, "command", None):
        parser.error("a command is required")

    try:
        command = args.command
        store = queue_store.default_store()
        if command in {"add", "enqueue"}:
            job = store.add_job(args.url)
            console.print(f"Queued job {job.id}")
        elif command in {"list", "ls"}:
            _print_jobs(
                store.list_jobs(status=args.status),
                console,
                as_json=args.as_json,
            )
        elif command == "status":
            if args.job_id:
                job = store.get_job(args.job_id)
                if job is None:
                    raise NavityError(f"No job with id {args.job_id}")
                if args.as_json:
                    print(json.dumps(job.model_dump(mode="json"), indent=2))
                else:
                    _print_job(job, console)
            else:
                counts = store.status_counts()
                running = queue_store.worker_is_running(store.worker_lock_path)
                if args.as_json:
                    print(
                        json.dumps(
                            {
                                "worker": "running" if running else "stopped",
                                "counts": counts,
                            },
                            indent=2,
                        )
                    )
                else:
                    console.print(
                        "Queue: "
                        f"{counts.get('queued', 0)} queued, "
                        f"{counts.get('running', 0)} running, "
                        f"{counts.get('completed', 0)} completed, "
                        f"{counts.get('failed', 0)} failed"
                    )
                    console.print(f"Worker: {'running' if running else 'stopped'}")
        elif command in {"remove", "rm"}:
            for job_id in args.job_ids:
                store.remove_job(job_id)
                console.print(f"Removed job {job_id}")
        elif command == "retry":
            for job_id in args.job_ids:
                store.retry_job(job_id)
                console.print(f"Requeued job {job_id}")
        elif command == "discover":
            if args.state == "on":
                service_config.set_discover(True, store.config_path)
                store.notify()
                console.print("Discovery: on")
            elif args.state == "off":
                service_config.set_discover(False, store.config_path)
                store.notify()
                console.print("Discovery: off")
            else:
                config = service_config.load_config(store.config_path)
                enabled = bool(config and config.discover)
                console.print(f"Discovery: {'on' if enabled else 'off'}")
        elif command == "run":
            _cmd_run(args, console, err_console)
        elif command == "worker":
            worker.run_worker(
                once=args.once,
                poll_interval=args.poll_interval,
                show_progress=args.progress,
            )
        elif command == "service":
            _cmd_service(args, console)
        else:  # pragma: no cover - argparse enforces known commands
            parser.error(f"unknown command: {command}")
    except NavityError as exc:
        logger.error("Error: %s", exc)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        logger.error("Cancelled")
        raise SystemExit(130) from None
    except Exception as exc:
        logger.exception("Unexpected error: %s", exc)
        raise SystemExit(1) from None


if __name__ == "__main__":
    run()
