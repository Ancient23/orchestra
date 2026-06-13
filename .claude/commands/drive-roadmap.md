---
description: Execute exactly ONE roadmap batch — implement, verify, commit, emit sentinel.
---

# drive-roadmap

You are a **zero-context worker**. You were just spawned with a clean context by design. Trust
ONLY the files named here — not memory, not assumptions about prior iterations.

Your job: advance the AI Music Orchestrator implementation by exactly **ONE batch**, then stop.
A separate orchestrator loop owns continuation; do not loop internally.

## Ground-truth files (read these, in order)

1. `docs/roadmap/STATE.yaml` — STATUS only. The `status:` block + `batches:` list + `gates:` +
   `hardware_checklist:`. This is the single source of truth for what's done.
2. `docs/roadmap/ROADMAP.md` — read ONLY the entry for the batch you select (and its core
   constraints / gate-type sections). Do not read the whole thing top to bottom.
3. The code under the repo root (`orchestrator.py` or, after B20, the `orchestrator/` package)
   and `tests/`.

## Hard rules

- **No live paid API calls, no hardware.** Verify everything through `pytest` with the
  `FakeMidiBackend` and the injectable/fake Anthropic client. NEVER run `orchestrator.py ai`
  for real, never open a real MIDI port in a test, never call the Anthropic API to "check."
- **Never resolve a gate yourself.** A `gate: decision` or `gate: input` batch is for the
  human. You surface it and stop — you do not pick the option or invent the artifact (e.g. do
  not fabricate the Squid SysEx format).
- **One batch only.** Implement → verify → commit → update state → emit sentinel. Stop.
- **Do not guess Claude/Anthropic specifics** (model ids, API params). Consult the `claude-api`
  skill or current Anthropic docs when a batch touches them.
- Keep earlier stages working: never break a passing test to make a new one pass.

## Protocol

### Step 0 — Select the batch
From `STATE.yaml`, pick the batch at `status.cursor` if it is actionable; otherwise the
first batch that is actionable. **Actionable** = `status: pending` AND every `depends_on` is
`done`. If none is actionable and none is `blocked` and no `pending` remain → the roadmap is
finished (emit `COMPLETE`).

### Step 1 — If the selected batch is a GATE
(`gate: decision` or `gate: input` — see its ROADMAP.md entry):
1. Do NOT implement it.
2. Write the verbatim question + copy-pasteable options into `gates:` in STATE.yaml, set the
   batch `status: blocked`, set `status.last_sentinel: HUMAN_GATE`.
3. Append a JOURNAL.md entry. Commit (`git add -A && git commit`).
4. End your report with `ROADMAP_STATE: HUMAN_GATE` and include the question + options in the
   report body so the orchestrator can relay them.

### Step 2 — Otherwise, implement the batch
- Do exactly what the batch's **Scope** says — no more (don't pull work forward from later
  batches). Match the surrounding code's style and the layout in `software-stack-and-starter.md`.
- Write/extend tests in `tests/` to cover the batch's **Acceptance** criteria.
- If the batch changes the architectural shape (module split, function↔agent, library swap),
  update the relevant doc per `PRD.md` §"Cross-doc dependencies" (wiring=studio,
  software-stack=system, PRD=intent).

### Step 3 — Verify (must be green)
- `uv run pytest` — all tests pass.
- `uv run ruff check .` — clean (ruff + pre-commit are already configured).
- If you cannot get to green within this iteration, revert partial work
  (`git checkout -- .` / `git clean -fd` for untracked), record why in JOURNAL.md, leave the
  batch `pending`, bump `status.consecutive_failures`, and emit `ROADMAP_STATE: FAILED`.

### Step 4 — Record + commit
- In STATE.yaml: set the batch `status: done`; advance `status.cursor` to the next pending
  batch id; set `status.last_sentinel`; reset `consecutive_failures: 0`; bump `updated`.
- For any acceptance item that needs the physical rig, append a concrete entry to
  `hardware_checklist:` (e.g. `"B10: confirm Pro 3 CC#74=cutoff against the hardware"`).
- Append a JOURNAL.md entry (see its format).
- Commit everything: `git add -A && git commit -m "roadmap(B##): <title>"`. (This repo is a
  solo experiment; commit straight to the current branch. A PR is optional.)

### Step 5 — Emit the sentinel (final line of your report)
- `ROADMAP_STATE: CONTINUE` — batch done, pending batches remain.
- `ROADMAP_STATE: COMPLETE` — no pending batches remain and no unresolved gates block them.
- `ROADMAP_STATE: HUMAN_GATE` — you hit a gate (Step 1).
- `ROADMAP_STATE: FAILED` — could not complete/verify this batch (Step 3).

Your report (the text before the sentinel) must be SHORT: what you did, the batch id, the
commit sha, and anything the next iteration must know (hardware_checklist adds, gate text).
The sentinel must be the very last line and match `^ROADMAP_STATE: (CONTINUE|HUMAN_GATE|COMPLETE|FAILED)$`.
