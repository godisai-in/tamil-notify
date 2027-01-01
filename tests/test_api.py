"""Tests for the template REST API."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from fastapi.testclient import TestClient

import tamil_notify.api as api
from tamil_notify.api import create_app
from tamil_notify.template_store import TemplateStore
from tamil_notify.translators import FakeTranslator, Translator


class FixedTranslator(Translator):
    def __init__(self, output: str) -> None:
        self.output = output
        self.calls: list[list[str]] = []

    def translate(
        self, texts: Sequence[str], target_lang: str = "ta"
    ) -> list[str]:
        self.calls.append(list(texts))
        return [self.output for _ in texts]


class FailingTranslator(Translator):
    def translate(
        self, texts: Sequence[str], target_lang: str = "ta"
    ) -> list[str]:
        raise RuntimeError("private backend details")


def make_client(
    tmp_path,
    translator: Translator | None = None,
) -> tuple[TestClient, TemplateStore]:
    store = TemplateStore(tmp_path / "templates.json")
    app = create_app(store=store, translator=translator or FakeTranslator())
    return TestClient(app), store


def create(client: TestClient, template_id: str, source_text: str):
    return client.post(
        "/api/templates",
        json={"template_id": template_id, "source_text": source_text},
    )


def test_create_template_returns_initial_revision(tmp_path):
    client, _ = make_client(tmp_path)

    response = create(client, "order_shipped", "Hello {name}.")

    assert response.status_code == 201
    data = response.json()
    assert data["template_id"] == "order_shipped"
    assert data["current_source"] == {"version": 1, "text": "Hello {name}."}
    assert data["source_revisions"] == [data["current_source"]]
    assert data["translation_revisions"] == []
    assert data["latest_translation"] is None
    assert data["translation_is_stale"] is False


def test_duplicate_template_id_returns_conflict(tmp_path):
    client, _ = make_client(tmp_path)
    create(client, "welcome", "Hello.")

    response = create(client, "welcome", "Hi.")

    assert response.status_code == 409
    assert response.json() == {"detail": "Template ID already exists."}


@pytest.mark.parametrize(
    "payload",
    [
        {"template_id": "", "source_text": "Hello."},
        {"template_id": "Bad-ID", "source_text": "Hello."},
        {"template_id": "welcome", "source_text": "   "},
        {"template_id": "welcome", "source_text": "Hello {}."},
        {"template_id": "welcome", "source_text": "Hello {{name}}."},
        {"template_id": "welcome", "source_text": "Hello {amount:.2f}."},
        {"template_id": "welcome", "source_text": "Hello {name."},
        {"template_id": "welcome", "source_text": "Hello name}."},
        {"template_id": "welcome", "source_text": "Hello.", "extra": True},
    ],
)
def test_create_rejects_invalid_input(tmp_path, payload):
    client, _ = make_client(tmp_path)

    response = client.post("/api/templates", json=payload)

    assert response.status_code == 422


def test_create_persists_to_configured_store_path(tmp_path, monkeypatch):
    store_path = tmp_path / "configured" / "templates.json"
    monkeypatch.setenv("TEMPLATES_STORE_PATH", str(store_path))
    client = TestClient(create_app(translator=FakeTranslator()))

    response = create(client, "welcome", "Hello.")

    assert response.status_code == 201
    reopened = TemplateStore(store_path)
    assert reopened.get_template("welcome").current_source.text == "Hello."


def test_default_store_path_is_used_when_environment_is_unset(
    monkeypatch, tmp_path
):
    monkeypatch.delenv("TEMPLATES_STORE_PATH", raising=False)
    monkeypatch.chdir(tmp_path)
    client = TestClient(create_app(translator=FakeTranslator()))

    response = create(client, "welcome", "Hello.")

    assert response.status_code == 201
    assert (tmp_path / "data" / "templates.json").exists()


def test_translator_configuration_is_optional_and_explicit(monkeypatch, tmp_path):
    monkeypatch.setenv("TAMIL_NOTIFY_TRANSLATOR", "fake")
    app = create_app(store=TemplateStore(tmp_path / "fake.json"))
    assert isinstance(app.state.translator, FakeTranslator)

    monkeypatch.setenv("TAMIL_NOTIFY_TRANSLATOR", "unsupported")
    with pytest.raises(RuntimeError, match="TAMIL_NOTIFY_TRANSLATOR"):
        create_app(store=TemplateStore(tmp_path / "unsupported.json"))


def test_configured_translator_is_created_once_and_reused(monkeypatch, tmp_path):
    translator = FixedTranslator("வணக்கம்")
    constructions = []
    monkeypatch.setenv("TAMIL_NOTIFY_TRANSLATOR", "indictrans2")
    monkeypatch.setattr(
        api,
        "IndicTrans2Translator",
        lambda: constructions.append(translator) or translator,
    )
    store = TemplateStore(tmp_path / "templates.json")
    client = TestClient(create_app(store=store))
    create(client, "welcome", "Hello.")

    first = client.post("/api/templates/welcome/translate")
    second = client.post("/api/templates/welcome/translate")

    assert first.status_code == second.status_code == 200
    assert constructions == [translator]
    assert len(translator.calls) == 2


def test_update_source_appends_revision_and_marks_translation_stale(tmp_path):
    client, _ = make_client(tmp_path)
    create(client, "welcome", "Hello {name}.")
    translated = client.post("/api/templates/welcome/translate")
    assert translated.status_code == 200
    assert translated.json()["translation_is_stale"] is False

    response = client.patch(
        "/api/templates/welcome",
        json={"source_text": "Good morning {name}."},
    )

    assert response.status_code == 200
    data = response.json()
    assert [revision["version"] for revision in data["source_revisions"]] == [1, 2]
    assert data["translation_revisions"][0]["source_version"] == 1
    assert data["translation_is_stale"] is True


def test_unchanged_source_update_is_a_no_op(tmp_path):
    client, _ = make_client(tmp_path)
    create(client, "welcome", "Hello.")

    response = client.patch(
        "/api/templates/welcome",
        json={"source_text": "Hello."},
    )

    assert response.status_code == 200
    assert [item["version"] for item in response.json()["source_revisions"]] == [1]


def test_update_unknown_template_returns_not_found(tmp_path):
    client, _ = make_client(tmp_path)

    response = client.patch(
        "/api/templates/missing",
        json={"source_text": "Hello."},
    )

    assert response.status_code == 404


def test_update_rejects_blank_source(tmp_path):
    client, _ = make_client(tmp_path)
    create(client, "welcome", "Hello.")

    response = client.patch(
        "/api/templates/welcome",
        json={"source_text": "  "},
    )

    assert response.status_code == 422


def test_update_rejects_unsupported_source_without_revision(tmp_path):
    client, store = make_client(tmp_path)
    create(client, "welcome", "Hello {name}.")

    response = client.patch(
        "/api/templates/welcome",
        json={"source_text": "Hello {}."},
    )

    assert response.status_code == 422
    assert len(store.get_template("welcome").source_revisions) == 1


def test_translate_masks_restores_and_stores_translation(tmp_path):
    client, _ = make_client(tmp_path)
    create(client, "welcome", "Hello {name}.")

    response = client.post("/api/templates/welcome/translate")

    assert response.status_code == 200
    data = response.json()
    assert data["latest_translation"]["text"] == "மொழிபெயர்ப்பு: Hello {name}."
    assert data["latest_translation"]["source_version"] == 1
    assert data["latest_translation"]["status"] == "draft"
    assert data["translation_is_stale"] is False


@pytest.mark.parametrize(
    "output, expected_kind",
    [
        ("வணக்கம்", "missing"),
        ("வணக்கம் {nam}", "renamed"),
        ("வணக்கம் __V0__ __V0__", "duplicated"),
        ("Hello __V0__", "no_tamil"),
    ],
)
def test_invalid_translation_returns_422_without_saving(
    tmp_path, output, expected_kind
):
    client, store = make_client(tmp_path, FixedTranslator(output))
    create(client, "welcome", "Hello {name}.")

    response = client.post("/api/templates/welcome/translate")

    assert response.status_code == 422
    assert expected_kind in {
        error["kind"] for error in response.json()["detail"]["errors"]
    }
    assert store.get_template("welcome").translation_revisions == ()


def test_failed_retranslation_preserves_existing_translation(tmp_path):
    translator = FixedTranslator("வணக்கம் __V0__")
    client, store = make_client(tmp_path, translator)
    create(client, "welcome", "Hello {name}.")
    assert client.post("/api/templates/welcome/translate").status_code == 200
    previous = store.get_template("welcome").translation_revisions
    translator.output = "வணக்கம்"

    response = client.post("/api/templates/welcome/translate")

    assert response.status_code == 422
    assert store.get_template("welcome").translation_revisions == previous


def test_translate_missing_template_returns_not_found(tmp_path):
    client, _ = make_client(tmp_path)

    response = client.post("/api/templates/missing/translate")

    assert response.status_code == 404


def test_translation_backend_failure_returns_gateway_error(tmp_path):
    client, _ = make_client(tmp_path, FailingTranslator())
    create(client, "welcome", "Hello.")

    response = client.post("/api/templates/welcome/translate")

    assert response.status_code == 502
    assert response.json() == {"detail": "Translation backend failed."}


def test_preview_renders_values_without_persisting_translation(tmp_path):
    client, store = make_client(tmp_path)
    create(client, "order_shipped", "Hi {name}, order {order_id} is ready.")

    response = client.post(
        "/api/templates/order_shipped/preview",
        json={"sample_values": {"name": "Priya", "order_id": "ORD-100"}},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["rendered_source"] == "Hi Priya, order ORD-100 is ready."
    assert data["rendered_translation"] == (
        "மொழிபெயர்ப்பு: Hi Priya, order ORD-100 is ready."
    )
    assert store.get_template("order_shipped").translation_revisions == ()


@pytest.mark.parametrize(
    "sample_values, expected_detail",
    [
        ({"name": "Priya"}, "Missing sample values: order_id."),
        (
            {"name": "Priya", "order_id": "ORD-1", "extra": "value"},
            "Unexpected sample values: extra.",
        ),
    ],
)
def test_preview_requires_exact_sample_value_keys(
    tmp_path, sample_values, expected_detail
):
    translator = FixedTranslator("வணக்கம் __V0__ __V1__")
    client, _ = make_client(tmp_path, translator)
    create(client, "order_shipped", "Hi {name}, order {order_id}.")

    response = client.post(
        "/api/templates/order_shipped/preview",
        json={"sample_values": sample_values},
    )

    assert response.status_code == 422
    assert expected_detail in response.json()["detail"]
    assert translator.calls == []


def test_preview_reuses_one_value_for_repeated_placeholder(tmp_path):
    client, _ = make_client(tmp_path)
    create(client, "payment_notice", "{name}, payment for {name} is ready.")

    response = client.post(
        "/api/templates/payment_notice/preview",
        json={"sample_values": {"name": "Meena"}},
    )

    assert response.status_code == 200
    assert response.json()["rendered_source"] == (
        "Meena, payment for Meena is ready."
    )


def test_preview_without_placeholders_accepts_empty_values(tmp_path):
    client, _ = make_client(tmp_path)
    create(client, "welcome", "Welcome.")

    response = client.post(
        "/api/templates/welcome/preview",
        json={"sample_values": {}},
    )

    assert response.status_code == 200
    assert response.json()["rendered_source"] == "Welcome."


def test_preview_rejects_unsupported_placeholder_style(tmp_path):
    translator = FixedTranslator("வணக்கம்")
    client, store = make_client(tmp_path, translator)
    store.create_template("welcome", "Hello {}.")

    response = client.post(
        "/api/templates/welcome/preview",
        json={"sample_values": {}},
    )

    assert response.status_code == 422
    assert "named placeholders" in response.json()["detail"]
    assert translator.calls == []


def test_preview_unknown_template_returns_not_found(tmp_path):
    client, _ = make_client(tmp_path)

    response = client.post(
        "/api/templates/missing/preview",
        json={"sample_values": {}},
    )

    assert response.status_code == 404


def test_fetch_list_is_sorted_and_fetch_one_includes_revisions(tmp_path):
    client, _ = make_client(tmp_path)
    assert client.get("/api/templates").json() == []
    create(client, "z_template", "Last.")
    create(client, "a_template", "First.")
    client.post("/api/templates/a_template/translate")

    listed = client.get("/api/templates")
    fetched = client.get("/api/templates/a_template")

    assert listed.status_code == 200
    assert [item["template_id"] for item in listed.json()] == [
        "a_template",
        "z_template",
    ]
    assert fetched.status_code == 200
    assert fetched.json()["latest_translation"]["source_version"] == 1
    assert fetched.json()["translation_is_stale"] is False


def test_fetch_unknown_template_returns_not_found(tmp_path):
    client, _ = make_client(tmp_path)

    response = client.get("/api/templates/missing")

    assert response.status_code == 404


def test_store_write_failure_returns_sanitized_server_error(tmp_path):
    parent_file = tmp_path / "not_a_directory"
    store = TemplateStore(parent_file / "templates.json")
    parent_file.write_text("block directory creation", encoding="utf-8")
    client = TestClient(create_app(store=store, translator=FakeTranslator()))

    response = create(client, "welcome", "Hello.")

    assert response.status_code == 500
    assert response.json() == {"detail": "Template store operation failed."}
    assert "block directory creation" not in response.text


def test_full_template_lifecycle(tmp_path):
    client, store = make_client(tmp_path)
    created = create(client, "welcome", "Hello {name}.")
    assert created.status_code == 201

    first_translation = client.post("/api/templates/welcome/translate")
    assert first_translation.status_code == 200
    assert first_translation.json()["translation_is_stale"] is False

    updated = client.patch(
        "/api/templates/welcome",
        json={"source_text": "Good morning {name}."},
    )
    assert updated.status_code == 200
    assert updated.json()["translation_is_stale"] is True

    preview = client.post(
        "/api/templates/welcome/preview",
        json={"sample_values": {"name": "Priya"}},
    )
    assert preview.status_code == 200
    assert preview.json()["rendered_source"] == "Good morning Priya."
    assert len(store.get_template("welcome").translation_revisions) == 1

    second_translation = client.post("/api/templates/welcome/translate")
    assert second_translation.status_code == 200
    data = second_translation.json()
    assert data["translation_is_stale"] is False
    assert [item["source_version"] for item in data["translation_revisions"]] == [
        1,
        2,
    ]
