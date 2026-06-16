"""AI Music Orchestrator — Stage 1.

Minimal but working AI control agent for hardware music gear.
Stage 1 target: Mac + Akai Force + Sequential Pro 3 + K-Board Pro 4.

This package was split out of the original single-file `orchestrator.py` (B20).
The split is purely structural — behaviour is identical. The package keeps a
flat public API: the symbols below are re-exported here so callers and tests can
`from orchestrator import ...` exactly as before, while the implementation lives
in focused submodules (`config`, `midi`, `clock`, `state`, `tools`, `agent`,
`devices/{force,pro3,kboard}`, and the `__main__` CLI).

Run modes:
    python -m orchestrator list-ports      # show available MIDI devices
    python -m orchestrator random          # random clip launches (no AI)
    python -m orchestrator ai              # Claude-driven decisions
"""

from .agent import Controllers, MusicAgent, execute_action, loop_ai, loop_random
from .clock import BarClock, LinkClock, make_clock
from .config import (
    CDJ_A_PLAYER,
    CDJ_B_PLAYER,
    CDJ_DECKS,
    CLOCK_KINDS,
    DECISION_INTERVAL_BARS,
    DECISION_TIMEOUT_S,
    DEFAULT_BPM,
    DEFAULT_CLOCK,
    DEFAULT_SKIN,
    DEFAULT_VOICE_ASSIGNMENTS,
    DJM_CHANNEL,
    DJM_CHANNELS,
    DJM_FILTER_CC,
    DJM_FILTER_CENTER,
    DJM_PORT_HINT,
    DJS_CHANNEL,
    DJS_PAD_BASE_NOTE,
    DJS_PAD_COUNT,
    DJS_PORT_HINT,
    ENERGIES,
    FORCE_CLIP_BASE_NOTE,
    FORCE_CONTROL_CH,
    FORCE_PORT_HINT,
    FORCE_STOP_BASE_NOTE,
    KBOARD_INPUT_WINDOW,
    KBOARD_MODE,
    KBOARD_MODES,
    KBOARD_PORT_HINT,
    MODEL,
    MPC_CLIP_BASE_NOTE,
    MPC_CONTROL_CH,
    MPC_PORT_HINT,
    MPC_STOP_BASE_NOTE,
    PERFORMANCE_TARGET,
    PERFORMANCE_TARGETS,
    PRO2_CC,
    PRO2_CHANNEL,
    PRO2_PORT_HINT,
    PRO3_CC,
    PRO3_CHANNEL,
    PRO3_PORT_HINT,
    PROPHET6_CC,
    PROPHET6_CHANNEL,
    PROPHET6_PORT_HINT,
    SECTIONS,
    SKINS,
    SQUID_BASE_CHANNEL,
    SQUID_MUTE_CC,
    SQUID_PATTERN_COUNT,
    SQUID_PORT_HINT,
    SQUID_TRACK_COUNT,
    VOICE_DEVICES,
    VOICE_ROLES,
    VOLCA_BEATS_NOTE_HIGH,
    VOLCA_BEATS_NOTE_LOW,
    VOLCA_BEATS_NOTES,
    VOLCA_CHANNELS,
    VOLCA_FM_NRPN,
    VOLCA_PARAM_CC,
    VOLCA_PORT_HINT,
    VOLCA_SAMPLE_VELOCITY_INSENSITIVE,
    VOLCAS,
    Config,
)
from .devices.dj import CdjController, DjmController, DjsController
from .devices.force import ForceController
from .devices.kboard import KBoardListener, describe_chord, note_name
from .devices.mpc import MpcController
from .devices.pro2 import Pro2Controller
from .devices.pro3 import Pro3Controller
from .devices.prodj import ProDjListener
from .devices.prophet6 import Prophet6Controller
from .devices.squid import SquidController
from .devices.volca import VolcaController
from .main import app, cmd_ai, cmd_list_ports, cmd_random
from .midi import (
    FakeMidiBackend,
    FakeMidiInputBackend,
    MidiBackend,
    MidiInputBackend,
    MidoBackend,
    MidoInputBackend,
    find_port,
)
from .state import INTENT_KINDS, SessionControl, SessionState
from .tools import SYSTEM_PROMPT, TOOLS

__all__ = [
    # config
    "MODEL",
    "DECISION_INTERVAL_BARS",
    "DECISION_TIMEOUT_S",
    "DEFAULT_BPM",
    "CLOCK_KINDS",
    "DEFAULT_CLOCK",
    "FORCE_PORT_HINT",
    "FORCE_CONTROL_CH",
    "FORCE_CLIP_BASE_NOTE",
    "FORCE_STOP_BASE_NOTE",
    "MPC_PORT_HINT",
    "MPC_CONTROL_CH",
    "MPC_CLIP_BASE_NOTE",
    "MPC_STOP_BASE_NOTE",
    "PRO3_PORT_HINT",
    "PRO3_CHANNEL",
    "PRO3_CC",
    "PRO2_PORT_HINT",
    "PRO2_CHANNEL",
    "PRO2_CC",
    "PROPHET6_PORT_HINT",
    "PROPHET6_CHANNEL",
    "PROPHET6_CC",
    "VOLCA_PORT_HINT",
    "VOLCAS",
    "VOLCA_CHANNELS",
    "VOLCA_PARAM_CC",
    "VOLCA_FM_NRPN",
    "VOLCA_BEATS_NOTES",
    "VOLCA_BEATS_NOTE_LOW",
    "VOLCA_BEATS_NOTE_HIGH",
    "VOLCA_SAMPLE_VELOCITY_INSENSITIVE",
    "SQUID_PORT_HINT",
    "SQUID_TRACK_COUNT",
    "SQUID_PATTERN_COUNT",
    "SQUID_BASE_CHANNEL",
    "SQUID_MUTE_CC",
    "CDJ_A_PLAYER",
    "CDJ_B_PLAYER",
    "CDJ_DECKS",
    "DJM_PORT_HINT",
    "DJM_CHANNEL",
    "DJM_CHANNELS",
    "DJM_FILTER_CC",
    "DJM_FILTER_CENTER",
    "DJS_PORT_HINT",
    "DJS_CHANNEL",
    "DJS_PAD_BASE_NOTE",
    "DJS_PAD_COUNT",
    "KBOARD_PORT_HINT",
    "KBOARD_INPUT_WINDOW",
    "KBOARD_MODE",
    "KBOARD_MODES",
    "PERFORMANCE_TARGET",
    "PERFORMANCE_TARGETS",
    "VOICE_ROLES",
    "VOICE_DEVICES",
    "DEFAULT_VOICE_ASSIGNMENTS",
    "SECTIONS",
    "ENERGIES",
    "SKINS",
    "DEFAULT_SKIN",
    "Config",
    # midi
    "find_port",
    "MidiBackend",
    "MidoBackend",
    "FakeMidiBackend",
    "MidiInputBackend",
    "MidoInputBackend",
    "FakeMidiInputBackend",
    # clock / state
    "BarClock",
    "LinkClock",
    "make_clock",
    "SessionState",
    "SessionControl",
    "INTENT_KINDS",
    # devices
    "CdjController",
    "DjmController",
    "DjsController",
    "ForceController",
    "MpcController",
    "Pro2Controller",
    "Pro3Controller",
    "Prophet6Controller",
    "ProDjListener",
    "SquidController",
    "VolcaController",
    "KBoardListener",
    "note_name",
    "describe_chord",
    # tools
    "TOOLS",
    "SYSTEM_PROMPT",
    # agent
    "MusicAgent",
    "Controllers",
    "execute_action",
    "loop_random",
    "loop_ai",
    # cli
    "app",
    "cmd_list_ports",
    "cmd_random",
    "cmd_ai",
]
