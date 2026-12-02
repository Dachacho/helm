"""Terminal capability detection for helm.

Pure, stdlib-only, side-effect free: every function takes an optional ``env``
and/or ``stream`` so it can be tested without a real terminal. Nothing here
prints, reads files, or touches the network.

Used by ``app.py`` to pick a colour mode, decide whether Unicode frames are
safe, and refuse to draw below the minimum canvas.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping
from enum import StrEnum
from typing import TextIO

#: Smallest canvas helm renders (see docs/SPEC.md).
MIN_WIDTH = 60
MIN_HEIGHT = 18

#: The size the screen is designed and tuned for.
RECOMMENDED_WIDTH = 80
RECOMMENDED_HEIGHT = 24

#: Below this a terminal is not usable at all; sizes are clamped up to it.
MIN_SAFE_WIDTH = 20
MIN_SAFE_HEIGHT = 10

#: ``COLORTERM`` values that mean 24-bit colour.
_TRUECOLOR_VALUES = frozenset({"truecolor", "24bit"})

_DUMB_TERM = "dumb"

_UNKNOWN_TERMINAL = "unknown"


class ColorMode(StrEnum):
    """How much colour the terminal can be trusted with."""

    TRUECOLOR = "truecolor"
    COLORS_256 = "256"
    COLORS_16 = "16"
    NONE = "none"


def _environ(env: Mapping[str, str] | None) -> Mapping[str, str]:
    """Return ``env``, defaulting to the process environment."""
    return os.environ if env is None else env


def _value(env: Mapping[str, str], key: str) -> str:
    """Read a variable, treating missing and blank values the same."""
    return env.get(key, "").strip()


def inside_multiplexer(env: Mapping[str, str] | None = None) -> bool:
    """True when running under tmux or GNU screen."""
    env = _environ(env)
    return bool(_value(env, "TMUX") or _value(env, "STY"))


def color_mode(env: Mapping[str, str] | None = None) -> ColorMode:
    """Pick the colour depth to emit.

    Order matters:

    1. ``NO_COLOR`` (non-empty) wins over everything.
    2. ``TERM=dumb`` means no colour at all.
    3. ``COLORTERM`` in ``{truecolor, 24bit}`` means 24-bit colour. This is the
       only truecolor signal tmux and screen pass through intact, so it is
       trusted whether or not we are inside a multiplexer.
    4. ``TERM`` containing ``256color`` means 256 colours. Inside tmux/screen
       ``TERM`` is rewritten (``screen-256color``) but still the best hint
       left, so we keep reading it — with or without ``COLORTERM`` set.
    5. Anything else gets the classic 16 colours.
    """
    env = _environ(env)
    if env.get("NO_COLOR", ""):
        return ColorMode.NONE

    term = _value(env, "TERM").lower()
    if term == _DUMB_TERM:
        return ColorMode.NONE

    if _value(env, "COLORTERM").lower() in _TRUECOLOR_VALUES:
        return ColorMode.TRUECOLOR

    if "256color" in term:
        return ColorMode.COLORS_256

    return ColorMode.COLORS_16


def is_tty(stream: TextIO | None = None) -> bool:
    """Whether ``stream`` is attached to a terminal.

    Purely ``isatty()``: a dumb terminal is still a tty, callers combine this
    with :func:`color_mode` / :func:`supports_unicode` to decide what to draw.
    Defaults to ``sys.stdout``. Broken streams count as "not a tty".
    """
    stream = sys.stdout if stream is None else stream
    try:
        return bool(stream.isatty())
    except (AttributeError, OSError, ValueError):
        return False


def supports_unicode(env: Mapping[str, str] | None = None) -> bool:
    """Whether box-drawing characters are safe to use.

    Refused only for ``TERM=dumb``. A UTF-8 ``LC_ALL`` / ``LC_CTYPE`` / ``LANG``
    is a positive signal, but its absence is not a negative one: macOS
    terminals are UTF-8 even when ``LANG`` is unset (GUI launches) or set to
    ``C``. Assumption: Unicode is available unless the terminal says it is not.
    """
    env = _environ(env)
    if _value(env, "TERM").lower() == _DUMB_TERM:
        return False

    locale = _value(env, "LC_ALL") or _value(env, "LC_CTYPE") or _value(env, "LANG")
    # "en_US.UTF-8" and "en_US.utf8" both normalise to "en_usutf8".
    if "utf8" in locale.lower().replace("-", "").replace("_", ""):
        return True

    return True


def terminal_name(env: Mapping[str, str] | None = None) -> str:
    """Best guess at the terminal emulator, for diagnostics."""
    env = _environ(env)
    return _value(env, "TERM_PROGRAM") or _value(env, "TERM") or _UNKNOWN_TERMINAL


def _clamp(size: tuple[int, int]) -> tuple[int, int]:
    """Raise a (width, height) pair to the smallest drawable canvas."""
    width, height = int(size[0]), int(size[1])
    return (max(width, MIN_SAFE_WIDTH), max(height, MIN_SAFE_HEIGHT))


def safe_size(
    default: tuple[int, int] = (MIN_WIDTH, MIN_HEIGHT),
    stream: TextIO | None = None,
) -> tuple[int, int]:
    """Terminal size in cells, clamped to something helm can actually draw.

    Tries the given ``stream`` first (default ``sys.stdout``), then
    :func:`shutil.get_terminal_size`, and never raises: any failure falls back
    to ``default``. Both results are clamped, so callers can trust the pair.
    """
    stream = sys.stdout if stream is None else stream
    fallback = _clamp(default)

    size: os.terminal_size | None = None
    try:
        size = os.get_terminal_size(stream.fileno())
    except (AttributeError, OSError, ValueError):
        size = None

    if size is None:
        try:
            size = shutil.get_terminal_size(fallback=fallback)
        except (OSError, ValueError):
            size = os.terminal_size(fallback)

    return _clamp((size.columns, size.lines))


def too_small(width: int, height: int) -> bool:
    """True when the terminal is below helm's minimum 80x24 canvas."""
    return width < MIN_WIDTH or height < MIN_HEIGHT
