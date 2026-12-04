"""Pure text helpers for a Rich/Textual screen: measuring, cutting, padding, ages.

Everything here is display-width aware (wide CJK/emoji = 2 cells, combining
marks = 0), never raises on empty strings or silly widths, and never prints.
The only non-stdlib dependency is ``rich.cells.cell_len``, which ships with
Textual.

ANSI policy: measurement ignores escape sequences (``strip_ansi`` first), and
truncating a string that contains ANSI returns the equivalent plain string.
That may drop colour but never leaves a half-written escape sequence behind.
"""

from __future__ import annotations

import re

from rich.cells import cell_len

__all__ = [
    "cell_width",
    "fit",
    "humanize_age",
    "humanize_minutes",
    "pad_right",
    "plural",
    "sanitize_text",
    "strip_ansi",
    "truncate",
]

# CSI (``ESC [ ... final``), OSC (``ESC ] ... BEL | ST``) and two-character
# escapes. The OSC payload is matched lazily so a title string cannot swallow
# the rest of the line.
_ANSI_RE: re.Pattern[str] = re.compile(
    r"""
    \x1b
    (?:
        \[ [0-?]* [ -/]* [@-~]       # CSI: colours, cursor moves, private modes
      | \] .*? (?:\x07 | \x1b\\)     # OSC: window titles, hyperlinks
      | [@-Z\\-_]                    # single-character escapes
    )
    """,
    re.VERBOSE | re.DOTALL,
)


def strip_ansi(text: str) -> str:
    """Return ``text`` with CSI/OSC escape sequences removed."""
    if not text:
        return ""
    return _ANSI_RE.sub("", text)


# C0 controls except tab (``\x09``) and newline (``\x0a``), plus DEL and the C1
# block. A note is data, not a terminal stream: an ESC or a BEL that survives a
# load, a paste or a save can wipe the screen from inside a line.
_CONTROL_RE: re.Pattern[str] = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def sanitize_text(text: str, *, keep_newlines: bool = True) -> str:
    """Drop C0/C1 controls, expand tabs to two spaces, keep joiners.

    The removed bytes are ``\\x00-\\x08``, ``\\x0b-\\x1f`` and
    ``\\x7f-\\x9f``. The tab becomes the two spaces the ``tab`` key types.
    Everything else is preserved: U+200B/U+200C/U+200D/U+200E, U+2028/U+2029,
    combining marks and emoji ZWJ sequences are text, not control.

    ``keep_newlines`` defaults to True for a buffer or a paste; pass ``False``
    for one note line, where a newline would silently become a second line.

    A string with nothing to change is returned as the **same object**, not a
    copy: saving a clean 50k-line note costs pointers, not 50k new strings.
    ``str.isprintable`` is the fast path for ordinary text; the scan below also
    covers joiners, emoji and a newline that is being kept, which
    ``isprintable`` calls non-printable.
    """
    if not text:
        return ""
    # A plain printable line is the common case on load and on save; one C-level
    # scan keeps a 50k-line note's open cost where it was.
    if text.isprintable():
        return text
    # Nothing this function would change: no tab, no control, and (for a single
    # note line) no newline to remove. Return the original object.
    if (
        "\t" not in text
        and _CONTROL_RE.search(text) is None
        and (keep_newlines or "\n" not in text)
    ):
        return text
    cleaned = _CONTROL_RE.sub("", text)
    if not keep_newlines:
        cleaned = cleaned.replace("\n", "")
    return cleaned.replace("\t", "  ")


def cell_width(text: str) -> int:
    """Display width of ``text`` in terminal cells, ignoring ANSI escapes."""
    if not text:
        return 0
    return cell_len(strip_ansi(text))


_REGIONAL_INDICATORS = range(0x1F1E6, 0x1F200)


def _is_regional_indicator(char: str) -> bool:
    """True for the flag letters U+1F1E6..U+1F1FF (a pair renders one flag)."""
    return ord(char) in _REGIONAL_INDICATORS


def _regional_run(cut: str) -> int:
    """How many regional indicators end ``cut``."""
    run = 0
    for char in reversed(cut):
        if not _is_regional_indicator(char):
            break
        run += 1
    return run


def _ends_mid_cluster(cut: str) -> bool:
    """True if ``cut`` ends on a joiner or half of a flag pair.

    A flag is two regional indicators, so a run of them ending at the cut is
    half a pair only when the run is odd: an even run is whole flags, however
    many there are. Reading "regional indicator followed by another" as half a
    pair erased a run of flags one indicator at a time.
    """
    if not cut:
        return False
    if cut[-1] == "\u200d":  # zero-width joiner
        return True
    return _is_regional_indicator(cut[-1]) and _regional_run(cut) % 2 == 1


def _cut(text: str, width: int) -> str:
    """Longest prefix of ``text`` that fits in ``width`` cells.

    Only ``cell_len`` is used to measure. Prefix width never decreases as the
    prefix grows, so a binary search finds the maximal safe cut: wide
    characters are never half-included and combining marks stay with their
    base character.

    A zero-width joiner or the first half of a regional-indicator flag may sit
    exactly on the boundary; those are trimmed so the result never ends inside
    a grapheme cluster (a dangling joiner would otherwise swallow the next
    padding space).
    """
    if width <= 0 or not text:
        return ""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if cell_len(text[:mid]) <= width:
            lo = mid
        else:
            hi = mid - 1
    cut = text[:lo]
    while cut and _ends_mid_cluster(cut):
        cut = cut[:-1]
    return cut


def truncate(text: str, width: int, ellipsis: str = "…") -> str:
    """Truncate ``text`` to at most ``width`` cells, appending ``ellipsis``.

    The ellipsis is measured with ``cell_len``, not ``len``, and is only
    appended when it fits; otherwise the text is cut plainly. Returns ``""``
    for non-positive widths. Strings containing ANSI are measured and cut in
    their stripped form, so escape sequences are never split (colour may be
    dropped).
    """
    if width <= 0 or not text:
        return ""
    if _ANSI_RE.search(text):
        return truncate(strip_ansi(text), width, ellipsis)
    if cell_len(text) <= width:
        return text
    ellipsis_width = cell_len(ellipsis)
    if ellipsis_width > width:
        return _cut(text, width)
    return _cut(text, width - ellipsis_width) + ellipsis


def pad_right(text: str, width: int) -> str:
    """Pad ``text`` with spaces to ``width`` cells. Never truncates.

    Text already at or beyond ``width`` is returned unchanged, and a
    non-positive ``width`` yields ``""``.
    """
    if width <= 0:
        return ""
    if not text:
        return " " * width
    current = cell_width(text)
    if current >= width:
        return text
    padded = text + " " * (width - current)
    # A trailing zero-width joiner can absorb the first space, so keep adding
    # until the measured width is actually right.
    while cell_width(padded) < width:
        padded += " "
    return padded


def fit(text: str, width: int, align: str = "left") -> str:
    """Truncate then pad ``text`` to exactly ``width`` cells.

    ``align`` is ``"left"`` (pad on the right) or ``"right"`` (pad on the
    left). Unknown values raise ``ValueError``; silly widths do not raise.
    """
    if align not in ("left", "right"):
        raise ValueError(f"align must be 'left' or 'right', got {align!r}")
    cut = truncate(text, width)
    if align == "right":
        return " " * max(0, width - cell_width(cut)) + cut
    return pad_right(cut, width)


def humanize_age(seconds: float) -> str:
    """Age in one short token: ``now``, ``42s``, ``3m``, ``2h``, ``4d``.

    Rounds down. Negative or sub-second ages are ``now``.
    """
    if seconds < 1:
        return "now"
    total = int(seconds)
    if total < 60:
        return f"{total}s"
    if total < 3600:
        return f"{total // 60}m"
    if total < 86400:
        return f"{total // 3600}h"
    return f"{total // 86400}d"


def humanize_minutes(minutes: int) -> str:
    """Duration in one short token: ``45m``, ``1h05``, ``2h``; negatives are ``0m``."""
    if minutes <= 0:
        return "0m"
    if minutes < 60:
        return f"{minutes}m"
    hours, rest = divmod(minutes, 60)
    if rest == 0:
        return f"{hours}h"
    return f"{hours}h{rest:02d}"


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    """``count`` plus the right word form: ``1 item``, ``3 items``, ``2 people``."""
    if count == 1:
        word = singular
    elif plural_form is not None:
        word = plural_form
    else:
        word = singular + "s"
    return f"{count} {word}"
