"""Sequential Pro 2 — Stage 2 second mono/paraphonic voice, driven by MIDI notes + CC.

The Pro 2 joins at Stage 2 as a SECOND melodic mono/paraphonic voice alongside
the Pro 3 (wiring guide §Stage 2: "Second mono/paraphonic voice"). Unlike the
Pro 3 — whose Stage-1 pitch path is CV/Gate from the Force and whose USB port was
CC-only — the Pro 2 is driven entirely over MIDI: it receives pitched notes
(note_on / note_off) AND parameter changes (control-change) on its own receive
channel (mioXM DIN Out 2 → Pro 2 MIDI In). So this controller exposes BOTH a
note-output path (the AI plays melodic lines/stabs/bass on it) and a CC path
(the AI shapes its timbre), mirroring the Pro 3's `set_param` and the B13
note-output convention.

The friendly `param` names map to CC numbers via `PRO2_CC`; CC numbers and the
receive channel are documented defaults pending hardware confirmation (see
hardware_checklist in STATE.yaml).
"""

import mido

from ..config import PRO2_CC, PRO2_CHANNEL
from ..midi import MidiBackend


class Pro2Controller:
    """Sequential Pro 2 — second mono/paraphonic voice, driven by MIDI notes + CC.

    Note output: `play_note` / `note_off` send pitched MIDI notes on the Pro 2's
    receive channel — the AI's `play_pro2_note` tool drives these. Parameter
    output: `set_param` sends control-change messages, mapping friendly names to
    CC numbers via `PRO2_CC` — the AI's `set_pro2_param` tool drives these,
    exactly like the Pro 3's `set_pro3_param`.
    """

    def __init__(self, backend: MidiBackend, channel: int = PRO2_CHANNEL):
        self.backend = backend
        self.channel = channel

    # --- Note-output path -----------------------------------------------------
    def play_note(self, note: int, velocity: int = 100) -> None:
        if not 0 <= note <= 127:
            raise ValueError(f"Pro 2 note {note} out of range 0-127")
        if not 0 <= velocity <= 127:
            raise ValueError(f"Pro 2 velocity {velocity} out of range 0-127")
        self.backend.send(
            mido.Message(
                "note_on",
                channel=self.channel,
                note=note,
                velocity=velocity,
            )
        )
        print(f"  → Pro 2 note_on {note} vel {velocity}")

    def note_off(self, note: int) -> None:
        if not 0 <= note <= 127:
            raise ValueError(f"Pro 2 note {note} out of range 0-127")
        self.backend.send(
            mido.Message(
                "note_off",
                channel=self.channel,
                note=note,
                velocity=0,
            )
        )
        print(f"  → Pro 2 note_off {note}")

    # --- Parameter (CC) path --------------------------------------------------
    def set_param(self, param: str, value: int) -> None:
        if param not in PRO2_CC:
            raise ValueError(f"Unknown Pro 2 param '{param}'. Known: {sorted(PRO2_CC)}")
        if not 0 <= value <= 127:
            raise ValueError(f"Pro 2 CC value {value} out of range 0-127")
        control = PRO2_CC[param]
        self.backend.send(
            mido.Message(
                "control_change",
                channel=self.channel,
                control=control,
                value=value,
            )
        )
        print(f"  → Pro 2 {param} (CC{control}) = {value}")

    def close(self) -> None:
        self.backend.close()
