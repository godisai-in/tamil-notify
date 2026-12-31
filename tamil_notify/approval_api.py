"""Approval workflow and mode-aware serving routes built on the REST API."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, status
from pydantic import Field, field_validator
from starlette.requests import Request
from starlette.responses import JSONResponse

from tamil_notify.api import APIModel, create_app, get_store
from tamil_notify.approval import (
    ApprovalStore,
    ApprovalStoreError,
    Decision,
    ReviewRecord,
)
from tamil_notify.template_store import (
    TemplateNotFoundError,
    TemplateRecord,
    TemplateStore,
    TranslationRevision,
)
from tamil_notify.translators import Translator
from tamil_notify.validator import validate

_LOGGER = logging.getLogger(__name__)
ServingMode = Literal["production", "development"]


class ReviewRequest(APIModel):
    decision: Decision
    reviewer: str = Field(min_length=1)

    @field_validator("reviewer")
    @classmethod
    def reviewer_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("reviewer must be a non-empty string")
        return stripped


class ReviewResponse(APIModel):
    template_id: str
    translation_version: int
    source_version: int
    text: str
    reviewer: str
    decision: Decision
    reviewed_at: str


class ServedTemplateResponse(APIModel):
    template_id: str
    mode: ServingMode
    source_version: int
    translation_version: int
    text: str
    approved: bool
    status: Literal["approved", "draft", "rejected"]


def get_approval_store(request: Request) -> ApprovalStore:
    """Return the application-scoped approval store."""
    return request.app.state.approval_store


def get_serving_mode(request: Request) -> ServingMode:
    """Return the validated serving mode ('production' or 'development')."""
    return request.app.state.serving_mode


def _configured_mode(mode: str | None = None) -> ServingMode:
    raw = os.environ.get("TAMIL_NOTIFY_MODE", "production") if mode is None else mode
    normalized = raw.strip().casefold()
    if normalized == "production":
        return "production"
    if normalized == "development":
        return "development"
    raise RuntimeError(
        "TAMIL_NOTIFY_MODE must be either 'production' or 'development'"
    )


def _review_response(review: ReviewRecord) -> ReviewResponse:
    return ReviewResponse(
        template_id=review.template_id,
        translation_version=review.translation_version,
        source_version=review.source_version,
        text=review.text,
        reviewer=review.reviewer,
        decision=review.decision,
        reviewed_at=review.reviewed_at,
    )


def _find_revision(
    record: TemplateRecord, version: int
) -> TranslationRevision | None:
    for revision in record.translation_revisions:
        if revision.version == version:
            return revision
    return None


def _is_matching_approval(
    review: ReviewRecord | None,
    revision: TranslationRevision,
    current_source_version: int,
) -> bool:
    return (
        review is not None
        and review.decision == "approved"
        and revision.source_version == current_source_version
        and review.source_version == revision.source_version
        and review.text == revision.text
    )


def create_approval_app(
    *,
    store: TemplateStore | None = None,
    translator: Translator | None = None,
    approval_store: ApprovalStore | None = None,
    mode: str | None = None,
) -> FastAPI:
    """Create the API application with human review and served endpoints."""
    serving_mode = _configured_mode(mode)
    approvals_path = Path(
        os.environ.get("APPROVALS_STORE_PATH", "data/approvals.json")
    )
    resolved_approval_store = (
        approval_store
        if approval_store is not None
        else ApprovalStore(approvals_path)
    )

    application = create_app(store=store, translator=translator)
    application.state.approval_store = resolved_approval_store
    application.state.serving_mode = serving_mode

    @application.exception_handler(ApprovalStoreError)
    async def handle_approval_store_error(
        _request: Request, exc: ApprovalStoreError
    ) -> JSONResponse:
        _LOGGER.error(
            "Approval store operation failed: %s",
            exc,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Approval store operation failed."},
        )

    @application.post(
        "/api/templates/{template_id}/translations/{version}/review",
        response_model=ReviewResponse,
    )
    def review_translation(
        template_id: str,
        version: int,
        body: ReviewRequest,
        template_store: Annotated[TemplateStore, Depends(get_store)],
        approvals: Annotated[ApprovalStore, Depends(get_approval_store)],
    ) -> ReviewResponse:
        try:
            record = template_store.get_template(template_id)
        except TemplateNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Template not found.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        revision = _find_revision(record, version)
        if revision is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Translation revision not found.",
            )

        if body.decision == "approved":
            if revision.source_version != record.current_source.version:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Cannot approve a translation made from an old English source."
                    ),
                )
            validation = validate(record.current_source.text, revision.text)
            if not validation.ok:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "message": "Translation failed validation.",
                        "errors": [
                            {
                                "kind": error.kind,
                                "message": error.message,
                                "placeholder": error.placeholder,
                            }
                            for error in validation.errors
                        ],
                    },
                )

        review = approvals.record_review(
            template_id=record.template_id,
            translation_version=revision.version,
            source_version=revision.source_version,
            text=revision.text,
            reviewer=body.reviewer,
            decision=body.decision,
        )
        return _review_response(review)

    @application.get(
        "/api/templates/{template_id}/served",
        response_model=ServedTemplateResponse,
    )
    def get_served_translation(
        template_id: str,
        template_store: Annotated[TemplateStore, Depends(get_store)],
        approvals: Annotated[ApprovalStore, Depends(get_approval_store)],
        current_mode: Annotated[ServingMode, Depends(get_serving_mode)],
    ) -> ServedTemplateResponse:
        try:
            record = template_store.get_template(template_id)
        except TemplateNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Template not found.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        current_source_version = record.current_source.version
        current_revisions = [
            revision
            for revision in reversed(record.translation_revisions)
            if revision.source_version == current_source_version
        ]

        if current_mode == "production":
            for revision in current_revisions:
                latest_review = approvals.latest_review_for_revision(
                    record.template_id, revision.version
                )
                if _is_matching_approval(
                    latest_review, revision, current_source_version
                ):
                    return ServedTemplateResponse(
                        template_id=record.template_id,
                        mode=current_mode,
                        source_version=current_source_version,
                        translation_version=revision.version,
                        text=revision.text,
                        approved=True,
                        status="approved",
                    )
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No approved translation available for the current source.",
            )

        if not current_revisions:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No translation available for the current source.",
            )

        latest_current = current_revisions[0]
        latest_review = approvals.latest_review_for_revision(
            record.template_id, latest_current.version
        )
        is_approved = _is_matching_approval(
            latest_review, latest_current, current_source_version
        )
        if is_approved:
            revision_status: Literal["approved", "draft", "rejected"] = "approved"
        elif (
            latest_review is not None
            and latest_review.decision == "rejected"
            and latest_review.source_version == latest_current.source_version
            and latest_review.text == latest_current.text
        ):
            revision_status = "rejected"
        else:
            revision_status = "draft"

        return ServedTemplateResponse(
            template_id=record.template_id,
            mode=current_mode,
            source_version=current_source_version,
            translation_version=latest_current.version,
            text=latest_current.text,
            approved=is_approved,
            status=revision_status,
        )

    return application


app = create_approval_app()
