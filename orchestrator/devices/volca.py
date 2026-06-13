"""Korg Volca rack — Stage 3 texture palette, driven by MIDI notes.

The Volca rack joins at Stage 3 as the AI's TEXTURE PALETTE — a library of
short, characterful sound gestures (acid stabs from Volca Bass, FM bells from
Volca FM, analog kick punches from Volca Kick), the *seasoning* of the set, not
the main material (wiring guide §Stage 3). There are NINE Volcas, each on its
own MIDI channel over the mioXM; tempo is handled OUT OF BAND by the analog sync
chain (Mac MIDI clock → Korg SQ-1 → Volca Beats Sync In → daisy-chained through
the rack), so this controller only sends NOTES — it never touches clock.

Per the software-stack guidance, the AI addresses the whole rack through ONE
parameterized `play_volca` tool whose `volca` enum picks the device; the
controller maps each Volca NAME → its MIDI channel via `VOLCA_CHANNELS` and
emits a `note_on` (with an optional matching `note_off` left to the caller, the
same convention as the other note-output voices). One controller, one tool — not
nine — so the rack reads as a single palette.

The per-Volca channel assignments are documented defaults pending hardware
confirmation (see hardware_checklist in STATE.yaml). `set_volca_param` and the
documented per-device quirks (Volca FM NRPN, Volca Beats drum notes 36–47,
Volca Sample velocity caveats) are deliberately DEFERRED to B31.
"""

import mido

from ..config import VOLCA_CHANNELS, VOLCAS
from ..midi import MidiBackend


class VolcaController:
    """Korg Volca rack — texture palette, driven by MIDI notes.

    One controller for all nine Volcas. `play_note(volca, note, velocity)`
    looks up the Volca's MIDI channel in `VOLCA_CHANNELS` and emits a `note_on`
    on it; `note_off(volca, note)` releases it. The AI's `play_volca` tool drives
    `play_note` through `execute_action`. Tempo is the SQ-1 analog-sync chain's
    job (wiring guide §Stage 3) — this controller never sends MIDI clock.
    """

    def __init__(self, backend: MidiBackend):
        self.backend = backend

    def _channel(self, volca: str) -> int:
        if volca not in VOLCA_CHANNELS:
            raise ValueError(
                f"Unknown Volca '{volca}'. Known: {sorted(VOLCA_CHANNELS)}"
            )
        return VOLCA_CHANNELS[volca]

    def play_note(self, volca: str, note: int, velocity: int = 100) -> None:
        channel = self._channel(volca)
        if not 0 <= note <= 127:
            raise ValueError(f"Volca note {note} out of range 0-127")
        if not 0 <= velocity <= 127:
            raise ValueError(f"Volca velocity {velocity} out of range 0-127")
        self.backend.send(
            mido.Message(
                "note_on",
                channel=channel,
                note=note,
                velocity=velocity,
            )
        )
        print(f"  → Volca {volca} (ch {channel}) note_on {note} vel {velocity}")

    def note_off(self, volca: str, note: int) -> None:
        channel = self._channel(volca)
        if not 0 <= note <= 127:
            raise ValueError(f"Volca note {note} out of range 0-127")
        self.backend.send(
            mido.Message(
                "note_off",
                channel=channel,
                note=note,
                velocity=0,
            )
        )
        print(f"  → Volca {volca} (ch {channel}) note_off {note}")

    def close(self) -> None:
        self.backend.close()


__all__ = ["VolcaController", "VOLCAS", "VOLCA_CHANNELS"]
