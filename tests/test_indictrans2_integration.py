"""Optional real-model IndicTrans2 integration test."""

from __future__ import annotations

import os

import pytest

from tamil_notify.placeholders import mask
from tamil_notify.translators import IndicTrans2Translator


@pytest.mark.slow
@pytest.mark.skipif(
    os.getenv("RUN_MODEL_TESTS") != "1",
    reason="set RUN_MODEL_TESTS=1 to run the real model",
)
def test_indictrans2_translates_sample_templates():
    masked = mask("Hello {name}, your order is ready.")
    texts = [
        "Your payment has been received.",
        masked.text,
        "Please enter your one-time password.",
    ]
    results = IndicTrans2Translator().translate(texts)
    assert len(results) == 3
    assert all(result for result in results)
    assert all(
        any("\u0b80" <= char <= "\u0bff" for char in result)
        for result in results
    )
