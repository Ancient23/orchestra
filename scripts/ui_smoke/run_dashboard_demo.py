"""Animated DEMO launcher for the AI Music Orchestrator dashboard.

Same standalone, hardware-free setup as ``run_dashboard.py`` (imports ONLY the
dependency-free ``orchestrator.state`` / ``orchestrator.web`` modules, NO MIDI,
NO Anthropic, NO real AI loop), but adds a background "conductor" thread that
makes the session move on its own so you can watch the UI live before any
studio exists.

The conductor mimics what ``loop_ai`` + ``execute_action`` would do, with
SCRIPTED moves instead of real Claude calls:

  * the bar counter advances continuously at the set BPM;
  * every few bars it makes a "decision" -- it walks a section/energy arc
    (intro -> verse -> build -> drop -> breakdown -> outro), relaunches Force
    clips appropriate to the new energy, occasionally stops a track, reassigns a
    voice, fires a Volca, plays a Pro 2 / Prophet-6 note, and now and then drops
    in a simulated K-Board "listening" cue -- and records what it did in
    ``last_actions`` so the raw-state pane reads like a live set.

The /intent override buttons still work (the override drainer runs too), so you
can grab the wheel mid-demo; the conductor takes back over on its next decision.

Run it:
    uv run --with uvicorn --with fastapi --with python-multipart \
        python scripts/ui_smoke/run_dashboard_demo.py
then open http://127.0.0.1:8791/ and watch.
"""

from __future__ import annotations

import argparse
import random
import threading
import time

from orchestrator.web import create_app

# Reuse the plain launcher's seed + helpers so there's one source of truth.
from run_dashboard import (
    HOST,
    PORT,
    _override_drainer,
    _port_is_free,
    build_control,
)

from orchestrator.state import SessionControl

# A musically-sensible arc. Some states repeat so they last ~2 decisions
# (~8 bars at the default cadence), per the PRD's "spend 4-8 bars in a state".
ARC: list[tuple[str, str]] = [
    ("intro", "low"),
    ("verse", "low"),
    ("verse", "medium"),
    ("build", "medium"),
    ("build", "high"),
    ("drop", "high"),
    ("drop", "high"),
    ("breakdown", "low"),
    ("verse", "medium"),
    ("build", "medium"),
    ("drop", "high"),
    ("drop", "high"),
    ("outro", "low"),
]

# Simulated K-Board "listening mode" cues (what a human might be playing).
KBOARD_CUES: list[str] = [
    "held Cm9, sustained pressure",
    "stabbed F minor, staccato",
    "rolling arpeggio in A minor",
    "low drone on D, heavy pressure",
    "two-finger 5ths, soft",
    "",  # not playing
    "",
]

VOICE_ROLES = ("melody", "bass", "chord", "pad")
VOICE_DEVICES = ("force", "mpc", "pro3", "pro2", "prophet6")
VOLCAS = ("bass", "drum", "fm", "kick", "keys", "sample", "beats")


def _scenes_for(energy: str) -> list[int]:
    """Scene rows that match an energy level (0-1 sparse ... 6-7 climactic)."""
    return {"low": [0, 1], "medium": [2, 3, 4], "high": [4, 5, 6, 7]}[energy]


def _clips_for(energy: str) -> list[list[int]]:
    """Build a plausible set of active Force clips for an energy level."""
    scenes = _scenes_for(energy)
    clips: list[list[int]] = [[0, random.choice(scenes)]]  # kick (track 0)
    if energy != "low":  # extra percussion
        clips.append([random.choice([1, 2, 3]), random.choice(scenes)])
    clips.append([random.choice([4, 5]), random.choice(scenes)])  # bass/melodic
    if energy in ("medium", "high"):  # chords / lead
        clips.append([random.choice([6, 7]), random.choice(scenes)])
    return clips


def _make_decision(control: SessionControl, step: int) -> None:
    """Apply one scripted ~8-bar decision to the live state (under the lock)."""
    section, energy = ARC[step % len(ARC)]
    actions: list[str] = []

    with control._lock:  # keep the web snapshot consistent
        s = control.state
        prev_section = s.section
        s.section = section
        s.energy = energy
        if section != prev_section:
            actions.append(f"set_section {section} ({energy})")

        s.active_clips = _clips_for(energy)
        for track, scene in s.active_clips:
            actions.append(f"launch_force_clip ({track},{scene})")

        # Occasionally drop an element out -- silence is a tool.
        if random.random() < 0.35:
            stop = random.choice([1, 2, 3])
            s.active_clips = [c for c in s.active_clips if c[0] != stop]
            actions.append(f"stop_force_track {stop}")

        # Occasionally reassign a voice.
        if random.random() < 0.4:
            role = random.choice(VOICE_ROLES)
            device = random.choice(VOICE_DEVICES)
            s.voice_assignments = {**s.voice_assignments, role: device}
            actions.append(f"assign_voice {role} {device}")

        # Texture / melodic flourishes.
        if random.random() < 0.5:
            volca = random.choice(VOLCAS)
            s.volca_last = f"{volca} n{random.randint(36, 60)}"
            actions.append(f"play_volca {volca}")
        if energy != "low" and random.random() < 0.5:
            note = random.randint(40, 76)
            s.pro2_note = note
            actions.append(f"play_pro2_note {note}")
        if energy in ("medium", "high") and random.random() < 0.5:
            root = random.choice([48, 50, 53, 55])
            s.prophet6_notes = [root, root + 3, root + 7]
            actions.append(f"play_prophet6_chord {s.prophet6_notes}")

        # Simulated K-Board listening cue.
        if random.random() < 0.5:
            s.user_input = random.choice(KBOARD_CUES)

        s.bars_since_change = 0
        # Keep the most recent few, newest last (matches the real loop's cap).
        s.last_actions = (s.last_actions + actions)[-6:]


def _conductor(
    control: SessionControl,
    stop: threading.Event,
    bpm: float,
    interval_bars: int,
) -> None:
    """Advance the bar clock and make a decision every ``interval_bars`` bars."""
    beats_per_bar = 4
    start = time.monotonic()
    last_change_bar = 0
    last_decision_bar = -interval_bars  # decide almost immediately on start
    step = 0

    while not stop.is_set():
        elapsed = time.monotonic() - start
        bar = int(elapsed * (bpm / 60) / beats_per_bar)

        with control._lock:
            control.state.bar = bar
            control.state.bpm = bpm
            control.state.bars_since_change = bar - last_change_bar

        if bar - last_decision_bar >= interval_bars:
            last_decision_bar = bar
            last_change_bar = bar
            _make_decision(control, step)
            step += 1

        time.sleep(0.25)


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bpm", type=float, default=124.0)
    parser.add_argument(
        "--interval-bars",
        type=int,
        default=4,
        help="bars between scripted decisions (default 4 ~ 8s at 124 BPM)",
    )
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()

    control = build_control()
    app = create_app(control)

    stop = threading.Event()
    threads = [
        threading.Thread(target=_override_drainer, args=(control, stop), daemon=True),
        threading.Thread(
            target=_conductor,
            args=(control, stop, args.bpm, args.interval_bars),
            daemon=True,
        ),
    ]
    for t in threads:
        t.start()

    if not _port_is_free(HOST, args.port):
        raise SystemExit(f"port {args.port} is already in use on {HOST}")

    print(
        f"[run_dashboard_demo] DEMO mode (animated) at http://{HOST}:{args.port}/  "
        f"-- {args.bpm:g} BPM, decision every {args.interval_bars} bars",
        flush=True,
    )
    try:
        uvicorn.run(app, host=HOST, port=args.port, log_level="warning")
    finally:
        stop.set()


if __name__ == "__main__":
    main()
