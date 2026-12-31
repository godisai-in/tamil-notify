# Human Review and Approval Guide

This guide documents issue #10: storing human review decisions for Tamil
translation revisions and serving only approved translations in production mode.

## Run the server

Run the approval-enabled API locally with Uvicorn:

```bash
TAMIL_NOTIFY_TRANSLATOR=fake TAMIL_NOTIFY_MODE=development uvicorn tamil_notify.approval_api:app --reload
```

For production serving (the default mode):

```bash
TAMIL_NOTIFY_MODE=production uvicorn tamil_notify.approval_api:app
```

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `TAMIL_NOTIFY_MODE` | `production` | Serving mode (`production` or `development`). Any other value fails at startup. |
| `APPROVALS_STORE_PATH` | `data/approvals.json` | JSON file where human review decisions are persisted atomically under a lock. |
| `TEMPLATES_STORE_PATH` | `data/templates.json` | JSON file for template and translation revisions (inherited from `api.py`). |
| `TAMIL_NOTIFY_TRANSLATOR` | `indictrans2` | Translation backend (`indictrans2` or `fake`). |

## Endpoints

`tamil_notify/approval_api.py` builds on `create_app()` from `tamil_notify/api.py`
and adds two routes:

### Review a translation revision

`POST /api/templates/{template_id}/translations/{version}/review`

```json
{
  "decision": "approved",
  "reviewer": "Anitha"
}
```

- `decision` must be `"approved"` or `"rejected"`.
- `reviewer` must be a non-empty, non-blank string.
- The latest decision on a revision wins, so a subsequent `"rejected"` review
  revokes an earlier approval.
- Approving a translation made from an older English source revision is refused
  with `409 Conflict`.
- `validate()` is run again before approving; invalid translations return `422`.
- Each persisted review records `template_id`, `translation_version`,
  `source_version`, the exact `text`, `reviewer`, `decision`, and UTC timestamp.

### Fetch the served translation

`GET /api/templates/{template_id}/served`

- **`production` mode (default)**: returns `200` with only the newest approved
  revision of the current English source whose text matches the recorded review.
  Returns `404` otherwise—it never falls back to a draft, a rejected revision,
  an outdated approval, or English source text.
- **`development` mode**: returns `200` with the latest translation of the
  current English source and includes `"approved"` (`true`/`false`) and
  `"status"` (`"approved"`, `"draft"`, or `"rejected"`). Returns `404` if no
  translation exists for the current source.

## Known limits

- **No authentication**: the API has no user login or identity verification, so
  the `reviewer` name in review requests is trusted as submitted and is not
  verified.
- **One server process only**: `TemplateStore` and `ApprovalStore` serialize
  writes within a single process. Run only one server worker per JSON store
  file; multiple worker processes are not coordinated.
- **Existing endpoints still show `"draft"`**: `POST /api/templates/{id}/translate`
  and `GET /api/templates/{id}` (inherited from `tamil_notify/api.py`) continue
  to return `"status": "draft"` on `translation_revisions`. Use
  `GET /api/templates/{id}/served` to inspect or serve approved status.

## Tests

Run the approval tests:

```bash
uv run --no-project --with pytest --with fastapi --with httpx2 python -m pytest tests/test_approval.py
```

Run the full test suite:

```bash
uv run --no-project --with pytest --with fastapi --with httpx2 python -m pytest
```
