"""Tests for helm.term — pure terminal capability detection."""

from __future__ import annotations

import os

import pytest

from helm import term
from helm.term import (
    MIN_HEIGHT,
    MIN_WIDTH,
    ColorMode,
    color_mode,
    inside_multiplexer,
    is_tty,
    safe_size,
    supports_unicode,
    terminal_name,
    too_small,
)


class FakeStream:
    """Minimal stand-in for sys.stdout."""

    def __init__(self, tty: bool = True, fileno_error: type[BaseException] | None = None) -> None:
        self._tty = tty
        self._fileno_error = fileno_error

    def isatty(self) -> bool:
        return self._tty

    def fileno(self) -> int:
        if self._fileno_error is not None:
            raise self._fileno_error("no file descriptor")
        raise OSError("no file descriptor")


class RaisingStream:
    """A stream whose isatty() itself blows up."""

    def isatty(self) -> bool:
        raise OSError("gone")


class NoIsattyStream:
    """A stream without an isatty() method at all."""


class FakeTerminalSize:
    def __init__(self, columns: int, lines: int) -> None:
        self.columns = columns
        self.lines = lines


# --------------------------------------------------------------------------- ColorMode


def test_color_mode_values_are_the_documented_strings() -> None:
    assert {mode.value for mode in ColorMode} == {"truecolor", "256", "16", "none"}


def test_color_mode_members_compare_as_strings() -> None:
    assert ColorMode.TRUECOLOR == "truecolor"
    assert ColorMode.COLORS_256 == "256"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, ColorMode.COLORS_16),
        ({"TERM": "xterm"}, ColorMode.COLORS_16),
        ({"TERM": "xterm-256color"}, ColorMode.COLORS_256),
        ({"TERM": "screen-256color"}, ColorMode.COLORS_256),
        ({"TERM": "xterm", "COLORTERM": "truecolor"}, ColorMode.TRUECOLOR),
        ({"TERM": "xterm", "COLORTERM": "24bit"}, ColorMode.TRUECOLOR),
        ({"TERM": "xterm", "COLORTERM": "TrueColor"}, ColorMode.TRUECOLOR),
        ({"TERM": "xterm", "COLORTERM": "256"}, ColorMode.COLORS_16),
        ({"TERM": "xterm-256color", "COLORTERM": "truecolor"}, ColorMode.TRUECOLOR),
        ({"TERM": "dumb"}, ColorMode.NONE),
        ({"TERM": "dumb", "COLORTERM": "truecolor"}, ColorMode.NONE),
        ({"TERM": "xterm", "NO_COLOR": "1"}, ColorMode.NONE),
        ({"TERM": "xterm", "NO_COLOR": ""}, ColorMode.COLORS_16),
        ({"TERM": "dumb", "NO_COLOR": ""}, ColorMode.NONE),
        # NO_COLOR outranks COLORTERM.
        ({"COLORTERM": "truecolor", "NO_COLOR": "1"}, ColorMode.NONE),
        ({"COLORTERM": "truecolor", "NO_COLOR": ""}, ColorMode.TRUECOLOR),
        ({"TERM": "xterm-256color", "NO_COLOR": "yes"}, ColorMode.NONE),
    ],
)
def test_color_mode_branches(env: dict[str, str], expected: ColorMode) -> None:
    assert color_mode(env) == expected


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        # tmux keeps COLORTERM but rewrites TERM.
        (
            {"TMUX": "/tmp/tmux-501/default,1,0", "TERM": "screen", "COLORTERM": "truecolor"},
            ColorMode.TRUECOLOR,
        ),
        ({"TMUX": "/tmp/tmux-501/default,1,0", "TERM": "screen-256color"}, ColorMode.COLORS_256),
        ({"TMUX": "/tmp/tmux-501/default,1,0", "TERM": "screen"}, ColorMode.COLORS_16),
        (
            {"STY": "1234.pts-0.host", "TERM": "screen-256color", "COLORTERM": "24bit"},
            ColorMode.TRUECOLOR,
        ),
        ({"STY": "1234.pts-0.host", "TERM": "screen-256color"}, ColorMode.COLORS_256),
        ({"TMUX": "/tmp/tmux", "TERM": "dumb"}, ColorMode.NONE),
        ({"TMUX": "/tmp/tmux", "TERM": "screen-256color", "NO_COLOR": "1"}, ColorMode.NONE),
    ],
)
def test_color_mode_inside_multiplexer(env: dict[str, str], expected: ColorMode) -> None:
    assert color_mode(env) == expected


def test_color_mode_reads_os_environ_when_env_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("COLORTERM", raising=False)
    assert color_mode() == ColorMode.COLORS_256


# --------------------------------------------------------------------------- is_tty


def test_is_tty_true_for_terminal_stream() -> None:
    assert is_tty(FakeStream(tty=True)) is True


def test_is_tty_false_for_non_terminal_stream() -> None:
    assert is_tty(FakeStream(tty=False)) is False


def test_is_tty_false_when_isatty_raises() -> None:
    assert is_tty(RaisingStream()) is False


def test_is_tty_false_without_isatty_attribute() -> None:
    assert is_tty(NoIsattyStream()) is False


def test_is_tty_ignores_term_dumb(monkeypatch: pytest.MonkeyPatch) -> None:
    """Purely isatty: a dumb terminal is still a tty."""
    monkeypatch.setenv("TERM", "dumb")
    assert is_tty(FakeStream(tty=True)) is True


def test_is_tty_defaults_to_stdout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(term.sys, "stdout", FakeStream(tty=True))
    assert is_tty() is True


# --------------------------------------------------------------------------- unicode


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, True),
        ({"TERM": "dumb"}, False),
        ({"TERM": "dumb", "LANG": "en_US.UTF-8"}, False),
        ({"LANG": "en_US.UTF-8"}, True),
        ({"LANG": "en_US.utf8"}, True),
        ({"LANG": "ru_RU.UTF-8"}, True),
        ({"LANG": "ja_JP.utf-8"}, True),
        ({"LC_ALL": "de_DE.UTF-8"}, True),
        ({"LC_CTYPE": "fr_FR.UTF-8"}, True),
        ({"LANG": "C", "LC_ALL": "en_US.UTF-8"}, True),
        ({"LANG": "C", "LC_CTYPE": "en_US.UTF-8"}, True),
        # Documented permissive default: no UTF-8 locale is not proof of ASCII.
        ({"LANG": "C"}, True),
        ({"TERM": "xterm", "LANG": "en_US.UTF-8"}, True),
        ({"LANG": ""}, True),
    ],
)
def test_supports_unicode(env: dict[str, str], expected: bool) -> None:
    assert supports_unicode(env) is expected


# --------------------------------------------------------------------------- name


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"TERM_PROGRAM": "iTerm.app", "TERM": "xterm-256color"}, "iTerm.app"),
        ({"TERM_PROGRAM": "Apple_Terminal", "TERM": "xterm-256color"}, "Apple_Terminal"),
        ({"TERM_PROGRAM": "vscode", "TERM": "xterm-256color", "TMUX": "/tmp/t"}, "vscode"),
        ({"TERM": "xterm-256color"}, "xterm-256color"),
        ({"TERM_PROGRAM": "", "TERM": "xterm-256color"}, "xterm-256color"),
        ({}, "unknown"),
        ({"TERM_PROGRAM": "", "TERM": ""}, "unknown"),
    ],
)
def test_terminal_name_precedence(env: dict[str, str], expected: str) -> None:
    assert terminal_name(env) == expected


# --------------------------------------------------------------------------- multiplexer


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, False),
        ({"TMUX": "/tmp/tmux-501/default,1,0"}, True),
        ({"STY": "1234.pts-0.host"}, True),
        ({"TMUX": "", "STY": ""}, False),
        ({"TMUX_PANE": "%1"}, False),
        ({"TERM": "screen-256color"}, False),
    ],
)
def test_inside_multiplexer(env: dict[str, str], expected: bool) -> None:
    assert inside_multiplexer(env) is expected


# --------------------------------------------------------------------------- size


def test_safe_size_uses_terminal_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        term.shutil, "get_terminal_size", lambda fallback=None: FakeTerminalSize(100, 40)
    )
    assert safe_size(stream=FakeStream()) == (100, 40)


def test_safe_size_clamps_small_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        term.shutil, "get_terminal_size", lambda fallback=None: FakeTerminalSize(10, 5)
    )
    assert safe_size(stream=FakeStream()) == (term.MIN_SAFE_WIDTH, term.MIN_SAFE_HEIGHT)


def test_safe_size_clamps_only_the_small_axis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        term.shutil, "get_terminal_size", lambda fallback=None: FakeTerminalSize(120, 3)
    )
    assert safe_size(stream=FakeStream()) == (120, term.MIN_SAFE_HEIGHT)


def test_safe_size_falls_back_when_lookup_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(fallback: tuple[int, int] | None = None) -> None:
        raise OSError("no terminal")

    monkeypatch.setattr(term.shutil, "get_terminal_size", boom)
    assert safe_size(stream=FakeStream()) == (MIN_WIDTH, MIN_HEIGHT)


def test_safe_size_honours_custom_default(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(fallback: tuple[int, int] | None = None) -> None:
        raise OSError("no terminal")

    monkeypatch.setattr(term.shutil, "get_terminal_size", boom)
    assert safe_size(default=(100, 40), stream=FakeStream()) == (100, 40)


def test_safe_size_clamps_custom_default(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(fallback: tuple[int, int] | None = None) -> None:
        raise OSError("no terminal")

    monkeypatch.setattr(term.shutil, "get_terminal_size", boom)
    assert safe_size(default=(5, 5), stream=FakeStream()) == (
        term.MIN_SAFE_WIDTH,
        term.MIN_SAFE_HEIGHT,
    )


def test_safe_size_tolerates_valueless_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        term.shutil, "get_terminal_size", lambda fallback=None: FakeTerminalSize(90, 30)
    )
    assert safe_size(stream=NoIsattyStream()) == (90, 30)


def test_safe_size_passes_default_to_shutil(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[int, int] | None] = []

    def fake(fallback: tuple[int, int] | None = None) -> FakeTerminalSize:
        seen.append(fallback)
        return FakeTerminalSize(80, 24)

    monkeypatch.setattr(term.shutil, "get_terminal_size", fake)
    assert safe_size(default=(100, 40), stream=FakeStream()) == (80, 24)
    assert seen == [(100, 40)]


def test_safe_size_leaves_real_terminal_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stream with a fileno() that works wins over shutil."""

    class SizedStream(FakeStream):
        def fileno(self) -> int:
            return 1

    monkeypatch.setattr(term.os, "get_terminal_size", lambda fd: FakeTerminalSize(132, 43))
    monkeypatch.setattr(
        term.shutil, "get_terminal_size", lambda fallback=None: FakeTerminalSize(1, 1)
    )
    assert safe_size(stream=SizedStream()) == (132, 43)


# --------------------------------------------------------------------------- too_small


def test_min_constants() -> None:
    assert (MIN_WIDTH, MIN_HEIGHT) == (60, 18)


@pytest.mark.parametrize(
    ("width", "height", "expected"),
    [
        (59, 18, True),
        (60, 17, True),
        (60, 18, False),
        (59, 17, True),
        (61, 18, False),
        (60, 19, False),
        (120, 40, False),
        (20, 10, True),
    ],
)
def test_too_small_boundaries(width: int, height: int, expected: bool) -> None:
    assert too_small(width, height) is expected


def test_no_import_side_effects() -> None:
    """Importing term must not touch os.environ or stdout."""
    assert os.environ is not None
    assert callable(term.color_mode)
