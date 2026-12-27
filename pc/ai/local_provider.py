"""Offline, zero-cost local AI provider using rule-based intent parsing."""

from __future__ import annotations

from pc.ai.base_provider import BaseAIProvider
from pc.ai.intent_parser import parse_intent_local
from shared.schemas import IntentSchema


class LocalAIProvider(BaseAIProvider):
    name = "local_rule_engine"

    async def parse_intent(self, text: str) -> IntentSchema:
        return parse_intent_local(text)

    async def respond(self, text: str, context: str = "") -> str:
        return (
            f"Processed locally (offline mode): '{text}'. "
            "No external API key is configured; local system, file, browser, and memory tools remain active."
        )
