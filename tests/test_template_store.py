import json

import pytest

from tamil_notify.template_store import (
    InvalidStoreError,
    TemplateAlreadyExistsError,
    TemplateNotFoundError,
    TemplateStore,
    TemplateStoreError,
)


def test_create_and_read_template(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")

    record = store.create_template("order-shipped", "Your order has shipped.")

    assert record.template_id == "order-shipped"
    assert record.current_source.version == 1
    assert record.current_source.text == "Your order has shipped."
    assert record.latest_translation is None
    assert not record.translation_is_stale
    assert store.get_template("order-shipped") == record


def test_duplicate_template_id_is_rejected(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.create_template("welcome", "Welcome.")

    with pytest.raises(TemplateAlreadyExistsError):
        store.create_template("welcome", "Welcome again.")


def test_missing_template_is_reported(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")

    with pytest.raises(TemplateNotFoundError):
        store.get_template("missing")


def test_source_change_marks_latest_translation_stale(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.create_template("welcome", "Welcome, {name}.")
    translated = store.add_translation("welcome", "வரவேற்கிறோம், {name}.")
    assert not translated.translation_is_stale

    updated = store.update_source("welcome", "Hello, {name}.")

    assert [revision.version for revision in updated.source_revisions] == [1, 2]
    assert updated.translation_revisions == translated.translation_revisions
    assert updated.translation_is_stale


def test_new_translation_links_to_current_source_and_preserves_history(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.create_template("welcome", "Welcome, {name}.")
    store.add_translation("welcome", "வரவேற்கிறோம், {name}.")
    store.update_source("welcome", "Hello, {name}.")

    updated = store.add_translation("welcome", "வணக்கம், {name}.")

    assert [revision.version for revision in updated.translation_revisions] == [1, 2]
    assert [revision.source_version for revision in updated.translation_revisions] == [
        1,
        2,
    ]
    assert updated.latest_translation is not None
    assert updated.latest_translation.text == "வணக்கம், {name}."
    assert not updated.translation_is_stale


def test_translation_can_be_linked_to_older_source_version(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.create_template("welcome", "Welcome.")
    store.update_source("welcome", "Hello.")

    record = store.add_translation("welcome", "வரவேற்கிறோம்.", source_version=1)

    assert record.latest_translation is not None
    assert record.latest_translation.source_version == 1
    assert record.translation_is_stale


def test_unchanged_source_is_a_no_op(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    initial = store.create_template("welcome", "Welcome.")

    updated = store.update_source("welcome", "Welcome.")

    assert updated == initial
    assert len(updated.source_revisions) == 1


def test_reverting_source_text_still_creates_a_new_revision(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.create_template("welcome", "Welcome.")
    store.update_source("welcome", "Hello.")

    updated = store.update_source("welcome", "Welcome.")

    assert [revision.text for revision in updated.source_revisions] == [
        "Welcome.",
        "Hello.",
        "Welcome.",
    ]
    assert [revision.version for revision in updated.source_revisions] == [1, 2, 3]


def test_history_survives_reopening_store(tmp_path):
    path = tmp_path / "nested" / "templates.json"
    first_store = TemplateStore(path)
    first_store.create_template("payment", "Payment received.")
    first_store.add_translation("payment", "கட்டணம் பெறப்பட்டது.")
    first_store.update_source("payment", "Your payment was received.")

    reopened = TemplateStore(path)
    record = reopened.get_template("payment")

    assert [revision.version for revision in record.source_revisions] == [1, 2]
    assert [revision.version for revision in record.translation_revisions] == [1]
    assert record.translation_is_stale


def test_templates_are_listed_in_sorted_id_order(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.create_template("z-template", "Last.")
    store.create_template("a-template", "First.")

    assert [record.template_id for record in store.list_templates()] == [
        "a-template",
        "z-template",
    ]


@pytest.mark.parametrize(
    "template_id, source_text",
    [
        ("", "Source."),
        ("  ", "Source."),
        (" spaced ", "Source."),
        ("valid", ""),
        ("valid", "   "),
    ],
)
def test_create_rejects_invalid_id_or_source(tmp_path, template_id, source_text):
    store = TemplateStore(tmp_path / "templates.json")

    with pytest.raises(ValueError):
        store.create_template(template_id, source_text)


def test_update_rejects_empty_source_without_creating_revision(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    original = store.create_template("welcome", "Welcome.")

    with pytest.raises(ValueError):
        store.update_source("welcome", "")

    assert store.get_template("welcome") == original


@pytest.mark.parametrize("source_version", [0, -1, 3, True])
def test_add_translation_rejects_invalid_source_version(tmp_path, source_version):
    store = TemplateStore(tmp_path / "templates.json")
    store.create_template("welcome", "Welcome.")

    with pytest.raises(ValueError):
        store.add_translation(
            "welcome", "வரவேற்கிறோம்.", source_version=source_version
        )


def test_add_translation_rejects_empty_text(tmp_path):
    store = TemplateStore(tmp_path / "templates.json")
    store.create_template("welcome", "Welcome.")

    with pytest.raises(ValueError):
        store.add_translation("welcome", "  ")


def test_parent_directory_write_failure_is_reported(tmp_path):
    parent = tmp_path / "store-directory"
    store = TemplateStore(parent / "templates.json")
    parent.write_text("not a directory", encoding="utf-8")

    with pytest.raises(TemplateStoreError, match="could not write"):
        store.create_template("welcome", "Welcome.")

    assert parent.read_text(encoding="utf-8") == "not a directory"


def test_malformed_json_is_reported(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text("{invalid", encoding="utf-8")

    with pytest.raises(InvalidStoreError, match="invalid JSON"):
        TemplateStore(path)


def test_unsupported_schema_version_is_reported(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text(
        json.dumps({"schema_version": 2, "templates": []}),
        encoding="utf-8",
    )

    with pytest.raises(InvalidStoreError, match="unsupported"):
        TemplateStore(path)


def test_invalid_translation_source_link_is_reported(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "templates": [
                    {
                        "template_id": "welcome",
                        "source_revisions": [{"version": 1, "text": "Welcome."}],
                        "translation_revisions": [
                            {
                                "version": 1,
                                "source_version": 2,
                                "text": "வரவேற்கிறோம்.",
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(InvalidStoreError, match="no source revision"):
        TemplateStore(path)
