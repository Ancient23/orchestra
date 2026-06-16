"""Structured wiring model for the studio rig — the data behind ``/wiring``.

This is the SINGLE source of truth for the rack-reference page (the "Reason rack
flipped around to see the cabling" view). It is extracted verbatim from
``wiring-and-setup-guide.md``: every device in the rig, and every cable run
across the five build stages.

PURE PYTHON — no ``fastapi`` and no ``mido`` at module load (mirrors
``web_skins`` and the optional ``web`` extra). ``web.py`` imports ``DEVICES`` /
``CONNECTIONS`` here and serves them; the ONE optional dependency,
``mido``, is imported LAZILY + GUARDED inside ``detect_connected()`` so the
dependency-free demo (and the test env, where mido may be absent) never trips on
it — a missing ``mido`` simply yields "nothing live-detected", never an error.

The model has two layers:

  * ``DEVICES`` — every box in the rig, keyed by a stable id, carrying a label, a
    role (from the guide's device-roles table), and the ``stage`` it first
    appears (1-5), so the page can dim gear that isn't wired yet.
  * ``CONNECTIONS`` — every cable from the guide, each with a stable id, a
    ``from``/``to`` endpoint (device key + optional jack), a ``signal`` type
    (colour-coded on the patchbay), the ``stage`` it belongs to, and ``auto``
    (true only for the USB/DIN MIDI links the software can actually DETECT via a
    device's MIDI port — those carry the config ``port_hint`` that detects them).

``detect_connected()`` is the live bridge: it lists the host's MIDI ports and
returns the set of ``auto`` connection ids whose device port-hint matches a
present port. Everything else (audio, CV/gate, ethernet, analog sync, digital
coax, and any undetected MIDI) is hybrid: the page lets the artist tick those
off by hand as they physically wire the studio.
"""

from .config import (
    DJM_PORT_HINT,
    DJS_PORT_HINT,
    FORCE_PORT_HINT,
    KBOARD_PORT_HINT,
    MPC_PORT_HINT,
    PRO2_PORT_HINT,
    PRO3_PORT_HINT,
    PROPHET6_PORT_HINT,
    SQUID_PORT_HINT,
    VOLCA_PORT_HINT,
)

# --- Signal types -----------------------------------------------------------
# The eight cable/signal families on the patchbay; each gets a legend colour in
# the page theme tokens. Kept as a tuple so tests can assert every connection's
# `signal` is one of these (and the page can build the legend from it).
SIGNAL_TYPES = (
    "usb_midi",  # USB-B MIDI (device <-> Mac via the powered hub)
    "din_midi",  # 5-pin / 3.5mm DIN MIDI (via the mioXM interface)
    "cv_gate",  # 3.5mm CV / Gate (Force/MPC/Squid -> Pro 3 / Pro 2)
    "audio",  # 1/4" TRS / XLR analog audio
    "ethernet_prodjlink",  # Pioneer Pro DJ Link gigabit network
    "ethernet_link",  # Ableton Link gigabit network
    "analog_sync",  # 3.5mm analog clock pulse (SQ-1 -> Volca sync chain)
    "digital_coax",  # coaxial digital RCA (CDJ digital out -> DJM)
)


# --- Devices ----------------------------------------------------------------
# Every box in the rig. `role` is condensed from the guide's "Hardware roles"
# table; `stage` is the stage at which the device FIRST appears in the wiring.
# `group` clusters devices into rack sections for the FRONT (faceplate) view.
def _dev(key: str, label: str, role: str, stage: int, group: str) -> dict:
    return {"key": key, "label": label, "role": role, "stage": stage, "group": group}


DEVICES: list[dict] = [
    # --- Core / host (Stage 1) ---
    _dev("mac", "Mac Mini", "Orchestrator — runs the Python agent", 1, "host"),
    _dev("usb_hub", "Powered USB Hub", "10-port Mac USB expansion", 1, "host"),
    # --- Stage 1 voices / surfaces ---
    _dev("force", "Akai Force", "Live-arrangement matrix (Session View)", 1, "studio"),
    _dev("pro3", "Sequential Pro 3", "Mono lead/bass — CV destination", 1, "studio"),
    _dev("kboard", "K-Board Pro 4", "Human MPE input surface", 1, "studio"),
    _dev("monitors", "Studio Monitors", "Final stereo output", 1, "out"),
    # --- Stage 2 additions ---
    _dev(
        "mpc",
        "MPC Live 2",
        "Beat/finished-material playback, 2nd pattern source",
        2,
        "studio",
    ),
    _dev("pro2", "Sequential Pro 2", "Second mono/paraphonic voice", 2, "studio"),
    _dev(
        "prophet6",
        "Sequential Prophet-6",
        "Polyphonic chord/pad voice (only true poly)",
        2,
        "studio",
    ),
    _dev("mioxm", "iConnectivity mioXM", "Multi-port DIN MIDI interface", 2, "host"),
    _dev(
        "mackie",
        "Mackie Onyx 12",
        "Studio sub-mix, multi-track USB recording",
        2,
        "mix",
    ),
    # --- Stage 3 additions (the 9 Volcas + sync + sub-mixers) ---
    _dev("volca_bass", "Volca Bass", "Texture — acid bass stabs", 3, "volca"),
    _dev("volca_drum", "Volca Drum", "Texture — drum synthesis", 3, "volca"),
    _dev("volca_modular", "Volca Modular", "Texture — west-coast modular", 3, "volca"),
    _dev("volca_sample", "Volca Sample", "Texture — sample chops", 3, "volca"),
    _dev("volca_nubass", "Volca NuBass", "Texture — vacuum-tube bass", 3, "volca"),
    _dev("volca_fm", "Volca FM", "Texture — FM bells (NRPN)", 3, "volca"),
    _dev(
        "volca_beats", "Volca Beats", "Texture — analog drums (notes 36-47)", 3, "volca"
    ),
    _dev("volca_kick", "Volca Kick", "Texture — analog kick punches", 3, "volca"),
    _dev("volca_keys", "Volca Keys", "Texture — analog poly keys", 3, "volca"),
    _dev("sq1", "Korg SQ-1", "MIDI-clock -> analog-sync converter", 3, "volca"),
    _dev("volca_mix1", "Volca Mix 1", "Sub-mix: Bass + Drum + Modular", 3, "mix"),
    _dev("volca_mix2", "Volca Mix 2", "Sub-mix: Sample + NuBass + FM", 3, "mix"),
    _dev("volca_mix3", "Volca Mix 3", "Sub-mix: Beats + Kick + Keys", 3, "mix"),
    _dev(
        "submixer", "Mackie 402VLZ4", "Sums 3x Volca Mix -> Mackie stereo ch", 3, "mix"
    ),
    # --- Stage 4 addition ---
    _dev(
        "squid",
        "Toraiz Squid",
        "Delegated sequencer (transport + arrange)",
        4,
        "studio",
    ),
    # --- Stage 5 additions (DJ rig + Pro DJ Link) ---
    _dev("cdj_a", "CDJ-3000X (A)", "Track playback — deck A", 5, "dj"),
    _dev("cdj_b", "CDJ-3000X (B)", "Track playback — deck B", 5, "dj"),
    _dev("djm", "DJM-A9", "Live mix master, FX, filter performance", 5, "dj"),
    _dev("djs", "DJS-1000", "Performance samples (stabs, drops, hits)", 5, "dj"),
    # --- Networking infrastructure ---
    _dev("link_switch", "Gigabit Switch — Link", "Ableton Link network hub", 2, "net"),
    _dev(
        "prodj_switch",
        "Gigabit Switch — Pro DJ Link",
        "Pro DJ Link network hub",
        5,
        "net",
    ),
]

# Fast lookup + the canonical set of valid device keys (tests assert every
# endpoint references one of these).
_DEVICE_KEYS = frozenset(d["key"] for d in DEVICES)


# --- Connections ------------------------------------------------------------
# Every cable in the guide. `auto` is True ONLY for USB/DIN MIDI links whose
# presence the software can detect via a device's MIDI port — those carry the
# `port_hint` (a config substring) that detects them. Audio / CV / ethernet /
# analog-sync / digital-coax are physical-only: not detectable, so the page lets
# the artist tick them by hand.
def _conn(
    cid: str,
    src: str,
    dst: str,
    signal: str,
    stage: int,
    *,
    from_jack: str | None = None,
    to_jack: str | None = None,
    auto: bool = False,
    port_hint: str | None = None,
    note: str = "",
) -> dict:
    return {
        "id": cid,
        "from": {"device": src, "jack": from_jack},
        "to": {"device": dst, "jack": to_jack},
        "signal": signal,
        "stage": stage,
        "auto": auto,
        "port_hint": port_hint,
        "note": note,
    }


CONNECTIONS: list[dict] = [
    # ================= STAGE 1 — first closed loop =================
    _conn(
        "s1-mac-hub",
        "mac",
        "usb_hub",
        "usb_midi",
        1,
        from_jack="USB-A",
        to_jack="upstream",
        note="Mac is the USB-MIDI star hub",
    ),
    _conn(
        "s1-hub-force",
        "usb_hub",
        "force",
        "usb_midi",
        1,
        to_jack="USB-B",
        auto=True,
        port_hint=FORCE_PORT_HINT,
        note="Force clip launching / scenes",
    ),
    _conn(
        "s1-hub-pro3",
        "usb_hub",
        "pro3",
        "usb_midi",
        1,
        to_jack="USB-B",
        auto=True,
        port_hint=PRO3_PORT_HINT,
        note="Pro 3 parameter changes via MIDI CC",
    ),
    _conn(
        "s1-hub-kboard",
        "usb_hub",
        "kboard",
        "usb_midi",
        1,
        to_jack="USB",
        auto=True,
        port_hint=KBOARD_PORT_HINT,
        note="K-Board MPE input from human",
    ),
    _conn(
        "s1-force-pro3-cv1",
        "force",
        "pro3",
        "cv_gate",
        1,
        from_jack="CV/Gate Out 1",
        to_jack="CV In 1",
        note="note pitch, scaled",
    ),
    _conn(
        "s1-force-pro3-cv2",
        "force",
        "pro3",
        "cv_gate",
        1,
        from_jack="CV/Gate Out 2",
        to_jack="CV In 2",
        note="gate",
    ),
    _conn(
        "s1-force-pro3-cv3",
        "force",
        "pro3",
        "cv_gate",
        1,
        from_jack="CV/Gate Out 3",
        to_jack="CV In 3",
        note="filter cutoff modulation",
    ),
    _conn(
        "s1-force-pro3-cv4",
        "force",
        "pro3",
        "cv_gate",
        1,
        from_jack="CV/Gate Out 4",
        to_jack="CV In 4",
        note="free — mod matrix",
    ),
    _conn(
        "s1-pro3-force-audio",
        "pro3",
        "force",
        "audio",
        1,
        from_jack="Audio L/R",
        to_jack="Inputs 1/2",
        note="sample Pro 3 into Force",
    ),
    _conn(
        "s1-force-monitors",
        "force",
        "monitors",
        "audio",
        1,
        from_jack="Master Out",
        to_jack="In",
        note="Stage 1 direct monitor feed",
    ),
    # ================= STAGE 2 — multi-source studio =================
    _conn(
        "s2-hub-mpc",
        "usb_hub",
        "mpc",
        "usb_midi",
        2,
        to_jack="USB-B",
        auto=True,
        port_hint=MPC_PORT_HINT,
        note="MPC sequence/clip launches",
    ),
    _conn(
        "s2-hub-mioxm",
        "usb_hub",
        "mioxm",
        "usb_midi",
        2,
        to_jack="USB-B",
        note="mioXM appears as 4+ DIN MIDI ports to the Mac",
    ),
    _conn(
        "s2-mioxm-pro3",
        "mioxm",
        "pro3",
        "din_midi",
        2,
        from_jack="DIN Out 1",
        to_jack="MIDI In",
        auto=True,
        port_hint=PRO3_PORT_HINT,
        note="Pro 3 over MIDI (when not on CV)",
    ),
    _conn(
        "s2-mioxm-pro2",
        "mioxm",
        "pro2",
        "din_midi",
        2,
        from_jack="DIN Out 2",
        to_jack="MIDI In",
        auto=True,
        port_hint=PRO2_PORT_HINT,
        note="Pro 2 driven over MIDI",
    ),
    _conn(
        "s2-mioxm-prophet6",
        "mioxm",
        "prophet6",
        "din_midi",
        2,
        from_jack="DIN Out 3",
        to_jack="MIDI In",
        auto=True,
        port_hint=PROPHET6_PORT_HINT,
        note="Prophet-6 poly over MIDI",
    ),
    _conn(
        "s2-link-mac",
        "mac",
        "link_switch",
        "ethernet_link",
        2,
        from_jack="Ethernet 2",
        to_jack="port",
        note="Ableton Link (2nd Ethernet)",
    ),
    _conn(
        "s2-link-force",
        "force",
        "link_switch",
        "ethernet_link",
        2,
        from_jack="LINK",
        to_jack="port",
        note="Force Ableton Link",
    ),
    _conn(
        "s2-link-mpc",
        "mpc",
        "link_switch",
        "ethernet_link",
        2,
        from_jack="LINK",
        to_jack="port",
        note="MPC Ableton Link",
    ),
    _conn(
        "s2-force-mackie",
        "force",
        "mackie",
        "audio",
        2,
        from_jack="Master 1/2",
        to_jack="Stereo Ch 1",
    ),
    _conn(
        "s2-mpc-mackie",
        "mpc",
        "mackie",
        "audio",
        2,
        from_jack="Out 1/2",
        to_jack="Stereo Ch 2",
    ),
    _conn(
        "s2-prophet6-mackie",
        "prophet6",
        "mackie",
        "audio",
        2,
        from_jack="L/R",
        to_jack="Stereo Ch 3",
    ),
    _conn(
        "s2-pro3-mackie",
        "pro3",
        "mackie",
        "audio",
        2,
        from_jack="L/R",
        to_jack="Mono Ch 1+2",
    ),
    _conn(
        "s2-pro2-mackie",
        "pro2",
        "mackie",
        "audio",
        2,
        from_jack="L/R",
        to_jack="Mono Ch 3+4",
    ),
    _conn(
        "s2-mackie-monitors",
        "mackie",
        "monitors",
        "audio",
        2,
        from_jack="Main Out",
        to_jack="In",
        note="Stage 2 monitor feed (DJM not yet in chain)",
    ),
    _conn(
        "s2-mackie-mac",
        "mackie",
        "usb_hub",
        "usb_midi",
        2,
        from_jack="USB-C",
        to_jack="USB",
        note="multi-track recording / playback",
    ),
    # ================= STAGE 3 — Volca texture palette =================
    # Volca audio -> 3 Volca Mix sub-mixers
    _conn("s3-vbass-mix1", "volca_bass", "volca_mix1", "audio", 3, to_jack="In"),
    _conn("s3-vdrum-mix1", "volca_drum", "volca_mix1", "audio", 3, to_jack="In"),
    _conn("s3-vmodular-mix1", "volca_modular", "volca_mix1", "audio", 3, to_jack="In"),
    _conn("s3-vsample-mix2", "volca_sample", "volca_mix2", "audio", 3, to_jack="In"),
    _conn("s3-vnubass-mix2", "volca_nubass", "volca_mix2", "audio", 3, to_jack="In"),
    _conn("s3-vfm-mix2", "volca_fm", "volca_mix2", "audio", 3, to_jack="In"),
    _conn("s3-vbeats-mix3", "volca_beats", "volca_mix3", "audio", 3, to_jack="In"),
    _conn("s3-vkick-mix3", "volca_kick", "volca_mix3", "audio", 3, to_jack="In"),
    _conn("s3-vkeys-mix3", "volca_keys", "volca_mix3", "audio", 3, to_jack="In"),
    # Volca Mix -> 402VLZ4 sub-mixer -> Mackie stereo ch 4
    _conn(
        "s3-mix1-submixer", "volca_mix1", "submixer", "audio", 3, from_jack="Stereo Out"
    ),
    _conn(
        "s3-mix2-submixer", "volca_mix2", "submixer", "audio", 3, from_jack="Stereo Out"
    ),
    _conn(
        "s3-mix3-submixer", "volca_mix3", "submixer", "audio", 3, from_jack="Stereo Out"
    ),
    _conn(
        "s3-submixer-mackie",
        "submixer",
        "mackie",
        "audio",
        3,
        from_jack="Stereo Out",
        to_jack="Stereo Ch 4",
    ),
    # Volca sync chain (analog clock pulse): mioXM clock -> SQ-1 -> Beats -> ...
    _conn(
        "s3-mioxm-sq1",
        "mioxm",
        "sq1",
        "din_midi",
        3,
        from_jack="DIN Out 5",
        to_jack="MIDI In",
        note="Mac MIDI clock -> SQ-1",
    ),
    _conn(
        "s3-sq1-vbeats",
        "sq1",
        "volca_beats",
        "analog_sync",
        3,
        from_jack="Sync Out",
        to_jack="Sync In",
    ),
    _conn(
        "s3-vbeats-vbass",
        "volca_beats",
        "volca_bass",
        "analog_sync",
        3,
        from_jack="Sync Out",
        to_jack="Sync In",
    ),
    _conn(
        "s3-vbass-vdrum",
        "volca_bass",
        "volca_drum",
        "analog_sync",
        3,
        from_jack="Sync Out",
        to_jack="Sync In",
    ),
    _conn(
        "s3-vdrum-vmodular",
        "volca_drum",
        "volca_modular",
        "analog_sync",
        3,
        from_jack="Sync Out",
        to_jack="Sync In",
    ),
    _conn(
        "s3-vmodular-vsample",
        "volca_modular",
        "volca_sample",
        "analog_sync",
        3,
        from_jack="Sync Out",
        to_jack="Sync In",
    ),
    _conn(
        "s3-vsample-vnubass",
        "volca_sample",
        "volca_nubass",
        "analog_sync",
        3,
        from_jack="Sync Out",
        to_jack="Sync In",
    ),
    _conn(
        "s3-vnubass-vfm",
        "volca_nubass",
        "volca_fm",
        "analog_sync",
        3,
        from_jack="Sync Out",
        to_jack="Sync In",
    ),
    _conn(
        "s3-vfm-vkick",
        "volca_fm",
        "volca_kick",
        "analog_sync",
        3,
        from_jack="Sync Out",
        to_jack="Sync In",
    ),
    _conn(
        "s3-vkick-vkeys",
        "volca_kick",
        "volca_keys",
        "analog_sync",
        3,
        from_jack="Sync Out",
        to_jack="Sync In",
    ),
    # Volca MIDI (Option A star): mioXM DIN Out -> each Volca MIDI In (3.5mm).
    # Detected as a group via the shared Volca port-hint over the mioXM.
    _conn(
        "s3-mioxm-vbass",
        "mioxm",
        "volca_bass",
        "din_midi",
        3,
        from_jack="DIN Out 6",
        to_jack="MIDI In",
        auto=True,
        port_hint=VOLCA_PORT_HINT,
        note="Volca Bass — Ch 1",
    ),
    _conn(
        "s3-mioxm-vdrum",
        "mioxm",
        "volca_drum",
        "din_midi",
        3,
        from_jack="DIN Out 7",
        to_jack="MIDI In",
        auto=True,
        port_hint=VOLCA_PORT_HINT,
        note="Volca Drum — Ch 2",
    ),
    _conn(
        "s3-mioxm-vfm",
        "mioxm",
        "volca_fm",
        "din_midi",
        3,
        from_jack="DIN Out 8",
        to_jack="MIDI In",
        auto=True,
        port_hint=VOLCA_PORT_HINT,
        note="Volca FM — Ch 3",
    ),
    _conn(
        "s3-mioxm-vmodular",
        "mioxm",
        "volca_modular",
        "din_midi",
        3,
        from_jack="DIN Out 9",
        to_jack="MIDI In",
        auto=True,
        port_hint=VOLCA_PORT_HINT,
        note="Volca Modular",
    ),
    _conn(
        "s3-mioxm-vsample",
        "mioxm",
        "volca_sample",
        "din_midi",
        3,
        from_jack="DIN Out 10",
        to_jack="MIDI In",
        auto=True,
        port_hint=VOLCA_PORT_HINT,
        note="Volca Sample",
    ),
    _conn(
        "s3-mioxm-vnubass",
        "mioxm",
        "volca_nubass",
        "din_midi",
        3,
        from_jack="DIN Out 11",
        to_jack="MIDI In",
        auto=True,
        port_hint=VOLCA_PORT_HINT,
        note="Volca NuBass",
    ),
    _conn(
        "s3-mioxm-vbeats",
        "mioxm",
        "volca_beats",
        "din_midi",
        3,
        from_jack="DIN Out 12",
        to_jack="MIDI In",
        auto=True,
        port_hint=VOLCA_PORT_HINT,
        note="Volca Beats",
    ),
    _conn(
        "s3-mioxm-vkick",
        "mioxm",
        "volca_kick",
        "din_midi",
        3,
        from_jack="DIN Out 13",
        to_jack="MIDI In",
        auto=True,
        port_hint=VOLCA_PORT_HINT,
        note="Volca Kick",
    ),
    _conn(
        "s3-mioxm-vkeys",
        "mioxm",
        "volca_keys",
        "din_midi",
        3,
        from_jack="DIN Out 14",
        to_jack="MIDI In",
        auto=True,
        port_hint=VOLCA_PORT_HINT,
        note="Volca Keys",
    ),
    # ================= STAGE 4 — Toraiz Squid =================
    _conn(
        "s4-hub-squid",
        "usb_hub",
        "squid",
        "usb_midi",
        4,
        to_jack="USB-B",
        auto=True,
        port_hint=SQUID_PORT_HINT,
        note="transport/clock + mute/pattern-select",
    ),
    _conn(
        "s4-squid-mioxm",
        "squid",
        "mioxm",
        "din_midi",
        4,
        from_jack="MIDI Out",
        to_jack="DIN In",
        note="Squid drives synths via the interface",
    ),
    _conn(
        "s4-squid-pro2-cv1",
        "squid",
        "pro2",
        "cv_gate",
        4,
        from_jack="CV/Gate Out 1",
        to_jack="CV In 1",
        note="Squid sequences Pro 2",
    ),
    _conn(
        "s4-squid-pro2-cv2",
        "squid",
        "pro2",
        "cv_gate",
        4,
        from_jack="CV/Gate Out 2",
        to_jack="CV In 2",
    ),
    # ================= STAGE 5 — DJ performance rig =================
    # Pro DJ Link gigabit network
    _conn(
        "s5-cdja-prodj",
        "cdj_a",
        "prodj_switch",
        "ethernet_prodjlink",
        5,
        from_jack="LINK",
        to_jack="port",
    ),
    _conn(
        "s5-cdjb-prodj",
        "cdj_b",
        "prodj_switch",
        "ethernet_prodjlink",
        5,
        from_jack="LINK",
        to_jack="port",
    ),
    _conn(
        "s5-djm-prodj",
        "djm",
        "prodj_switch",
        "ethernet_prodjlink",
        5,
        from_jack="LAN",
        to_jack="port",
    ),
    _conn(
        "s5-djs-prodj",
        "djs",
        "prodj_switch",
        "ethernet_prodjlink",
        5,
        from_jack="LINK",
        to_jack="port",
    ),
    _conn(
        "s5-squid-prodj",
        "squid",
        "prodj_switch",
        "ethernet_prodjlink",
        5,
        from_jack="LINK",
        to_jack="port",
        note="Squid joins the Pioneer network",
    ),
    _conn(
        "s5-mac-prodj",
        "mac",
        "prodj_switch",
        "ethernet_prodjlink",
        5,
        from_jack="Ethernet",
        to_jack="port",
        note="Mac runs python-prodj-link",
    ),
    # Audio into the DJM-A9
    _conn(
        "s5-cdja-djm",
        "cdj_a",
        "djm",
        "digital_coax",
        5,
        from_jack="Digital Out",
        to_jack="Ch 1 Digital In",
    ),
    _conn(
        "s5-cdjb-djm",
        "cdj_b",
        "djm",
        "digital_coax",
        5,
        from_jack="Digital Out",
        to_jack="Ch 2 Digital In",
    ),
    _conn(
        "s5-djs-djm",
        "djs",
        "djm",
        "audio",
        5,
        from_jack="Out L/R",
        to_jack="Ch 3 Line In",
    ),
    _conn(
        "s5-mackie-djm",
        "mackie",
        "djm",
        "audio",
        5,
        from_jack="Main Out L/R",
        to_jack="Ch 4 Line In",
        note="whole studio side",
    ),
    _conn(
        "s5-djm-monitors",
        "djm",
        "monitors",
        "audio",
        5,
        from_jack="Master Out (XLR)",
        to_jack="In",
        note="final performance master",
    ),
    _conn(
        "s5-djm-hub",
        "djm",
        "usb_hub",
        "usb_midi",
        5,
        from_jack="USB-B",
        to_jack="USB",
        auto=True,
        port_hint=DJM_PORT_HINT,
        note="DJM as USB audio + MIDI control",
    ),
    # DJS-1000 USB MIDI (sample triggers / scene changes) — joins the USB-MIDI star.
    _conn(
        "s5-hub-djs",
        "usb_hub",
        "djs",
        "usb_midi",
        5,
        to_jack="USB-B",
        auto=True,
        port_hint=DJS_PORT_HINT,
        note="DJS-1000 sample note triggers",
    ),
]


def device_keys() -> frozenset[str]:
    """The set of valid device keys (every connection endpoint references one)."""
    return _DEVICE_KEYS


def detect_connected() -> set[str]:
    """Return the set of ``auto`` connection ids that look LIVE right now.

    Lazily + guardedly imports ``mido``, lists the host's MIDI input/output port
    names, and returns each ``auto`` connection whose ``port_hint`` matches a
    present port name (case-insensitive substring — the same matching the device
    controllers use). If ``mido`` is missing (the dependency-free demo / a test
    env without it) OR listing the ports raises for any reason, return an EMPTY
    set — this is a best-effort live hint, never a hard dependency, so it must
    NEVER raise.
    """
    try:
        import mido  # noqa: PLC0415 - lazy + guarded by design
    except Exception:
        return set()

    try:
        names = list(mido.get_input_names()) + list(mido.get_output_names())
    except Exception:
        # Any backend/listing error (no rtmidi backend, no ports, etc.) is a
        # "nothing detected" answer, not a failure.
        return set()

    present = [n.lower() for n in names]
    found: set[str] = set()
    for conn in CONNECTIONS:
        hint = conn.get("port_hint")
        if not conn.get("auto") or not hint:
            continue
        needle = hint.lower()
        if any(needle in name for name in present):
            found.add(conn["id"])
    return found


__all__ = ["DEVICES", "CONNECTIONS", "SIGNAL_TYPES", "detect_connected", "device_keys"]
