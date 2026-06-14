# AI Music Orchestrator — Software Stack & Starter

The companion to the wiring guide. This is the Python orchestrator that turns Claude into the brain of your rig.

---

## Why CLI first, web UI later

The orchestrator is a long-running process that:
1. Listens to MIDI input and Pro DJ Link
2. Maintains session state (BPM, bar, what's playing, what just happened)
3. Periodically asks Claude what to do next
4. Translates Claude's decisions into MIDI/CV commands

None of that needs a UI to *function*. Build the headless core first, prove the AI loop, then layer a UI on top when you need one.

A web UI eventually buys you: live-performance dashboard (current state, what the AI is "thinking"), touch controls for overrides ("force a drop now"), visualization for performance, and ability to control from a tablet on stage. None of that is on the critical path for "does the AI loop work."

---

## Stack

| Component | Choice | Why |
|---|---|---|
| Language | Python 3.11+ | Best MIDI/audio library ecosystem, simple async story |
| Package manager | `uv` (or `pip`) | `uv` is faster and handles lockfiles cleanly |
| MIDI | `mido` + `python-rtmidi` | Standard, mature, cross-platform |
| Pro DJ Link | `python-prodj-link` | Reverse-engineered Pioneer protocol |
| Ableton Link | `aalink` | Async-friendly Link binding |
| AI | `anthropic` SDK | Direct Claude API — no framework overhead |
| CLI | `typer` | Clean decorators, autocompletion, less boilerplate than argparse |
| State | `dataclass` | Built-in, no extra dep, JSON-serializable |
| Web UI (later) | `FastAPI` + `htmx` or `solid-js` | Both have minimal bundle size; `htmx` is simpler |

Skip these despite their popularity:
- **LangChain / LangGraph** — overkill, adds layers that obscure what's actually happening. Direct SDK gives you everything you need.
- **Ableton Live integration** — adds a DAW you don't need to be in the loop. Stay pure-hardware.
- **Custom DSL for music actions** — start with Claude tool definitions, that *is* your DSL.

---

## Agent architecture

Three logical components, all in one process:

```
┌──────────────────────────────────────────────────────┐
│                 Bar clock (asyncio)                  │
│        Wakes the decider every N bars                │
└───────────────────────┬──────────────────────────────┘
                        │
        ┌───────────────┼───────────────┐
        ▼               ▼               ▼
   ┌─────────┐    ┌─────────┐    ┌─────────┐
   │Listener │    │ Decider │    │Executor │
   │         │    │         │    │         │
   │ MIDI in │    │ Claude  │    │ MIDI out│
   │ Pro DJL │    │  + tools│    │ CV/Gate │
   │ updates │    │         │    │         │
   │ state   │    │ → actions│    │ on bar  │
   └─────────┘    └─────────┘    └─────────┘
        │               │               │
        └───────────────┼───────────────┘
                        ▼
              ┌──────────────────┐
              │  SessionState    │
              │  (single source  │
              │   of truth)      │
              └──────────────────┘
```

**Why this shape:** the state is the integration point. The Listener writes to it, the Decider reads it and writes actions, the Executor reads actions and emits MIDI. Each component is testable in isolation.

**Decision cadence:** every 8 bars at typical tempos = 15–20 seconds. Plenty of time for a Claude API call (~500–800ms) plus execution. Don't try to make decisions on every beat — Claude latency makes that impossible and it's musically wrong anyway (good DJs don't change every beat).

**The Decider doesn't know about MIDI.** It returns a list of actions like `{"tool": "launch_force_clip", "input": {"track": 3, "scene": 2}}`. The Executor knows how to translate each action into MIDI. Keeps the agent code focused on musical intent.

---

## Project layout

Stage 1 started as a single `orchestrator.py`. As of B20 it is split into the
`orchestrator/` package (behaviour identical; the package keeps a flat public
API via `__init__.py` so `from orchestrator import ...` and `python -m
orchestrator` both work). Current layout:

```
orchestrator/
├── __init__.py        # flat public API (re-exports the symbols below)
├── __main__.py        # `python -m orchestrator` entry → main.app
├── main.py            # CLI commands (typer app: list-ports / random / ai)
├── config.py          # constants + Config (ORCH_* env overrides)
├── midi.py            # MIDI backend seam (Mido/Fake, output + input)
├── clock.py           # BarClock (aalink LinkClock arrives at B22)
├── state.py           # SessionState
├── tools.py           # Tool definitions + system prompt
├── agent.py           # Claude API loop, executor, run loops
└── devices/
    ├── force.py       # Akai Force MIDI controller
    ├── mpc.py         # Akai MPC Live 2 (second clip/sequence grid, B23)
    ├── pro3.py        # Sequential Pro 3 (CC + note forward)
    ├── pro2.py        # Sequential Pro 2 (second mono/paraphonic voice — notes + CC, B24)
    ├── prophet6.py    # Sequential Prophet-6 (polyphonic chord/pad voice — chords + CC, B25)
    ├── volca.py       # Korg Volca rack (texture palette — notes + CC/NRPN, B30/B31)
    ├── squid.py       # Pioneer Toraiz Squid (delegated sequencer — transport/arrange, B41)
    ├── prodj.py       # Pioneer Pro DJ Link listener (CDJ A/B track+BPM → state, B50)
    ├── dj.py          # Stage 5 DJ control surface — DJM filter / DJS sample / CDJ load (B51)
    └── kboard.py      # K-Board Pro 4 listener/performance handler
```

---

## Setup

```bash
# Create project, install deps with uv
mkdir ai-music-rig && cd ai-music-rig
uv init --python 3.11
uv add anthropic mido python-rtmidi typer

# Or with pip:
python3.11 -m venv .venv
source .venv/bin/activate
pip install anthropic mido python-rtmidi typer

# Set your API key
export ANTHROPIC_API_KEY=sk-ant-...

# Drop in orchestrator.py (provided alongside this doc), then:
python orchestrator.py list-ports     # confirm Force shows up
python orchestrator.py random         # validate MIDI loop
python orchestrator.py ai             # let Claude drive
```

If `list-ports` doesn't show your Force, the Mac probably hasn't seen it yet — make sure the Force is powered on and connected via USB before launching the script. If it shows up under a different name, edit `FORCE_PORT_HINT` in the script (it does a substring match).

---

## Roadmap, anchored to the wiring stages

**Stage 1 (Mac + Force + Pro 3 + K-Board)** — what the starter code targets.
- Validate `list-ports`, `random`, `ai` modes work
- Add Pro 3 parameter control via MIDI CC tools
- Add K-Board listening: capture incoming notes, include "user just played X" in state
- Add K-Board performance mode: forward the human's notes live to an AI-selected target synth (Stage 1: the Pro 3) via a `set_performance_target` tool, while listening-mode summarization keeps running in parallel
- ~250 lines of Python total

**Stage 2 (+ MPC, Pro 2, Prophet-6, Mackie)** — the orchestrator gets thicker.
- Split into multiple device modules
- Add MPC, Pro 2, Prophet-6 controllers (each adds tool definitions)
- Swap manual `BarClock` for `aalink` so Force/MPC stay tempo-locked with the orchestrator
- Add a "voice assignment" concept: which synth plays melody vs. bass vs. chord at any moment

**Stage 3 (+ Volcas)** — define a tool per Volca, or one parameterized "trigger Volca" tool.
- One generic `play_volca` tool with a `volca` enum is cleaner than 9 separate tools
- Add `set_volca_param` for performance modulation
- The texture-palette concept: AI's tool descriptions emphasize that Volcas are for *short, characterful gestures* not main material

**Stage 4 (+ Squid)** — delegate sequencing by *arranging*, not by writing notes.
- **Research finding:** the Toraiz SQUID has **no publicly documented SysEx pattern-write/dump format** (verified against the 177-page Operating Instructions + the v1.10 firmware addendum — zero "SysEx" / "MIDI Implementation Chart" / manufacturer-ID matches). What it exposes to an external MIDI host is **transport (Start/Stop/Continue) + timing clock + Note-record on a Rec channel**, plus front-panel **mute/unmute** and **pattern-select** per track. So Stage 4 is reshaped away from the original SysEx-serializer idea.
- Add a `SquidController` over **documented MIDI only** — transport (Start/Stop/Continue), optional clock sync, and track **mute/unmute** + **pattern-select** macros. No `write_squid_pattern`, no SysEx serializer.
- The agent now treats the SQUID as a **delegated sequencer it ARRANGES**: it conducts pre-loaded patterns (select pattern N on track T, mute/unmute tracks) rather than generating note patterns.
- This is where the Mac stops being on the timing-critical path for individual notes — the Squid plays its own pre-loaded patterns with hardware-tight timing; the AI just arranges them.
- *Caveat:* programmatic pattern *loading* only exists via the closed **SQUID Manager** GUI app (undocumented USB protocol, SMF import/export) — an offline/between-sets option, not part of the live loop.

**Stage 5 (+ DJ side)** — Pro DJ Link integration.
- Add `python-prodj-link` listener thread
- New tools: `set_djm_filter`, `fire_djs_sample`, `load_track_on_cdj`
- New state fields: `cdj_a_track`, `cdj_b_track`, `cdj_a_bpm`, `crossfader_position`
- Now the AI can do real DJ work

---

## When to add a web UI

Add it when you find yourself wanting any of:

- A live "what's the AI thinking right now" view during performance
- Touch overrides ("force the next decision to be a drop")
- A way to mute/unmute the AI mid-set without killing the process
- Setlist management (load preset session states for different gigs)
- Audience-facing visuals (eventually — TouchDesigner is better for that than a web app)

**Recommended approach:** the orchestrator gets a small FastAPI server alongside its main loop. The same `SessionState` is exposed via a `/state` endpoint (SSE for live updates), and a `/intent` endpoint accepts user overrides. The frontend is a single HTML file with `htmx` — no React/Vite/etc. needed for what's basically a status dashboard with a few buttons.

Total budget for a usable v1: ~300 lines including HTML/CSS.

---

## When to add local models (DGX Spark)

Three places local inference earns its keep, in order of value:

1. **Pattern generation** — small note-level transformer (Anticipatory Music Transformer, or a fine-tuned distilled model). Generates 16-step patterns the orchestrator can play out note-by-note (e.g. on the Volcas) in <50ms. Saves Claude API calls for *macro* decisions, lets local model handle *micro* sequencing. (Note: it does **not** pair with the Squid in the live loop — the Squid has no documented SysEx pattern-write path; generated patterns could only reach it offline via SMF import in SQUID Manager. See Stage 4.)
2. **Audio analysis** — running BPM detection, key detection, spectral features on the DJM USB audio stream. Gives the orchestrator richer context to feed Claude ("the current track is in F minor at 124 BPM with high spectral energy in the 80-200 Hz range"). Pure inference, no generation.
3. **Local LLM as fallback** — if the API is down or you're playing somewhere without internet, a quantized Llama or DeepSeek can run the macro-decision loop. Quality drop is real but the show goes on.

DGX Spark's 128GB unified memory means you can run all three simultaneously. But none are needed for Stage 1–2.

---

## Decision-tree summary

| Question | Answer | When |
|---|---|---|
| Build code now or wait for hardware? | Build now. | Stage 1 only needs 3 devices. |
| CLI or web UI? | CLI first. | Web UI when state visualization actually matters in performance. |
| Direct Anthropic SDK or framework? | Direct SDK. | Always. Frameworks add ceremony, not value, here. |
| Manual clock or Ableton Link? | Manual for Stage 1, Link from Stage 2. | When you have ≥2 sync-capable devices. |
| Cloud Claude or local LLM? | Cloud Claude. | Local models earn their keep at Stages 4–5 for *specific* tasks (patterns, audio analysis). |
| Ableton Live in the loop? | No. | Pure hardware orchestration is the cleaner architecture. |
| Claude Code as the runtime? | No — use it to *build* this. | The runtime is a Python program calling the API directly. |

---

## What you should literally do next

1. Wire Stage 1 (Mac + Force + Pro 3, no Mackie yet, monitors direct from Force).
2. Set up the Python project, run `python orchestrator.py list-ports`, confirm the Force shows up.
3. Run `python orchestrator.py random` — clips should fire on the bar.
4. Run `python orchestrator.py ai` — Claude should make musically sensible decisions every 8 bars.
5. Open Claude Code in the project directory and iterate. Add Pro 3 CC control. Add K-Board listening. Add tool descriptions for what your specific Force projects contain.

Once that's solid, move to Stage 2.
