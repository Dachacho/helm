"""The whole visual system: one warm accent, five grays, no boxes."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    bg: str = "#0B0C0E"
    panel: str = "#16181D"
    text: str = "#E9E7E0"
    muted: str = "#9AA0AA"
    faint: str = "#555B66"
    accent: str = "#E5B567"
    danger: str = "#E06C75"
    success: str = "#8FBF7F"
    mono: bool = False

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
        """Section labels: uppercase is the only size trick a terminal has."""
        return self.style(self.muted, bold=True)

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
    def warm_bold(self) -> str:
        return self.style(self.accent, bold=True)

    @property
    def strong(self) -> str:
        return self.style(self.text, bold=True)

    @property
    def bad(self) -> str:
        return self.style(self.danger)

    @property
    def good(self) -> str:
        return self.style(self.success)

    @property
    def on_panel(self) -> str:
        return self.style(bg=self.panel)

    @property
    def panel_bg(self) -> str:
        return self.style(bg=self.panel)

    @property
    def done(self) -> str:
        return self.style(self.faint, dim=True)


DARK = Palette()
MONO = Palette(mono=True)
