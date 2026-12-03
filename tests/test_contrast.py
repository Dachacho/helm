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
        kwargs.pop("cursor", Pos(1, 0)),
        kwargs.pop("anchor", None),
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


def background(style: str) -> str:
    """The true RGB behind a style, as a hex string."""
    color = Style.parse(style).bgcolor
    assert isinstance(color, Color), f"no background in {style!r}"
    triple = color.get_truecolor()
    return f"#{triple.red:02x}{triple.green:02x}{triple.blue:02x}"


def selected_style(line: Text, needle: str) -> str:
    """The style a cell of ``needle`` carries, which must include the slab."""
    index = line.plain.index(needle)
    for span in line.spans:
        style = str(span.style)
        if span.start <= index < span.end and f"on {DARK.select}" in style:
            return style
    raise AssertionError(f"{needle!r} is not on the selection slab")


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


# ---------------------------------------------------------------------------
# the selection slab (P0.1)
# ---------------------------------------------------------------------------


def test_selected_body_and_done_stay_at_least_four_point_five_to_one() -> None:
    """The slab is read from the frame's own background, not from the palette."""
    lines = [
        "## thu 03 dec",
        "",
        "read the attention paper, take notes",
        "- [x] ship the parser fix",
        "",
    ]
    assert contrast(DARK.faint, DARK.select) < 3  # the reason faint is lifted
    assert contrast(DARK.muted, DARK.select) >= 4.5
    assert contrast(DARK.text, DARK.select) >= 4.5

    for width, height in SIZES:
        result = frame(
            width,
            height,
            lines,
            cursor=Pos(3, len(lines[3])),
            anchor=Pos(0, 0),
        )
        body = selected_style(row_with(result, "read the attention paper"), "attention")
        assert background(body) == DARK.select.lower()
        ratio = contrast(foreground(body), background(body))
        assert ratio >= 4.5, f"{width}x{height}: selected body is {ratio:.2f}:1 ({body})"

        done = selected_style(row_with(result, "ship the parser fix"), "ship")
        assert "strike" in done
        ratio = contrast(foreground(done), background(done))
        assert ratio >= 4.5, f"{width}x{height}: selected done is {ratio:.2f}:1 ({done})"


def test_a_selected_tag_is_lifted_from_faint_to_muted() -> None:
    lines = ["## thu 03 dec", "- [ ] dentist today 14:00 #health", ""]
    result = frame(80, 24, lines, cursor=Pos(1, len(lines[1])), anchor=Pos(1, 0))
    tag = selected_style(row_with(result, "#health"), "#health")
    assert DARK.faint not in tag, "a selected tag must not stay at 1.88:1"
    assert DARK.muted in tag
    assert background(tag) == DARK.select.lower()
    ratio = contrast(foreground(tag), background(tag))
    assert ratio >= 3.0, f"selected faint-turned-muted is {ratio:.2f}:1"
    assert ratio >= 4.5, f"selected tag should stay body-readable, got {ratio:.2f}:1"
