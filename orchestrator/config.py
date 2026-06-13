"""Configuration — defaults, the fixed Force MIDI map, and the `Config` dataclass.

All tunables live on a single `Config` dataclass resolved once at startup.
`Config.from_env()` reads optional `ORCH_*` environment overrides so the same
code runs in different rooms/tempos without edits. The module-level constants
below are the defaults (and the fixed MIDI map the Force is MIDI-Learned to);
they stay importable for tests and controllers.
"""

import os
from dataclasses import dataclass

# Current Claude model id (see the `claude-api` skill / Anthropic docs — do not
# guess). Opus 4.8 is the current Opus-tier model; the starter pinned 4.7.
MODEL = "claude-opus-4-8"
DECISION_INTERVAL_BARS = 8
DEFAULT_BPM = 124.0

# Bar-clock source (B22). "manual" is the self-contained monotonic BarClock and
# stays the default; "link" is the Ableton Link clock (LinkClock), which needs
# the optional `aalink` dependency (`uv pip install 'orchestra[link]'`).
CLOCK_KINDS = ("manual", "link")
DEFAULT_CLOCK = "manual"

FORCE_PORT_HINT = "Force"  # substring match on MIDI port name
FORCE_CONTROL_CH = 15  # 0-indexed: MIDI channel 16
FORCE_CLIP_BASE_NOTE = 36  # note 36 = (track 0, scene 0)
FORCE_STOP_BASE_NOTE = 100  # note 100 = stop track 0

# --- Sequential Pro 3 (Stage 1 voice) -------------------------------------
# The Pro 3 connects over its own USB-B port and receives parameter changes as
# MIDI CC (see wiring guide §Stage 1). Its receive channel is the Pro 3's global
# MIDI channel; the factory default is channel 1 (0-indexed 0).
#
# PRO3_CC maps friendly parameter names -> CC numbers. These are sensible
# documented defaults: cutoff/resonance use the MIDI-standard sound-controller
# CCs (74 "Brightness", 71 "Harmonic Content") that the Pro 3 honors, and the
# rest use a coherent guess at the Pro 3's assignable CC layout. EVERY number
# here must be confirmed against the real hardware (NRPN<->CC table in the Pro 3
# manual / Global settings) before a studio session — see hardware_checklist.
PRO3_PORT_HINT = "Pro 3"  # substring match on the Pro 3's USB MIDI port name
PRO3_CHANNEL = 0  # 0-indexed: MIDI channel 1 (Pro 3 factory default)

# --- K-Board Pro 4 (Stage 1 human input surface) --------------------------
# The K-Board is a class-compliant USB MIDI *input* device (see wiring guide
# §Stage 1). At Stage 1 the orchestrator runs it in "listening mode": it does
# not pass the notes through to a synth — it captures what the human plays as
# data ("held a Cm9 with sustained pressure") and feeds a rolling summary into
# the next AI decision. Performance/Conductor modes are gated behind B12.
KBOARD_PORT_HINT = "K-Board"  # substring match on the K-Board's USB MIDI port name
KBOARD_INPUT_WINDOW = 16  # how many recent input events the summary considers

# K-Board runtime mode (B12 decision = performance mode). "listening" keeps the
# B11 behaviour (summarize only); "performance" ALSO forwards the human's notes
# straight through to an AI-selected target synth's MIDI output (the summary
# still runs in parallel so the AI can play around them). Default "listening"
# so existing behaviour is unchanged unless explicitly opted in.
KBOARD_MODE = "listening"  # "listening" | "performance"
KBOARD_MODES = ("listening", "performance")

# The MIDI-controllable synths the AI may route the human's playing to in
# performance mode. Stage 1 has exactly one such target (the Pro 3); the AI
# curates which voice the human plays via the set_performance_target tool.
PERFORMANCE_TARGETS = ("pro3",)
PERFORMANCE_TARGET = "pro3"  # initial target before the AI re-routes

# --- Akai MPC Live 2 (Stage 2 — second pattern source / beat playback) -----
# The MPC Live 2 joins at Stage 2 as a standalone beat/finished-material player
# and a SECOND pattern source alongside the Force (wiring guide §Stage 2). It
# connects over its own USB-B port and is driven exactly like the Force: clip /
# sequence launches are MIDI note_on messages on a dedicated control channel,
# MIDI-Learned on the MPC so note `MPC_CLIP_BASE_NOTE + 8*track + scene`
# addresses any (track, scene) cell. The note-map convention mirrors the Force's
# so the AI reasons about both grids the same way. These defaults must be
# confirmed against the real MPC's MIDI map (see hardware_checklist).
MPC_PORT_HINT = "MPC"  # substring match on the MPC Live 2's USB MIDI port name
MPC_CONTROL_CH = 14  # 0-indexed: MIDI channel 15 (distinct from the Force's 16)
MPC_CLIP_BASE_NOTE = 36  # note 36 = (track 0, scene 0); same convention as Force
MPC_STOP_BASE_NOTE = 100  # note 100 = stop track 0; same convention as Force

PRO3_CC = {
    "cutoff": 74,  # MIDI-standard Brightness (Pro 3 Filter 1 cutoff)
    "resonance": 71,  # MIDI-standard Harmonic Content (Pro 3 Filter 1 resonance)
    "env_amount": 47,  # Filter envelope amount
    "attack": 73,  # MIDI-standard Attack Time (amp/filter env attack)
    "decay": 75,  # Decay time
    "release": 72,  # MIDI-standard Release Time
    "lfo_rate": 76,  # LFO 1 frequency / rate
    "lfo_amount": 77,  # LFO 1 amount to destination
}


@dataclass
class Config:
    """Resolved orchestrator configuration. One source of truth for tunables.

    Use `Config.from_env()` to apply `ORCH_*` environment overrides on top of
    the defaults; construct directly (e.g. in tests) to pin exact values.
    """

    model: str = MODEL
    decision_interval_bars: int = DECISION_INTERVAL_BARS
    bpm: float = DEFAULT_BPM
    clock: str = DEFAULT_CLOCK
    force_port_hint: str = FORCE_PORT_HINT
    mpc_port_hint: str = MPC_PORT_HINT
    pro3_port_hint: str = PRO3_PORT_HINT
    pro3_channel: int = PRO3_CHANNEL
    kboard_port_hint: str = KBOARD_PORT_HINT
    kboard_mode: str = KBOARD_MODE
    performance_target: str = PERFORMANCE_TARGET

    def __post_init__(self) -> None:
        if self.clock not in CLOCK_KINDS:
            raise ValueError(
                f"Unknown clock '{self.clock}'. Known: {list(CLOCK_KINDS)}"
            )
        if self.kboard_mode not in KBOARD_MODES:
            raise ValueError(
                f"Unknown kboard_mode '{self.kboard_mode}'. Known: {list(KBOARD_MODES)}"
            )
        if self.performance_target not in PERFORMANCE_TARGETS:
            raise ValueError(
                f"Unknown performance_target '{self.performance_target}'. "
                f"Known: {list(PERFORMANCE_TARGETS)}"
            )

    @classmethod
    def from_env(cls, env: dict | None = None) -> "Config":
        env = os.environ if env is None else env
        defaults = cls()
        return cls(
            model=env.get("ORCH_MODEL", defaults.model),
            decision_interval_bars=int(
                env.get("ORCH_DECISION_INTERVAL_BARS", defaults.decision_interval_bars)
            ),
            bpm=float(env.get("ORCH_BPM", defaults.bpm)),
            clock=env.get("ORCH_CLOCK", defaults.clock),
            force_port_hint=env.get("ORCH_FORCE_PORT_HINT", defaults.force_port_hint),
            mpc_port_hint=env.get("ORCH_MPC_PORT_HINT", defaults.mpc_port_hint),
            pro3_port_hint=env.get("ORCH_PRO3_PORT_HINT", defaults.pro3_port_hint),
            pro3_channel=int(env.get("ORCH_PRO3_CHANNEL", defaults.pro3_channel)),
            kboard_port_hint=env.get(
                "ORCH_KBOARD_PORT_HINT", defaults.kboard_port_hint
            ),
            kboard_mode=env.get("ORCH_KBOARD_MODE", defaults.kboard_mode),
            performance_target=env.get(
                "ORCH_PERFORMANCE_TARGET", defaults.performance_target
            ),
        )
