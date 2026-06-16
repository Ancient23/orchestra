"""Web dashboard (B62) — a small FastAPI server that runs ALONGSIDE the loop.

A live "what is the AI thinking" view plus a few human overrides, sharing ONE
``SessionControl`` (hence one ``SessionState``) with the orchestrator loop:

  * ``GET /``        — the single-file htmx dashboard (HTML/CSS/JS inline below).
  * ``GET /state``   — Server-Sent Events stream of the live ``SessionState`` as
                       JSON; the page subscribes and re-renders on every tick.
  * ``GET /state.json`` — a one-shot JSON snapshot (handy for tests/curl).
  * ``POST /intent`` — a human override (force section/energy, mute/unmute the
                       AI). Queues onto the shared ``SessionControl``; the loop
                       drains + applies it at the top of its next cycle.

Dependency hygiene (mirrors the optional ``aalink`` clock, B22): ``fastapi`` and
``uvicorn`` are an OPTIONAL ``web`` extra (``uv pip install 'orchestra[web]'``).
This module is import-GUARDED — importing it without FastAPI raises a clear
RuntimeError telling you how to install it — and NOTHING in the core package
imports it at module load, so the CLI/loop and the whole test suite never need
FastAPI just to import. Only ``--web`` (off by default) or a test that opts in
pulls it in. Function-shape throughout: no agent SDK, just a shared object.
"""

import asyncio
import json

from .config import ENERGIES, SECTIONS
from .state import INTENT_KINDS, SessionControl

try:
    from fastapi import FastAPI, Form, HTTPException, Request
    from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
except ImportError as e:  # pragma: no cover - exercised via a mocked import in tests
    raise RuntimeError(
        "The web dashboard requires the optional 'web' extra "
        "(fastapi + uvicorn), which is not installed. Install it with:\n"
        "    uv pip install 'orchestra[web]'\n"
        "The core CLI/loop runs fine without it; only `--web` needs it."
    ) from e


# How often the SSE stream pushes a fresh state snapshot, in seconds. The loop
# decides every ~15s (8 bars @ 124 BPM); 1s is a smooth, cheap dashboard refresh
# that still shows overrides land within a beat.
SSE_INTERVAL_S = 1.0


def create_app(control: SessionControl) -> "FastAPI":
    """Build the FastAPI app bound to the shared ``SessionControl``.

    The same ``control`` the orchestrator loop was handed, so ``/state`` serves
    the live object and ``/intent`` feeds overrides the loop reads. Pure wiring;
    no app-level state beyond the shared control.
    """
    app = FastAPI(title="AI Music Orchestrator")

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        return _PAGE

    @app.get("/state.json")
    async def state_json() -> JSONResponse:
        """One-shot snapshot of the live SessionState (+ mute flag)."""
        return JSONResponse(_snapshot(control))

    @app.get("/state")
    async def state_stream(request: Request) -> StreamingResponse:
        """SSE stream: one `data: <json>` event per SSE_INTERVAL_S.

        Runs until the client disconnects (the generator polls
        ``request.is_disconnected()`` so it exits cleanly instead of looping
        forever — important for both real browsers closing the tab and the test
        client closing the stream).
        """

        async def events():
            # Emit one snapshot immediately so a subscriber paints at once, then
            # keep pushing until the client drops (the disconnect check lets the
            # otherwise-infinite generator exit cleanly when the tab closes).
            yield _sse_event(control)
            while not await request.is_disconnected():
                await asyncio.sleep(SSE_INTERVAL_S)
                yield _sse_event(control)

        return StreamingResponse(events(), media_type="text/event-stream")

    @app.post("/intent")
    async def intent(kind: str = Form(...), value: str | None = Form(None)):
        """Queue a human override onto the shared control.

        `kind` ∈ INTENT_KINDS; `value` carries the section/energy for those kinds
        (ignored for mute/unmute). Returns the applied (kind, value) + the live
        mute flag so the page can reflect it immediately. A bad kind/value is a
        400 rather than a poisoned queue.
        """
        try:
            applied_kind, applied_value = control.submit_intent(kind, value)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {
            "ok": True,
            "applied": {"kind": applied_kind, "value": applied_value},
            "muted": control.muted,
        }

    return app


def _snapshot(control: SessionControl) -> dict:
    """A JSON-able dict of the live state plus the mute flag (single source).

    Cross-thread safety (issue 6): the web server runs in a daemon thread while
    the orchestrator loop mutates ``control.state``'s container fields
    (``squid_patterns``, ``active_clips``, ``last_actions``, …) in place. ``asdict``
    recursively iterates those containers, so a concurrent in-place resize can
    raise ``RuntimeError: dictionary/list changed size during iteration``, which
    would 500 ``/state.json`` and drop the SSE stream for that client.

    Two defences: (1) build the snapshot under ``control._lock`` so the read is
    serialized against anything else holding that lock; (2) if ``asdict`` still
    trips the resize race (the loop's container writes are NOT yet lock-guarded),
    catch the ``RuntimeError`` and return the last-good snapshot rather than
    erroring the endpoint — the music engine is unaffected and EventSource just
    serves a one-tick-stale frame. The collision window is microscopic (tiny
    containers, ~15s writes vs 1s reads) and self-healing.
    """
    from dataclasses import asdict

    with control._lock:
        muted = control._muted
        try:
            snap = asdict(control.state)
        except RuntimeError:
            # A container resized mid-iteration; fall back to the last good
            # snapshot (stored on the control) so the read never 500s.
            cached = getattr(control, "_last_snapshot", None)
            if cached is not None:
                snap = dict(cached)
                snap["muted"] = muted
                return snap
            # No good snapshot yet (first read raced) — retry once; the window is
            # tiny so a second pass almost always succeeds.
            snap = asdict(control.state)
        snap["muted"] = muted
        # Remember a clean copy (without the volatile mute flag) for fallback.
        clean = dict(snap)
        clean.pop("muted", None)
        control._last_snapshot = clean
    return snap


def _sse_event(control: SessionControl) -> str:
    """One Server-Sent-Events frame carrying the live snapshot as JSON.

    Pulled out as a tiny helper so the SSE payload is unit-testable without
    consuming an infinite stream (which a test client can't cleanly close).
    """
    return f"data: {json.dumps(_snapshot(control))}\n\n"


def serve(control: SessionControl, host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the dashboard with uvicorn (blocking). Called from a worker thread.

    Imported lazily so a test that only needs the TestClient (which drives the
    ASGI app directly, no server) doesn't require uvicorn to be installed.
    """
    import uvicorn

    uvicorn.run(create_app(control), host=host, port=port, log_level="warning")


# --- single-file htmx frontend (Performance HUD) ---------------------------
# A live "performance instrument" dashboard: the AI's musical state read as a
# stage HUD. Subscribes to /state via SSE and re-renders every visual from the
# real snapshot; a few override buttons POST to /intent via htmx. Kept inline so
# the whole UI is one Python string — no static dir, no build step, no template
# engine. The winning "Performance HUD" design, with grafts pulled in from the
# Studio Console (voice channel strips with live-note readouts + ARMED/MUTE
# lamps, a rotary section knob, an energy rotary + green→amber→red LED ladder,
# the DJ rig module, the roomy syntax-highlighted JSON panel) and from Editorial
# Minimal (the SECTION ARC dramatic-curve with a travelling pin, cross-hatched
# MPC clip cells, a rigorous global OUTPUT-MUTED treatment that desaturates lit
# clips + dims the LIVE pill, the numbered Conductor Journal, and the designed
# pull-quote empty state for the K-Board cue).
#
# The section/energy override buttons are GENERATED from the config tuples so
# the human is offered exactly the vocabulary the AI advertises (single source
# of truth — config.SECTIONS / config.ENERGIES). Each carries an hx-vals payload
# the /intent endpoint understands.
_SECTION_BUTTONS = "".join(
    f'<button class="ov-btn ov-section" data-section="{s}" '
    f'hx-post="/intent" hx-vals=\'{{"kind":"section","value":"{s}"}}\' '
    f'hx-swap="none">{s}</button>'
    for s in SECTIONS
)
_ENERGY_BUTTONS = "".join(
    f'<button class="ov-btn ov-energy" data-energy="{e}" '
    f'hx-post="/intent" hx-vals=\'{{"kind":"energy","value":"{e}"}}\' '
    f'hx-swap="none">{e}</button>'
    for e in ENERGIES
)

_PAGE = (
    """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI Music Orchestrator</title>
<script src="https://unpkg.com/htmx.org@1.9.12"></script>
<style>
  /* ============================================================
     ORCHESTRA — Performance HUD (live, SSE-driven)
     ============================================================ */
  :root{
    color-scheme:dark;
    --bg-0:#05060a; --bg-1:#0a0c14;
    --panel:rgba(18,22,34,0.66); --panel-edge:rgba(120,150,220,0.10);
    --ink-0:#eef2ff; --ink-1:#aeb8d8; --ink-2:#6c7494; --ink-3:#444c68;
    /* accent is energy-driven; default = high (drop) */
    --accent:#ff2e88; --accent-2:#ff6a3d;
    --accent-soft:rgba(255,46,136,0.18); --accent-glow:rgba(255,46,136,0.55);
    --ok:#46f0c0; --warn:#ffcf4d; --danger:#ff4d6d;
    --green:#5fd07a; --amber:#f5a623; --red:#ff5a4d;
    --mono:'SF Mono','JetBrains Mono','Fira Code',ui-monospace,Menlo,monospace;
    --sans:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',system-ui,sans-serif;
  }
  *{box-sizing:border-box;margin:0;padding:0;}
  html,body{height:100%;}
  body{
    font-family:var(--sans); color:var(--ink-0);
    background:
      radial-gradient(1200px 720px at 78% -8%, var(--accent-soft), transparent 60%),
      radial-gradient(1000px 700px at 6% 110%, rgba(60,120,255,0.10), transparent 55%),
      linear-gradient(180deg, var(--bg-1), var(--bg-0) 60%, #030407);
    min-height:100vh; -webkit-font-smoothing:antialiased;
    transition:background 900ms ease;
  }
  body::after{
    content:""; position:fixed; inset:0; pointer-events:none;
    background:repeating-linear-gradient(0deg, rgba(255,255,255,0.012) 0 1px, transparent 1px 3px);
    mix-blend-mode:overlay; z-index:9999;
  }
  .stage{ min-height:100vh; padding:16px 20px 18px;
    display:grid; grid-template-rows:auto auto 1fr auto; gap:14px; }

  /* ===================== TOP BAR ===================== */
  .topbar{ display:grid; grid-template-columns:auto 1fr auto; align-items:center; gap:22px; }
  .brand{ display:flex; align-items:center; gap:12px; }
  .brand .logo{
    width:34px; height:34px; border-radius:9px;
    background:radial-gradient(circle at 32% 28%, var(--accent), var(--accent-2) 70%, #7a1840);
    box-shadow:0 0 22px var(--accent-glow), inset 0 0 8px rgba(255,255,255,0.35);
    position:relative; transition:box-shadow 600ms ease, background 600ms ease;
  }
  .brand .logo::after{ content:""; position:absolute; inset:7px; border-radius:5px;
    border:1.5px solid rgba(255,255,255,0.55); }
  .brand .word b{ font-size:17px; letter-spacing:4px; font-weight:800; display:block; line-height:1; }
  .brand .word span{ font-family:var(--mono); font-size:9.5px; letter-spacing:3px;
    color:var(--ink-2); text-transform:uppercase; }

  /* rotary section knob (Studio Console graft) + status chips */
  .topcenter{ display:flex; align-items:center; gap:18px; justify-content:flex-start; }
  .rotary{
    --val:0; width:64px; height:64px; border-radius:50%; position:relative; flex:none;
    background:radial-gradient(circle at 50% 38%, #2c3346 0%, #141826 62%, #0b0e16 100%);
    box-shadow:inset 0 2px 3px rgba(255,255,255,0.10), inset 0 -3px 8px rgba(0,0,0,0.7), 0 3px 6px rgba(0,0,0,0.5);
  }
  .rotary .cap{ position:absolute; inset:12px; border-radius:50%;
    background:radial-gradient(circle at 42% 32%, #3a4256 0%, #232838 55%, #161a26 100%);
    box-shadow:inset 0 1px 1px rgba(255,255,255,0.22), inset 0 -2px 5px rgba(0,0,0,0.6); }
  .rotary .pointer{ position:absolute; left:50%; top:50%; width:3px; height:22px;
    background:linear-gradient(var(--accent), var(--accent-2)); border-radius:3px; transform-origin:50% 100%;
    transform:translate(-50%,-100%) rotate(calc(-135deg + var(--val) * 270deg));
    box-shadow:0 0 8px var(--accent-glow); transition:transform 450ms cubic-bezier(.2,.7,.3,1); }
  .rotary .ticks i{ position:absolute; left:50%; top:50%; width:2px; height:4px;
    background:var(--ink-3); transform-origin:50% 32px; border-radius:1px; }
  .knob-wrap{ display:flex; flex-direction:column; align-items:center; gap:4px; }
  .knob-wrap .knob-lab{ font-family:var(--mono); font-size:9px; letter-spacing:2px;
    text-transform:uppercase; color:var(--accent); font-weight:800;
    text-shadow:0 0 10px var(--accent-glow); }

  /* SECTION ARC (Editorial graft) replaces the flat timeline */
  .arc{ flex:1; display:flex; flex-direction:column; gap:4px; min-width:0;
    background:var(--panel); border:1px solid var(--panel-edge); border-radius:12px;
    backdrop-filter:blur(8px); padding:8px 12px 6px; }
  .arc-track{ display:flex; align-items:stretch; gap:0; height:50px; position:relative; }
  .arc-seg{ flex:1; position:relative; display:flex; flex-direction:column; justify-content:flex-end;
    border-right:1px solid rgba(255,255,255,0.05); }
  .arc-seg:last-child{ border-right:none; }
  .arc-seg .fill{ position:absolute; left:0; right:0; bottom:0;
    background:linear-gradient(180deg, var(--accent-soft), rgba(255,255,255,0.01));
    border-top:1.5px solid rgba(120,150,220,0.4);
    transition:height .6s cubic-bezier(.2,.7,.2,1), opacity .6s, border-color .6s; opacity:0.45; }
  .arc-seg.active .fill{ opacity:1; border-top-color:var(--accent);
    background:linear-gradient(180deg, var(--accent-soft), rgba(255,255,255,0.02));
    box-shadow:0 0 18px var(--accent-soft); }
  .arc-seg.past .fill{ opacity:0.3; }
  .arc-seg .lab{ position:relative; z-index:2; font-family:var(--mono); font-size:8.5px;
    letter-spacing:1.5px; text-transform:uppercase; text-align:center; color:var(--ink-3);
    padding-bottom:3px; transition:color .4s; }
  .arc-seg.active .lab{ color:var(--ink-0); font-weight:800; }
  .arc-seg.past .lab{ color:var(--ink-2); }
  .arc-seg .pin{ position:absolute; top:0; left:50%; transform:translateX(-50%);
    width:1px; height:0; background:var(--accent); transition:height .5s; z-index:3; opacity:0; }
  .arc-seg.active .pin{ height:100%; opacity:0.6; }
  .arc-seg.active .pin::before{ content:""; position:absolute; top:-3px; left:-2.5px;
    width:6px; height:6px; border-radius:50%; background:var(--accent);
    box-shadow:0 0 8px var(--accent-glow); }
  .arc-foot{ display:flex; align-items:center; justify-content:space-between; }
  .arc-foot .now{ font-family:var(--mono); font-size:9px; letter-spacing:2px;
    text-transform:uppercase; color:var(--ink-2); }
  .arc-foot .now b{ color:var(--accent); font-weight:800; }
  .arc-foot .energy-ticks{ display:flex; gap:4px; align-items:flex-end; height:16px; }
  .arc-foot .etk{ width:4px; border-radius:2px; background:var(--ink-3); transition:background .4s; }
  .arc-foot .etk:nth-child(1){height:6px;} .arc-foot .etk:nth-child(2){height:8px;}
  .arc-foot .etk:nth-child(3){height:10px;} .arc-foot .etk:nth-child(4){height:12px;}
  .arc-foot .etk:nth-child(5){height:14px;} .arc-foot .etk:nth-child(6){height:16px;}
  .arc-foot .etk.lit{ background:var(--accent); box-shadow:0 0 8px var(--accent-glow); }

  .status-cluster{ display:flex; align-items:center; gap:12px; }
  .chip{ font-family:var(--mono); font-size:10px; letter-spacing:1.5px; text-transform:uppercase;
    padding:7px 12px; border-radius:999px; border:1px solid var(--panel-edge);
    background:var(--panel); color:var(--ink-1); display:flex; align-items:center; gap:7px; white-space:nowrap; }
  .chip .dot{ width:7px; height:7px; border-radius:50%; background:var(--ink-2); }
  .chip.live .dot{ background:var(--ok); box-shadow:0 0 8px var(--ok); animation:blink 2.4s infinite; }
  @keyframes blink{ 0%,92%,100%{opacity:1} 96%{opacity:0.25} }
  /* global mute treatment: dim the LIVE pill so a muted rig can't read as live */
  body[data-muted="true"] .chip.live{ opacity:0.3; filter:saturate(0.3); }
  body[data-muted="true"] .chip.live .dot{ animation:none; }

  /* ===================== OVERRIDE CONTROL DECK ===================== */
  .controls{ display:grid; grid-template-columns:auto auto 1fr auto; gap:14px; align-items:center;
    background:var(--panel); border:1px solid var(--panel-edge); border-radius:14px;
    backdrop-filter:blur(8px); padding:10px 14px; }
  .ctl-group{ display:flex; align-items:center; gap:8px; }
  .ctl-group .ctl-lab{ font-family:var(--mono); font-size:9px; letter-spacing:2px;
    text-transform:uppercase; color:var(--ink-2); margin-right:2px; }
  .ov-btn{ background:rgba(255,255,255,0.03); color:var(--ink-1);
    border:1px solid rgba(255,255,255,0.08); border-radius:8px;
    padding:6px 11px; cursor:pointer; font:inherit; font-size:11px; letter-spacing:1px;
    text-transform:uppercase; transition:all 160ms ease; }
  .ov-btn:hover{ background:rgba(255,255,255,0.07); border-color:var(--accent); color:var(--ink-0); }
  .ov-btn.cur{ background:var(--accent-soft); border-color:var(--accent); color:#fff;
    box-shadow:0 0 14px var(--accent-soft); font-weight:700; }
  #mute-btn{ background:rgba(255,255,255,0.03); color:var(--ink-1);
    border:1px solid rgba(255,255,255,0.08); border-radius:8px; padding:6px 14px;
    cursor:pointer; font:inherit; font-size:11px; letter-spacing:1.5px; text-transform:uppercase; }
  #mute-btn:hover{ border-color:var(--danger); }
  #mute-btn.muted{ background:linear-gradient(180deg, rgba(255,77,109,0.25), rgba(255,77,109,0.08));
    border-color:var(--danger); color:#fff; box-shadow:0 0 18px rgba(255,77,109,0.4); }

  /* ===================== MAIN GRID ===================== */
  .main{ display:grid; grid-template-columns:300px 1fr 300px; gap:14px; min-height:0; }
  .col{ display:flex; flex-direction:column; gap:14px; min-height:0; }
  .panel{ background:var(--panel); border:1px solid var(--panel-edge); border-radius:16px;
    backdrop-filter:blur(10px); padding:13px 15px; min-height:0; display:flex; flex-direction:column; }
  .panel>.ph{ font-family:var(--mono); font-size:9.5px; letter-spacing:3px; text-transform:uppercase;
    color:var(--ink-2); margin-bottom:11px; display:flex; align-items:center; justify-content:space-between; }
  .panel>.ph .tag{ color:var(--ink-3); }

  /* Transport block */
  .transport{ background:radial-gradient(420px 200px at 80% -20%, var(--accent-soft), transparent 70%), var(--panel);
    transition:background 700ms ease; }
  .transport .big{ display:flex; align-items:flex-end; gap:10px; margin-top:2px; }
  .bpm-val{ font-family:var(--mono); font-weight:800; font-size:54px; line-height:0.86;
    letter-spacing:-2px; color:var(--ink-0); text-shadow:0 0 26px var(--accent-glow);
    transition:text-shadow 600ms ease; font-variant-numeric:tabular-nums; }
  .bpm-unit{ font-family:var(--mono); font-size:12px; color:var(--ink-2); padding-bottom:8px; letter-spacing:2px; }
  .beat{ margin-left:auto; width:28px; height:28px; border-radius:50%; background:var(--accent);
    box-shadow:0 0 20px var(--accent-glow); align-self:center;
    animation:throb var(--beat-dur, 0.484s) infinite cubic-bezier(.2,.7,.3,1); }
  @keyframes throb{ 0%{transform:scale(1)} 18%{transform:scale(1.42)} 100%{transform:scale(1)} }
  body[data-muted="true"] .beat{ animation:none; opacity:0.3; filter:saturate(0.3); }
  .bar-row{ margin-top:13px; display:grid; grid-template-columns:1fr 1fr; gap:10px; }
  .metric{ background:rgba(255,255,255,0.025); border:1px solid rgba(255,255,255,0.05);
    border-radius:10px; padding:9px 11px; }
  .metric .k{ font-family:var(--mono); font-size:9px; letter-spacing:2px; text-transform:uppercase; color:var(--ink-2); }
  .metric .v{ font-family:var(--mono); font-size:22px; font-weight:700; color:var(--ink-0);
    margin-top:3px; font-variant-numeric:tabular-nums; }
  .metric .v small{ font-size:11px; color:var(--ink-2); font-weight:500; }
  .phase{ margin-top:12px; }
  .phase .ticks{ display:flex; gap:4px; }
  .phase .tk{ flex:1; height:6px; border-radius:3px; background:rgba(255,255,255,0.06);
    transition:background 200ms ease, box-shadow 200ms ease; }
  .phase .tk.on{ background:var(--accent); box-shadow:0 0 9px var(--accent-glow); }
  .phase .cap{ margin-top:7px; font-family:var(--mono); font-size:9px; letter-spacing:1.5px;
    color:var(--ink-2); text-transform:uppercase; display:flex; justify-content:space-between; }

  /* VOICE CHANNEL STRIPS (Studio Console graft) */
  .voices-panel{ flex:1; }
  .strips{ display:grid; grid-template-columns:repeat(2,1fr); gap:9px; }
  .strip{ --saccent:var(--accent); background:linear-gradient(180deg, rgba(255,255,255,0.03), rgba(255,255,255,0.008));
    border-radius:9px; border:1px solid rgba(255,255,255,0.06); padding:9px 9px 10px;
    display:flex; flex-direction:column; gap:7px; position:relative; overflow:hidden; }
  .strip::before{ content:""; position:absolute; top:0; left:0; right:0; height:3px;
    background:var(--saccent); box-shadow:0 0 10px var(--saccent); opacity:0.9; }
  .strip-head{ display:flex; align-items:center; justify-content:space-between; }
  .strip-role{ font-family:var(--mono); font-size:10px; font-weight:800; letter-spacing:1.5px;
    text-transform:uppercase; color:var(--saccent); }
  .strip-num{ font-family:var(--mono); font-size:8px; color:var(--ink-3); letter-spacing:1px; }
  .strip-device{ font-family:var(--mono); font-size:12px; font-weight:700; color:var(--ink-0);
    text-transform:uppercase; letter-spacing:1px; padding:4px 6px; border-radius:5px;
    background:linear-gradient(#0b0e16,#070910); box-shadow:inset 0 1px 2px rgba(0,0,0,0.7);
    border:1px solid rgba(0,0,0,0.6); text-align:center; }
  .strip-now{ font-family:var(--mono); font-size:9.5px; color:var(--ink-1); min-height:13px;
    text-align:center; letter-spacing:.3px; }
  .strip-now b{ color:var(--saccent); }
  .strip-now .idle{ color:var(--ink-3); }
  .strip-body{ display:flex; gap:8px; align-items:stretch; height:52px; }
  .ladder{ display:flex; flex-direction:column-reverse; gap:2px; flex:none; width:10px; justify-content:flex-start; }
  .ladder i{ height:5px; border-radius:2px; background:rgba(255,255,255,0.05);
    box-shadow:inset 0 1px 1px rgba(0,0,0,0.6); }
  .ladder i.on{ background:var(--green); box-shadow:0 0 6px var(--green); }
  .ladder i.on.warn{ background:var(--amber); box-shadow:0 0 6px var(--amber); }
  .ladder i.on.peak{ background:var(--red); box-shadow:0 0 6px var(--red); }
  .fader-track{ flex:1; position:relative; border-radius:5px; margin:0 auto; width:22px;
    background:linear-gradient(90deg,#070910 0%,#13161f 14%,#13161f 86%,#070910 100%);
    box-shadow:inset 0 0 4px rgba(0,0,0,0.9); }
  .fader-track::before{ content:""; position:absolute; left:50%; top:6px; bottom:6px; width:3px;
    transform:translateX(-50%); background:#040507; border-radius:2px; }
  .fader-cap{ --pos:.5; position:absolute; left:50%; transform:translate(-50%,50%);
    bottom:calc(6px + var(--pos) * (100% - 28px)); width:22px; height:16px; border-radius:4px;
    background:linear-gradient(180deg,#3a4256 0%,#262d3d 48%,#161a26 52%,#222838 100%);
    box-shadow:0 2px 4px rgba(0,0,0,0.7), inset 0 1px 1px rgba(255,255,255,0.2);
    border:1px solid rgba(0,0,0,0.6); }
  .fader-cap::after{ content:""; position:absolute; left:3px; right:3px; top:50%; height:2px;
    transform:translateY(-50%); background:var(--saccent); box-shadow:0 0 6px var(--saccent); border-radius:2px; }
  .strip-foot{ display:flex; align-items:center; justify-content:space-between; gap:6px; }
  .mini-led{ width:8px; height:8px; border-radius:50%; flex:none;
    background:rgba(255,255,255,0.05); box-shadow:inset 0 1px 1px rgba(0,0,0,0.7); }
  .mini-led.on{ background:var(--saccent); box-shadow:0 0 8px var(--saccent); }
  .strip-stat{ font-family:var(--mono); font-size:8px; letter-spacing:1.4px; color:var(--ink-2); text-transform:uppercase; }
  .strip-stat.mute{ color:var(--danger); }
  .strip-stat.signal{ color:var(--ok); }

  /* ---------- CENTER: HERO GRID ---------- */
  .hero{ position:relative; align-items:stretch; overflow:hidden; }
  .hero .ph .energy-name{ color:var(--accent); font-weight:800; letter-spacing:3px;
    text-shadow:0 0 14px var(--accent-glow); }
  .grid-wrap{ flex:1; display:grid; grid-template-columns:86px 1fr;
    grid-template-rows:1fr 22px auto; gap:8px; min-height:0; }
  .track-rail{ grid-column:1; grid-row:1; display:grid; grid-template-rows:repeat(8,1fr); gap:7px; }
  .track-lbl{ display:flex; flex-direction:column; justify-content:center; padding-right:8px;
    border-right:2px solid rgba(255,255,255,0.05); text-align:right; }
  .track-lbl .tn{ font-family:var(--mono); font-size:11px; font-weight:700; color:var(--ink-1); }
  .track-lbl .tr{ font-family:var(--mono); font-size:8px; letter-spacing:1px; text-transform:uppercase; color:var(--ink-3); margin-top:1px; }
  .track-lbl.role-rhythm{ border-color:rgba(70,240,192,0.30); }
  .track-lbl.role-bass{ border-color:rgba(120,150,255,0.45); }
  .track-lbl.role-leads{ border-color:var(--accent); }
  /* matrix: row = track (top track0..bottom track7 mapped via scaffold to put
     climactic SCENES at top), col = scene */
  .matrix{ grid-column:2; grid-row:1; display:grid; grid-template-columns:repeat(8,1fr);
    grid-template-rows:repeat(8,1fr); gap:7px; min-height:0; }
  .cell{ position:relative; border-radius:9px;
    background:linear-gradient(180deg, rgba(255,255,255,0.022), rgba(255,255,255,0.005));
    border:1px solid rgba(255,255,255,0.045); overflow:hidden; transition:transform 160ms ease; }
  .cell .glyph{ position:absolute; inset:0; display:flex; align-items:center; justify-content:center;
    font-family:var(--mono); font-size:9px; color:var(--ink-3); letter-spacing:1px; }
  .cell.role-rhythm{ background:linear-gradient(180deg, rgba(70,240,192,0.05), rgba(70,240,192,0.012)); }
  .cell.role-bass{ background:linear-gradient(180deg, rgba(120,150,255,0.05), rgba(120,150,255,0.012)); }
  .cell.role-leads{ background:linear-gradient(180deg, rgba(255,46,136,0.05), rgba(255,46,136,0.012)); }
  .cell.active{ border-color:var(--cell-edge);
    background:radial-gradient(120% 120% at 50% 30%, var(--cell-hi), var(--cell-lo) 80%);
    box-shadow:0 0 calc(10px + var(--b) * 26px) var(--cell-glow), inset 0 0 14px rgba(255,255,255,0.10);
    animation:cellpulse calc(0.9s + (1 - var(--b)) * 1.1s) ease-in-out infinite; }
  .cell.active .glyph{ color:#fff; font-weight:800; font-size:10px; letter-spacing:0.5px;
    text-shadow:0 1px 3px rgba(0,0,0,0.65); }
  @keyframes cellpulse{ 0%,100%{filter:brightness(1)} 50%{filter:brightness(1.22)} }
  /* MPC clips: outlined / cross-hatched cell (Editorial graft) so they are
     visually separable from solid Force clips */
  .cell.mpc{ background:rgba(255,207,77,0.04); border:1px solid var(--warn);
    box-shadow:0 0 14px rgba(255,207,77,0.35); animation:none; }
  .cell.mpc::after{ content:""; position:absolute; inset:5px; border-radius:4px;
    background:repeating-linear-gradient(45deg, var(--warn) 0 2px, transparent 2px 5px); opacity:0.85; }
  .cell.mpc .glyph{ color:var(--warn); font-weight:800; z-index:1; text-shadow:0 1px 2px rgba(0,0,0,0.8); }
  /* global mute: desaturate every lit clip so it can't read as live output */
  body[data-muted="true"] .cell.active,
  body[data-muted="true"] .cell.mpc{ filter:saturate(0.18) brightness(0.7); animation:none; box-shadow:none; }

  .scene-rail{ grid-column:2; grid-row:2; display:grid; grid-template-columns:repeat(8,1fr); gap:7px; align-items:center; }
  .scene-lbl{ text-align:center; font-family:var(--mono); font-size:8.5px; letter-spacing:1px;
    color:var(--ink-3); text-transform:uppercase; }
  .scene-lbl.cur{ color:var(--accent); font-weight:800; text-shadow:0 0 10px var(--accent-glow); }
  .legend-row{ grid-column:1 / -1; grid-row:3; display:flex; gap:16px; align-items:center;
    padding-top:10px; margin-top:2px; border-top:1px solid rgba(255,255,255,0.05); }
  .lg{ display:flex; align-items:center; gap:7px; font-family:var(--mono); font-size:9px;
    letter-spacing:1px; text-transform:uppercase; color:var(--ink-2); }
  .lg .sw{ width:13px; height:13px; border-radius:4px; }
  .lg .sw.r{ background:rgba(70,240,192,0.7); box-shadow:0 0 8px rgba(70,240,192,0.6); }
  .lg .sw.b{ background:rgba(120,150,255,0.8); box-shadow:0 0 8px rgba(120,150,255,0.6); }
  .lg .sw.l{ background:var(--accent); box-shadow:0 0 8px var(--accent-glow); }
  .lg .sw.m{ background:transparent; border:1px solid var(--warn);
    background-image:repeating-linear-gradient(45deg, var(--warn) 0 2px, transparent 2px 5px); }
  .lg .count{ margin-left:auto; font-family:var(--mono); font-size:10px; color:var(--ink-1); letter-spacing:1px; }
  .lg .count b{ color:var(--accent); }

  /* ---------- RIGHT COLUMN ---------- */
  /* Energy rotary KNOB + green→amber→red LED ladder (Studio Console graft) */
  .energy-body{ flex:1; display:grid; grid-template-columns:64px 1fr; gap:14px; min-height:0; align-items:center; }
  .energy-knob{ display:flex; flex-direction:column; align-items:center; gap:6px; }
  .vu{ position:relative; border-radius:12px; background:rgba(0,0,0,0.35);
    border:1px solid rgba(255,255,255,0.06); overflow:hidden; display:flex; flex-direction:column-reverse;
    padding:4px; gap:3px; width:48px; height:120px; }
  .vu .seg-led{ flex:1; border-radius:3px; background:rgba(255,255,255,0.04);
    transition:background 220ms ease, box-shadow 220ms ease; }
  .vu .seg-led.on.green{ background:var(--green); box-shadow:0 0 9px var(--green); }
  .vu .seg-led.on.amber{ background:var(--amber); box-shadow:0 0 9px var(--amber); }
  .vu .seg-led.on.red{ background:var(--red); box-shadow:0 0 9px var(--red); }
  .energy-meta{ display:flex; flex-direction:column; justify-content:center; gap:12px; }
  .energy-level{ font-family:var(--mono); font-weight:800; font-size:28px; letter-spacing:1px;
    text-transform:uppercase; color:var(--accent); text-shadow:0 0 18px var(--accent-glow); line-height:0.9; }
  .energy-sub{ font-family:var(--mono); font-size:10px; letter-spacing:2px; text-transform:uppercase; color:var(--ink-2); }
  .energy-target{ margin-top:6px; font-size:12px; color:var(--ink-1); }
  .energy-target b{ font-family:var(--mono); color:var(--ink-0); letter-spacing:1px; }

  /* Live device feed (per-voice note tokens) */
  .devices .dev{ display:flex; align-items:center; gap:9px; padding:7px 0;
    border-bottom:1px solid rgba(255,255,255,0.04); }
  .devices .dev:last-child{ border-bottom:0; }
  .devices .dn{ font-family:var(--mono); font-size:10px; letter-spacing:1.5px; text-transform:uppercase;
    color:var(--ink-2); width:78px; flex-shrink:0; }
  .devices .dv{ font-family:var(--mono); font-size:12px; color:var(--ink-0); }
  .devices .dv.empty{ color:var(--ink-3); }
  .notepill{ display:inline-block; font-family:var(--mono); font-size:10px; font-weight:700;
    padding:2px 7px; border-radius:5px; margin-right:4px; background:rgba(120,150,220,0.14);
    color:var(--ink-0); border:1px solid rgba(120,150,220,0.2); }
  .notepill.lead{ background:var(--accent-soft); border-color:var(--accent); color:#fff; }

  /* DJ rig module (Studio Console graft) */
  .rig-grid{ display:grid; grid-template-columns:1fr 1fr; gap:9px; }
  .deck{ padding:8px 10px; border-radius:8px; background:rgba(255,255,255,0.025);
    border:1px solid rgba(255,255,255,0.05); }
  .deck .dl{ font-family:var(--mono); font-size:8.5px; letter-spacing:1.5px; color:var(--ink-2);
    display:flex; justify-content:space-between; text-transform:uppercase; }
  .deck .dv{ font-family:var(--mono); font-size:13px; margin-top:4px; color:var(--ink-2); }
  .deck .dv.live{ color:var(--ok); text-shadow:0 0 9px rgba(70,240,192,0.5); }
  .xf-wrap{ grid-column:span 2; margin-top:2px; }
  .xf-label{ font-family:var(--mono); font-size:8.5px; letter-spacing:1.5px; color:var(--ink-2);
    display:flex; justify-content:space-between; margin-bottom:5px; text-transform:uppercase; }
  .xf{ position:relative; height:14px; border-radius:8px;
    background:linear-gradient(90deg, rgba(120,150,255,0.13), #0a0c14 18%, #0a0c14 82%, rgba(70,240,192,0.13));
    box-shadow:inset 0 1px 3px rgba(0,0,0,0.8); border:1px solid rgba(0,0,0,0.6); }
  .xf .knob{ --p:.5; position:absolute; top:50%; left:calc(var(--p) * 100%); transform:translate(-50%,-50%);
    width:13px; height:20px; border-radius:4px; background:linear-gradient(180deg,#3a4256,#161a26);
    box-shadow:0 2px 4px rgba(0,0,0,0.7), inset 0 1px 1px rgba(255,255,255,0.2); border:1px solid rgba(0,0,0,0.6); }
  .squid-row{ grid-column:span 2; display:flex; align-items:center; justify-content:space-between;
    margin-top:2px; padding:7px 10px; border-radius:8px; background:rgba(255,255,255,0.025);
    border:1px solid rgba(255,255,255,0.05); }
  .squid-row .sl{ font-family:var(--mono); font-size:8.5px; letter-spacing:1.5px; color:var(--ink-2); text-transform:uppercase; }
  .squid-tracks{ display:flex; gap:4px; }
  .squid-tracks i{ width:13px; height:13px; border-radius:3px; background:rgba(70,240,192,0.18);
    border:1px solid rgba(255,255,255,0.06); }
  .squid-tracks i.muted{ background:rgba(255,77,109,0.22); }

  /* K-board user input cue with designed empty-state pull-quote (Editorial) */
  .kboard{ position:relative;
    background:radial-gradient(360px 120px at 0% 0%, rgba(120,150,255,0.10), transparent 70%), var(--panel); }
  .kboard.has-input{ border-color:rgba(120,150,255,0.4); box-shadow:0 0 22px rgba(120,150,255,0.18); }
  .kboard .cue{ font-size:17px; font-weight:700; color:var(--ink-0); line-height:1.3; font-style:italic;
    border-left:2px solid rgba(120,150,255,0.6); padding-left:12px; }
  .kboard .cue.empty{ color:var(--ink-3); font-style:normal; font-size:13px;
    border-left-color:var(--ink-3); }
  .kboard .quote{ color:rgba(120,150,255,0.85); font-style:normal; }

  /* ===================== BOTTOM BAR ===================== */
  .bottom{ display:grid; grid-template-columns:1fr 420px; gap:14px; min-height:170px; }
  .actions{ overflow:hidden; }
  .action-list{ flex:1; overflow:auto; display:flex; flex-direction:column; gap:5px; }
  .act{ display:flex; align-items:baseline; gap:10px; font-family:var(--mono); font-size:12px;
    padding:6px 9px; border-radius:7px; background:rgba(255,255,255,0.02);
    border-left:2px solid var(--ink-3); color:var(--ink-1); }
  .act.fresh{ border-left-color:var(--accent); background:var(--accent-soft); color:var(--ink-0); }
  .act .ai{ color:var(--ink-3); font-size:10px; min-width:20px; }
  .act .av{ line-height:1.4; }
  .act b{ color:var(--accent); font-weight:600; }

  /* Roomy syntax-highlighted Raw JSON panel (Studio Console graft) */
  .raw-panel{ overflow:hidden; }
  .raw-panel .ph .toggle{ cursor:pointer; user-select:none; font-family:var(--mono); font-size:9px;
    letter-spacing:1.5px; padding:4px 10px; border-radius:6px; border:1px solid var(--panel-edge); color:var(--ink-2); }
  .raw-panel .ph .toggle:hover{ color:var(--accent); border-color:var(--accent); }
  #raw{ flex:1; overflow:auto; font-family:var(--mono); font-size:11px; line-height:1.6;
    color:var(--ink-1); white-space:pre-wrap; word-break:break-word; margin:0;
    background:#070910; border:1px solid rgba(255,255,255,0.05); border-radius:10px; padding:14px 16px; }
  .raw-panel.collapsed #raw{ display:none; }
  #raw .jk{ color:var(--ink-2); } #raw .js{ color:var(--ok); }
  #raw .jn{ color:var(--accent-2); } #raw .jb{ color:#7aa2ff; } #raw .jnull{ color:var(--ink-3); }

  /* global OUTPUT-MUTED banner (Editorial graft): unmistakable red bar */
  #muted-banner{ display:none; align-items:center; gap:12px;
    background:linear-gradient(90deg, rgba(255,77,109,0.22), rgba(255,77,109,0.06));
    border:1px solid var(--danger); color:#fff; padding:8px 16px; border-radius:10px;
    font-family:var(--mono); font-size:11px; letter-spacing:2px; text-transform:uppercase;
    box-shadow:0 0 22px rgba(255,77,109,0.25); }
  #muted-banner.on{ display:flex; }
  #muted-banner .bead{ width:8px; height:8px; border-radius:50%; background:var(--danger);
    box-shadow:0 0 10px var(--danger); animation:blink 1s infinite; }

  ::-webkit-scrollbar{ width:7px; height:7px; }
  ::-webkit-scrollbar-thumb{ background:rgba(255,255,255,0.10); border-radius:4px; }
  ::-webkit-scrollbar-track{ background:transparent; }
</style>
</head>
<body data-muted="false">
  <div class="stage">

    <!-- ===================== TOP BAR ===================== -->
    <header class="topbar">
      <div class="brand">
        <div class="logo" id="logo"></div>
        <div class="word">
          <b>ORCHESTRA</b>
          <span>AI Performance Conductor</span>
        </div>
      </div>

      <div class="topcenter">
        <div class="knob-wrap">
          <div class="rotary" id="section-rotary">
            <div class="ticks" id="rotary-ticks"></div>
            <div class="cap"></div>
            <div class="pointer"></div>
          </div>
          <div class="knob-lab" id="section">—</div>
        </div>
        <div class="arc">
          <div class="arc-track" id="arc-track"></div>
          <div class="arc-foot">
            <div class="now">section <b id="arc-now">—</b></div>
            <div class="energy-ticks" id="energy-ticks">
              <span class="etk"></span><span class="etk"></span><span class="etk"></span>
              <span class="etk"></span><span class="etk"></span><span class="etk"></span>
            </div>
          </div>
        </div>
      </div>

      <div class="status-cluster">
        <div class="chip live"><span class="dot"></span><span id="targetChip">PRO3</span></div>
      </div>
    </header>

    <!-- ============= OUTPUT-MUTED banner + override control deck ============= -->
    <div>
      <div id="muted-banner"><span class="bead"></span>Output Muted — the human has the wheel</div>
      <div class="controls">
        <div class="ctl-group">
          <span class="ctl-lab">Section</span>
          """
    + _SECTION_BUTTONS
    + """
        </div>
        <div class="ctl-group">
          <span class="ctl-lab">Energy</span>
          """
    + _ENERGY_BUTTONS
    + r"""
        </div>
        <div></div>
        <div class="ctl-group">
          <button id="mute-btn" hx-post="/intent"
                  hx-vals='js:{kind: document.body.dataset.muted === "true" ? "unmute" : "mute"}'
                  hx-swap="none">Mute / Unmute AI</button>
        </div>
      </div>
    </div>

    <!-- ===================== MAIN ===================== -->
    <div class="main">

      <!-- LEFT COLUMN -->
      <div class="col">
        <section class="panel transport" id="transport">
          <div class="ph">Transport <span class="tag" id="sectionTag">—</span></div>
          <div class="big">
            <div><div class="bpm-val" id="bpm">–</div></div>
            <div class="bpm-unit">BPM</div>
            <div class="beat" id="beat"></div>
          </div>
          <div class="bar-row">
            <div class="metric"><div class="k">Bar</div><div class="v" id="bar">–</div></div>
            <div class="metric"><div class="k">Since &Delta;</div><div class="v" id="bsc">–</div></div>
          </div>
          <div class="phase">
            <div class="ticks" id="phaseTicks"></div>
            <div class="cap"><span>8-bar window</span><span id="phaseCap">decision pending</span></div>
          </div>
        </section>

        <section class="panel voices-panel">
          <div class="ph">Voice Channels <span class="tag">role &rarr; synth</span></div>
          <div class="strips" id="strips"></div>
        </section>
      </div>

      <!-- CENTER: HERO CLIP GRID -->
      <section class="panel hero">
        <div class="ph">
          <span>Force Clip Matrix &middot; 8&times;8</span>
          <span class="energy-name" id="heroEnergy">—</span>
        </div>
        <div class="grid-wrap">
          <div class="track-rail" id="trackRail"></div>
          <div class="matrix" id="matrix"></div>
          <div class="scene-rail" id="sceneRail"></div>
          <div class="legend-row">
            <div class="lg"><span class="sw r"></span>Rhythm 0&ndash;3</div>
            <div class="lg"><span class="sw b"></span>Bass 4&ndash;5</div>
            <div class="lg"><span class="sw l"></span>Leads 6&ndash;7</div>
            <div class="lg"><span class="sw m"></span>MPC</div>
            <div class="lg count">CLIPS <b id="clipCount">0</b> / 64</div>
          </div>
        </div>
      </section>

      <!-- RIGHT COLUMN -->
      <div class="col">
        <section class="panel energy-panel">
          <div class="ph">Energy</div>
          <div class="energy-body">
            <div class="energy-knob">
              <div class="rotary" id="energy-rotary" style="width:48px;height:48px;">
                <div class="cap" style="inset:9px;"></div>
                <div class="pointer" style="height:16px;"></div>
              </div>
              <div class="vu" id="vu"></div>
            </div>
            <div class="energy-meta">
              <div>
                <div class="energy-level" id="energy">—</div>
                <div class="energy-sub" id="energySection">—</div>
              </div>
              <div class="energy-target">target<br><b id="energyTarget">—</b></div>
            </div>
          </div>
        </section>

        <section class="panel devices">
          <div class="ph">Live Voices</div>
          <div id="deviceFeed"></div>
        </section>

        <section class="panel rig">
          <div class="ph">DJ Rig <span class="tag">decks &middot; squid</span></div>
          <div class="rig-grid">
            <div class="deck">
              <div class="dl"><span>CDJ A</span><span id="cdj-a-bpm">&mdash;</span></div>
              <div class="dv" id="cdj-a-track">no track</div>
            </div>
            <div class="deck">
              <div class="dl"><span>CDJ B</span><span id="cdj-b-bpm">&mdash;</span></div>
              <div class="dv" id="cdj-b-track">no track</div>
            </div>
            <div class="xf-wrap">
              <div class="xf-label"><span>A</span><span>Crossfader</span><span>B</span></div>
              <div class="xf"><div class="knob" id="xf-knob"></div></div>
            </div>
            <div class="squid-row">
              <span class="sl">Squid Tracks</span>
              <div class="squid-tracks" id="squid-tracks"></div>
            </div>
          </div>
        </section>

        <section class="panel kboard" id="kboard">
          <div class="ph">K-Board Cue</div>
          <div class="cue" id="kcue"></div>
        </section>
      </div>
    </div>

    <!-- ===================== BOTTOM ===================== -->
    <div class="bottom">
      <section class="panel actions">
        <div class="ph">Conductor Journal <span class="tag">recent decisions</span></div>
        <div class="action-list" id="actions"></div>
      </section>

      <section class="panel raw-panel" id="rawPanel">
        <div class="ph">Raw State <span class="toggle" id="rawToggle">HIDE</span></div>
        <pre id="raw">connecting&hellip;</pre>
      </section>
    </div>
  </div>

<script>
  /* ============================================================
     CONSTANTS / HELPERS — musical semantics
     ============================================================ */
  const SECTIONS = ["intro","verse","build","drop","breakdown","outro"];
  // arc heights = the dramatic curve of a set (0..1) — Editorial's SECTION_CURVE
  const SECTION_CURVE = { intro:0.18, verse:0.42, build:0.70, drop:1.0, breakdown:0.34, outro:0.14 };
  const ENERGY_ORDER = ["low","medium","high"];
  const ENERGY_FILL = { low:0.34, medium:0.66, high:1.0 };
  const ENERGY_TICKS = { low:2, medium:4, high:6 };

  // Energy -> accent palette (cool at low, hot at high)
  const ENERGY_THEME = {
    low:    { accent:"#39b6ff", accent2:"#46f0c0", soft:"rgba(57,182,255,0.16)",  glow:"rgba(57,182,255,0.50)" },
    medium: { accent:"#a06bff", accent2:"#ff6ad5", soft:"rgba(160,107,255,0.17)", glow:"rgba(160,107,255,0.52)" },
    high:   { accent:"#ff2e88", accent2:"#ff6a3d", soft:"rgba(255,46,136,0.18)",  glow:"rgba(255,46,136,0.55)" }
  };

  const VOICE_ROLES = ["melody","bass","chord","pad"];
  const TRACK_NAMES = ["KICK","PERC","HATS","SNARE","BASS","SUB","CHORD","LEAD"];
  const ROLE_COLOR = { rhythm:{h:162,s:78,l:52}, bass:{h:224,s:88,l:64}, leads:{h:330,s:92,l:60} };
  function trackRole(t){ if(t<=3) return "rhythm"; if(t<=5) return "bass"; return "leads"; }
  function hsl(o, dl=0, da=1){ return `hsla(${o.h}, ${o.s}%, ${Math.max(8, Math.min(72, o.l + dl))}%, ${da})`; }
  function midiName(n){
    if(n === null || n === undefined) return null;
    const names=["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"];
    return names[((n%12)+12)%12] + (Math.floor(n/12) - 1);
  }
  const $ = (id) => document.getElementById(id);

  /* ============================================================
     ONE-TIME SCAFFOLD (structure independent of state)
     ============================================================ */
  (function scaffold(){
    // section rotary ticks (one per section, swept over 270deg)
    const N = SECTIONS.length;
    let th = "";
    for(let i=0;i<N;i++){
      const ang = -135 + (i/(N-1))*270;
      th += `<i style="transform:translate(-50%,-100%) rotate(${ang}deg)"></i>`;
    }
    $("rotary-ticks").innerHTML = th;

    // SECTION ARC segments (dramatic-curve heights + travelling pin)
    const arc = $("arc-track");
    arc.innerHTML = "";
    SECTIONS.forEach(s => {
      const seg = document.createElement("div");
      seg.className = "arc-seg"; seg.dataset.section = s;
      seg.innerHTML =
        `<div class="fill" style="height:${Math.round(SECTION_CURVE[s]*100)}%"></div>` +
        `<div class="pin"></div><div class="lab">${s}</div>`;
      arc.appendChild(seg);
    });

    // squid tracks (8 lamps)
    $("squid-tracks").innerHTML = Array.from({length:8}, () => "<i></i>").join("");

    // raw panel toggle (on by default)
    const panel = $("rawPanel"), toggle = $("rawToggle");
    toggle.addEventListener("click", () => {
      panel.classList.toggle("collapsed");
      toggle.textContent = panel.classList.contains("collapsed") ? "SHOW" : "HIDE";
    });
  })();

  /* ============================================================
     RENDER — single source of truth, drives every visual.
     Driven by the SSE stream: es.onmessage = e => render(JSON.parse(e.data))
     ============================================================ */
  function render(s){
    if(!s) return;
    window.__lastState = s;
    applyTheme(s.energy || "low");
    renderTransport(s);
    renderSectionArc(s);
    renderStatus(s);
    renderStrips(s);
    renderMatrix(s);
    renderEnergy(s);
    renderDevices(s);
    renderRig(s);
    renderKboard(s.user_input);
    renderActions(s.last_actions || []);
    renderControls(s);
    $("raw").innerHTML = syntaxHighlight(JSON.stringify(s, null, 2));
  }

  function applyTheme(energy){
    const t = ENERGY_THEME[energy] || ENERGY_THEME.low;
    const r = document.documentElement.style;
    r.setProperty("--accent", t.accent);
    r.setProperty("--accent-2", t.accent2);
    r.setProperty("--accent-soft", t.soft);
    r.setProperty("--accent-glow", t.glow);
  }

  function renderTransport(s){
    $("bpm").textContent = s.bpm != null ? Number(s.bpm).toFixed(1) : "–";
    $("bar").textContent = s.bar != null ? s.bar : "–";
    const bsc = s.bars_since_change != null ? s.bars_since_change : 0;
    $("bsc").innerHTML = bsc + ' <small>bars</small>';
    $("sectionTag").textContent = (s.section || "—").toUpperCase();

    const dur = s.bpm ? (60 / s.bpm) : 0.5;
    $("beat").style.setProperty("--beat-dur", dur.toFixed(3) + "s");

    const ticks = $("phaseTicks");
    ticks.innerHTML = "";
    const filled = Math.max(0, Math.min(8, bsc));
    for(let i=0;i<8;i++){
      const tk = document.createElement("div");
      tk.className = "tk" + (i < filled ? " on" : "");
      ticks.appendChild(tk);
    }
    $("phaseCap").textContent = bsc >= 8 ? "decision due" : (8 - bsc) + " bars to decision";
  }

  /* SECTION ARC + rotary section knob + energy ticks */
  function renderSectionArc(s){
    const section = s.section;
    const curIdx = SECTIONS.indexOf(section);
    document.querySelectorAll(".arc-seg").forEach(seg => {
      const idx = SECTIONS.indexOf(seg.dataset.section);
      seg.classList.toggle("active", seg.dataset.section === section);
      seg.classList.toggle("past", curIdx >= 0 && idx < curIdx);
    });
    $("section").textContent = (section || "—").toUpperCase();
    $("arc-now").textContent = (section || "—").toUpperCase();

    // rotary section knob sweeps intro -> outro
    const secIdx = Math.max(0, curIdx);
    $("section-rotary").style.setProperty("--val", (SECTIONS.length > 1 ? secIdx/(SECTIONS.length-1) : 0));

    // energy ticks under the arc
    const lit = ENERGY_TICKS[s.energy] || 0;
    document.querySelectorAll("#energy-ticks .etk").forEach((tk,i) => tk.classList.toggle("lit", i < lit));
  }

  function renderStatus(s){
    $("targetChip").textContent = (s.performance_target || "—").toUpperCase();
    const muted = !!s.muted;
    // The single mute carrier the smoke test reads: body dataset + banner + button.
    document.body.dataset.muted = muted ? "true" : "false";
    $("muted-banner").classList.toggle("on", muted);
    $("mute-btn").classList.toggle("muted", muted);
  }

  /* VOICE CHANNEL STRIPS — role -> device -> live note -> fader/LED -> lamp */
  function renderStrips(s){
    const va = s.voice_assignments || {};
    const energy = s.energy || "low";
    const baseLevel = { low:0.34, medium:0.62, high:0.9 }[energy] || 0.5;
    const muted = !!s.muted;
    const accentFor = i => `hsl(${[42,224,330,162][i]}, 80%, 60%)`;

    function cueFor(dev){
      if(dev === "pro2" && s.pro2_note != null) return `note <b>${midiName(s.pro2_note)}</b>`;
      if(dev === "prophet6" && Array.isArray(s.prophet6_notes) && s.prophet6_notes.length)
        return "chord <b>" + s.prophet6_notes.map(midiName).join(" ") + "</b>";
      if((dev === "volca" || dev === "volcas") && s.volca_last) return `<b>${s.volca_last}</b>`;
      return null;
    }

    let html = "";
    VOICE_ROLES.forEach((role, i) => {
      const dev = va[role] || "—";
      const accent = accentFor(i);
      const cue = cueFor(dev);
      const lvl = muted ? 0.06 : Math.min(1, Math.max(0.12, baseLevel + (i-1.5)*0.06 + (cue?0.1:0)));
      const ledN = Math.round(lvl * 8);
      let ladder = "";
      for(let k=0;k<8;k++){
        const on = k < ledN;
        const cls = k>=7 ? "peak" : (k>=5 ? "warn" : "");
        ladder += `<i class="${on?"on "+cls:""}"></i>`;
      }
      const stat = muted ? "MUTE" : (cue ? "SIGNAL" : "ARMED");
      const statCls = muted ? "mute" : (cue ? "signal" : "");
      html += `
        <div class="strip" style="--saccent:${accent}">
          <div class="strip-head">
            <span class="strip-role">${role}</span>
            <span class="strip-num">CH ${i+1}</span>
          </div>
          <div class="strip-device">${String(dev).toUpperCase()}</div>
          <div class="strip-now">${cue || '<span class="idle">'+(muted?'muted':'idle')+'</span>'}</div>
          <div class="strip-body">
            <div class="ladder">${ladder}</div>
            <div class="fader-track"><div class="fader-cap" style="--pos:${lvl.toFixed(2)}"></div></div>
          </div>
          <div class="strip-foot">
            <span class="mini-led ${(cue && !muted)?"on":""}"></span>
            <span class="strip-stat ${statCls}">${stat}</span>
          </div>
        </div>`;
    });
    $("strips").innerHTML = html;
  }

  /* HERO MATRIX — climactic SCENES at the top of the grid; cross-hatched MPC */
  function renderMatrix(s){
    $("heroEnergy").textContent = (s.energy || "low").toUpperCase();

    const rail = $("trackRail");
    rail.innerHTML = "";
    for(let t=0;t<8;t++){
      const role = trackRole(t);
      const el = document.createElement("div");
      el.className = "track-lbl role-" + role;
      el.innerHTML = `<div class="tn">${t} ${TRACK_NAMES[t]}</div><div class="tr">${role}</div>`;
      rail.appendChild(el);
    }

    const active = new Set((s.active_clips || []).map(c => c[0] + ":" + c[1]));
    const mpc = new Set((s.mpc_active_clips || []).map(c => c[0] + ":" + c[1]));

    const m = $("matrix");
    m.innerHTML = "";
    for(let t=0;t<8;t++){
      const role = trackRole(t);
      for(let scene=0; scene<8; scene++){
        const cell = document.createElement("div");
        const key = t + ":" + scene;
        const isActive = active.has(key);
        const isMpc = mpc.has(key);
        let cls = "cell role-" + role;
        if(isActive) cls += " active";
        if(isMpc) cls += " mpc";
        cell.className = cls;
        if(isMpc){
          cell.innerHTML = `<span class="glyph">MPC</span>`;
        } else if(isActive){
          const b = scene / 7;
          const rc = ROLE_COLOR[role];
          cell.style.setProperty("--b", b.toFixed(2));
          cell.style.setProperty("--cell-hi", hsl(rc, 14 + b*16, 0.96));
          cell.style.setProperty("--cell-lo", hsl(rc, -20 + b*8, 0.55));
          cell.style.setProperty("--cell-edge", hsl(rc, 18, 0.95));
          cell.style.setProperty("--cell-glow", hsl(rc, 8, 0.55));
          cell.innerHTML = `<span class="glyph">${t}&middot;${scene}</span>`;
        }
        m.appendChild(cell);
      }
    }

    const sceneRail = $("sceneRail");
    sceneRail.innerHTML = "";
    let maxScene = -1;
    (s.active_clips || []).forEach(c => { if(c[1] > maxScene) maxScene = c[1]; });
    for(let scene=0; scene<8; scene++){
      const el = document.createElement("div");
      el.className = "scene-lbl" + (scene === maxScene ? " cur" : "");
      const band = scene<=1 ? "sparse" : scene<=3 ? "med" : scene<=5 ? "full" : "climax";
      el.textContent = "S" + scene;
      el.title = band;
      sceneRail.appendChild(el);
    }

    const total = (s.active_clips || []).length + (s.mpc_active_clips || []).length;
    $("clipCount").textContent = total;
  }

  /* ENERGY rotary KNOB + green->amber->red LED ladder */
  function renderEnergy(s){
    const energy = s.energy || "low";
    $("energy").textContent = energy.toUpperCase();
    $("energySection").textContent = (s.section || "—") + " phase";
    $("energyTarget").textContent = (s.performance_target || "—").toUpperCase();

    // rotary energy knob sweeps low->high
    const ei = Math.max(0, ENERGY_ORDER.indexOf(energy));
    $("energy-rotary").style.setProperty("--val", (ENERGY_ORDER.length > 1 ? ei/(ENERGY_ORDER.length-1) : 0));

    const vu = $("vu");
    vu.innerHTML = "";
    const Nled = 14;
    const fill = ENERGY_FILL[energy] != null ? ENERGY_FILL[energy] : 0.3;
    const onCount = Math.round(Nled * fill);
    for(let i=0;i<Nled;i++){
      const led = document.createElement("div");
      const f = i / (Nled - 1);
      const band = f < 0.6 ? "green" : (f < 0.85 ? "amber" : "red");
      led.className = "seg-led" + (i < onCount ? " on " + band : "");
      vu.appendChild(led);
    }
  }

  function renderDevices(s){
    const feed = $("deviceFeed");
    feed.innerHTML = "";
    const rows = [];
    if(s.prophet6_notes && s.prophet6_notes.length){
      rows.push(["Prophet-6", s.prophet6_notes.map(n => `<span class="notepill">${midiName(n)}</span>`).join("")]);
    } else rows.push(["Prophet-6", null]);
    if(s.pro2_note != null){
      rows.push(["Pro 2", `<span class="notepill lead">${midiName(s.pro2_note)}</span>`]);
    } else rows.push(["Pro 2", null]);
    rows.push(["Volca", s.volca_last ? `<span>${s.volca_last}</span>` : null]);

    rows.forEach(([name, val]) => {
      const d = document.createElement("div");
      d.className = "dev";
      d.innerHTML = `<div class="dn">${name}</div><div class="dv ${val?'':'empty'}">${val || "idle"}</div>`;
      feed.appendChild(d);
    });
  }

  /* DJ rig: CDJ decks, crossfader, squid mute tiles */
  function renderRig(s){
    function deck(trackId, bpm, trackNode, bpmNode){
      const tn = $(trackNode), bn = $(bpmNode);
      if(trackId == null){ tn.textContent = "no track"; tn.className = "dv"; bn.textContent = "—"; }
      else { tn.textContent = "TRK " + trackId; tn.className = "dv live";
             bn.textContent = (bpm != null ? Number(bpm).toFixed(1) + " BPM" : "—"); }
    }
    deck(s.cdj_a_track, s.cdj_a_bpm, "cdj-a-track", "cdj-a-bpm");
    deck(s.cdj_b_track, s.cdj_b_bpm, "cdj-b-track", "cdj-b-bpm");
    const xf = (typeof s.crossfader_position === "number") ? s.crossfader_position : 0.5;
    $("xf-knob").style.setProperty("--p", xf);

    const muted = new Set(s.squid_muted_tracks || []);
    const patterns = s.squid_patterns || {};
    const st = $("squid-tracks").children;
    for(let i=0;i<st.length;i++){
      const mtd = muted.has(i);
      st[i].className = mtd ? "muted" : "";
      st[i].title = mtd ? `track ${i} muted` : (patterns[i] != null ? `pattern ${patterns[i]}` : `track ${i}`);
    }
  }

  /* K-board cue with designed pull-quote empty state */
  function renderKboard(input){
    const cue = $("kcue"), panel = $("kboard");
    if(input && input.trim()){
      cue.className = "cue";
      cue.innerHTML = `<span class="quote">&ldquo;</span>${input}<span class="quote">&rdquo;</span>`;
      panel.classList.add("has-input");
    } else {
      cue.className = "cue empty";
      cue.textContent = "no live performer input — conductor running autonomously";
      panel.classList.remove("has-input");
    }
  }

  /* Conductor journal — numbered, newest first, with tokens emphasized */
  function renderActions(actions){
    const list = $("actions");
    list.innerHTML = "";
    const recent = actions.slice(-6).reverse();
    if(!recent.length){
      list.innerHTML = `<div class="act"><span class="av">awaiting first decision&hellip;</span></div>`;
      return;
    }
    recent.forEach((a, i) => {
      const el = document.createElement("div");
      el.className = "act" + (i === 0 ? " fresh" : "");
      const html = a.replace(/(\([^)]*\)|\[[^\]]*\]|\b(low|medium|high|intro|verse|build|drop|breakdown|outro)\b)/g, "<b>$1</b>");
      el.innerHTML = `<span class="ai">${String(recent.length - i).padStart(2,"0")}</span><span class="av">${html}</span>`;
      list.appendChild(el);
    });
  }

  /* Mark which override buttons match the live section/energy */
  function renderControls(s){
    document.querySelectorAll(".ov-section").forEach(b =>
      b.classList.toggle("cur", b.dataset.section === s.section));
    document.querySelectorAll(".ov-energy").forEach(b =>
      b.classList.toggle("cur", b.dataset.energy === s.energy));
  }

  /* Syntax-highlighted JSON */
  function syntaxHighlight(json){
    json = json.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    return json.replace(
      /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g,
      (match) => {
        let cls = "jn";
        if(/^"/.test(match)) cls = /:$/.test(match) ? "jk" : "js";
        else if(/true|false/.test(match)) cls = "jb";
        else if(/null/.test(match)) cls = "jnull";
        return `<span class="${cls}">${match}</span>`;
      }
    );
  }

  /* ============================================================
     SSE wiring — subscribe to the live SessionState stream.
     ============================================================ */
  const es = new EventSource("/state");
  es.onmessage = (ev) => { try { render(JSON.parse(ev.data)); } catch (e) {} };
</script>
</body>
</html>
"""
)

__all__ = ["create_app", "serve", "SSE_INTERVAL_S", "INTENT_KINDS"]
