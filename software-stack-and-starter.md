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

## Three software tracks

The 5-stage hardware roadmap maps to 3 parallel software tracks. Tracks are picked by protocol and abstraction level, not by gear count.

| Track | Package | Stages | Protocol / abstraction | Latency budget |
|---|---|---|---|---|
| A — studio | `tracks/studio/` | 1, 2, 3 | MIDI clip/note triggers, function shape | <800ms decision cycle |
| B — sequencer | `tracks/sequencer/` | 4 | SysEx pattern dumps, AI thinks in patterns | seconds (offline pattern generation) |
| C — dj | `tracks/dj/` | 5 | Pro DJ Link / Ethernet, event-driven | <50ms reaction to Pro DJ Link events |

**Why this split:**

- **Track A** stages share a MIDI orchestration core (clock, ports, clip/note tools). Best built together.
- **Track B**'s abstraction is fundamentally different: AI composes 16-step patterns, not single clips. Mac stops being on the timing-critical path. Worth prototyping standalone to validate that pattern-level Claude decisions are *better* than clip-level ones.
- **Track C**'s protocol is different (no MIDI), its inputs are different (CDJ events, not the bar clock), and its musical role is different (reactive co-pilot, not autonomous composer). Could ship as a standalone "AI DJ co-pilot" product.

**Software prototyping does not require physical wiring.** Squid SysEx can be validated against a file dump; Pro DJ Link has packet replayers. All three tracks can be developed in parallel once `core/` exists.

---

## Provider abstraction (LLM)

`core/llm/` exposes a `Provider` interface so multiple LLMs can serve different tools.

- **Claude API (default)** — macro decisions every 8 bars. Cloud Opus has the musical taste edge.
- **Local MLX (Mac Studio)** — pattern generation (Track B Squid), audio analysis (Track C spectral features), API-down fallback for live sets.

Per-tool routing: `tools/launch_clip → claude`, `tools/generate_pattern → mlx`. New tools declare their provider; nothing hardcodes `AsyncAnthropic`.

Live sets must work without internet. The provider abstraction enables a graceful degrade — if the Claude API errors out mid-set, the runtime falls back to local inference and the show goes on.

---

## Dev-time vs runtime orchestration

Two systems share a coordinator-and-workers pattern but **not source code**:

- **Dev-time orchestration: Claude Code as-is.** Opus 4.7 drives, spawns subagents in worktrees. No separate Python "dev orchestrator" — Claude Code already provides everything (Task tool, worktree isolation, git integration).
- **Music runtime: a Python program built on Claude Agent SDK.** Same coordinator+worker pattern, but with hardware I/O, bar-locked deadlines, shared `SessionState`, and graceful API-failure paths.

The reuse is in **design vocabulary**, not source. Both systems speak coordinator/worker/tool/state primitives, named consistently. A dev agent reading runtime code recognizes the structure immediately.

---

## Project layout

For Stage 1, the existing single file remains the entry point:

```
orchestra/
├── pyproject.toml
├── orchestrator.py    # legacy single-file (Stage 1 reference)
└── README.md
```

The target shape (introduced as Track A grows past Stage 1) is a monorepo with a shared `core/` package and parallel track packages:

```
orchestra/
├── core/                       # shared (build first, freeze API early)
│   ├── clock.py                # BarClock + aalink
│   ├── state.py                # SessionState + extension protocol
│   ├── agent.py                # MusicAgent base + tool dispatch
│   ├── tools.py                # Tool / ToolGroup abstractions
│   ├── midi.py                 # port discovery, mido helpers
│   └── llm/                    # provider abstraction
│       ├── base.py             # Provider interface (decide() → actions)
│       ├── claude.py           # Claude API (default)
│       └── mlx.py              # Local MLX on Mac Studio (optional)
├── tracks/
│   ├── studio/                 # Track A: Stages 1–3 (Force, MPC, synths, Volcas)
│   ├── sequencer/              # Track B: Stage 4 (Toraiz Squid pattern thinking)
│   └── dj/                     # Track C: Stage 5 (Pro DJ Link)
├── apps/
│   ├── runtime/                # integrated runtime (combines tracks)
│   └── ui/                     # web UI (FastAPI + lightweight frontend)
└── orchestrator.py             # legacy Stage 1 single-file (kept working)
```

`orchestrator.py` stays runnable throughout — it's the canonical Stage 1 reference and the regression check for `core/` extracts.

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

**Stage 4 (+ Squid)** — biggest architectural shift.
- Add SysEx pattern dump tools: `write_squid_pattern(track, notes)`
- The agent now thinks in terms of *patterns* not *notes*. AI generates a 16-step pattern in JSON, orchestrator serializes to Squid SysEx, sends it.
- This is where the Mac stops being on the timing-critical path for individual notes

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

1. **Pattern generation** — small note-level transformer (Anticipatory Music Transformer, or a fine-tuned distilled model). Generates 16-step Volca/Squid patterns in <50ms. Saves Claude API calls for *macro* decisions, lets local model handle *micro* sequencing. Pairs perfectly with Stage 4's Squid integration.
2. **Audio analysis** — running BPM detection, key detection, spectral features on the DJM USB audio stream. Gives the orchestrator richer context to feed Claude ("the current track is in F minor at 124 BPM with high spectral energy in the 80-200 Hz range"). Pure inference, no generation.
3. **Local LLM as fallback** — if the API is down or you're playing somewhere without internet, a quantized Llama or DeepSeek can run the macro-decision loop. Quality drop is real but the show goes on.

DGX Spark's 128GB unified memory means you can run all three simultaneously. But none are needed for Stage 1–2.

---

## Decision-tree summary

| Question | Answer | When |
|---|---|---|
| Build code now or wait for hardware? | Build now. | Stage 1 only needs 3 devices. |
| CLI or web UI? | CLI first; web UI from `core/` extract onward. | Web UI is FastAPI + lightweight frontend; serves laptop + iPad-on-stage. |
| Direct Anthropic SDK or framework? | Direct SDK at Stage 1; **Claude Agent SDK** for the music runtime. | Agent SDK gives coordinator/subagent/tool primitives that mirror Claude Code's pattern. |
| Manual clock or Ableton Link? | Manual for Stage 1, Link from Stage 2. | When you have ≥2 sync-capable devices. |
| Cloud Claude or local LLM? | Provider abstraction; default Claude, local optional. | Local for low-latency micro tasks (Track B patterns, Track C audio) and live-set fallback. |
| Ableton Live in the loop? | No. | Pure hardware orchestration is the cleaner architecture. |
| Claude Code as the runtime? | No — Claude Code orchestrates *dev work*; runtime is a Python program. | Dev orchestration uses Claude Code's Task + worktree primitives directly. |
| Serial 5 stages or parallel 3 tracks? | 3 tracks (studio / sequencer / dj). | Tracks B and C are protocol-different and prototypable independently. |

---

## What you should literally do next

1. Wire Stage 1 (Mac + Force + Pro 3, no Mackie yet, monitors direct from Force).
2. Set up the Python project, run `python orchestrator.py list-ports`, confirm the Force shows up.
3. Run `python orchestrator.py random` — clips should fire on the bar.
4. Run `python orchestrator.py ai` — Claude should make musically sensible decisions every 8 bars.
5. Open Claude Code in the project directory and iterate. Add Pro 3 CC control. Add K-Board listening. Add tool descriptions for what your specific Force projects contain.

Once that's solid, move to Stage 2.
