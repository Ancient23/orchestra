"""
AI Music Orchestrator — Starter (Stage 1)
==========================================

Minimal but working AI control agent for hardware music gear.
Stage 1 target: Mac + Akai Force + Sequential Pro 3 + K-Board Pro 4.

Run modes:
    python orchestrator.py list-ports      # show available MIDI devices
    python orchestrator.py random          # random clip launches (no AI)
    python orchestrator.py ai              # Claude-driven decisions

Setup:
    pip install anthropic mido python-rtmidi typer
    export ANTHROPIC_API_KEY=sk-ant-...

On the Force, MIDI Learn must map clip slots to Note On messages on
channel 16 (0-indexed: 15), starting at note 36 = (track 0, scene 0),
incrementing by 1 across scenes, by 8 across tracks. Track stops
mapped to notes 100-107.
"""

import asyncio
import json
import os
import random
import time
from dataclasses import dataclass, field, asdict
from typing import Protocol

import mido
import typer
from anthropic import AsyncAnthropic

app = typer.Typer(no_args_is_help=True)


# ---------------------------------------------------------------------------
# Configuration
#
# All tunables live on a single `Config` dataclass resolved once at startup.
# `Config.from_env()` reads optional `ORCH_*` environment overrides so the same
# code runs in different rooms/tempos without edits. The module-level constants
# below are the defaults (and the fixed MIDI map the Force is MIDI-Learned to);
# they stay importable for tests and controllers.
# ---------------------------------------------------------------------------

# Current Claude model id (see the `claude-api` skill / Anthropic docs — do not
# guess). Opus 4.8 is the current Opus-tier model; the starter pinned 4.7.
MODEL = "claude-opus-4-8"
DECISION_INTERVAL_BARS = 8
DEFAULT_BPM = 124.0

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
    force_port_hint: str = FORCE_PORT_HINT
    pro3_port_hint: str = PRO3_PORT_HINT
    pro3_channel: int = PRO3_CHANNEL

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
            force_port_hint=env.get("ORCH_FORCE_PORT_HINT", defaults.force_port_hint),
            pro3_port_hint=env.get("ORCH_PRO3_PORT_HINT", defaults.pro3_port_hint),
            pro3_channel=int(env.get("ORCH_PRO3_CHANNEL", defaults.pro3_channel)),
        )


# ---------------------------------------------------------------------------
# Bar clock (manual; swap to aalink for Ableton Link sync at Stage 2)
# ---------------------------------------------------------------------------


class BarClock:
    """Simple monotonic bar clock. Beats per bar fixed at 4."""

    def __init__(self, bpm: float = DEFAULT_BPM, beats_per_bar: int = 4):
        self.bpm = bpm
        self.beats_per_bar = beats_per_bar
        self._start = time.monotonic()

    @property
    def beat(self) -> float:
        return (time.monotonic() - self._start) * (self.bpm / 60)

    @property
    def bar(self) -> float:
        return self.beat / self.beats_per_bar

    async def sync(self, quantum_bars: int = 1) -> None:
        """Sleep until the next quantum_bars boundary."""
        current = self.bar
        target = (int(current / quantum_bars) + 1) * quantum_bars
        seconds = (target - current) * self.beats_per_bar * (60 / self.bpm)
        await asyncio.sleep(seconds)


# ---------------------------------------------------------------------------
# MIDI helpers
# ---------------------------------------------------------------------------


def find_port(hint: str, output: bool = True) -> str:
    names = mido.get_output_names() if output else mido.get_input_names()
    for name in names:
        if hint.lower() in name.lower():
            return name
    direction = "output" if output else "input"
    raise RuntimeError(
        f"No MIDI {direction} port matching '{hint}'.\nAvailable: {names}"
    )


# ---------------------------------------------------------------------------
# MIDI backend seam
#
# All MIDI output goes through a MidiBackend so the agent/controllers can be
# tested with no hardware. `MidoBackend` wraps a real mido output port;
# `FakeMidiBackend` records sent messages in memory for assertions in tests.
# ---------------------------------------------------------------------------


class MidiBackend(Protocol):
    """Anything that can send a mido.Message and be closed."""

    def send(self, message: mido.Message) -> None: ...

    def close(self) -> None: ...


class MidoBackend:
    """Real backend: opens a mido output port and sends to hardware."""

    def __init__(self, port_name: str):
        self.port = mido.open_output(port_name)
        print(f"MIDI output connected via: {port_name}")

    @classmethod
    def from_hint(cls, hint: str) -> "MidoBackend":
        return cls(find_port(hint, output=True))

    def send(self, message: mido.Message) -> None:
        self.port.send(message)

    def close(self) -> None:
        self.port.close()


class FakeMidiBackend:
    """In-memory backend: records every sent message; opens no port."""

    def __init__(self):
        self.sent: list[mido.Message] = []
        self.closed = False

    def send(self, message: mido.Message) -> None:
        self.sent.append(message)

    def close(self) -> None:
        self.closed = True


class ForceController:
    def __init__(self, backend: MidiBackend):
        self.backend = backend

    def launch_clip(self, track: int, scene: int) -> None:
        if not (0 <= track < 8 and 0 <= scene < 8):
            raise ValueError(f"Clip ({track}, {scene}) out of range")
        note = FORCE_CLIP_BASE_NOTE + 8 * track + scene
        self.backend.send(
            mido.Message("note_on", channel=FORCE_CONTROL_CH, note=note, velocity=127)
        )
        print(f"  → Force clip ({track}, {scene})  [note {note}]")

    def stop_track(self, track: int) -> None:
        if not 0 <= track < 8:
            raise ValueError(f"Track {track} out of range")
        note = FORCE_STOP_BASE_NOTE + track
        self.backend.send(
            mido.Message("note_on", channel=FORCE_CONTROL_CH, note=note, velocity=127)
        )
        print(f"  → Force stop track {track}")

    def send_cc(self, control: int, value: int) -> None:
        self.backend.send(
            mido.Message(
                "control_change", channel=FORCE_CONTROL_CH, control=control, value=value
            )
        )
        print(f"  → Force CC{control} = {value}")

    def close(self) -> None:
        self.backend.close()


class Pro3Controller:
    """Sequential Pro 3 — Stage 1 mono lead/bass voice, driven by MIDI CC.

    Parameter changes go out as control-change messages on the Pro 3's receive
    channel. The friendly `param` names map to CC numbers via `PRO3_CC`; the
    `set_param` API is what the AI's `set_pro3_param` tool drives. CC numbers are
    documented defaults pending hardware confirmation (see hardware_checklist).
    """

    def __init__(self, backend: MidiBackend, channel: int = PRO3_CHANNEL):
        self.backend = backend
        self.channel = channel

    def set_param(self, param: str, value: int) -> None:
        if param not in PRO3_CC:
            raise ValueError(f"Unknown Pro 3 param '{param}'. Known: {sorted(PRO3_CC)}")
        if not 0 <= value <= 127:
            raise ValueError(f"Pro 3 CC value {value} out of range 0-127")
        control = PRO3_CC[param]
        self.backend.send(
            mido.Message(
                "control_change",
                channel=self.channel,
                control=control,
                value=value,
            )
        )
        print(f"  → Pro 3 {param} (CC{control}) = {value}")

    def close(self) -> None:
        self.backend.close()


# ---------------------------------------------------------------------------
# Session state — what the AI sees each cycle
# ---------------------------------------------------------------------------


@dataclass
class SessionState:
    bpm: float
    bar: int
    bars_since_change: int
    section: str = "intro"
    energy: str = "low"
    active_clips: list = field(default_factory=list)
    last_actions: list = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


# ---------------------------------------------------------------------------
# Claude tools — the AI's action vocabulary
# ---------------------------------------------------------------------------

TOOLS = [
    {
        "name": "launch_force_clip",
        "description": (
            "Fire a clip on the Akai Force at (track, scene). "
            "The Force has 8 tracks × 8 scenes. By convention: "
            "tracks 0-3 = rhythm/percussion, 4-5 = bass/melodic, 6-7 = chords/leads. "
            "Within each track, scenes 0-1 are sparse, 2-3 medium, 4-5 full, 6-7 climactic."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "track": {"type": "integer", "minimum": 0, "maximum": 7},
                "scene": {"type": "integer", "minimum": 0, "maximum": 7},
            },
            "required": ["track", "scene"],
        },
    },
    {
        "name": "stop_force_track",
        "description": "Stop a track on the Force. Use this to drop elements out of the mix — silence is a tool.",
        "input_schema": {
            "type": "object",
            "properties": {
                "track": {"type": "integer", "minimum": 0, "maximum": 7},
            },
            "required": ["track"],
        },
    },
    {
        "name": "set_pro3_param",
        "description": (
            "Set a synth parameter on the Sequential Pro 3 (the mono lead/bass voice) "
            "via MIDI CC. Value is 0-127. Use this to shape the live timbre — open or "
            "close the filter on a build, add resonance for tension, lengthen the release "
            "for a pad-like tail. Available params: "
            "cutoff (filter brightness), resonance, env_amount (filter envelope depth), "
            "attack, decay, release, lfo_rate, lfo_amount. "
            "Move parameters gradually for musical gestures rather than jumping to extremes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "param": {
                    "type": "string",
                    "enum": sorted(PRO3_CC),
                },
                "value": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["param", "value"],
        },
    },
    {
        "name": "set_section",
        "description": (
            "Mark the current musical section and energy. Helps maintain coherent arrangement. "
            "Sections progress naturally: intro → verse → build → drop → verse → build → drop → breakdown → outro."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "section": {
                    "type": "string",
                    "enum": ["intro", "verse", "build", "drop", "breakdown", "outro"],
                },
                "energy": {
                    "type": "string",
                    "enum": ["low", "medium", "high"],
                },
            },
            "required": ["section", "energy"],
        },
    },
]


SYSTEM_PROMPT = """You are an electronic music orchestrator controlling an Akai Force live arrangement matrix.

You're playing a continuous live set. Every 8 bars, you make decisions about what should change.

Your toolkit is the Force's 8x8 clip matrix plus track stops and section labels. The user has loaded clips into the matrix following this convention:
- Tracks 0-3: rhythm/percussion (kicks, hats, claps, perc loops)
- Tracks 4-5: bass and melodic content
- Tracks 6-7: chords, pads, leads

Within each track, scene rows progress in energy: 0-1 sparse, 2-3 medium, 4-5 full, 6-7 climactic.

You also control a Sequential Pro 3 — a mono analog lead/bass voice — via set_pro3_param. Use it to shape timbre over time: open the filter (cutoff) and add resonance on a build, close it down on a breakdown, lengthen release for tails. Treat these as gradual gestures, not abrupt jumps, and let them track the arrangement energy you set.

Make musical, restrained decisions. Don't fire 8 things at once. Build energy gradually. A good DJ set spends 4-8 bars in each state before changing. Use stops as much as launches — silence is a tool. Always announce your section and current energy level via set_section so the next decision has context.

Respond with 1-3 tool calls per decision cycle. Brief reasoning is welcome but the actions are what matters."""


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------


class MusicAgent:
    def __init__(self, config: Config | None = None, client=None):
        """Music decision agent.

        `client` is the async Anthropic client (anything exposing
        `messages.create(...)`). It is injectable so tests can pass a fake
        returning canned `tool_use` blocks — no API key, no network, no cost.
        When omitted, a real `AsyncAnthropic()` is constructed lazily on first
        `decide()` so importing/constructing the agent never needs credentials.
        """
        self.config = config or Config()
        self.client = client

    def _ensure_client(self):
        # Lazy real-client construction: only when no client was injected and we
        # actually need to make a call. Keeps construction credential-free.
        if self.client is None:
            self.client = AsyncAnthropic()
        return self.client

    async def decide(self, state: SessionState) -> list[dict]:
        # Prompt caching: tools + system are byte-identical every cycle, so put a
        # cache_control breakpoint on the (last) system block. Render order is
        # tools -> system -> messages, so this caches tools + system together;
        # only the per-cycle state in the user turn stays uncached. The volatile
        # state goes after the breakpoint, never in the cached prefix.
        try:
            message = await self._ensure_client().messages.create(
                model=self.config.model,
                max_tokens=1024,
                system=[
                    {
                        "type": "text",
                        "text": SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                tools=TOOLS,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            f"Current session state:\n```json\n{state.to_json()}\n```\n\n"
                            "Make your next decision. Respond with 1-3 tool calls."
                        ),
                    }
                ],
            )
        except Exception as e:
            # A failed decision must not kill the live set: skip this cycle.
            # Returning [] means the loop executes no actions and leaves
            # bars_since_change untouched (see loop_ai). The error path is
            # handled here so the loop sees a uniform empty action list.
            print(f"  ⚠ Agent decision failed, skipping cycle: {e}")
            return []

        actions = []
        for block in message.content:
            if block.type == "tool_use":
                actions.append({"tool": block.name, "input": block.input})
        return actions


# ---------------------------------------------------------------------------
# Action executor
# ---------------------------------------------------------------------------


def execute_action(
    action: dict,
    force: ForceController,
    state: SessionState,
    pro3: "Pro3Controller | None" = None,
) -> None:
    tool = action["tool"]
    inp = action["input"]

    if tool == "launch_force_clip":
        force.launch_clip(inp["track"], inp["scene"])
        state.active_clips = [c for c in state.active_clips if c[0] != inp["track"]]
        state.active_clips.append([inp["track"], inp["scene"]])

    elif tool == "stop_force_track":
        force.stop_track(inp["track"])
        state.active_clips = [c for c in state.active_clips if c[0] != inp["track"]]

    elif tool == "set_pro3_param":
        if pro3 is not None:
            pro3.set_param(inp["param"], inp["value"])
        else:
            print(f"  ⚠ set_pro3_param ignored — no Pro 3 connected ({inp})")

    elif tool == "set_section":
        state.section = inp["section"]
        state.energy = inp["energy"]
        print(f"  → section={inp['section']} energy={inp['energy']}")

    state.last_actions.append({"tool": tool, "input": inp})
    state.last_actions = state.last_actions[-5:]


# ---------------------------------------------------------------------------
# Loops
# ---------------------------------------------------------------------------


async def loop_random(force: ForceController, clock: BarClock) -> None:
    """Hello-world: random rhythm-track clip launches every 4 bars."""
    print(f"Random mode @ {clock.bpm} BPM. Ctrl-C to stop.")
    while True:
        await clock.sync(quantum_bars=4)
        force.launch_clip(track=random.randint(0, 3), scene=random.randint(0, 7))


async def loop_ai(
    force: ForceController,
    clock: BarClock,
    agent: MusicAgent,
    decision_interval_bars: int = DECISION_INTERVAL_BARS,
    pro3: "Pro3Controller | None" = None,
) -> None:
    """Claude-driven decisions every decision_interval_bars bars."""
    state = SessionState(bpm=clock.bpm, bar=0, bars_since_change=0)
    print(
        f"AI mode @ {clock.bpm} BPM, decisions every {decision_interval_bars} bars. Ctrl-C to stop."
    )

    while True:
        await clock.sync(quantum_bars=decision_interval_bars)
        state.bar = int(clock.bar)
        state.bars_since_change += decision_interval_bars

        print(
            f"\n--- bar {state.bar} | section={state.section} energy={state.energy} ---"
        )

        try:
            actions = await agent.decide(state)
        except Exception as e:
            print(f"  ⚠ Agent error: {e}")
            continue

        for action in actions:
            execute_action(action, force, state, pro3)

        if actions:
            state.bars_since_change = 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@app.command(name="list-ports")
def cmd_list_ports():
    """Print available MIDI ports."""
    print("MIDI Output ports:")
    for name in mido.get_output_names():
        print(f"  - {name}")
    print("\nMIDI Input ports:")
    for name in mido.get_input_names():
        print(f"  - {name}")


@app.command(name="random")
def cmd_random(bpm: float | None = None):
    """Run the random-picker hello-world loop."""
    config = Config.from_env()
    force = ForceController(MidoBackend.from_hint(config.force_port_hint))
    clock = BarClock(bpm=bpm if bpm is not None else config.bpm)
    try:
        asyncio.run(loop_random(force, clock))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        force.close()


@app.command(name="ai")
def cmd_ai(bpm: float | None = None):
    """Run the Claude-driven orchestrator."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Error: set ANTHROPIC_API_KEY in your environment.")
        raise typer.Exit(1)

    config = Config.from_env()
    force = ForceController(MidoBackend.from_hint(config.force_port_hint))
    clock = BarClock(bpm=bpm if bpm is not None else config.bpm)
    agent = MusicAgent(config)

    # The Pro 3 is optional: if its USB port isn't present, run Force-only and
    # let set_pro3_param degrade to a warning rather than failing to start.
    pro3 = None
    try:
        pro3 = Pro3Controller(
            MidoBackend.from_hint(config.pro3_port_hint), channel=config.pro3_channel
        )
    except RuntimeError as e:
        print(f"Note: Pro 3 not connected, parameter control disabled. ({e})")

    try:
        asyncio.run(loop_ai(force, clock, agent, config.decision_interval_bars, pro3))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        force.close()
        if pro3 is not None:
            pro3.close()


if __name__ == "__main__":
    app()
