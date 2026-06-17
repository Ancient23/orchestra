# CLAUDE.md

Orientation for AI agents working in this repo (auto-loaded by Claude Code). Read
`docs/roadmap/STATE.yaml` next for live status.

## What this is

AI Music Orchestrator — a Python program where Claude is the musical brain of a hardware
studio: every 8 bars it sends session state to Claude and translates the returned actions into
MIDI/CV that drive an Akai Force, Sequential synths, Korg Volcas, a Toraiz Squid, and a Pioneer
Pro DJ Link rig. One person, one studio — an experiment, not a product (see `PRD.md`).

## Status (2026-06-16)

- Software **complete through all 5 hardware stages**: 25 roadmap batches (B00–B51),
  code-reviewed + fixed, **501 tests passing**. All on `main` (origin: github.com/Ancient23/orchestra).
- Everything is **mock-verified** (a `FakeMidiBackend` + an injectable Anthropic client). Real
  hardware is **unverified**.
- **Current focus: Stage-1 HARDWARE bring-up — not more software.** The studio isn't wired yet.

## Next step — hardware bring-up

Stage-1 gear: Mac + Akai Force + Sequential Pro 3 + K-Board Pro 4. Run order:

```bash
uv run python -m orchestrator list-ports   # confirm the Force (+ Pro 3, K-Board) appear
uv run python -m orchestrator random       # clips fire on the bar — validates MIDI out + Force mapping
uv run python -m orchestrator ai           # Claude decides every 8 bars (needs ANTHROPIC_API_KEY)
uv run python -m orchestrator ai --web     # + live dashboard at http://127.0.0.1:8791
```

- `uv sync` for deps. Set `ANTHROPIC_API_KEY` (e.g. `.env` then `set -a && source .env && set +a`).
- **CRITICAL:** on the Force, MIDI-Learn clip slots to **Note On channel 16**, note
  `36 + 8*track + scene`; track stops `100–107`. Wrong mapping → no clips fire. If the Force's
  MIDI port name doesn't contain "Force", set `ORCH_FORCE_PORT_HINT`.
- The real remaining work is the **29-item `hardware_checklist` in `docs/roadmap/STATE.yaml`**
  (CC numbers, CV scaling, channels, Link/Pro-DJ-Link tempo coherence, etc.) — verified
  in-studio, not by tests. The user wants help live: mapping ports, debugging, tuning the CC map
  + system prompt to their actual gear.

## Architecture

- The engine is a **local, API-first core**. It owns all hardware I/O (mido + python-rtmidi for
  MIDI/CV, aalink for Ableton Link, python-prodj-link for Pro DJ Link) and **must run on the
  machine wired to the gear** — it **cannot be cloud-deployed** (a datacenter has no wire to the
  rig; Vercel's serverless model also can't host a long-running loop + SSE).
- Package `orchestrator/`: `main.py` (Typer CLI), `agent.py` (decide loop + the `execute_action`
  handler registry with per-tool guards), `clock.py` (manual + optional aalink), `state.py`
  (`SessionState` + `SessionControl`), `config.py` (all `ORCH_*` env knobs, validated),
  `midi.py` (the backend seam: real + `FakeMidiBackend`), `tools.py` (Claude tool defs + system
  prompt), `devices/*` (one controller per device), `web.py`/`web_skins.py`/`web_wiring.py` (the
  dashboard).
- Dashboard (`ai --web`, port 8791): **two switchable skins** — HUD (default) + Console — via
  `?skin=` / `ORCH_SKIN` + a header switcher; rich live visuals (8×8 clip grid, section arc,
  voice strips, energy meter). **`/wiring`** is a Reason-style flip rack (front faceplates ↔ back
  patchbay; 32 devices / 74 cables; color-coded by signal; **hybrid status** = USB/DIN-MIDI
  auto-detected + every other cable click-to-toggle and persisted, a real wiring tracker).
  Hardware-free animated demo: `uv run --with uvicorn --with fastapi --with python-multipart
  python scripts/ui_smoke/run_dashboard_demo.py`.
- Clients consume the local HTTP contract: `GET /state` (SSE), `/state.json`, `POST /intent`
  (overrides: section/energy/mute), `GET /wiring` + `/wiring.json`. **`/intent` has no auth** —
  add a token before any tunnel/public exposure. Future iPad/Apple-Vision-Pro surfaces would be
  additional **clients** of this API, never the engine.

## Decisions to respect

- **Function shape** (one Anthropic `messages.create` per 8-bar cycle), **not** the Agent SDK,
  until a concrete PRD trigger genuinely hits (PRD §"function shape vs agent shape").
- **No native app right now.** A Swift macOS app was scaffolded then **reverted**; if a launcher
  is wanted later, go **Python-native (rumps + pywebview), not Swift**. App polish waits until
  the engine drives real hardware — the dashboards run fine off the CLI (`ai --web`).
- **Toraiz Squid has no public SysEx pattern-write format** (verified vs. the manual) — Stage 4
  drives it via documented MIDI (transport + track mute/unmute + pattern-select). Don't invent a
  Squid SysEx serializer.
- K-Board: **performance mode** chosen (human notes → an AI-selected synth); conductor mode
  deferred to Stage 2.

## Conventions

- Work on `main` (solo repo); **commit AND push** to origin as each unit lands. Never force-push.
- Verify with `uv run pytest -q` (mock backends — no hardware/API key needed) + `uv run ruff check .`.

## Ground truth (read these, don't guess)

- `docs/roadmap/STATE.yaml` — status, resolved gates, the `hardware_checklist`.
- `docs/roadmap/JOURNAL.md` — per-iteration build log · `docs/roadmap/ROADMAP.md` — batch specs.
- `docs/roadmap/CODE_REVIEW.md` — the multi-agent review + the fixes applied.
- `PRD.md` (intent) · `wiring-and-setup-guide.md` (studio cabling, per stage) ·
  `software-stack-and-starter.md` (architecture rationale).
- The build was driven by `/drive-loop` over `.claude/commands/drive-roadmap.md` (committed, so it
  travels with the repo — a fresh agent can resume the loop).
