"""Provider-neutral AI adapter interface (ADR-005)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True)
class AIStreamChunk:
    delta: str
    done: bool = False
    input_units: int = 0
    output_units: int = 0
    estimated_cost: Decimal = Decimal("0")


@dataclass(frozen=True)
class AICompletionResult:
    provider: str
    model: str
    content: str
    input_units: int
    output_units: int
    estimated_cost: Decimal


class AIProvider(ABC):
    """Abstract provider-neutral chat & streaming adapter."""

    provider_name: str
    model_name: str

    @abstractmethod
    def stream_chat(
        self,
        messages: list[ChatMessage],
        *,
        preferred_language: str = "auto",
    ) -> AsyncIterator[AIStreamChunk]:
        """Yield incremental text deltas followed by a final done=True usage chunk."""

    @abstractmethod
    async def complete_chat(
        self,
        messages: list[ChatMessage],
        *,
        preferred_language: str = "auto",
    ) -> AICompletionResult:
        """Execute a full chat turn and return text + usage metadata."""
