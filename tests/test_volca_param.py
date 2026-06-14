"""B31 — `set_volca_param` + the documented per-device Volca quirks.

This batch builds on the B30 `VolcaController` (note path) to add parameter
automation, encoding the three "Volca-specific quirks worth knowing" from the
wiring guide §Stage 3:

  1. Volca FM listens to NRPN for parameter automation (NOT plain CC). A param
     write is the standard 4-message NRPN CC sequence — CC99 param-MSB, CC98
     param-LSB, CC6 data-MSB, CC38 data-LSB — in that order, on the FM's channel.
  2. Volca Beats triggers its individual drums on MIDI notes 36–47.
  3. Volca Sample ignores MIDI velocity for some parameters.

All tests use the in-memory FakeMidiBackend and assert on the exact emitted
message bytes — no real MIDI port is opened, no hardware is touched. The exact
CC/NRPN numbers themselves are documented defaults pending hardware confirmation
(see hardware_checklist in STATE.yaml); these tests pin the message *shape* and
the encoding so any change is deliberate.
"""

import pytest

from orchestrator import (
    TOOLS,
    FakeMidiBackend,
    ForceController,
    SessionState,
    VolcaController,
    VOLCA_BEATS_NOTE_HIGH,
    VOLCA_BEATS_NOTE_LOW,
    VOLCA_BEATS_NOTES,
    VOLCA_CHANNELS,
    VOLCA_FM_NRPN,
    VOLCA_PARAM_CC,
    VOLCA_SAMPLE_VELOCITY_INSENSITIVE,
    execute_action,
)
from orchestrator.config import (
    VOLCA_NRPN_DATA_LSB_CC,
    VOLCA_NRPN_DATA_MSB_CC,
    VOLCA_NRPN_PARAM_LSB_CC,
    VOLCA_NRPN_PARAM_MSB_CC,
)


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


def make_volca() -> tuple[VolcaController, FakeMidiBackend]:
    backend = FakeMidiBackend()
    return VolcaController(backend), backend


# --- Quirk 1: Volca FM parameter automation is NRPN, not CC ----------------


def test_fm_uses_nrpn_not_plain_cc():
    """The Volca FM is NOT in the CC param map — it is driven over NRPN."""
    assert "fm" not in VOLCA_PARAM_CC
    assert set(VOLCA_FM_NRPN)  # the FM has NRPN params instead


def test_fm_set_param_emits_full_nrpn_cc_sequence():
    """An FM param write is exactly the 4-message NRPN sequence, in order, on the
    FM's channel: CC99 param-MSB, CC98 param-LSB, CC6 data-MSB, CC38 data-LSB."""
    ctrl, backend = make_volca()
    msb, lsb = VOLCA_FM_NRPN["mod_attack"]
    ctrl.set_param("fm", "mod_attack", 100)

    assert len(backend.sent) == 4
    fm_channel = VOLCA_CHANNELS["fm"]
    # Every message is a control_change on the FM's channel.
    assert all(m.type == "control_change" for m in backend.sent)
    assert all(m.channel == fm_channel for m in backend.sent)
    # The exact (control, value) sequence — order matters for NRPN.
    seq = [(m.control, m.value) for m in backend.sent]
    assert seq == [
        (VOLCA_NRPN_PARAM_MSB_CC, msb),  # CC99: NRPN parameter MSB
        (VOLCA_NRPN_PARAM_LSB_CC, lsb),  # CC98: NRPN parameter LSB
        (VOLCA_NRPN_DATA_MSB_CC, 100),  # CC6:  data entry MSB (the value)
        (VOLCA_NRPN_DATA_LSB_CC, 0),  # CC38: data entry LSB
    ]


def test_fm_nrpn_cc_numbers_are_the_midi_standard():
    """Guard the NRPN CC numbers themselves against accidental change."""
    assert VOLCA_NRPN_PARAM_MSB_CC == 99
    assert VOLCA_NRPN_PARAM_LSB_CC == 98
    assert VOLCA_NRPN_DATA_MSB_CC == 6
    assert VOLCA_NRPN_DATA_LSB_CC == 38


@pytest.mark.parametrize("param", sorted(VOLCA_FM_NRPN))
def test_every_fm_param_emits_its_own_nrpn_address(param):
    ctrl, backend = make_volca()
    msb, lsb = VOLCA_FM_NRPN[param]
    ctrl.set_param("fm", param, 64)
    seq = [(m.control, m.value) for m in backend.sent]
    assert seq[0] == (VOLCA_NRPN_PARAM_MSB_CC, msb)
    assert seq[1] == (VOLCA_NRPN_PARAM_LSB_CC, lsb)
    assert seq[2] == (VOLCA_NRPN_DATA_MSB_CC, 64)


def test_fm_unknown_param_raises_and_sends_nothing():
    ctrl, backend = make_volca()
    with pytest.raises(ValueError):
        ctrl.set_param("fm", "cutoff", 64)  # cutoff is a CC param, not an FM NRPN
    assert backend.sent == []


# --- The CC path: every other Volca uses a single MIDI CC ------------------


@pytest.mark.parametrize("volca", sorted(v for v in VOLCA_PARAM_CC if v != "fm"))
def test_cc_volcas_emit_one_control_change_on_their_channel(volca):
    ctrl, backend = make_volca()
    param = sorted(VOLCA_PARAM_CC[volca])[0]
    cc = VOLCA_PARAM_CC[volca][param]
    ctrl.set_param(volca, param, 77)

    assert len(backend.sent) == 1  # ONE CC, not an NRPN sequence
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == cc
    assert msg.value == 77
    assert msg.channel == VOLCA_CHANNELS[volca]


def test_cc_volca_unknown_param_raises_and_sends_nothing():
    ctrl, backend = make_volca()
    with pytest.raises(ValueError):
        ctrl.set_param("bass", "algorithm", 10)  # algorithm is an FM-only param
    assert backend.sent == []


def test_set_param_unknown_volca_raises_and_sends_nothing():
    ctrl, backend = make_volca()
    with pytest.raises(ValueError):
        ctrl.set_param("not_a_volca", "cutoff", 10)
    assert backend.sent == []


@pytest.mark.parametrize("value", [-1, 128, 200])
def test_set_param_out_of_range_value_raises_and_sends_nothing(value):
    ctrl, backend = make_volca()
    with pytest.raises(ValueError):
        ctrl.set_param("bass", "cutoff", value)
    assert backend.sent == []
    # Also reject on the FM (NRPN) path before emitting anything.
    with pytest.raises(ValueError):
        ctrl.set_param("fm", "mod_attack", value)
    assert backend.sent == []


def test_params_for_distinguishes_fm_nrpn_from_cc():
    ctrl, _ = make_volca()
    assert ctrl.params_for("fm") == sorted(VOLCA_FM_NRPN)
    assert ctrl.params_for("bass") == sorted(VOLCA_PARAM_CC["bass"])
    # An unknown volca simply has no params (validation happens in set_param).
    assert ctrl.params_for("not_a_volca") == []


# --- Quirk 2: Volca Beats individual drums on MIDI notes 36–47 -------------


def test_beats_drum_notes_are_distinct_and_in_band():
    """Each named Beats drum maps to a distinct note inside the 36–47 band."""
    notes = list(VOLCA_BEATS_NOTES.values())
    assert len(set(notes)) == len(notes)
    for name, note in VOLCA_BEATS_NOTES.items():
        assert VOLCA_BEATS_NOTE_LOW <= note <= VOLCA_BEATS_NOTE_HIGH, name


@pytest.mark.parametrize("drum,note", sorted(VOLCA_BEATS_NOTES.items()))
def test_playing_a_named_beats_drum_lands_on_its_note_and_channel(drum, note):
    ctrl, backend = make_volca()
    ctrl.play_note("beats", note, 100)
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == note
    assert msg.channel == VOLCA_CHANNELS["beats"]


# F10: a negative test that can actually FAIL — the old tests only asserted
# constants and notes drawn FROM the drum map, so they reported a "range check"
# the controller didn't implement. The controller now enforces the 36–47 Beats
# band; an out-of-range Beats note must RAISE and send NOTHING.
@pytest.mark.parametrize(
    "note", [VOLCA_BEATS_NOTE_LOW - 1, VOLCA_BEATS_NOTE_HIGH + 1, 0, 127]
)
def test_out_of_range_beats_note_raises_and_sends_nothing(note):
    ctrl, backend = make_volca()
    with pytest.raises(ValueError, match="Beats note"):
        ctrl.play_note("beats", note, 100)
    assert backend.sent == []  # rejected before anything reached the wire


def test_out_of_range_beats_note_does_not_crash_loop_via_executor():
    """And through the executor the same bad note is warned-and-skipped (the live
    set survives), not raised — proving the guard covers the new Beats range."""
    ctrl, backend = make_volca()
    force = ForceController(FakeMidiBackend())
    state = _state()
    execute_action(
        {
            "tool": "play_volca",
            "input": {"volca": "beats", "note": VOLCA_BEATS_NOTE_HIGH + 1},
        },
        force,
        state,
        volca=ctrl,
    )
    assert backend.sent == []  # rejected, nothing on the wire
    # The non-Beats note range is still wide open: other Volcas accept 0–127.
    ctrl.play_note("bass", 127, 100)
    assert backend.sent and backend.sent[-1].note == 127


# --- Quirk 3: Volca Sample velocity caveat ---------------------------------


def test_sample_velocity_insensitive_params_are_documented():
    """The Sample ignores velocity on these parts; they must be set_param params,
    so the AI shapes them with a value rather than by playing harder."""
    assert VOLCA_SAMPLE_VELOCITY_INSENSITIVE  # at least one documented part
    for param in VOLCA_SAMPLE_VELOCITY_INSENSITIVE:
        assert param in VOLCA_PARAM_CC["sample"]


def test_sample_velocity_insensitive_param_still_sets_via_cc():
    """Setting a velocity-insensitive Sample param still emits its CC (the caveat
    is about the *note velocity* path, not about set_param)."""
    ctrl, backend = make_volca()
    param = VOLCA_SAMPLE_VELOCITY_INSENSITIVE[0]
    ctrl.set_param("sample", param, 90)
    assert len(backend.sent) == 1
    assert backend.sent[0].type == "control_change"
    assert backend.sent[0].control == VOLCA_PARAM_CC["sample"][param]
    assert backend.sent[0].channel == VOLCA_CHANNELS["sample"]


# --- Tool definition: set_volca_param --------------------------------------


def test_set_volca_param_tool_is_registered():
    tool = next((t for t in TOOLS if t["name"] == "set_volca_param"), None)
    assert tool is not None, "set_volca_param tool must be registered"
    props = tool["input_schema"]["properties"]
    assert sorted(props["volca"]["enum"]) == sorted(VOLCA_CHANNELS)
    assert props["value"]["minimum"] == 0 and props["value"]["maximum"] == 127
    assert tool["input_schema"]["required"] == ["volca", "param", "value"]


def test_set_volca_param_tool_enum_is_the_union_of_cc_and_nrpn_params():
    tool = next(t for t in TOOLS if t["name"] == "set_volca_param")
    enum = set(tool["input_schema"]["properties"]["param"]["enum"])
    expected = {p for params in VOLCA_PARAM_CC.values() for p in params} | set(
        VOLCA_FM_NRPN
    )
    assert enum == expected
    # The FM's NRPN params must be reachable through the tool.
    assert "algorithm" in enum
    assert "mod_attack" in enum


def test_only_expected_volca_tools_exist():
    """B31 adds set_volca_param alongside B30's play_volca — no per-device sprawl."""
    volca_tools = sorted(t["name"] for t in TOOLS if "volca" in t["name"].lower())
    assert volca_tools == ["play_volca", "set_volca_param"]


# --- Executor routing ------------------------------------------------------


def test_execute_action_routes_set_volca_param_cc():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    volca = VolcaController(backend)
    state = _state()

    execute_action(
        {
            "tool": "set_volca_param",
            "input": {"volca": "bass", "param": "cutoff", "value": 64},
        },
        force,
        state,
        volca=volca,
    )
    assert len(backend.sent) == 1
    assert backend.sent[0].control == VOLCA_PARAM_CC["bass"]["cutoff"]
    assert backend.sent[0].value == 64
    assert state.last_actions[-1]["tool"] == "set_volca_param"


def test_execute_action_routes_set_volca_param_fm_nrpn():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    volca = VolcaController(backend)
    state = _state()

    execute_action(
        {
            "tool": "set_volca_param",
            "input": {"volca": "fm", "param": "algorithm", "value": 3},
        },
        force,
        state,
        volca=volca,
    )
    # NRPN = four control_change messages, not one.
    assert len(backend.sent) == 4
    assert [m.control for m in backend.sent] == [99, 98, 6, 38]
    assert backend.sent[2].value == 3  # data entry MSB carries the value


def test_execute_action_set_volca_param_bad_pair_does_not_crash():
    """An invalid (volca, param) pair is a warned no-op, not a crash — the live
    set must survive a malformed tool call."""
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    volca = VolcaController(backend)
    state = _state()

    execute_action(
        {
            "tool": "set_volca_param",
            "input": {"volca": "bass", "param": "algorithm", "value": 3},
        },
        force,
        state,
        volca=volca,
    )
    assert backend.sent == []  # nothing emitted on the rejected pair
    # The intent is still recorded in history (uniform with the other tools).
    assert state.last_actions[-1]["tool"] == "set_volca_param"


def test_execute_action_set_volca_param_degrades_without_controller():
    force = ForceController(FakeMidiBackend())
    state = _state()
    execute_action(
        {
            "tool": "set_volca_param",
            "input": {"volca": "fm", "param": "lfo_rate", "value": 50},
        },
        force,
        state,
        volca=None,
    )
    # No crash; intent recorded in history.
    assert state.last_actions[-1]["tool"] == "set_volca_param"
