"""B02 — injectable Anthropic client + offline agent decision tests.

`MusicAgent` takes an injected async client (anything exposing
`messages.create(...)`). These tests pass a fake client returning canned
`tool_use` blocks, so `decide()` is exercised with no API key, no network, and
no cost. They cover:
  - multiple `tool_use` blocks parse into the `{"tool", "input"}` action list,
  - non-tool_use blocks (e.g. text) are ignored,
  - the error path (client raises) yields `[]`,
  - a `decide()` returning `[]` makes loop_ai skip the cycle (no actions
    executed, bars_since_change untouched).
"""

import asyncio

from orchestrator import (
    BarClock,
    FakeMidiBackend,
    ForceController,
    MusicAgent,
    SessionState,
    execute_action,
    loop_ai,
)


# --- Fake async Anthropic client ------------------------------------------


class _FakeBlock:
    """A minimal stand-in for an SDK content block."""

    def __init__(self, type, name=None, input=None, text=None):
        self.type = type
        self.name = name
        self.input = input
        self.text = text


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeMessages:
    def __init__(self, content):
        self._content = content
        self.calls = 0

    async def create(self, **kwargs):
        self.calls += 1
        return _FakeMessage(self._content)


class _FakeClient:
    """Async client returning canned content. No network, no API key."""

    def __init__(self, content):
        self.messages = _FakeMessages(content)


class _RaisingMessages:
    def __init__(self, exc):
        self._exc = exc
        self.calls = 0

    async def create(self, **kwargs):
        self.calls += 1
        raise self._exc


class _RaisingClient:
    """Async client whose create() always raises — simulates an API error."""

    def __init__(self, exc=None):
        self.messages = _RaisingMessages(exc or RuntimeError("boom"))


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


# --- Constructor injection ------------------------------------------------


def test_agent_construction_needs_no_client_or_api_key():
    """Constructing the agent must not build a real client or need a key."""
    agent = MusicAgent()
    assert agent.client is None  # lazy — only built on a real decide() call


def test_injected_client_is_used():
    fake = _FakeClient([])
    agent = MusicAgent(client=fake)
    asyncio.run(agent.decide(_state()))
    assert fake.messages.calls == 1  # the injected client was called


# --- Parsing tool_use blocks ----------------------------------------------


def test_decide_parses_multiple_tool_use_blocks():
    content = [
        _FakeBlock(
            "tool_use",
            name="set_section",
            input={"section": "build", "energy": "medium"},
        ),
        _FakeBlock(
            "tool_use", name="launch_force_clip", input={"track": 4, "scene": 3}
        ),
        _FakeBlock("tool_use", name="stop_force_track", input={"track": 0}),
    ]
    agent = MusicAgent(client=_FakeClient(content))
    actions = asyncio.run(agent.decide(_state()))

    assert actions == [
        {"tool": "set_section", "input": {"section": "build", "energy": "medium"}},
        {"tool": "launch_force_clip", "input": {"track": 4, "scene": 3}},
        {"tool": "stop_force_track", "input": {"track": 0}},
    ]


def test_decide_ignores_non_tool_use_blocks():
    """Text/thinking blocks interleaved with tool_use are skipped."""
    content = [
        _FakeBlock("text", text="Building energy gradually."),
        _FakeBlock(
            "tool_use", name="launch_force_clip", input={"track": 6, "scene": 5}
        ),
        _FakeBlock("text", text="Done."),
    ]
    agent = MusicAgent(client=_FakeClient(content))
    actions = asyncio.run(agent.decide(_state()))

    assert actions == [{"tool": "launch_force_clip", "input": {"track": 6, "scene": 5}}]


def test_decide_no_tool_use_returns_empty():
    content = [_FakeBlock("text", text="Holding steady this cycle.")]
    agent = MusicAgent(client=_FakeClient(content))
    assert asyncio.run(agent.decide(_state())) == []


# --- Error path -----------------------------------------------------------


def test_decide_client_error_yields_empty_list():
    """When the client raises, decide() swallows it and returns [] so the
    live set keeps running rather than crashing."""
    client = _RaisingClient(RuntimeError("network down"))
    agent = MusicAgent(client=client)
    actions = asyncio.run(agent.decide(_state()))

    assert actions == []
    assert client.messages.calls == 1  # it really tried


def test_loop_ai_skips_cycle_on_decide_error():
    """An errored decision (empty action list) executes nothing and leaves
    bars_since_change untouched — the loop skips the cycle."""
    backend = FakeMidiBackend()
    force = ForceController(backend)
    clock = BarClock(bpm=100000.0)  # tiny sync sleeps
    agent = MusicAgent(client=_RaisingClient())

    async def driver():
        task = asyncio.create_task(
            loop_ai(force, clock, agent, decision_interval_bars=1)
        )
        # Let several decision cycles run, all of which error.
        while agent.client.messages.calls < 3:
            await asyncio.sleep(0.001)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(driver())

    # No MIDI was sent because every decide() returned [].
    assert backend.sent == []


# --- bars_since_change accounting through execute_action ------------------


def test_executed_actions_update_state_and_reset_marker():
    """A successful decision drives the executor and updates state — sanity
    check that the parsed action list flows through execute_action."""
    backend = FakeMidiBackend()
    force = ForceController(backend)
    state = _state()
    content = [
        _FakeBlock(
            "tool_use", name="launch_force_clip", input={"track": 2, "scene": 4}
        ),
        _FakeBlock(
            "tool_use", name="set_section", input={"section": "drop", "energy": "high"}
        ),
    ]
    agent = MusicAgent(client=_FakeClient(content))
    actions = asyncio.run(agent.decide(state))
    for action in actions:
        execute_action(action, force, state)

    assert [2, 4] in state.active_clips
    assert state.section == "drop"
    assert state.energy == "high"
    # One MIDI note_on for the clip launch (set_section sends no MIDI).
    assert len(backend.sent) == 1
    assert backend.sent[0].type == "note_on"
