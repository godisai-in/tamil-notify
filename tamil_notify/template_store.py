"""Persist notification templates and their source-linked Tamil revisions."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SCHEMA_VERSION = 1


class TemplateStoreError(Exception):
    """Base exception for template-store errors."""


class TemplateNotFoundError(TemplateStoreError):
    """Raised when an operation references an unknown template ID."""


class TemplateAlreadyExistsError(TemplateStoreError):
    """Raised when creating a template with an ID already in the store."""


class InvalidStoreError(TemplateStoreError):
    """Raised when persisted store data is malformed or unsupported."""


@dataclass(frozen=True)
class SourceRevision:
    """One immutable English source revision."""

    version: int
    text: str


@dataclass(frozen=True)
class TranslationRevision:
    """One immutable Tamil translation tied to an English source revision."""

    version: int
    source_version: int
    text: str


@dataclass(frozen=True)
class TemplateRecord:
    """A template and its complete English and Tamil revision histories."""

    template_id: str
    source_revisions: tuple[SourceRevision, ...]
    translation_revisions: tuple[TranslationRevision, ...]

    @property
    def current_source(self) -> SourceRevision:
        """Return the newest English source revision."""
        return self.source_revisions[-1]

    @property
    def latest_translation(self) -> TranslationRevision | None:
        """Return the newest Tamil revision, if one has been added."""
        if not self.translation_revisions:
            return None
        return self.translation_revisions[-1]

    @property
    def translation_is_stale(self) -> bool:
        """Whether the latest Tamil revision refers to an older source."""
        translation = self.latest_translation
        return (
            translation is not None
            and translation.source_version != self.current_source.version
        )


def _require_non_empty_string(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _require_template_id(template_id: object) -> str:
    value = _require_non_empty_string(template_id, "template_id")
    if value != value.strip():
        raise ValueError("template_id must not have leading or trailing whitespace")
    return value


def _read_int(value: object, field_name: str) -> int:
    if type(value) is not int:
        raise InvalidStoreError(f"{field_name} must be an integer")
    return value


def _read_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidStoreError(f"{field_name} must be a non-empty string")
    return value


def _expect_keys(
    value: dict[str, Any], expected: set[str], field_name: str
) -> None:
    if set(value) != expected:
        raise InvalidStoreError(f"{field_name} has unsupported or missing fields")


class TemplateStore:
    """Store template revisions in a JSON file.

    A store instance loads its file at construction. Use one writer at a time;
    concurrent writes from separate instances are not coordinated.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._templates = self._load()

    def create_template(self, template_id: str, source_text: str) -> TemplateRecord:
        """Create a template with its first English source revision."""
        template_id = _require_template_id(template_id)
        source_text = _require_non_empty_string(source_text, "source_text")
        if template_id in self._templates:
            raise TemplateAlreadyExistsError(
                f"template already exists: {template_id!r}"
            )

        record = TemplateRecord(
            template_id=template_id,
            source_revisions=(SourceRevision(version=1, text=source_text),),
            translation_revisions=(),
        )
        updated = {**self._templates, template_id: record}
        self._save(updated)
        self._templates = updated
        return record

    def get_template(self, template_id: str) -> TemplateRecord:
        """Return a template or raise ``TemplateNotFoundError``."""
        template_id = _require_template_id(template_id)
        try:
            return self._templates[template_id]
        except KeyError as exc:
            raise TemplateNotFoundError(
                f"template not found: {template_id!r}"
            ) from exc

    def list_templates(self) -> tuple[TemplateRecord, ...]:
        """Return all templates sorted by ID."""
        return tuple(self._templates[key] for key in sorted(self._templates))

    def update_source(self, template_id: str, source_text: str) -> TemplateRecord:
        """Append a source revision when the English text has changed."""
        record = self.get_template(template_id)
        source_text = _require_non_empty_string(source_text, "source_text")
        if source_text == record.current_source.text:
            return record

        updated_record = TemplateRecord(
            template_id=record.template_id,
            source_revisions=(
                *record.source_revisions,
                SourceRevision(
                    version=record.current_source.version + 1,
                    text=source_text,
                ),
            ),
            translation_revisions=record.translation_revisions,
        )
        updated = {**self._templates, record.template_id: updated_record}
        self._save(updated)
        self._templates = updated
        return updated_record

    def add_translation(
        self,
        template_id: str,
        translation_text: str,
        source_version: int | None = None,
    ) -> TemplateRecord:
        """Append a Tamil revision linked to a source revision.

        If ``source_version`` is omitted, the translation is linked to the
        current English source revision.
        """
        record = self.get_template(template_id)
        translation_text = _require_non_empty_string(
            translation_text, "translation_text"
        )
        if source_version is None:
            source_version = record.current_source.version
        if type(source_version) is not int or source_version < 1:
            raise ValueError("source_version must be a positive integer")
        if source_version > record.current_source.version:
            raise ValueError(
                f"source_version {source_version} does not exist for "
                f"template {record.template_id!r}"
            )

        next_version = len(record.translation_revisions) + 1
        updated_record = TemplateRecord(
            template_id=record.template_id,
            source_revisions=record.source_revisions,
            translation_revisions=(
                *record.translation_revisions,
                TranslationRevision(
                    version=next_version,
                    source_version=source_version,
                    text=translation_text,
                ),
            ),
        )
        updated = {**self._templates, record.template_id: updated_record}
        self._save(updated)
        self._templates = updated
        return updated_record

    def _load(self) -> dict[str, TemplateRecord]:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise TemplateStoreError(
                f"could not read template store {str(self._path)!r}: {exc}"
            ) from exc

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise InvalidStoreError(
                f"template store contains invalid JSON: {exc}"
            ) from exc
        return self._decode_store(payload)

    def _decode_store(self, payload: object) -> dict[str, TemplateRecord]:
        if not isinstance(payload, dict):
            raise InvalidStoreError("template store root must be a JSON object")
        _expect_keys(payload, {"schema_version", "templates"}, "template store")
        schema_version = _read_int(payload["schema_version"], "schema_version")
        if schema_version != _SCHEMA_VERSION:
            raise InvalidStoreError(
                f"unsupported template store schema version: {schema_version}"
            )
        serialized_templates = payload["templates"]
        if not isinstance(serialized_templates, list):
            raise InvalidStoreError("templates must be a JSON array")

        templates: dict[str, TemplateRecord] = {}
        for index, serialized in enumerate(serialized_templates):
            field_name = f"templates[{index}]"
            if not isinstance(serialized, dict):
                raise InvalidStoreError(f"{field_name} must be a JSON object")
            _expect_keys(
                serialized,
                {"template_id", "source_revisions", "translation_revisions"},
                field_name,
            )
            template_id = _read_text(serialized["template_id"], "template_id")
            if template_id != template_id.strip():
                raise InvalidStoreError("template_id must not have outer whitespace")
            if template_id in templates:
                raise InvalidStoreError(f"duplicate template ID: {template_id!r}")

            source_revisions = self._decode_source_revisions(
                serialized["source_revisions"], field_name
            )
            translation_revisions = self._decode_translation_revisions(
                serialized["translation_revisions"],
                len(source_revisions),
                field_name,
            )
            templates[template_id] = TemplateRecord(
                template_id=template_id,
                source_revisions=source_revisions,
                translation_revisions=translation_revisions,
            )
        return templates

    @staticmethod
    def _decode_source_revisions(
        serialized: object, field_name: str
    ) -> tuple[SourceRevision, ...]:
        if not isinstance(serialized, list) or not serialized:
            raise InvalidStoreError(
                f"{field_name}.source_revisions must be a non-empty JSON array"
            )
        revisions: list[SourceRevision] = []
        for index, item in enumerate(serialized):
            revision_field = f"{field_name}.source_revisions[{index}]"
            if not isinstance(item, dict):
                raise InvalidStoreError(f"{revision_field} must be a JSON object")
            _expect_keys(item, {"version", "text"}, revision_field)
            version = _read_int(item["version"], f"{revision_field}.version")
            if version != index + 1:
                raise InvalidStoreError(
                    f"{revision_field}.version must be {index + 1}"
                )
            revisions.append(
                SourceRevision(
                    version=version,
                    text=_read_text(item["text"], f"{revision_field}.text"),
                )
            )
        return tuple(revisions)

    @staticmethod
    def _decode_translation_revisions(
        serialized: object, source_count: int, field_name: str
    ) -> tuple[TranslationRevision, ...]:
        if not isinstance(serialized, list):
            raise InvalidStoreError(
                f"{field_name}.translation_revisions must be a JSON array"
            )
        revisions: list[TranslationRevision] = []
        for index, item in enumerate(serialized):
            revision_field = f"{field_name}.translation_revisions[{index}]"
            if not isinstance(item, dict):
                raise InvalidStoreError(f"{revision_field} must be a JSON object")
            _expect_keys(
                item, {"version", "source_version", "text"}, revision_field
            )
            version = _read_int(item["version"], f"{revision_field}.version")
            if version != index + 1:
                raise InvalidStoreError(
                    f"{revision_field}.version must be {index + 1}"
                )
            source_version = _read_int(
                item["source_version"], f"{revision_field}.source_version"
            )
            if not 1 <= source_version <= source_count:
                raise InvalidStoreError(
                    f"{revision_field}.source_version refers to no source revision"
                )
            revisions.append(
                TranslationRevision(
                    version=version,
                    source_version=source_version,
                    text=_read_text(item["text"], f"{revision_field}.text"),
                )
            )
        return tuple(revisions)

    def _save(self, templates: dict[str, TemplateRecord]) -> None:
        payload = {
            "schema_version": _SCHEMA_VERSION,
            "templates": [
                self._encode_record(templates[key]) for key in sorted(templates)
            ],
        }
        temporary_path: Path | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                prefix=f".{self._path.name}.",
                suffix=".tmp",
                dir=self._path.parent,
                delete=False,
            ) as stream:
                temporary_path = Path(stream.name)
                json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, self._path)
        except OSError as exc:
            raise TemplateStoreError(
                f"could not write template store {str(self._path)!r}: {exc}"
            ) from exc
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass

    @staticmethod
    def _encode_record(record: TemplateRecord) -> dict[str, object]:
        return {
            "template_id": record.template_id,
            "source_revisions": [
                {"version": revision.version, "text": revision.text}
                for revision in record.source_revisions
            ],
            "translation_revisions": [
                {
                    "version": revision.version,
                    "source_version": revision.source_version,
                    "text": revision.text,
                }
                for revision in record.translation_revisions
            ],
        }
