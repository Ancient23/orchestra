"""SessionState — the single source of truth shared across Listener / Decider / Executor."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol


@dataclass
class SessionState:
    bpm: float
    bar: int
    bars_since_change: int
    section: str = "intro"
    energy: str = "low"
    active_clips: list[tuple[int, int]] = field(default_factory=list)
    last_actions: list[dict] = field(default_factory=list)
    started_at: float = field(default_factory=time.monotonic)
    extensions: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, default=str)

    def record_action(self, tool: str, inp: dict, max_history: int = 5) -> None:
        self.last_actions.append({"tool": tool, "input": inp})
        self.last_actions = self.last_actions[-max_history:]


class StateExtension(Protocol):
    """A track's contribution to SessionState. Each track registers one extension
    that owns its key in state.extensions."""

    key: str

    def initial(self) -> dict[str, Any]: ...

    def snapshot(self, state: SessionState) -> dict[str, Any]: ...
