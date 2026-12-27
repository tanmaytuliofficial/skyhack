"""Abstract base interface for swappable AI providers (local-first, cloud optional)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from shared.schemas import IntentSchema


class BaseAIProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def parse_intent(self, text: str) -> IntentSchema:
        """Convert user utterance into a structured IntentSchema."""

    @abstractmethod
    async def respond(self, text: str, context: str = "") -> str:
        """Generate a concise natural-language reply."""
