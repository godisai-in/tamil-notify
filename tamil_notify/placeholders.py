"""Find, mask and restore placeholders in notification templates.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

# One regex handles every supported style. Alternatives are tried left to
# right at each position, so order matters: "%%" and "{{name}}" must come
# before their shorter lookalikes.
_PATTERN = re.compile(
    r"""
      (?P<escape>%%)                                    # literal percent sign, not a placeholder
    | (?P<ph>
          \{\{\s*[A-Za-z0-9_.]+\s*\}\}                  # {{name}}
        | \{[A-Za-z0-9_.]*(?::[^{}]*)?\}                # {name}  {}  {amount:.2f}
        | %\([A-Za-z0-9_]+\)[-+0\#]*\d*(?:\.\d+)?[sdif] # %(name)s
        | %[-+0\#]*\d*(?:\.\d+)?[sdif]                  # %s  %d  %.2f
      )
    """,
    re.VERBOSE,
)


@dataclass
class MaskedText:
    """A template with placeholders swapped for tokens."""

    text: str
    mapping: dict[str, str] = field(default_factory=dict)  # token -> original


def _find(template: str) -> list[re.Match[str]]:
    """Return regex matches for real placeholders (skips '%%')."""
    return [m for m in _PATTERN.finditer(template) if m.lastgroup == "ph"]


def _token_regex(tokens: list[str]) -> re.Pattern[str] | None:
    """Regex matching any token, longest first so 'V1' never eats 'V10'."""
    if not tokens:
        return None
    ordered = sorted(tokens, key=len, reverse=True)
    return re.compile("|".join(re.escape(t) for t in ordered))


def extract_placeholders(template: str) -> list[str]:
    """Return placeholders in order of appearance (repeats included)."""
    return [m.group() for m in _find(template)]


def is_positional(placeholder: str) -> bool:
    """True for unnamed placeholders (%s, %d, {}), which are filled by order."""
    if placeholder.startswith("%"):
        return not placeholder.startswith("%(")
    return placeholder == "{}" or placeholder.startswith("{:")


def mask(template: str, token_format: str = "__V{}__") -> MaskedText:
    """Replace each placeholder occurrence with its own numbered token.

    ``token_format`` must contain ``{}``, which receives the index 0, 1, 2...
    """
    if token_format.format(0) == token_format.format(1):
        raise ValueError("token_format must contain '{}' for the index")

    matches = _find(template)
    mapping: dict[str, str] = {}
    pieces: list[str] = []
    pos = 0
    for index, match in enumerate(matches):
        token = token_format.format(index)
        if token in template:
            raise ValueError(f"template already contains the token {token!r}")
        mapping[token] = match.group()
        pieces.append(template[pos : match.start()])
        pieces.append(token)
        pos = match.end()
    pieces.append(template[pos:])
    return MaskedText(text="".join(pieces), mapping=mapping)


def unmask(text: str, mapping: dict[str, str]) -> str:
    """Put the original placeholders back in place of their tokens."""
    pattern = _token_regex(list(mapping))
    if pattern is None:
        return text
    return pattern.sub(lambda m: mapping[m.group()], text)


def token_order(masked_output: str, mapping: dict[str, str]) -> list[str]:
    """Return the tokens in the order they appear in the output."""
    pattern = _token_regex(list(mapping))
    if pattern is None:
        return []
    return [m.group() for m in pattern.finditer(masked_output)]


def tokens_intact(masked_output: str, mapping: dict[str, str]) -> bool:
    """True only if every token appears exactly once in the output."""
    counts = Counter(token_order(masked_output, mapping))
    return all(counts[token] == 1 for token in mapping)
