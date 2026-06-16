"""CLI command definitions (the typer app).

`__main__.py` is the `python -m orchestrator` entry point and simply invokes the
`app` defined here; the script entry in pyproject.toml points at `app` too. The
commands live in this regular module (not `__main__.py`) so they can be imported
and re-exported by the package `__init__` without the `__main__` import hazard.

Run modes:
    python -m orchestrator list-ports      # show available MIDI devices
    python -m orchestrator random          # random clip launches (no AI)
    python -m orchestrator ai              # Claude-driven decisions

Setup:
    pip install anthropic mido python-rtmidi typer
    export ANTHROPIC_API_KEY=sk-ant-...

On the Force, MIDI Learn must map clip slots to Note On messages on channel 16
(0-indexed: 15), starting at note 36 = (track 0, scene 0), incrementing by 1
across scenes, by 8 across tracks. Track stops mapped to notes 100-107.
"""

import asyncio
import os
import threading

import mido
import typer

from .agent import Controllers, MusicAgent, loop_ai, loop_random
from .clock import make_clock
from .config import Config
from .devices.dj import CdjController, DjmController, DjsController
from .devices.force import ForceController
from .devices.kboard import KBoardListener
from .devices.mpc import MpcController
from .devices.pro2 import Pro2Controller
from .devices.pro3 import Pro3Controller
from .devices.prophet6 import Prophet6Controller
from .devices.squid import SquidController
from .devices.volca import VolcaController
from .midi import MidoBackend, MidoInputBackend
from .state import SessionState

app = typer.Typer(no_args_is_help=True)


@app.command(name="list-ports")
def cmd_list_ports():
    """Print available MIDI ports."""
    print("MIDI Output ports:")
    for name in mido.get_output_names():
        print(f"  - {name}")
    print("\nMIDI Input ports:")
    for name in mido.get_input_names():
        print(f"  - {name}")


@app.command(name="random")
def cmd_random(bpm: float | None = None, clock: str | None = None):
    """Run the random-picker hello-world loop.

    --clock link|manual selects the bar clock (default manual). `link` needs the
    optional `aalink` dependency (`uv pip install 'orchestra[link]'`).
    """
    config = Config.from_env()
    force = ForceController(MidoBackend.from_hint(config.force_port_hint))
    bar_clock = make_clock(
        clock if clock is not None else config.clock,
        bpm=bpm if bpm is not None else config.bpm,
    )
    try:
        asyncio.run(loop_random(force, bar_clock))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        force.close()


@app.command(name="ai")
def cmd_ai(
    bpm: float | None = None,
    clock: str | None = None,
    web: bool = False,
    web_port: int = 8000,
):
    """Run the Claude-driven orchestrator.

    --clock link|manual selects the bar clock (default manual). `link` syncs to
    an Ableton Link session and needs the optional `aalink` dependency
    (`uv pip install 'orchestra[link]'`); choosing it without aalink installed
    raises a clear error at startup.

    --web (off by default, B62) ALSO starts the FastAPI + htmx live dashboard on
    --web-port (default 8000), sharing one SessionState with the loop: a live
    status view at http://127.0.0.1:<port>/ plus human overrides (force
    section/energy, mute/unmute the AI). Needs the optional `web` extra
    (`uv pip install 'orchestra[web]'`); without it, --web errors clearly while
    the headless loop is unaffected.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Error: set ANTHROPIC_API_KEY in your environment.")
        raise typer.Exit(1)

    config = Config.from_env()
    force = ForceController(MidoBackend.from_hint(config.force_port_hint))
    bar_clock = make_clock(
        clock if clock is not None else config.clock,
        bpm=bpm if bpm is not None else config.bpm,
    )
    agent = MusicAgent(config)

    # The Pro 3 is optional: if its USB port isn't present, run Force-only and
    # let set_pro3_param degrade to a warning rather than failing to start.
    pro3 = None
    try:
        pro3 = Pro3Controller(
            MidoBackend.from_hint(config.pro3_port_hint), channel=config.pro3_channel
        )
    except RuntimeError as e:
        print(f"Note: Pro 3 not connected, parameter control disabled. ({e})")

    # The MPC Live 2 is optional too (Stage 2 second pattern source): if its USB
    # port isn't present, run without it and let launch_mpc_clip/stop_mpc_track
    # degrade to a warning rather than failing to start.
    mpc = None
    try:
        mpc = MpcController(MidoBackend.from_hint(config.mpc_port_hint))
    except RuntimeError as e:
        print(f"Note: MPC not connected, MPC pattern control disabled. ({e})")

    # The Pro 2 is optional too (Stage 2 second mono/paraphonic voice): if its
    # MIDI port isn't present, run without it and let play_pro2_note /
    # set_pro2_param degrade to a warning rather than failing to start.
    pro2 = None
    try:
        pro2 = Pro2Controller(
            MidoBackend.from_hint(config.pro2_port_hint), channel=config.pro2_channel
        )
    except RuntimeError as e:
        print(f"Note: Pro 2 not connected, Pro 2 voice disabled. ({e})")

    # The Prophet-6 is optional too (Stage 2 polyphonic chord/pad voice): if its
    # MIDI port isn't present, run without it and let play_prophet6_chord /
    # play_prophet6_note / set_prophet6_param degrade to a warning rather than
    # failing to start.
    prophet6 = None
    try:
        prophet6 = Prophet6Controller(
            MidoBackend.from_hint(config.prophet6_port_hint),
            channel=config.prophet6_channel,
        )
    except RuntimeError as e:
        print(f"Note: Prophet-6 not connected, Prophet-6 voice disabled. ({e})")

    # The Volca rack is optional too (Stage 3 texture palette): if its MIDI port
    # isn't present, run without it and let play_volca degrade to a warning
    # rather than failing to start. One controller addresses all nine Volcas.
    volca = None
    try:
        volca = VolcaController(MidoBackend.from_hint(config.volca_port_hint))
    except RuntimeError as e:
        print(f"Note: Volca rack not connected, texture palette disabled. ({e})")

    # The Toraiz Squid is optional too (Stage 4 delegated sequencer): if its USB
    # MIDI port isn't present, run without it. The AI arranges the Squid over
    # documented MIDI (transport + track mute/unmute + pattern-select) — no SysEx.
    squid = None
    try:
        squid = SquidController(
            MidoBackend.from_hint(config.squid_port_hint),
            base_channel=config.squid_base_channel,
        )
    except RuntimeError as e:
        print(f"Note: Squid not connected, Squid arrangement disabled. ({e})")

    # The DJM-A9 is optional too (Stage 5 filter performance): if its USB MIDI
    # port isn't present, run without it and let set_djm_filter degrade to a
    # warning rather than failing to start.
    djm = None
    try:
        djm = DjmController(
            MidoBackend.from_hint(config.djm_port_hint), channel=config.djm_channel
        )
    except RuntimeError as e:
        print(f"Note: DJM not connected, filter performance disabled. ({e})")

    # The DJS-1000 is optional too (Stage 5 performance sampler): if its USB MIDI
    # port isn't present, run without it and let fire_djs_sample degrade to a
    # warning rather than failing to start.
    djs = None
    try:
        djs = DjsController(
            MidoBackend.from_hint(config.djs_port_hint), channel=config.djs_channel
        )
    except RuntimeError as e:
        print(f"Note: DJS-1000 not connected, sample triggers disabled. ({e})")

    # The CDJ loader is always available: it opens no MIDI port. Track loading is
    # via Rekordbox-on-Mac / HID (not plain MIDI), so by default this records the
    # AI's load intent without a real HID device (the live loader is a
    # hardware-only surface — see hardware_checklist). load_track_on_cdj still
    # echoes the intent into state so the next decision sees it.
    cdj = CdjController()

    # The K-Board is optional too: without it the loop just runs with an empty
    # user_input (the AI leads). When present, run it in the configured mode
    # (default "listening"; "performance" forwards notes to a target synth).
    # The forward targets map by name to whatever controllers are connected;
    # Stage 1 has only the Pro 3, and only if it actually opened above.
    kboard = None
    targets = {"pro3": pro3} if pro3 is not None else {}
    try:
        kboard = KBoardListener(
            MidoInputBackend.from_hint(config.kboard_port_hint),
            mode=config.kboard_mode,
            targets=targets,
            target=config.performance_target,
        )
        print(
            f"K-Board mode: {config.kboard_mode}"
            + (
                f", routing to {config.performance_target}"
                if config.kboard_mode == "performance"
                else ""
            )
        )
    except RuntimeError as e:
        print(f"Note: K-Board not connected, listening mode disabled. ({e})")

    # Web dashboard (B62): off by default. When --web is set, build a shared
    # SessionControl (carries the live SessionState + override queue + mute flag),
    # start the FastAPI server in a daemon thread, and hand the SAME control to
    # the loop so the page sees live state and /intent overrides feed the loop.
    # The web module is import-guarded — importing it without the optional `web`
    # extra raises a clear error, which we surface as a clean CLI exit.
    control = None
    if web:
        try:
            from .state import SessionControl
            from .web import serve
        except RuntimeError as e:
            print(f"Error: {e}")
            raise typer.Exit(1) from e
        control = SessionControl(
            SessionState(bpm=bar_clock.bpm, bar=0, bars_since_change=0)
        )
        threading.Thread(
            target=serve,
            args=(control,),
            kwargs={"port": web_port, "default_skin": config.skin},
            daemon=True,
        ).start()
        print(f"Web dashboard: http://127.0.0.1:{web_port}/")

    # Bundle the rig's controllers once so the loop call site hands the executor
    # ONE container instead of threading every controller positionally.
    controllers = Controllers(
        force=force,
        pro3=pro3,
        kboard=kboard,
        mpc=mpc,
        pro2=pro2,
        prophet6=prophet6,
        volca=volca,
        squid=squid,
        djm=djm,
        djs=djs,
        cdj=cdj,
    )

    try:
        asyncio.run(
            loop_ai(
                force,
                bar_clock,
                agent,
                config.decision_interval_bars,
                control=control,
                controllers=controllers,
            )
        )
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        force.close()
        if pro3 is not None:
            pro3.close()
        if kboard is not None:
            kboard.close()
        if mpc is not None:
            mpc.close()
        if pro2 is not None:
            pro2.close()
        if prophet6 is not None:
            prophet6.close()
        if volca is not None:
            volca.close()
        if squid is not None:
            squid.close()
        if djm is not None:
            djm.close()
        if djs is not None:
            djs.close()
        cdj.close()
