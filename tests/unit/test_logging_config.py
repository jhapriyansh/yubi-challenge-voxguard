"""Tests for logging configuration module."""

from __future__ import annotations

import logging
import sys
from io import StringIO

from voxguard.logging_config import get_logger, setup_root_logger


def test_get_logger_creates_handler():
    """Test get_logger creates a logger with handler."""
    # Use a unique logger name to avoid interference
    logger = get_logger("test_get_logger_creates_handler")

    assert isinstance(logger, logging.Logger)
    assert logger.level == logging.INFO
    assert not logger.propagate
    assert len(logger.handlers) == 1
    assert isinstance(logger.handlers[0], logging.StreamHandler)
    assert logger.handlers[0].stream == sys.stdout


def test_get_logger_reuses_existing():
    """Test get_logger returns same logger on subsequent calls."""
    logger1 = get_logger("test_get_logger_reuses_existing")
    logger2 = get_logger("test_get_logger_reuses_existing")

    assert logger1 is logger2
    # Should not add duplicate handlers
    assert len(logger1.handlers) == 1


def test_get_logger_different_names():
    """Test get_logger creates different loggers for different names."""
    logger1 = get_logger("test_logger_1")
    logger2 = get_logger("test_logger_2")

    assert logger1 is not logger2
    assert logger1.name == "test_logger_1"
    assert logger2.name == "test_logger_2"


def test_get_logger_format():
    """Test logger output format."""
    logger = get_logger("test_get_logger_format")
    handler = logger.handlers[0]

    # Check formatter
    assert handler.formatter is not None
    assert handler.formatter._fmt == "%(message)s"


def test_setup_root_logger():
    """Test setup_root_logger configures root logger."""
    # Capture stdout
    old_stdout = sys.stdout
    sys.stdout = StringIO()

    # Reset root logger
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.setLevel(logging.NOTSET)

    try:
        setup_root_logger()

        root_logger = logging.getLogger()
        assert root_logger.level == logging.INFO
        assert len(root_logger.handlers) >= 1
        assert isinstance(root_logger.handlers[0], logging.StreamHandler)
    finally:
        sys.stdout = old_stdout


def test_setup_root_logger_idempotent():
    """Test setup_root_logger can be called multiple times."""
    old_stdout = sys.stdout
    sys.stdout = StringIO()

    try:
        setup_root_logger()
        setup_root_logger()

        root_logger = logging.getLogger()
        # basicConfig only configures once
        assert len(root_logger.handlers) >= 1
    finally:
        sys.stdout = old_stdout


def test_logger_output():
    """Test logger produces expected output."""
    old_stdout = sys.stdout
    sys.stdout = StringIO()

    try:
        logger = get_logger("test_logger_output")
        logger.info("Test message")

        output = sys.stdout.getvalue()
        assert "Test message" in output
    finally:
        sys.stdout = old_stdout


def test_logger_propagate_false():
    """Test logger propagate is False to prevent duplicate output."""
    logger = get_logger("test_logger_propagate")
    assert logger.propagate is False
