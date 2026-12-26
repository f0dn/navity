"""Logging setup. Libraries stay quiet by default; the CLI configures Rich output."""

import logging

from rich.console import Console
from rich.logging import RichHandler


def configure_logging(
    *,
    verbose: bool = False,
    console: Console | None = None,
) -> logging.Logger:
    """Configure the ``navity`` logger with a Rich handler for CLI output."""
    logger = logging.getLogger("navity")
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logger.propagate = False
    logger.handlers.clear()
    handler = RichHandler(
        console=console or Console(stderr=True),
        show_time=False,
        show_level=False,
        show_path=False,
        markup=False,
        rich_tracebacks=True,
    )
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    return logger
