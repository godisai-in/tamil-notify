"""Lazy IndicTrans2 translator backend."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from typing import Any

from .base import Translator

_LANGUAGE_MAP = {"ta": "tam_Taml"}
_LOAD_ERROR = (
    "Install the model dependencies with:\n"
    'pip install "tamil-notify[model]"'
)


class IndicTrans2Translator(Translator):
    """Translate masked English text with IndicTrans2."""

    def __init__(
        self,
        model_name: str = "ai4bharat/indictrans2-en-indic-dist-200M",
        batch_size: int = 8,
        device: str | None = None,
        revision: str | None = None,
    ) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size must be greater than zero")
        self.model_name = model_name
        self.batch_size = batch_size
        self.device = device
        self.revision = revision
        self._tokenizer: Any = None
        self._model: Any = None
        self._processor: Any = None
        self._torch: Any = None
        self._loaded = False

    def _load(self) -> None:
        """Import dependencies and load the model on first use."""
        print(
            "Loading IndicTrans2 (the first run downloads about 1.1 GB)",
            file=sys.stderr,
        )
        try:
            import torch
            from transformers import (
                AutoModelForSeq2SeqLM,
                AutoTokenizer,
            )
            try:
                from IndicTransToolkit import IndicProcessor
            except ImportError:
                from IndicTransToolkit.IndicTransToolkit import IndicProcessor
        except ImportError as exc:
            raise ImportError(_LOAD_ERROR) from exc

        device = self.device or (
            "cuda" if torch.cuda.is_available() else "cpu"
        )
        dtype = (
            torch.float16
            if device.startswith("cuda")
            else torch.float32
        )
        self._tokenizer = AutoTokenizer.from_pretrained(
            self.model_name,
            trust_remote_code=True,
            revision=self.revision,
        )
        self._model = AutoModelForSeq2SeqLM.from_pretrained(
            self.model_name,
            trust_remote_code=True,
            torch_dtype=dtype,
            revision=self.revision,
        ).to(device)
        self._model.eval()
        self._processor = IndicProcessor(inference=True)
        self._torch = torch
        self.device = device
        self._loaded = True

    def _translate_batch(self, batch: list[str]) -> list[str]:
        """Translate one batch with the loaded IndicTrans2 model."""
        if not self._loaded:
            self._load()
        processed = self._processor.preprocess_batch(
            batch,
            src_lang="eng_Latn",
            tgt_lang=_LANGUAGE_MAP["ta"],
        )
        inputs = self._tokenizer(
            processed,
            truncation=True,
            padding="longest",
            return_tensors="pt",
            return_attention_mask=True,
        )
        inputs = {
            key: value.to(self.device) for key, value in inputs.items()
        }
        with self._torch.no_grad():
            generated = self._model.generate(
                **inputs,
                # Transformers 4.x crashes with use_cache=True because an
                # internal cache value is None and has no .shape attribute.
                use_cache=False,
                min_length=0,
                max_length=256,
                num_beams=5,
                num_return_sequences=1,
            )
        decoded = self._tokenizer.batch_decode(
            generated,
            skip_special_tokens=True,
            clean_up_tokenization_spaces=True,
        )
        return self._processor.postprocess_batch(
            decoded, lang=_LANGUAGE_MAP["ta"]
        )

    def translate(
        self, texts: Sequence[str], target_lang: str = "ta"
    ) -> list[str]:
        """Translate texts in batches and preserve input order."""
        if target_lang not in _LANGUAGE_MAP:
            supported = ", ".join(_LANGUAGE_MAP)
            raise ValueError(
                f"Unsupported target_lang {target_lang!r}. "
                f"Supported codes: {supported}"
            )
        if not texts:
            return []

        results = []
        for start in range(0, len(texts), self.batch_size):
            batch = list(texts[start : start + self.batch_size])
            batch_results = self._translate_batch(batch)
            if len(batch_results) != len(batch):
                raise RuntimeError(
                    "IndicTrans2 returned a different number of "
                    "translations than inputs"
                )
            results.extend(batch_results)
        if len(results) != len(texts):
            raise RuntimeError(
                "IndicTrans2 returned a different number of "
                "translations than inputs"
            )
        return results
