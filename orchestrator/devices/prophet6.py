"""Sequential Prophet-6 — Stage 2 polyphonic chord/pad voice (notes + CC).

The Prophet-6 joins at Stage 2 as the rig's ONLY true polyphonic voice — the
chord/pad instrument (wiring guide §Stage 2: "Polyphonic chord/pad voice (only
true poly)"). Like the Pro 2 it is driven entirely over MIDI (mioXM DIN Out 3 →
Prophet-6 MIDI In — it has no CV), so this controller exposes BOTH a note-output
path and a CC path. The difference from the mono Pro 2 / Pro 3 is POLYPHONY: the
Prophet-6 can sound many notes at once, so its note path plays CHORDS — one
`note_on` per voice on the SAME receive channel — as well as single notes.

This mirrors the Pro 2's `play_note` / `set_param` (B24) and the B13 note-output
convention; `play_chord` / `notes_off` / `all_notes_off` add the polyphonic
surface. The friendly `param` names map to CC numbers via `PROPHET6_CC`; CC
numbers and the receive channel are documented defaults pending hardware
confirmation (see hardware_checklist in STATE.yaml).
"""

import mido

from ..config import PROPHET6_CC, PROPHET6_CHANNEL
from ..midi import MidiBackend


class Prophet6Controller:
    """Sequential Prophet-6 — polyphonic chord/pad voice, driven by MIDI notes + CC.

    Note output: `play_note` plays one note; `play_chord` plays a chord as one
    `note_on` per voice on the Prophet-6's single receive channel (true poly).
    `note_off` / `notes_off` / `all_notes_off` release notes. Parameter output:
    `set_param` sends control-change messages, mapping friendly names to CC
    numbers via `PROPHET6_CC` — the AI's `set_prophet6_param` tool drives these,
    exactly like the Pro 3's `set_pro3_param` and the Pro 2's `set_pro2_param`.
    """

    def __init__(self, backend: MidiBackend, channel: int = PROPHET6_CHANNEL):
        self.backend = backend
        self.channel = channel

    # --- Note-output path -----------------------------------------------------
    def play_note(self, note: int, velocity: int = 100) -> None:
        if not 0 <= note <= 127:
            raise ValueError(f"Prophet-6 note {note} out of range 0-127")
        if not 0 <= velocity <= 127:
            raise ValueError(f"Prophet-6 velocity {velocity} out of range 0-127")
        self.backend.send(
            mido.Message(
                "note_on",
                channel=self.channel,
                note=note,
                velocity=velocity,
            )
        )
        print(f"  → Prophet-6 note_on {note} vel {velocity}")

    def play_chord(self, notes: list[int], velocity: int = 100) -> None:
        """Sound a chord — one `note_on` per voice on the single receive channel.

        This is the polyphonic surface the Prophet-6 exists for: every note in
        `notes` is emitted as its own `note_on` on `self.channel`, so the synth
        holds them simultaneously (it is in poly mode). Validation happens for
        ALL notes BEFORE anything is sent, so an out-of-range note in the chord
        leaves nothing partially played.
        """
        if not notes:
            raise ValueError("Prophet-6 chord must contain at least one note")
        if not 0 <= velocity <= 127:
            raise ValueError(f"Prophet-6 velocity {velocity} out of range 0-127")
        for note in notes:
            if not 0 <= note <= 127:
                raise ValueError(f"Prophet-6 note {note} out of range 0-127")
        # De-duplicate while preserving order (F7): a repeated pitch (e.g.
        # [60, 60, 67]) would otherwise send doubled note_ons and waste a poly
        # voice on a note already sounding. dict.fromkeys keeps the first
        # occurrence's order.
        unique_notes = list(dict.fromkeys(notes))
        for note in unique_notes:
            self.backend.send(
                mido.Message(
                    "note_on",
                    channel=self.channel,
                    note=note,
                    velocity=velocity,
                )
            )
        print(f"  → Prophet-6 chord {unique_notes} vel {velocity}")

    def note_off(self, note: int) -> None:
        if not 0 <= note <= 127:
            raise ValueError(f"Prophet-6 note {note} out of range 0-127")
        self.backend.send(
            mido.Message(
                "note_off",
                channel=self.channel,
                note=note,
                velocity=0,
            )
        )
        print(f"  → Prophet-6 note_off {note}")

    def notes_off(self, notes: list[int]) -> None:
        """Release a set of notes — one `note_off` per voice (chord release)."""
        for note in notes:
            self.note_off(note)

    def all_notes_off(self) -> None:
        """Panic/release: send the All Notes Off CC (123) on the channel."""
        self.backend.send(
            mido.Message(
                "control_change",
                channel=self.channel,
                control=123,
                value=0,
            )
        )
        print("  → Prophet-6 all notes off")

    # --- Parameter (CC) path --------------------------------------------------
    def set_param(self, param: str, value: int) -> None:
        if param not in PROPHET6_CC:
            raise ValueError(
                f"Unknown Prophet-6 param '{param}'. Known: {sorted(PROPHET6_CC)}"
            )
        if not 0 <= value <= 127:
            raise ValueError(f"Prophet-6 CC value {value} out of range 0-127")
        control = PROPHET6_CC[param]
        self.backend.send(
            mido.Message(
                "control_change",
                channel=self.channel,
                control=control,
                value=value,
            )
        )
        print(f"  → Prophet-6 {param} (CC{control}) = {value}")

    def close(self) -> None:
        self.backend.close()
