"""Deterministic translator for tests and development."""

from __future__ import annotations

import re
from collections.abc import Sequence

from .base import Translator

_TOKEN_RE = re.compile(
    r"__V\d+__|\[\[\d+\]\]|<ph\d+>|XQ\d+Z"
)


def _damage(token: str) -> str:
    """Return a visibly damaged form of a token."""
    if token.startswith("__V") and token.endswith("__"):
        inner = token[2:-2]
    elif token.startswith("[[") and token.endswith("]]"):
        inner = token[2:-2]
    elif token.startswith("<ph") and token.endswith(">"):
        inner = token[1:-1]
    elif token.startswith("XQ") and token.endswith("Z"):
        inner = token[2:-1]
    else:
        inner = token
    return f"_ {inner} _"


class FakeTranslator(Translator):
    """Return deterministic fake Tamil translations without a model."""

    def __init__(
        self,
        *,
        reverse_tokens: bool = False,
        drop_token: bool = False,
        damage_token: bool = False,
        fail_times: int = 0,
    ) -> None:
        self.reverse_tokens = reverse_tokens
        self.drop_token = drop_token
        self.damage_token = damage_token
        self.fail_times = fail_times
        self._calls = 0

    def translate(
        self, texts: Sequence[str], target_lang: str = "ta"
    ) -> list[str]:
        """Return fake translations, optionally damaging token behavior."""
        self._calls += 1
        damage_this_call = self.damage_token or (
            self.fail_times > 0 and self._calls <= self.fail_times
        )
        results = []
        for text in texts:
            transformed = text
            matches = list(_TOKEN_RE.finditer(transformed))
            if self.reverse_tokens and matches:
                tokens = [match.group() for match in matches]
                replacements = iter(reversed(tokens))
                pieces = []
                pos = 0
                for match in matches:
                    pieces.append(transformed[pos : match.start()])
                    pieces.append(next(replacements))
                    pos = match.end()
                pieces.append(transformed[pos:])
                transformed = "".join(pieces)
            if self.drop_token:
                match = _TOKEN_RE.search(transformed)
                if match:
                    transformed = (
                        transformed[: match.start()]
                        + transformed[match.end() :]
                    )
            if damage_this_call:
                match = _TOKEN_RE.search(transformed)
                if match:
                    transformed = (
                        transformed[: match.start()]
                        + _damage(match.group())
                        + transformed[match.end() :]
                    )
            results.append("மொழிபெயர்ப்பு: " + transformed)
        return results
