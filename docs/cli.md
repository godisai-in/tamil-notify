# Command-Line Tool Guide

Translate a JSON file of English notification templates into Tamil from the
terminal while preserving placeholders and template metadata.

## Usage

```bash
python -m tamil_notify.cli INPUT.json -o OUTPUT.json
```

Use the fake translator for local development or testing without loading the
IndicTrans2 model:

```bash
python -m tamil_notify.cli templates/en.json -o templates/ta.json --translator fake
```

## Options

| Option | Description |
| --- | --- |
| `INPUT.json` | Path to the input JSON file (UTF-8, with or without BOM). |
| `-o`, `--output OUTPUT.json` | Path for the translated JSON output. Must not already exist. |
| `--translator {fake,indictrans2}` | Translation backend to use. Default: `indictrans2`. |

## Input and output format

Input files follow the structure of `templates/en.json`: a JSON object mapping
each template ID to an object containing at least `"text"`:

```json
{
  "order_confirmed": {
    "text": "Your order {order_id} is confirmed and is being packed.",
    "category": "orders",
    "description": "Sent when the seller accepts the order.",
    "sample_data": {"order_id": "ORD-TEST-1002"}
  }
}
```

- Duplicate keys (including duplicate template IDs) are rejected.
- Input is read with UTF-8 BOM support (`utf-8-sig`).
- Output is written as UTF-8 without a BOM, formatted with 2-space indentation
  and readable Tamil (`ensure_ascii=False`).
- Each successfully translated template preserves all of its non-`text` fields.

## Safety and error handling

- **No overwriting**: if `OUTPUT.json` already exists, the CLI exits without
  modifying it.
- **Partial write cleanup**: if writing fails partway through, any partial
  output file created by that run is removed.
- **Per-template failures**: if a template is missing `"text"`, cannot be
  masked, fails translation, or fails placeholder/Tamil validation, the CLI
  prints its ID and reason to `stderr`, leaves it out of the output, and
  continues translating the remaining templates.
- **No empty output file**: if no templates succeed, no output file is created.
- **Model load failures**: if IndicTrans2 fails to load (for example missing
  optional model dependencies or a download error), the CLI stops immediately,
  prints one error message to `stderr`, writes no output, and exits with code
  `2`.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | All templates translated and validated successfully. |
| `1` | One or more templates failed (or no templates succeeded). |
| `2` | Bad arguments, unreadable/invalid input, duplicate keys, existing output file, model load failure, or write failure. |

## Tests

Run the focused CLI tests with:

```bash
uv run --frozen pytest tests/test_cli.py
```

Run the full test suite with:

```bash
uv run --frozen pytest
```
