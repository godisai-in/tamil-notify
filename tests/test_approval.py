"""Tests for human review, approval persistence, and mode-aware serving."""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from tamil_notify.approval import ApprovalStore, InvalidApprovalStoreError
from tamil_notify.approval_api import create_approval_app
from tamil_notify.template_store import TemplateStore
from tamil_notify.translators import FakeTranslator


def make_client(
    tmp_path,
    *,
    mode: str = "production",
) -> tuple[TestClient, TemplateStore, ApprovalStore]:
    store = TemplateStore(tmp_path / "templates.json")
    approvals = ApprovalStore(tmp_path / "approvals.json")
    app = create_approval_app(
        store=store,
        translator=FakeTranslator(),
        approval_store=approvals,
        mode=mode,
    )
    return TestClient(app), store, approvals


def create_and_translate(
    client: TestClient,
    template_id: str = "order_shipped",
    source_text: str = "Hi {user_name}, order {order_id} has shipped.",
) -> dict:
    created = client.post(
        "/api/templates",
        json={"template_id": template_id, "source_text": source_text},
    )
    assert created.status_code == 201
    translated = client.post(f"/api/templates/{template_id}/translate")
    assert translated.status_code == 200
    return translated.json()


def test_draft_not_served_in_production_and_never_falls_back_to_english(tmp_path):
    client, _, _ = make_client(tmp_path, mode="production")
    create_and_translate(client, "welcome", "Hello {name}.")

    served = client.get("/api/templates/welcome/served")

    assert served.status_code == 404
    assert "Hello" not in served.text


def test_approved_translation_is_served_in_production(tmp_path):
    client, _, _ = make_client(tmp_path, mode="production")
    create_and_translate(client, "welcome", "Hello {name}.")

    reviewed = client.post(
        "/api/templates/welcome/translations/1/review",
        json={"decision": "approved", "reviewer": "Anitha"},
    )
    assert reviewed.status_code == 200
    review_data = reviewed.json()
    assert review_data["decision"] == "approved"
    assert review_data["reviewer"] == "Anitha"
    assert review_data["source_version"] == 1
    assert review_data["translation_version"] == 1
    assert review_data["reviewed_at"].endswith("Z")
    datetime.fromisoformat(review_data["reviewed_at"].replace("Z", "+00:00"))

    served = client.get("/api/templates/welcome/served")
    assert served.status_code == 200
    data = served.json()
    assert data["mode"] == "production"
    assert data["translation_version"] == 1
    assert data["source_version"] == 1
    assert data["text"] == "மொழிபெயர்ப்பு: Hello {name}."
    assert data["approved"] is True
    assert data["status"] == "approved"

    # Existing REST API endpoint continues to report draft status.
    fetched = client.get("/api/templates/welcome")
    assert fetched.status_code == 200
    assert fetched.json()["latest_translation"]["status"] == "draft"


def test_rejected_and_revoked_translations_are_not_served_in_production(tmp_path):
    client, _, _ = make_client(tmp_path, mode="production")
    create_and_translate(client, "welcome", "Hello {name}.")

    rejected = client.post(
        "/api/templates/welcome/translations/1/review",
        json={"decision": "rejected", "reviewer": "Anitha"},
    )
    assert rejected.status_code == 200
    assert client.get("/api/templates/welcome/served").status_code == 404

    # Approve then revoke by rejecting later: latest decision wins.
    assert (
        client.post(
            "/api/templates/welcome/translations/1/review",
            json={"decision": "approved", "reviewer": "Anitha"},
        ).status_code
        == 200
    )
    assert client.get("/api/templates/welcome/served").status_code == 200

    revoked = client.post(
        "/api/templates/welcome/translations/1/review",
        json={"decision": "rejected", "reviewer": "Karthik"},
    )
    assert revoked.status_code == 200
    assert client.get("/api/templates/welcome/served").status_code == 404


def test_english_change_hides_old_approval_and_refuses_stale_approval(tmp_path):
    client, _, _ = make_client(tmp_path, mode="production")
    create_and_translate(client, "welcome", "Hello {name}.")
    assert (
        client.post(
            "/api/templates/welcome/translations/1/review",
            json={"decision": "approved", "reviewer": "Anitha"},
        ).status_code
        == 200
    )
    assert client.get("/api/templates/welcome/served").status_code == 200

    patched = client.patch(
        "/api/templates/welcome",
        json={"source_text": "Good morning {name}."},
    )
    assert patched.status_code == 200

    assert client.get("/api/templates/welcome/served").status_code == 404

    stale_review = client.post(
        "/api/templates/welcome/translations/1/review",
        json={"decision": "approved", "reviewer": "Anitha"},
    )
    assert stale_review.status_code == 409


def test_new_draft_keeps_older_approved_translation_of_same_source(tmp_path):
    prod_client, store, approvals = make_client(tmp_path, mode="production")
    create_and_translate(prod_client, "welcome", "Hello {name}.")
    assert (
        prod_client.post(
            "/api/templates/welcome/translations/1/review",
            json={"decision": "approved", "reviewer": "Anitha"},
        ).status_code
        == 200
    )

    # Create a newer draft (v2) for the same source version (1).
    second_draft = prod_client.post("/api/templates/welcome/translate")
    assert second_draft.status_code == 200
    assert len(second_draft.json()["translation_revisions"]) == 2

    served_prod = prod_client.get("/api/templates/welcome/served")
    assert served_prod.status_code == 200
    assert served_prod.json()["translation_version"] == 1
    assert served_prod.json()["approved"] is True

    # Development mode serves the latest draft (v2) and reports approved=False.
    dev_client = TestClient(
        create_approval_app(
            store=store,
            translator=FakeTranslator(),
            approval_store=approvals,
            mode="development",
        )
    )
    served_dev = dev_client.get("/api/templates/welcome/served")
    assert served_dev.status_code == 200
    assert served_dev.json()["translation_version"] == 2
    assert served_dev.json()["approved"] is False
    assert served_dev.json()["status"] == "draft"


def test_development_mode_reports_approval_and_requires_current_translation(
    tmp_path,
):
    client, _, _ = make_client(tmp_path, mode="development")
    create_and_translate(client, "welcome", "Hello {name}.")

    draft_resp = client.get("/api/templates/welcome/served")
    assert draft_resp.status_code == 200
    assert draft_resp.json()["approved"] is False
    assert draft_resp.json()["status"] == "draft"

    assert (
        client.post(
            "/api/templates/welcome/translations/1/review",
            json={"decision": "approved", "reviewer": "Anitha"},
        ).status_code
        == 200
    )
    approved_resp = client.get("/api/templates/welcome/served")
    assert approved_resp.status_code == 200
    assert approved_resp.json()["approved"] is True
    assert approved_resp.json()["status"] == "approved"

    # After English changes, there is no translation for the new source yet.
    assert (
        client.patch(
            "/api/templates/welcome",
            json={"source_text": "Good evening {name}."},
        ).status_code
        == 200
    )
    assert client.get("/api/templates/welcome/served").status_code == 404


def test_approve_runs_validate_again_before_approving(tmp_path):
    client, store, _ = make_client(tmp_path, mode="production")
    store.create_template("welcome", "Hello {name}.")
    store.add_translation("welcome", "வணக்கம்")  # missing {name}

    response = client.post(
        "/api/templates/welcome/translations/1/review",
        json={"decision": "approved", "reviewer": "Anitha"},
    )

    assert response.status_code == 422
    assert "errors" in response.json()["detail"]
    assert client.get("/api/templates/welcome/served").status_code == 404


def test_unknown_template_id_or_version_returns_404(tmp_path):
    client, _, _ = make_client(tmp_path, mode="production")
    create_and_translate(client, "welcome", "Hello {name}.")

    assert (
        client.post(
            "/api/templates/missing/translations/1/review",
            json={"decision": "approved", "reviewer": "Anitha"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/templates/welcome/translations/99/review",
            json={"decision": "approved", "reviewer": "Anitha"},
        ).status_code
        == 404
    )
    assert client.get("/api/templates/missing/served").status_code == 404


@pytest.mark.parametrize("reviewer", ["", "   "])
def test_blank_reviewer_is_rejected_with_422(tmp_path, reviewer):
    client, _, _ = make_client(tmp_path, mode="production")
    create_and_translate(client, "welcome", "Hello {name}.")

    response = client.post(
        "/api/templates/welcome/translations/1/review",
        json={"decision": "approved", "reviewer": reviewer},
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "raw",
    [
        "{corrupt json",
        json.dumps({"schema_version": 99, "reviews": []}),
        json.dumps(
            {
                "schema_version": 1,
                "reviews": [
                    {
                        "template_id": "welcome",
                        "translation_version": 1,
                        "source_version": 1,
                        "text": "வணக்கம்",
                        "reviewer": "Anitha",
                        "decision": "maybe",
                        "reviewed_at": "2026-12-31T10:00:00Z",
                    }
                ],
            }
        ),
    ],
)
def test_corrupt_approvals_file_raises_error_never_approved(
    tmp_path, monkeypatch, raw
):
    approvals_path = tmp_path / "approvals.json"
    approvals_path.write_text(raw, encoding="utf-8")

    with pytest.raises(InvalidApprovalStoreError):
        ApprovalStore(approvals_path)

    monkeypatch.setenv("TEMPLATES_STORE_PATH", str(tmp_path / "templates.json"))
    monkeypatch.setenv("APPROVALS_STORE_PATH", str(approvals_path))
    monkeypatch.setenv("TAMIL_NOTIFY_TRANSLATOR", "fake")
    with pytest.raises(InvalidApprovalStoreError):
        create_approval_app(mode="production")


def test_text_mismatch_between_store_and_approval_is_not_served(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.create_template("welcome", "Hello {name}.")
    store.add_translation("welcome", "வணக்கம் {name}.")

    approvals_path = tmp_path / "approvals.json"
    approvals = ApprovalStore(approvals_path)
    approvals.record_review(
        template_id="welcome",
        translation_version=1,
        source_version=1,
        text="வேறு உரை {name}.",
        reviewer="Anitha",
        decision="approved",
    )

    client = TestClient(
        create_approval_app(
            store=store,
            translator=FakeTranslator(),
            approval_store=approvals,
            mode="production",
        )
    )
    assert client.get("/api/templates/welcome/served").status_code == 404


def test_reviews_survive_restart(tmp_path, monkeypatch):
    store_path = tmp_path / "templates.json"
    approvals_path = tmp_path / "approvals.json"
    monkeypatch.setenv("TEMPLATES_STORE_PATH", str(store_path))
    monkeypatch.setenv("APPROVALS_STORE_PATH", str(approvals_path))
    monkeypatch.setenv("TAMIL_NOTIFY_TRANSLATOR", "fake")
    monkeypatch.setenv("TAMIL_NOTIFY_MODE", "production")

    first_client = TestClient(create_approval_app())
    create_and_translate(first_client, "welcome", "Hello {name}.")
    assert (
        first_client.post(
            "/api/templates/welcome/translations/1/review",
            json={"decision": "approved", "reviewer": "Anitha"},
        ).status_code
        == 200
    )

    restarted_client = TestClient(create_approval_app())
    served = restarted_client.get("/api/templates/welcome/served")
    assert served.status_code == 200
    assert served.json()["text"] == "மொழிபெயர்ப்பு: Hello {name}."
    assert served.json()["approved"] is True


def test_invalid_mode_fails_at_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("TEMPLATES_STORE_PATH", str(tmp_path / "templates.json"))
    monkeypatch.setenv("APPROVALS_STORE_PATH", str(tmp_path / "approvals.json"))
    monkeypatch.setenv("TAMIL_NOTIFY_TRANSLATOR", "fake")
    monkeypatch.setenv("TAMIL_NOTIFY_MODE", "staging")

    with pytest.raises(RuntimeError, match="TAMIL_NOTIFY_MODE"):
        create_approval_app()
