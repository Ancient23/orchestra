"""B51 — Stage 5 DJ control surface: DJM-A9, DJS-1000, CDJ-3000X.

B50 gave the orchestrator EARS (the Pro DJ Link listener). B51 gives it HANDS:
three controllers + tools that drive the DJ gear during a set, each matching the
documented control surface in the wiring guide §Stage 5 device table.

  * ``DjmController.set_filter`` — DJM-A9 colour/filter knob → MIDI Control Change.
  * ``DjsController.fire_sample`` — DJS-1000 pad → MIDI note_on (+ release).
  * ``CdjController.load_track`` — CDJ-3000X track loading via an injectable
    Rekordbox/HID loader (NOT plain MIDI), with a fake loader in CI.

The DJM/DJS CC numbers, base notes, and channels are documented defaults pending
hardware confirmation (see hardware_checklist in STATE.yaml). Everything here is
asserted against the in-memory ``FakeMidiBackend`` / a fake loader — no real MIDI
port and no real HID device is ever opened.
"""

import mido
import pytest

from orchestrator import (
    CDJ_DECKS,
    DJM_CHANNEL,
    DJM_CHANNELS,
    DJM_FILTER_CC,
    DJM_FILTER_CENTER,
    DJS_CHANNEL,
    DJS_PAD_BASE_NOTE,
    DJS_PAD_COUNT,
    CdjController,
    Config,
    DjmController,
    DjsController,
    FakeMidiBackend,
    ForceController,
    SessionState,
    SYSTEM_PROMPT,
    TOOLS,
    execute_action,
)


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


# --- DJM-A9: colour/filter knob via Control Change ------------------------


def make_djm() -> tuple[DjmController, FakeMidiBackend]:
    backend = FakeMidiBackend()
    return DjmController(backend), backend


@pytest.mark.parametrize("dj_channel", list(DJM_CHANNELS))
def test_set_filter_emits_cc_on_the_channels_filter_control(dj_channel):
    """Each DJM channel's filter knob is its own CC on the DJM's global channel."""
    djm, backend = make_djm()
    djm.set_filter(dj_channel, 100)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == DJM_FILTER_CC[dj_channel]
    assert msg.value == 100
    assert msg.channel == DJM_CHANNEL


@pytest.mark.parametrize("value", [0, DJM_FILTER_CENTER, 127])
def test_set_filter_passes_value_through(value):
    djm, backend = make_djm()
    djm.set_filter(1, value)
    assert backend.sent[0].value == value


def test_set_filter_respects_configured_channel():
    backend = FakeMidiBackend()
    djm = DjmController(backend, channel=8)
    djm.set_filter(2, 64)
    assert backend.sent[0].channel == 8


def test_djm_channels_are_distinct_ccs():
    """The four DJM input channels each map to a distinct filter CC."""
    assert len(set(DJM_FILTER_CC.values())) == len(DJM_FILTER_CC)
    assert set(DJM_FILTER_CC) == set(DJM_CHANNELS)


@pytest.mark.parametrize("dj_channel", [0, 5, -1])
def test_set_filter_unknown_channel_rejected(dj_channel):
    djm, backend = make_djm()
    with pytest.raises(ValueError):
        djm.set_filter(dj_channel, 64)
    assert backend.sent == []


@pytest.mark.parametrize("value", [-1, 128])
def test_set_filter_value_out_of_range_rejected(value):
    djm, backend = make_djm()
    with pytest.raises(ValueError):
        djm.set_filter(1, value)
    assert backend.sent == []


# --- DJS-1000: pad sample trigger via note_on/note_off --------------------


def make_djs() -> tuple[DjsController, FakeMidiBackend]:
    backend = FakeMidiBackend()
    return DjsController(backend), backend


@pytest.mark.parametrize("pad", [0, 1, 7, DJS_PAD_COUNT - 1])
def test_fire_sample_emits_note_on_then_off(pad):
    """A pad trigger is a momentary note_on at base+pad, then a note_off."""
    djs, backend = make_djs()
    djs.fire_sample(pad)

    assert len(backend.sent) == 2
    on, off = backend.sent
    assert on.type == "note_on"
    assert on.note == DJS_PAD_BASE_NOTE + pad
    assert on.velocity == 127
    assert on.channel == DJS_CHANNEL
    assert off.type == "note_off"
    assert off.note == DJS_PAD_BASE_NOTE + pad
    assert off.channel == DJS_CHANNEL


def test_fire_sample_respects_configured_channel():
    backend = FakeMidiBackend()
    djs = DjsController(backend, channel=3)
    djs.fire_sample(0)
    assert all(m.channel == 3 for m in backend.sent)


@pytest.mark.parametrize("pad", [-1, DJS_PAD_COUNT])
def test_fire_sample_pad_out_of_range_rejected(pad):
    djs, backend = make_djs()
    with pytest.raises(ValueError):
        djs.fire_sample(pad)
    assert backend.sent == []


def test_djs_pad_count_is_sixteen():
    """The DJS-1000 has a 4×4 = 16-pad performance grid."""
    assert DJS_PAD_COUNT == 16


# --- CDJ-3000X: track loading via an injectable Rekordbox/HID loader -------


def test_load_track_calls_the_injected_loader():
    """CdjController drives a loader(deck, track_id) callable, not a MIDI port."""
    calls: list[tuple[str, int]] = []
    cdj = CdjController(loader=lambda deck, track_id: calls.append((deck, track_id)))
    cdj.load_track("A", 4242)

    assert calls == [("A", 4242)]
    assert cdj.loaded == [("A", 4242)]


def test_load_track_default_loader_is_noop_but_records_intent():
    """With no loader, the default no-op records the intent (no HID device)."""
    cdj = CdjController()
    cdj.load_track("B", 99)
    cdj.load_track("A", 7)
    assert cdj.loaded == [("B", 99), ("A", 7)]


@pytest.mark.parametrize("deck", list(CDJ_DECKS))
def test_load_track_accepts_both_decks(deck):
    cdj = CdjController()
    cdj.load_track(deck, 1)
    assert cdj.loaded == [(deck, 1)]


def test_load_track_unknown_deck_rejected():
    cdj = CdjController()
    with pytest.raises(ValueError):
        cdj.load_track("C", 1)
    assert cdj.loaded == []


@pytest.mark.parametrize("track_id", [0, -5])
def test_load_track_non_positive_id_rejected(track_id):
    cdj = CdjController()
    with pytest.raises(ValueError):
        cdj.load_track("A", track_id)
    assert cdj.loaded == []


def test_cdj_close_is_safe():
    cdj = CdjController()
    cdj.close()  # opens no port — must not raise


# --- Tool registration -----------------------------------------------------


def _tool(name: str) -> dict:
    return next(t for t in TOOLS if t["name"] == name)


def test_dj_tools_are_registered():
    names = {t["name"] for t in TOOLS}
    assert {"set_djm_filter", "fire_djs_sample", "load_track_on_cdj"} <= names


def test_set_djm_filter_enum_matches_the_mixers_channels():
    props = _tool("set_djm_filter")["input_schema"]["properties"]
    assert props["channel"]["enum"] == list(DJM_CHANNELS)
    assert props["value"]["maximum"] == 127


def test_fire_djs_sample_bounds_match_pad_count():
    props = _tool("fire_djs_sample")["input_schema"]["properties"]
    assert props["pad"]["maximum"] == DJS_PAD_COUNT - 1


def test_load_track_on_cdj_enum_matches_decks():
    props = _tool("load_track_on_cdj")["input_schema"]["properties"]
    assert props["deck"]["enum"] == list(CDJ_DECKS)
    assert props["track_id"]["minimum"] == 1


# --- Executor routing ------------------------------------------------------


def test_execute_action_routes_djm_filter_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    djm = DjmController(backend)
    state = _state()

    execute_action(
        {"tool": "set_djm_filter", "input": {"channel": 2, "value": 30}},
        force,
        state,
        djm=djm,
    )

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == DJM_FILTER_CC[2]
    assert msg.value == 30
    assert state.last_actions[-1]["tool"] == "set_djm_filter"


def test_execute_action_routes_djs_sample_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    djs = DjsController(backend)
    state = _state()

    execute_action(
        {"tool": "fire_djs_sample", "input": {"pad": 5}},
        force,
        state,
        djs=djs,
    )

    assert [m.type for m in backend.sent] == ["note_on", "note_off"]
    assert backend.sent[0].note == DJS_PAD_BASE_NOTE + 5


def test_execute_action_routes_cdj_load_and_echoes_state():
    """load_track_on_cdj routes to the loader AND echoes the loaded id into the
    deck's state field so the next decision sees the intent."""
    calls: list[tuple[str, int]] = []
    force = ForceController(FakeMidiBackend())
    cdj = CdjController(loader=lambda deck, track_id: calls.append((deck, track_id)))
    state = _state()

    execute_action(
        {"tool": "load_track_on_cdj", "input": {"deck": "B", "track_id": 808}},
        force,
        state,
        cdj=cdj,
    )

    assert calls == [("B", 808)]
    assert state.cdj_b_track == 808
    assert state.cdj_a_track is None  # the OTHER deck is untouched


def test_execute_action_dj_tools_degrade_without_controllers():
    """With no DJ controllers wired, the DJ actions are a no-op (no crash). The
    CDJ load intent is still echoed into state."""
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "set_djm_filter", "input": {"channel": 1, "value": 10}},
        force,
        state,
    )
    execute_action(
        {"tool": "fire_djs_sample", "input": {"pad": 0}},
        force,
        state,
    )
    execute_action(
        {"tool": "load_track_on_cdj", "input": {"deck": "A", "track_id": 42}},
        force,
        state,
    )

    assert state.cdj_a_track == 42
    assert state.last_actions[-1]["tool"] == "load_track_on_cdj"


def test_execute_action_djm_out_of_range_is_ignored_not_crashing():
    """An out-of-range DJM channel is warned-and-skipped, emitting no MIDI."""
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    djm = DjmController(backend)
    state = _state()

    execute_action(
        {"tool": "set_djm_filter", "input": {"channel": 9, "value": 64}},
        force,
        state,
        djm=djm,
    )

    assert backend.sent == []  # rejected — nothing on the wire


def test_execute_action_cdj_bad_load_does_not_echo_state():
    """A rejected CDJ load (unknown deck) emits nothing and does not poison state."""
    force = ForceController(FakeMidiBackend())
    cdj = CdjController()
    state = _state()

    execute_action(
        {"tool": "load_track_on_cdj", "input": {"deck": "Z", "track_id": 1}},
        force,
        state,
        cdj=cdj,
    )

    assert cdj.loaded == []
    assert state.cdj_a_track is None and state.cdj_b_track is None


# --- Emitted-bytes well-formedness + no SysEx ------------------------------


def test_dj_controllers_emit_well_formed_midi_and_no_sysex():
    """Every DJM/DJS message round-trips through raw MIDI bytes and is never SysEx."""
    djm_backend = FakeMidiBackend()
    djs_backend = FakeMidiBackend()
    djm = DjmController(djm_backend)
    djs = DjsController(djs_backend)
    for ch in DJM_CHANNELS:
        djm.set_filter(ch, 64)
    for pad in range(DJS_PAD_COUNT):
        djs.fire_sample(pad)

    for backend in (djm_backend, djs_backend):
        assert backend.sent
        for msg in backend.sent:
            assert msg.type != "sysex"
            assert mido.Message.from_bytes(msg.bytes()) == msg


# --- System prompt + state surface -----------------------------------------


def test_system_prompt_describes_the_dj_tools():
    for token in ("set_djm_filter", "fire_djs_sample", "load_track_on_cdj"):
        assert token in SYSTEM_PROMPT
    assert "DJM" in SYSTEM_PROMPT and "DJS" in SYSTEM_PROMPT


def test_state_carries_the_dj_side_fields():
    blob = _state().to_json()
    for field_name in (
        "cdj_a_track",
        "cdj_b_track",
        "cdj_a_bpm",
        "cdj_b_bpm",
        "crossfader_position",
    ):
        assert field_name in blob


# --- Config defaults / env overrides ---------------------------------------


def test_config_exposes_dj_defaults():
    cfg = Config()
    assert cfg.djm_port_hint and isinstance(cfg.djm_port_hint, str)
    assert cfg.djs_port_hint and isinstance(cfg.djs_port_hint, str)
    assert cfg.djm_channel == DJM_CHANNEL
    assert cfg.djs_channel == DJS_CHANNEL


def test_config_dj_env_overrides():
    cfg = Config.from_env(
        {
            "ORCH_DJM_PORT_HINT": "Pioneer DJM-A9",
            "ORCH_DJM_CHANNEL": "10",
            "ORCH_DJS_PORT_HINT": "Toraiz DJS",
            "ORCH_DJS_CHANNEL": "11",
        }
    )
    assert cfg.djm_port_hint == "Pioneer DJM-A9"
    assert cfg.djm_channel == 10
    assert cfg.djs_port_hint == "Toraiz DJS"
    assert cfg.djs_channel == 11


def test_dj_controllers_are_exported():
    import orchestrator

    for name in ("DjmController", "DjsController", "CdjController"):
        assert name in orchestrator.__all__


def test_djm_filter_close_propagates_to_backend():
    djm, backend = make_djm()
    assert backend.closed is False
    djm.close()
    assert backend.closed is True
