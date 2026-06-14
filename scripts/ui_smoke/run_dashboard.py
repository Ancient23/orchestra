"""Standalone launcher for the AI Music Orchestrator dashboard (UI smoke test).

NO MIDI, NO Anthropic, NO real AI loop. We import ONLY the dependency-free /
import-guarded modules:

    orchestrator.state  -> SessionState, SessionControl
    orchestrator.web    -> create_app

and serve the FastAPI app with uvicorn on 127.0.0.1:8791. We deliberately do
NOT import orchestrator.main / orchestrator.agent (those pull in anthropic +
mido and would need hardware / an API key).

Because POST /intent is ENQUEUE-ONLY for section/energy (it appends onto
control._pending and only mutates the live SessionState when the orchestrator
loop calls control.apply_overrides() each cycle), a clicked section/energy
override would otherwise NEVER reach /state.json or the SSE stream with no loop
running. So we start a tiny background daemon thread that mimics loop_ai: it
calls control.apply_overrides() ~5x/sec, draining the queue into the live
state. (mute/unmute flip control._muted immediately and need no drainer.)
"""

import socket
import threading
import time

from orchestrator.state import SessionControl, SessionState
from orchestrator.web import create_app

HOST = "127.0.0.1"
PORT = 8791


def build_control() -> SessionControl:
    """Seed a realistic live SessionState so the dashboard has content."""
    state = SessionState(
        bpm=124.0,
        bar=8,
        bars_since_change=8,
        section="verse",  # one of config.SECTIONS
        energy="low",  # one of config.ENERGIES
        active_clips=[[0, 1], [2, 0], [3, 2]],  # [track, scene] pairs
        voice_assignments={
            "melody": "pro2",
            "bass": "pro3",
            "chord": "prophet6",
            "pad": "prophet6",
        },
        last_actions=["set_section verse", "assign_voice bass pro3"],
    )
    return SessionControl(state)


def _override_drainer(
    control: SessionControl, stop: threading.Event, interval_s: float = 0.2
) -> None:
    """Mimic loop_ai: drain control._pending and apply to control.state.

    apply_overrides() is thread-safe (it takes control._lock), so a plain
    daemon thread is safe regardless of which event loop uvicorn runs.
    ~5x/sec (interval_s=0.2) is plenty fast for a clicked override to land
    before the next 1.0s SSE tick.
    """
    while not stop.is_set():
        control.apply_overrides()
        time.sleep(interval_s)


def _port_is_free(host: str, port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def main() -> None:
    import uvicorn

    control = build_control()
    app = create_app(control)

    # Start the override drainer BEFORE serving so the very first clicked
    # section/energy override is observable.
    stop = threading.Event()
    drainer = threading.Thread(
        target=_override_drainer, args=(control, stop), daemon=True
    )
    drainer.start()

    if not _port_is_free(HOST, PORT):
        raise SystemExit(f"port {PORT} is already in use on {HOST}")

    print(f"[run_dashboard] serving dashboard at http://{HOST}:{PORT}/", flush=True)
    try:
        uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
    finally:
        stop.set()


if __name__ == "__main__":
    main()
