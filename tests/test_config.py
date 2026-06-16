"""B01 — config consolidation, model id, and prompt caching.

Verifies Config resolution (defaults + ORCH_* env overrides), the current
Claude model id, and that MusicAgent.decide sends a cache_control breakpoint on
the system block. No real Anthropic API call is made: the agent's client is
replaced with a recording stub.
"""

import asyncio

import pytest

from orchestrator import (
    DEFAULT_BPM,
    DECISION_INTERVAL_BARS,
    MODEL,
    Config,
    MusicAgent,
    SessionState,
    SYSTEM_PROMPT,
    TOOLS,
)


def test_model_id_is_current_opus():
    """B01 updates the model id off the starter's claude-opus-4-7."""
    assert MODEL == "claude-opus-4-8"
    assert Config().model == "claude-opus-4-8"


def test_config_defaults_match_module_constants():
    config = Config()
    assert config.bpm == DEFAULT_BPM
    assert config.decision_interval_bars == DECISION_INTERVAL_BARS
    assert config.force_port_hint == "Force"


def test_config_from_env_empty_uses_defaults():
    config = Config.from_env(env={})
    assert config == Config()


def test_config_from_env_applies_overrides_with_types():
    config = Config.from_env(
        env={
            "ORCH_MODEL": "claude-sonnet-4-6",
            "ORCH_DECISION_INTERVAL_BARS": "16",
            "ORCH_BPM": "128.5",
            "ORCH_FORCE_PORT_HINT": "Akai Force",
        }
    )
    assert config.model == "claude-sonnet-4-6"
    assert config.decision_interval_bars == 16  # coerced to int
    assert isinstance(config.decision_interval_bars, int)
    assert config.bpm == 128.5  # coerced to float
    assert isinstance(config.bpm, float)
    assert config.force_port_hint == "Akai Force"


def test_config_from_env_partial_override():
    config = Config.from_env(env={"ORCH_BPM": "90"})
    assert config.bpm == 90.0
    assert config.model == MODEL  # unspecified keys keep defaults


# --- Issue 4: range validation of numeric tunables + MIDI channels ----------
# Bad env values (a config typo) must fail FAST and CLEARLY at startup rather
# than crashing the loop on cycle one (ZeroDivisionError in clock.sync) or
# mid-set (a mido channel-range error). Both direct construction and from_env
# run __post_init__, so both fail fast.


def test_config_rejects_zero_decision_interval_bars():
    with pytest.raises(ValueError, match="decision_interval_bars"):
        Config(decision_interval_bars=0)
    with pytest.raises(ValueError, match="decision_interval_bars"):
        Config.from_env(env={"ORCH_DECISION_INTERVAL_BARS": "0"})


def test_config_rejects_non_positive_bpm():
    with pytest.raises(ValueError, match="bpm"):
        Config(bpm=0)
    with pytest.raises(ValueError, match="bpm"):
        Config(bpm=-124.0)
    with pytest.raises(ValueError, match="bpm"):
        Config.from_env(env={"ORCH_BPM": "0"})


def test_config_rejects_non_positive_decision_timeout():
    with pytest.raises(ValueError, match="decision_timeout_s"):
        Config(decision_timeout_s=0)
    with pytest.raises(ValueError, match="decision_timeout_s"):
        Config.from_env(env={"ORCH_DECISION_TIMEOUT_S": "-1"})


@pytest.mark.parametrize(
    "field,env",
    [
        ("pro3_channel", "ORCH_PRO3_CHANNEL"),
        ("pro2_channel", "ORCH_PRO2_CHANNEL"),
        ("prophet6_channel", "ORCH_PROPHET6_CHANNEL"),
        ("djm_channel", "ORCH_DJM_CHANNEL"),
        ("djs_channel", "ORCH_DJS_CHANNEL"),
    ],
)
def test_config_rejects_out_of_range_midi_channel(field, env):
    """Every MIDI channel must be 0..15 (mido raises otherwise once sending)."""
    with pytest.raises(ValueError, match=field):
        Config(**{field: 20})
    with pytest.raises(ValueError, match=field):
        Config(**{field: -1})
    with pytest.raises(ValueError, match=field):
        Config.from_env(env={env: "20"})


def test_config_accepts_valid_boundary_channels():
    """Channels at the 0 and 15 boundaries are accepted (in-range)."""
    cfg = Config(pro3_channel=0, pro2_channel=15, prophet6_channel=7, djm_channel=15)
    assert cfg.pro3_channel == 0 and cfg.pro2_channel == 15


# --- B62: web dashboard skin (ORCH_SKIN) ------------------------------------


def test_config_skin_default_is_hud():
    """The default dashboard skin is the Performance HUD."""
    assert Config().skin == "hud"
    assert Config.from_env(env={}).skin == "hud"


def test_config_skin_from_env_override():
    config = Config.from_env(env={"ORCH_SKIN": "console"})
    assert config.skin == "console"


def test_config_rejects_unknown_skin():
    """An unknown ORCH_SKIN fails fast, like the other config enums."""
    with pytest.raises(ValueError, match="skin"):
        Config(skin="winamp")
    with pytest.raises(ValueError, match="skin"):
        Config.from_env(env={"ORCH_SKIN": "winamp"})


class _RecordingClient:
    """Stand-in for AsyncAnthropic that records the request and returns a
    canned empty response. No network call, no API key needed."""

    def __init__(self):
        self.last_request = None
        self.messages = self

    async def create(self, **kwargs):
        self.last_request = kwargs
        return _FakeResponse(content=[])


class _FakeResponse:
    def __init__(self, content):
        self.content = content


def _run_decide_with_stub(config: Config | None = None) -> dict:
    stub = _RecordingClient()
    # B02: the client is injected via the constructor (no post-hoc assignment).
    agent = MusicAgent(config, client=stub)
    state = SessionState(bpm=124.0, bar=0, bars_since_change=0)
    asyncio.run(agent.decide(state))
    return stub.last_request


def test_decide_request_carries_cache_control_breakpoint():
    """The system prompt must carry a cache_control ephemeral breakpoint so
    tools + system are cached (render order tools -> system -> messages)."""
    req = _run_decide_with_stub()

    system = req["system"]
    # System must be a list of typed blocks for manual cache_control placement.
    assert isinstance(system, list)
    assert len(system) >= 1
    last_block = system[-1]
    assert last_block["type"] == "text"
    assert last_block["text"] == SYSTEM_PROMPT
    assert last_block["cache_control"] == {"type": "ephemeral"}


def test_decide_request_uses_config_model_and_tools():
    config = Config.from_env(env={"ORCH_MODEL": "claude-sonnet-4-6"})
    req = _run_decide_with_stub(config)

    assert req["model"] == "claude-sonnet-4-6"
    assert req["tools"] == TOOLS


def test_decide_default_agent_uses_current_model():
    req = _run_decide_with_stub()
    assert req["model"] == "claude-opus-4-8"


def test_decide_volatile_state_stays_out_of_cached_prefix():
    """Per-cycle state belongs in the user turn, after the breakpoint — never
    in the cached tools/system prefix."""
    req = _run_decide_with_stub()

    # No cache_control anywhere in the user messages.
    for msg in req["messages"]:
        content = msg["content"]
        if isinstance(content, list):
            for block in content:
                assert "cache_control" not in block

    # The state JSON appears only in the user turn, not in the system prefix.
    assert "Current session state" not in req["system"][-1]["text"]
