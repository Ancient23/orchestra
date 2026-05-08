"""Tool registry — produces both Anthropic tool dicts (function shape) and an
SDK MCP server (agent shape) from one Tool definition."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .state import SessionState

ToolHandler = Callable[[dict, SessionState], Awaitable[None]]


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    handler: ToolHandler
    provider: str = "claude"


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool {tool.name!r} already registered")
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def get(self, name: str) -> Tool:
        return self._tools[name]

    def as_anthropic_tools(self) -> list[dict]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.input_schema,
            }
            for tool in self._tools.values()
        ]

    def as_mcp_server(self) -> Any:
        raise NotImplementedError(
            "as_mcp_server() lands in migration step 8 with RuntimeCoordinator. "
            "See architecture.md §2.7."
        )

    async def dispatch(self, action: dict, state: SessionState) -> None:
        tool = self._tools[action["tool"]]
        await tool.handler(action["input"], state)
        state.record_action(action["tool"], action["input"])
