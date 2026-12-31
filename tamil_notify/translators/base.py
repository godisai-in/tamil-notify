"""Abstract translator interface."""

from abc import ABC, abstractmethod
from collections.abc import Sequence


class Translator(ABC):
    """Translate masked English text into a target language.

    Input is masked English text. Output has the same length and order.
    A translator knows nothing about placeholders, and its output is not
    trusted; callers must validate it before using it.
    """

    @abstractmethod
    def translate(
        self, texts: Sequence[str], target_lang: str = "ta"
    ) -> list[str]:
        """Return one translated string for each input string."""
        ...
