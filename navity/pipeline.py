"""YouTube Music metadata → Navidrome library.

Phases:
    resolve   — collect all albums of a playlist (or of a song's album) and save every song
    download  — download the audio of the resolved tracks via yt-dlp
    library   — write the resolved tracks into a Navidrome-compatible library

Usage:
    python -m navity.pipeline <youtube_url> <library_path>

``<youtube_url>`` can be any YouTube url: a playlist, an album or a single song. A song
resolves to the album it belongs to (the whole album is then saved, like a playlist would).
"""

import argparse

from rich.console import Console

from navity.errors import NavityError
from navity.log import configure_logging
from navity.phases import download, library, resolve


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="navity",
        description="Include proper song metadata in YouTube Music.",
    )
    parser.add_argument("url", nargs="?", help="YouTube playlist, album or song URL")
    parser.add_argument(
        "library_path",
        nargs="?",
        help="path to the Navidrome library directory to write to",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="enable debug logging (repeat for more detail)",
    )
    return parser


def run(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    logger = configure_logging(verbose=args.verbose > 0)
    console = Console()

    try:
        if not args.url or not args.library_path:
            parser.error("url and library_path are required")

        resolution = resolve.phase_resolve(args.url)
        download.phase_download(resolution)
        lib = library.phase_library(resolution, args.library_path)
        console.print(f"\nNavidrome library written → {lib}")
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
