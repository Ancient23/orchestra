"""MusicAgent (function shape) and RuntimeCoordinator (agent shape).

Two classes coexist behind one ToolRegistry — Track A defaults to MusicAgent,
Track B uses RuntimeCoordinator. See architecture.md §2.6.
"""

from __future__ import annotations

from typing import AsyncIterator

from .llm.base import Action, DecisionRequest, Provider
from .state import SessionState
from .tools import ToolRegistry


class MusicAgent:
    """Function shape — one Provider.decide() per cycle. Track A default."""

    def __init__(
        self,
        provider: Provider,
        tools: ToolRegistry,
        system_prompt: str,
        *,
        max_tokens: int = 1024,
        deadline_ms: int = 10_000,
    ) -> None:
        self.provider = provider
        self.tools = tools
        self.system_prompt = system_prompt
        self.max_tokens = max_tokens
        self.deadline_ms = deadline_ms

    async def decide(self, state: SessionState) -> list[Action]:
        req: DecisionRequest = {
            "state_json": state.to_json(),
            "system_prompt": self.system_prompt,
            "tools": self.tools.as_anthropic_tools(),
            "max_tokens": self.max_tokens,
            "deadline_ms": self.deadline_ms,
            "cache_breakpoint": None,
        }
        return await self.provider.decide(req)


class RuntimeCoordinator:
    """Agent shape — wraps Claude Agent SDK's ClaudeSDKClient.

    Implementation lands in migration step 8. See architecture.md §6 step 8.
    """

    def __init__(self, *args, **kwargs) -> None:
        raise NotImplementedError(
            "RuntimeCoordinator lands in migration step 8. See architecture.md §6."
        )

    async def decide(self, state: SessionState) -> AsyncIterator[Action]:
        raise NotImplementedError
        if False:  # makes this method an async generator at the parser level
            yield

    async def shutdown(self) -> None:
        raise NotImplementedError
