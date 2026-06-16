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

# Live failure-mode handling (B60). A decision must never block the set past its
# cycle: DECISION_TIMEOUT_S is a hard watchdog on the Claude call (passed to the
# SDK as a per-request timeout AND enforced with asyncio.wait_for, since the SDK
# auto-retries some errors and could otherwise exceed this). At 124 BPM an 8-bar
# cycle is ~15.5s, so the default 8s leaves comfortable headroom for the executor
# to still run within the window. On timeout/error the agent falls back (replays
# the cached prior decision, or a safe no-op) rather than only skipping.
DECISION_TIMEOUT_S = 8.0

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

# --- Sequential Pro 2 (Stage 2 — second mono/paraphonic voice) -------------
# The Pro 2 joins at Stage 2 as a SECOND melodic mono/paraphonic voice alongside
# the Pro 3 (wiring guide §Stage 2). It is driven entirely over MIDI via the
# mioXM (DIN Out 2 → Pro 2 MIDI In): it receives both pitched notes (note_on /
# note_off — the AI plays lines/stabs/bass on it) and parameter changes (CC —
# the AI shapes its timbre). Its receive channel is the Pro 2's global MIDI
# channel; the default here is channel 2 (0-indexed 1), DISTINCT from the Pro 3's
# channel 1 so both Sequential synths can be addressed independently over the
# mioXM. The wiring guide says: "set MIDI receive channel to match what mioXM
# Out 2 sends" — confirm against the rig (see hardware_checklist).
#
# PRO2_CC mirrors PRO3_CC's friendly-name → CC layout (the Pro 2 is a Sequential
# analog synth that honors the same MIDI-standard sound-controller CCs — 74
# "Brightness", 71 "Harmonic Content" — with a coherent guess for the rest).
# EVERY number here must be confirmed against the real Pro 2 (MIDI/NRPN table in
# its manual / Global settings) before a studio session — see hardware_checklist.
PRO2_PORT_HINT = "Pro 2"  # substring match on the Pro 2's MIDI port name
PRO2_CHANNEL = 1  # 0-indexed: MIDI channel 2 (distinct from the Pro 3's ch 1)

# --- Sequential Prophet-6 (Stage 2 — the ONLY true polyphonic voice) -------
# The Prophet-6 joins at Stage 2 as the rig's only genuinely POLYPHONIC voice —
# the chord/pad instrument (wiring guide §Stage 2: "Polyphonic chord/pad voice
# (only true poly)"). Like the Pro 2 it is driven entirely over MIDI (mioXM DIN
# Out 3 → Prophet-6 MIDI In — it has no CV) and exposes BOTH a note-output path
# AND a CC path: but unlike the mono Pro 2/Pro 3 it can sound MANY notes at once,
# so its note path plays CHORDS (one note_on per voice on a single channel) as
# well as single notes. Its receive channel is the Prophet-6's global MIDI
# channel; the default here is channel 3 (0-indexed 2), DISTINCT from the Pro 3's
# ch 1 and the Pro 2's ch 2 so all three Sequential synths are addressed
# independently over the mioXM (each gets its own DIN port too). The wiring guide
# §Stage 2 step 3 says "Prophet-6: poly mode, receive channel match" — set the
# Prophet-6's receive channel == what mioXM DIN Out 3 transmits, and put it in
# POLY mode so chords sound (see hardware_checklist).
#
# PROPHET6_CC mirrors PRO3_CC / PRO2_CC's friendly-name → CC layout (the
# Prophet-6 is a Sequential analog synth that honors the same MIDI-standard
# sound-controller CCs — 74 "Brightness", 71 "Harmonic Content" — with a coherent
# guess for the rest). EVERY number here must be confirmed against the real
# Prophet-6 (MIDI/NRPN table in its manual / Global settings) before a studio
# session — see hardware_checklist.
PROPHET6_PORT_HINT = "Prophet"  # substring match on the Prophet-6's MIDI port name
PROPHET6_CHANNEL = 2  # 0-indexed: MIDI channel 3 (distinct from Pro 3 ch1 / Pro 2 ch2)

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

# Pro 2 parameter → CC map. Same friendly names / standard sound-controller CCs
# as PRO3_CC (both are Sequential analog synths); kept as its own dict so the
# two synths can diverge once confirmed against each hardware's MIDI table.
PRO2_CC = {
    "cutoff": 74,  # MIDI-standard Brightness (Pro 2 low-pass filter cutoff)
    "resonance": 71,  # MIDI-standard Harmonic Content (filter resonance)
    "env_amount": 47,  # Filter envelope amount
    "attack": 73,  # MIDI-standard Attack Time (amp/filter env attack)
    "decay": 75,  # Decay time
    "release": 72,  # MIDI-standard Release Time
    "lfo_rate": 76,  # LFO 1 frequency / rate
    "lfo_amount": 77,  # LFO 1 amount to destination
}

# Prophet-6 parameter → CC map. Same friendly names / standard sound-controller
# CCs as PRO3_CC / PRO2_CC (all three are Sequential analog synths); kept as its
# own dict so the synths can diverge once confirmed against each hardware's MIDI
# table.
PROPHET6_CC = {
    "cutoff": 74,  # MIDI-standard Brightness (Prophet-6 low-pass filter cutoff)
    "resonance": 71,  # MIDI-standard Harmonic Content (filter resonance)
    "env_amount": 47,  # Filter envelope amount
    "attack": 73,  # MIDI-standard Attack Time (amp/filter env attack)
    "decay": 75,  # Decay time
    "release": 72,  # MIDI-standard Release Time
    "lfo_rate": 76,  # LFO frequency / rate
    "lfo_amount": 77,  # LFO amount to destination
}

# --- Korg Volca rack (Stage 3 — texture palette) --------------------------
# The Volca rack joins at Stage 3 as the AI's TEXTURE PALETTE: nine Volcas that
# add short, characterful gestures (acid stabs, FM bells, analog kicks) — the
# *seasoning*, not the main material (wiring guide §Stage 3). Each Volca has its
# own 3.5mm-TRS MIDI In, fanned out from the mioXM, and sits on its OWN MIDI
# channel; tempo is handled out of band by the analog sync chain (Mac MIDI clock
# → Korg SQ-1 → Volca Beats Sync In → daisy-chained through the rack), so the
# orchestrator only ever sends NOTES to the Volcas, never clock.
#
# Per the software-stack guidance, the whole rack is addressed through ONE
# parameterized `play_volca` tool (a `volca` enum picks the device) rather than
# nine separate tools — VOLCAS is that enum, VOLCA_CHANNELS the name → channel
# map. The nine devices and their grouping come from the wiring guide's Volca-Mix
# routing (Mix 1: Bass/Drum/Modular, Mix 2: Sample/NuBass/FM, Mix 3:
# Beats/Kick/Keys); the channel assignments below (0-indexed channels 0–8 = MIDI
# channels 1–9, in that listed order) are documented defaults — the wiring guide
# says "each gets its own MIDI channel" and "write down which Volca is on which
# MIDI channel", so the real per-Volca channel map MUST be confirmed against the
# rig before a studio session (see hardware_checklist). set_volca_param and the
# per-device note/CC/NRPN quirks (Volca FM NRPN, Volca Beats drums 36–47, Volca
# Sample velocity caveats) land in B31, just below.
VOLCA_PORT_HINT = "Volca"  # substring match (over the mioXM the port likely differs)

VOLCAS = (
    "bass",
    "drum",
    "modular",
    "sample",
    "nubass",
    "fm",
    "beats",
    "kick",
    "keys",
)

# Volca name → 0-indexed MIDI channel (0 = MIDI ch 1). Channels 0–8 assigned in
# the VOLCAS order above; each Volca is on a DISTINCT channel so the AI addresses
# any one independently. Documented default — confirm against the rig.
VOLCA_CHANNELS = {name: i for i, name in enumerate(VOLCAS)}

# --- B31: set_volca_param + the documented per-device Volca quirks ----------
# The wiring guide §Stage 3 "Volca-specific quirks worth knowing" calls out three
# device-specific behaviours the orchestrator must honour:
#   (1) Volca FM listens to NRPN for parameter automation (NOT plain CC).
#   (2) Volca Beats expects MIDI notes 36–47 for its individual drum parts.
#   (3) Volca Sample doesn't respond to MIDI velocity for some parameters.
# B31 encodes all three. As with the synth CC maps, the EXACT CC/NRPN numbers are
# documented defaults pulled from the Volca MIDI implementation charts and MUST be
# confirmed against the real hardware before a studio session (see hardware_checklist).

# Most Volcas accept plain MIDI CC for parameter automation. VOLCA_PARAM_CC maps
# each such Volca → {friendly param name → CC number}. These mirror the published
# Volca MIDI implementation charts (cutoff/"lpf cutoff" = CC 44 across the Volca
# series, etc.) and are a coherent subset — enough for the AI to shape texture
# gestures — not the full chart. Volca FM is DELIBERATELY ABSENT here: it uses
# NRPN (see VOLCA_FM_NRPN). The keys here pin which Volcas take the CC path.
VOLCA_PARAM_CC = {
    "bass": {"cutoff": 44, "peak": 45, "lfo_rate": 47, "attack": 24, "decay": 26},
    "keys": {"cutoff": 44, "peak": 45, "lfo_rate": 47, "attack": 24, "decay": 26},
    "drum": {"select": 14, "level": 17, "pitch_1": 26, "pitch_2": 27},
    "beats": {"cutoff": 44, "decay": 53, "clap_speed": 47},
    "kick": {"pitch": 26, "attack": 24, "decay": 27, "drive": 47},
    "modular": {"cutoff": 44, "peak": 45, "lfo_rate": 47},
    "nubass": {"cutoff": 43, "peak": 45, "lfo_rate": 47, "drive": 46},
    # Volca Sample: present, but several of its params ignore MIDI velocity — see
    # VOLCA_SAMPLE_VELOCITY_INSENSITIVE and the controller's velocity handling.
    "sample": {"speed": 40, "pitch": 49, "attack": 14, "decay": 42},
}

# Volca FM parameter automation is NRPN, not CC (wiring guide §Stage 3 quirk 3).
# An NRPN write is the 4-message CC sequence the controller emits in order:
#   CC 99 = NRPN parameter MSB, CC 98 = NRPN parameter LSB,
#   CC 6  = data entry MSB,      CC 38 = data entry LSB.
# VOLCA_FM_NRPN maps each friendly param → (msb, lsb). The Volca FM chart uses
# NRPN MSB 0 for these, with the LSB selecting the parameter (documented defaults).
VOLCA_FM_NRPN = {
    "transpose": (0, 39),
    "velocity": (0, 41),
    "mod_attack": (0, 43),
    "mod_decay": (0, 44),
    "carrier_attack": (0, 45),
    "carrier_decay": (0, 46),
    "lfo_rate": (0, 48),
    "lfo_pitch_depth": (0, 49),
    "algorithm": (0, 50),
}
# The CC numbers used by an NRPN write, in emission order. Standard MIDI NRPN.
VOLCA_NRPN_PARAM_MSB_CC = 99
VOLCA_NRPN_PARAM_LSB_CC = 98
VOLCA_NRPN_DATA_MSB_CC = 6
VOLCA_NRPN_DATA_LSB_CC = 38

# Volca Beats triggers its individual drum parts on MIDI notes 36–47 (wiring guide
# §Stage 3 quirk 2). VOLCA_BEATS_NOTES names the twelve drum voices in note order
# so play_volca calls on the Beats land on a real drum and the AI can pick one by
# name. (Other Volcas accept the full 0–127 note range via play_volca; Beats is
# the one device with a fixed per-drum note map.) Documented default — confirm
# the exact note→drum mapping against the rig.
VOLCA_BEATS_NOTE_LOW = 36
VOLCA_BEATS_NOTE_HIGH = 47
VOLCA_BEATS_NOTES = {
    "kick": 36,
    "snare": 38,
    "lo_tom": 43,
    "hi_tom": 45,
    "closed_hat": 42,
    "open_hat": 46,
    "clap": 39,
    "claves": 37,
    "agogo": 40,
    "crash": 44,
}

# Volca Sample ignores MIDI velocity for some parameters (wiring guide §Stage 3
# quirk 1). When set_volca_param targets one of these params on the sample Volca,
# the controller documents that velocity has no effect (the param tool sends a
# value, not a velocity, so this mainly governs the play_volca note path: a note
# fired at these "parts" should not be expected to scale with velocity).
VOLCA_SAMPLE_VELOCITY_INSENSITIVE = ("speed", "pitch")


# --- Pioneer Toraiz Squid (Stage 4 — delegated sequencer) ------------------
# The Squid joins at Stage 4 as a DELEGATED SEQUENCER: it plays its OWN pre-loaded
# patterns with hardware-tight timing and the AI ARRANGES them over MIDI rather
# than writing notes into it (wiring guide §Stage 4). The B40 research gate
# established there is NO public Squid SysEx pattern-dump format (zero matches in
# the 177-page Operating Instructions + v1.10 firmware addendum), so Stage 4 was
# reshaped to the documented MIDI control surface only — NO SysEx serializer.
#
# Two capability groups, both over documented MIDI:
#   (1) TRANSPORT — System Real-Time Start / Stop / Continue (channel-less), plus
#       optional outgoing MIDI clock to sync the Squid to the orchestrator's tempo.
#   (2) ARRANGEMENT MACROS — per-track mute/unmute and pattern-select. The Squid
#       documents these as front-panel operations; whether they accept INCOMING
#       MIDI must be verified on the real unit (see hardware_checklist). We pick
#       the most plausible documented learnable mapping, mirroring how the Force /
#       MPC are MIDI-Learned to messages:
#         * pattern-select → MIDI Program Change (program = pattern index) on the
#           track's channel — Program Change is the standard "select preset/pattern"
#           message and the SQUID has 16 patterns per track.
#         * mute/unmute   → MIDI Control Change on a dedicated CC per the track's
#           channel (value 127 = mute, 0 = unmute) — a CC is the standard learnable
#           on/off control, mirroring the Pro 2/Pro 3 CC convention.
# The Squid is a 16-track sequencer with 16 patterns per track. The base channel,
# the per-track channel layout, and the mute CC are documented defaults that MUST
# be confirmed against the real unit's MIDI behaviour (see hardware_checklist).
SQUID_PORT_HINT = "Squid"  # substring match on the Squid's USB MIDI port name
SQUID_TRACK_COUNT = 16  # the Squid sequences 16 tracks
SQUID_PATTERN_COUNT = 16  # 16 patterns per track
# Track 0 sits on this 0-indexed MIDI channel; track T addresses channel
# SQUID_BASE_CHANNEL + T (so the AI mutes/selects per track independently). The
# default base 0 maps tracks 0–15 onto MIDI channels 1–16. Confirm against the rig.
SQUID_BASE_CHANNEL = 0
# CC number a track's mute/unmute is MIDI-Learned to (value 127 = mute, 0 = unmute).
# CC 9 is undefined/general-purpose in the MIDI spec — a safe learn target that
# doesn't collide with the synths' sound-controller CCs. Documented default.
SQUID_MUTE_CC = 9


# --- Pioneer Pro DJ Link (Stage 5 — B50) -----------------------------------
# Stage 5 gives the orchestrator "ears" on the DJ side: a background listener
# thread joins the Pioneer Pro DJ Link Gigabit network (wiring guide §Stage 5)
# and reports what the two CDJ-3000X decks are broadcasting — loaded track id
# and live BPM — into SessionState so the AI can match/contrast the rig to the
# decks the human is mixing. It is a pure LISTENER: it never sends to the
# Pioneer gear (track loading / DJM control land in B51).
#
# The protocol is reverse-engineered and the library is the optional
# `python-prodj-link` dependency (`prodj` import), imported LAZILY so the core
# CLI/loop + the whole test suite never need it installed (mirrors the optional
# `aalink` clock and the `web` extra). It is not on PyPI, so it is installed
# manually for the live DJ side only. Tests drive a FAKE link source — no real
# network, no Pioneer peers (per the hard rules).
#
# Pro DJ Link addresses each device by a 1-based PLAYER NUMBER. The two CDJs are
# mapped to the orchestrator's "A" and "B" decks by these player numbers; the
# wiring guide §Stage 5 step 1 says each Pioneer device shows a unique Player
# number, with CDJ A / CDJ B on the two CDJ link ports. Defaults 1 and 2;
# override per rig with ORCH_CDJ_A_PLAYER / ORCH_CDJ_B_PLAYER if the decks
# enumerate differently.
CDJ_A_PLAYER = 1  # Pro DJ Link player number mapped to deck "A"
CDJ_B_PLAYER = 2  # Pro DJ Link player number mapped to deck "B"


# --- DJ control surface (Stage 5 — B51) ------------------------------------
# B50 gave the orchestrator EARS on the DJ side (the Pro DJ Link listener). B51
# gives it HANDS: three tools that actually drive the DJ gear during a set, each
# matching the documented control surface in the wiring guide §Stage 5 device
# table:
#   * set_djm_filter    — DJM-A9 "Live mix master, FX, filter performance" → MIDI CC
#   * fire_djs_sample   — DJS-1000 "Performance samples" → MIDI note triggers
#   * load_track_on_cdj — CDJ-3000X "Track loading via Rekordbox-on-Mac ... via HID"
#
# DJM-A9: the live mix master. Its per-channel COLOR/FILTER knob is the canonical
# "filter performance" control (LPF below centre, HPF above) and is exposed over
# MIDI CC; the AI sweeps it per channel for filter throws. The DJM has four input
# channels (Ch 1 = CDJ A, Ch 2 = CDJ B, Ch 3 = DJS-1000, Ch 4 = the studio side —
# wiring guide §Stage 5 final channel allocation). DJM_FILTER_CC maps each channel
# (1-4) → the CC its colour/filter knob is MIDI-Learned to; the DJM transmits/
# receives MIDI on a single global channel (DJM_CHANNEL). Value 0-127, 64 ≈ the
# centre detent (filter off). These CC numbers + the global channel are documented
# DEFAULTS pending hardware confirmation (see hardware_checklist).
DJM_PORT_HINT = "DJM"  # substring match on the DJM-A9's USB MIDI port name
DJM_CHANNEL = 5  # 0-indexed: MIDI ch 6 (distinct from the synths/MPC/Force channels)
DJM_CHANNELS = (1, 2, 3, 4)  # the DJM-A9's four input channels (1-based, as labelled)
# Channel (1-4) → CC the colour/filter knob is MIDI-Learned to. Consecutive CCs
# starting at a high, unused number so they don't collide with the synths' standard
# sound-controller CCs (74/71/...). Documented default.
DJM_FILTER_CC = {1: 16, 2: 17, 3: 18, 4: 19}
DJM_FILTER_CENTER = 64  # value at which the colour/filter knob is "off" (detent)

# DJS-1000: the performance sampler. Each of its 16 pads triggers a sample on an
# incoming MIDI note (wiring guide: "MIDI note triggers for samples"). Pad P (0-15)
# fires note DJS_PAD_BASE_NOTE + P on DJS_CHANNEL. Base note 36 mirrors the
# Force/MPC clip-grid convention (notes 36+) and the General-MIDI drum-pad base.
# The base note, channel, and pad count are documented DEFAULTS pending hardware
# confirmation (see hardware_checklist).
DJS_PORT_HINT = "DJS"  # substring match on the DJS-1000's USB MIDI port name
DJS_CHANNEL = 9  # 0-indexed: MIDI ch 10 (the GM drum channel; distinct from others)
DJS_PAD_BASE_NOTE = 36  # pad 0 = note 36, incrementing by 1 across the 16 pads
DJS_PAD_COUNT = 16  # the DJS-1000 has a 4×4 = 16-pad performance grid

# CDJ-3000X: track loading is NOT a plain-MIDI surface. The wiring guide §Stage 5
# device table documents it as "Track loading via Rekordbox-on-Mac ... via HID" —
# i.e. the Mac (running Rekordbox / a HID link over the Pro DJ Link network) tells
# a CDJ to load a track by its Rekordbox track id, rather than a MIDI message to a
# port. So CdjController does NOT open a MIDI port; it drives an injectable
# `loader(deck, track_id)` callable. The live loader (Rekordbox/HID) is the
# uncertain, hardware-only surface (see hardware_checklist); tests inject a fake
# loader and assert the recorded (deck, track_id) calls + the deck→state side
# effect. The two decks are addressed by name "A"/"B" (mapping the same two decks
# the Pro DJ Link listener watches).
CDJ_DECKS = ("A", "B")


# --- Voice assignment (Stage 2 — B26) -------------------------------------
# A purely-conceptual mapping the AI maintains in its head (and in state) of
# which compositional ROLE each device is currently playing. It sends NO MIDI:
# it is a planning aid so the AI composes ACROSS the rig with a clear division
# of labour (one device per role) instead of letting every voice fight for the
# same job. The AI updates it with the `assign_voice` tool as the arrangement
# evolves (e.g. hand the melody from the Pro 2 to the Prophet-6 for a section).
#
# VOICE_ROLES are the four compositional jobs; VOICE_DEVICES are the addressable
# sound sources from the existing roster (Force/MPC clip grids + the three
# Sequential synths). A device may hold more than one role (e.g. the Prophet-6
# can be both chord and pad), and a role's device may be cleared (set to None)
# when nothing is covering it.
VOICE_ROLES = ("melody", "bass", "chord", "pad")
VOICE_DEVICES = ("force", "mpc", "pro3", "pro2", "prophet6")

# Sensible starting assignments that match the rig's natural strengths and the
# guidance already in the system prompt: the mono Pro 3 holds the bass, the mono
# Pro 2 carries the melody/counter-line, and the only true poly voice (the
# Prophet-6) covers both harmony roles (chord + pad). The AI re-assigns freely.
DEFAULT_VOICE_ASSIGNMENTS = {
    "melody": "pro2",
    "bass": "pro3",
    "chord": "prophet6",
    "pad": "prophet6",
}

# --- Arrangement section / energy vocabulary -------------------------------
# The musical sections an arrangement moves through, and the three energy
# levels. These are the single source of truth for the `set_section` tool's
# enums (tools.py) AND the web dashboard's override buttons (web.py, B62): the
# AI advertises exactly what a human can force, so both speak the same words.
SECTIONS = ("intro", "verse", "build", "drop", "breakdown", "outro")
ENERGIES = ("low", "medium", "high")

# --- Web dashboard skins (B62) ---------------------------------------------
# The dashboard ships TWO interchangeable, self-contained skins (each its own
# full HTML page so their CSS/JS can't collide): the live "Performance HUD"
# (default) and the "Studio Console". The skin is chosen per-request via the
# `?skin=` query param, with ORCH_SKIN (validated below) as the configured
# default. The actual HTML strings live in the optional `orchestrator.web_skins`
# module; these are the dependency-free names so `Config` can validate ORCH_SKIN
# without importing the web extra. Keep in sync with web_skins.SKINS keys.
SKINS = ("hud", "console")
DEFAULT_SKIN = "hud"


@dataclass
class Config:
    """Resolved orchestrator configuration. One source of truth for tunables.

    Use `Config.from_env()` to apply `ORCH_*` environment overrides on top of
    the defaults; construct directly (e.g. in tests) to pin exact values.
    """

    model: str = MODEL
    decision_interval_bars: int = DECISION_INTERVAL_BARS
    decision_timeout_s: float = DECISION_TIMEOUT_S
    bpm: float = DEFAULT_BPM
    clock: str = DEFAULT_CLOCK
    force_port_hint: str = FORCE_PORT_HINT
    mpc_port_hint: str = MPC_PORT_HINT
    pro3_port_hint: str = PRO3_PORT_HINT
    pro3_channel: int = PRO3_CHANNEL
    pro2_port_hint: str = PRO2_PORT_HINT
    pro2_channel: int = PRO2_CHANNEL
    prophet6_port_hint: str = PROPHET6_PORT_HINT
    prophet6_channel: int = PROPHET6_CHANNEL
    volca_port_hint: str = VOLCA_PORT_HINT
    squid_port_hint: str = SQUID_PORT_HINT
    squid_base_channel: int = SQUID_BASE_CHANNEL
    cdj_a_player: int = CDJ_A_PLAYER
    cdj_b_player: int = CDJ_B_PLAYER
    djm_port_hint: str = DJM_PORT_HINT
    djm_channel: int = DJM_CHANNEL
    djs_port_hint: str = DJS_PORT_HINT
    djs_channel: int = DJS_CHANNEL
    kboard_port_hint: str = KBOARD_PORT_HINT
    kboard_mode: str = KBOARD_MODE
    performance_target: str = PERFORMANCE_TARGET
    skin: str = DEFAULT_SKIN

    def __post_init__(self) -> None:
        if self.clock not in CLOCK_KINDS:
            raise ValueError(
                f"Unknown clock '{self.clock}'. Known: {list(CLOCK_KINDS)}"
            )
        if self.kboard_mode not in KBOARD_MODES:
            raise ValueError(
                f"Unknown kboard_mode '{self.kboard_mode}'. Known: {list(KBOARD_MODES)}"
            )
        # The web dashboard's default skin (ORCH_SKIN) must name a real skin, like
        # the other enums above. A bad value here would otherwise silently fall
        # back to the HUD at serve time and hide a config typo; fail fast instead.
        if self.skin not in SKINS:
            raise ValueError(f"Unknown skin '{self.skin}'. Known: {list(SKINS)}")
        if self.performance_target not in PERFORMANCE_TARGETS:
            raise ValueError(
                f"Unknown performance_target '{self.performance_target}'. "
                f"Known: {list(PERFORMANCE_TARGETS)}"
            )

        # Range-validate the numeric tunables and MIDI channels. These are parsed
        # straight from the environment in from_env(), so a typo (e.g.
        # ORCH_DECISION_INTERVAL_BARS=0, ORCH_BPM=0, ORCH_PRO3_CHANNEL=20) would
        # otherwise sail through and crash the loop on cycle one or mid-set
        # (a ZeroDivisionError in clock.sync, a busy-spin on negative BPM, or a
        # mido channel-range error). Fail FAST and CLEARLY at startup instead —
        # for both direct construction and from_env.
        if self.decision_interval_bars < 1:
            raise ValueError(
                f"decision_interval_bars must be >= 1, got {self.decision_interval_bars}"
            )
        if self.bpm <= 0:
            raise ValueError(f"bpm must be > 0, got {self.bpm}")
        if self.decision_timeout_s <= 0:
            raise ValueError(
                f"decision_timeout_s must be > 0, got {self.decision_timeout_s}"
            )
        # Every device's MIDI channel is 0-indexed and must land in 0..15 (the 16
        # MIDI channels); mido raises otherwise once a message is actually sent.
        for name, channel in (
            ("pro3_channel", self.pro3_channel),
            ("pro2_channel", self.pro2_channel),
            ("prophet6_channel", self.prophet6_channel),
            ("squid_base_channel", self.squid_base_channel),
            ("djm_channel", self.djm_channel),
            ("djs_channel", self.djs_channel),
        ):
            if not 0 <= channel <= 15:
                raise ValueError(f"{name} must be in 0..15, got {channel}")
        # The Squid addresses track T on channel base + T, so the HIGHEST track
        # must still land on a valid MIDI channel: base + (track_count - 1) <= 15
        # (equivalently base + track_count <= 16). A high base channel would push
        # the top tracks off the end and surface as a confusing mido error.
        top_squid_channel = self.squid_base_channel + (SQUID_TRACK_COUNT - 1)
        if top_squid_channel > 15:
            raise ValueError(
                f"squid_base_channel {self.squid_base_channel} too high: track "
                f"{SQUID_TRACK_COUNT - 1} would address channel {top_squid_channel} "
                f"(> 15). Require squid_base_channel + (SQUID_TRACK_COUNT - 1) <= 15."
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
            decision_timeout_s=float(
                env.get("ORCH_DECISION_TIMEOUT_S", defaults.decision_timeout_s)
            ),
            bpm=float(env.get("ORCH_BPM", defaults.bpm)),
            clock=env.get("ORCH_CLOCK", defaults.clock),
            force_port_hint=env.get("ORCH_FORCE_PORT_HINT", defaults.force_port_hint),
            mpc_port_hint=env.get("ORCH_MPC_PORT_HINT", defaults.mpc_port_hint),
            pro3_port_hint=env.get("ORCH_PRO3_PORT_HINT", defaults.pro3_port_hint),
            pro3_channel=int(env.get("ORCH_PRO3_CHANNEL", defaults.pro3_channel)),
            pro2_port_hint=env.get("ORCH_PRO2_PORT_HINT", defaults.pro2_port_hint),
            pro2_channel=int(env.get("ORCH_PRO2_CHANNEL", defaults.pro2_channel)),
            prophet6_port_hint=env.get(
                "ORCH_PROPHET6_PORT_HINT", defaults.prophet6_port_hint
            ),
            prophet6_channel=int(
                env.get("ORCH_PROPHET6_CHANNEL", defaults.prophet6_channel)
            ),
            volca_port_hint=env.get("ORCH_VOLCA_PORT_HINT", defaults.volca_port_hint),
            squid_port_hint=env.get("ORCH_SQUID_PORT_HINT", defaults.squid_port_hint),
            squid_base_channel=int(
                env.get("ORCH_SQUID_BASE_CHANNEL", defaults.squid_base_channel)
            ),
            cdj_a_player=int(env.get("ORCH_CDJ_A_PLAYER", defaults.cdj_a_player)),
            cdj_b_player=int(env.get("ORCH_CDJ_B_PLAYER", defaults.cdj_b_player)),
            djm_port_hint=env.get("ORCH_DJM_PORT_HINT", defaults.djm_port_hint),
            djm_channel=int(env.get("ORCH_DJM_CHANNEL", defaults.djm_channel)),
            djs_port_hint=env.get("ORCH_DJS_PORT_HINT", defaults.djs_port_hint),
            djs_channel=int(env.get("ORCH_DJS_CHANNEL", defaults.djs_channel)),
            kboard_port_hint=env.get(
                "ORCH_KBOARD_PORT_HINT", defaults.kboard_port_hint
            ),
            kboard_mode=env.get("ORCH_KBOARD_MODE", defaults.kboard_mode),
            performance_target=env.get(
                "ORCH_PERFORMANCE_TARGET", defaults.performance_target
            ),
            skin=env.get("ORCH_SKIN", defaults.skin),
        )
