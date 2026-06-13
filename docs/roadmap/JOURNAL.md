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
