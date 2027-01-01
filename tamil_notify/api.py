"""REST API for creating, translating, previewing, and fetching templates."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, StrictStr, field_validator
from starlette.requests import Request
from starlette.responses import JSONResponse

from tamil_notify.placeholders import extract_placeholders, mask, unmask
from tamil_notify.template_store import (
    SourceRevision,
    TemplateAlreadyExistsError,
    TemplateNotFoundError,
    TemplateRecord,
    TemplateStore,
    TemplateStoreError,
    TranslationRevision,
)
from tamil_notify.translators import (
    FakeTranslator,
    IndicTrans2Translator,
    Translator,
)
from tamil_notify.validator import validate

_LOGGER = logging.getLogger(__name__)
_TEMPLATE_ID_PATTERN = r"^[a-z][a-z0-9_]*$"
_SIMPLE_PLACEHOLDER = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*)\}")


def _validate_template_source(value: str) -> str:
    """Reject brace syntax outside the documented named-placeholder format."""
    position = 0
    for match in _SIMPLE_PLACEHOLDER.finditer(value):
        if any(char in "{}" for char in value[position : match.start()]):
            raise ValueError(
                "source_text must use only named placeholders such as {user_name}"
            )
        position = match.end()
    if any(char in "{}" for char in value[position:]):
        raise ValueError(
            "source_text must use only named placeholders such as {user_name}"
        )
    return value


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateTemplateRequest(APIModel):
    template_id: str = Field(min_length=1, pattern=_TEMPLATE_ID_PATTERN)
    source_text: str = Field(min_length=1)

    @field_validator("source_text")
    @classmethod
    def source_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_text must be a non-empty string")
        return _validate_template_source(value)


class UpdateSourceRequest(APIModel):
    source_text: str = Field(min_length=1)

    @field_validator("source_text")
    @classmethod
    def source_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_text must be a non-empty string")
        return _validate_template_source(value)


class PreviewRequest(APIModel):
    sample_values: dict[str, StrictStr]


class SourceRevisionResponse(APIModel):
    version: int
    text: str


class TranslationRevisionResponse(APIModel):
    version: int
    source_version: int
    text: str
    status: Literal["draft"]


class TemplateResponse(APIModel):
    template_id: str
    source_revisions: list[SourceRevisionResponse]
    current_source: SourceRevisionResponse
    translation_revisions: list[TranslationRevisionResponse]
    latest_translation: TranslationRevisionResponse | None
    translation_is_stale: bool


class PreviewResponse(APIModel):
    template_id: str
    source_version: int
    source_text: str
    translation_text: str
    rendered_source: str
    rendered_translation: str


def get_store(request: Request) -> TemplateStore:
    """Return the application-scoped template store."""
    return request.app.state.template_store


def get_store_write_lock(request: Request) -> Lock:
    """Return the application-scoped lock protecting JSON store writes."""
    return request.app.state.store_write_lock


def get_translator(request: Request) -> Translator:
    """Return the application-scoped translator."""
    return request.app.state.translator


def get_translator_lock(request: Request) -> Lock:
    """Return the application-scoped lock protecting translator calls."""
    return request.app.state.translator_lock


def _configured_translator() -> Translator:
    """Construct the configured translator without eagerly loading a model."""
    backend = os.environ.get("TAMIL_NOTIFY_TRANSLATOR", "indictrans2").casefold()
    if backend == "fake":
        return FakeTranslator()
    if backend == "indictrans2":
        return IndicTrans2Translator()
    raise RuntimeError(
        "TAMIL_NOTIFY_TRANSLATOR must be either 'indictrans2' or 'fake'"
    )


def _source_revision_response(revision: SourceRevision) -> SourceRevisionResponse:
    return SourceRevisionResponse(version=revision.version, text=revision.text)


def _translation_revision_response(
    revision: TranslationRevision,
) -> TranslationRevisionResponse:
    return TranslationRevisionResponse(
        version=revision.version,
        source_version=revision.source_version,
        text=revision.text,
        status="draft",
    )


def _template_response(record: TemplateRecord) -> TemplateResponse:
    return TemplateResponse(
        template_id=record.template_id,
        source_revisions=[
            _source_revision_response(revision)
            for revision in record.source_revisions
        ],
        current_source=_source_revision_response(record.current_source),
        translation_revisions=[
            _translation_revision_response(revision)
            for revision in record.translation_revisions
        ],
        latest_translation=(
            _translation_revision_response(record.latest_translation)
            if record.latest_translation is not None
            else None
        ),
        translation_is_stale=record.translation_is_stale,
    )


def _translate(source: str, translator: Translator) -> str:
    try:
        masked = mask(source)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Source cannot be safely masked: {exc}",
        ) from exc

    try:
        translated_texts = translator.translate([masked.text], target_lang="ta")
    except Exception as exc:
        _LOGGER.exception("Configured translation backend failed")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Translation backend failed.",
        ) from exc

    if (
        len(translated_texts) != 1
        or not isinstance(translated_texts[0], str)
        or not translated_texts[0]
    ):
        _LOGGER.error("Translation backend returned an invalid response")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Translation backend returned an invalid response.",
        )

    translated = unmask(translated_texts[0], masked.mapping)
    result = validate(source, translated)
    if not result.ok:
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
                    for error in result.errors
                ],
            },
        )
    return translated


def _sample_keys(source: str) -> dict[str, str]:
    """Map each supported placeholder to its caller-provided value key."""
    keys: dict[str, str] = {}
    for placeholder in extract_placeholders(source):
        match = _SIMPLE_PLACEHOLDER.fullmatch(placeholder)
        if match is None:
            raise ValueError(
                "Preview supports named placeholders such as {user_name} only."
            )
        keys[placeholder] = match.group(1)
    return keys


def _render_preview(text: str, sample_values: dict[str, str]) -> str:
    keys = _sample_keys(text)
    placeholders = sorted(keys, key=len, reverse=True)
    if not placeholders:
        return text
    pattern = re.compile("|".join(re.escape(item) for item in placeholders))
    return pattern.sub(
        lambda match: sample_values[keys[match.group()]],
        text,
    )


def create_app(
    *,
    store: TemplateStore | None = None,
    translator: Translator | None = None,
) -> FastAPI:
    """Create the API application, optionally injecting test dependencies."""
    application = FastAPI(title="Tamil Notify API", version="0.1.0")
    store_path = Path(os.environ.get("TEMPLATES_STORE_PATH", "data/templates.json"))
    application.state.template_store = (
        store if store is not None else TemplateStore(store_path)
    )
    application.state.store_write_lock = Lock()
    application.state.translator = (
        translator if translator is not None else _configured_translator()
    )
    application.state.translator_lock = Lock()

    @application.exception_handler(TemplateStoreError)
    async def handle_store_error(
        _request: Request, exc: TemplateStoreError
    ) -> JSONResponse:
        _LOGGER.error(
            "Template store operation failed: %s",
            exc,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Template store operation failed."},
        )

    @application.post(
        "/api/templates",
        response_model=TemplateResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def create_template(
        body: CreateTemplateRequest,
        template_store: Annotated[TemplateStore, Depends(get_store)],
        store_write_lock: Annotated[Lock, Depends(get_store_write_lock)],
    ) -> TemplateResponse:
        try:
            with store_write_lock:
                record = template_store.create_template(
                    body.template_id, body.source_text
                )
        except TemplateAlreadyExistsError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Template ID already exists.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            ) from exc
        return _template_response(record)

    @application.get("/api/templates", response_model=list[TemplateResponse])
    def list_templates(
        template_store: Annotated[TemplateStore, Depends(get_store)],
    ) -> list[TemplateResponse]:
        return [
            _template_response(record)
            for record in template_store.list_templates()
        ]

    @application.get(
        "/api/templates/{template_id}",
        response_model=TemplateResponse,
    )
    def fetch_template(
        template_id: str,
        template_store: Annotated[TemplateStore, Depends(get_store)],
    ) -> TemplateResponse:
        try:
            return _template_response(template_store.get_template(template_id))
        except TemplateNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Template not found.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            ) from exc

    @application.patch(
        "/api/templates/{template_id}",
        response_model=TemplateResponse,
    )
    def update_source(
        template_id: str,
        body: UpdateSourceRequest,
        template_store: Annotated[TemplateStore, Depends(get_store)],
        store_write_lock: Annotated[Lock, Depends(get_store_write_lock)],
    ) -> TemplateResponse:
        try:
            with store_write_lock:
                record = template_store.update_source(
                    template_id, body.source_text
                )
        except TemplateNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Template not found.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            ) from exc
        return _template_response(record)

    @application.post(
        "/api/templates/{template_id}/translate",
        response_model=TemplateResponse,
    )
    def translate_template(
        template_id: str,
        template_store: Annotated[TemplateStore, Depends(get_store)],
        translator_backend: Annotated[Translator, Depends(get_translator)],
        store_write_lock: Annotated[Lock, Depends(get_store_write_lock)],
        translator_lock: Annotated[Lock, Depends(get_translator_lock)],
    ) -> TemplateResponse:
        try:
            record = template_store.get_template(template_id)
        except TemplateNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Template not found.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            ) from exc

        with translator_lock:
            translated = _translate(record.current_source.text, translator_backend)
        try:
            with store_write_lock:
                updated = template_store.add_translation(
                    template_id,
                    translated,
                    source_version=record.current_source.version,
                )
        except TemplateNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Template not found.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            ) from exc
        return _template_response(updated)

    @application.post(
        "/api/templates/{template_id}/preview",
        response_model=PreviewResponse,
    )
    def preview_template(
        template_id: str,
        body: PreviewRequest,
        template_store: Annotated[TemplateStore, Depends(get_store)],
        translator_backend: Annotated[Translator, Depends(get_translator)],
        translator_lock: Annotated[Lock, Depends(get_translator_lock)],
    ) -> PreviewResponse:
        try:
            record = template_store.get_template(template_id)
        except TemplateNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Template not found.",
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            ) from exc

        source = record.current_source.text
        try:
            expected_keys = set(_sample_keys(source).values())
            actual_keys = set(body.sample_values)
            missing = sorted(expected_keys - actual_keys)
            extra = sorted(actual_keys - expected_keys)
            if missing or extra:
                details = []
                if missing:
                    details.append(f"Missing sample values: {', '.join(missing)}.")
                if extra:
                    details.append(f"Unexpected sample values: {', '.join(extra)}.")
                raise ValueError(" ".join(details))
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            ) from exc
        with translator_lock:
            translated = _translate(source, translator_backend)
        rendered_source = _render_preview(source, body.sample_values)
        rendered_translation = _render_preview(translated, body.sample_values)

        return PreviewResponse(
            template_id=record.template_id,
            source_version=record.current_source.version,
            source_text=source,
            translation_text=translated,
            rendered_source=rendered_source,
            rendered_translation=rendered_translation,
        )

    return application


app = create_app()
