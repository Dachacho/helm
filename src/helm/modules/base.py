"""A module fetches one kind of data for the State."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class Module(Protocol):
    name: str

    async def fetch(self) -> object: ...
