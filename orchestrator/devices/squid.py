"""Pioneer Toraiz Squid — Stage 4 delegated sequencer, arranged over documented MIDI.

The Squid plays its OWN pre-loaded patterns with hardware-tight timing; the AI
ARRANGES them rather than writing notes into it (wiring guide §Stage 4). The B40
research gate established there is NO public Squid SysEx pattern-dump format, so
this controller uses the documented MIDI control surface ONLY — there is no SysEx
serializer here. Two capability groups:

  (1) TRANSPORT — `start` / `stop` / `continue_` send the System Real-Time
      messages (channel-less, 0xFA / 0xFC / 0xFB); `clock_tick` sends one MIDI
      clock pulse (0xF8) so the orchestrator can optionally drive the Squid's
      tempo.
  (2) ARRANGEMENT MACROS — `select_pattern(track, pattern)` sends a Program
      Change on the track's channel (program = pattern index); `mute_track` /
      `unmute_track` send a Control Change on the track's channel (CC
      `SQUID_MUTE_CC`, value 127 = mute, 0 = unmute).

The pattern-select / mute mapping is the most plausible documented learnable
shape, mirroring how the Force / MPC are MIDI-Learned to messages — but whether
the Squid accepts mute/pattern-change over INCOMING MIDI must be verified on the
real unit (the manual documents them as front-panel operations); if not, the
fallback is to pre-arrange patterns by hand and let the AI trigger sections via
transport only (see hardware_checklist in STATE.yaml). Per-track channel,
base channel, and the mute CC are documented defaults pending hardware
confirmation.
"""

import mido

from ..config import (
    SQUID_BASE_CHANNEL,
    SQUID_MUTE_CC,
    SQUID_PATTERN_COUNT,
    SQUID_TRACK_COUNT,
)
from ..midi import MidiBackend


class SquidController:
    """Pioneer Toraiz Squid — transport + arrangement macros over documented MIDI.

    `start` / `stop` / `continue_` / `clock_tick` drive the Squid's transport and
    optional clock sync; `select_pattern` and `mute_track` / `unmute_track` are
    the arrangement macros the AI's Squid tools drive through `execute_action`.
    Track T addresses MIDI channel `base_channel + T`. NO SysEx — the AI arranges
    pre-loaded patterns, it never serializes a pattern to the Squid.
    """

    def __init__(self, backend: MidiBackend, base_channel: int = SQUID_BASE_CHANNEL):
        self.backend = backend
        self.base_channel = base_channel

    # --- Transport (System Real-Time — channel-less) --------------------------
    def start(self) -> None:
        """Start playback from the top (MIDI Start, 0xFA)."""
        self.backend.send(mido.Message("start"))
        print("  → Squid START")

    def stop(self) -> None:
        """Stop playback (MIDI Stop, 0xFC)."""
        self.backend.send(mido.Message("stop"))
        print("  → Squid STOP")

    def continue_(self) -> None:
        """Resume playback from where it stopped (MIDI Continue, 0xFB)."""
        self.backend.send(mido.Message("continue"))
        print("  → Squid CONTINUE")

    def clock_tick(self) -> None:
        """Send one MIDI clock pulse (0xF8). 24 per quarter-note for tempo sync.

        Optional: the orchestrator can drive the Squid's tempo by emitting these
        at the clock rate. Channel-less, like transport.
        """
        self.backend.send(mido.Message("clock"))

    # --- Arrangement macros (per-track, over documented MIDI) -----------------
    def _track_channel(self, track: int) -> int:
        if not 0 <= track < SQUID_TRACK_COUNT:
            raise ValueError(
                f"Squid track {track} out of range 0-{SQUID_TRACK_COUNT - 1}"
            )
        channel = self.base_channel + track
        # Validate the COMPUTED channel, not just the track: a high base_channel
        # can push it past 15 (mido would otherwise raise a confusing "out of
        # range 0-127"). The constraint is base_channel + track_count <= 16, so
        # the top track (track_count - 1) still lands on a valid MIDI channel.
        if not 0 <= channel <= 15:
            raise ValueError(
                f"Squid track {track} on base channel {self.base_channel} maps to "
                f"MIDI channel {channel} (out of range 0-15). Require "
                f"base_channel + track_count <= 16 (here track_count="
                f"{SQUID_TRACK_COUNT})."
            )
        return channel

    def select_pattern(self, track: int, pattern: int) -> None:
        """Select pattern `pattern` on track `track` via Program Change.

        Program Change is the standard "select preset/pattern" message; the Squid
        holds 16 patterns per track. Sent on the track's channel.
        """
        if not 0 <= pattern < SQUID_PATTERN_COUNT:
            raise ValueError(
                f"Squid pattern {pattern} out of range 0-{SQUID_PATTERN_COUNT - 1}"
            )
        channel = self._track_channel(track)
        self.backend.send(
            mido.Message("program_change", channel=channel, program=pattern)
        )
        print(f"  → Squid track {track} → pattern {pattern}  [PC ch{channel}]")

    def mute_track(self, track: int) -> None:
        """Mute a track (CC `SQUID_MUTE_CC` = 127 on the track's channel)."""
        channel = self._track_channel(track)
        self.backend.send(
            mido.Message(
                "control_change", channel=channel, control=SQUID_MUTE_CC, value=127
            )
        )
        print(f"  → Squid mute track {track}  [CC{SQUID_MUTE_CC}=127 ch{channel}]")

    def unmute_track(self, track: int) -> None:
        """Unmute a track (CC `SQUID_MUTE_CC` = 0 on the track's channel)."""
        channel = self._track_channel(track)
        self.backend.send(
            mido.Message(
                "control_change", channel=channel, control=SQUID_MUTE_CC, value=0
            )
        )
        print(f"  → Squid unmute track {track}  [CC{SQUID_MUTE_CC}=0 ch{channel}]")

    def set_track_muted(self, track: int, muted: bool) -> None:
        """Mute or unmute a track from a boolean (convenience for the executor)."""
        if muted:
            self.mute_track(track)
        else:
            self.unmute_track(track)

    def close(self) -> None:
        self.backend.close()
