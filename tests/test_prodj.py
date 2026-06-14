"""B50 — Pioneer Pro DJ Link listener + the new DJ-side SessionState fields.

`ProDjListener` (orchestrator/devices/prodj.py) is the DJ-side ears of Stage 5:
a background listener that joins the Pioneer Pro DJ Link network and copies what
the two CDJs broadcast — loaded track id + live BPM — into the shared
SessionState (cdj_a_track / cdj_b_track / cdj_a_bpm / cdj_b_bpm). Like the
optional Ableton Link clock and web dashboard, the underlying `python-prodj-link`
library is an OPTIONAL, lazily-imported dependency, so the core CLI/loop and this
whole test suite run without it installed.

Per the hard rules there is NO real network and NO real Pioneer peers here: every
test drives a FAKE link source (a tiny stand-in for `python-prodj-link`'s ProDj)
and feeds synthetic CDJ updates into state. These tests pin:
  * the new SessionState fields (defaults + JSON round-trip);
  * the player-number -> deck A/B mapping the listener applies;
  * BPM coercion ("-" / 0 / missing -> None) and track clearing;
  * that non-CDJ players (DJM / DJS-1000 / Squid) are ignored;
  * start/stop semantics (stop clears the DJ-side state);
  * the import guard on the live path (missing dep -> clear RuntimeError).
"""

import builtins
import sys
import types

import pytest

from orchestrator import (
    CDJ_A_PLAYER,
    CDJ_B_PLAYER,
    Config,
    ProDjListener,
    SessionState,
)


# --- A FAKE link source: a stand-in for python-prodj-link's ProDj ----------


class _FakeClient:
    """One CDJ's broadcast state — only the fields ProDjListener reads.

    Mirrors python-prodj-link's per-player Client: `player_number`, `bpm`
    (float, or the string "-" when unknown), and `track_id`.
    """

    def __init__(self, player_number, bpm=None, track_id=None):
        self.player_number = player_number
        self.bpm = bpm
        self.track_id = track_id


class _FakeClientList:
    """Stand-in for ProDj.cl — getClient(player_number) -> client or None."""

    def __init__(self):
        self._clients = {}

    def add(self, client):
        self._clients[client.player_number] = client

    def getClient(self, player_number):  # noqa: N802 (matches upstream name)
        return self._clients.get(player_number)


class _FakeProDj:
    """In-process stand-in for python-prodj-link's ProDj — no network, no peers.

    Implements only the surface ProDjListener uses: a `cl` client list, a
    `set_client_change_callback`, and `start()`/`stop()`. `emit(player_number)`
    lets a test fire a client-change just like the real listener thread would.
    """

    def __init__(self):
        self.cl = _FakeClientList()
        self._cb = None
        self.started = False
        self.stopped = False

    def set_client_change_callback(self, cb):
        self._cb = cb

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    # Test driver: simulate the Pioneer network reporting a player update.
    def emit(self, player_number):
        assert self._cb is not None, "callback not registered"
        self._cb(player_number)


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


def make_listener(state=None, **kwargs):
    """Build a ProDjListener over a fresh _FakeProDj (no real dependency)."""
    state = state if state is not None else _state()
    link = _FakeProDj()
    listener = ProDjListener(state, link_source=link, **kwargs)
    return listener, link, state


# --- The new SessionState fields -------------------------------------------


def test_session_state_dj_fields_default_to_unknown():
    state = _state()
    assert state.cdj_a_track is None
    assert state.cdj_b_track is None
    assert state.cdj_a_bpm is None
    assert state.cdj_b_bpm is None
    # Crossfader is a DJM field (not on Pro DJ Link); neutral default.
    assert state.crossfader_position == 0.5


def test_session_state_dj_fields_round_trip_through_json():
    import json

    state = _state()
    state.cdj_a_track = 42
    state.cdj_a_bpm = 124.0
    state.cdj_b_track = 7
    state.cdj_b_bpm = 128.5
    state.crossfader_position = 0.25
    restored = json.loads(state.to_json())
    assert restored["cdj_a_track"] == 42
    assert restored["cdj_a_bpm"] == 124.0
    assert restored["cdj_b_track"] == 7
    assert restored["cdj_b_bpm"] == 128.5
    assert restored["crossfader_position"] == 0.25


# --- Player-number -> deck A/B mapping -------------------------------------


def test_listener_maps_cdj_a_player_to_deck_a():
    listener, link, state = make_listener()
    link.cl.add(_FakeClient(CDJ_A_PLAYER, bpm=124.0, track_id=101))
    link.emit(CDJ_A_PLAYER)
    assert state.cdj_a_track == 101
    assert state.cdj_a_bpm == 124.0
    # Deck B untouched.
    assert state.cdj_b_track is None
    assert state.cdj_b_bpm is None


def test_listener_maps_cdj_b_player_to_deck_b():
    listener, link, state = make_listener()
    link.cl.add(_FakeClient(CDJ_B_PLAYER, bpm=128.0, track_id=202))
    link.emit(CDJ_B_PLAYER)
    assert state.cdj_b_track == 202
    assert state.cdj_b_bpm == 128.0
    assert state.cdj_a_track is None
    assert state.cdj_a_bpm is None


def test_listener_tracks_both_decks_independently():
    listener, link, state = make_listener()
    link.cl.add(_FakeClient(CDJ_A_PLAYER, bpm=124.0, track_id=1))
    link.cl.add(_FakeClient(CDJ_B_PLAYER, bpm=125.5, track_id=2))
    link.emit(CDJ_A_PLAYER)
    link.emit(CDJ_B_PLAYER)
    assert (state.cdj_a_track, state.cdj_a_bpm) == (1, 124.0)
    assert (state.cdj_b_track, state.cdj_b_bpm) == (2, 125.5)


def test_listener_honours_custom_player_numbers():
    state = _state()
    link = _FakeProDj()
    ProDjListener(state, cdj_a_player=3, cdj_b_player=4, link_source=link)
    link.cl.add(_FakeClient(3, bpm=130.0, track_id=9))
    link.emit(3)
    assert state.cdj_a_bpm == 130.0
    assert state.cdj_a_track == 9


# --- BPM coercion + track clearing -----------------------------------------


@pytest.mark.parametrize("raw", ["-", None, 0, 0.0, "nonsense"])
def test_listener_coerces_unknown_bpm_to_none(raw):
    listener, link, state = make_listener()
    link.cl.add(_FakeClient(CDJ_A_PLAYER, bpm=raw, track_id=5))
    link.emit(CDJ_A_PLAYER)
    assert state.cdj_a_bpm is None
    # Track still recorded even when BPM is unknown.
    assert state.cdj_a_track == 5


def test_listener_treats_zero_track_id_as_no_track():
    listener, link, state = make_listener()
    link.cl.add(_FakeClient(CDJ_A_PLAYER, bpm=124.0, track_id=0))
    link.emit(CDJ_A_PLAYER)
    assert state.cdj_a_track is None


def test_listener_clears_deck_when_client_disappears():
    listener, link, state = make_listener()
    link.cl.add(_FakeClient(CDJ_A_PLAYER, bpm=124.0, track_id=5))
    link.emit(CDJ_A_PLAYER)
    assert state.cdj_a_track == 5
    # Client garbage-collected off the network: getClient now returns None.
    link.cl._clients.pop(CDJ_A_PLAYER)
    link.emit(CDJ_A_PLAYER)
    assert state.cdj_a_track is None
    assert state.cdj_a_bpm is None


# --- Non-CDJ players are ignored -------------------------------------------


def test_listener_ignores_non_cdj_players():
    """The DJM / DJS-1000 / Squid also live on the network; their updates must
    not touch the CDJ A/B fields (they are B51's concern, not B50's)."""
    listener, link, state = make_listener()
    other_player = 5  # not CDJ_A_PLAYER or CDJ_B_PLAYER
    link.cl.add(_FakeClient(other_player, bpm=124.0, track_id=999))
    link.emit(other_player)
    assert state.cdj_a_track is None
    assert state.cdj_b_track is None
    assert state.cdj_a_bpm is None
    assert state.cdj_b_bpm is None


# --- Listener registers its callback + is a pure listener ------------------


def test_listener_registers_change_callback_on_construction():
    listener, link, state = make_listener()
    assert link._cb is not None


# --- start / stop semantics ------------------------------------------------


def test_start_starts_the_link_source_once():
    listener, link, state = make_listener()
    assert link.started is False
    listener.start()
    assert link.started is True
    # Idempotent: starting again does not error and stays started.
    link.started = False
    listener.start()
    assert link.started is False  # not re-started while already running


def test_stop_stops_link_source_and_clears_dj_state():
    listener, link, state = make_listener()
    link.cl.add(_FakeClient(CDJ_A_PLAYER, bpm=124.0, track_id=5))
    link.cl.add(_FakeClient(CDJ_B_PLAYER, bpm=126.0, track_id=6))
    listener.start()
    link.emit(CDJ_A_PLAYER)
    link.emit(CDJ_B_PLAYER)
    listener.stop()
    assert link.stopped is True
    # Stopping clears the DJ-side view (the decks are no longer being watched).
    assert state.cdj_a_track is None
    assert state.cdj_b_track is None
    assert state.cdj_a_bpm is None
    assert state.cdj_b_bpm is None


def test_close_stops_the_listener():
    listener, link, state = make_listener()
    listener.start()
    listener.close()
    assert link.stopped is True


# --- Optional-dependency import guard (live path only) ---------------------


def test_listener_without_prodj_dep_raises_clear_error(monkeypatch):
    """Constructing a ProDjListener WITHOUT injecting a link source takes the
    live path, which lazily imports `prodj`. With the optional dependency
    absent that must fail with a clear, actionable RuntimeError (not a bare
    ImportError) telling you how to install it."""
    # Ensure any real/fake prodj is gone, and make importing it fail.
    for name in list(sys.modules):
        if name == "prodj" or name.startswith("prodj."):
            monkeypatch.delitem(sys.modules, name, raising=False)
    real_import = builtins.__import__

    def _no_prodj(name, *args, **kwargs):
        if name == "prodj" or name.startswith("prodj."):
            raise ImportError("No module named 'prodj'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_prodj)

    with pytest.raises(RuntimeError, match="optional"):
        ProDjListener(_state())


def test_listener_uses_lazily_imported_prodj_on_live_path(monkeypatch):
    """On the live path (no injected source) the listener constructs the real
    ProDj from a FAKE in-process `prodj` package — no network, no peers —
    proving the lazy import wiring matches python-prodj-link's surface."""
    constructed = {}

    class _FakeRealProDj:
        def __init__(self):
            constructed["made"] = True
            self.cl = _FakeClientList()
            self._cb = None

        def set_client_change_callback(self, cb):
            self._cb = cb

        def start(self):
            pass

        def stop(self):
            pass

    # Build a fake `prodj.core.prodj` module tree exposing ProDj.
    pkg = types.ModuleType("prodj")
    core = types.ModuleType("prodj.core")
    mod = types.ModuleType("prodj.core.prodj")
    mod.ProDj = _FakeRealProDj
    pkg.core = core
    core.prodj = mod
    monkeypatch.setitem(sys.modules, "prodj", pkg)
    monkeypatch.setitem(sys.modules, "prodj.core", core)
    monkeypatch.setitem(sys.modules, "prodj.core.prodj", mod)

    listener = ProDjListener(_state())
    assert constructed.get("made") is True
    assert listener.link._cb is not None


# --- Config: CDJ player-number fields --------------------------------------


def test_config_exposes_cdj_player_defaults():
    cfg = Config()
    assert cfg.cdj_a_player == CDJ_A_PLAYER
    assert cfg.cdj_b_player == CDJ_B_PLAYER


def test_config_reads_cdj_player_env_overrides():
    cfg = Config.from_env({"ORCH_CDJ_A_PLAYER": "3", "ORCH_CDJ_B_PLAYER": "4"})
    assert cfg.cdj_a_player == 3
    assert cfg.cdj_b_player == 4
