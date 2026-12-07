"""Provider-neutral AI adapter interfaces and implementations (ADR-005)."""

from jarvis.ai.providers.base import AICompletionResult, AIProvider, AIStreamChunk, ChatMessage
from jarvis.ai.providers.mock import MockAIProvider
from jarvis.ai.providers.openai_compatible import OpenAICompatibleAIProvider, build_ai_provider

__all__ = [
    "AICompletionResult",
    "AIProvider",
    "AIStreamChunk",
    "ChatMessage",
    "MockAIProvider",
    "OpenAICompatibleAIProvider",
    "build_ai_provider",
]
