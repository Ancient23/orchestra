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

from .state import INTENT_KINDS, SessionControl
from .web_skins import DEFAULT_SKIN, SKINS, WIRING_PAGES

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


def create_app(control: SessionControl, default_skin: str = DEFAULT_SKIN) -> "FastAPI":
    """Build the FastAPI app bound to the shared ``SessionControl``.

    The same ``control`` the orchestrator loop was handed, so ``/state`` serves
    the live object and ``/intent`` feeds overrides the loop reads. Pure wiring;
    no app-level state beyond the shared control.

    ``default_skin`` is the skin served when the request carries no ``?skin=``
    (the ``ORCH_SKIN``-configured default, threaded in by the CLI). Each skin is a
    full, self-contained page (its own CSS/JS) from ``web_skins.SKINS``; they all
    speak the same live contract (SSE ``/state`` + ``/intent`` overrides), so the
    page is purely a presentation choice.
    """
    # Defensive: an out-of-range configured default falls back to the package
    # default rather than 500-ing every "/" — `?skin=` is validated per request.
    if default_skin not in SKINS:
        default_skin = DEFAULT_SKIN
    app = FastAPI(title="AI Music Orchestrator")

    @app.get("/", response_class=HTMLResponse)
    async def index(skin: str | None = None) -> str:
        """Serve a skin page. ``?skin=`` overrides the configured default; an
        unknown skin falls back to the default (never errors)."""
        return SKINS.get(skin or default_skin, SKINS[default_skin])

    @app.get("/wiring", response_class=HTMLResponse)
    async def wiring(skin: str | None = None) -> str:
        """Serve the rack-wiring (patchbay) page for the active skin.

        Honors ``?skin=`` and the configured default EXACTLY like ``/`` does (an
        unknown skin falls back to the default, never errors). The page is a
        self-contained themed layout from ``web_skins.WIRING_PAGES``; it fetches
        its model from ``/wiring.json``.
        """
        chosen = skin or default_skin
        return WIRING_PAGES.get(chosen, WIRING_PAGES[default_skin])

    @app.get("/wiring.json")
    async def wiring_json() -> JSONResponse:
        """The structured wiring model: ``{devices, connections, auto_connected}``.

        ``auto_connected`` is live-detected via ``web_wiring.detect_connected()``,
        imported LAZILY here so web.py keeps its no-mido-at-import-load guarantee.
        ``detect_connected`` is itself guarded (a missing/erroring ``mido`` yields
        an empty set), but we ALSO wrap it so this endpoint never 500s on the
        dependency-free demo — ``auto_connected`` just comes back empty.
        """
        from .web_wiring import CONNECTIONS, DEVICES

        try:
            from .web_wiring import detect_connected

            auto = sorted(detect_connected())
        except Exception:
            auto = []
        return JSONResponse(
            {
                "devices": DEVICES,
                "connections": CONNECTIONS,
                "auto_connected": auto,
            }
        )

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


def serve(
    control: SessionControl,
    host: str = "127.0.0.1",
    port: int = 8000,
    default_skin: str = DEFAULT_SKIN,
) -> None:
    """Run the dashboard with uvicorn (blocking). Called from a worker thread.

    ``default_skin`` is the configured (``ORCH_SKIN``) skin served when a request
    carries no ``?skin=``; the switcher / query param still picks either skin
    per request.

    Imported lazily so a test that only needs the TestClient (which drives the
    ASGI app directly, no server) doesn't require uvicorn to be installed.
    """
    import uvicorn

    uvicorn.run(
        create_app(control, default_skin=default_skin),
        host=host,
        port=port,
        log_level="warning",
    )


__all__ = ["create_app", "serve", "SSE_INTERVAL_S", "INTENT_KINDS"]
