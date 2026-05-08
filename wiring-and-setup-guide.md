# AI DJ/Music Creation Rig — Wiring & Setup Guide

Five stages, each builds on the previous one. Don't try to wire everything at once — get Stage 1 working end-to-end before adding gear.

---

## Architecture overview

Your rig has **two independent networks** plus point-to-point analog connections:

1. **Pro DJ Link (Pioneer)** — Gigabit Ethernet between the 2× CDJ-3000X, DJM-A9, DJS-1000, Squid, and Mac. Carries BPM, beat grid, track metadata, sync.
2. **USB-MIDI star** — Mac is the hub. Every device's USB-B (or DIN MIDI through a multi-port interface) lands at the Mac via a powered USB hub.
3. **Ableton Link** — separate Ethernet network for tempo sync between Force, MPC, and Mac. Easiest path: dedicated cheap Gigabit switch, isolated from the Pro DJ Link network.

Audio uses a **two-tier mix bus**:

- **Mackie Onyx 12** sums all studio gear (synths, Volcas, Force, MPC) → its main output becomes one stereo source.
- **DJM-A9** is the live performance master. The Mackie's main lands on Channel 4. Channels 1–2 are the CDJs, Channel 3 is the DJS-1000.
- DJM master out → studio monitors.

This gives the AI a single, clean live-performance gesture for the entire studio side: "raise/lower/filter Channel 4."

---

## Hardware roles in the AI system

| Device | Role | Control surface for AI |
|---|---|---|
| Mac Mini | Orchestrator, runs Python agent | n/a (it *is* the AI) |
| Akai Force | Live-arrangement matrix (Ableton Session View) | MIDI clip launching, scene fires, CV/Gate to Pro 3 |
| MPC Live 2 | Beat/finished material playback, second pattern source | MIDI sequence triggers, 8 CV/Gate outs |
| Toraiz Squid | Delegated sequencer; writes the AI's notes for it | SysEx pattern writes, MIDI track muting, CV out |
| Pioneer CDJ-3000X (×2) | Track playback for DJ side | Track loading via Rekordbox-on-Mac, hot cues, beat jumps via HID |
| DJM-A9 | Live mix master, FX, filter performance | MIDI CC for filters/EQ/FX, channel faders |
| DJS-1000 | Performance samples (stabs, drops, vocal hits) | MIDI note triggers for samples, scene changes |
| Sequential Pro 3 | Mono lead/bass voice, modular-style CV destination | CV/Gate from Force or MPC, MIDI for paraphonic |
| Sequential Pro 2 | Second mono/paraphonic voice | CV/Gate or MIDI |
| Sequential Prophet-6 | Polyphonic chord/pad voice (only true poly) | MIDI notes + CC, no CV |
| Korg Volca rack (×9) | Texture palette — short, characterful gestures | MIDI notes + CC per Volca, analog sync chain for tempo |
| Mackie Onyx 12 | Studio sub-mix, multi-track USB recording | Optional MIDI/USB control of FX/levels |
| K-Board Pro 4 | Human MPE input surface | USB MIDI in, used by AI as a listening surface |

---

## Master cable inventory

Buy once, label everything, you're set.

| Cable / Item | Quantity | Purpose |
|---|---|---|
| CAT6 Ethernet (1m) | 8 | Pro DJ Link + Link networks |
| Gigabit Ethernet switch (5-port, 1000BASE-TX) | 2 | Pro DJ Link hub + Link hub |
| USB-A → USB-B cables | 8 | All devices with USB-B → Mac |
| Powered USB-A hub (10-port) | 1 | Mac Mini USB expansion |
| Multi-port MIDI interface (iConnectivity mioXM or mio10) | 1 | DIN MIDI fan-out for synths + Volcas |
| 3.5mm TS cables | 12 | CV/Gate runs to Pro 3 / Pro 2 / Volca sync |
| 3.5mm-to-DIN MIDI adapters | 12 | Volca MIDI inputs |
| 5-pin DIN MIDI cables (1m) | 8 | Sequentials, MPC, DJS-1000, Squid |
| 1/4" TRS cables (balanced, 1–2m) | 16 | Audio runs to Mackie & DJM |
| Coaxial digital RCA cables | 2 | CDJs digital out → DJM digital in |
| XLR cables (3m) | 2 | DJM master → monitors |
| Hosa YMM-261 (TRS-to-dual TSF) | 4 | Optional: split MPC CV outs |
| Small sub-mixer (Mackie 402VLZ4 or Mix5) | 1 | Sum 3× Volca Mix → Mackie stereo channel |
| Korg SQ-1 (or any MIDI-clock-to-analog-sync box) | 1 | Drives Volca sync chain from Mac MIDI clock |

---

## Stage 1 — First closed loop

**Gear active:** Mac, Akai Force, Sequential Pro 3, K-Board Pro 4, studio monitors (direct from Force).
**Goal:** Validate the AI control loop end-to-end with the smallest possible setup. Force as live-arrangement matrix, Pro 3 as the voice, K-Board as your input surface. This is the stage where you write and debug the orchestrator.

### Wiring

```
Mac Mini ── USB-A ──> Powered USB hub
                       ├──> Force USB-B
                       ├──> Pro 3 USB-B          (parameter changes via MIDI CC)
                       └──> K-Board Pro 4 USB    (MPE input from human)

Force CV/Gate Out 1 ── 3.5mm TS ──> Pro 3 CV In 1   (note pitch, scaled)
Force CV/Gate Out 2 ── 3.5mm TS ──> Pro 3 CV In 2   (gate, configured as gate)
Force CV/Gate Out 3 ── 3.5mm TS ──> Pro 3 CV In 3   (filter cutoff modulation)
Force CV/Gate Out 4 ── 3.5mm TS ──> Pro 3 CV In 4   (free — assign in mod matrix)

Pro 3 audio L/R    ── 1/4" TRS ──> Force Inputs 1/2  (for sampling Pro 3 into Force)
Force Master Out   ── 1/4" TRS ──> Studio monitors
```

#### Diagram legend

Edge styles used in the Mermaid diagrams below:

- `-->|USB-MIDI|` solid arrow — USB MIDI bus (data + bus power)
- `-.->|CV/Gate|` dotted arrow — analog 3.5mm TS control voltage
- `==>|audio|` thick arrow — analog audio signal (1/4" TRS)

```mermaid
flowchart LR
    subgraph Mac[Mac Mini]
        Orchestrator[orchestrator.py]
    end

    Hub[Powered USB hub]

    subgraph Force[Akai Force]
        ForceUSB[USB-B]
        ForceCV[CV/Gate Outs 1-4]
        ForceIn[Inputs 1/2]
        ForceMaster[Master Out]
    end

    subgraph Pro3[Sequential Pro 3]
        Pro3USB[USB-B]
        Pro3CV[CV Ins 1-4]
        Pro3Audio[Audio L/R]
    end

    subgraph KBoard[K-Board Pro 4]
        KBUSB[USB]
    end

    Monitors[Studio monitors]

    Orchestrator -->|USB-MIDI| Hub
    Hub -->|USB-MIDI| ForceUSB
    Hub -->|USB-MIDI| Pro3USB
    Hub -->|USB-MIDI| KBUSB

    ForceCV -.->|CV/Gate pitch| Pro3CV
    ForceCV -.->|CV/Gate gate| Pro3CV
    ForceCV -.->|CV/Gate cutoff| Pro3CV
    ForceCV -.->|CV/Gate free| Pro3CV

    Pro3Audio ==>|audio L/R| ForceIn
    ForceMaster ==>|audio L/R| Monitors
```

### Setup steps

1. **Power up gear before connecting USB.** Mac last.
2. **Pro 3 CV scaling.** Globals → CV In/Out Scaling. Force sends 0–5V; Pro 3 expects 0–10V. Calibrate by playing a known note from Force's CV output, adjust Pro 3's CV In 1 scaling until middle C tracks correctly. CV In 2 → set as Gate input. CV In 3 → assign in mod matrix to filter cutoff.
3. **Force CV track.** Create a CV track. Track Edit → Output: CV/Gate, Pitch → Output 1, Gate → Output 2. Lay down a 4-bar test pattern.
4. **Force MIDI map for clip launching.** Edit → MIDI Learn. Pick a control channel (e.g. Ch 16). Map Note 36 to clip slot (track 0, scene 0), Note 37 to (0, 1), etc. So Note `36 + 8*track + scene` addresses any (track, scene). The orchestrator uses this convention.
5. **K-Board Pro 4** appears as a class-compliant USB MIDI device. No driver needed. Verify with `mido.get_input_names()`.
6. **Hello world.** Run the starter orchestrator (see software guide). With the random-picker mode, it should fire clips on the bar. Then enable Claude-driven mode and confirm decisions arrive every 4–8 bars.

### Validation test

Run these in order with all gear powered on and connected. Each step has a clear pass/fail outcome — don't move on until the previous one passes.

1. **Port enumeration.** From the repo root, run:

   ```bash
   uv run python orchestrator.py list-ports
   ```

   **Expected output:** at least one MIDI output line containing `Force` (e.g. `Akai Force` or `Force Public`) and at least one MIDI input line containing `K-Board` (e.g. `K-Board Pro 4`). The Pro 3 should also appear as both an input and an output.
   **Fail mode:** missing names → check the powered hub has bus power, replug USB cables, re-run with the hub-bypassed (Mac direct → device) to isolate.

2. **K-Board emits MIDI.** Confirm the K-Board enumerates *and* sends note data:

   ```bash
   uv run python -c "import mido; \
   port_name = next(n for n in mido.get_input_names() if 'K-Board' in n); \
   print('opening', port_name); \
   inp = mido.open_input(port_name); \
   [print(msg) for msg in inp]"
   ```

   Press a key on the K-Board.
   **Expected:** `note_on` and `note_off` messages stream to stdout, with sensible note numbers (60 = middle C area) and non-zero velocity.
   **Fail mode:** port opens but no messages → K-Board may be in a non-MIDI mode; check its mode switch / KMI editor.

3. **Pro 3 CV calibration (pitch tracking).** With the Force CV track playing a single sustained C3 out CV/Gate Out 1 → Pro 3 CV In 1:
   - On the Pro 3 front panel, tune the oscillator with no CV applied so it plays middle C (C4) into the Force inputs.
   - Engage CV In 1 routing to oscillator pitch (Globals → CV In/Out Scaling).
   - Trigger the held C3 note from Force; the Pro 3 should now sound at C4 (or whatever your offset).
   - Move the Force note up one octave; the Pro 3 should track up exactly one octave (1.000 V/oct after scaling).
   **Pass:** octave intervals from Force produce octaves on the Pro 3, audible on the monitors.
   **Fail:** pitch drifts off — adjust Pro 3 CV In 1 scaling in Globals until octaves track.

4. **Random-mode end-to-end.** Run:

   ```bash
   uv run python orchestrator.py random
   ```

   **Expected:**
   - Console prints clip-fire decisions on bar boundaries (look at timestamps; deltas should match the bar length at the configured tempo).
   - On the Force, the clip-launch pad LEDs light up matching the (track, scene) coordinates the orchestrator logs. Map check: a logged fire of `(track=0, scene=0)` should light the top-left clip pad (Note 36); `(track=1, scene=0)` lights the pad immediately to the right (Note 44 with the `36 + 8*track + scene` convention).
   - Audio reaches the studio monitors via the Force Master Out.
   **Fail modes:** wrong pads light → MIDI map drift; redo Edit → MIDI Learn. No audio → check Force Master Out level and monitor input.

5. **Soak test.** Leave `random` mode running for 30+ minutes. Verify clip fires keep landing on bar boundaries (no timing drift), audio stays clean, and no Python tracebacks appear. The Stage 1 success criterion in the PRD is a 30-minute session without crashing or drift.

> **Note on K-Board.** Step 2 confirms the K-Board enumerates and emits MIDI to the Mac, but Stage 1 `orchestrator.py` does not yet *read* K-Board input — listening modes (performance / listening / conductor) are an open question (see PRD). Once K-Board input is wired into the orchestrator, add a step here that plays a chord on the K-Board and verifies the orchestrator's session-state log captures it.

### Why this is the right starting stage

You can validate the entire AI architecture — MIDI I/O, Ableton Link timing, Claude tool-use, CV control of analog synthesis — with three pieces of gear and zero mixer routing. Everything you build here scales to the full rig.

---

## Stage 2 — Multi-source studio

**Adds:** MPC Live 2, Pro 2, Prophet-6, Mackie Onyx 12, multi-port MIDI interface (mioXM).
**Goal:** Multiple voices the AI can compose between. Mackie introduces real audio mixing. AI now has melodic mono voices (Pro 3, Pro 2), polyphonic voice (Prophet-6), and a second pattern source (MPC).

### Wiring additions

```
USB hub ──> MPC Live 2 USB-B
USB hub ──> mioXM (multi-port MIDI interface)

mioXM DIN Out 1 ──> Pro 3 MIDI In       (when not driven by CV)
mioXM DIN Out 2 ──> Pro 2 MIDI In
mioXM DIN Out 3 ──> Prophet-6 MIDI In

Ableton Link network (second Gigabit switch):
  ├── Mac Mini (second Ethernet, or USB-Ethernet adapter)
  ├── Force LINK port
  └── MPC Live 2 LINK port

Audio into Mackie Onyx 12:
  Force Master 1/2     ── 1/4" TRS ──> Mackie Stereo Ch 1
  MPC Live 2 Out 1/2   ── 1/4" TRS ──> Mackie Stereo Ch 2
  Prophet-6 L/R        ── 1/4" TRS ──> Mackie Stereo Ch 3
  Pro 3 L/R            ── 1/4" TRS ──> Mackie Mono Ch 1+2 (panned hard L/R)
  Pro 2 L/R            ── 1/4" TRS ──> Mackie Mono Ch 3+4

Mackie Main Out ──> Studio monitors  (DJM-A9 not yet in chain)
Mackie USB-C    ──> Mac (multi-track recording / playback)
```

### Setup steps

1. **mioXM** appears as 4 separate DIN MIDI ports to the Mac. Each Sequential synth gets its own port — no MIDI channel sharing, much cleaner than DIN-thru chains.
2. **Pro 2 setup**: similar to Pro 3 but no CV calibration if driving over MIDI. Set MIDI receive channel to match what mioXM Out 2 sends.
3. **Prophet-6**: poly mode, receive channel match.
4. **Ableton Link**: Force Settings → Sync → Ableton Link On. MPC Menu → Sync → Ableton Link On. The Mac runs `aalink` in the orchestrator. All three should agree on tempo within milliseconds.
5. **MPC MIDI map for clip/sequence launching**: same pattern as Force. Pick a control channel, map notes to sequences/scenes.
6. **Mackie channel labels**: write on tape under each strip — future-you will thank you.

### What this configuration adds

The AI can now orchestrate multiple voices: "Force handles arrangement, Pro 3 plays the bassline, Prophet-6 holds the chord pad, MPC drops the breakbeat at bar 17." Full electronic music palette before you even touch the DJ side.

### Validation test

TBD — added when this stage's hardware comes online.

---

## Stage 3 — Texture palette (Volca rack)

**Adds:** 9 Volcas in 3 Volca Mix sub-mixers, plus a small dedicated Volca sub-mixer (Mackie 402VLZ4 or similar), Korg SQ-1.
**Goal:** Give the AI a library of small, characterful sound gestures — acid bass stabs from Volca Bass, FM bells from Volca FM, analog kick punches from Volca Kick. The AI's *seasoning*, not the main course.

### Volca audio routing

```
9 Volcas ──> 3× Volca Mix (3 inputs each, 1 stereo out each)
              ├── Volca Mix 1: Bass + Drum + Modular            ──┐
              ├── Volca Mix 2: Sample + NuBass + FM             ──┤
              └── Volca Mix 3: Beats + Kick + Keys              ──┤
                                                                  │
                                                                  ▼
                                          Sub-mixer (Mackie 402VLZ4)
                                          Stereo Out ──> Mackie Onyx 12 Stereo Ch 4
```

### Volca sync (analog clock pulse)

Volcas use 3.5mm Sync In/Out for tempo. Chain them so one is master:

```
Mac MIDI clock (mioXM Out 5) ──> Korg SQ-1 (MIDI In) 
SQ-1 Sync Out ──> Volca Beats Sync In
Volca Beats Sync Out ──> Volca Bass Sync In ──> ... chain through all 9
```

The SQ-1 (~$120) converts MIDI clock from your Mac into the analog sync pulse the Volcas understand. Tempo handled, MIDI is freed for note triggering.

### Volca MIDI

Each Volca has a MIDI In jack (3.5mm TRS, requires the adapter). Each gets its own MIDI channel. Two routing options:

```
Option A — Star (best, requires more mioXM ports):
  mioXM Out 6 ──> Volca Bass    (Ch 1)
  mioXM Out 7 ──> Volca Drum    (Ch 2)
  mioXM Out 8 ──> Volca FM      (Ch 3)
  ... and so on (one DIN port per Volca)

Option B — Daisy chain (cheaper, latency on later devices):
  mioXM Out 6 ──> Volca Bass MIDI In   (Ch 1)
                 Volca Bass MIDI Thru ──> Volca Drum (Ch 2)
                                       ──> Thru ──> Volca Modular (Ch 3)
                                                   ... up to 5 deep
```

Pick A if your mioXM has the ports (mio10 has 10 outs, plenty); B if you're short. Don't chain more than 5 deep — timing degrades noticeably.

### Setup steps

1. **Volca Mix sync passthrough**: ensure each Volca Mix is set to *pass* sync between its 3 input channels.
2. **MIDI channel assignments**: write down which Volca is on which MIDI channel. Stick the list on the rack.
3. **Test the sync chain end-to-end**: SQ-1 generates clock from Mac → first Volca pulses → confirm last Volca in chain stays locked.
4. **Volca-specific quirks worth knowing**: Volca Sample doesn't respond to MIDI velocity for some parameters. Volca Beats expects MIDI notes 36–47 for individual drums. Volca FM listens to NRPN for parameter automation. Document these in the orchestrator's tool descriptions.

### Validation test

TBD — added when this stage's hardware comes online.

---

## Stage 4 — Sequencer extension (Toraiz Squid)

**Adds:** Pioneer Toraiz Squid.
**Goal:** Delegate note-level sequencing. AI writes patterns *to* the Squid; Squid plays them. Frees the Mac from the timing-critical path for individual notes. Also a Pro DJ Link bridge — Squid joins the Pioneer network natively.

### Wiring additions

```
USB hub ──> Squid USB-B    (for SysEx pattern writes from Mac)

Squid MIDI Out ──> mioXM DIN In   (Squid drives synths via MIDI through the interface)

Squid CV/Gate Out 1 ──> Pro 2 CV In 1    (alternative path: Squid sequences Pro 2)
Squid CV/Gate Out 2 ──> Pro 2 CV In 2

Squid Ethernet (LINK) ──> reserved for Stage 5's Pro DJ Link switch
```

### Setup steps

1. **USB MIDI**: Squid shows up as a USB MIDI device on the Mac. Bidirectional — Mac sends pattern data via SysEx, Squid sends MIDI clock/notes back.
2. **Squid as sequencer for Volcas**: optional but powerful. Squid can dedicate a track per Volca, you write 16-step patterns on the Squid's hardware grid, AI mutes/unmutes tracks via MIDI CC. A great fallback for low-AI-load situations.
3. **AI writes to Squid via SysEx**: high-leverage move. The orchestrator generates a 16-step pattern (using Claude or a small note-generation model), serializes to Squid SysEx format, dumps it into a track slot. Squid plays it. Refer to Squid's MIDI implementation chart for the SysEx format.

### Why Squid earns its keep

Without Squid, the Mac has to be on the critical path for every MIDI note → audible jitter risk if anything else slows down Python (GC, Claude API latency spike, etc.). With Squid, the Mac writes patterns at *its* leisure (every 4–8 bars) and Squid plays them with hardware-tight timing. Single most important reliability improvement to the whole system.

### Validation test

TBD — added when this stage's hardware comes online.

---

## Stage 5 — DJ performance rig

**Adds:** 2× CDJ-3000X, DJM-A9, DJS-1000, Pro DJ Link Gigabit switch.
**Goal:** Live performance system. AI now has access to the DJ side and can orchestrate everything from autonomous sets to live co-piloting.

### Wiring additions

```
Pro DJ Link Gigabit switch (5-port 1000BASE-TX):
  ├── CDJ-3000X (A) LINK port
  ├── CDJ-3000X (B) LINK port
  ├── DJM-A9 LAN port
  ├── DJS-1000 LINK port
  ├── Squid LINK port (joins existing network)
  └── Mac Mini Ethernet  (running python-prodj-link)

Audio into DJM-A9:
  CDJ-3000X (A) Digital Out ── coax RCA  ──> DJM Ch 1 (Digital In)
  CDJ-3000X (B) Digital Out ── coax RCA  ──> DJM Ch 2 (Digital In)
  DJS-1000 Out L/R          ── 1/4" TRS  ──> DJM Ch 3 (Line In)
  Mackie Main Out L/R       ── 1/4" TRS  ──> DJM Ch 4 (Line In)

  DJM Master Out (XLR) ──> Studio monitors
  DJM USB-B            ──> USB hub  (audio interface to Mac)
```

### Setup steps

1. **Pro DJ Link first**: plug all six Ethernet cables into the Gigabit switch. Power: DJM first, then both CDJs, then DJS-1000, then Squid, Mac last. On each Pioneer device, Utility/Settings → confirm each shows a unique Player number.
2. **Mac on the Pro DJ Link network**: System Settings → Network → that Ethernet interface → Configure IPv4: "Using DHCP with link-local fallback" or static in 169.254.x.x. Pioneer gear uses link-local addressing.
3. **Verify with `python-prodj-link`**: run their `monitor.py` example. You should see both CDJs broadcasting BPM, beat position, loaded track names. This is the moment the orchestrator gets ears for the DJ side.
4. **DJM-A9 channel input sources**: Ch 1, 2 → Digital. Ch 3, 4 → Line.
5. **DJS-1000 sync**: Menu → Sync → Source: Pro DJ Link.
6. **DJM USB**: appears as a multichannel USB audio interface to the Mac. Useful for AI listening (FFT, key detection) without an extra interface.
7. **Test end-to-end sync**: load a track on CDJ A, hit play. DJS-1000 BPM should match. Squid should follow via Pro DJ Link. The orchestrator should print all of these BPMs in agreement.

### Final channel allocation

| Mixer | Channel | Source |
|---|---|---|
| DJM-A9 | Ch 1 | CDJ-3000X (A), digital |
| DJM-A9 | Ch 2 | CDJ-3000X (B), digital |
| DJM-A9 | Ch 3 | DJS-1000, line |
| DJM-A9 | Ch 4 | Mackie main (whole studio side), line |
| Mackie | Mono 1+2 | Pro 3 (L/R) |
| Mackie | Mono 3+4 | Pro 2 (L/R) |
| Mackie | Stereo Ch 1 | Force |
| Mackie | Stereo Ch 2 | MPC Live 2 |
| Mackie | Stereo Ch 3 | Prophet-6 |
| Mackie | Stereo Ch 4 | Volca submix (3× Volca Mix → 402VLZ4 → here) |

### Validation test

TBD — added when this stage's hardware comes online.

---

## Three things to verify before calling it done

1. **Tempo coherence.** All three networks (Pro DJ Link, Ableton Link, analog Volca sync) report the same BPM within ±0.1. Use the orchestrator's debug print to compare every 4 bars.
2. **Latency budget.** Mac → mioXM → Pro 3 round-trip under 5ms; Mac → Force → CV → Pro 3 under 10ms; AI decision cycle (Claude API call) under 800ms so it always fits within an 8-bar window at typical tempos.
3. **Audio levels.** Mackie main runs around -3dB. DJM Ch 4 trim around 0dB. DJM master around -6dB to leave headroom for AI filter sweeps and FX throws.

---

## K-Board Pro 4 — three modes the orchestrator supports

USB directly to the Mac. Not in the audio chain. The orchestrator routes it three ways depending on mode:

- **Performance mode**: K-Board MIDI passes through to whichever synth the AI has selected (typically Prophet-6 for chord work, Pro 3 for lead). You play, you hear that synth.
- **Listening mode**: orchestrator captures K-Board input as data ("user just played a Cm9 chord with sustained pressure") and feeds it into the next AI decision. AI responds in kind on other voices.
- **Conductor mode**: K-Board key zones map to AI gestures. Bottom octave = "build energy", middle = "harmonize", top = "drop". Each played note fires an AI tool call.
