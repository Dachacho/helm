"""Contrast, measured from the styles the frame actually carries.

The review read raw SGR from a real terminal and found three states under the
4.5:1 floor the spec promises: done lines (dimmed to 3.76:1), the unreadable
note's path (2.86:1), and nothing else. These tests read the same thing from
the frame: the Rich style on the span, resolved to a true RGB colour, measured
against the paper ``#0B0C0E`` at all three reference sizes.
"""

from __future__ import annotations

from datetime import datetime

from rich.color import Color
from rich.style import Style
from rich.text import Text

from helm.notebuf import Pos
from helm.noterail import Rail, build_rail
from helm.noteui import render_frame
from helm.theme import DARK

NOW = datetime(2026, 12, 3, 9, 41)
PAPER = DARK.bg
SIZES = ((60, 18), (80, 24), (120, 40))

NOTE = [
    "## thu 03 dec",
    "",
    "- [ ] apply to one job today",
    "- [ ] dentist today 14:00 #health",
    "read the attention paper, take notes",
    "- [x] ship the parser fix",
]


def _luminance(color: str) -> float:
    value = color.lstrip("#")
    channels = [int(value[index : index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [
        channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(foreground: str, background: str) -> float:
    high, low = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def foreground(style: str) -> str:
    """The true RGB of a Rich style, as a hex string."""
    color = Style.parse(style).color
    assert isinstance(color, Color), f"no colour in {style!r}"
    triple = color.get_truecolor()
    return f"#{triple.red:02x}{triple.green:02x}{triple.blue:02x}"


def frame(width: int, height: int, lines: list[str], **kwargs) -> object:
    return render_frame(
        lines,
        Pos(1, 0),
        None,
        kwargs.pop("rail", build_rail(lines, NOW)),
        NOW,
        width,
        height,
        **kwargs,
    )


def styles_for(line: Text, needle: str) -> list[str]:
    plain = line.plain
    start = plain.index(needle)
    end = start + len(needle)
    styles = [str(line.style)] if line.style else []
    for span in line.spans:
        if span.start < end and span.end > start:
            styles.append(str(span.style))
    return styles


def row_with(result: object, needle: str) -> Text:
    for line in result.lines:
        if needle in line.plain:
            return line
    raise AssertionError(f"no row contains {needle!r}")


def test_a_done_line_is_at_least_four_point_five_to_one_at_every_size() -> None:
    for width, height in SIZES:
        result = frame(width, height, NOTE)
        done = row_with(result, "ship the parser fix")
        styles = [style for style in styles_for(done, "ship the parser fix") if "strike" in style]
        assert styles, f"{width}x{height}: the done line lost its strike"
        for style in styles:
            assert "dim" not in style, f"{width}x{height}: done still relies on SGR dim"
            ratio = contrast(foreground(style), PAPER)
            assert ratio >= 4.5, f"{width}x{height}: done is {ratio:.2f}:1 ({style})"


def test_a_dimmed_search_non_match_is_still_readable() -> None:
    lines = [
        "## thu 03 dec",
        "",
        "- [ ] dentist today 14:00",
        "- [ ] pay rent today",
    ]
    result = frame(
        120,
        40,
        lines,
        query="dentist",
        hits=[2],
        hit_index=0,
        search_open=True,
    )
    row = row_with(result, "pay rent")
    styles = styles_for(row, "pay rent")
    assert styles
    for style in styles:
        ratio = contrast(foreground(style), PAPER)
        assert ratio >= 4.5, f"a non-match is {ratio:.2f}:1 ({style})"


def test_the_unreadable_note_path_is_body_text() -> None:
    error = "note unavailable · ctrl-l retry\n~/helm.md"
    result = render_frame(
        [""],
        Pos(0, 0),
        None,
        Rail(()),
        NOW,
        80,
        24,
        error=error,
        read_only=True,
    )
    path = row_with(result, "~/helm.md")
    styles = styles_for(path, "~/helm.md")
    assert styles, "the path was painted with no style at all"
    for style in styles:
        ratio = contrast(foreground(style), PAPER)
        assert ratio >= 4.5, f"the path is {ratio:.2f}:1 ({style})"
        assert "dim" not in style
    assert any(DARK.muted in style or DARK.text in style for style in styles)
