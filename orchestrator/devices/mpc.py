"""Akai MPC Live 2 — Stage 2 second pattern source / beat playback.

The MPC Live 2 is a standalone groovebox that the orchestrator drives as a
SECOND clip/sequence grid alongside the Akai Force (wiring guide §Stage 2). It
is MIDI-Learned with the SAME note-map convention as the Force: a clip/sequence
launch is a `note_on` at `MPC_CLIP_BASE_NOTE + 8*track + scene` on a dedicated
control channel, and a track stop is a `note_on` at `MPC_STOP_BASE_NOTE + track`.
Sharing the convention with the Force lets the AI reason about both grids the
same way. The control channel / base notes are documented defaults pending
hardware confirmation (see hardware_checklist).
"""

import mido

from ..config import MPC_CLIP_BASE_NOTE, MPC_CONTROL_CH, MPC_STOP_BASE_NOTE
from ..midi import MidiBackend


class MpcController:
    """Akai MPC Live 2 — clip/sequence-launch controller, driven by MIDI notes.

    Mirrors `ForceController`: an 8×8 grid addressed by note math, plus per-track
    stops. The `launch_clip` / `stop_track` API is what the AI's `launch_mpc_clip`
    and `stop_mpc_track` tools drive through `execute_action`.
    """

    def __init__(self, backend: MidiBackend, channel: int = MPC_CONTROL_CH):
        self.backend = backend
        self.channel = channel

    def launch_clip(self, track: int, scene: int) -> None:
        if not (0 <= track < 8 and 0 <= scene < 8):
            raise ValueError(f"MPC clip ({track}, {scene}) out of range")
        note = MPC_CLIP_BASE_NOTE + 8 * track + scene
        self.backend.send(
            mido.Message("note_on", channel=self.channel, note=note, velocity=127)
        )
        print(f"  → MPC clip ({track}, {scene})  [note {note}]")

    def stop_track(self, track: int) -> None:
        if not 0 <= track < 8:
            raise ValueError(f"MPC track {track} out of range")
        note = MPC_STOP_BASE_NOTE + track
        self.backend.send(
            mido.Message("note_on", channel=self.channel, note=note, velocity=127)
        )
        print(f"  → MPC stop track {track}")

    def close(self) -> None:
        self.backend.close()
