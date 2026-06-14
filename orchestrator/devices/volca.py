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
confirmation (see hardware_checklist in STATE.yaml).

B31 adds `set_param(volca, param, value)` plus the three documented per-device
quirks from the wiring guide §Stage 3:
  * Volca FM automates parameters via NRPN, not plain CC — `set_param` emits the
    standard 4-message NRPN CC sequence (CC99 param-MSB, CC98 param-LSB, CC6
    data-MSB, CC38 data-LSB) for FM params, and a single CC for every other Volca.
  * Volca Beats triggers its individual drums on MIDI notes 36–47 — exposed as a
    named drum map (`VOLCA_BEATS_NOTES`) and a range check on the Beats.
  * Volca Sample ignores MIDI velocity for some parameters — flagged so callers
    don't expect those parts to scale with velocity.
"""

import mido

from ..config import (
    VOLCA_BEATS_NOTE_HIGH,
    VOLCA_BEATS_NOTE_LOW,
    VOLCA_BEATS_NOTES,
    VOLCA_CHANNELS,
    VOLCA_FM_NRPN,
    VOLCA_NRPN_DATA_LSB_CC,
    VOLCA_NRPN_DATA_MSB_CC,
    VOLCA_NRPN_PARAM_LSB_CC,
    VOLCA_NRPN_PARAM_MSB_CC,
    VOLCA_PARAM_CC,
    VOLCA_SAMPLE_VELOCITY_INSENSITIVE,
    VOLCAS,
)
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
        # The Volca Beats triggers its individual drums ONLY on notes 36–47
        # (wiring guide §Stage 3 quirk 2); a note outside that band wouldn't hit a
        # drum. Enforce it for the Beats specifically (other Volcas accept the
        # full 0–127 note range) so a bad note is rejected, not sent into silence.
        if volca == "beats" and not (
            VOLCA_BEATS_NOTE_LOW <= note <= VOLCA_BEATS_NOTE_HIGH
        ):
            raise ValueError(
                f"Volca Beats note {note} out of range "
                f"{VOLCA_BEATS_NOTE_LOW}-{VOLCA_BEATS_NOTE_HIGH} (its drum notes)"
            )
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

    # --- B31: parameter automation (CC for most Volcas, NRPN for the FM) -----
    def params_for(self, volca: str) -> list[str]:
        """The friendly parameter names `set_param` accepts for this Volca.

        Volca FM is driven by NRPN (`VOLCA_FM_NRPN`); every other Volca that has a
        param map uses plain CC (`VOLCA_PARAM_CC`). Used to validate input and to
        build the tool's per-device vocabulary.
        """
        if volca == "fm":
            return sorted(VOLCA_FM_NRPN)
        return sorted(VOLCA_PARAM_CC.get(volca, {}))

    def set_param(self, volca: str, param: str, value: int) -> None:
        """Set a parameter on one Volca.

        For the Volca FM this emits the standard 4-message NRPN write (CC99 param
        MSB → CC98 param LSB → CC6 data MSB → CC38 data LSB), because the FM
        automates parameters over NRPN, not CC (wiring guide §Stage 3 quirk).
        For every other Volca this is a single MIDI CC. Both validate the volca
        name, the param name (per that device's map), and value 0–127, and send
        nothing on a rejected call.
        """
        channel = self._channel(volca)
        if not 0 <= value <= 127:
            raise ValueError(f"Volca param value {value} out of range 0-127")

        if volca == "fm":
            if param not in VOLCA_FM_NRPN:
                raise ValueError(
                    f"Unknown Volca FM param '{param}'. Known: {sorted(VOLCA_FM_NRPN)}"
                )
            msb, lsb = VOLCA_FM_NRPN[param]
            # NRPN = a fixed 4-CC sequence. Order matters: select the parameter
            # (param MSB then LSB) before sending the data (data MSB then LSB).
            for control, ctl_value in (
                (VOLCA_NRPN_PARAM_MSB_CC, msb),
                (VOLCA_NRPN_PARAM_LSB_CC, lsb),
                (VOLCA_NRPN_DATA_MSB_CC, value),
                (VOLCA_NRPN_DATA_LSB_CC, 0),
            ):
                self.backend.send(
                    mido.Message(
                        "control_change",
                        channel=channel,
                        control=control,
                        value=ctl_value,
                    )
                )
            print(f"  → Volca fm (ch {channel}) {param} NRPN ({msb},{lsb}) = {value}")
            return

        device_map = VOLCA_PARAM_CC.get(volca, {})
        if param not in device_map:
            raise ValueError(
                f"Unknown Volca {volca} param '{param}'. Known: {sorted(device_map)}"
            )
        control = device_map[param]
        self.backend.send(
            mido.Message(
                "control_change",
                channel=channel,
                control=control,
                value=value,
            )
        )
        note = ""
        if volca == "sample" and param in VOLCA_SAMPLE_VELOCITY_INSENSITIVE:
            note = " (velocity-insensitive)"
        print(f"  → Volca {volca} (ch {channel}) {param} (CC{control}) = {value}{note}")

    def close(self) -> None:
        self.backend.close()


__all__ = [
    "VolcaController",
    "VOLCAS",
    "VOLCA_CHANNELS",
    "VOLCA_PARAM_CC",
    "VOLCA_FM_NRPN",
    "VOLCA_BEATS_NOTES",
    "VOLCA_BEATS_NOTE_LOW",
    "VOLCA_BEATS_NOTE_HIGH",
    "VOLCA_SAMPLE_VELOCITY_INSENSITIVE",
]
