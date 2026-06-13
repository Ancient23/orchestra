"""Session state — what the AI sees each cycle."""

import json
from dataclasses import asdict, dataclass, field

from .config import PERFORMANCE_TARGET


@dataclass
class SessionState:
    bpm: float
    bar: int
    bars_since_change: int
    section: str = "intro"
    energy: str = "low"
    active_clips: list = field(default_factory=list)
    # Clips currently launched on the MPC Live 2 (second pattern source, B23),
    # tracked separately from the Force's `active_clips` so the AI sees both
    # grids' state. Same [track, scene] shape as `active_clips`.
    mpc_active_clips: list = field(default_factory=list)
    last_actions: list = field(default_factory=list)
    # Rolling summary of what the human just played on the K-Board (listening
    # mode). Empty when nothing was played since the last decision. The Listener
    # (KBoardListener) writes this each cycle; the agent reads it from the state.
    user_input: str = ""
    # Which synth the human's K-Board playing is routed to in performance mode
    # (B13). The AI re-routes this with set_performance_target; it is echoed in
    # state so the next decision sees the current routing.
    performance_target: str = PERFORMANCE_TARGET

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)
