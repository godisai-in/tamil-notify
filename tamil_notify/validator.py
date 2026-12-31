"""Check that a translation kept every placeholder and is written in Tamil."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from tamil_notify.placeholders import extract_placeholders, is_positional

_TAMIL = re.compile("[\u0b80-\u0bff]")
# A brace group ({{...}} or {...}), or a stray brace on its own.
_BRACES = re.compile(r"\{\{[^{}]*\}\}|\{[^{}]*\}|[{}]")
# How alike two names must be to report a rename, from 0 to 1.
_RENAME_THRESHOLD = 0.6


@dataclass(frozen=True)
class ValidationError:
    """One reason a translation is rejected."""

    kind: str
    message: str
    placeholder: str = ""

    def __str__(self) -> str:
        return self.message


class InvalidTranslationError(ValueError):
    """Raised when a translation fails validation."""

    def __init__(self, errors: list[ValidationError]) -> None:
        super().__init__("\n".join(str(error) for error in errors))
        self.errors = errors


@dataclass
class ValidationResult:
    """Outcome of validating one translation."""

    ok: bool
    errors: list[ValidationError] = field(default_factory=list)


def _name(placeholder: str) -> str:
    """Name inside a placeholder, or '' for unnamed ones such as %s."""
    if placeholder.startswith("%"):
        named = re.match(r"%\((\w+)\)", placeholder)
        return named.group(1) if named else ""
    return placeholder.strip("{}").split(":")[0].strip()


def _similarity(first: str, second: str) -> float:
    """How likely it is that one placeholder is a renamed form of the other."""
    a, b = _name(first).lower(), _name(second).lower()
    if not a or not b:
        return 1.0 if a == b else 0.0
    return SequenceMatcher(None, a, b).ratio()


def _find_renames(expected: Counter[str], found: Counter[str]) -> dict[str, str]:
    """Pair lost source placeholders with similar new ones (old -> new)."""
    pairs = [
        (_similarity(old, new), old, new)
        for old, want in expected.items()
        for new, have in found.items()
        if new not in expected and want - found[old] == have
    ]
    renames: dict[str, str] = {}
    for score, old, new in sorted(pairs, key=lambda pair: -pair[0]):
        if score >= _RENAME_THRESHOLD and old not in renames:
            if new not in renames.values():
                renames[old] = new
    return renames


def _count_errors(
    expected: Counter[str], found: Counter[str]
) -> list[ValidationError]:
    """Report renamed, missing, duplicated and extra placeholders."""
    renames = _find_renames(expected, found)
    errors: list[ValidationError] = []
    for placeholder, want in expected.items():
        have = found[placeholder]
        counts = f"the source has {want}, the translation has {have}."
        if placeholder in renames:
            kind = "renamed"
            message = (
                f"Renamed placeholder: expected {placeholder} "
                f"but found {renames[placeholder]}."
            )
        elif have < want:
            kind = "missing"
            message = f"Missing placeholder {placeholder}: {counts}"
        elif have > want:
            kind = "duplicated"
            message = f"Duplicated placeholder {placeholder}: {counts}"
        else:
            continue
        errors.append(ValidationError(kind, message, placeholder))
    for placeholder in found:
        if placeholder not in expected and placeholder not in renames.values():
            message = (
                f"Extra placeholder {placeholder}: it is not in the source template."
            )
            errors.append(ValidationError("extra", message, placeholder))
    return errors


def _brace_errors(text: str, where: str) -> list[ValidationError]:
    """Report brace groups that are not supported placeholders."""
    supported = set(extract_placeholders(text))
    return [
        ValidationError(
            "unsupported",
            f"Unsupported brace syntax in the {where}: "
            f"'{group}' is not a supported placeholder.",
            group,
        )
        for group in dict.fromkeys(_BRACES.findall(text))
        if group not in supported
    ]


def validate(source: str, translated: str) -> ValidationResult:
    """Check placeholders, brace syntax, unnamed order and Tamil text."""
    source_list = extract_placeholders(source)
    translated_list = extract_placeholders(translated)
    errors = _count_errors(Counter(source_list), Counter(translated_list))
    errors += _brace_errors(source, "source")
    errors += _brace_errors(translated, "translation")

    before = [p for p in source_list if is_positional(p)]
    after = [p for p in translated_list if is_positional(p)]
    # Missing or extra ones are reported above; here only the order matters.
    if before != after and Counter(before) == Counter(after):
        message = (
            f"Unnamed placeholders were reordered: expected {' '.join(before)}, "
            f"found {' '.join(after)}"
        )
        errors.append(ValidationError("reordered", message))

    if not _TAMIL.search(translated):
        message = "Translation contains no Tamil characters"
        errors.append(ValidationError("no_tamil", message))

    return ValidationResult(ok=not errors, errors=errors)


def ensure_valid(source: str, translated: str) -> None:
    """Raise InvalidTranslationError unless the translation is valid."""
    result = validate(source, translated)
    if not result.ok:
        raise InvalidTranslationError(result.errors)
