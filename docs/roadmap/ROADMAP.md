# AI Music Orchestrator — Implementation Roadmap

This is the detailed, batch-by-batch plan to fully implement everything described in
[`PRD.md`](../../PRD.md), [`software-stack-and-starter.md`](../../software-stack-and-starter.md),
and [`wiring-and-setup-guide.md`](../../wiring-and-setup-guide.md).

It is designed to be driven autonomously by `/drive-loop` (inner command
[`drive-roadmap`](../../.claude/commands/drive-roadmap.md)). Status lives in
[`STATE.yaml`](STATE.yaml); the per-iteration log lives in [`JOURNAL.md`](JOURNAL.md).

## How to use

```
# from inside this repo:
/drive-loop                 # defaults to inner command `drive-roadmap`, 25 iterations
```

Each iteration: pick the next actionable batch → implement exactly it → verify with
`pytest` → update docs/state → commit → emit a `ROADMAP_STATE:` sentinel.

## Core constraint: verifying without hardware

A coding agent has no Force, no Pro 3, no CDJs. To keep the loop self-verifying:

1. **All MIDI/CV/Link/DJ-Link I/O sits behind an injectable backend.** A `FakeMidiBackend`
   records messages in memory; tests assert on the bytes. This is Batch B00 and everything
   depends on it.
2. **The Anthropic client is injectable too** (B02), so `MusicAgent.decide` is tested offline
   with canned `tool_use` responses — **no live paid API calls and no hardware are ever
   required to mark a software batch done.**
3. **Things only the human-with-the-rig can confirm** (CC maps track the real synth, CV
   scaling, live tempo-lock within ±0.1 BPM, a transport/mute message actually moves the
   hardware) are NOT blockers.
   The worker implements + mock-tests them, then appends an item to
   `hardware_checklist` in STATE.yaml. They get confirmed in a real studio session, not by
   the loop.

## Gate types

- **`gate: decision`** — a first-class product/architecture choice the loop must not make
  unilaterally (PRD calls several of these out). The worker emits `HUMAN_GATE` with
  copy-pasteable options and stops. Downstream batches depend on the answer.
- **`gate: input`** — an external artifact or fact the loop cannot invent (e.g. a hardware
  MIDI implementation detail). Worker emits `HUMAN_GATE` requesting it. (B40 was such a gate:
  research resolved it by finding the requested Squid SysEx format does not exist publicly, and
  a human reshaped Stage 4 to the documented MIDI surface — see B40 below.)
- Hardware *verification* is never a gate — see above.

## Out of scope (documented non-goals, not batches)

- Multi-user / multi-studio / productization (PRD non-goal).
- LangChain/LangGraph or any agent-framework abstraction (PRD non-goal).
- Ableton Live in the loop (PRD non-goal).
- Local models / DGX Spark inference — explicitly out of scope for Stages 1–3; revisit at
  Stage 4–5 as a separate effort once the cloud loop is proven.

---

## Batches

Status legend in STATE.yaml: `pending` · `in_progress` · `done` · `blocked` (awaiting a gate).
A batch is *actionable* when `status: pending` and every `depends_on` is `done`.

### Phase 0 — Foundation (makes the loop self-verifying)

#### B00 — MIDI backend abstraction + test harness
- **Scope:** Introduce a `MidiBackend` seam: a real `mido`-based output and an in-memory
  `FakeMidiBackend` that records sent `mido.Message`s. Make `ForceController` accept an
  injected backend instead of opening a port directly. Add `pytest` (+ `ruff` already present)
  to dev deps in `pyproject.toml`. Create `tests/`.
- **Acceptance:** `uv run pytest` green with tests asserting: clip note math `36 + 8*track +
  scene`, stop note `100 + track`, CC message shape, and channel 16 (index 15). `list-ports`
  and `random` still importable/runnable against the fake backend in a smoke test.

#### B01 — Config consolidation, model id, prompt caching
- **Scope:** Centralize config (BPM, decision interval, port hint, model) with env overrides.
  Update `MODEL` to the current Claude model id (read the `claude-api` skill / Anthropic docs;
  do not guess). Add `cache_control` prompt caching on the system prompt + tools per the PRD
  cost note.
- **Acceptance:** tests for config resolution; a stubbed-client test confirms the request
  carries the cache_control breakpoint. `depends_on: [B00]`.

#### B02 — Injectable Anthropic client + offline agent test
- **Scope:** Let `MusicAgent` take an injected async client. Provide a fake client returning
  canned `tool_use` blocks.
- **Acceptance:** test that `decide()` parses multiple `tool_use` blocks into the
  `{"tool","input"}` action list; error path (client raises) yields `[]` and the loop skips a
  cycle. `depends_on: [B00]`.

### Phase 1 — Stage 1 completion

#### B10 — Pro 3 parameter control (MIDI CC tools)
- **Scope:** `Pro3Controller` + a `set_pro3_param` tool (CC map: cutoff, resonance, env amount,
  etc. — documented constants). Wire into executor + system prompt.
- **Acceptance:** fake-backend tests assert the right CC#/value/channel. **hardware_checklist:**
  verify CC numbers against the real Pro 3 and CV-In scaling per wiring guide §Stage 1.
  `depends_on: [B00]`.

#### B11 — K-Board listening mode
- **Scope:** MIDI-input listener that captures incoming notes, summarizes recent activity
  (e.g. "held Cm9, sustained pressure"), and adds a rolling `user_input` field to
  `SessionState` fed into `decide()`.
- **Acceptance:** tests feed synthetic MIDI-in events and assert the state summary + that it
  reaches the agent request. **hardware_checklist:** confirm with a real K-Board Pro 4.
  `depends_on: [B00]`.

#### B12 — GATE (decision): K-Board mode strategy
- **gate: decision.** Listening mode ships in B11. Performance mode (passthrough to AI-selected
  synth) and Conductor mode (key-zone → AI gesture) are mutually shaping. Ask which to build
  next and, for conductor, the zone→gesture mapping.
- **Options to present:** (a) Performance mode next; (b) Conductor mode next + zone map;
  (c) Listening-only for now, revisit at Stage 2. `depends_on: [B11]`.
- **Resolved 2026-06-13:** human answered **(a) Performance mode** — K-Board notes pass
  through to an AI-selected/voiced synth while the AI plays the rest of the rig around them.
  Implemented as B13.

#### B13 — K-Board performance mode
- **Scope:** Add a runtime K-Board mode — `listening` | `performance` — defaulting to
  `listening` so B11 behavior is unchanged. In `performance` mode, forward incoming
  note-on / note-off (and pitch-bend / channel-aftertouch, which are cheap) from the K-Board
  input straight to the MIDI **output** of the AI-selected target synth. The forward happens
  inside the K-Board input callback (`KBoardListener._on_message`), NOT on the 8-bar decision
  cycle, so playing stays low-latency. Listening-mode summarization keeps running in parallel:
  the orchestrator still observes what the human played (so the AI can react around them) even
  while passing the notes through. Add a `Pro3Controller` note-output path (currently it only
  emits CC for `set_pro3_param`) on the Pro 3's receive channel. Add an AI tool
  `set_performance_target` whose enum is the MIDI-controllable target synths the AI may route
  the human to — Stage 1 has only `pro3` — so the AI curates which voice the human plays; wire
  it into `execute_action` and the system prompt (the AI picks/voices the target, e.g. opens
  the Pro 3 filter for a lead). Mode + initial target are selectable via config/CLI
  (`ORCH_KBOARD_MODE`, default `listening`; an initial target setting defaulting to `pro3`).
  Stay single-file (the package split is B20).
- **Acceptance:** tests with `FakeMidiInputBackend` + `FakeMidiBackend` assert: in performance
  mode a fed `note_on` / `note_off` is forwarded to the target synth's output on the correct
  channel (and the same for pitch-bend / aftertouch if forwarded); in listening mode the same
  fed events are NOT forwarded (only summarized — B11 behavior intact); `set_performance_target`
  validates the target against the enum and re-routes; switching target re-routes subsequent
  notes to the new synth's output. **hardware_checklist:** confirm K-Board → Pro 3 MIDI note
  routing and that the Pro 3 actually sounds from received MIDI notes — its Stage-1 pitch path
  is CV/Gate from the Force (wiring guide §Stage 1: Force CV/Gate Out 1→Pro 3 CV In 1 pitch,
  Out 2→gate), and the Pro 3 USB-B MIDI port is currently used only for parameter CC, so verify
  which channel/path the passthrough should use (Pro 3 global receive channel = PRO3_CHANNEL /
  ORCH_PRO3_CHANNEL) and that MIDI note-in is enabled rather than only CV/Gate. `depends_on: [B11]`.

### Phase 2 — Stage 2 (multi-source studio)

#### B20 — Split single file into `orchestrator/` package
- **Scope:** Per software-stack layout: `__main__.py`, `clock.py`, `state.py`, `agent.py`,
  `tools.py`, `devices/{force,pro3,kboard}.py`. Behavior identical; CLI unchanged.
- **Acceptance:** all existing tests pass unchanged; `uv run python -m orchestrator list-ports`
  works. `depends_on: [B10, B11, B13]` (the split must also capture the performance-mode code).

#### B21 — GATE (decision): function-shape vs agent-shape fork
- **gate: decision.** PRD §"function shape vs agent shape" says re-evaluate at Stage 2. Present
  the four triggers (setlist awareness, K-Board history reasoning, planning ahead, conductor
  gestures) and ask: stay function-shape, or adopt Claude Agent SDK shape (and on which
  triggers). Agent-shape work is deferred behind this answer.
- `depends_on: [B20]`.

#### B22 — Ableton Link clock (aalink)
- **Scope:** `LinkClock` implementing the same clock interface as `BarClock`, selectable via a
  `--clock link|manual` flag; `aalink` as an optional dependency. Manual stays the default.
- **Acceptance:** clock-interface contract tests (manual path); Link path import-guarded.
  **hardware_checklist:** live test — Force/MPC/Mac agree within ±0.1 BPM (PRD Stage 2 / wiring
  §"verify"). `depends_on: [B20]`.

#### B23 — MPC Live 2 controller + tools
- **Scope:** `MpcController` + clip/sequence-launch tool using the same note-map convention as
  Force. Executor + prompt wiring.
- **Acceptance:** fake-backend tests. **hardware_checklist:** MPC MIDI-map + Link sync.
  `depends_on: [B20]`.

#### B24 — Sequential Pro 2 controller + tools
- **Scope:** `Pro2Controller` (MIDI notes + CC); tool for notes/params.
- **Acceptance:** fake-backend tests. **hardware_checklist:** receive-channel match.
  `depends_on: [B20]`.

#### B25 — Prophet-6 controller + tools
- **Scope:** `Prophet6Controller` (polyphonic notes + CC); chord/pad tool.
- **Acceptance:** fake-backend tests cover multi-note (poly) output. **hardware_checklist:**
  poly mode + receive channel. `depends_on: [B20]`.

#### B26 — Voice-assignment concept
- **Scope:** State field mapping roles (melody/bass/chord/pad) → device, plus an `assign_voice`
  tool and system-prompt guidance so the AI composes across voices.
- **Acceptance:** tests for assignment state + tool. `depends_on: [B23, B24, B25]`.

### Phase 3 — Stage 3 (Volca texture palette)

#### B30 — `play_volca` tool (generic, 9-volca enum)
- **Scope:** `VolcaController` + one parameterized `play_volca` tool (enum of the 9 Volcas →
  MIDI channel map). One tool, not nine (software-stack guidance).
- **Acceptance:** fake-backend tests per-volca channel/note. **hardware_checklist:** channel
  assignments, SQ-1 analog-sync chain. `depends_on: [B26]`.

#### B31 — `set_volca_param` + device quirks
- **Scope:** Param tool encoding documented quirks: Volca FM via NRPN, Volca Beats drums on
  notes 36–47, Volca Sample velocity caveats (wiring §Stage 3).
- **Acceptance:** tests for NRPN encoding + per-device note ranges. `depends_on: [B30]`.

#### B32 — Texture-palette prompt/tool-description pass
- **Scope:** Update tool descriptions + system prompt so Volcas read as short, characterful
  gestures (seasoning), not main material.
- **Acceptance:** snapshot test of prompt/tool text containing the texture guidance.
  `depends_on: [B30]`.

### Phase 4 — Stage 4 (Toraiz Squid)

#### B40 — GATE (input): Squid SysEx implementation chart — RESOLVED via research
- **gate: input. RESOLVED 2026-06-13 via research + human decision; status: done.** The original
  premise (a `write_squid_pattern` serializing a 16-step pattern to a Squid SysEx pattern-dump
  format) was built on a format that **does not exist publicly.** Full-text scans of both primary
  sources — the 177-page Pioneer Toraiz SQUID Operating Instructions and the firmware v1.10
  addendum — return zero "System Exclusive" / "SysEx" / "MIDI Implementation Chart" / manufacturer
  ID. No community reverse-engineering project exists. What the SQUID *does* expose to an external
  MIDI host (documented): **timing clock**, **Start/Stop/Continue transport**, and **Note On/Off
  (+velocity) on a selectable Rec channel for interactive real-time/step recording only** — plus
  CV/Gate, DIN sync, and Pro DJ Link. Its live model is pre-loaded patterns per track that are
  muted/unmuted and pattern-selected (documented front-panel). Programmatic pattern *loading* only
  exists via the closed **SQUID Manager** GUI app (undocumented USB protocol, SMF import/export) —
  an offline/between-sets path, not a live one. **Human decision:** reshape Stage 4 to the real,
  documented MIDI control surface; do NOT keep the SysEx model and do NOT gate on a nonexistent
  chart. B41/B42 below are re-authored accordingly. `depends_on: [B31]`.

#### B41 — Squid controller over documented MIDI
- **Scope:** A `SquidController` driving the SQUID via **documented MIDI only** — no SysEx
  serializer. Two capability groups: (1) **transport** — Start / Stop / Continue, plus optional
  outgoing MIDI clock sync; (2) **arrangement macros** — track **mute/unmute** and **pattern-select**
  (implement the MIDI messages per the most likely documented mapping). This is the AI's live
  arrangement surface over the SQUID's pre-loaded patterns. NO pattern-byte serialization.
- **Acceptance:** `FakeMidiBackend` tests assert the emitted transport messages (Start/Stop/Continue)
  and the mute/unmute + pattern-select messages. **hardware_checklist:** confirm on the real unit
  whether mute/unmute and pattern-change accept *incoming* MIDI (the manual documents them as
  front-panel operations) — if not, fall back to "pre-arrange the patterns by hand; the AI triggers
  sections via transport." `depends_on: [B40]`.

#### B42 — Squid arrangement decision shape
- **Scope:** Tool(s) + system-prompt text so the AI treats the SQUID as a **delegated sequencer it
  ARRANGES**, not one it writes notes into: select pattern N on track T, mute/unmute tracks as a
  macro gesture. The AI no longer generates note patterns for the SQUID; it conducts pre-loaded
  ones. Routes arrangement actions to the B41 controller.
- **Acceptance:** test that an arrangement action (e.g. select-pattern / mute-track) routes to the
  B41 `SquidController`. **Note:** offline SMF import via SQUID Manager (closed GUI, undocumented
  USB protocol) is a possible *future* between-sets path and is explicitly **out of scope** for the
  live loop. `depends_on: [B41]`.

### Phase 5 — Stage 5 (DJ performance rig)

#### B50 — Pro DJ Link listener + state fields
- **Scope:** `python-prodj-link` listener thread (optional dep) updating new `SessionState`
  fields: `cdj_a_track`, `cdj_b_track`, `cdj_a_bpm`, `cdj_b_bpm`, `crossfader_position`.
- **Acceptance:** tests drive a fake link source into state. **hardware_checklist:** `monitor.py`
  shows both CDJs broadcasting; tempo coherence across all three networks ±0.1 BPM.
  `depends_on: [B42]`.

#### B51 — DJ tools
- **Scope:** `set_djm_filter`, `fire_djs_sample`, `load_track_on_cdj` (+ controllers/executor).
- **Acceptance:** fake-backend tests. **hardware_checklist:** DJM CC map, DJS-1000 triggers,
  CDJ load via Rekordbox/HID. `depends_on: [B50]`.

### Phase 6 — Reliability & optional UI

#### B60 — Live failure-mode handling
- **Scope:** Address the PRD open question: on API timeout/error mid-set, fall back gracefully
  (cached prior decision or safe no-op) instead of only skipping; add a watchdog + structured
  logging of the exact state Claude saw (PRD goal: debuggable/inspectable).
- **Acceptance:** tests simulate client timeout/error and assert fallback + that the decision
  input state is logged. `depends_on: [B02]`.

#### B61 — GATE (decision): web UI go/no-go
- **gate: decision.** PRD says "no web UI yet." Ask whether to build the FastAPI + htmx
  dashboard now (triggers: live "what's the AI thinking" view, touch overrides, mute/unmute,
  setlist load). `depends_on: [B26]`.

#### B62 — Web dashboard (only if B61 = yes)
- **Scope:** Small FastAPI server alongside the loop: `/state` (SSE) + `/intent` (override),
  single-file htmx frontend (~300 lines incl. HTML/CSS).
- **Acceptance:** `TestClient` tests for `/state` and `/intent`. `depends_on: [B61]`.

---

## Completion

The roadmap is `COMPLETE` when every non-gate batch is `done`, all `decision`/`input` gates
have been resolved (or explicitly deferred by the human), and the `hardware_checklist` in
STATE.yaml has been handed to the human for in-studio verification. Software completeness ≠
studio-validated; the checklist is the boundary between them.
