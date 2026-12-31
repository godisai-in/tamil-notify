"""Command-line tool for translating notification template JSON files."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tamil_notify.placeholders import mask, unmask
from tamil_notify.translators import (
    FakeTranslator,
    IndicTrans2Translator,
    Translator,
)
from tamil_notify.validator import validate

EXIT_SUCCESS = 0
EXIT_PARTIAL_FAILURE = 1
EXIT_ERROR = 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tamil_notify.cli",
        description="Translate English notification templates in a JSON file to Tamil.",
    )
    parser.add_argument(
        "input_file",
        type=Path,
        help="Path to the input JSON file (e.g. templates/en.json).",
    )
    parser.add_argument(
        "-o",
        "--output",
        required=True,
        type=Path,
        dest="output_file",
        help="Path to write the translated JSON file (must not already exist).",
    )
    parser.add_argument(
        "--translator",
        choices=("fake", "indictrans2"),
        default="indictrans2",
        help="Translation backend to use (default: indictrans2).",
    )
    return parser


def _build_translator(name: str) -> Translator:
    if name == "fake":
        return FakeTranslator()
    if name == "indictrans2":
        return IndicTrans2Translator()
    raise ValueError(f"Unsupported translator: {name}")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build a dict from JSON object pairs while rejecting duplicate keys."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _load_templates(input_path: Path) -> dict[str, Any]:
    """Load and validate the top-level JSON object from ``input_path``."""
    with input_path.open("r", encoding="utf-8-sig") as stream:
        payload = json.load(stream, object_pairs_hook=_reject_duplicate_keys)
    if not isinstance(payload, dict):
        raise ValueError("input JSON root must be an object mapping template IDs")
    return payload


def _report_template_error(template_id: str, reason: str) -> None:
    print(f"Error [{template_id}]: {reason}", file=sys.stderr)


def _translate_one(
    source_text: str, translator: Translator
) -> tuple[str | None, str | None]:
    """Mask, translate, unmask, and validate one template string.

    Returns ``(translated_text, None)`` on success or ``(None, reason)`` when
    the template fails masking, per-template translation, or validation.
    Model load errors (``ImportError`` and ``OSError``) propagate to the caller.
    """
    try:
        masked = mask(source_text, token_format="<ph{}>")
    except ValueError as exc:
        return None, f"cannot mask placeholders: {exc}"

    try:
        translated_texts = translator.translate([masked.text], target_lang="ta")
    except (ImportError, OSError):
        raise
    except Exception as exc:
        return None, f"translation failed: {exc}"

    if (
        len(translated_texts) != 1
        or not isinstance(translated_texts[0], str)
        or not translated_texts[0]
    ):
        return None, "translation backend returned an invalid response"

    translated_text = unmask(translated_texts[0], masked.mapping)
    result = validate(source_text, translated_text)
    if not result.ok:
        return None, "; ".join(error.message for error in result.errors)
    return translated_text, None


def _write_output(output_path: Path, data: dict[str, Any]) -> str | None:
    """Write ``data`` as UTF-8 JSON without overwriting an existing file.

    Returns ``None`` on success, or an error message on failure. If writing
    fails after this run creates ``output_path``, the partial file is removed.
    """
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return f"could not write output file {output_path}: {exc}"

    created_by_us = False
    try:
        with output_path.open("x", encoding="utf-8") as stream:
            created_by_us = True
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except FileExistsError:
        return f"output file already exists: {output_path}"
    except Exception as exc:
        if created_by_us:
            try:
                output_path.unlink()
            except OSError:
                pass
        return f"could not write output file {output_path}: {exc}"
    return None


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return an exit status code."""
    parser = _build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_ERROR

    input_path: Path = args.input_file
    output_path: Path = args.output_file

    if output_path.exists() or output_path.is_symlink():
        print(
            f"Error: output file already exists: {output_path}",
            file=sys.stderr,
        )
        return EXIT_ERROR

    try:
        templates = _load_templates(input_path)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print(
            f"Error: could not read input file {input_path}: {exc}",
            file=sys.stderr,
        )
        return EXIT_ERROR

    translator = _build_translator(args.translator)
    output_data: dict[str, Any] = {}
    had_failures = False

    for template_id, entry in templates.items():
        if not isinstance(entry, dict):
            _report_template_error(template_id, "template entry must be a JSON object")
            had_failures = True
            continue
        if "text" not in entry:
            _report_template_error(template_id, 'missing required "text" field')
            had_failures = True
            continue

        source_text = entry["text"]
        if not isinstance(source_text, str) or not source_text.strip():
            _report_template_error(
                template_id, '"text" field must be a non-empty string'
            )
            had_failures = True
            continue

        try:
            translated_text, failure_reason = _translate_one(source_text, translator)
        except (ImportError, OSError) as exc:
            print(
                f"Error: could not load translation model: {exc}",
                file=sys.stderr,
            )
            return EXIT_ERROR

        if failure_reason is not None or translated_text is None:
            _report_template_error(
                template_id, failure_reason or "unknown translation error"
            )
            had_failures = True
            continue

        output_data[template_id] = {**entry, "text": translated_text}

    if not output_data:
        if not templates:
            print("Error: input file contains no templates.", file=sys.stderr)
        return EXIT_PARTIAL_FAILURE

    write_error = _write_output(output_path, output_data)
    if write_error is not None:
        print(f"Error: {write_error}", file=sys.stderr)
        return EXIT_ERROR

    return EXIT_PARTIAL_FAILURE if had_failures else EXIT_SUCCESS


if __name__ == "__main__":
    raise SystemExit(main())
