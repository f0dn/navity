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
    assert any(isinstance(handler, RichHandler) for handler in logger.handlers)
    assert logger.level == logging.INFO


def test_configure_logging_verbose_sets_debug() -> None:
    logger = configure_logging(verbose=True)
    assert logger.level == logging.DEBUG
