# Tamil notification templates

Translate English notification templates to Tamil without breaking placeholders.

## Problem

Product notifications are usually only in English. Translating them by hand is slow and often breaks placeholders such as {user_name}.

## How it works

A developer submits an English template. Placeholders are masked, the text is translated with IndicTrans2, then placeholders are restored and validated. A changed English template marks the Tamil one as out of date. The core library and REST API are available now; a command line tool and
preview page are planned.

The API uses Python and FastAPI, with an optional IndicTrans2 backend.

## Run the API

```bash
TAMIL_NOTIFY_TRANSLATOR=fake uv run uvicorn tamil_notify.api:app --reload
```

By default, templates are stored in `data/templates.json`. Set
`TEMPLATES_STORE_PATH` to use another JSON file. The API defaults to the lazy
IndicTrans2 backend; install its optional dependencies with
`uv sync --extra model`. Set `TAMIL_NOTIFY_TRANSLATOR=fake` to run without the
model.

See the [REST API guide](docs/api.md) for endpoints, request examples, and
configuration details.

## Expected deliverables

- Translation library
- API and command line tool
- Sample English and Tamil templates
- Preview page
- Integration guide

Problem statement: https://github.com/tossconf/TossHack26-ProblemStatements/issues/2

Part of the GoDisai and Kaniyam Foundation open source internship.

See the Issues tab for the work items and [CONTRIBUTING.md](CONTRIBUTING.md) before you start.
