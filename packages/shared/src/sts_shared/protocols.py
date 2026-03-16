from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class EmbeddingBackend(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one embedding vector per input text."""
