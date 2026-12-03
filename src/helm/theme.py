"""The whole visual system: one warm accent, four grays, no boxes.

The values are the v0.4 design brief's table: the paper is ``#0B0C0E`` and
``#E5B567`` is the only warm thing on screen. ``danger`` is for one error line.
There is no status green: finishing a line is a strike and a muted gray, not a
reward.

The palette is small on purpose, and every token has a job:

* ``text`` -- the note body, the header, the keys card's key column;
* ``muted`` -- metadata, labels, rail titles, done and stale text;
* ``faint`` -- rules, the rail divider, brackets and tags, never body text;* ``accent`` -- the cursor gutter and today's timed rail row, nothing else;
* ``danger`` -- one error line;
* ``select`` -- the selection background, a graphite gray, never a hue.

``mono`` drops every colour and keeps weight and dim, so a terminal without
colour loses hue and nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    bg: str = "#0B0C0E"
    text: str = "#E9E7E0"
    muted: str = "#9AA0AA"
    faint: str = "#555B66"
    accent: str = "#E5B567"
    danger: str = "#E06C75"
    mono: bool = False
    #: The selection slab. A gray on purpose: the accent stays the caret's.
    select: str = "#2E323A"

    def style(
        self,
        color: str | None = None,
        *,
        bg: str | None = None,
        bold: bool = False,
        dim: bool = False,
        italic: bool = False,
    ) -> str:
        parts: list[str] = []
        if bold:
            parts.append("bold")
        if dim:
            parts.append("dim")
        if italic:
            parts.append("italic")
        if not self.mono and color:
            parts.append(color)
        if not self.mono and bg:
            parts.append(f"on {bg}")
        return " ".join(parts)

    @property
    def body(self) -> str:
        return self.style(self.text)

    @property
    def heading(self) -> str:
        """Chrome labels (``KEYS``, ``NEXT``): the only uppercase on screen."""
        return self.style(self.muted, bold=True)

    @property
    def rail_heading(self) -> str:
        """Rail section labels: muted and unemphatic -- the note comes first."""
        return self.style(self.muted)

    @property
    def quiet(self) -> str:
        return self.style(self.muted)

    @property
    def whisper(self) -> str:
        return self.style(self.faint)

    @property
    def warm(self) -> str:
        return self.style(self.accent)

    @property
    def strong(self) -> str:
        """Body weight, bold: the keys in the footer and the keys card."""
        return self.style(self.text, bold=True)

    @property
    def bad(self) -> str:
        return self.style(self.danger)

    @property
    def done(self) -> str:
        """Done text: muted and struck by the caller, never dimmed by the terminal.

        SGR ``dim`` is terminal-dependent: the reviewer's terminal turned
        ``#9AA0AA`` into ``#696D74`` = 3.76:1, under the 4.5 floor this spec
        promises. One explicit muted gray is 7.45:1 and is still a step quieter
        than body; the strike, not a darkening, is what says "done".
        """
        return self.style(self.muted)

    @property
    def stale(self) -> str:
        """Stale text: muted -- a step under body, never below 4.5:1."""
        return self.style(self.muted)

    @property
    def selection(self) -> str:
        """The selection as a background only: ``on #2E323A``, empty in mono.

        A selection keeps every token's foreground, so the slab is the whole
        treatment. It is a gray, not a hue, because the accent belongs to the
        caret and to nothing else on the note.
        """
        return self.style(bg=self.select)

    @property
    def selected(self) -> str:
        """Body text on the selection slab: 10.39:1 at the shipped palette."""
        return self.style(self.text, bg=self.select)


DARK = Palette()
MONO = Palette(mono=True)
