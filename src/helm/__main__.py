from __future__ import annotations

from .app import HelmApp


def main() -> None:
    HelmApp().run()


if __name__ == "__main__":
    main()
