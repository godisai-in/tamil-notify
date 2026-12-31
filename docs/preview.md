# Preview Web Page Guide

`web/preview.html` is a standalone, offline HTML page for comparing English and
Tamil notification template files side by side in any browser.

## Open the page

Open `web/preview.html` directly in your browser (double-click the file or open
its `file://` URL). No local server, build step, or network connection is
required.

## How to use it

1. Choose your English template JSON file (such as `templates/en.json`) with the
   **English JSON file** picker.
2. Choose your translated Tamil JSON file (same `{id: {"text": ...}}` format)
   with the **Tamil JSON file** picker.
3. Use **Search template IDs** to filter the list and select a template ID.

## What it shows

- **Highlighted placeholders**: Tokens matching `{placeholder_name}` (where the
  name matches `[A-Za-z][A-Za-z0-9_]*`, per
  [Template Format](./template-format.md)) are highlighted in both English and
  Tamil.
- **Placeholder checks**: Warns if a placeholder is missing from the Tamil
  translation, added as an extra placeholder not present in English, repeated a
  different number of times, or if stray braces appear outside valid
  placeholder syntax.
- **Missing translations**: Displays `No translation` if the selected template
  ID is not present in the Tamil JSON file (or before a Tamil file is loaded).
- **Invalid files**: Displays a clear error message if a selected file is
  invalid JSON or does not match `{id: {"text": ...}}`, and clears that
  language's previously loaded templates so stale text is never shown.

## Tests

Run the preview page tests from the repository root:

```bash
python -m pytest tests/test_preview.py
```

Or run the full test suite:

```bash
python -m pytest
```
