# REST API Implementation Guide

This guide documents the implementation and contract for REST API issue #7.
The API connects the template store, placeholder utilities, translator
interface, and validator.

## Agreed contract

The API is mounted under `/api/templates`.

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/templates` | Create a template from `template_id` and `source_text`. |
| `GET` | `/api/templates` | List templates. |
| `GET` | `/api/templates/{template_id}` | Fetch a template and its revision state. |
| `PATCH` | `/api/templates/{template_id}` | Update its English `source_text`. |
| `POST` | `/api/templates/{template_id}/translate` | Translate the current source and store a valid Tamil revision. |
| `POST` | `/api/templates/{template_id}/preview` | Translate and render a preview without storing a translation. |

Creation accepts only `template_id` and `source_text`. Translation uses the
current source for the ID in the path. Preview requires caller-provided
`sample_values` for placeholders.

Return `404` when a template is missing, `409` for duplicate template IDs, and
`422` for invalid request data or a translation that fails validation. A
translation backend failure returns `502`; persistence failures return `500`.
Error responses do not reveal internal model or file-system details.

The API has no authentication and does not implement approval workflow.
Translation revisions are returned with `status: "draft"`; human review and
approval belong to issue #10.

## Configuration and dependencies

- Read the JSON store location from `TEMPLATES_STORE_PATH`.
- Default the store path to `data/templates.json`.
- Select the backend with `TAMIL_NOTIFY_TRANSLATOR=indictrans2` (default) or
  `TAMIL_NOTIFY_TRANSLATOR=fake`.
- Use `FakeTranslator` in tests.
- The application creates one translator instance and reuses it across
  requests. IndicTrans2 remains optional and loads its model lazily on the
  first translation request.
- Inject the store and translator into the application so tests can use an
  isolated temporary store and deterministic fake translation results.
- The JSON store serializes writes within one application process. Run one
  server worker per JSON store; multiple worker processes are not coordinated.

Run the API locally with the fake backend:

```bash
TAMIL_NOTIFY_TRANSLATOR=fake uv run uvicorn tamil_notify.api:app --reload
```

Set `TEMPLATES_STORE_PATH` to change the JSON store file. Install the optional
model dependencies with `uv sync --extra model` and use the default
`indictrans2` backend to translate with IndicTrans2.

A template response includes the full revision history. The latest translation
is `null` until a translation has been stored. For example:

```json
{
  "template_id": "welcome",
  "source_revisions": [{"version": 1, "text": "Hello {name}."}],
  "current_source": {"version": 1, "text": "Hello {name}."},
  "translation_revisions": [
    {
      "version": 1,
      "source_version": 1,
      "text": "வணக்கம் {name}.",
      "status": "draft"
    }
  ],
  "latest_translation": {
    "version": 1,
    "source_version": 1,
    "text": "வணக்கம் {name}.",
    "status": "draft"
  },
  "translation_is_stale": false
}
```

## Example requests

Create a template:

```bash
curl -X POST http://127.0.0.1:8000/api/templates \
  -H 'Content-Type: application/json' \
  -d '{"template_id":"order_shipped","source_text":"Hi {user_name}, order {order_id} has shipped."}'
```

Translate and fetch the current record:

```bash
curl -X POST http://127.0.0.1:8000/api/templates/order_shipped/translate
curl http://127.0.0.1:8000/api/templates/order_shipped
```

Preview requires a value for every distinct named placeholder. Use the
placeholder name as the key, without braces; repeated occurrences share the
same value. Templates without placeholders take an empty object.

```bash
curl -X POST http://127.0.0.1:8000/api/templates/order_shipped/preview \
  -H 'Content-Type: application/json' \
  -d '{"sample_values":{"user_name":"Priya","order_id":"ORD-100"}}'
```

The preview response contains the unrendered source and translation as well as
`rendered_source` and `rendered_translation`. Preview does not persist a
translation.

## Implementation notes

### 1. Set up the application

FastAPI and Uvicorn are runtime dependencies; HTTPX2 and pytest support the API
tests. The application module is `tamil_notify/api.py`. `create_app` accepts
injected store and translator instances for tests.

### 2. Define input and output models

Typed request models cover creation, source updates, and preview values.
Responses expose template IDs, source revisions, translation revisions,
source-version links, draft status, and stale status. Unknown extra request
fields are rejected.

### 3. Add template management routes

Create, list, fetch, and source-update routes use `TemplateStore`. Unchanged
source text is a no-op. Changed source appends a revision while older
translations remain linked to their original source. Create and update reject
brace syntax outside the documented simple named-placeholder format.

### 4. Add translation orchestration

The translate route:

1. Mask placeholders with `tamil_notify.placeholders`.
2. Pass the masked text to the configured `Translator`.
3. Restore placeholders in the returned text.
4. Validate the output against the source with `tamil_notify.validator`.
5. Return `422` and leave persisted translations unchanged if validation fails.
6. Store a valid translation against the current source version.

The translator remains behind its interface. Tests exercise the route with
`FakeTranslator` without loading IndicTrans2 or using a network.

### 5. Add side-effect-free preview

The preview route uses the current source and the same mask, translate,
restore, and validation path as the translate route. It renders named
placeholders using caller-provided `sample_values`. It rejects invalid source
syntax and missing or extra values before invoking the translator, then does
not write a translation or change revision state.

### 6. Map errors at the HTTP boundary

Translate store errors to the agreed HTTP statuses. Keep validation errors
clear enough for a caller to fix placeholders or translation text. Do not
silently convert model or persistence failures into successful responses.

## Test process

`tests/test_api.py` uses FastAPI's test client with injected temporary stores
and fake translators. Avoid tests that require IndicTrans2 dependencies, model
downloads, or network access.

Cover each route:

- Create: success, duplicate ID, empty ID/source, and persisted data.
- Update: changed and unchanged source, stale translation status, missing
  template, and invalid source.
- Translate: success, stored source-version link, placeholder integrity,
  missing/renamed/duplicated placeholders, no Tamil output, missing template,
  and translator failure.
- Preview: successful rendering, missing/extra values, repeated placeholders,
  no-placeholder template, missing template, and no store mutation.
- Fetch/list: empty list, deterministic ordering, revision details, latest
  translation, stale status, and missing template.
- Errors: status codes and stable response shapes for each error category.

Also test the complete lifecycle: create, translate, fetch, update source,
confirm stale status, preview without mutation, translate the new source, and
confirm the translation is current.

Run the focused API tests and then the full suite:

```bash
uv run pytest tests/test_api.py
uv run pytest
```

## Related work

- Template input data format: [Template Format](./template-format.md)

The CLI (issue #8), preview web page (issue #9), and human approval workflow
(issue #10) are not part of this API implementation.
