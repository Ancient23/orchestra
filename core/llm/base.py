"""Provider interface — single-shot decision primitive.

A Provider takes a serialized state + tool list and returns a list of actions.
It is *not* the agent loop — multi-turn reasoning lives in RuntimeCoordinator
(Claude Agent SDK).
"""

from __future__ import annotations

from typing import Any, AsyncIterator, Literal, Protocol, TypedDict


class Action(TypedDict):
    tool: str
    input: dict[str, Any]


class DecisionRequest(TypedDict):
    state_json: str
    system_prompt: str
    tools: list[dict]
    max_tokens: int
    deadline_ms: int
    cache_breakpoint: str | None


class Provider(Protocol):
    name: Literal["claude", "mlx"]

    async def decide(self, req: DecisionRequest) -> list[Action]:
        """Function shape — used by Track A (studio)."""
        ...

    async def decide_stream(self, req: DecisionRequest) -> AsyncIterator[Action]:
        """Streaming — used by Track B (sequencer). Optional; providers may
        raise NotImplementedError until needed (see architecture.md §5.1)."""
        ...
