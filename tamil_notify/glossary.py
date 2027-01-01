"""Provide approved Tamil terms for consistent notification translations."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class GlossaryEntry:
    """An approved Tamil rendering for an English term."""

    term: str
    translation: str

    def __post_init__(self) -> None:
        if not isinstance(self.term, str) or not self.term.strip():
            raise ValueError("term must be a non-empty string")
        if self.term != self.term.strip():
            raise ValueError("term must not have leading or trailing whitespace")
        if not isinstance(self.translation, str) or not self.translation.strip():
            raise ValueError("translation must be a non-empty string")
        if self.translation != self.translation.strip():
            raise ValueError(
                "translation must not have leading or trailing whitespace"
            )


class Glossary:
    """Look up approved Tamil terms and render deterministic guidance."""

    def __init__(self, entries: Iterable[GlossaryEntry]) -> None:
        self._entries = tuple(entries)
        if not self._entries:
            raise ValueError("glossary must contain at least one entry")

        self._translations: dict[str, str] = {}
        for entry in self._entries:
            if not isinstance(entry, GlossaryEntry):
                raise TypeError("entries must contain GlossaryEntry instances")
            key = entry.term.casefold()
            if key in self._translations:
                raise ValueError(f"duplicate glossary term: {entry.term!r}")
            self._translations[key] = entry.translation

    def lookup(self, term: str) -> str | None:
        """Return the approved rendering, or ``None`` for an unknown term."""
        if not isinstance(term, str):
            raise TypeError("term must be a string")
        return self._translations.get(term.strip().casefold())

    def format_guidance(self) -> str:
        """Render all entries as stable translation guidance."""
        lines = ["Use these approved Tamil terms consistently:"]
        lines.extend(
            f"- {entry.term} → {entry.translation}" for entry in self._entries
        )
        return "\n".join(lines)


DEFAULT_GLOSSARY = Glossary(
    (
        GlossaryEntry("OTP", "ஓ.டி.பி"),
        GlossaryEntry("order", "ஆர்டர்"),
        GlossaryEntry("payment", "கட்டணம்"),
    )
)
