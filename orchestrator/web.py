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


# --- single-file htmx frontend --------------------------------------------
# Status dashboard (subscribes to /state via SSE) + a few override buttons that
# POST to /intent via htmx. Kept inline so the whole UI is one Python string —
# no static dir, no build step, no templating engine.
_SECTION_BUTTONS = "".join(
    f'<button hx-post="/intent" hx-vals=\'{{"kind":"section","value":"{s}"}}\' '
    f'hx-swap="none">{s}</button>'
    for s in SECTIONS
)
_ENERGY_BUTTONS = "".join(
    f'<button hx-post="/intent" hx-vals=\'{{"kind":"energy","value":"{e}"}}\' '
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
  :root { color-scheme: dark; }
  body { font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
         background:#0e0f13; color:#e6e6ea; margin:0; padding:1.5rem; }
  h1 { font-size:1.1rem; letter-spacing:.04em; margin:0 0 1rem; color:#9aa0ff; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
          gap:.75rem; margin-bottom:1.5rem; }
  .card { background:#171922; border:1px solid #262a38; border-radius:10px;
          padding:.75rem .9rem; }
  .card .k { font-size:.7rem; text-transform:uppercase; letter-spacing:.08em;
             color:#6b7080; }
  .card .v { font-size:1.4rem; margin-top:.2rem; }
  .section h2 { font-size:.8rem; text-transform:uppercase; letter-spacing:.08em;
                color:#6b7080; margin:1.2rem 0 .5rem; }
  button { background:#1f2330; color:#e6e6ea; border:1px solid #333a4d;
           border-radius:8px; padding:.5rem .8rem; margin:.2rem; cursor:pointer;
           font:inherit; }
  button:hover { background:#2a3043; }
  #mute-btn.muted { background:#5a2330; border-color:#a23; color:#ffd; }
  pre { background:#11131a; border:1px solid #222633; border-radius:10px;
        padding:.9rem; overflow:auto; font-size:.78rem; color:#aeb4c6; }
  .muted-banner { display:none; background:#5a2330; color:#ffd; padding:.5rem .8rem;
                  border-radius:8px; margin-bottom:1rem; }
  .muted-banner.on { display:block; }
</style>
</head>
<body>
  <h1>AI MUSIC ORCHESTRATOR — LIVE</h1>
  <div id="muted-banner" class="muted-banner">AI MUTED — the human has the wheel.</div>

  <div class="grid">
    <div class="card"><div class="k">bar</div><div class="v" id="bar">–</div></div>
    <div class="card"><div class="k">bpm</div><div class="v" id="bpm">–</div></div>
    <div class="card"><div class="k">section</div><div class="v" id="section">–</div></div>
    <div class="card"><div class="k">energy</div><div class="v" id="energy">–</div></div>
    <div class="card"><div class="k">bars since change</div><div class="v" id="bsc">–</div></div>
  </div>

  <div class="section">
    <h2>force section</h2>
    """
    + _SECTION_BUTTONS
    + """
  </div>
  <div class="section">
    <h2>force energy</h2>
    """
    + _ENERGY_BUTTONS
    + """
  </div>
  <div class="section">
    <h2>ai</h2>
    <button id="mute-btn" hx-post="/intent"
            hx-vals='js:{kind: document.body.dataset.muted === "true" ? "unmute" : "mute"}'
            hx-swap="none">mute / unmute AI</button>
  </div>

  <div class="section">
    <h2>raw state</h2>
    <pre id="raw">connecting…</pre>
  </div>

  <script>
    const $ = (id) => document.getElementById(id);
    function render(s) {
      $("bar").textContent = s.bar;
      $("bpm").textContent = (s.bpm || 0).toFixed(1);
      $("section").textContent = s.section;
      $("energy").textContent = s.energy;
      $("bsc").textContent = s.bars_since_change;
      $("raw").textContent = JSON.stringify(s, null, 2);
      const muted = !!s.muted;
      document.body.dataset.muted = muted ? "true" : "false";
      $("muted-banner").classList.toggle("on", muted);
      $("mute-btn").classList.toggle("muted", muted);
    }
    const es = new EventSource("/state");
    es.onmessage = (ev) => { try { render(JSON.parse(ev.data)); } catch (e) {} };
  </script>
</body>
</html>
"""
)

__all__ = ["create_app", "serve", "SSE_INTERVAL_S", "INTENT_KINDS"]
