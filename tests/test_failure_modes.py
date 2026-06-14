"""B60 — live failure-mode handling.

On an API timeout/error mid-set the agent must NOT just crash or silently skip:
it falls back gracefully (replays the cached prior decision, or a safe no-op),
bounded by a watchdog so a hung/slow call can't block past the cycle window. It
also logs the exact `SessionState` Claude saw when it decided (PRD goal #4:
debuggable/inspectable).

These tests use fake/injected clients (a raising one, a hanging one, and a
canned-success one) — no API key, no network, no cost, no real hardware. They
cover:
  - the decision-input state is logged every cycle (the exact serialized state),
  - a successful non-empty decision is cached and replayed on a later failure,
  - a client ERROR replays the cached prior decision (graceful fallback),
  - a client TIMEOUT (call slower than the watchdog) replays the cached prior
    decision and the watchdog bounds the wait,
  - with no cached decision yet, a failure falls back to a safe no-op ([]),
  - a quiet (empty) successful cycle does NOT erase the cached decision,
  - the per-request watchdog timeout is threaded to the client via with_options,
  - loop_ai keeps running across failures (replayed actions reach the backend).
"""

import asyncio
import time

from orchestrator import (
    BarClock,
    Config,
    FakeMidiBackend,
    ForceController,
    MusicAgent,
    SessionState,
    loop_ai,
)


# --- Fakes ------------------------------------------------------------------


class _Block:
    def __init__(self, type, name=None, input=None, text=None):
        self.type = type
        self.name = name
        self.input = input
        self.text = text


class _Message:
    def __init__(self, content):
        self.content = content


class _CannedMessages:
    """Returns canned content; records how many times create() was called and
    the timeout that with_options threaded through."""

    def __init__(self, content):
        self._content = content
        self.calls = 0

    async def create(self, **kwargs):
        self.calls += 1
        return _Message(self._content)


class _CannedClient:
    def __init__(self, content):
        self.messages = _CannedMessages(content)
        self.last_timeout = None

    def with_options(self, **kwargs):
        # Record the per-request timeout the agent set, then act as the same client.
        self.last_timeout = kwargs.get("timeout")
        return self


class _RaisingMessages:
    def __init__(self, exc):
        self._exc = exc
        self.calls = 0

    async def create(self, **kwargs):
        self.calls += 1
        raise self._exc


class _RaisingClient:
    def __init__(self, exc=None):
        self.messages = _RaisingMessages(exc or RuntimeError("network down"))

    def with_options(self, **kwargs):
        return self


class _HangingMessages:
    """create() sleeps far longer than any sane watchdog — simulates a wedged
    API call. The watchdog (asyncio.wait_for) must cancel it."""

    def __init__(self):
        self.calls = 0

    async def create(self, **kwargs):
        self.calls += 1
        await asyncio.sleep(3600)


class _HangingClient:
    def __init__(self):
        self.messages = _HangingMessages()

    def with_options(self, **kwargs):
        return self


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


def _launch(track, scene):
    return _Block(
        "tool_use", name="launch_force_clip", input={"track": track, "scene": scene}
    )


# --- Structured decision-input logging --------------------------------------


def test_decision_input_state_is_logged(capsys):
    """The exact SessionState Claude saw is logged before each decision."""
    agent = MusicAgent(client=_CannedClient([]))
    state = _state()
    state.section = "build"
    state.energy = "medium"
    asyncio.run(agent.decide(state))

    out = capsys.readouterr().out
    assert "DECISION_INPUT" in out
    assert "bar=0" in out
    # The serialized state (verbatim) is in the log — the same bytes sent.
    assert state.to_json() in out


def test_decision_input_logged_even_when_call_fails(capsys):
    """A call that then errors still leaves the decision-input record."""
    agent = MusicAgent(client=_RaisingClient())
    asyncio.run(agent.decide(_state()))

    out = capsys.readouterr().out
    assert "DECISION_INPUT" in out  # logged before the failing call


# --- Caching the last successful decision -----------------------------------


def test_successful_decision_is_cached():
    agent = MusicAgent(client=_CannedClient([_launch(2, 3)]))
    actions = asyncio.run(agent.decide(_state()))
    assert actions == [{"tool": "launch_force_clip", "input": {"track": 2, "scene": 3}}]
    assert agent.last_decision == actions  # cached for replay


def test_empty_successful_cycle_does_not_erase_cache():
    """A quiet 'hold steady' (no tool calls) must not wipe a good cached
    decision — otherwise one silent cycle erases what we'd replay on failure.

    F20: construct via MusicAgent(client=...) and pre-seed last_decision rather
    than assigning agent.client after construction — so the empty-decision branch
    runs against the REAL _ensure_client()/with_options timeout wiring.
    """
    agent = MusicAgent(client=_CannedClient([_Block("text", text="Holding steady.")]))
    agent.last_decision = [
        {"tool": "launch_force_clip", "input": {"track": 1, "scene": 1}}
    ]
    actions = asyncio.run(agent.decide(_state()))
    assert actions == []  # this cycle does nothing
    # but the cached prior decision is preserved
    assert agent.last_decision == [
        {"tool": "launch_force_clip", "input": {"track": 1, "scene": 1}}
    ]


# --- Graceful fallback: replay the cached prior decision --------------------


def test_error_replays_cached_prior_decision():
    """On a client error mid-set, the agent replays the last good decision
    rather than only skipping the cycle."""
    agent = MusicAgent(client=_RaisingClient())
    agent.last_decision = [
        {"tool": "set_pro3_param", "input": {"param": "cutoff", "value": 90}}
    ]
    actions = asyncio.run(agent.decide(_state()))
    assert actions == [
        {"tool": "set_pro3_param", "input": {"param": "cutoff", "value": 90}}
    ]


def test_timeout_replays_cached_prior_decision_within_watchdog():
    """A call slower than the watchdog times out, replays the cached decision,
    and returns promptly (does not block for the hung call's full duration)."""
    config = Config(decision_timeout_s=0.05)
    agent = MusicAgent(config=config, client=_HangingClient())
    agent.last_decision = [
        {"tool": "launch_force_clip", "input": {"track": 0, "scene": 0}}
    ]

    started = time.monotonic()
    actions = asyncio.run(agent.decide(_state()))
    elapsed = time.monotonic() - started

    assert actions == [{"tool": "launch_force_clip", "input": {"track": 0, "scene": 0}}]
    # The watchdog bounded the wait — nowhere near the 3600s the call would hang.
    assert elapsed < 2.0


def test_no_cache_yet_falls_back_to_safe_noop(capsys):
    """With nothing cached, a failure degrades to a safe no-op ([])."""
    agent = MusicAgent(client=_RaisingClient())
    actions = asyncio.run(agent.decide(_state()))
    assert actions == []
    assert "safe no-op" in capsys.readouterr().out


def test_timeout_with_no_cache_is_safe_noop():
    config = Config(decision_timeout_s=0.05)
    agent = MusicAgent(config=config, client=_HangingClient())
    actions = asyncio.run(agent.decide(_state()))
    assert actions == []


# --- Watchdog threading -----------------------------------------------------


def test_per_request_timeout_threaded_via_with_options():
    """The configured watchdog timeout is passed to the client per request."""
    config = Config(decision_timeout_s=3.5)
    client = _CannedClient([])
    agent = MusicAgent(config=config, client=client)
    asyncio.run(agent.decide(_state()))
    assert client.last_timeout == 3.5


# --- End-to-end: the set keeps running across failures ----------------------


def test_loop_ai_replays_cached_decision_on_failure():
    """After one good decision, an erroring client makes loop_ai REPLAY that
    decision (MIDI keeps flowing) instead of going silent — graceful fallback."""
    backend = FakeMidiBackend()
    force = ForceController(backend)
    clock = BarClock(bpm=100000.0)  # tiny sync sleeps

    # First decide() succeeds (caches a launch); subsequent ones raise.
    class _FlakyMessages:
        def __init__(self):
            self.calls = 0

        async def create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return _Message([_launch(0, 0)])
            raise RuntimeError("dropped mid-set")

    class _FlakyClient:
        def __init__(self):
            self.messages = _FlakyMessages()

        def with_options(self, **kwargs):
            return self

    agent = MusicAgent(client=_FlakyClient())

    async def driver():
        task = asyncio.create_task(
            loop_ai(force, clock, agent, decision_interval_bars=1)
        )
        while agent.client.messages.calls < 4:
            await asyncio.sleep(0.001)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(driver())

    # Every cycle launched clip (0, 0): the first from the real decision, the
    # rest replayed from cache on failure. So multiple note_on were sent — the
    # set kept playing rather than going silent.
    note_ons = [m for m in backend.sent if m.type == "note_on"]
    assert len(note_ons) >= 2  # replayed across failing cycles


# --- A structurally-valid but OUT-OF-RANGE tool call must not crash the loop -


def test_loop_ai_survives_out_of_range_force_clip():
    """Issue 5: a decision returning {launch_force_clip, track:99, scene:0} is
    well-formed JSON the model can emit (the tool schema's min/max is advisory),
    but force.launch_clip raises ValueError on track 99. Before the executor /
    loop guard this propagated out of loop_ai and killed the set on cycle one.
    The loop must instead warn-and-skip and KEEP ADVANCING — no exception escapes
    to asyncio.run.

    (Would have failed before the COMMIT 2 guard: the Force branch called
    force.launch_clip unguarded inside an unguarded action loop.)
    """
    backend = FakeMidiBackend()
    force = ForceController(backend)
    clock = BarClock(bpm=100000.0)  # tiny sync sleeps

    # Every decision is the same out-of-range Force launch — structurally valid
    # shape, out-of-range value. If the loop didn't guard it, the first cycle
    # would raise and the bar would never advance past it.
    class _OutOfRangeMessages:
        def __init__(self):
            self.calls = 0

        async def create(self, **kwargs):
            self.calls += 1
            return _Message(
                [
                    _Block(
                        "tool_use",
                        name="launch_force_clip",
                        input={"track": 99, "scene": 0},
                    )
                ]
            )

    class _OutOfRangeClient:
        def __init__(self):
            self.messages = _OutOfRangeMessages()

        def with_options(self, **kwargs):
            return self

    agent = MusicAgent(client=_OutOfRangeClient())

    escaped: list[BaseException] = []

    async def driver():
        task = asyncio.create_task(
            loop_ai(force, clock, agent, decision_interval_bars=1)
        )
        # Let the loop run several cycles; if a bad action escaped, awaiting the
        # task (or the task itself) would surface the exception.
        while agent.client.messages.calls < 4:
            await asyncio.sleep(0.001)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa: BLE001 - the thing we're proving can't happen
            escaped.append(e)

    asyncio.run(driver())

    # The loop kept advancing across multiple cycles (the AI was asked again and
    # again) and NO controller exception escaped it.
    assert agent.client.messages.calls >= 4
    assert escaped == []
    # The out-of-range clip never went to the wire (rejected before send) and was
    # never recorded as active — but the set survived.
    assert backend.sent == []
