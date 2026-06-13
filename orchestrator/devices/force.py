"""Akai Force — Stage 1 clip-matrix controller, driven by MIDI notes/CC."""

import mido

from ..config import (
    FORCE_CLIP_BASE_NOTE,
    FORCE_CONTROL_CH,
    FORCE_STOP_BASE_NOTE,
)
from ..midi import MidiBackend


class ForceController:
    def __init__(self, backend: MidiBackend):
        self.backend = backend

    def launch_clip(self, track: int, scene: int) -> None:
        if not (0 <= track < 8 and 0 <= scene < 8):
            raise ValueError(f"Clip ({track}, {scene}) out of range")
        note = FORCE_CLIP_BASE_NOTE + 8 * track + scene
        self.backend.send(
            mido.Message("note_on", channel=FORCE_CONTROL_CH, note=note, velocity=127)
        )
        print(f"  → Force clip ({track}, {scene})  [note {note}]")

    def stop_track(self, track: int) -> None:
        if not 0 <= track < 8:
            raise ValueError(f"Track {track} out of range")
        note = FORCE_STOP_BASE_NOTE + track
        self.backend.send(
            mido.Message("note_on", channel=FORCE_CONTROL_CH, note=note, velocity=127)
        )
        print(f"  → Force stop track {track}")

    def send_cc(self, control: int, value: int) -> None:
        self.backend.send(
            mido.Message(
                "control_change", channel=FORCE_CONTROL_CH, control=control, value=value
            )
        )
        print(f"  → Force CC{control} = {value}")

    def close(self) -> None:
        self.backend.close()
