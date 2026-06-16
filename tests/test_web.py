"""B62 web dashboard tests — the FastAPI + htmx live dashboard.

Acceptance (ROADMAP B62): `TestClient` tests for `/state` and `/intent` — assert
the live SessionState is served and that an intent override is applied/queued
onto the SHARED SessionControl the loop reads. No server is started (the
TestClient drives the ASGI app in-process), no real MIDI, no Anthropic call.

Also guards the dependency-hygiene contract: the core package imports WITHOUT
fastapi/uvicorn (web deps are an optional extra + the web module is import-
guarded), and importing the web module without fastapi raises a clear error.
"""

import asyncio
import builtins
import importlib
import sys

import pytest

from orchestrator import (
    ENERGIES,
    INTENT_KINDS,
    SECTIONS,
    BarClock,
    FakeMidiBackend,
    ForceController,
    MusicAgent,
    SessionControl,
    SessionState,
    loop_ai,
)


class _Block:
    def __init__(self, type, name=None, input=None):
        self.type = type
        self.name = name
        self.input = input


class _Message:
    def __init__(self, content):
        self.content = content


class _SetSectionClient:
    """Canned client whose every decision calls set_section(build/high)."""

    def __init__(self):
        self.messages = self
        self.calls = 0

    def with_options(self, **kwargs):
        return self

    async def create(self, **kwargs):
        self.calls += 1
        return _Message(
            [_Block("tool_use", "set_section", {"section": "build", "energy": "high"})]
        )


class _NoOpClient:
    """Canned client that decides nothing (no tool calls) every cycle — so a web
    override applied at the top of the cycle SURVIVES (the AI never overwrites
    it)."""

    def __init__(self):
        self.messages = self
        self.calls = 0

    def with_options(self, **kwargs):
        return self

    async def create(self, **kwargs):
        self.calls += 1
        return _Message([])  # no tool_use blocks → no actions


@pytest.fixture
def control():
    """A SessionControl with a known live state, shared loop↔web."""
    return SessionControl(
        SessionState(
            bpm=124.0, bar=8, bars_since_change=8, section="verse", energy="low"
        )
    )


@pytest.fixture
def client(control):
    """A TestClient over the app bound to `control` (in-process, no server)."""
    from fastapi.testclient import TestClient

    from orchestrator.web import create_app

    return TestClient(create_app(control))


# --- /state : the live SessionState is served ------------------------------


def test_state_json_serves_live_state(client, control):
    """`/state.json` returns the live SessionState fields + the mute flag."""
    r = client.get("/state.json")
    assert r.status_code == 200
    body = r.json()
    assert body["bpm"] == 124.0
    assert body["bar"] == 8
    assert body["section"] == "verse"
    assert body["energy"] == "low"
    assert body["muted"] is False
    # Every SessionState field is present (it's a full snapshot, not a subset).
    for key in ("active_clips", "voice_assignments", "performance_target"):
        assert key in body


def test_state_json_reflects_later_mutation(client, control):
    """The endpoint serves the SHARED object live: mutate state, see it change."""
    control.state.section = "drop"
    control.state.bar = 40
    body = client.get("/state.json").json()
    assert body["section"] == "drop"
    assert body["bar"] == 40


def test_sse_event_carries_live_snapshot(control):
    """Each SSE frame is a well-formed `data: <json>\\n\\n` of the live state."""
    import json

    from orchestrator.web import _sse_event

    frame = _sse_event(control)
    assert frame.startswith("data: ")
    assert frame.endswith("\n\n")
    payload = json.loads(frame[len("data: ") :].strip())
    assert payload["section"] == "verse"
    assert payload["bpm"] == 124.0
    assert payload["muted"] is False
    # The frame reflects the live object: mutate + re-emit.
    control.state.section = "outro"
    payload2 = json.loads(_sse_event(control)[len("data: ") :].strip())
    assert payload2["section"] == "outro"


def test_snapshot_survives_container_resize_race(control, monkeypatch):
    """Issue 6: if asdict trips the 'changed size during iteration' RuntimeError
    (a loop-side container resizing mid-snapshot), _snapshot returns the last-good
    snapshot rather than 500-ing the endpoint."""
    import dataclasses

    from orchestrator.web import _snapshot

    # First read succeeds and caches a good snapshot.
    good = _snapshot(control)
    assert good["section"] == "verse"
    assert control._last_snapshot is not None

    # Now make EVERY asdict raise the resize RuntimeError. _snapshot must fall
    # back to the cached snapshot instead of propagating.
    def _boom(*args, **kwargs):
        raise RuntimeError("dictionary changed size during iteration")

    monkeypatch.setattr(dataclasses, "asdict", _boom)
    snap = _snapshot(control)  # must NOT raise
    assert snap["section"] == "verse"  # served the last-good snapshot
    assert snap["muted"] is False  # mute flag is still fresh (read separately)


def test_state_endpoint_streams_event_then_stops_on_disconnect(control):
    """`/state` returns an event-stream and ENDS cleanly when the client drops.

    Driven via the raw ASGI interface (a `receive` that signals `http.disconnect`
    after the first body chunk) so the otherwise-infinite SSE generator exits —
    the canonical way to test a streaming endpoint without hanging a test client.
    """
    import asyncio
    import json

    from orchestrator.web import create_app

    app = create_app(control)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/state",
        "headers": [],
        "query_string": b"",
    }
    received = []

    async def run():
        sent_disconnect = {"done": False}

        async def receive():
            # First poll: connected. After the body starts, signal disconnect so
            # the generator's `is_disconnected()` loop terminates.
            if not sent_disconnect["done"]:
                sent_disconnect["done"] = True
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            received.append(message)

        await asyncio.wait_for(app(scope, receive, send), timeout=5.0)

    asyncio.run(run())

    start = next(m for m in received if m["type"] == "http.response.start")
    assert start["status"] == 200
    headers = {k.decode(): v.decode() for k, v in start["headers"]}
    assert "text/event-stream" in headers["content-type"]
    bodies = [m["body"] for m in received if m["type"] == "http.response.body"]
    first = next(b for b in bodies if b.startswith(b"data: "))
    payload = json.loads(first[len(b"data: ") :].strip())
    assert payload["section"] == "verse"
    assert payload["muted"] is False


# --- /intent : a human override is applied / queued ------------------------


def test_intent_section_override_is_queued_and_applied(client, control):
    """POST /intent {section} queues onto the shared control; the loop applies it."""
    r = client.post("/intent", data={"kind": "section", "value": "drop"})
    assert r.status_code == 200
    assert r.json()["applied"] == {"kind": "section", "value": "drop"}

    # Not applied to live state until the loop drains it (queued, loop-owned).
    assert control.state.section == "verse"
    applied = control.apply_overrides()  # this is what loop_ai calls each cycle
    assert ("section", "drop") in applied
    assert control.state.section == "drop"
    # Applying an override resets the change counter, like an AI change does.
    assert control.state.bars_since_change == 0


def test_intent_energy_override_is_queued_and_applied(client, control):
    r = client.post("/intent", data={"kind": "energy", "value": "high"})
    assert r.status_code == 200
    assert control.apply_overrides() == [("energy", "high")]
    assert control.state.energy == "high"


def test_intent_mute_and_unmute_flip_the_flag(client, control):
    """mute/unmute take effect immediately on the shared control (not queued)."""
    assert control.muted is False

    r = client.post("/intent", data={"kind": "mute"})
    assert r.status_code == 200
    assert r.json()["muted"] is True
    assert control.muted is True
    # mute/unmute are not section/energy overrides — nothing queued to apply.
    assert control.apply_overrides() == []

    r = client.post("/intent", data={"kind": "unmute"})
    assert r.status_code == 200
    assert control.muted is False


def test_intent_rejects_unknown_kind(client):
    r = client.post("/intent", data={"kind": "explode"})
    assert r.status_code == 400
    assert "Unknown intent" in r.json()["detail"]


def test_intent_rejects_out_of_vocabulary_value(client):
    r = client.post("/intent", data={"kind": "section", "value": "chorus-bogus"})
    assert r.status_code == 400
    assert "Unknown section" in r.json()["detail"]


def test_intent_vocabulary_matches_config(control):
    """The override vocabulary is the config's single source of truth."""
    for s in SECTIONS:
        assert control.submit_intent("section", s) == ("section", s)
    for e in ENERGIES:
        assert control.submit_intent("energy", e) == ("energy", e)
    assert set(INTENT_KINDS) == {"section", "energy", "mute", "unmute"}


# --- the htmx frontend (per skin) -------------------------------------------
# The dashboard ships TWO interchangeable, self-contained skins (B62): the
# default "Performance HUD" and the "Studio Console". Each skin is a full page
# with its own CSS/JS, and EACH must independently satisfy the live contract
# (htmx + SSE + /intent override buttons + the live-data ids the smoke test
# reads). The checks below run for BOTH skins so neither can silently drift.

# The ids/attrs both skins must carry as live-data carriers (smoke-test contract).
_REQUIRED_IDS = (
    "bar",
    "bpm",
    "section",
    "energy",
    "bsc",
    "raw",
    "mute-btn",
    "muted-banner",
)


def _assert_valid_dashboard_page(html: str) -> None:
    """Every skin page must satisfy the same live contract."""
    assert "htmx.org" in html  # htmx is loaded
    assert 'new EventSource("/state")' in html  # subscribes to the SSE stream
    assert 'hx-post="/intent"' in html  # override buttons post to /intent
    # Section/energy override buttons carry the hx-vals the /intent endpoint
    # understands, generated from the config vocabulary (single source of truth).
    for s in SECTIONS:
        assert f'"kind":"section","value":"{s}"' in html
    for e in ENERGIES:
        assert f'"kind":"energy","value":"{e}"' in html
    # The mute/unmute button posts kind mute/unmute.
    assert 'id="mute-btn"' in html
    assert 'hx-post="/intent"' in html
    assert '"mute"' in html and '"unmute"' in html
    # The live-data ids the SSE render + smoke test drive.
    for live_id in _REQUIRED_IDS:
        assert f'id="{live_id}"' in html, f"missing live-data id #{live_id}"
    # Mute carriers: body dataset + banner-on + button-muted toggles.
    assert "document.body.dataset.muted" in html
    assert 'classList.toggle("on"' in html  # #muted-banner gains 'on' when muted
    assert 'classList.toggle("muted"' in html  # #mute-btn gains 'muted' when muted


@pytest.mark.parametrize("skin", ["hud", "console"])
def test_index_serves_single_file_htmx_page(client, skin):
    """`/?skin=<skin>` returns one self-contained HTML page satisfying the live
    contract — parametrized over BOTH skins (each is independently valid)."""
    r = client.get(f"/?skin={skin}")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    _assert_valid_dashboard_page(r.text)


def test_index_default_is_hud_skin(client):
    """`/` with no `?skin=` serves the default (hud) skin and is a valid page."""
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    _assert_valid_dashboard_page(html)
    # The default is the HUD, not the Console.
    assert "STUDIO CONSOLE MK" not in html


def test_index_unknown_skin_falls_back_to_default(client):
    """An unknown `?skin=` never errors — it falls back to the default skin."""
    r = client.get("/?skin=does-not-exist")
    assert r.status_code == 200
    html = r.text
    _assert_valid_dashboard_page(html)
    # Fell back to the HUD default, not the Console.
    assert "STUDIO CONSOLE MK" not in html


def test_index_configured_default_skin_is_served(control):
    """`create_app(..., default_skin="console")` serves Console when no `?skin=`
    is given, but `?skin=hud` still overrides it per request."""
    from fastapi.testclient import TestClient

    from orchestrator.web import create_app

    c = TestClient(create_app(control, default_skin="console"))
    assert "STUDIO CONSOLE MK" in c.get("/").text  # configured default applies
    assert "STUDIO CONSOLE MK" not in c.get("/?skin=hud").text  # query overrides


def test_skins_registry_keys_match_config():
    """The web_skins registry keys are exactly config.SKINS (one vocabulary)."""
    from orchestrator.config import SKINS as CONFIG_SKINS
    from orchestrator.web_skins import DEFAULT_SKIN, SKINS

    assert set(SKINS) == set(CONFIG_SKINS)
    assert DEFAULT_SKIN in SKINS


# --- dependency hygiene: optional + import-guarded -------------------------


def test_core_package_imports_without_web_deps():
    """The core package must import without fastapi pulled in (F17).

    A SUBPROCESS imports `orchestrator` in a fresh interpreter and asserts
    `"fastapi" not in sys.modules` — a real check that importing the CLI/loop
    surface never drags in the optional `web` extra. (Replaces the old
    `... or True` assertion, which verified nothing because fastapi is installed
    in the dev env and already imported by the time this test ran.)
    """
    import subprocess
    import sys as _sys

    code = (
        "import sys; import orchestrator; "
        "assert 'fastapi' not in sys.modules, "
        "'importing orchestrator pulled in fastapi'; "
        "assert 'uvicorn' not in sys.modules, "
        "'importing orchestrator pulled in uvicorn'; "
        "print('OK')"
    )
    result = subprocess.run(
        [_sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, (
        f"core package import pulled in web deps:\n{result.stdout}\n{result.stderr}"
    )
    assert "OK" in result.stdout

    # And the bridge object (SessionControl) lives in the dep-free state module,
    # not the web module, so the loop never needs the web extra to use it.
    import orchestrator

    assert hasattr(orchestrator, "loop_ai")
    assert hasattr(orchestrator, "SessionControl")
    assert orchestrator.SessionControl.__module__ == "orchestrator.state"


def test_web_module_import_guard_without_fastapi(monkeypatch):
    """Importing `orchestrator.web` without fastapi raises a clear RuntimeError."""
    # Drop the cached web module + fastapi so the guard's try/except re-runs.
    monkeypatch.delitem(sys.modules, "orchestrator.web", raising=False)
    for mod in list(sys.modules):
        if mod == "fastapi" or mod.startswith("fastapi."):
            monkeypatch.delitem(sys.modules, mod, raising=False)

    real_import = builtins.__import__

    def _no_fastapi(name, *args, **kwargs):
        if name == "fastapi" or name.startswith("fastapi."):
            raise ImportError("No module named 'fastapi'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_fastapi)

    with pytest.raises(RuntimeError, match="optional 'web' extra"):
        importlib.import_module("orchestrator.web")

    # Clean up so later tests re-import the real module.
    monkeypatch.undo()
    sys.modules.pop("orchestrator.web", None)
    importlib.import_module("orchestrator.web")


# --- loop ↔ web share ONE SessionControl -----------------------------------


def test_loop_shares_control_state_so_web_sees_decisions():
    """loop_ai(control=...) mutates control.state — the SAME object /state serves.

    The AI sets section=build/high; because the loop shares the control's state,
    a /state read (via TestClient) reflects it. No real client, no MIDI port.
    """
    from fastapi.testclient import TestClient

    from orchestrator.web import create_app

    backend = FakeMidiBackend()
    force = ForceController(backend)
    clock = BarClock(bpm=100000.0)  # tiny sync sleeps
    control = SessionControl(SessionState(bpm=0.0, bar=0, bars_since_change=0))
    agent = MusicAgent(client=_SetSectionClient())
    client = TestClient(create_app(control))

    async def driver():
        task = asyncio.create_task(
            loop_ai(force, clock, agent, decision_interval_bars=1, control=control)
        )
        while agent.client.calls < 2:
            await asyncio.sleep(0.001)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(driver())

    # The loop wrote the AI's section onto the shared state; /state serves it.
    body = client.get("/state.json").json()
    assert body["section"] == "build"
    assert body["energy"] == "high"


def test_loop_applies_web_intent_override():
    """An override queued via /intent is drained AND applied to live state by the
    running loop.

    Issue 7: the AI client is a NO-OP (no tool calls), so the override applied at
    the top of the cycle survives the cycle — letting us assert it actually
    reached state, not merely that the queue drained. (The old version used a
    client that forced section=build every cycle, so it could only check the
    queue emptied — an apply_overrides that drained WITHOUT writing state still
    passed.)
    """
    backend = FakeMidiBackend()
    force = ForceController(backend)
    clock = BarClock(bpm=100000.0)
    control = SessionControl(SessionState(bpm=0.0, bar=0, bars_since_change=0))
    # No-op AI: the human forces breakdown via /intent, applied at the TOP of a
    # cycle BEFORE the AI decides; the AI then does nothing, so it survives.
    agent = MusicAgent(client=_NoOpClient())

    captured = {}

    async def driver():
        task = asyncio.create_task(
            loop_ai(force, clock, agent, decision_interval_bars=1, control=control)
        )
        # Queue a human override; the loop drains + applies it on its next cycle.
        control.submit_intent("section", "breakdown")
        # Wait until the loop has both drained the queue AND written the override
        # onto live state. Capture bars_since_change at the instant the override
        # lands (apply_overrides resets it to 0 in the same cycle), since later
        # cycles of the still-running loop would increment it again.
        while control._pending or control.state.section != "breakdown":
            await asyncio.sleep(0.001)
        captured["bars_since_change"] = control.state.bars_since_change
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(driver())
    # The override was drained (queue empty) AND applied to live state — proving
    # the loop did both, not just one.
    assert control._pending == []
    assert control.state.section == "breakdown"
    # Applying a web override resets the change counter, like an AI change does —
    # captured at the cycle it landed.
    assert captured["bars_since_change"] == 0


def test_loop_muted_skips_ai_decision():
    """While control.muted, loop_ai advances but does NOT call the AI."""
    backend = FakeMidiBackend()
    force = ForceController(backend)
    clock = BarClock(bpm=100000.0)
    control = SessionControl(SessionState(bpm=0.0, bar=0, bars_since_change=0))
    control.submit_intent("mute")  # muted before the loop starts
    agent = MusicAgent(client=_SetSectionClient())

    async def driver():
        task = asyncio.create_task(
            loop_ai(force, clock, agent, decision_interval_bars=1, control=control)
        )
        # Let several cycles run while muted.
        for _ in range(50):
            await asyncio.sleep(0.001)
            if control.state.bar > 3:
                break
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(driver())
    # The clock advanced (bars passed) but the AI was never asked while muted.
    assert agent.client.calls == 0
    assert control.state.bar >= 1
