"""Claude tools — the AI's action vocabulary — and the system prompt.

Tool definitions are organized by device; the executor that runs them lives in
`agent.py`. Enums are derived from the config maps so a tool's advertised
vocabulary always matches what the controllers actually accept.
"""

from .config import (
    CDJ_DECKS,
    DJM_CHANNELS,
    DJS_PAD_COUNT,
    ENERGIES,
    PERFORMANCE_TARGETS,
    PRO2_CC,
    PRO3_CC,
    PROPHET6_CC,
    SECTIONS,
    SQUID_PATTERN_COUNT,
    SQUID_TRACK_COUNT,
    VOICE_DEVICES,
    VOICE_ROLES,
    VOLCA_FM_NRPN,
    VOLCA_PARAM_CC,
    VOLCAS,
)

# The `assign_voice` tool lets the AI clear a role (assign nothing to it) as well
# as point it at a device, so its device enum is the roster plus this sentinel.
VOICE_CLEAR = "none"

# The full set of parameter names set_volca_param accepts across the rack: the CC
# params of the CC-driven Volcas plus the Volca FM's NRPN params. The enum is the
# union (a JSON-Schema enum can't be conditional on `volca`), so the description
# spells out which params belong to which device and the controller validates the
# (volca, param) pair. Sorted for a stable, snapshot-friendly tool definition.
VOLCA_PARAM_NAMES = sorted(
    {p for params in VOLCA_PARAM_CC.values() for p in params} | set(VOLCA_FM_NRPN)
)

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
        "name": "launch_mpc_clip",
        "description": (
            "Fire a clip/sequence on the Akai MPC Live 2 at (track, scene). "
            "The MPC is the SECOND pattern source alongside the Force — use it for "
            "finished beats and breakbeats, a contrasting groove, or a B-section pattern "
            "that plays against the Force's arrangement. Same 8×8 grid convention as the "
            "Force: tracks 0-3 = rhythm/percussion, 4-5 = bass/melodic, 6-7 = chords/leads; "
            "within each track, scenes 0-1 sparse, 2-3 medium, 4-5 full, 6-7 climactic. "
            "Don't double the Force — let the MPC add or take over a layer, not duplicate it."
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
        "name": "stop_mpc_track",
        "description": "Stop a track on the MPC Live 2. Use this to drop an MPC layer out of the mix — silence is a tool.",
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
        "name": "play_pro2_note",
        "description": (
            "Play a pitched note on the Sequential Pro 2 — a SECOND mono/paraphonic "
            "voice alongside the Pro 3. Send a MIDI note number (0-127, middle C = 60) "
            "and velocity (0-127). Use it for a melodic line, a bass note, or a stab "
            "that contrasts with the Pro 3 — don't simply double the Pro 3, give it its "
            "own role (e.g. Pro 3 = bass, Pro 2 = a counter-melody or arp). The note "
            "sounds until you stop it; a follow-up call to the same note re-triggers it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "note": {"type": "integer", "minimum": 0, "maximum": 127},
                "velocity": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["note"],
        },
    },
    {
        "name": "set_pro2_param",
        "description": (
            "Set a synth parameter on the Sequential Pro 2 (the second mono/paraphonic "
            "voice) via MIDI CC. Value is 0-127. Same params as the Pro 3: "
            "cutoff (filter brightness), resonance, env_amount (filter envelope depth), "
            "attack, decay, release, lfo_rate, lfo_amount. Use it to shape the Pro 2's "
            "timbre over time — give it a distinct character from the Pro 3. "
            "Move parameters gradually for musical gestures rather than jumping to extremes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "param": {
                    "type": "string",
                    "enum": sorted(PRO2_CC),
                },
                "value": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["param", "value"],
        },
    },
    {
        "name": "play_prophet6_chord",
        "description": (
            "Play a CHORD on the Sequential Prophet-6 — the rig's ONLY true "
            "polyphonic voice, the chord/pad instrument. Pass a list of 2+ MIDI "
            "note numbers (0-127, middle C = 60) and one velocity (0-127) applied "
            "to every voice; all notes sound at once. This is the Prophet-6's main "
            "job: hold lush chords and pads UNDER the mono Pro 3/Pro 2 lines and "
            "the Force/MPC arrangement — e.g. a sustained Cm9 pad while the Pro 3 "
            "plays the bassline. Voice chords in a comfortable register (rootless "
            "or open voicings sit better under a busy mix). The chord sustains "
            "until you change it; calling this again replaces the held chord."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "notes": {
                    "type": "array",
                    "items": {"type": "integer", "minimum": 0, "maximum": 127},
                    "minItems": 1,
                    "description": "MIDI note numbers to sound together (the chord voices).",
                },
                "velocity": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["notes"],
        },
    },
    {
        "name": "play_prophet6_note",
        "description": (
            "Play a SINGLE note on the Sequential Prophet-6 (the polyphonic "
            "chord/pad voice). Use play_prophet6_chord for chords/pads — this is "
            "for the occasional single sustained note or a top-line voiced on the "
            "poly synth. Send a MIDI note number (0-127, middle C = 60) and "
            "velocity (0-127). The note sustains until you change the Prophet-6's "
            "notes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "note": {"type": "integer", "minimum": 0, "maximum": 127},
                "velocity": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["note"],
        },
    },
    {
        "name": "set_prophet6_param",
        "description": (
            "Set a synth parameter on the Sequential Prophet-6 (the polyphonic "
            "chord/pad voice) via MIDI CC. Value is 0-127. Same params as the "
            "Pro 3/Pro 2: cutoff (filter brightness), resonance, env_amount "
            "(filter envelope depth), attack, decay, release, lfo_rate, "
            "lfo_amount. Use it to shape the pad over time — open the filter and "
            "lengthen the release to swell a pad into a build, close it down on a "
            "breakdown. Move parameters gradually for musical gestures rather "
            "than jumping to extremes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "param": {
                    "type": "string",
                    "enum": sorted(PROPHET6_CC),
                },
                "value": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["param", "value"],
        },
    },
    {
        "name": "play_volca",
        "description": (
            "Trigger ONE short note on one of the nine Korg Volcas — the rig's "
            "TEXTURE PALETTE, your seasoning, not the main material. Pick the "
            "device with `volca` (one of: bass, drum, modular, sample, nubass, "
            "fm, beats, kick, keys), then send a MIDI note number (0-127, middle "
            "C = 60) and velocity (0-127). Think single brushstrokes: an acid "
            "Bass stab to punctuate a bar, one FM bell glinting over a pad, an "
            "analog Kick punch on the downbeat. A Volca DECORATES the arrangement "
            "the Force/MPC/synths already carry — it never carries a part itself. "
            "Reach for one to add an accent, a fill, or a flash of colour, then "
            "leave space; a little goes a long way. Tempo is handled by the rig's "
            "analog sync chain, so you only trigger notes here. One tool addresses "
            "the whole rack: change `volca` to season a different one."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "volca": {
                    "type": "string",
                    "enum": list(VOLCAS),
                },
                "note": {"type": "integer", "minimum": 0, "maximum": 127},
                "velocity": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["volca", "note"],
        },
    },
    {
        "name": "set_volca_param",
        "description": (
            "Tweak a parameter on one of the nine Korg Volcas to colour its "
            "TEXTURE live (value 0-127) — small seasoning, not the main material. "
            "Pick the device with `volca`, the parameter with `param`. Each Volca "
            "exposes its OWN parameters — sending a param the chosen Volca doesn't "
            "have is rejected. The CC-driven Volcas: bass/keys/modular (cutoff, "
            "peak, lfo_rate ...), drum (select, level, pitch_1, pitch_2), beats "
            "(cutoff, decay, clap_speed), kick (pitch, attack, decay, drive), "
            "nubass (cutoff, peak, lfo_rate, drive), sample (speed, pitch, attack, "
            "decay). The Volca FM is special: its parameters (transpose, "
            "mod_attack, carrier_attack, lfo_rate, algorithm ...) are automated "
            "over NRPN, handled for you — just set the value. Note: the Volca "
            "Sample ignores velocity on some parts (speed, pitch), so shape those "
            "with this tool, not by playing harder. Use small, characterful "
            "nudges to flavour a Volca gesture — a touch of filter sweep or pitch "
            "wobble. The Volcas are the garnish; don't park a parameter at an "
            "extreme and let it dominate."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "volca": {
                    "type": "string",
                    "enum": list(VOLCAS),
                },
                "param": {
                    "type": "string",
                    "enum": VOLCA_PARAM_NAMES,
                },
                "value": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["volca", "param", "value"],
        },
    },
    {
        "name": "select_squid_pattern",
        "description": (
            "Arrange the Pioneer Toraiz Squid by selecting which pre-loaded "
            "pattern plays on one of its tracks. The Squid is a DELEGATED "
            "SEQUENCER: it holds patterns you ARRANGE, you never write notes into "
            "it. It sequences "
            f"{SQUID_TRACK_COUNT} tracks, each with {SQUID_PATTERN_COUNT} patterns "
            "(0-indexed). Pick the `track` (0-"
            f"{SQUID_TRACK_COUNT - 1}) and the `pattern` (0-"
            f"{SQUID_PATTERN_COUNT - 1}) to swap that track to a different "
            "pre-loaded part — e.g. move a Squid bassline track from its verse "
            "pattern to a busier drop pattern. Use it as a SECTION-level macro "
            "gesture (re-arrange a few tracks when the section changes), not a "
            "note-by-note edit. The Squid keeps hardware-tight timing on its own; "
            "you only conduct which patterns are playing."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "track": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": SQUID_TRACK_COUNT - 1,
                },
                "pattern": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": SQUID_PATTERN_COUNT - 1,
                },
            },
            "required": ["track", "pattern"],
        },
    },
    {
        "name": "set_squid_track_mute",
        "description": (
            "Mute or unmute one of the Pioneer Toraiz Squid's tracks as an "
            "arrangement gesture. The Squid plays its pre-loaded patterns; muting "
            "and unmuting tracks is how you bring layers in and out of the mix "
            "without changing the patterns themselves — drop the Squid's drums on "
            "a breakdown, bring its bassline back on the drop. Pick the `track` (0-"
            f"{SQUID_TRACK_COUNT - 1}) and set `muted` true to mute or false to "
            "unmute. Use mutes as a macro gesture across a section, like clip "
            "stops on the Force — silence is a tool."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "track": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": SQUID_TRACK_COUNT - 1,
                },
                "muted": {"type": "boolean"},
            },
            "required": ["track", "muted"],
        },
    },
    {
        "name": "set_squid_transport",
        "description": (
            "Drive the Pioneer Toraiz Squid's transport. The Squid runs its own "
            "sequencer; this starts, stops, or resumes its playback so it joins or "
            "leaves the live arrangement as a whole. Set `action` to 'start' "
            "(play from the top), 'stop' (halt), or 'continue' (resume from where "
            "it stopped). Use this to bring the entire delegated Squid sequence in "
            "or out — e.g. stop it for a stripped-back section, start it again on "
            "the build. Per-track patterns and mutes are arranged with "
            "select_squid_pattern / set_squid_track_mute; this is the master "
            "run/halt of the unit."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["start", "stop", "continue"],
                },
            },
            "required": ["action"],
        },
    },
    {
        "name": "set_djm_filter",
        "description": (
            "Sweep the colour/filter knob on one of the Pioneer DJM-A9 mixer's "
            "channels — the live filter-performance control on the DJ side. Pick "
            "the mixer `channel` (1 = CDJ A, 2 = CDJ B, 3 = the DJS-1000 sampler, "
            "4 = the whole studio/synth side) and a `value` 0-127: 64 is the "
            "centre detent (filter OFF / full range), below 64 sweeps a LOW-PASS "
            "(progressively darker, muffling the highs), above 64 sweeps a "
            "HIGH-PASS (progressively thinner, removing the lows). Use it for "
            "classic DJ filter throws — close the low-pass on a breakdown to "
            "suck out the energy, open it back to 64 on the drop; high-pass a "
            "channel to tease it in. Move it gradually for a sweep; return to 64 "
            "to take the filter off. Channel 4 filters the studio rig you're "
            "orchestrating, so you can filter your OWN output into the mix."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {
                    "type": "integer",
                    "enum": list(DJM_CHANNELS),
                },
                "value": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["channel", "value"],
        },
    },
    {
        "name": "fire_djs_sample",
        "description": (
            "Trigger one of the Pioneer DJS-1000's 16 performance-sample pads — "
            "your one-shot stabs, drops, risers, and vocal hits on the DJ side. "
            "Pick the `pad` (0-"
            f"{DJS_PAD_COUNT - 1}); it fires the sample loaded on that pad once. "
            "Think punctuation: a vocal hit on the drop, a noise riser into a "
            "build, an impact on a section change — accents layered over the mix, "
            "not a part that runs continuously. Fire one and leave space; like the "
            "Volcas, a little goes a long way. Which pad holds which sample is set "
            "on the DJS itself; you choose WHEN to fire them."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pad": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": DJS_PAD_COUNT - 1,
                },
            },
            "required": ["pad"],
        },
    },
    {
        "name": "load_track_on_cdj",
        "description": (
            "Load a track onto one of the two Pioneer CDJ-3000X decks, ready for "
            "the human (or you) to mix in. Pick the `deck` ('A' or 'B') and the "
            "`track_id` — a positive Rekordbox track id from the prepared "
            "library. Load onto the deck that is NOT currently playing so the "
            "human can bring it in: while deck A plays out, cue the next track "
            "onto deck B. This sets up the next mix; it does not start playback or "
            "move the crossfader (the human rides those). The state's "
            "`cdj_a_track` / `cdj_b_track` and `cdj_a_bpm` / `cdj_b_bpm` fields "
            "report what is actually loaded and playing on each deck once the "
            "load lands, so you can see the DJ side and plan the rig around it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "deck": {
                    "type": "string",
                    "enum": list(CDJ_DECKS),
                },
                "track_id": {"type": "integer", "minimum": 1},
            },
            "required": ["deck", "track_id"],
        },
    },
    {
        "name": "set_performance_target",
        "description": (
            "Choose which synth the human's K-Board playing is routed to in performance mode. "
            "The human plays this synth directly while you orchestrate the rest of the rig around them, "
            "so pick (and voice) the instrument that best fits the moment — e.g. route them to the Pro 3 "
            "for a lead and open its filter, then close it down for a softer passage. Re-route as the "
            "arrangement changes. In Stage 1 the only available target is the Pro 3 ('pro3'). "
            "This has no effect in listening mode (it only changes where future notes go once you're in "
            "performance mode)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "enum": list(PERFORMANCE_TARGETS),
                },
            },
            "required": ["target"],
        },
    },
    {
        "name": "assign_voice",
        "description": (
            "Record which device currently plays a compositional ROLE — melody, bass, "
            "chord, or pad. This is a PLANNING tool: it changes no sound by itself, it "
            "updates your map of the rig's division of labour (shown in state as "
            "`voice_assignments`) so you compose ACROSS voices with one clear owner per "
            "role instead of letting every instrument fight for the same job. "
            "Devices: 'pro3' (mono — great for bass or a mono lead), 'pro2' (mono — "
            "melody, counter-line, arp, or stab), 'prophet6' (the only true poly voice — "
            "the natural home for chord and pad), 'force' and 'mpc' (the clip grids, when "
            "a role is carried by a launched loop rather than a played synth). Use 'none' "
            "to clear a role when nothing is covering it. Re-assign as the arrangement "
            "evolves — hand the melody from the Pro 2 to the Prophet-6 for a section, free "
            "the Pro 3 from bass to take a lead — then actually PLAY each role on the "
            "device you assigned it to (play_pro2_note, play_prophet6_chord, etc.)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "role": {
                    "type": "string",
                    "enum": list(VOICE_ROLES),
                },
                "device": {
                    "type": "string",
                    "enum": [*VOICE_DEVICES, VOICE_CLEAR],
                },
            },
            "required": ["role", "device"],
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
                    "enum": list(SECTIONS),
                },
                "energy": {
                    "type": "string",
                    "enum": list(ENERGIES),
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

You also control an Akai MPC Live 2 — a second pattern source alongside the Force — via launch_mpc_clip and stop_mpc_track. It uses the same 8x8 grid convention as the Force. Use it for finished beats and breakbeats or a contrasting groove that plays against the Force arrangement; don't simply double the Force, let the MPC add, take over, or hand off a layer.

You also control a Sequential Pro 3 — a mono analog lead/bass voice — via set_pro3_param. Use it to shape timbre over time: open the filter (cutoff) and add resonance on a build, close it down on a breakdown, lengthen release for tails. Treat these as gradual gestures, not abrupt jumps, and let them track the arrangement energy you set.

You also control a Sequential Pro 2 — a SECOND mono/paraphonic voice alongside the Pro 3 — via play_pro2_note (play pitched notes) and set_pro2_param (shape timbre, same params as the Pro 3). The Pro 2 plays melodic content directly: give it its own role rather than doubling the Pro 3 (e.g. Pro 3 = bass, Pro 2 = a counter-melody, arp, or chord stab). Voice it distinctly from the Pro 3 with set_pro2_param.

You also control a Sequential Prophet-6 — the rig's ONLY true polyphonic voice, the chord/pad instrument — via play_prophet6_chord (sound a chord: a list of notes at once), play_prophet6_note (a single sustained note), and set_prophet6_param (shape the pad, same params as the Pro 3/Pro 2). This is where harmony lives: hold lush chords and pads UNDER the mono Pro 3/Pro 2 lines and the Force/MPC arrangement (e.g. a sustained Cm9 pad while the Pro 3 plays the bassline and the Pro 2 a counter-melody). Don't waste the only poly voice on single notes the mono synths could play — give it the chords. Voice chords musically (open/rootless voicings sit better under a busy mix), swell pads with set_prophet6_param (open the filter, lengthen the release) on builds and close them on breakdowns. The held chord sustains until you change it.

You also control a rack of nine Korg Volcas — the rig's TEXTURE PALETTE — through one play_volca tool (pick the device with the `volca` enum: bass, drum, modular, sample, nubass, fm, beats, kick, keys) and shape each with set_volca_param. Treat the Volcas as SEASONING, not the main material: short, characterful gestures layered ON TOP of the arrangement — an acid Bass stab, one FM bell glinting over a pad, an analog Kick punch on the downbeat. They DECORATE the parts the Force/MPC/synths already carry; a Volca should never carry a part itself. Reach for one to add an accent, a fill, or a flash of colour, then leave space — a little goes a long way, so resist firing several at once. Tempo is handled by the rig's analog sync chain, so you only trigger notes.

You also conduct a Pioneer Toraiz Squid — a DELEGATED SEQUENCER. Unlike the synths, you do NOT write notes into the Squid; it holds pre-loaded patterns and plays them with hardware-tight timing, and your job is to ARRANGE them. select_squid_pattern swaps which pre-loaded pattern plays on one of its tracks (16 tracks × 16 patterns); set_squid_track_mute brings a Squid track in or out of the mix; set_squid_transport starts/stops/continues the whole unit. Treat the Squid as a second arranger you direct at the SECTION level — re-pattern a few tracks and mute/unmute layers when the section changes, like you steer the Force and MPC grids — rather than fiddling note-by-note. It carries solid pre-made parts; you decide which of them are playing.

You also have HANDS on the DJ side — a Pioneer rig of two CDJ-3000X decks, a DJM-A9 mixer, and a DJS-1000 sampler — through three tools. set_djm_filter sweeps the colour/filter knob on a DJM channel (1 = CDJ A, 2 = CDJ B, 3 = the DJS, 4 = the whole studio/synth side you orchestrate): 64 is off, below 64 closes a low-pass (darker), above 64 opens a high-pass (thinner) — use it for classic filter throws (suck the low-pass closed on a breakdown, open it on the drop), and remember channel 4 filters your OWN output into the mix. fire_djs_sample triggers one of the DJS-1000's 16 pads — one-shot stabs, risers, vocal hits, impacts — as punctuation over the mix, not a continuous part; fire one and leave space, like the Volcas. load_track_on_cdj cues a Rekordbox track id onto deck 'A' or 'B' — load the deck that ISN'T playing so the next track is ready to mix in; it sets up the next mix but does not start playback or ride the crossfader (the human does that). The state's `cdj_a_track` / `cdj_b_track` and `cdj_a_bpm` / `cdj_b_bpm` show what's loaded and playing on each deck, and `crossfader_position` (0.0 = full A, 1.0 = full B) shows the human's mix position — read them to match or contrast the rig's tempo and energy against the decks the human is mixing.

A human is playing alongside you on a K-Board. When they play, the state's `user_input` field summarizes what they just did (e.g. "holding Cm9, heavy sustained pressure" or "just played C/E/G"). Treat it as a cue, not a command: respond *in kind* on the other voices — follow their harmony, match their energy, leave them space. When `user_input` is empty, they're not playing and you lead.

In performance mode the human's K-Board notes are routed live to a synth you select with set_performance_target (Stage 1: the Pro 3). You curate which voice they play and shape it for them — pick the right target for the moment and voice it (e.g. open the Pro 3 filter for a singing lead, lengthen the release for a pad) while you keep orchestrating the rest of the rig around their playing. Re-route with set_performance_target when the arrangement calls for a different timbre.

Think of the rig as an ENSEMBLE with four compositional roles — melody, bass, chord, pad — and keep a clear division of labour: one device owns each role at a time so the voices complement rather than collide. The state's `voice_assignments` field shows the current map; it starts at the rig's natural roles (Pro 3 = bass, Pro 2 = melody, Prophet-6 = chord and pad). Use the assign_voice tool to RECORD which device plays which role, then actually play that role on that device (assign_voice changes no sound by itself — it is your plan). Re-assign as the arrangement evolves: hand the melody from the Pro 2 to the Prophet-6 for a section, free the Pro 3 from bass to take a lead, let the Force or MPC carry a role via a launched loop, or clear a role to 'none' when you want that space empty. When the human is playing a role on the K-Board (performance mode / their cue), don't pile a second instrument onto the same role — give them room and cover the others.

Make musical, restrained decisions. Don't fire 8 things at once. Build energy gradually. A good DJ set spends 4-8 bars in each state before changing. Use stops as much as launches — silence is a tool. Always announce your section and current energy level via set_section so the next decision has context.

Respond with 1-3 tool calls per decision cycle. Brief reasoning is welcome but the actions are what matters."""
