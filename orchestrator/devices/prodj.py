"""Pioneer Pro DJ Link listener — Stage 5 DJ-side ears (B50).

A background listener that joins the Pioneer Pro DJ Link network and copies what
the two CDJ-3000X decks are broadcasting — loaded track id + live BPM — into the
shared ``SessionState`` (fields ``cdj_a_track`` / ``cdj_b_track`` /
``cdj_a_bpm`` / ``cdj_b_bpm``) so the AI sees the DJ side each decision cycle.

This is the DJ-side Listener corner of the architecture (mirrors the K-Board
listener): it ONLY READS the Pioneer network and writes to state — it never
sends to the gear (track loading + DJM control are B51). Like the optional
Ableton Link clock and the web dashboard, the underlying library is an OPTIONAL
dependency imported LAZILY, so the core CLI/loop and the whole test suite run
without it installed.

  * The protocol is reverse-engineered; the library is ``python-prodj-link``
    (imported as ``prodj``). It is not on PyPI / ships no packaging metadata, so
    it is installed manually only for the live DJ side:
    ``uv pip install 'git+https://github.com/flesniak/python-prodj-link.git'``.
  * ``ProDjListener(state, ...)`` with no ``link_source`` lazily constructs the
    real ``prodj.core.prodj.ProDj`` and raises a clear error if the dep is
    missing — only the live DJ path needs it.
  * Tests inject a FAKE ``link_source`` (a tiny stand-in for ``ProDj``) and drive
    synthetic CDJ updates into state — no real network, no Pioneer peers (per the
    hard rules).

Mapping: Pro DJ Link addresses each device by a 1-based PLAYER NUMBER. The two
CDJs are mapped to decks "A" and "B" by ``cdj_a_player`` / ``cdj_b_player``
(defaults 1 / 2). A client update for any other player number (the DJM, the
DJS-1000, the Squid) is ignored here — those are B51's concern. ``crossfader_position``
is NOT carried by Pro DJ Link status packets (it is a DJM mixer field), so the
listener never touches it; it stays at its neutral default until B51's DJM tools.
"""

import threading

from ..config import CDJ_A_PLAYER, CDJ_B_PLAYER
from ..state import SessionState


def _coerce_bpm(value) -> float | None:
    """Normalize a CDJ ``bpm`` reading to a float, or None when unavailable.

    ``python-prodj-link`` reports ``bpm`` as a float when known and the string
    ``"-"`` (or leaves it unset) when a deck has no track / hasn't reported yet;
    map anything non-numeric to None so state carries a clean ``float | None``.
    """
    if value is None:
        return None
    try:
        bpm = float(value)
    except (TypeError, ValueError):
        return None
    # A CDJ with no track loaded can report 0.0 BPM — treat that as "unknown"
    # so the AI doesn't read it as a real (impossible) tempo.
    return bpm if bpm > 0 else None


class ProDjListener:
    """Pro DJ Link listener thread updating CDJ A/B fields in ``SessionState``.

    Construction:
      * ``state`` — the shared ``SessionState`` the listener writes into (the same
        object the loop mutates; single shared instance, function-shape).
      * ``cdj_a_player`` / ``cdj_b_player`` — Pro DJ Link player numbers mapped to
        decks A and B.
      * ``link_source`` — the ``ProDj``-like object. Omit it on the live path and
        the real ``prodj.core.prodj.ProDj`` is lazily imported/constructed (raising
        a clear error if the optional dep is missing). Tests pass a fake here.

    The ``link_source`` contract (the surface this class uses, matching
    ``python-prodj-link``'s ``ProDj``):
      * ``set_client_change_callback(cb)`` — register ``cb(player_number)``,
        called whenever a player's state changes.
      * ``cl.getClient(player_number)`` — return that player's state object (or
        None), exposing ``.player_number``, ``.bpm``, ``.track_id``.
      * ``start()`` / ``stop()`` — run / halt the network listener threads.

    Threading: the link source invokes the callback from its own listener thread
    while the asyncio loop reads ``state`` between decisions. Each callback does a
    couple of cheap field writes under a lock; the writes are independent scalars,
    so the loop always sees a consistent-enough snapshot for one cycle.
    """

    def __init__(
        self,
        state: SessionState,
        cdj_a_player: int = CDJ_A_PLAYER,
        cdj_b_player: int = CDJ_B_PLAYER,
        link_source=None,
    ):
        self.state = state
        self.cdj_a_player = cdj_a_player
        self.cdj_b_player = cdj_b_player
        self._lock = threading.Lock()
        self._running = False
        self.link = link_source if link_source is not None else self._make_prodj()
        # Player number -> the state field-pair it drives. Built once so the
        # callback is a cheap dict lookup keyed by the incoming player number.
        self._deck_for_player = {
            cdj_a_player: ("cdj_a_track", "cdj_a_bpm"),
            cdj_b_player: ("cdj_b_track", "cdj_b_bpm"),
        }
        self.link.set_client_change_callback(self._on_client_change)

    @staticmethod
    def _make_prodj():
        """Lazily import + construct the real ``ProDj`` (optional dep).

        Raises a clear, actionable ``RuntimeError`` when ``python-prodj-link`` is
        not installed, exactly like the optional Link clock — so the live DJ path
        fails fast with install instructions, while tests (which inject a fake
        ``link_source``) never reach here.
        """
        try:
            from prodj.core.prodj import ProDj
        except ImportError as e:  # pragma: no cover - exercised via monkeypatch
            raise RuntimeError(
                "The Pro DJ Link listener requires the optional "
                "'python-prodj-link' dependency, which is not installed. "
                "It is not on PyPI; install it manually with:\n"
                "    uv pip install "
                "'git+https://github.com/flesniak/python-prodj-link.git'\n"
                "or run without the DJ side (the default)."
            ) from e
        return ProDj()

    def _on_client_change(self, player_number: int) -> None:
        """Callback from the link source's thread: refresh that deck's state.

        Ignores player numbers that aren't one of the two mapped CDJs (the DJM /
        DJS-1000 / Squid). Writes the track id and a cleaned BPM into the field
        pair for deck A or B under the lock.
        """
        fields = self._deck_for_player.get(player_number)
        if fields is None:
            return
        track_field, bpm_field = fields
        client = self.link.cl.getClient(player_number)
        if client is None:
            track_id = None
            bpm = None
        else:
            track_id = getattr(client, "track_id", None) or None
            bpm = _coerce_bpm(getattr(client, "bpm", None))
        with self._lock:
            setattr(self.state, track_field, track_id)
            setattr(self.state, bpm_field, bpm)

    def start(self) -> None:
        """Start the Pro DJ Link network listener (idempotent)."""
        if self._running:
            return
        self.link.start()
        self._running = True

    def stop(self) -> None:
        """Stop the listener and clear the DJ-side state (idempotent)."""
        if not self._running:
            return
        self.link.stop()
        self._running = False
        with self._lock:
            self.state.cdj_a_track = None
            self.state.cdj_b_track = None
            self.state.cdj_a_bpm = None
            self.state.cdj_b_bpm = None

    def close(self) -> None:
        self.stop()
