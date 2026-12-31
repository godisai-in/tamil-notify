"""Tests for translator interfaces and backends."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from tamil_notify.placeholders import mask, tokens_intact, unmask
from tamil_notify.translators import (
    FakeTranslator,
    IndicTrans2Translator,
    Translator,
)


ROOT = Path(__file__).resolve().parent.parent


def test_fake_returns_ordered_strings_and_keeps_tokens():
    translator = FakeTranslator()
    texts = ["Hello __V0__", "Second [[1]] and <ph2>", "XQ3Z"]
    results = translator.translate(texts)
    assert len(results) == len(texts)
    assert results == [
        "மொழிபெயர்ப்பு: " + text for text in texts
    ]
    assert "__V0__" in results[0]
    assert "[[1]]" in results[1] and "<ph2>" in results[1]
    assert "XQ3Z" in results[2]


def test_fake_reverse_tokens():
    result = FakeTranslator(reverse_tokens=True).translate(
        ["A __V0__ B <ph1> C"]
    )[0]
    assert result == "மொழிபெயர்ப்பு: A <ph1> B __V0__ C"


def test_fake_drop_token():
    result = FakeTranslator(drop_token=True).translate(
        ["A __V0__ B [[1]]"]
    )[0]
    assert result == "மொழிபெயர்ப்பு: A  B [[1]]"


def test_fake_damage_token():
    result = FakeTranslator(damage_token=True).translate(
        ["A __V0__ B"]
    )[0]
    assert result == "மொழிபெயர்ப்பு: A _ V0 _ B"


def test_fake_fail_times():
    translator = FakeTranslator(fail_times=2)
    assert translator.translate(["A __V0__"])[0] == (
        "மொழிபெயர்ப்பு: A _ V0 _"
    )
    assert translator.translate(["A __V0__"])[0] == (
        "மொழிபெயர்ப்பு: A _ V0 _"
    )
    assert translator.translate(["A __V0__"])[0] == (
        "மொழிபெயர்ப்பு: A __V0__"
    )


class SmallTranslator(Translator):
    def translate(
        self, texts: Sequence[str], target_lang: str = "ta"
    ) -> list[str]:
        return ["[small] " + text for text in texts]


def run_template_backend(translator: Translator, template: str) -> str:
    masked = mask(template)
    translated = translator.translate([masked.text])
    assert tokens_intact(translated[0], masked.mapping)
    return unmask(translated[0], masked.mapping)


@pytest.mark.parametrize(
    "translator", [FakeTranslator(), SmallTranslator()]
)
def test_backends_swap_without_template_handling_change(translator):
    template = "Hello {name}, your order {order_id} is ready."
    output = run_template_backend(translator, template)
    assert "Hello" in output
    assert "{name}" in output and "{order_id}" in output


def test_translator_cannot_be_instantiated():
    with pytest.raises(TypeError):
        Translator()


class BatchTranslator(IndicTrans2Translator):
    def __init__(self) -> None:
        super().__init__(batch_size=2)
        self.calls = []

    def _translate_batch(self, batch: list[str]) -> list[str]:
        self.calls.append(list(batch))
        return [f"translated:{text}" for text in batch]


def test_indictrans2_batches_in_order():
    translator = BatchTranslator()
    texts = ["0", "1", "2", "3", "4"]
    assert translator.translate(texts) == [
        f"translated:{text}" for text in texts
    ]
    assert translator.calls == [["0", "1"], ["2", "3"], ["4"]]


def test_indictrans2_empty_does_not_call_batch():
    translator = BatchTranslator()
    assert translator.translate([]) == []
    assert translator.calls == []


def test_indictrans2_unsupported_language():
    with pytest.raises(ValueError, match="ta"):
        IndicTrans2Translator().translate(["hello"], target_lang="xx")


class MismatchedTranslator(IndicTrans2Translator):
    def _translate_batch(self, batch: list[str]) -> list[str]:
        return [f"translated:{text}" for text in batch[:-1]]


def test_indictrans2_count_mismatch():
    with pytest.raises(RuntimeError, match="different number"):
        MismatchedTranslator(batch_size=2).translate(["a", "b"])


def run_fresh(code: str) -> str:
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_import_does_not_load_model_modules():
    output = run_fresh(
        "import sys; import tamil_notify.translators; "
        "print('torch' in sys.modules, "
        "'transformers' in sys.modules)"
    )
    assert output == "False False"


def test_constructing_does_not_load_model_modules():
    output = run_fresh(
        "import sys; "
        "from tamil_notify.translators import IndicTrans2Translator; "
        "IndicTrans2Translator(); "
        "print('torch' in sys.modules, "
        "'transformers' in sys.modules)"
    )
    assert output == "False False"
