"""`python -m orchestrator` entry point.

The typer app and its commands live in `orchestrator.main` (a regular module so
they can be re-exported by the package without the `__main__` import hazard);
this module just invokes it.

    python -m orchestrator list-ports      # show available MIDI devices
    python -m orchestrator random          # random clip launches (no AI)
    python -m orchestrator ai              # Claude-driven decisions
"""

from .main import app

if __name__ == "__main__":
    app()
