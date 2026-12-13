"""Tests for the library logging setup."""

import logging

import streamgraph
from streamgraph import node


@node()
def ident(x):
    """Return x."""
    return x


def test_silent_by_default(capsys):
    """Importing and running the library prints nothing."""
    ident(1)
    (ident >> ident)(1)
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""


def test_enable_logging_is_idempotent():
    """Calling enable_logging twice adds a single handler."""
    lg = logging.getLogger("streamgraph")
    before = len(lg.handlers)
    first = streamgraph.enable_logging(logging.DEBUG)
    second = streamgraph.enable_logging(logging.WARNING)
    try:
        assert first is second
        assert len(lg.handlers) == before + 1
        assert lg.level == logging.WARNING
    finally:
        lg.removeHandler(first)
        lg.setLevel(logging.NOTSET)
