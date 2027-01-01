# Template Store Guide

The template store persists English notification templates and Tamil
translations in a JSON file. It preserves each revision and records which
English source revision a Tamil translation was written for.

The store does not perform translations and does not provide a web API or CLI.
It is a standalone core-library component with no database or runtime package
dependencies.

## Usage

```python
from tamil_notify.template_store import TemplateStore

store = TemplateStore("data/templates.json")
record = store.create_template(
    "order-shipped",
    "Hi {user_name}, your order {order_id} has shipped.",
)

# A translator or a person can provide the Tamil text separately.
record = store.add_translation(
    "order-shipped",
    "வணக்கம் {user_name}, உங்கள் ஆர்டர் {order_id} அனுப்பப்பட்டது.",
)
print(record.translation_is_stale)  # False
```

The store creates parent directories as needed. An absent JSON file starts as
an empty store. A template ID must be non-empty and must not have leading or
trailing whitespace.

## Revisions and stale status

Each template has an English source history and a Tamil translation history.
Revision numbers start at 1 and increase independently. Updating an English
source to different text adds a source revision; updating it with the same
text is a no-op.

Each Tamil revision stores the source revision it translates. If
`source_version` is omitted from `add_translation`, the translation is linked
to the current source. Pass a specific positive `source_version` to associate
the translation with a particular historical source.

`TemplateRecord.translation_is_stale` is true when the latest Tamil revision
is linked to a source revision other than the current English revision. It is
false when there is no translation yet; check `latest_translation` to
distinguish an untranslated template. Adding a translation for the current
source clears stale status while retaining all previous revisions.

Returning the English source to text used in an earlier revision still creates
a new revision. Freshness follows revision links, not text comparison.

## Public API

- `TemplateStore(path)`: open or create a store at the explicit JSON path.
- `create_template(template_id, source_text)`: create the initial source
  revision.
- `get_template(template_id)`: retrieve one template.
- `list_templates()`: retrieve all templates in sorted ID order.
- `update_source(template_id, source_text)`: append a changed source revision.
- `add_translation(template_id, translation_text, source_version=None)`: append
  a Tamil revision linked to the current or specified source version.

Returned `TemplateRecord`, `SourceRevision`, and `TranslationRevision` values
are immutable snapshots. Re-fetch the record after a later store operation to
observe its updated revisions.

## Errors and persistence

- `TemplateNotFoundError` reports an unknown ID.
- `TemplateAlreadyExistsError` reports an attempt to create a duplicate ID.
- `InvalidStoreError` reports malformed JSON, invalid persisted data, or an
  unsupported schema version.
- `TemplateStoreError` reports other store read/write failures.
- Invalid method arguments raise `TypeError` or `ValueError`.

Writes use a temporary file in the destination directory and atomically replace
the JSON file after writing, so a failed write does not expose a partially
written JSON document. Use one writer at a time; concurrent writes from
separate store instances are not coordinated.

## Tests

Run the focused tests with:

```bash
uv run --locked pytest tests/test_template_store.py
```

Run the full project test suite with:

```bash
uv run --locked pytest
```
