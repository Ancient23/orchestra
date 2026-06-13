# Roadmap Journal

Append-only. One entry per `/drive-loop` iteration, newest at the bottom. Keep each entry to a
few lines — durable detail lives in git history and STATE.yaml, not here.

Format:
```
## <batch-id> — <title>  (<sentinel>)
- date: YYYY-MM-DD
- did: one line
- verified: how (e.g. `uv run pytest` 12 passed)
- commit: <sha>
- notes: anything the next iteration must know (hardware_checklist adds, gate raised, etc.)
```

---

<!-- entries below this line -->

## B00 — MIDI backend abstraction + test harness  (CONTINUE)
- date: 2026-06-13
- did: added MidiBackend Protocol + MidoBackend (real) + FakeMidiBackend (in-memory); ForceController now takes an injected backend; pytest added to dev deps; created tests/.
- verified: `uv run pytest` 20 passed; `uv run ruff check .` clean. No real port opened, no API called.
- commit: 7095bbe
- notes: cursor → B01. B01/B02/B10/B11 are now all actionable (depend only on B00). No hardware_checklist items (B00 fully mock-verifiable). B01 touches the Claude model id — consult the claude-api skill before changing MODEL.

## B01 — Config consolidation, model id, prompt caching  (CONTINUE)
- date: 2026-06-13
- did: added a `Config` dataclass with `Config.from_env()` (ORCH_MODEL / ORCH_DECISION_INTERVAL_BARS / ORCH_BPM / ORCH_FORCE_PORT_HINT overrides), wired it through cmd_random/cmd_ai/loop_ai; updated MODEL claude-opus-4-7 → claude-opus-4-8 (per claude-api skill); added a cache_control ephemeral breakpoint on the system block in MusicAgent.decide (system is now a typed list → caches tools+system, render order tools→system→messages). MusicAgent now takes an optional Config.
- verified: `uv run pytest` 29 passed; `uv run ruff check .` clean. cache_control shape asserted via a recording-stub client (no API key, no network); model id and Config resolution covered by unit tests.
- commit: 4a24e08
- notes: cursor → B02. B02/B10/B11 remain actionable. No hardware_checklist items (B01 is config/model/caching, fully mock-verifiable). B02 will make the Anthropic client injectable on MusicAgent's constructor — the B01 cache_control test currently injects by replacing `agent.client` after construction; B02 can switch it to constructor injection. The cached prefix is tools+system; keep per-cycle state in the user turn (a test guards this).

## B02 — Injectable Anthropic client + offline agent test  (CONTINUE)
- date: 2026-06-13
- did: `MusicAgent.__init__` now takes an optional injected `client` (defaults to None; a real `AsyncAnthropic()` is built lazily in `decide()` only when no client was injected, so construction needs no API key). `decide()` now wraps the `messages.create` call in try/except → returns `[]` on any client error so a failed decision skips the cycle instead of crashing the set. Added tests/test_agent.py (fake client returning canned tool_use blocks): multi-block parsing into {"tool","input"}, non-tool_use blocks ignored, error path → [], and loop_ai sends no MIDI when every decide() errors. Switched the B01 cache_control test from post-hoc `agent.client = stub` to constructor injection.
- verified: `uv run pytest` 37 passed (8 new); `uv run ruff check .` clean. No API key, no network, no MIDI port (FakeMidiBackend + fake/raising clients).
- commit: 74e0f82
- notes: cursor → B10. Now actionable: B10 (Pro 3 CC tools), B11 (K-Board listening), and B60 (live failure-mode handling — depends_on B02, now satisfied). No hardware_checklist items (B02 is pure software seam). For B60: note that graceful-degradation groundwork exists — decide() already returns [] on error (skip-cycle behavior); B60 adds the fuller fallback (cached prior decision / safe no-op) + watchdog + structured logging of the exact state Claude saw, with tests simulating client timeout/error. B10 touches real Pro 3 CC numbers + CV-In scaling → will add hardware_checklist items.

## B10 — Pro 3 parameter control (MIDI CC tools)  (CONTINUE)
- date: 2026-06-13
- did: added a `PRO3_CC` map (cutoff=74, resonance=71, env_amount=47, attack=73, decay=75, release=72, lfo_rate=76, lfo_amount=77 — documented defaults), `Pro3Controller.set_param(param, value)` that emits a control_change on the Pro 3's receive channel (validates known param + 0–127 range), and a `set_pro3_param` tool whose `param` enum is derived from PRO3_CC. Wired into the executor (`execute_action` gained an optional `pro3` arg; degrades to a warning + no MIDI if no Pro 3 connected), into `loop_ai`/`cmd_ai` (Pro 3 opened on its own USB port via ORCH_PRO3_PORT_HINT, optional — AI mode runs Force-only if absent), and into the system prompt (timbre-gesture guidance). Added Config fields pro3_port_hint/pro3_channel with ORCH_PRO3_PORT_HINT / ORCH_PRO3_CHANNEL overrides. Stayed in single-file orchestrator.py (package split is B20). Added tests/test_pro3.py.
- verified: `uv run pytest` 48 passed (11 new); `uv run ruff check .` clean. CC#/value/channel asserted on FakeMidiBackend bytes; no real port, no API call.
- notes: cursor → B11. B11 (K-Board listening) and B60 (live failure-mode) remain actionable; B20 still needs B11 done. Appended 4 hardware_checklist items (confirm each CC# vs real Pro 3 — several Pro 3 params may be NRPN-only and need an NRPN path; confirm receive channel, port-name hint, and CV-In scaling per wiring guide §Stage 1). CC numbers are best-guess defaults — DO NOT treat as verified.

## B11 — K-Board listening mode  (CONTINUE)
- date: 2026-06-13
- did: added a MIDI *input* backend seam mirroring the output one — `MidiInputBackend` Protocol, `MidoInputBackend` (wraps a real mido input port, callback-based), and `FakeMidiInputBackend` (tests push SYNTHETIC events via `.feed(msg)`, no port opened). Added `KBoardListener` (listening mode only): subscribes to the input backend, tracks currently-held notes + peak pressure (channel aftertouch / polytouch) under a lock for cross-thread safety, and renders a one-line `summary()` like "holding Cmin9, heavy sustained pressure" / "just played C". Helpers `note_name()` (middle C = C4) and `describe_chord()` (small octave-agnostic shape table → maj/min/7/9/sus/dim/aug, falls back to a slash-joined pitch list). Added `user_input: str` field to `SessionState` (serialized into decide() via to_json). Wired into `loop_ai` (copies `kboard.summary()` into `state.user_input` before each decision, then `kboard.clear()` to start a fresh window) and `cmd_ai` (K-Board opened optionally on its own input port via ORCH_KBOARD_PORT_HINT; absent → AI just leads with empty user_input). Added system-prompt guidance to respond in kind to the human. Added Config field `kboard_port_hint`. Stayed single-file (package split is B20). Did NOT build performance/conductor modes — those are gate B12. Added tests/test_kboard.py (15 tests).
- verified: `uv run pytest` 63 passed (15 new); `uv run ruff check .` clean. Synthetic MIDI-in events only (FakeMidiInputBackend) — no real input port opened; the loop_ai end-to-end test uses a recording-stub client (no API key/network) and BarClock(bpm=100000.0) so sync yields. Asserts the summary text AND that it lands in the request decide() builds.
- commit: 1b08ef5
- notes: cursor → B12, which is GATE(decision): K-Board mode strategy — depends_on [B11], now satisfied, so the NEXT iteration hits a human gate (performance vs conductor vs listening-only + zone map). Do NOT resolve it. B60 (live failure-mode) also remains actionable (depends_on B02). B20 (package split) now has both deps (B10, B11) done but its cursor comes after the B12 gate ordering. Appended 3 B11 hardware_checklist items (K-Board port-name hint; aftertouch/polytouch pressure thresholds 40/90 to calibrate; MPE per-note-channel pooling + extend _CHORD_SHAPES if real voicings come back as raw note lists). Listener pools all channels into one chord (channel-agnostic) — intentional for listening mode.

## B12 — GATE(decision): K-Board mode strategy  (HUMAN_GATE)
- date: 2026-06-13
- did: raised the decision gate (no implementation, per the gate contract). Wrote the verbatim, copy-pasteable question + 3 options into STATE.yaml `gates:` — (a) performance mode, (b) conductor mode + REQUIRED key-zone→gesture mapping, (c) listening-only/revisit at Stage 2. Question is self-contained (recaps the B11 listening-mode foundation: K-Board is input-only, B11 already feeds a NL summary into SessionState.user_input as a cue the AI responds to in kind).
- verified: n/a — gate batch, no code changed. (Did not run pytest; nothing to implement or verify.)
- commit: (this commit)
- notes: B12 status → blocked; status.last_sentinel → HUMAN_GATE; cursor STAYS at B12 (do NOT advance until the human answers). The loop is now blocked on a human answer. When answered: record the choice, flip B12 → done, advance cursor to B20 (the next pending non-gate batch). If the human picks (b), the key-zone→gesture mapping they provide is a required input for implementing conductor mode downstream — capture it before building. No hardware_checklist adds (decision gate).

## B12 — GATE(decision): K-Board mode strategy resolved + B13 authored  (CONTINUE)
- date: 2026-06-13
- did: human ANSWERED the B12 gate → (a) Performance mode (K-Board notes pass through to an AI-selected/voiced synth — Stage 1: the Pro 3 — while the AI orchestrates the rest of the rig around them). Recorded the answer on the B12 `gates:` entry (status: resolved, answered, decision, answer text — kept the full question/options for the audit trail), flipped B12 status → done, dropped it from the active-blocking set. Authored new implementation batch B13 "K-Board performance mode" (depends_on [B11]) in ROADMAP.md (full Scope + Acceptance after B12 in Phase 1) and STATE.yaml. Updated B20 depends_on → [B10, B11, B13] in both docs (the package split must also capture the performance-mode code). No implementation code this iteration (bookkeeping only).
- verified: `uv run pytest` (no code changed → still green); STATE.yaml + ROADMAP.md internally consistent (valid YAML, every depends_on id exists).
- commit: (this commit)
- notes: cursor → B13; last_sentinel → CONTINUE; consecutive_failures reset 0. NEXT iteration implements B13: add a runtime `listening`|`performance` K-Board mode (default `listening`, preserves B11); in performance mode forward note_on/note_off (+pitch-bend/aftertouch) from the K-Board input callback (NOT the 8-bar cycle, low-latency) to the AI-selected target synth's MIDI output; add a Pro3Controller note-output path (today it only emits CC); add a `set_performance_target` tool (Stage-1 enum: `pro3` only) wired into executor + system prompt; mode/target via ORCH_KBOARD_MODE config/CLI; listening summarization keeps running in parallel. B13 carries a hardware_checklist item to add when implemented: confirm K-Board→Pro 3 MIDI note routing — the Pro 3's Stage-1 pitch path is CV/Gate from the Force and its USB MIDI port is currently CC-only, so verify the Pro 3 sounds from received MIDI notes and on which channel/path the passthrough should use.

## B13 — K-Board performance mode  (CONTINUE)
- date: 2026-06-13
- did: implemented the B12 (a) decision. Added a runtime K-Board mode (`listening` | `performance`, default `listening` so B11 is byte-for-byte unchanged). In performance mode `KBoardListener._on_message` now forwards the human's notes straight through to an AI-selected target synth's MIDI OUTPUT — re-channeled onto the target's receive channel — directly inside the input callback (NOT the 8-bar cycle) for low latency; the B11 summarization keeps running in parallel (both paths run on every event). Added `Pro3Controller.forward(message)` (the Pro 3 previously emitted CC only) which re-stamps the channel and passes only note_on/note_off/pitchwheel/aftertouch (FORWARDED_TYPES); polytouch/CC are dropped. Listener gained `targets` (name→controller map), `target`/`set_target(name)` (validates against the configured targets, re-routes subsequent notes), and `set_mode(mode)`. Added the `set_performance_target` AI tool (Stage-1 enum: `pro3` only), wired into `execute_action` (new optional `kboard` arg → re-routes the listener + echoes into `state.performance_target`; degrades to recording intent when no K-Board) and into the system prompt. Added `SessionState.performance_target` (serialized so the AI sees current routing). Added Config fields `kboard_mode` / `performance_target` with `ORCH_KBOARD_MODE` / `ORCH_PERFORMANCE_TARGET` overrides + `__post_init__` validation. `cmd_ai` builds the listener with the configured mode/target and a `{"pro3": pro3}` targets map (only if the Pro 3 opened). Stayed single-file (split is B20). Updated software-stack doc (Stage 1 now lists performance mode) and the PRD open-question (K-Board modes resolved).
- verified: `uv run pytest` 83 passed (20 new in tests/test_performance.py); `uv run ruff check .` clean. Forwarding asserted on FakeMidiBackend output bytes (correct type/note/velocity/channel, re-channeled off a non-zero K-Board source channel); listening mode asserted to forward NOTHING (B11 intact) while still summarizing; set_target/set_mode validation + re-routing; tool registered with matching enum; config overrides + validation; end-to-end via loop_ai (FakeMidiInputBackend + recording-stub client, BarClock 100000 BPM) asserts notes both forwarded AND summarized into the agent request. No real port, no API call.
- commit: (this commit)
- notes: cursor → B20; last_sentinel → CONTINUE; consecutive_failures 0. With B13 done, B20 (split single file into orchestrator/ package — depends_on [B10, B11, B13]) is now actionable AND so is B60 (live failure-mode — depends_on [B02]). Roadmap order puts B20 next; the package split MUST capture the performance-mode code (Pro3Controller.forward, KBoardListener modes/targets, set_performance_target tool + executor wiring, the new Config fields). Appended 3 B13 hardware_checklist items (NOT blockers): confirm the Pro 3 actually SOUNDS from received USB-MIDI notes — its Stage-1 pitch path is CV/Gate from the Force and the USB port was CC-only, so verify MIDI note-in is enabled and which channel the passthrough should use; confirm polytouch is intentionally dropped (extend FORWARDED_TYPES if MPE-into-Pro 3 matters); confirm collapsing MPE multi-channel to one channel is fine for the mono Pro 3.
