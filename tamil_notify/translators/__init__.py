"""Translator interfaces and backends."""

from .base import Translator
from .fake import FakeTranslator
from .indictrans2 import IndicTrans2Translator

__all__ = ["Translator", "FakeTranslator", "IndicTrans2Translator"]
