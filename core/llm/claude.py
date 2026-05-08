"""Claude API provider — default for macro decisions every 8 bars."""

from __future__ import annotations

from typing import AsyncIterator

from anthropic import AsyncAnthropic

from .base import Action, DecisionRequest


class ClaudeProvider:
    name = "claude"

    def __init__(
        self,
        model: str = "claude-opus-4-7",
        client: AsyncAnthropic | None = None,
    ) -> None:
        self.model = model
        self.client = client or AsyncAnthropic()

    async def decide(self, req: DecisionRequest) -> list[Action]:
        message = await self.client.messages.create(
            model=self.model,
            max_tokens=req["max_tokens"],
            system=req["system_prompt"],
            tools=req["tools"],
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Current session state:\n```json\n{req['state_json']}\n```\n\n"
                        "Make your next decision. Respond with 1-3 tool calls."
                    ),
                }
            ],
            timeout=req["deadline_ms"] / 1000,
        )

        actions: list[Action] = []
        for block in message.content:
            if block.type == "tool_use":
                actions.append({"tool": block.name, "input": block.input})
        return actions

    async def decide_stream(self, req: DecisionRequest) -> AsyncIterator[Action]:
        raise NotImplementedError(
            "decide_stream is deferred until Track B kickoff. See architecture.md §5.1."
        )
        if False:  # makes this method an async generator at the parser level
            yield
