"""Persist human review decisions for translated template revisions."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Literal

_SCHEMA_VERSION = 1
Decision = Literal["approved", "rejected"]
_VALID_DECISIONS: frozenset[str] = frozenset({"approved", "rejected"})


class ApprovalStoreError(Exception):
    """Base exception for approval-store errors."""


class InvalidApprovalStoreError(ApprovalStoreError):
    """Raised when persisted approval data is malformed or unsupported."""


@dataclass(frozen=True)
class ReviewRecord:
    """One immutable human review decision for a translation revision."""

    template_id: str
    translation_version: int
    source_version: int
    text: str
    reviewer: str
    decision: Decision
    reviewed_at: str


def _require_non_empty_string(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _require_template_id(template_id: object) -> str:
    value = _require_non_empty_string(template_id, "template_id")
    if value != value.strip():
        raise ValueError("template_id must not have leading or trailing whitespace")
    return value


def _require_positive_int(value: object, field_name: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{field_name} must be a positive integer")
    return value


def _read_positive_int(value: object, field_name: str) -> int:
    if type(value) is not int or value < 1:
        raise InvalidApprovalStoreError(
            f"{field_name} must be a positive integer"
        )
    return value


def _read_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidApprovalStoreError(
            f"{field_name} must be a non-empty string"
        )
    return value


def _read_utc_timestamp(value: object, field_name: str) -> str:
    text = _read_text(value, field_name)
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise InvalidApprovalStoreError(
            f"{field_name} must be a valid ISO 8601 UTC timestamp"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(None):
        raise InvalidApprovalStoreError(f"{field_name} must be in UTC")
    return text


def _expect_keys(
    value: dict[str, Any], expected: set[str], field_name: str
) -> None:
    if set(value) != expected:
        raise InvalidApprovalStoreError(
            f"{field_name} has unsupported or missing fields"
        )


class ApprovalStore:
    """Store translation review decisions in a JSON file under a lock."""

    def __init__(self, path: str | Path = "data/approvals.json") -> None:
        self._path = Path(path)
        self._lock = Lock()
        self._reviews = self._load()

    def record_review(
        self,
        *,
        template_id: str,
        translation_version: int,
        source_version: int,
        text: str,
        reviewer: str,
        decision: Decision,
        reviewed_at: datetime | None = None,
    ) -> ReviewRecord:
        """Append a review decision and persist the store atomically."""
        template_id = _require_template_id(template_id)
        translation_version = _require_positive_int(
            translation_version, "translation_version"
        )
        source_version = _require_positive_int(source_version, "source_version")
        text = _require_non_empty_string(text, "text")
        reviewer = _require_non_empty_string(reviewer, "reviewer").strip()
        if decision not in _VALID_DECISIONS:
            raise ValueError("decision must be 'approved' or 'rejected'")

        if reviewed_at is None:
            timestamp = datetime.now(timezone.utc)
        else:
            if (
                reviewed_at.tzinfo is None
                or reviewed_at.utcoffset() != timezone.utc.utcoffset(None)
            ):
                raise ValueError("reviewed_at must be a UTC datetime")
            timestamp = reviewed_at
        reviewed_at_iso = timestamp.isoformat().replace("+00:00", "Z")

        record = ReviewRecord(
            template_id=template_id,
            translation_version=translation_version,
            source_version=source_version,
            text=text,
            reviewer=reviewer,
            decision=decision,
            reviewed_at=reviewed_at_iso,
        )

        with self._lock:
            updated = [*self._reviews, record]
            self._save(updated)
            self._reviews = updated
        return record

    def list_reviews(
        self, template_id: str | None = None
    ) -> tuple[ReviewRecord, ...]:
        """Return reviews in chronological order, optionally filtered by ID."""
        if template_id is not None:
            template_id = _require_template_id(template_id)
        with self._lock:
            if template_id is None:
                return tuple(self._reviews)
            return tuple(
                review
                for review in self._reviews
                if review.template_id == template_id
            )

    def latest_review_for_revision(
        self, template_id: str, translation_version: int
    ) -> ReviewRecord | None:
        """Return the latest review for a template translation revision."""
        template_id = _require_template_id(template_id)
        translation_version = _require_positive_int(
            translation_version, "translation_version"
        )
        with self._lock:
            for review in reversed(self._reviews):
                if (
                    review.template_id == template_id
                    and review.translation_version == translation_version
                ):
                    return review
        return None

    def _load(self) -> list[ReviewRecord]:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise ApprovalStoreError(
                f"could not read approval store {str(self._path)!r}: {exc}"
            ) from exc

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise InvalidApprovalStoreError(
                f"approval store contains invalid JSON: {exc}"
            ) from exc
        return self._decode_store(payload)

    def _decode_store(self, payload: object) -> list[ReviewRecord]:
        if not isinstance(payload, dict):
            raise InvalidApprovalStoreError(
                "approval store root must be a JSON object"
            )
        _expect_keys(payload, {"schema_version", "reviews"}, "approval store")
        schema_version = _read_positive_int(
            payload["schema_version"], "schema_version"
        )
        if schema_version != _SCHEMA_VERSION:
            raise InvalidApprovalStoreError(
                f"unsupported approval store schema version: {schema_version}"
            )
        serialized_reviews = payload["reviews"]
        if not isinstance(serialized_reviews, list):
            raise InvalidApprovalStoreError("reviews must be a JSON array")

        reviews: list[ReviewRecord] = []
        expected_fields = {
            "template_id",
            "translation_version",
            "source_version",
            "text",
            "reviewer",
            "decision",
            "reviewed_at",
        }
        for index, item in enumerate(serialized_reviews):
            field_name = f"reviews[{index}]"
            if not isinstance(item, dict):
                raise InvalidApprovalStoreError(
                    f"{field_name} must be a JSON object"
                )
            _expect_keys(item, expected_fields, field_name)
            template_id = _read_text(
                item["template_id"], f"{field_name}.template_id"
            )
            if template_id != template_id.strip():
                raise InvalidApprovalStoreError(
                    f"{field_name}.template_id must not have outer whitespace"
                )
            decision = _read_text(item["decision"], f"{field_name}.decision")
            if decision not in _VALID_DECISIONS:
                raise InvalidApprovalStoreError(
                    f"{field_name}.decision must be 'approved' or 'rejected'"
                )
            reviews.append(
                ReviewRecord(
                    template_id=template_id,
                    translation_version=_read_positive_int(
                        item["translation_version"],
                        f"{field_name}.translation_version",
                    ),
                    source_version=_read_positive_int(
                        item["source_version"], f"{field_name}.source_version"
                    ),
                    text=_read_text(item["text"], f"{field_name}.text"),
                    reviewer=_read_text(
                        item["reviewer"], f"{field_name}.reviewer"
                    ),
                    decision=decision,  # type: ignore[arg-type]
                    reviewed_at=_read_utc_timestamp(
                        item["reviewed_at"], f"{field_name}.reviewed_at"
                    ),
                )
            )
        return reviews

    def _save(self, reviews: list[ReviewRecord]) -> None:
        payload = {
            "schema_version": _SCHEMA_VERSION,
            "reviews": [self._encode_review(review) for review in reviews],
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
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, self._path)
        except OSError as exc:
            raise ApprovalStoreError(
                f"could not write approval store {str(self._path)!r}: {exc}"
            ) from exc
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass

    @staticmethod
    def _encode_review(review: ReviewRecord) -> dict[str, object]:
        return {
            "template_id": review.template_id,
            "translation_version": review.translation_version,
            "source_version": review.source_version,
            "text": review.text,
            "reviewer": review.reviewer,
            "decision": review.decision,
            "reviewed_at": review.reviewed_at,
        }
