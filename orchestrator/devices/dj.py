"""Stage 5 DJ control surface — DJM-A9, DJS-1000, CDJ-3000X (B51).

B50 gave the orchestrator EARS on the DJ side (the Pro DJ Link *listener*, a pure
reader of the Pioneer network). B51 gives it HANDS: three controllers that
actually drive the DJ gear during a set, each matching the documented control
surface in the wiring guide §Stage 5 device table.

  * ``DjmController``  — DJM-A9 "filter performance" → MIDI CC. The per-channel
    COLOR/FILTER knob (LPF below centre, HPF above) is the canonical filter-throw
    control, exposed over MIDI CC on the DJM's four input channels.
  * ``DjsController``  — DJS-1000 "Performance samples" → MIDI note triggers. Each
    of the 16 pads fires a sample on an incoming note.
  * ``CdjController``  — CDJ-3000X track loading. This is NOT a plain-MIDI surface:
    the wiring guide documents it as "Track loading via Rekordbox-on-Mac ... via
    HID", so this controller drives an injectable ``loader(deck, track_id)``
    callable rather than opening a MIDI port. The live loader (Rekordbox / a HID
    link over the Pro DJ Link network) is the uncertain, hardware-only surface
    flagged to the hardware_checklist; tests inject a fake loader.

The DJM/DJS CC numbers, base notes, and channels are documented DEFAULTS pending
hardware confirmation (see hardware_checklist in STATE.yaml). All three are
asserted against the in-memory ``FakeMidiBackend`` / a fake loader — no real MIDI
port and no real HID device is ever opened in CI.
"""

import mido

from ..config import (
    CDJ_DECKS,
    DJM_CHANNEL,
    DJM_FILTER_CC,
    DJS_CHANNEL,
    DJS_PAD_BASE_NOTE,
    DJS_PAD_COUNT,
)
from ..midi import MidiBackend


class DjmController:
    """Pioneer DJM-A9 — filter/colour performance over MIDI CC.

    ``set_filter(channel, value)`` sweeps the colour/filter knob of one of the
    DJM's four input channels (1-4); the AI's ``set_djm_filter`` tool drives it
    through ``execute_action``. Value 0-127, ``DJM_FILTER_CENTER`` (~64) is the
    off detent. The DJM transmits/receives on a single global MIDI channel
    (``DjmController.channel``); the per-channel filter knobs are distinguished by
    their CC numbers (``DJM_FILTER_CC``), not by MIDI channel.
    """

    def __init__(self, backend: MidiBackend, channel: int = DJM_CHANNEL):
        self.backend = backend
        self.channel = channel

    def set_filter(self, dj_channel: int, value: int) -> None:
        if dj_channel not in DJM_FILTER_CC:
            raise ValueError(
                f"DJM channel {dj_channel} out of range "
                f"{sorted(DJM_FILTER_CC)} (the DJM-A9's four input channels)"
            )
        if not 0 <= value <= 127:
            raise ValueError(f"DJM filter value {value} out of range 0-127")
        control = DJM_FILTER_CC[dj_channel]
        self.backend.send(
            mido.Message(
                "control_change",
                channel=self.channel,
                control=control,
                value=value,
            )
        )
        print(
            f"  → DJM ch{dj_channel} filter = {value}  [CC{control} ch{self.channel}]"
        )

    def close(self) -> None:
        self.backend.close()


class DjsController:
    """Pioneer DJS-1000 — performance-sample triggers over MIDI notes.

    ``fire_sample(pad)`` triggers one of the 16 pads (0-15) with a ``note_on`` at
    ``DJS_PAD_BASE_NOTE + pad`` on the DJS's control channel; the AI's
    ``fire_djs_sample`` tool drives it through ``execute_action``. A momentary
    trigger like a clip launch — a follow-up ``note_off`` is sent so the sample
    pad isn't left held.
    """

    def __init__(self, backend: MidiBackend, channel: int = DJS_CHANNEL):
        self.backend = backend
        self.channel = channel

    def fire_sample(self, pad: int, velocity: int = 127) -> None:
        if not 0 <= pad < DJS_PAD_COUNT:
            raise ValueError(f"DJS pad {pad} out of range 0-{DJS_PAD_COUNT - 1}")
        if not 0 <= velocity <= 127:
            raise ValueError(f"DJS velocity {velocity} out of range 0-127")
        note = DJS_PAD_BASE_NOTE + pad
        self.backend.send(
            mido.Message("note_on", channel=self.channel, note=note, velocity=velocity)
        )
        # Release the pad immediately — a sample trigger is momentary, we don't
        # want the note left held on (mirrors a clip-launch one-shot).
        self.backend.send(
            mido.Message("note_off", channel=self.channel, note=note, velocity=0)
        )
        print(f"  → DJS pad {pad} fire  [note {note} ch{self.channel}]")

    def close(self) -> None:
        self.backend.close()


def _noop_loader(deck: str, track_id: int) -> None:
    """Default CDJ loader: record the intent only (no real HID device).

    The live loader (Rekordbox-on-Mac / a HID link over the Pro DJ Link network)
    is the uncertain, hardware-only surface flagged to the hardware_checklist, so
    the default does nothing on the wire. ``CdjController`` still records every
    ``(deck, track_id)`` so the orchestrator's intent is inspectable and the
    executor can echo it into ``SessionState`` regardless of a connected rig.
    """
    return None


class CdjController:
    """Pioneer CDJ-3000X — track loading via Rekordbox-on-Mac / HID.

    Track loading is NOT a plain-MIDI surface (wiring guide §Stage 5 device
    table: "Track loading via Rekordbox-on-Mac ... via HID"), so this controller
    drives an injectable ``loader(deck, track_id)`` callable rather than opening a
    MIDI port. ``load_track(deck, track_id)`` asks the loader to load a Rekordbox
    track id onto deck "A" or "B"; the AI's ``load_track_on_cdj`` tool drives it
    through ``execute_action``. The Pro DJ Link *listener* (B50) then reports the
    deck's real loaded-track id / BPM back into state once the load lands.

    ``loader`` defaults to a no-op that only records the intent (see
    ``_noop_loader``); the live Rekordbox/HID loader is the hardware-only surface
    flagged to the hardware_checklist. Every load is appended to ``loaded`` for
    inspection / test assertions.
    """

    def __init__(self, loader=None):
        self.loader = loader if loader is not None else _noop_loader
        self.loaded: list[tuple[str, int]] = []

    def load_track(self, deck: str, track_id: int) -> None:
        if deck not in CDJ_DECKS:
            raise ValueError(
                f"CDJ deck {deck!r} unknown — known decks: {list(CDJ_DECKS)}"
            )
        if not isinstance(track_id, int) or track_id < 1:
            raise ValueError(
                f"CDJ track_id {track_id!r} must be a positive Rekordbox track id"
            )
        self.loader(deck, track_id)
        self.loaded.append((deck, track_id))
        print(f"  → CDJ {deck} load track {track_id}  [Rekordbox/HID]")

    def close(self) -> None:
        # No MIDI port / HID handle owned here by default; nothing to release.
        return None
