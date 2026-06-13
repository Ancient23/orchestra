# orchestra

AI music orchestrator that drives hardware DJ/synth gear via MIDI and CV. Claude makes musical decisions every 8 bars and translates them into clip launches, track stops, and parameter changes on an Akai Force live-arrangement matrix. Stage 1 targets Mac + Akai Force + Sequential Pro 3 + K-Board Pro 4, with a roadmap through MPC, Volcas, Toraiz Squid, and a full Pro DJ Link rig.

## Run

```bash
uv run python -m orchestrator list-ports   # show available MIDI devices
uv run python -m orchestrator random       # random clip launches (no AI)
uv run python -m orchestrator ai           # Claude-driven decisions
```

## Setup

```bash
uv sync                                    # install deps
cp .env.example .env                       # then edit .env with your real key
set -a && source .env && set +a            # load it into the shell
```

The `ai` command requires `ANTHROPIC_API_KEY` in the environment. The other two commands don't need it.

## Force MIDI mapping requirements

On the Akai Force, MIDI Learn must map clip slots to Note On messages on **MIDI channel 16** (0-indexed: 15). Layout:

- Clip slots: note `36 + 8*track + scene` for `track` in `0..7`, `scene` in `0..7`. So note 36 = (track 0, scene 0), note 37 = (0, 1), note 44 = (1, 0), etc.
- Track stops: notes 100–107 (one per track).

Track convention used by the system prompt:

- Tracks 0–3: rhythm / percussion
- Tracks 4–5: bass and melodic
- Tracks 6–7: chords, pads, leads

Within each track, scenes 0–1 are sparse, 2–3 medium, 4–5 full, 6–7 climactic.

If the Force shows up under a name that doesn't contain "Force", set `ORCH_FORCE_PORT_HINT` in the environment (or edit `FORCE_PORT_HINT` in `orchestrator/config.py`; substring match, case-insensitive).

## Hardware wiring

See [wiring-and-setup-guide.md](wiring-and-setup-guide.md) for the five-stage hardware buildout, and [software-stack-and-starter.md](software-stack-and-starter.md) for architecture rationale.
