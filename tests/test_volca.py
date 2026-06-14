"""B30 — Korg Volca rack controller + generic `play_volca` tool (MIDI notes).

`VolcaController` is the Stage 3 TEXTURE PALETTE: ONE controller addressing all
nine Volcas, each on its own MIDI channel (wiring guide §Stage 3). The AI drives
the whole rack through a SINGLE parameterized `play_volca` tool whose `volca`
enum picks the device — one tool, not nine (software-stack guidance). These
tests use the in-memory `FakeMidiBackend` and assert on the exact
note/velocity/channel of every emitted message — no real MIDI port is ever
opened, and no MIDI clock is sent (tempo is the SQ-1 analog-sync chain's job).

The per-Volca channel assignments are documented defaults pending hardware
confirmation (see hardware_checklist in STATE.yaml); these tests pin the message
*shape* and the volca→channel map the code currently uses, so any change is
deliberate. set_volca_param + per-device quirks are deferred to B31.
"""

import pytest

from orchestrator import (
    TOOLS,
    Config,
    FakeMidiBackend,
    ForceController,
    SessionState,
    VolcaController,
    VOLCA_CHANNELS,
    VOLCAS,
    execute_action,
)


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


def make_volca() -> tuple[VolcaController, FakeMidiBackend]:
    backend = FakeMidiBackend()
    return VolcaController(backend), backend


# --- The roster: nine distinct Volcas on nine distinct channels -----------


def test_there_are_exactly_nine_volcas():
    assert len(VOLCAS) == 9
    assert len(set(VOLCAS)) == 9  # no duplicates


def test_channel_map_covers_every_volca():
    assert set(VOLCA_CHANNELS) == set(VOLCAS)


def test_each_volca_is_on_a_distinct_channel():
    channels = list(VOLCA_CHANNELS.values())
    assert len(set(channels)) == len(channels)


def test_channels_are_valid_midi_channels():
    for ch in VOLCA_CHANNELS.values():
        assert 0 <= ch <= 15


# --- Note-output path: per-volca note/velocity/channel --------------------


@pytest.mark.parametrize("volca", VOLCAS)
def test_play_note_emits_note_on_on_that_volcas_channel(volca):
    ctrl, backend = make_volca()
    # Note 40 is valid for EVERY Volca — including the Beats, whose drums are the
    # 36–47 band (the controller now enforces that band for Beats; F10).
    ctrl.play_note(volca, 40, 100)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == 40
    assert msg.velocity == 100
    assert msg.channel == VOLCA_CHANNELS[volca]


@pytest.mark.parametrize("volca", VOLCAS)
def test_note_off_emits_note_off_on_that_volcas_channel(volca):
    ctrl, backend = make_volca()
    ctrl.note_off(volca, 60)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_off"
    assert msg.note == 60
    assert msg.channel == VOLCA_CHANNELS[volca]


def test_play_note_default_velocity():
    ctrl, backend = make_volca()
    ctrl.play_note("bass", 48)
    assert backend.sent[0].velocity == 100


def test_different_volcas_go_to_different_channels():
    ctrl, backend = make_volca()
    ctrl.play_note("bass", 36)
    ctrl.play_note("fm", 72)
    assert backend.sent[0].channel != backend.sent[1].channel
    assert backend.sent[0].channel == VOLCA_CHANNELS["bass"]
    assert backend.sent[1].channel == VOLCA_CHANNELS["fm"]


def test_controller_never_sends_clock_or_cc():
    """The Volca controller only triggers notes — tempo is the SQ-1's job."""
    ctrl, backend = make_volca()
    for v in VOLCAS:
        # Note 40 is in-band for every Volca including the Beats (36–47).
        ctrl.play_note(v, 40)
    assert all(m.type == "note_on" for m in backend.sent)


# --- Validation -----------------------------------------------------------


def test_unknown_volca_raises():
    ctrl, backend = make_volca()
    with pytest.raises(ValueError):
        ctrl.play_note("not_a_volca", 60)
    assert backend.sent == []  # nothing sent on a rejected call


@pytest.mark.parametrize("note", [-1, 128, 200])
def test_play_note_out_of_range_note_raises(note):
    ctrl, backend = make_volca()
    with pytest.raises(ValueError):
        ctrl.play_note("bass", note, 100)
    assert backend.sent == []


@pytest.mark.parametrize("velocity", [-1, 128])
def test_play_note_out_of_range_velocity_raises(velocity):
    ctrl, backend = make_volca()
    with pytest.raises(ValueError):
        ctrl.play_note("bass", 60, velocity)
    assert backend.sent == []


def test_note_off_unknown_volca_raises():
    ctrl, backend = make_volca()
    with pytest.raises(ValueError):
        ctrl.note_off("not_a_volca", 60)
    assert backend.sent == []


def test_close_propagates_to_backend():
    ctrl, backend = make_volca()
    assert backend.closed is False
    ctrl.close()
    assert backend.closed is True


# --- Tool definition: ONE generic tool, not nine -------------------------


def test_play_volca_tool_is_registered_with_matching_enum():
    tool = next((t for t in TOOLS if t["name"] == "play_volca"), None)
    assert tool is not None, "play_volca tool must be registered"
    enum = tool["input_schema"]["properties"]["volca"]["enum"]
    # The tool's advertised volcas must exactly match the channel-map keys.
    assert sorted(enum) == sorted(VOLCAS)
    props = tool["input_schema"]["properties"]
    assert props["note"]["minimum"] == 0 and props["note"]["maximum"] == 127
    assert props["velocity"]["minimum"] == 0 and props["velocity"]["maximum"] == 127
    assert tool["input_schema"]["required"] == ["volca", "note"]


def test_only_one_play_volca_tool_exists():
    """B30 ships ONE generic PLAY tool for the whole rack, not nine per-device
    play tools. (B31 later adds a separate set_volca_param param tool — also a
    single generic tool, asserted in tests/test_volca_param.py — so the rack stays
    addressed by two generic tools, never a per-device sprawl.)"""
    play_tools = [t for t in TOOLS if t["name"].startswith("play_volca")]
    assert [t["name"] for t in play_tools] == ["play_volca"]


def test_config_exposes_volca_defaults():
    cfg = Config()
    assert isinstance(cfg.volca_port_hint, str) and cfg.volca_port_hint


def test_config_volca_env_override():
    cfg = Config.from_env({"ORCH_VOLCA_PORT_HINT": "mioXM DIN 6"})
    assert cfg.volca_port_hint == "mioXM DIN 6"


# --- Executor routing -----------------------------------------------------


def test_execute_action_routes_play_volca_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    volca = VolcaController(backend)
    state = _state()

    execute_action(
        {"tool": "play_volca", "input": {"volca": "fm", "note": 72, "velocity": 90}},
        force,
        state,
        volca=volca,
    )

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == 72
    assert msg.velocity == 90
    assert msg.channel == VOLCA_CHANNELS["fm"]
    # The last Volca trigger is tracked in state so the next decision sees it.
    assert state.volca_last == ["fm", 72]
    assert state.last_actions[-1] == {
        "tool": "play_volca",
        "input": {"volca": "fm", "note": 72, "velocity": 90},
    }


def test_execute_action_play_volca_defaults_velocity():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    volca = VolcaController(backend)
    state = _state()

    execute_action(
        {"tool": "play_volca", "input": {"volca": "kick", "note": 36}},
        force,
        state,
        volca=volca,
    )
    assert backend.sent[0].velocity == 100
    assert backend.sent[0].channel == VOLCA_CHANNELS["kick"]
    assert state.volca_last == ["kick", 36]


def test_execute_action_play_volca_degrades_without_controller():
    """If no Volca rack is connected (volca=None) the action is a no-op send-wise,
    not a crash — AI mode still runs, and state still records the intended trigger."""
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "play_volca", "input": {"volca": "beats", "note": 38, "velocity": 80}},
        force,
        state,
        volca=None,
    )
    # No crash; intent recorded in state + history.
    assert state.volca_last == ["beats", 38]
    assert state.last_actions[-1]["tool"] == "play_volca"


def test_session_state_serializes_volca_last():
    state = _state()
    assert "volca_last" in state.to_json()


# --- B32: texture-palette prompt/tool-description pass ---------------------
#
# The Volcas must read as short, characterful gestures / seasoning, NOT main
# material. These snapshot-style assertions pin that guidance into the prompt
# and both Volca tool descriptions so a future edit can't quietly drop the
# "seasoning, not the main material" framing the AI relies on.


def _volca_tool(name: str) -> dict:
    tool = next((t for t in TOOLS if t["name"] == name), None)
    assert tool is not None, f"{name} tool must be registered"
    return tool


def test_play_volca_description_reads_as_seasoning_not_main_material():
    desc = _volca_tool("play_volca")["description"].lower()
    # Framed as texture/seasoning...
    assert "texture palette" in desc
    assert "seasoning" in desc
    assert "not the main material" in desc
    # ...for short characterful gestures...
    assert "short" in desc
    # ...that decorate rather than carry the arrangement.
    assert "never carries a part" in desc


def test_set_volca_param_description_reads_as_seasoning_not_main_material():
    desc = _volca_tool("set_volca_param")["description"].lower()
    assert "texture" in desc
    assert "seasoning" in desc
    assert "not the main material" in desc
    # A param tweak is a small nudge, not a dominating extreme.
    assert "small" in desc
    assert "extreme" in desc


def test_system_prompt_frames_volcas_as_seasoning_not_main_material():
    from orchestrator import SYSTEM_PROMPT

    prompt = SYSTEM_PROMPT.lower()
    assert "texture palette" in prompt
    assert "seasoning, not the main material" in prompt
    # The contrast: Volcas decorate the parts the other gear already carries.
    assert "never carry a part itself" in prompt
    # The mentioned device tools are both named so the framing is actionable.
    assert "play_volca" in SYSTEM_PROMPT
    assert "set_volca_param" in SYSTEM_PROMPT
