"""Logging configuration."""

import logging

from rich.logging import RichHandler

from navity.log import configure_logging


def test_default_logging_is_quiet(capsys) -> None:
    logging.getLogger("navity.test").info("should not show")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_configure_logging_uses_rich_handler() -> None:
    logger = configure_logging(verbose=False)
    handlers = [handler for handler in logger.handlers if isinstance(handler, RichHandler)]
    assert handlers
    assert handlers[0]._log_render.show_level is False
    assert handlers[0].markup is False
    assert logger.level == logging.INFO


def test_configure_logging_verbose_sets_debug() -> None:
    logger = configure_logging(verbose=True)
    assert logger.level == logging.DEBUG
