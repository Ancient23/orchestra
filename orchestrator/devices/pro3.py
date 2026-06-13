"""Sequential Pro 3 — Stage 1 mono lead/bass voice, driven by MIDI CC + notes."""

import mido

from ..config import PRO3_CC, PRO3_CHANNEL
from ..midi import MidiBackend


class Pro3Controller:
    """Sequential Pro 3 — Stage 1 mono lead/bass voice, driven by MIDI CC.

    Parameter changes go out as control-change messages on the Pro 3's receive
    channel. The friendly `param` names map to CC numbers via `PRO3_CC`; the
    `set_param` API is what the AI's `set_pro3_param` tool drives. CC numbers are
    documented defaults pending hardware confirmation (see hardware_checklist).
    """

    def __init__(self, backend: MidiBackend, channel: int = PRO3_CHANNEL):
        self.backend = backend
        self.channel = channel

    def set_param(self, param: str, value: int) -> None:
        if param not in PRO3_CC:
            raise ValueError(f"Unknown Pro 3 param '{param}'. Known: {sorted(PRO3_CC)}")
        if not 0 <= value <= 127:
            raise ValueError(f"Pro 3 CC value {value} out of range 0-127")
        control = PRO3_CC[param]
        self.backend.send(
            mido.Message(
                "control_change",
                channel=self.channel,
                control=control,
                value=value,
            )
        )
        print(f"  → Pro 3 {param} (CC{control}) = {value}")

    # --- Note-output path (B13 performance mode) ---------------------------
    # The performance-mode passthrough routes the human's K-Board playing to the
    # Pro 3 as MIDI notes (it previously emitted CC only). `forward` re-stamps an
    # incoming message onto the Pro 3's receive channel and sends it; only the
    # cheap, musically relevant message types pass (note on/off, pitch-bend,
    # channel aftertouch). It is called from the K-Board input callback, so it
    # does only one in-memory copy + send (no allocation-heavy work on the audio
    # path).
    FORWARDED_TYPES = ("note_on", "note_off", "pitchwheel", "aftertouch")

    def forward(self, message: mido.Message) -> bool:
        """Re-channel and send `message` to the Pro 3 if it is a forwardable type.

        Returns True if the message was forwarded, False if its type is not in
        FORWARDED_TYPES (silently dropped — e.g. polytouch/CC from the K-Board).
        """
        if message.type not in self.FORWARDED_TYPES:
            return False
        self.backend.send(message.copy(channel=self.channel))
        return True

    def close(self) -> None:
        self.backend.close()
