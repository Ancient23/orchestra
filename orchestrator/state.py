"""Session state — what the AI sees each cycle."""

import json
from dataclasses import asdict, dataclass, field

from .config import DEFAULT_VOICE_ASSIGNMENTS, PERFORMANCE_TARGET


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
    # The MIDI note the Pro 2 (second mono/paraphonic voice, B24) was last asked
    # to play, or None when it has been silenced. Mono voice → at most one note;
    # echoed in state so the next decision sees what the Pro 2 is currently doing.
    pro2_note: int | None = None
    # The MIDI notes the Prophet-6 (polyphonic chord/pad voice, B25) is currently
    # holding. Unlike the mono Pro 2, the Prophet-6 is the rig's only true poly
    # voice, so this is a LIST (a chord = many notes at once). Empty when it has
    # been silenced. Echoed in state so the next decision sees what chord/pad the
    # Prophet-6 is currently sustaining.
    prophet6_notes: list = field(default_factory=list)
    # The last Volca the AI triggered (texture palette, B30), as [volca_name,
    # note], or None when none has fired yet. The rack plays short one-shot
    # gestures, so unlike the sustained synth voices we keep only the most recent
    # trigger — echoed in state so the next decision sees what the rack last did.
    volca_last: list | None = None
    last_actions: list = field(default_factory=list)
    # Rolling summary of what the human just played on the K-Board (listening
    # mode). Empty when nothing was played since the last decision. The Listener
    # (KBoardListener) writes this each cycle; the agent reads it from the state.
    user_input: str = ""
    # Which synth the human's K-Board playing is routed to in performance mode
    # (B13). The AI re-routes this with set_performance_target; it is echoed in
    # state so the next decision sees the current routing.
    performance_target: str = PERFORMANCE_TARGET
    # Voice-assignment map (B26): compositional role (melody/bass/chord/pad) ->
    # which device is currently playing it (or None when nothing is). Sends no
    # MIDI; it is a planning aid the AI maintains with assign_voice so it composes
    # across the rig with a clear division of labour. Defaults to the rig's
    # natural roles (see DEFAULT_VOICE_ASSIGNMENTS); per-instance copy so two
    # SessionStates never share one dict.
    voice_assignments: dict = field(
        default_factory=lambda: dict(DEFAULT_VOICE_ASSIGNMENTS)
    )

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)
