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
- commit: e7a64ab
- notes: cursor → B10. Now actionable: B10 (Pro 3 CC tools), B11 (K-Board listening), and B60 (live failure-mode handling — depends_on B02, now satisfied). No hardware_checklist items (B02 is pure software seam). For B60: note that graceful-degradation groundwork exists — decide() already returns [] on error (skip-cycle behavior); B60 adds the fuller fallback (cached prior decision / safe no-op) + watchdog + structured logging of the exact state Claude saw, with tests simulating client timeout/error. B10 touches real Pro 3 CC numbers + CV-In scaling → will add hardware_checklist items.
