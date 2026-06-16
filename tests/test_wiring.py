"""Tests for the /wiring rack-reference page and its structured model.

Covers the second dashboard page (the "Reason rack flipped around to see the
cabling" patchbay view):

  * ``/wiring`` serves a valid, skin-themed page for ?skin=hud / ?skin=console /
    default — each carrying the legend, the flip control, the back-to-dashboard
    link, and the skin switcher.
  * ``/wiring.json`` returns the model (devices + connections + auto_connected),
    every connection well-formed, every endpoint a real device key, every signal
    from the allowed set, and ``auto_connected`` a list (empty is fine — mido may
    be absent in the test env).
  * ``detect_connected()`` returns a set and NEVER raises when mido is
    unavailable (the import is monkeypatched to fail).

These run alongside the existing B62 web tests; the import-hygiene guarantees
(web.py with no mido/fastapi at module load) are still covered in test_web.py and
must stay green — the wiring model module (``web_wiring``) is likewise pure
Python with no fastapi/mido at import.
"""

import builtins
import importlib

import pytest

from orchestrator.config import SKINS as CONFIG_SKINS
from orchestrator.state import SessionControl, SessionState
from orchestrator.web_wiring import (
    CONNECTIONS,
    DEVICES,
    SIGNAL_TYPES,
    detect_connected,
    device_keys,
)


@pytest.fixture
def control():
    return SessionControl(
        SessionState(
            bpm=124.0, bar=8, bars_since_change=8, section="verse", energy="low"
        )
    )


@pytest.fixture
def client(control):
    from fastapi.testclient import TestClient

    from orchestrator.web import create_app

    return TestClient(create_app(control))


# --- the structured model itself -------------------------------------------


def test_model_has_devices_and_connections():
    """Both layers are non-empty (the rig is fully modeled)."""
    assert len(DEVICES) > 0
    assert len(CONNECTIONS) > 0


def test_device_keys_are_unique_and_well_formed():
    keys = [d["key"] for d in DEVICES]
    assert len(keys) == len(set(keys)), "device keys must be unique"
    for d in DEVICES:
        for field in ("key", "label", "role", "stage", "group"):
            assert field in d, f"device {d.get('key')} missing {field}"
        assert d["stage"] in (1, 2, 3, 4, 5)
    # The headline devices the spec calls out are all present.
    expected = {
        "mac",
        "usb_hub",
        "force",
        "pro3",
        "pro2",
        "prophet6",
        "mpc",
        "squid",
        "sq1",
        "mioxm",
        "kboard",
        "djm",
        "djs",
        "cdj_a",
        "cdj_b",
        "mackie",
        "submixer",
        "monitors",
        "link_switch",
        "prodj_switch",
    }
    assert expected <= set(keys)
    # All nine Volcas are modeled.
    volcas = {
        k for k in keys if k.startswith("volca_") and not k.startswith("volca_mix")
    }
    assert len(volcas) == 9
    # The three Volca Mix submixers are modeled.
    assert {"volca_mix1", "volca_mix2", "volca_mix3"} <= set(keys)


def test_every_connection_is_well_formed():
    """Required fields present, endpoints reference real devices, signals valid."""
    keys = device_keys()
    seen_ids = set()
    for c in CONNECTIONS:
        for field in ("id", "from", "to", "signal", "stage", "auto", "port_hint"):
            assert field in c, f"connection missing {field}: {c}"
        assert c["id"] not in seen_ids, f"duplicate connection id {c['id']}"
        seen_ids.add(c["id"])
        assert c["from"]["device"] in keys, f"{c['id']} bad from {c['from']}"
        assert c["to"]["device"] in keys, f"{c['id']} bad to {c['to']}"
        assert c["signal"] in SIGNAL_TYPES, f"{c['id']} bad signal {c['signal']}"
        assert c["stage"] in (1, 2, 3, 4, 5)
        assert isinstance(c["auto"], bool)


def test_auto_links_carry_a_port_hint():
    """`auto` (software-detectable) links record the config port-hint that detects
    them; non-auto links carry no hint."""
    for c in CONNECTIONS:
        if c["auto"]:
            assert c["port_hint"], f"auto link {c['id']} must record a port_hint"
        # auto links are USB/DIN MIDI only (the only signals a MIDI port reveals).
        if c["auto"]:
            assert c["signal"] in ("usb_midi", "din_midi"), c["id"]


def test_all_five_stages_are_represented():
    stages = {c["stage"] for c in CONNECTIONS}
    assert stages == {1, 2, 3, 4, 5}


def test_signal_types_all_used():
    """Every declared signal type appears on at least one cable (no dead legend)."""
    used = {c["signal"] for c in CONNECTIONS}
    assert used == set(SIGNAL_TYPES)


# --- detect_connected() is robust ------------------------------------------


def test_detect_connected_returns_a_set():
    result = detect_connected()
    assert isinstance(result, set)
    # Whatever is returned, it's a subset of the auto connection ids.
    auto_ids = {c["id"] for c in CONNECTIONS if c["auto"]}
    assert result <= auto_ids


def test_detect_connected_never_raises_without_mido(monkeypatch):
    """If `import mido` fails, detect_connected returns an empty set (never raises)."""
    real_import = builtins.__import__

    def _no_mido(name, *args, **kwargs):
        if name == "mido" or name.startswith("mido."):
            raise ImportError("No module named 'mido'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_mido)
    result = detect_connected()  # must NOT raise
    assert result == set()


def test_detect_connected_survives_backend_listing_error(monkeypatch):
    """Even if mido imports but listing ports raises, we return empty (best-effort)."""
    import sys
    import types

    fake = types.ModuleType("mido")

    def _boom():
        raise OSError("no rtmidi backend")

    fake.get_input_names = _boom
    fake.get_output_names = _boom
    monkeypatch.setitem(sys.modules, "mido", fake)
    assert detect_connected() == set()


def test_detect_connected_matches_present_ports(monkeypatch):
    """A present port whose name contains a port-hint marks that auto link live."""
    import sys
    import types

    fake = types.ModuleType("mido")
    # A port named like the Force shows up -> the Force USB-MIDI link is "live".
    fake.get_input_names = lambda: ["Akai Force Bluetooth", "IAC Driver Bus 1"]
    fake.get_output_names = lambda: ["Akai Force"]
    monkeypatch.setitem(sys.modules, "mido", fake)

    found = detect_connected()
    force_ids = {
        c["id"] for c in CONNECTIONS if c["auto"] and c["port_hint"] == "Force"
    }
    assert force_ids, "expected at least one Force auto link in the model"
    assert force_ids <= found


# --- web_wiring import hygiene (no fastapi / mido at module load) -----------


def test_web_wiring_imports_without_fastapi():
    """`orchestrator.web_wiring` is pure Python — importing it must not pull in
    fastapi/uvicorn (mirrors web_skins; a fresh subprocess verifies). It DOES NOT
    import mido at module load either — the only mido use is lazy inside
    detect_connected() — but importing the submodule runs the package __init__,
    which legitimately uses mido (a core runtime dep), so the mido guarantee is
    asserted at the module-source level below."""
    import subprocess
    import sys as _sys

    code = (
        "import sys; import orchestrator.web_wiring as w; "
        "assert 'fastapi' not in sys.modules, 'web_wiring pulled in fastapi'; "
        "assert 'uvicorn' not in sys.modules, 'web_wiring pulled in uvicorn'; "
        "assert len(w.DEVICES) > 0 and len(w.CONNECTIONS) > 0; "
        "print('OK')"
    )
    result = subprocess.run(
        [_sys.executable, "-c", code], capture_output=True, text=True
    )
    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    assert "OK" in result.stdout


def test_web_wiring_has_no_top_level_mido_import():
    """mido is used ONLY lazily inside detect_connected(). The module source must
    carry no top-level `import mido` — so the dependency-free demo can import the
    model without mido installed (the lazy import is guarded at call time)."""
    import ast
    import inspect

    import orchestrator.web_wiring as ww

    source = inspect.getsource(ww)
    tree = ast.parse(source)
    # Collect imports that are at module top level (not nested in a function).
    top_level_imports = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_level_imports += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            top_level_imports.append(node.module or "")
    assert not any(m == "mido" or m.startswith("mido.") for m in top_level_imports), (
        f"web_wiring must not import mido at module level; found {top_level_imports}"
    )


# --- /wiring.json route -----------------------------------------------------


def test_wiring_json_returns_the_model(client):
    r = client.get("/wiring.json")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"devices", "connections", "auto_connected"}
    assert len(body["devices"]) > 0
    assert len(body["connections"]) > 0

    keys = {d["key"] for d in body["devices"]}
    allowed = set(SIGNAL_TYPES)
    for c in body["connections"]:
        for field in ("id", "from", "to", "signal", "stage"):
            assert field in c
        assert c["from"]["device"] in keys
        assert c["to"]["device"] in keys
        assert c["signal"] in allowed

    # auto_connected is a list (empty is fine — mido may be absent in test env)
    assert isinstance(body["auto_connected"], list)
    conn_ids = {c["id"] for c in body["connections"]}
    assert all(cid in conn_ids for cid in body["auto_connected"])


def test_wiring_json_is_robust_to_detect_failure(control, monkeypatch):
    """If detect_connected blows up, the endpoint still 200s with empty auto list."""
    import orchestrator.web_wiring as ww
    from fastapi.testclient import TestClient

    from orchestrator.web import create_app

    def _boom():
        raise RuntimeError("kaboom")

    monkeypatch.setattr(ww, "detect_connected", _boom)
    c = TestClient(create_app(control))
    r = c.get("/wiring.json")
    assert r.status_code == 200
    assert r.json()["auto_connected"] == []


# --- /wiring page (per skin) -----------------------------------------------

_REQUIRED_WIRING_BITS = (
    'id="legend"',  # the colour/status legend
    'id="flip-btn"',  # the flip control
    'fetch("/wiring.json")',  # the page loads the model
    "rotateY",  # the CSS 3D flip
)


def _assert_valid_wiring_page(html: str, skin: str) -> None:
    assert "<title>ORCHESTRA" in html
    for bit in _REQUIRED_WIRING_BITS:
        assert bit in html, f"wiring page ({skin}) missing {bit!r}"
    # the legend names every signal family
    for label in ("USB MIDI", "DIN MIDI", "CV / Gate", "Audio", "Pro DJ Link"):
        assert label in html
    # back-to-dashboard link + skin switcher pointing at /wiring
    assert 'class="skin-link nav-dash"' in html
    assert 'href="/?skin=' in html  # DASH link back to the dashboard
    assert 'href="/wiring?skin=hud"' in html and 'href="/wiring?skin=console"' in html
    assert 'class="skin-switch"' in html
    # the page declares its skin (for theming) and tags it
    assert f'data-skin="{skin}"' in html


@pytest.mark.parametrize("skin", ["hud", "console"])
def test_wiring_serves_valid_page_per_skin(client, skin):
    r = client.get(f"/wiring?skin={skin}")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    _assert_valid_wiring_page(r.text, skin)


def test_wiring_default_skin_is_hud(client):
    r = client.get("/wiring")
    assert r.status_code == 200
    _assert_valid_wiring_page(r.text, "hud")


def test_wiring_unknown_skin_falls_back_to_default(client):
    r = client.get("/wiring?skin=does-not-exist")
    assert r.status_code == 200
    _assert_valid_wiring_page(r.text, "hud")


def test_wiring_configured_default_skin_is_served(control):
    """create_app(default_skin='console') serves the console-themed wiring page
    when no ?skin= is given, but ?skin=hud still overrides per request."""
    from fastapi.testclient import TestClient

    from orchestrator.web import create_app

    c = TestClient(create_app(control, default_skin="console"))
    assert 'data-skin="console"' in c.get("/wiring").text
    assert 'data-skin="hud"' in c.get("/wiring?skin=hud").text


def test_wiring_pages_keys_match_config():
    from orchestrator.web_skins import WIRING_PAGES

    assert set(WIRING_PAGES) == set(CONFIG_SKINS)


def test_wiring_page_is_skin_themed():
    """The two skins render visibly different pages (different theme tokens)."""
    from orchestrator.web_skins import WIRING_PAGES

    assert WIRING_PAGES["hud"] != WIRING_PAGES["console"]
    # HUD accent vs Console accent differ in the :root token block.
    assert "#ff2e88" in WIRING_PAGES["hud"]  # HUD accent
    assert "#f5a623" in WIRING_PAGES["console"]  # Console accent


# --- the dashboard links across to the wiring page --------------------------


@pytest.mark.parametrize("skin", ["hud", "console"])
def test_dashboard_links_to_wiring(client, skin):
    """Each dashboard skin carries a RACK nav link to /wiring in the active skin."""
    html = client.get(f"/?skin={skin}").text
    assert 'class="skin-link nav-rack"' in html
    assert f'href="/wiring?skin={skin}"' in html


# --- import-reload safety (the page builds deterministically) ---------------


def test_web_wiring_reimport_is_stable():
    """Re-importing the model module yields the same counts (no import side effects)."""
    import orchestrator.web_wiring as ww

    n_dev, n_conn = len(ww.DEVICES), len(ww.CONNECTIONS)
    importlib.reload(ww)
    assert len(ww.DEVICES) == n_dev
    assert len(ww.CONNECTIONS) == n_conn
