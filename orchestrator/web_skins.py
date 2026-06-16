"""Web dashboard SKINS — the self-contained HTML pages the server can serve.

The dashboard ships TWO interchangeable visual skins, each a COMPLETE, standalone
HTML document (its own ``<style>`` + ``<script>``) so their CSS/JS can never
collide — there is no shared stylesheet, no shared global. ``web.py`` picks one
by name (``?skin=`` / ``ORCH_SKIN``) and serves the matching string verbatim:

  * ``"hud"``     — the live "Performance HUD" (the original, default design).
  * ``"console"`` — the "Studio Console" hardware-faceplate design.

Both skins satisfy the SAME live contract the loop expects (the dashboard tests
assert this for each skin independently):

  * load htmx + ``new EventSource("/state")`` and drive every visual from the
    SSE ``render(snapshot)`` using the real SessionState field names;
  * offer section/energy override buttons GENERATED from ``config.SECTIONS`` /
    ``config.ENERGIES`` that ``hx-post`` to ``/intent`` with the right ``hx-vals``,
    plus a mute/unmute button;
  * carry the live-data ids/attrs the smoke test reads — ``#bar #bpm #section
    #energy #bsc #raw #mute-btn #muted-banner``, ``document.body.dataset.muted``,
    ``#muted-banner.on`` + ``#mute-btn.muted`` when muted, raw JSON in ``#raw``.

This module is PURE PYTHON — just strings, no FastAPI import — so ``Config`` can
validate ``ORCH_SKIN`` against ``SKINS`` without pulling in the optional ``web``
extra, and the strings can be unit-tested directly. ``web.py`` imports
``SKINS`` / ``DEFAULT_SKIN`` from here.
"""

import json

from .config import DEFAULT_SKIN, ENERGIES, SECTIONS

# The section/energy override buttons are GENERATED from the config tuples so the
# human is offered exactly the vocabulary the AI advertises (single source of
# truth — config.SECTIONS / config.ENERGIES). Each carries an hx-vals payload the
# /intent endpoint understands. Shared by BOTH skins (same contract, different
# chrome) — each skin styles `.ov-btn` / `.ov-section` / `.ov-energy` its own way.
_SECTION_BUTTONS = "".join(
    f'<button class="ov-btn ov-section" data-section="{s}" '
    f'hx-post="/intent" hx-vals=\'{{"kind":"section","value":"{s}"}}\' '
    f'hx-swap="none">{s}</button>'
    for s in SECTIONS
)
_ENERGY_BUTTONS = "".join(
    f'<button class="ov-btn ov-energy" data-energy="{e}" '
    f'hx-post="/intent" hx-vals=\'{{"kind":"energy","value":"{e}"}}\' '
    f'hx-swap="none">{e}</button>'
    for e in ENERGIES
)


def _switcher(active: str) -> str:
    """The unobtrusive 'SKIN: HUD | CONSOLE' header control for a skin page.

    Server-side: each choice is a link to ``/?skin=<name>`` (a reload swaps the
    whole self-contained page). The active skin is marked. A tiny inline script
    makes the choice STICK across visits via localStorage: on load, a ``?skin=``
    in the URL is saved; with no ``?skin=`` and a saved non-default skin, the page
    navigates once to apply it. It's a SETUP control, not a performance control,
    so it stays quiet in the corner of the header.
    """
    links = "".join(
        f'<a class="skin-link{" on" if name == active else ""}" '
        f'href="/?skin={name}">{label}</a>'
        for name, label in (("hud", "HUD"), ("console", "CONSOLE"))
    )
    # A RACK link to the second page (the /wiring patchbay reference), carrying
    # the active skin so the two pages stay in the SAME skin as you cross over.
    nav = f'<a class="skin-link nav-rack" href="/wiring?skin={active}">RACK</a>'
    return (
        '<div class="skin-switch" title="Dashboard skin (setup)">'
        '<span class="skin-lab">SKIN</span>' + links + nav + "</div>"
    )


def _wiring_switcher(active: str) -> str:
    """The header control for the /wiring page: the SAME 'SKIN: HUD | CONSOLE'
    switcher (links to ``/wiring?skin=...`` so the skin sticks across the page)
    plus a clear DASH link back to the dashboard ``/`` in the active skin."""
    links = "".join(
        f'<a class="skin-link{" on" if name == active else ""}" '
        f'href="/wiring?skin={name}">{label}</a>'
        for name, label in (("hud", "HUD"), ("console", "CONSOLE"))
    )
    nav = f'<a class="skin-link nav-dash" href="/?skin={active}">DASH</a>'
    return (
        '<div class="skin-switch" title="Skin (setup)">'
        '<span class="skin-lab">SKIN</span>' + links + nav + "</div>"
    )


# The stick-the-choice script is identical for both skins (it only touches the
# URL + localStorage, never the DOM), so it lives in one place.
_SWITCHER_STICK_JS = """
  /* Skin choice stickiness (setup control, not a performance control):
     - if the URL carries ?skin=X, remember it;
     - else if a non-default skin was remembered, navigate once to apply it. */
  (function(){
    try {
      var params = new URLSearchParams(window.location.search);
      var urlSkin = params.get("skin");
      var KNOWN = ["hud", "console"];
      var DEFAULT = "%DEFAULT_SKIN%";
      if (urlSkin && KNOWN.indexOf(urlSkin) !== -1) {
        localStorage.setItem("orch.skin", urlSkin);
      } else if (!urlSkin) {
        var saved = localStorage.getItem("orch.skin");
        if (saved && saved !== DEFAULT && KNOWN.indexOf(saved) !== -1) {
          window.location.replace("/?skin=" + saved);
        }
      }
    } catch (e) { /* localStorage may be unavailable; skin still works */ }
  })();
""".replace("%DEFAULT_SKIN%", DEFAULT_SKIN)

# Same stickiness logic for the /wiring page — it navigates within /wiring so the
# chosen skin carries across the second page too (it shares the orch.skin key so
# the choice is consistent between the dashboard and the rack reference).
_WIRING_STICK_JS = """
  (function(){
    try {
      var params = new URLSearchParams(window.location.search);
      var urlSkin = params.get("skin");
      var KNOWN = ["hud", "console"];
      var DEFAULT = "%DEFAULT_SKIN%";
      if (urlSkin && KNOWN.indexOf(urlSkin) !== -1) {
        localStorage.setItem("orch.skin", urlSkin);
      } else if (!urlSkin) {
        var saved = localStorage.getItem("orch.skin");
        if (saved && saved !== DEFAULT && KNOWN.indexOf(saved) !== -1) {
          window.location.replace("/wiring?skin=" + saved);
        }
      }
    } catch (e) { /* localStorage may be unavailable; skin still works */ }
  })();
""".replace("%DEFAULT_SKIN%", DEFAULT_SKIN)


# === HUD skin (Performance HUD) — the default ==============================
# A live "performance instrument" dashboard: the AI's musical state read as a
# stage HUD. Ported verbatim from the original web._PAGE; the only additions for
# multi-skin support are the header SKIN switcher and the stickiness script
# injected below. Subscribes to /state via SSE and re-renders every visual from
# the real snapshot; override buttons POST to /intent via htmx.
_HUD_PAGE = (
    """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI Music Orchestrator</title>
<script src="https://unpkg.com/htmx.org@1.9.12"></script>
<style>
  /* ============================================================
     ORCHESTRA — Performance HUD (live, SSE-driven)
     ============================================================ */
  :root{
    color-scheme:dark;
    --bg-0:#05060a; --bg-1:#0a0c14;
    --panel:rgba(18,22,34,0.66); --panel-edge:rgba(120,150,220,0.10);
    --ink-0:#eef2ff; --ink-1:#aeb8d8; --ink-2:#6c7494; --ink-3:#444c68;
    /* accent is energy-driven; default = high (drop) */
    --accent:#ff2e88; --accent-2:#ff6a3d;
    --accent-soft:rgba(255,46,136,0.18); --accent-glow:rgba(255,46,136,0.55);
    --ok:#46f0c0; --warn:#ffcf4d; --danger:#ff4d6d;
    --green:#5fd07a; --amber:#f5a623; --red:#ff5a4d;
    --mono:'SF Mono','JetBrains Mono','Fira Code',ui-monospace,Menlo,monospace;
    --sans:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',system-ui,sans-serif;
  }
  *{box-sizing:border-box;margin:0;padding:0;}
  html,body{height:100%;}
  body{
    font-family:var(--sans); color:var(--ink-0);
    background:
      radial-gradient(1200px 720px at 78% -8%, var(--accent-soft), transparent 60%),
      radial-gradient(1000px 700px at 6% 110%, rgba(60,120,255,0.10), transparent 55%),
      linear-gradient(180deg, var(--bg-1), var(--bg-0) 60%, #030407);
    min-height:100vh; -webkit-font-smoothing:antialiased;
    transition:background 900ms ease;
  }
  body::after{
    content:""; position:fixed; inset:0; pointer-events:none;
    background:repeating-linear-gradient(0deg, rgba(255,255,255,0.012) 0 1px, transparent 1px 3px);
    mix-blend-mode:overlay; z-index:9999;
  }
  .stage{ min-height:100vh; padding:16px 20px 18px;
    display:grid; grid-template-rows:auto auto 1fr auto; gap:14px; }

  /* ===================== TOP BAR ===================== */
  .topbar{ display:grid; grid-template-columns:auto 1fr auto; align-items:center; gap:22px; }
  .brand{ display:flex; align-items:center; gap:12px; }
  .brand .logo{
    width:34px; height:34px; border-radius:9px;
    background:radial-gradient(circle at 32% 28%, var(--accent), var(--accent-2) 70%, #7a1840);
    box-shadow:0 0 22px var(--accent-glow), inset 0 0 8px rgba(255,255,255,0.35);
    position:relative; transition:box-shadow 600ms ease, background 600ms ease;
  }
  .brand .logo::after{ content:""; position:absolute; inset:7px; border-radius:5px;
    border:1.5px solid rgba(255,255,255,0.55); }
  .brand .word b{ font-size:17px; letter-spacing:4px; font-weight:800; display:block; line-height:1; }
  .brand .word span{ font-family:var(--mono); font-size:9.5px; letter-spacing:3px;
    color:var(--ink-2); text-transform:uppercase; }

  /* rotary section knob (Studio Console graft) + status chips */
  .topcenter{ display:flex; align-items:center; gap:18px; justify-content:flex-start; }
  .rotary{
    --val:0; width:64px; height:64px; border-radius:50%; position:relative; flex:none;
    background:radial-gradient(circle at 50% 38%, #2c3346 0%, #141826 62%, #0b0e16 100%);
    box-shadow:inset 0 2px 3px rgba(255,255,255,0.10), inset 0 -3px 8px rgba(0,0,0,0.7), 0 3px 6px rgba(0,0,0,0.5);
  }
  .rotary .cap{ position:absolute; inset:12px; border-radius:50%;
    background:radial-gradient(circle at 42% 32%, #3a4256 0%, #232838 55%, #161a26 100%);
    box-shadow:inset 0 1px 1px rgba(255,255,255,0.22), inset 0 -2px 5px rgba(0,0,0,0.6); }
  .rotary .pointer{ position:absolute; left:50%; top:50%; width:3px; height:22px;
    background:linear-gradient(var(--accent), var(--accent-2)); border-radius:3px; transform-origin:50% 100%;
    transform:translate(-50%,-100%) rotate(calc(-135deg + var(--val) * 270deg));
    box-shadow:0 0 8px var(--accent-glow); transition:transform 450ms cubic-bezier(.2,.7,.3,1); }
  .rotary .ticks i{ position:absolute; left:50%; top:50%; width:2px; height:4px;
    background:var(--ink-3); transform-origin:50% 32px; border-radius:1px; }
  .knob-wrap{ display:flex; flex-direction:column; align-items:center; gap:4px; }
  .knob-wrap .knob-lab{ font-family:var(--mono); font-size:9px; letter-spacing:2px;
    text-transform:uppercase; color:var(--accent); font-weight:800;
    text-shadow:0 0 10px var(--accent-glow); }

  /* SECTION ARC (Editorial graft) replaces the flat timeline */
  .arc{ flex:1; display:flex; flex-direction:column; gap:4px; min-width:0;
    background:var(--panel); border:1px solid var(--panel-edge); border-radius:12px;
    backdrop-filter:blur(8px); padding:8px 12px 6px; }
  .arc-track{ display:flex; align-items:stretch; gap:0; height:50px; position:relative; }
  .arc-seg{ flex:1; position:relative; display:flex; flex-direction:column; justify-content:flex-end;
    border-right:1px solid rgba(255,255,255,0.05); }
  .arc-seg:last-child{ border-right:none; }
  .arc-seg .fill{ position:absolute; left:0; right:0; bottom:0;
    background:linear-gradient(180deg, var(--accent-soft), rgba(255,255,255,0.01));
    border-top:1.5px solid rgba(120,150,220,0.4);
    transition:height .6s cubic-bezier(.2,.7,.2,1), opacity .6s, border-color .6s; opacity:0.45; }
  .arc-seg.active .fill{ opacity:1; border-top-color:var(--accent);
    background:linear-gradient(180deg, var(--accent-soft), rgba(255,255,255,0.02));
    box-shadow:0 0 18px var(--accent-soft); }
  .arc-seg.past .fill{ opacity:0.3; }
  .arc-seg .lab{ position:relative; z-index:2; font-family:var(--mono); font-size:8.5px;
    letter-spacing:1.5px; text-transform:uppercase; text-align:center; color:var(--ink-3);
    padding-bottom:3px; transition:color .4s; }
  .arc-seg.active .lab{ color:var(--ink-0); font-weight:800; }
  .arc-seg.past .lab{ color:var(--ink-2); }
  .arc-seg .pin{ position:absolute; top:0; left:50%; transform:translateX(-50%);
    width:1px; height:0; background:var(--accent); transition:height .5s; z-index:3; opacity:0; }
  .arc-seg.active .pin{ height:100%; opacity:0.6; }
  .arc-seg.active .pin::before{ content:""; position:absolute; top:-3px; left:-2.5px;
    width:6px; height:6px; border-radius:50%; background:var(--accent);
    box-shadow:0 0 8px var(--accent-glow); }
  .arc-foot{ display:flex; align-items:center; justify-content:space-between; }
  .arc-foot .now{ font-family:var(--mono); font-size:9px; letter-spacing:2px;
    text-transform:uppercase; color:var(--ink-2); }
  .arc-foot .now b{ color:var(--accent); font-weight:800; }
  .arc-foot .energy-ticks{ display:flex; gap:4px; align-items:flex-end; height:16px; }
  .arc-foot .etk{ width:4px; border-radius:2px; background:var(--ink-3); transition:background .4s; }
  .arc-foot .etk:nth-child(1){height:6px;} .arc-foot .etk:nth-child(2){height:8px;}
  .arc-foot .etk:nth-child(3){height:10px;} .arc-foot .etk:nth-child(4){height:12px;}
  .arc-foot .etk:nth-child(5){height:14px;} .arc-foot .etk:nth-child(6){height:16px;}
  .arc-foot .etk.lit{ background:var(--accent); box-shadow:0 0 8px var(--accent-glow); }

  .status-cluster{ display:flex; align-items:center; gap:12px; }
  /* SKIN switcher (setup control — quiet, in the corner of the header) */
  .skin-switch{ display:flex; align-items:center; gap:6px; font-family:var(--mono);
    font-size:9px; letter-spacing:1.5px; text-transform:uppercase; padding:5px 9px;
    border-radius:999px; border:1px solid var(--panel-edge); background:var(--panel); }
  .skin-switch .skin-lab{ color:var(--ink-3); }
  .skin-switch .skin-link{ color:var(--ink-2); text-decoration:none; padding:2px 6px;
    border-radius:6px; transition:color 160ms ease, background 160ms ease; }
  .skin-switch .skin-link:hover{ color:var(--ink-0); }
  .skin-switch .skin-link.on{ color:#fff; background:var(--accent-soft);
    box-shadow:0 0 10px var(--accent-soft); font-weight:700; }
  .chip{ font-family:var(--mono); font-size:10px; letter-spacing:1.5px; text-transform:uppercase;
    padding:7px 12px; border-radius:999px; border:1px solid var(--panel-edge);
    background:var(--panel); color:var(--ink-1); display:flex; align-items:center; gap:7px; white-space:nowrap; }
  .chip .dot{ width:7px; height:7px; border-radius:50%; background:var(--ink-2); }
  .chip.live .dot{ background:var(--ok); box-shadow:0 0 8px var(--ok); animation:blink 2.4s infinite; }
  @keyframes blink{ 0%,92%,100%{opacity:1} 96%{opacity:0.25} }
  /* global mute treatment: dim the LIVE pill so a muted rig can't read as live */
  body[data-muted="true"] .chip.live{ opacity:0.3; filter:saturate(0.3); }
  body[data-muted="true"] .chip.live .dot{ animation:none; }

  /* ===================== OVERRIDE CONTROL DECK ===================== */
  .controls{ display:grid; grid-template-columns:auto auto 1fr auto; gap:14px; align-items:center;
    background:var(--panel); border:1px solid var(--panel-edge); border-radius:14px;
    backdrop-filter:blur(8px); padding:10px 14px; }
  .ctl-group{ display:flex; align-items:center; gap:8px; }
  .ctl-group .ctl-lab{ font-family:var(--mono); font-size:9px; letter-spacing:2px;
    text-transform:uppercase; color:var(--ink-2); margin-right:2px; }
  .ov-btn{ background:rgba(255,255,255,0.03); color:var(--ink-1);
    border:1px solid rgba(255,255,255,0.08); border-radius:8px;
    padding:6px 11px; cursor:pointer; font:inherit; font-size:11px; letter-spacing:1px;
    text-transform:uppercase; transition:all 160ms ease; }
  .ov-btn:hover{ background:rgba(255,255,255,0.07); border-color:var(--accent); color:var(--ink-0); }
  .ov-btn.cur{ background:var(--accent-soft); border-color:var(--accent); color:#fff;
    box-shadow:0 0 14px var(--accent-soft); font-weight:700; }
  #mute-btn{ background:rgba(255,255,255,0.03); color:var(--ink-1);
    border:1px solid rgba(255,255,255,0.08); border-radius:8px; padding:6px 14px;
    cursor:pointer; font:inherit; font-size:11px; letter-spacing:1.5px; text-transform:uppercase; }
  #mute-btn:hover{ border-color:var(--danger); }
  #mute-btn.muted{ background:linear-gradient(180deg, rgba(255,77,109,0.25), rgba(255,77,109,0.08));
    border-color:var(--danger); color:#fff; box-shadow:0 0 18px rgba(255,77,109,0.4); }

  /* ===================== MAIN GRID ===================== */
  .main{ display:grid; grid-template-columns:300px 1fr 300px; gap:14px; min-height:0; }
  .col{ display:flex; flex-direction:column; gap:14px; min-height:0; }
  .panel{ background:var(--panel); border:1px solid var(--panel-edge); border-radius:16px;
    backdrop-filter:blur(10px); padding:13px 15px; min-height:0; display:flex; flex-direction:column; }
  .panel>.ph{ font-family:var(--mono); font-size:9.5px; letter-spacing:3px; text-transform:uppercase;
    color:var(--ink-2); margin-bottom:11px; display:flex; align-items:center; justify-content:space-between; }
  .panel>.ph .tag{ color:var(--ink-3); }

  /* Transport block */
  .transport{ background:radial-gradient(420px 200px at 80% -20%, var(--accent-soft), transparent 70%), var(--panel);
    transition:background 700ms ease; }
  .transport .big{ display:flex; align-items:flex-end; gap:10px; margin-top:2px; }
  .bpm-val{ font-family:var(--mono); font-weight:800; font-size:54px; line-height:0.86;
    letter-spacing:-2px; color:var(--ink-0); text-shadow:0 0 26px var(--accent-glow);
    transition:text-shadow 600ms ease; font-variant-numeric:tabular-nums; }
  .bpm-unit{ font-family:var(--mono); font-size:12px; color:var(--ink-2); padding-bottom:8px; letter-spacing:2px; }
  .beat{ margin-left:auto; width:28px; height:28px; border-radius:50%; background:var(--accent);
    box-shadow:0 0 20px var(--accent-glow); align-self:center;
    animation:throb var(--beat-dur, 0.484s) infinite cubic-bezier(.2,.7,.3,1); }
  @keyframes throb{ 0%{transform:scale(1)} 18%{transform:scale(1.42)} 100%{transform:scale(1)} }
  body[data-muted="true"] .beat{ animation:none; opacity:0.3; filter:saturate(0.3); }
  .bar-row{ margin-top:13px; display:grid; grid-template-columns:1fr 1fr; gap:10px; }
  .metric{ background:rgba(255,255,255,0.025); border:1px solid rgba(255,255,255,0.05);
    border-radius:10px; padding:9px 11px; }
  .metric .k{ font-family:var(--mono); font-size:9px; letter-spacing:2px; text-transform:uppercase; color:var(--ink-2); }
  .metric .v{ font-family:var(--mono); font-size:22px; font-weight:700; color:var(--ink-0);
    margin-top:3px; font-variant-numeric:tabular-nums; }
  .metric .v small{ font-size:11px; color:var(--ink-2); font-weight:500; }
  .phase{ margin-top:12px; }
  .phase .ticks{ display:flex; gap:4px; }
  .phase .tk{ flex:1; height:6px; border-radius:3px; background:rgba(255,255,255,0.06);
    transition:background 200ms ease, box-shadow 200ms ease; }
  .phase .tk.on{ background:var(--accent); box-shadow:0 0 9px var(--accent-glow); }
  .phase .cap{ margin-top:7px; font-family:var(--mono); font-size:9px; letter-spacing:1.5px;
    color:var(--ink-2); text-transform:uppercase; display:flex; justify-content:space-between; }

  /* VOICE CHANNEL STRIPS (Studio Console graft) */
  .voices-panel{ flex:1; }
  .strips{ display:grid; grid-template-columns:repeat(2,1fr); gap:9px; }
  .strip{ --saccent:var(--accent); background:linear-gradient(180deg, rgba(255,255,255,0.03), rgba(255,255,255,0.008));
    border-radius:9px; border:1px solid rgba(255,255,255,0.06); padding:9px 9px 10px;
    display:flex; flex-direction:column; gap:7px; position:relative; overflow:hidden; }
  .strip::before{ content:""; position:absolute; top:0; left:0; right:0; height:3px;
    background:var(--saccent); box-shadow:0 0 10px var(--saccent); opacity:0.9; }
  .strip-head{ display:flex; align-items:center; justify-content:space-between; }
  .strip-role{ font-family:var(--mono); font-size:10px; font-weight:800; letter-spacing:1.5px;
    text-transform:uppercase; color:var(--saccent); }
  .strip-num{ font-family:var(--mono); font-size:8px; color:var(--ink-3); letter-spacing:1px; }
  .strip-device{ font-family:var(--mono); font-size:12px; font-weight:700; color:var(--ink-0);
    text-transform:uppercase; letter-spacing:1px; padding:4px 6px; border-radius:5px;
    background:linear-gradient(#0b0e16,#070910); box-shadow:inset 0 1px 2px rgba(0,0,0,0.7);
    border:1px solid rgba(0,0,0,0.6); text-align:center; }
  .strip-now{ font-family:var(--mono); font-size:9.5px; color:var(--ink-1); min-height:13px;
    text-align:center; letter-spacing:.3px; }
  .strip-now b{ color:var(--saccent); }
  .strip-now .idle{ color:var(--ink-3); }
  .strip-body{ display:flex; gap:8px; align-items:stretch; height:52px; }
  .ladder{ display:flex; flex-direction:column-reverse; gap:2px; flex:none; width:10px; justify-content:flex-start; }
  .ladder i{ height:5px; border-radius:2px; background:rgba(255,255,255,0.05);
    box-shadow:inset 0 1px 1px rgba(0,0,0,0.6); }
  .ladder i.on{ background:var(--green); box-shadow:0 0 6px var(--green); }
  .ladder i.on.warn{ background:var(--amber); box-shadow:0 0 6px var(--amber); }
  .ladder i.on.peak{ background:var(--red); box-shadow:0 0 6px var(--red); }
  .fader-track{ flex:1; position:relative; border-radius:5px; margin:0 auto; width:22px;
    background:linear-gradient(90deg,#070910 0%,#13161f 14%,#13161f 86%,#070910 100%);
    box-shadow:inset 0 0 4px rgba(0,0,0,0.9); }
  .fader-track::before{ content:""; position:absolute; left:50%; top:6px; bottom:6px; width:3px;
    transform:translateX(-50%); background:#040507; border-radius:2px; }
  .fader-cap{ --pos:.5; position:absolute; left:50%; transform:translate(-50%,50%);
    bottom:calc(6px + var(--pos) * (100% - 28px)); width:22px; height:16px; border-radius:4px;
    background:linear-gradient(180deg,#3a4256 0%,#262d3d 48%,#161a26 52%,#222838 100%);
    box-shadow:0 2px 4px rgba(0,0,0,0.7), inset 0 1px 1px rgba(255,255,255,0.2);
    border:1px solid rgba(0,0,0,0.6); }
  .fader-cap::after{ content:""; position:absolute; left:3px; right:3px; top:50%; height:2px;
    transform:translateY(-50%); background:var(--saccent); box-shadow:0 0 6px var(--saccent); border-radius:2px; }
  .strip-foot{ display:flex; align-items:center; justify-content:space-between; gap:6px; }
  .mini-led{ width:8px; height:8px; border-radius:50%; flex:none;
    background:rgba(255,255,255,0.05); box-shadow:inset 0 1px 1px rgba(0,0,0,0.7); }
  .mini-led.on{ background:var(--saccent); box-shadow:0 0 8px var(--saccent); }
  .strip-stat{ font-family:var(--mono); font-size:8px; letter-spacing:1.4px; color:var(--ink-2); text-transform:uppercase; }
  .strip-stat.mute{ color:var(--danger); }
  .strip-stat.signal{ color:var(--ok); }

  /* ---------- CENTER: HERO GRID ---------- */
  .hero{ position:relative; align-items:stretch; overflow:hidden; }
  .hero .ph .energy-name{ color:var(--accent); font-weight:800; letter-spacing:3px;
    text-shadow:0 0 14px var(--accent-glow); }
  .grid-wrap{ flex:1; display:grid; grid-template-columns:86px 1fr;
    grid-template-rows:1fr 22px auto; gap:8px; min-height:0; }
  .track-rail{ grid-column:1; grid-row:1; display:grid; grid-template-rows:repeat(8,1fr); gap:7px; }
  .track-lbl{ display:flex; flex-direction:column; justify-content:center; padding-right:8px;
    border-right:2px solid rgba(255,255,255,0.05); text-align:right; }
  .track-lbl .tn{ font-family:var(--mono); font-size:11px; font-weight:700; color:var(--ink-1); }
  .track-lbl .tr{ font-family:var(--mono); font-size:8px; letter-spacing:1px; text-transform:uppercase; color:var(--ink-3); margin-top:1px; }
  .track-lbl.role-rhythm{ border-color:rgba(70,240,192,0.30); }
  .track-lbl.role-bass{ border-color:rgba(120,150,255,0.45); }
  .track-lbl.role-leads{ border-color:var(--accent); }
  /* matrix: row = track (top track0..bottom track7 mapped via scaffold to put
     climactic SCENES at top), col = scene */
  .matrix{ grid-column:2; grid-row:1; display:grid; grid-template-columns:repeat(8,1fr);
    grid-template-rows:repeat(8,1fr); gap:7px; min-height:0; }
  .cell{ position:relative; border-radius:9px;
    background:linear-gradient(180deg, rgba(255,255,255,0.022), rgba(255,255,255,0.005));
    border:1px solid rgba(255,255,255,0.045); overflow:hidden; transition:transform 160ms ease; }
  .cell .glyph{ position:absolute; inset:0; display:flex; align-items:center; justify-content:center;
    font-family:var(--mono); font-size:9px; color:var(--ink-3); letter-spacing:1px; }
  .cell.role-rhythm{ background:linear-gradient(180deg, rgba(70,240,192,0.05), rgba(70,240,192,0.012)); }
  .cell.role-bass{ background:linear-gradient(180deg, rgba(120,150,255,0.05), rgba(120,150,255,0.012)); }
  .cell.role-leads{ background:linear-gradient(180deg, rgba(255,46,136,0.05), rgba(255,46,136,0.012)); }
  .cell.active{ border-color:var(--cell-edge);
    background:radial-gradient(120% 120% at 50% 30%, var(--cell-hi), var(--cell-lo) 80%);
    box-shadow:0 0 calc(10px + var(--b) * 26px) var(--cell-glow), inset 0 0 14px rgba(255,255,255,0.10);
    animation:cellpulse calc(0.9s + (1 - var(--b)) * 1.1s) ease-in-out infinite; }
  .cell.active .glyph{ color:#fff; font-weight:800; font-size:10px; letter-spacing:0.5px;
    text-shadow:0 1px 3px rgba(0,0,0,0.65); }
  @keyframes cellpulse{ 0%,100%{filter:brightness(1)} 50%{filter:brightness(1.22)} }
  /* MPC clips: outlined / cross-hatched cell (Editorial graft) so they are
     visually separable from solid Force clips */
  .cell.mpc{ background:rgba(255,207,77,0.04); border:1px solid var(--warn);
    box-shadow:0 0 14px rgba(255,207,77,0.35); animation:none; }
  .cell.mpc::after{ content:""; position:absolute; inset:5px; border-radius:4px;
    background:repeating-linear-gradient(45deg, var(--warn) 0 2px, transparent 2px 5px); opacity:0.85; }
  .cell.mpc .glyph{ color:var(--warn); font-weight:800; z-index:1; text-shadow:0 1px 2px rgba(0,0,0,0.8); }
  /* global mute: desaturate every lit clip so it can't read as live output */
  body[data-muted="true"] .cell.active,
  body[data-muted="true"] .cell.mpc{ filter:saturate(0.18) brightness(0.7); animation:none; box-shadow:none; }

  .scene-rail{ grid-column:2; grid-row:2; display:grid; grid-template-columns:repeat(8,1fr); gap:7px; align-items:center; }
  .scene-lbl{ text-align:center; font-family:var(--mono); font-size:8.5px; letter-spacing:1px;
    color:var(--ink-3); text-transform:uppercase; }
  .scene-lbl.cur{ color:var(--accent); font-weight:800; text-shadow:0 0 10px var(--accent-glow); }
  .legend-row{ grid-column:1 / -1; grid-row:3; display:flex; gap:16px; align-items:center;
    padding-top:10px; margin-top:2px; border-top:1px solid rgba(255,255,255,0.05); }
  .lg{ display:flex; align-items:center; gap:7px; font-family:var(--mono); font-size:9px;
    letter-spacing:1px; text-transform:uppercase; color:var(--ink-2); }
  .lg .sw{ width:13px; height:13px; border-radius:4px; }
  .lg .sw.r{ background:rgba(70,240,192,0.7); box-shadow:0 0 8px rgba(70,240,192,0.6); }
  .lg .sw.b{ background:rgba(120,150,255,0.8); box-shadow:0 0 8px rgba(120,150,255,0.6); }
  .lg .sw.l{ background:var(--accent); box-shadow:0 0 8px var(--accent-glow); }
  .lg .sw.m{ background:transparent; border:1px solid var(--warn);
    background-image:repeating-linear-gradient(45deg, var(--warn) 0 2px, transparent 2px 5px); }
  .lg .count{ margin-left:auto; font-family:var(--mono); font-size:10px; color:var(--ink-1); letter-spacing:1px; }
  .lg .count b{ color:var(--accent); }

  /* ---------- RIGHT COLUMN ---------- */
  /* Energy rotary KNOB + green→amber→red LED ladder (Studio Console graft) */
  .energy-body{ flex:1; display:grid; grid-template-columns:64px 1fr; gap:14px; min-height:0; align-items:center; }
  .energy-knob{ display:flex; flex-direction:column; align-items:center; gap:6px; }
  .vu{ position:relative; border-radius:12px; background:rgba(0,0,0,0.35);
    border:1px solid rgba(255,255,255,0.06); overflow:hidden; display:flex; flex-direction:column-reverse;
    padding:4px; gap:3px; width:48px; height:120px; }
  .vu .seg-led{ flex:1; border-radius:3px; background:rgba(255,255,255,0.04);
    transition:background 220ms ease, box-shadow 220ms ease; }
  .vu .seg-led.on.green{ background:var(--green); box-shadow:0 0 9px var(--green); }
  .vu .seg-led.on.amber{ background:var(--amber); box-shadow:0 0 9px var(--amber); }
  .vu .seg-led.on.red{ background:var(--red); box-shadow:0 0 9px var(--red); }
  .energy-meta{ display:flex; flex-direction:column; justify-content:center; gap:12px; }
  .energy-level{ font-family:var(--mono); font-weight:800; font-size:28px; letter-spacing:1px;
    text-transform:uppercase; color:var(--accent); text-shadow:0 0 18px var(--accent-glow); line-height:0.9; }
  .energy-sub{ font-family:var(--mono); font-size:10px; letter-spacing:2px; text-transform:uppercase; color:var(--ink-2); }
  .energy-target{ margin-top:6px; font-size:12px; color:var(--ink-1); }
  .energy-target b{ font-family:var(--mono); color:var(--ink-0); letter-spacing:1px; }

  /* Live device feed (per-voice note tokens) */
  .devices .dev{ display:flex; align-items:center; gap:9px; padding:7px 0;
    border-bottom:1px solid rgba(255,255,255,0.04); }
  .devices .dev:last-child{ border-bottom:0; }
  .devices .dn{ font-family:var(--mono); font-size:10px; letter-spacing:1.5px; text-transform:uppercase;
    color:var(--ink-2); width:78px; flex-shrink:0; }
  .devices .dv{ font-family:var(--mono); font-size:12px; color:var(--ink-0); }
  .devices .dv.empty{ color:var(--ink-3); }
  .notepill{ display:inline-block; font-family:var(--mono); font-size:10px; font-weight:700;
    padding:2px 7px; border-radius:5px; margin-right:4px; background:rgba(120,150,220,0.14);
    color:var(--ink-0); border:1px solid rgba(120,150,220,0.2); }
  .notepill.lead{ background:var(--accent-soft); border-color:var(--accent); color:#fff; }

  /* DJ rig module (Studio Console graft) */
  .rig-grid{ display:grid; grid-template-columns:1fr 1fr; gap:9px; }
  .deck{ padding:8px 10px; border-radius:8px; background:rgba(255,255,255,0.025);
    border:1px solid rgba(255,255,255,0.05); }
  .deck .dl{ font-family:var(--mono); font-size:8.5px; letter-spacing:1.5px; color:var(--ink-2);
    display:flex; justify-content:space-between; text-transform:uppercase; }
  .deck .dv{ font-family:var(--mono); font-size:13px; margin-top:4px; color:var(--ink-2); }
  .deck .dv.live{ color:var(--ok); text-shadow:0 0 9px rgba(70,240,192,0.5); }
  .xf-wrap{ grid-column:span 2; margin-top:2px; }
  .xf-label{ font-family:var(--mono); font-size:8.5px; letter-spacing:1.5px; color:var(--ink-2);
    display:flex; justify-content:space-between; margin-bottom:5px; text-transform:uppercase; }
  .xf{ position:relative; height:14px; border-radius:8px;
    background:linear-gradient(90deg, rgba(120,150,255,0.13), #0a0c14 18%, #0a0c14 82%, rgba(70,240,192,0.13));
    box-shadow:inset 0 1px 3px rgba(0,0,0,0.8); border:1px solid rgba(0,0,0,0.6); }
  .xf .knob{ --p:.5; position:absolute; top:50%; left:calc(var(--p) * 100%); transform:translate(-50%,-50%);
    width:13px; height:20px; border-radius:4px; background:linear-gradient(180deg,#3a4256,#161a26);
    box-shadow:0 2px 4px rgba(0,0,0,0.7), inset 0 1px 1px rgba(255,255,255,0.2); border:1px solid rgba(0,0,0,0.6); }
  .squid-row{ grid-column:span 2; display:flex; align-items:center; justify-content:space-between;
    margin-top:2px; padding:7px 10px; border-radius:8px; background:rgba(255,255,255,0.025);
    border:1px solid rgba(255,255,255,0.05); }
  .squid-row .sl{ font-family:var(--mono); font-size:8.5px; letter-spacing:1.5px; color:var(--ink-2); text-transform:uppercase; }
  .squid-tracks{ display:flex; gap:4px; }
  .squid-tracks i{ width:13px; height:13px; border-radius:3px; background:rgba(70,240,192,0.18);
    border:1px solid rgba(255,255,255,0.06); }
  .squid-tracks i.muted{ background:rgba(255,77,109,0.22); }

  /* K-board user input cue with designed empty-state pull-quote (Editorial) */
  .kboard{ position:relative;
    background:radial-gradient(360px 120px at 0% 0%, rgba(120,150,255,0.10), transparent 70%), var(--panel); }
  .kboard.has-input{ border-color:rgba(120,150,255,0.4); box-shadow:0 0 22px rgba(120,150,255,0.18); }
  .kboard .cue{ font-size:17px; font-weight:700; color:var(--ink-0); line-height:1.3; font-style:italic;
    border-left:2px solid rgba(120,150,255,0.6); padding-left:12px; }
  .kboard .cue.empty{ color:var(--ink-3); font-style:normal; font-size:13px;
    border-left-color:var(--ink-3); }
  .kboard .quote{ color:rgba(120,150,255,0.85); font-style:normal; }

  /* ===================== BOTTOM BAR ===================== */
  .bottom{ display:grid; grid-template-columns:1fr 420px; gap:14px; min-height:170px; }
  .actions{ overflow:hidden; }
  .action-list{ flex:1; overflow:auto; display:flex; flex-direction:column; gap:5px; }
  .act{ display:flex; align-items:baseline; gap:10px; font-family:var(--mono); font-size:12px;
    padding:6px 9px; border-radius:7px; background:rgba(255,255,255,0.02);
    border-left:2px solid var(--ink-3); color:var(--ink-1); }
  .act.fresh{ border-left-color:var(--accent); background:var(--accent-soft); color:var(--ink-0); }
  .act .ai{ color:var(--ink-3); font-size:10px; min-width:20px; }
  .act .av{ line-height:1.4; }
  .act b{ color:var(--accent); font-weight:600; }

  /* Roomy syntax-highlighted Raw JSON panel (Studio Console graft) */
  .raw-panel{ overflow:hidden; }
  .raw-panel .ph .toggle{ cursor:pointer; user-select:none; font-family:var(--mono); font-size:9px;
    letter-spacing:1.5px; padding:4px 10px; border-radius:6px; border:1px solid var(--panel-edge); color:var(--ink-2); }
  .raw-panel .ph .toggle:hover{ color:var(--accent); border-color:var(--accent); }
  #raw{ flex:1; overflow:auto; font-family:var(--mono); font-size:11px; line-height:1.6;
    color:var(--ink-1); white-space:pre-wrap; word-break:break-word; margin:0;
    background:#070910; border:1px solid rgba(255,255,255,0.05); border-radius:10px; padding:14px 16px; }
  .raw-panel.collapsed #raw{ display:none; }
  #raw .jk{ color:var(--ink-2); } #raw .js{ color:var(--ok); }
  #raw .jn{ color:var(--accent-2); } #raw .jb{ color:#7aa2ff; } #raw .jnull{ color:var(--ink-3); }

  /* global OUTPUT-MUTED banner (Editorial graft): unmistakable red bar */
  #muted-banner{ display:none; align-items:center; gap:12px;
    background:linear-gradient(90deg, rgba(255,77,109,0.22), rgba(255,77,109,0.06));
    border:1px solid var(--danger); color:#fff; padding:8px 16px; border-radius:10px;
    font-family:var(--mono); font-size:11px; letter-spacing:2px; text-transform:uppercase;
    box-shadow:0 0 22px rgba(255,77,109,0.25); }
  #muted-banner.on{ display:flex; }
  #muted-banner .bead{ width:8px; height:8px; border-radius:50%; background:var(--danger);
    box-shadow:0 0 10px var(--danger); animation:blink 1s infinite; }

  ::-webkit-scrollbar{ width:7px; height:7px; }
  ::-webkit-scrollbar-thumb{ background:rgba(255,255,255,0.10); border-radius:4px; }
  ::-webkit-scrollbar-track{ background:transparent; }
</style>
</head>
<body data-muted="false">
  <div class="stage">

    <!-- ===================== TOP BAR ===================== -->
    <header class="topbar">
      <div class="brand">
        <div class="logo" id="logo"></div>
        <div class="word">
          <b>ORCHESTRA</b>
          <span>AI Performance Conductor</span>
        </div>
      </div>

      <div class="topcenter">
        <div class="knob-wrap">
          <div class="rotary" id="section-rotary">
            <div class="ticks" id="rotary-ticks"></div>
            <div class="cap"></div>
            <div class="pointer"></div>
          </div>
          <div class="knob-lab" id="section">—</div>
        </div>
        <div class="arc">
          <div class="arc-track" id="arc-track"></div>
          <div class="arc-foot">
            <div class="now">section <b id="arc-now">—</b></div>
            <div class="energy-ticks" id="energy-ticks">
              <span class="etk"></span><span class="etk"></span><span class="etk"></span>
              <span class="etk"></span><span class="etk"></span><span class="etk"></span>
            </div>
          </div>
        </div>
      </div>

      <div class="status-cluster">
        """
    + _switcher("hud")
    + """
        <div class="chip live"><span class="dot"></span><span id="targetChip">PRO3</span></div>
      </div>
    </header>

    <!-- ============= OUTPUT-MUTED banner + override control deck ============= -->
    <div>
      <div id="muted-banner"><span class="bead"></span>Output Muted — the human has the wheel</div>
      <div class="controls">
        <div class="ctl-group">
          <span class="ctl-lab">Section</span>
          """
    + _SECTION_BUTTONS
    + """
        </div>
        <div class="ctl-group">
          <span class="ctl-lab">Energy</span>
          """
    + _ENERGY_BUTTONS
    + r"""
        </div>
        <div></div>
        <div class="ctl-group">
          <button id="mute-btn" hx-post="/intent"
                  hx-vals='js:{kind: document.body.dataset.muted === "true" ? "unmute" : "mute"}'
                  hx-swap="none">Mute / Unmute AI</button>
        </div>
      </div>
    </div>

    <!-- ===================== MAIN ===================== -->
    <div class="main">

      <!-- LEFT COLUMN -->
      <div class="col">
        <section class="panel transport" id="transport">
          <div class="ph">Transport <span class="tag" id="sectionTag">—</span></div>
          <div class="big">
            <div><div class="bpm-val" id="bpm">–</div></div>
            <div class="bpm-unit">BPM</div>
            <div class="beat" id="beat"></div>
          </div>
          <div class="bar-row">
            <div class="metric"><div class="k">Bar</div><div class="v" id="bar">–</div></div>
            <div class="metric"><div class="k">Since &Delta;</div><div class="v" id="bsc">–</div></div>
          </div>
          <div class="phase">
            <div class="ticks" id="phaseTicks"></div>
            <div class="cap"><span>8-bar window</span><span id="phaseCap">decision pending</span></div>
          </div>
        </section>

        <section class="panel voices-panel">
          <div class="ph">Voice Channels <span class="tag">role &rarr; synth</span></div>
          <div class="strips" id="strips"></div>
        </section>
      </div>

      <!-- CENTER: HERO CLIP GRID -->
      <section class="panel hero">
        <div class="ph">
          <span>Force Clip Matrix &middot; 8&times;8</span>
          <span class="energy-name" id="heroEnergy">—</span>
        </div>
        <div class="grid-wrap">
          <div class="track-rail" id="trackRail"></div>
          <div class="matrix" id="matrix"></div>
          <div class="scene-rail" id="sceneRail"></div>
          <div class="legend-row">
            <div class="lg"><span class="sw r"></span>Rhythm 0&ndash;3</div>
            <div class="lg"><span class="sw b"></span>Bass 4&ndash;5</div>
            <div class="lg"><span class="sw l"></span>Leads 6&ndash;7</div>
            <div class="lg"><span class="sw m"></span>MPC</div>
            <div class="lg count">CLIPS <b id="clipCount">0</b> / 64</div>
          </div>
        </div>
      </section>

      <!-- RIGHT COLUMN -->
      <div class="col">
        <section class="panel energy-panel">
          <div class="ph">Energy</div>
          <div class="energy-body">
            <div class="energy-knob">
              <div class="rotary" id="energy-rotary" style="width:48px;height:48px;">
                <div class="cap" style="inset:9px;"></div>
                <div class="pointer" style="height:16px;"></div>
              </div>
              <div class="vu" id="vu"></div>
            </div>
            <div class="energy-meta">
              <div>
                <div class="energy-level" id="energy">—</div>
                <div class="energy-sub" id="energySection">—</div>
              </div>
              <div class="energy-target">target<br><b id="energyTarget">—</b></div>
            </div>
          </div>
        </section>

        <section class="panel devices">
          <div class="ph">Live Voices</div>
          <div id="deviceFeed"></div>
        </section>

        <section class="panel rig">
          <div class="ph">DJ Rig <span class="tag">decks &middot; squid</span></div>
          <div class="rig-grid">
            <div class="deck">
              <div class="dl"><span>CDJ A</span><span id="cdj-a-bpm">&mdash;</span></div>
              <div class="dv" id="cdj-a-track">no track</div>
            </div>
            <div class="deck">
              <div class="dl"><span>CDJ B</span><span id="cdj-b-bpm">&mdash;</span></div>
              <div class="dv" id="cdj-b-track">no track</div>
            </div>
            <div class="xf-wrap">
              <div class="xf-label"><span>A</span><span>Crossfader</span><span>B</span></div>
              <div class="xf"><div class="knob" id="xf-knob"></div></div>
            </div>
            <div class="squid-row">
              <span class="sl">Squid Tracks</span>
              <div class="squid-tracks" id="squid-tracks"></div>
            </div>
          </div>
        </section>

        <section class="panel kboard" id="kboard">
          <div class="ph">K-Board Cue</div>
          <div class="cue" id="kcue"></div>
        </section>
      </div>
    </div>

    <!-- ===================== BOTTOM ===================== -->
    <div class="bottom">
      <section class="panel actions">
        <div class="ph">Conductor Journal <span class="tag">recent decisions</span></div>
        <div class="action-list" id="actions"></div>
      </section>

      <section class="panel raw-panel" id="rawPanel">
        <div class="ph">Raw State <span class="toggle" id="rawToggle">HIDE</span></div>
        <pre id="raw">connecting&hellip;</pre>
      </section>
    </div>
  </div>

<script>"""
    + _SWITCHER_STICK_JS
    + r"""
  /* ============================================================
     CONSTANTS / HELPERS — musical semantics
     ============================================================ */
  const SECTIONS = ["intro","verse","build","drop","breakdown","outro"];
  // arc heights = the dramatic curve of a set (0..1) — Editorial's SECTION_CURVE
  const SECTION_CURVE = { intro:0.18, verse:0.42, build:0.70, drop:1.0, breakdown:0.34, outro:0.14 };
  const ENERGY_ORDER = ["low","medium","high"];
  const ENERGY_FILL = { low:0.34, medium:0.66, high:1.0 };
  const ENERGY_TICKS = { low:2, medium:4, high:6 };

  // Energy -> accent palette (cool at low, hot at high)
  const ENERGY_THEME = {
    low:    { accent:"#39b6ff", accent2:"#46f0c0", soft:"rgba(57,182,255,0.16)",  glow:"rgba(57,182,255,0.50)" },
    medium: { accent:"#a06bff", accent2:"#ff6ad5", soft:"rgba(160,107,255,0.17)", glow:"rgba(160,107,255,0.52)" },
    high:   { accent:"#ff2e88", accent2:"#ff6a3d", soft:"rgba(255,46,136,0.18)",  glow:"rgba(255,46,136,0.55)" }
  };

  const VOICE_ROLES = ["melody","bass","chord","pad"];
  const TRACK_NAMES = ["KICK","PERC","HATS","SNARE","BASS","SUB","CHORD","LEAD"];
  const ROLE_COLOR = { rhythm:{h:162,s:78,l:52}, bass:{h:224,s:88,l:64}, leads:{h:330,s:92,l:60} };
  function trackRole(t){ if(t<=3) return "rhythm"; if(t<=5) return "bass"; return "leads"; }
  function hsl(o, dl=0, da=1){ return `hsla(${o.h}, ${o.s}%, ${Math.max(8, Math.min(72, o.l + dl))}%, ${da})`; }
  function midiName(n){
    if(n === null || n === undefined) return null;
    const names=["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"];
    return names[((n%12)+12)%12] + (Math.floor(n/12) - 1);
  }
  const $ = (id) => document.getElementById(id);

  /* ============================================================
     ONE-TIME SCAFFOLD (structure independent of state)
     ============================================================ */
  (function scaffold(){
    // section rotary ticks (one per section, swept over 270deg)
    const N = SECTIONS.length;
    let th = "";
    for(let i=0;i<N;i++){
      const ang = -135 + (i/(N-1))*270;
      th += `<i style="transform:translate(-50%,-100%) rotate(${ang}deg)"></i>`;
    }
    $("rotary-ticks").innerHTML = th;

    // SECTION ARC segments (dramatic-curve heights + travelling pin)
    const arc = $("arc-track");
    arc.innerHTML = "";
    SECTIONS.forEach(s => {
      const seg = document.createElement("div");
      seg.className = "arc-seg"; seg.dataset.section = s;
      seg.innerHTML =
        `<div class="fill" style="height:${Math.round(SECTION_CURVE[s]*100)}%"></div>` +
        `<div class="pin"></div><div class="lab">${s}</div>`;
      arc.appendChild(seg);
    });

    // squid tracks (8 lamps)
    $("squid-tracks").innerHTML = Array.from({length:8}, () => "<i></i>").join("");

    // raw panel toggle (on by default)
    const panel = $("rawPanel"), toggle = $("rawToggle");
    toggle.addEventListener("click", () => {
      panel.classList.toggle("collapsed");
      toggle.textContent = panel.classList.contains("collapsed") ? "SHOW" : "HIDE";
    });
  })();

  /* ============================================================
     RENDER — single source of truth, drives every visual.
     Driven by the SSE stream: es.onmessage = e => render(JSON.parse(e.data))
     ============================================================ */
  function render(s){
    if(!s) return;
    window.__lastState = s;
    applyTheme(s.energy || "low");
    renderTransport(s);
    renderSectionArc(s);
    renderStatus(s);
    renderStrips(s);
    renderMatrix(s);
    renderEnergy(s);
    renderDevices(s);
    renderRig(s);
    renderKboard(s.user_input);
    renderActions(s.last_actions || []);
    renderControls(s);
    $("raw").innerHTML = syntaxHighlight(JSON.stringify(s, null, 2));
  }

  function applyTheme(energy){
    const t = ENERGY_THEME[energy] || ENERGY_THEME.low;
    const r = document.documentElement.style;
    r.setProperty("--accent", t.accent);
    r.setProperty("--accent-2", t.accent2);
    r.setProperty("--accent-soft", t.soft);
    r.setProperty("--accent-glow", t.glow);
  }

  function renderTransport(s){
    $("bpm").textContent = s.bpm != null ? Number(s.bpm).toFixed(1) : "–";
    $("bar").textContent = s.bar != null ? s.bar : "–";
    const bsc = s.bars_since_change != null ? s.bars_since_change : 0;
    $("bsc").innerHTML = bsc + ' <small>bars</small>';
    $("sectionTag").textContent = (s.section || "—").toUpperCase();

    const dur = s.bpm ? (60 / s.bpm) : 0.5;
    $("beat").style.setProperty("--beat-dur", dur.toFixed(3) + "s");

    const ticks = $("phaseTicks");
    ticks.innerHTML = "";
    const filled = Math.max(0, Math.min(8, bsc));
    for(let i=0;i<8;i++){
      const tk = document.createElement("div");
      tk.className = "tk" + (i < filled ? " on" : "");
      ticks.appendChild(tk);
    }
    $("phaseCap").textContent = bsc >= 8 ? "decision due" : (8 - bsc) + " bars to decision";
  }

  /* SECTION ARC + rotary section knob + energy ticks */
  function renderSectionArc(s){
    const section = s.section;
    const curIdx = SECTIONS.indexOf(section);
    document.querySelectorAll(".arc-seg").forEach(seg => {
      const idx = SECTIONS.indexOf(seg.dataset.section);
      seg.classList.toggle("active", seg.dataset.section === section);
      seg.classList.toggle("past", curIdx >= 0 && idx < curIdx);
    });
    $("section").textContent = (section || "—").toUpperCase();
    $("arc-now").textContent = (section || "—").toUpperCase();

    // rotary section knob sweeps intro -> outro
    const secIdx = Math.max(0, curIdx);
    $("section-rotary").style.setProperty("--val", (SECTIONS.length > 1 ? secIdx/(SECTIONS.length-1) : 0));

    // energy ticks under the arc
    const lit = ENERGY_TICKS[s.energy] || 0;
    document.querySelectorAll("#energy-ticks .etk").forEach((tk,i) => tk.classList.toggle("lit", i < lit));
  }

  function renderStatus(s){
    $("targetChip").textContent = (s.performance_target || "—").toUpperCase();
    const muted = !!s.muted;
    // The single mute carrier the smoke test reads: body dataset + banner + button.
    document.body.dataset.muted = muted ? "true" : "false";
    $("muted-banner").classList.toggle("on", muted);
    $("mute-btn").classList.toggle("muted", muted);
  }

  /* VOICE CHANNEL STRIPS — role -> device -> live note -> fader/LED -> lamp */
  function renderStrips(s){
    const va = s.voice_assignments || {};
    const energy = s.energy || "low";
    const baseLevel = { low:0.34, medium:0.62, high:0.9 }[energy] || 0.5;
    const muted = !!s.muted;
    const accentFor = i => `hsl(${[42,224,330,162][i]}, 80%, 60%)`;

    function cueFor(dev){
      if(dev === "pro2" && s.pro2_note != null) return `note <b>${midiName(s.pro2_note)}</b>`;
      if(dev === "prophet6" && Array.isArray(s.prophet6_notes) && s.prophet6_notes.length)
        return "chord <b>" + s.prophet6_notes.map(midiName).join(" ") + "</b>";
      if((dev === "volca" || dev === "volcas") && s.volca_last) return `<b>${s.volca_last}</b>`;
      return null;
    }

    let html = "";
    VOICE_ROLES.forEach((role, i) => {
      const dev = va[role] || "—";
      const accent = accentFor(i);
      const cue = cueFor(dev);
      const lvl = muted ? 0.06 : Math.min(1, Math.max(0.12, baseLevel + (i-1.5)*0.06 + (cue?0.1:0)));
      const ledN = Math.round(lvl * 8);
      let ladder = "";
      for(let k=0;k<8;k++){
        const on = k < ledN;
        const cls = k>=7 ? "peak" : (k>=5 ? "warn" : "");
        ladder += `<i class="${on?"on "+cls:""}"></i>`;
      }
      const stat = muted ? "MUTE" : (cue ? "SIGNAL" : "ARMED");
      const statCls = muted ? "mute" : (cue ? "signal" : "");
      html += `
        <div class="strip" style="--saccent:${accent}">
          <div class="strip-head">
            <span class="strip-role">${role}</span>
            <span class="strip-num">CH ${i+1}</span>
          </div>
          <div class="strip-device">${String(dev).toUpperCase()}</div>
          <div class="strip-now">${cue || '<span class="idle">'+(muted?'muted':'idle')+'</span>'}</div>
          <div class="strip-body">
            <div class="ladder">${ladder}</div>
            <div class="fader-track"><div class="fader-cap" style="--pos:${lvl.toFixed(2)}"></div></div>
          </div>
          <div class="strip-foot">
            <span class="mini-led ${(cue && !muted)?"on":""}"></span>
            <span class="strip-stat ${statCls}">${stat}</span>
          </div>
        </div>`;
    });
    $("strips").innerHTML = html;
  }

  /* HERO MATRIX — climactic SCENES at the top of the grid; cross-hatched MPC */
  function renderMatrix(s){
    $("heroEnergy").textContent = (s.energy || "low").toUpperCase();

    const rail = $("trackRail");
    rail.innerHTML = "";
    for(let t=0;t<8;t++){
      const role = trackRole(t);
      const el = document.createElement("div");
      el.className = "track-lbl role-" + role;
      el.innerHTML = `<div class="tn">${t} ${TRACK_NAMES[t]}</div><div class="tr">${role}</div>`;
      rail.appendChild(el);
    }

    const active = new Set((s.active_clips || []).map(c => c[0] + ":" + c[1]));
    const mpc = new Set((s.mpc_active_clips || []).map(c => c[0] + ":" + c[1]));

    const m = $("matrix");
    m.innerHTML = "";
    for(let t=0;t<8;t++){
      const role = trackRole(t);
      for(let scene=0; scene<8; scene++){
        const cell = document.createElement("div");
        const key = t + ":" + scene;
        const isActive = active.has(key);
        const isMpc = mpc.has(key);
        let cls = "cell role-" + role;
        if(isActive) cls += " active";
        if(isMpc) cls += " mpc";
        cell.className = cls;
        if(isMpc){
          cell.innerHTML = `<span class="glyph">MPC</span>`;
        } else if(isActive){
          const b = scene / 7;
          const rc = ROLE_COLOR[role];
          cell.style.setProperty("--b", b.toFixed(2));
          cell.style.setProperty("--cell-hi", hsl(rc, 14 + b*16, 0.96));
          cell.style.setProperty("--cell-lo", hsl(rc, -20 + b*8, 0.55));
          cell.style.setProperty("--cell-edge", hsl(rc, 18, 0.95));
          cell.style.setProperty("--cell-glow", hsl(rc, 8, 0.55));
          cell.innerHTML = `<span class="glyph">${t}&middot;${scene}</span>`;
        }
        m.appendChild(cell);
      }
    }

    const sceneRail = $("sceneRail");
    sceneRail.innerHTML = "";
    let maxScene = -1;
    (s.active_clips || []).forEach(c => { if(c[1] > maxScene) maxScene = c[1]; });
    for(let scene=0; scene<8; scene++){
      const el = document.createElement("div");
      el.className = "scene-lbl" + (scene === maxScene ? " cur" : "");
      const band = scene<=1 ? "sparse" : scene<=3 ? "med" : scene<=5 ? "full" : "climax";
      el.textContent = "S" + scene;
      el.title = band;
      sceneRail.appendChild(el);
    }

    const total = (s.active_clips || []).length + (s.mpc_active_clips || []).length;
    $("clipCount").textContent = total;
  }

  /* ENERGY rotary KNOB + green->amber->red LED ladder */
  function renderEnergy(s){
    const energy = s.energy || "low";
    $("energy").textContent = energy.toUpperCase();
    $("energySection").textContent = (s.section || "—") + " phase";
    $("energyTarget").textContent = (s.performance_target || "—").toUpperCase();

    // rotary energy knob sweeps low->high
    const ei = Math.max(0, ENERGY_ORDER.indexOf(energy));
    $("energy-rotary").style.setProperty("--val", (ENERGY_ORDER.length > 1 ? ei/(ENERGY_ORDER.length-1) : 0));

    const vu = $("vu");
    vu.innerHTML = "";
    const Nled = 14;
    const fill = ENERGY_FILL[energy] != null ? ENERGY_FILL[energy] : 0.3;
    const onCount = Math.round(Nled * fill);
    for(let i=0;i<Nled;i++){
      const led = document.createElement("div");
      const f = i / (Nled - 1);
      const band = f < 0.6 ? "green" : (f < 0.85 ? "amber" : "red");
      led.className = "seg-led" + (i < onCount ? " on " + band : "");
      vu.appendChild(led);
    }
  }

  function renderDevices(s){
    const feed = $("deviceFeed");
    feed.innerHTML = "";
    const rows = [];
    if(s.prophet6_notes && s.prophet6_notes.length){
      rows.push(["Prophet-6", s.prophet6_notes.map(n => `<span class="notepill">${midiName(n)}</span>`).join("")]);
    } else rows.push(["Prophet-6", null]);
    if(s.pro2_note != null){
      rows.push(["Pro 2", `<span class="notepill lead">${midiName(s.pro2_note)}</span>`]);
    } else rows.push(["Pro 2", null]);
    rows.push(["Volca", s.volca_last ? `<span>${s.volca_last}</span>` : null]);

    rows.forEach(([name, val]) => {
      const d = document.createElement("div");
      d.className = "dev";
      d.innerHTML = `<div class="dn">${name}</div><div class="dv ${val?'':'empty'}">${val || "idle"}</div>`;
      feed.appendChild(d);
    });
  }

  /* DJ rig: CDJ decks, crossfader, squid mute tiles */
  function renderRig(s){
    function deck(trackId, bpm, trackNode, bpmNode){
      const tn = $(trackNode), bn = $(bpmNode);
      if(trackId == null){ tn.textContent = "no track"; tn.className = "dv"; bn.textContent = "—"; }
      else { tn.textContent = "TRK " + trackId; tn.className = "dv live";
             bn.textContent = (bpm != null ? Number(bpm).toFixed(1) + " BPM" : "—"); }
    }
    deck(s.cdj_a_track, s.cdj_a_bpm, "cdj-a-track", "cdj-a-bpm");
    deck(s.cdj_b_track, s.cdj_b_bpm, "cdj-b-track", "cdj-b-bpm");
    const xf = (typeof s.crossfader_position === "number") ? s.crossfader_position : 0.5;
    $("xf-knob").style.setProperty("--p", xf);

    const muted = new Set(s.squid_muted_tracks || []);
    const patterns = s.squid_patterns || {};
    const st = $("squid-tracks").children;
    for(let i=0;i<st.length;i++){
      const mtd = muted.has(i);
      st[i].className = mtd ? "muted" : "";
      st[i].title = mtd ? `track ${i} muted` : (patterns[i] != null ? `pattern ${patterns[i]}` : `track ${i}`);
    }
  }

  /* K-board cue with designed pull-quote empty state */
  function renderKboard(input){
    const cue = $("kcue"), panel = $("kboard");
    if(input && input.trim()){
      cue.className = "cue";
      cue.innerHTML = `<span class="quote">&ldquo;</span>${input}<span class="quote">&rdquo;</span>`;
      panel.classList.add("has-input");
    } else {
      cue.className = "cue empty";
      cue.textContent = "no live performer input — conductor running autonomously";
      panel.classList.remove("has-input");
    }
  }

  /* Conductor journal — numbered, newest first, with tokens emphasized */
  function renderActions(actions){
    const list = $("actions");
    list.innerHTML = "";
    const recent = actions.slice(-6).reverse();
    if(!recent.length){
      list.innerHTML = `<div class="act"><span class="av">awaiting first decision&hellip;</span></div>`;
      return;
    }
    recent.forEach((a, i) => {
      const el = document.createElement("div");
      el.className = "act" + (i === 0 ? " fresh" : "");
      const html = a.replace(/(\([^)]*\)|\[[^\]]*\]|\b(low|medium|high|intro|verse|build|drop|breakdown|outro)\b)/g, "<b>$1</b>");
      el.innerHTML = `<span class="ai">${String(recent.length - i).padStart(2,"0")}</span><span class="av">${html}</span>`;
      list.appendChild(el);
    });
  }

  /* Mark which override buttons match the live section/energy */
  function renderControls(s){
    document.querySelectorAll(".ov-section").forEach(b =>
      b.classList.toggle("cur", b.dataset.section === s.section));
    document.querySelectorAll(".ov-energy").forEach(b =>
      b.classList.toggle("cur", b.dataset.energy === s.energy));
  }

  /* Syntax-highlighted JSON */
  function syntaxHighlight(json){
    json = json.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    return json.replace(
      /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g,
      (match) => {
        let cls = "jn";
        if(/^"/.test(match)) cls = /:$/.test(match) ? "jk" : "js";
        else if(/true|false/.test(match)) cls = "jb";
        else if(/null/.test(match)) cls = "jnull";
        return `<span class="${cls}">${match}</span>`;
      }
    );
  }

  /* ============================================================
     SSE wiring — subscribe to the live SessionState stream.
     ============================================================ */
  const es = new EventSource("/state");
  es.onmessage = (ev) => { try { render(JSON.parse(ev.data)); } catch (e) {} };
</script>
</body>
</html>
"""
)


# === CONSOLE skin (Studio Console) =========================================
# A hardware mixing-desk faceplate read of the AI's musical state. Ported from
# scripts/ui_smoke/designs/console.html to the REAL live contract: it loads htmx,
# subscribes to /state via `new EventSource("/state")`, generates the same
# section/energy /intent override buttons + a mute/unmute button as the HUD, and
# drives every visual from the SSE render(snapshot) using the real SessionState
# field names. The standalone mockup's deterministic ids were remapped to the
# live-data ids the contract/smoke test read (#bpm #bar #bsc #section #energy
# #raw #mute-btn #muted-banner, body.dataset.muted, #muted-banner.on,
# #mute-btn.muted). Self-contained: its own <style>/<script>, no shared globals.
_CONSOLE_PAGE = (
    """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>AI Music Orchestrator</title>
<script src="https://unpkg.com/htmx.org@1.9.12"></script>
<style>
/* ============================================================
   ORCHESTRA · STUDIO CONSOLE  (live, SSE-driven)
   Hardware mixing-desk faceplate for an AI music orchestrator.
   All visuals are driven by render(state); see bottom of file.
   ============================================================ */
:root{
  --panel-0:#1a1614; --panel-1:#221d1a; --panel-2:#2b2521; --panel-3:#352e29;
  --panel-edge:#0d0b0a; --hairline:#3d3531; --hairline-soft:#46403a;
  --ink:#f3ece2; --ink-dim:#b6a899; --ink-faint:#7c7066; --ink-ghost:#564d46;
  --amber:#f5a623; --amber-deep:#c9791a; --gold:#ffcf6b;
  --green:#5fd07a; --green-deep:#2f9b54; --cyan:#46d6e0;
  --red:#ff5a4d; --red-deep:#c13a30; --magenta:#e35fb0; --blue:#5a8cff;
  --v-melody:#f5a623; --v-bass:#5a8cff; --v-chord:#e35fb0; --v-pad:#46d6e0;
  --rad:10px; --rad-sm:6px; font-synthesis:none; color-scheme:dark;
}
*{box-sizing:border-box;}
html,body{height:100%;}
body{
  margin:0; font-family:"Helvetica Neue",Inter,Arial,system-ui,sans-serif;
  color:var(--ink);
  background:
    radial-gradient(1200px 700px at 18% -10%, #2a2320 0%, transparent 60%),
    radial-gradient(1000px 800px at 110% 120%, #251f1c 0%, transparent 55%),
    #15110f;
  -webkit-font-smoothing:antialiased; letter-spacing:.2px; overflow-x:hidden;
}
body::before{
  content:""; position:fixed; inset:0; pointer-events:none; z-index:0;
  background:
    repeating-linear-gradient(90deg, rgba(255,255,255,.012) 0 1px, transparent 1px 3px),
    repeating-linear-gradient(0deg, rgba(0,0,0,.05) 0 1px, transparent 1px 4px);
  mix-blend-mode:overlay; opacity:.5;
}
.mono{font-family:"SF Mono",ui-monospace,"Roboto Mono",Menlo,Consolas,monospace;}
.screw{
  width:14px;height:14px;border-radius:50%;
  background:radial-gradient(circle at 35% 30%, #4a423c 0%, #211c19 60%, #100d0b 100%);
  box-shadow:inset 0 1px 1px rgba(255,255,255,.18), 0 1px 2px rgba(0,0,0,.6); position:relative;
}
.screw::after{
  content:""; position:absolute; inset:0; margin:auto; width:9px;height:1.6px;
  background:rgba(0,0,0,.55); border-radius:2px; transform:rotate(40deg);
  box-shadow:0 0 0 .5px rgba(255,255,255,.05);
}
.console{ position:relative; z-index:1; max-width:1416px; margin:0 auto; padding:18px 22px 26px; }
.module{
  position:relative;
  background:linear-gradient(180deg, var(--panel-3) 0%, var(--panel-2) 4%, var(--panel-1) 16%, var(--panel-1) 100%);
  border-radius:var(--rad); border:1px solid var(--panel-edge);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.06), inset 0 -2px 6px rgba(0,0,0,.5),
    0 2px 0 rgba(0,0,0,.4), 0 10px 28px rgba(0,0,0,.45);
}
.module-label{ font-size:9.5px; font-weight:700; letter-spacing:2.4px; color:var(--ink-faint); text-transform:uppercase; }

/* ============ TOP BRIDGE / MASTER BAR ============ */
.bridge{ display:grid; grid-template-columns: 300px 1fr 360px; gap:14px; align-items:stretch; margin-bottom:14px; }
.brand{ padding:14px 18px; display:flex; flex-direction:column; justify-content:center; }
.brand-row{display:flex; align-items:center; gap:12px;}
.logo-dot{
  width:34px;height:34px;border-radius:8px; flex:none;
  background:radial-gradient(circle at 50% 40%, var(--amber) 0%, var(--amber-deep) 55%, #5a2f0c 100%);
  box-shadow:0 0 18px rgba(245,166,35,.55), inset 0 1px 1px rgba(255,255,255,.5); position:relative;
}
.logo-dot::after{
  content:""; position:absolute; inset:0; margin:auto; width:12px;height:12px;border-radius:50%;
  background:#1a1310; box-shadow:inset 0 0 4px rgba(0,0,0,.8);
}
.brand h1{ font-size:18px; letter-spacing:5px; margin:0; font-weight:800; color:var(--ink); }
.brand .sub{font-size:9px; letter-spacing:3px; color:var(--ink-faint); margin-top:3px;}
.brand .skin-switch{margin-top:11px;}

/* SKIN switcher (setup control) */
.skin-switch{ display:inline-flex; align-items:center; gap:6px; font-family:"SF Mono",ui-monospace,monospace;
  font-size:9px; letter-spacing:1.5px; text-transform:uppercase; padding:4px 8px; border-radius:20px;
  background:linear-gradient(#1a140e,#120d09); border:1px solid var(--panel-edge); width:max-content; }
.skin-switch .skin-lab{ color:var(--ink-ghost); }
.skin-switch .skin-link{ color:var(--ink-faint); text-decoration:none; padding:2px 6px; border-radius:5px;
  transition:color .15s, background .15s; }
.skin-switch .skin-link:hover{ color:var(--ink); }
.skin-switch .skin-link.on{ color:#1a1310; background:linear-gradient(var(--gold),var(--amber-deep)); font-weight:800; }

.transport{ display:flex; align-items:stretch; gap:0; padding:10px 6px; justify-content:space-around; }
.readout{ flex:1; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:4px; padding:4px 8px; position:relative; }
.readout + .readout::before{ content:""; position:absolute; left:0; top:14%; height:72%; width:1px;
  background:linear-gradient(var(--panel-edge),var(--hairline),var(--panel-edge)); }
.readout .rl{font-size:8.5px; letter-spacing:2px; color:var(--ink-faint); text-transform:uppercase;}
.lcd{ font-family:"SF Mono",ui-monospace,monospace; font-weight:700; line-height:1; color:var(--amber);
  text-shadow:0 0 12px rgba(245,166,35,.55), 0 0 2px rgba(245,166,35,.9); }
.lcd.big{font-size:34px;} .lcd.med{font-size:22px;} .lcd.sm{font-size:15px;}
.lcd.green{color:var(--green); text-shadow:0 0 12px rgba(95,208,122,.5);}
.lcd.cyan{color:var(--cyan); text-shadow:0 0 12px rgba(70,214,224,.5);}

.master-right{ display:grid; grid-template-columns: 132px 1fr; gap:12px; padding:10px 14px; align-items:center; }
.rotary{ --val:0; width:104px;height:104px;border-radius:50%; position:relative; margin:0 auto;
  background:radial-gradient(circle at 50% 38%, #3a322c 0%, #221d1a 62%, #14100e 100%);
  box-shadow:inset 0 2px 3px rgba(255,255,255,.10), inset 0 -3px 8px rgba(0,0,0,.7), 0 3px 6px rgba(0,0,0,.5); }
.rotary .cap{ position:absolute; inset:18px; border-radius:50%;
  background:radial-gradient(circle at 42% 32%, #4c433c 0%, #2a2420 55%, #1a1512 100%);
  box-shadow:inset 0 1px 1px rgba(255,255,255,.22), inset 0 -2px 5px rgba(0,0,0,.6); }
.rotary .pointer{ position:absolute; left:50%; top:50%; width:3px; height:34px;
  background:linear-gradient(var(--gold),var(--amber-deep)); border-radius:3px; transform-origin:50% 100%;
  transform:translate(-50%,-100%) rotate(calc(-135deg + var(--val) * 270deg)); box-shadow:0 0 8px rgba(245,166,35,.8); }
.rotary .ticks{position:absolute; inset:0;}
.rotary .ticks i{ position:absolute; left:50%; top:50%; width:2px; height:5px; background:var(--ink-ghost);
  transform-origin:50% 52px; border-radius:1px; }
.section-name{ font-size:13px; font-weight:800; letter-spacing:2.5px; text-transform:uppercase;
  text-align:center; margin-top:8px; color:var(--gold); }
.energy-stack{display:flex; flex-direction:column; gap:7px;}
.energy-stack .module-label{margin-bottom:1px;}
.seg{display:flex; gap:5px;}
.seg .pip{ flex:1; height:13px; border-radius:3px; background:linear-gradient(#1c1714,#100c0a);
  box-shadow:inset 0 1px 2px rgba(0,0,0,.8), inset 0 -1px 0 rgba(255,255,255,.03); border:1px solid #0c0908; }
.seg .pip.on.low{background:linear-gradient(var(--green),var(--green-deep)); box-shadow:0 0 10px rgba(95,208,122,.7), inset 0 1px 1px rgba(255,255,255,.4);}
.seg .pip.on.medium{background:linear-gradient(var(--amber),var(--amber-deep)); box-shadow:0 0 10px rgba(245,166,35,.7), inset 0 1px 1px rgba(255,255,255,.4);}
.seg .pip.on.high{background:linear-gradient(var(--red),var(--red-deep)); box-shadow:0 0 11px rgba(255,90,77,.8), inset 0 1px 1px rgba(255,255,255,.4);}
.energy-label{font-size:11px; letter-spacing:2px; font-weight:700; text-transform:uppercase;}
.tally{ display:flex; align-items:center; gap:8px; margin-top:2px; }
.tally .lamp{ width:11px;height:11px;border-radius:50%; background:#1c1714; box-shadow:inset 0 1px 2px rgba(0,0,0,.8); }
.tally.live .lamp{background:var(--green); box-shadow:0 0 12px var(--green);}
.tally.muted .lamp{background:var(--red); box-shadow:0 0 12px var(--red); animation:blink 1s steps(2,end) infinite;}
@keyframes blink{50%{opacity:.25;}}
.tally .t{font-size:10px; letter-spacing:2.5px; font-weight:800;}

/* ============ OVERRIDE CONTROL DECK + OUTPUT-MUTED banner ============ */
#muted-banner{ display:none; align-items:center; gap:12px; margin-bottom:14px;
  background:linear-gradient(90deg, rgba(255,90,77,.22), rgba(255,90,77,.06));
  border:1px solid var(--red); color:#fff; padding:9px 16px; border-radius:var(--rad);
  font-family:"SF Mono",ui-monospace,monospace; font-size:11px; letter-spacing:2px; text-transform:uppercase;
  box-shadow:0 0 22px rgba(255,90,77,.25); }
#muted-banner.on{ display:flex; }
#muted-banner .bead{ width:8px;height:8px;border-radius:50%; background:var(--red);
  box-shadow:0 0 10px var(--red); animation:blink 1s infinite; }
.controls{ display:flex; flex-wrap:wrap; align-items:center; gap:14px; padding:11px 15px; margin-bottom:14px; }
.ctl-group{ display:flex; align-items:center; gap:7px; }
.ctl-group .ctl-lab{ font-size:9px; letter-spacing:2px; text-transform:uppercase; color:var(--ink-faint); margin-right:2px; }
.ov-btn{ font-family:"SF Mono",ui-monospace,monospace; font-size:11px; letter-spacing:1px; text-transform:uppercase;
  color:var(--ink-dim); cursor:pointer; padding:6px 11px; border-radius:var(--rad-sm);
  background:linear-gradient(#241f1b,#1a1714); border:1px solid #0e0b0a;
  box-shadow:inset 0 1px 0 rgba(255,255,255,.05); transition:all .15s ease; }
.ov-btn:hover{ color:var(--ink); border-color:var(--amber-deep); }
.ov-btn.cur{ color:#1a1310; background:linear-gradient(var(--gold),var(--amber-deep));
  border-color:var(--amber); box-shadow:0 0 12px rgba(245,166,35,.45); font-weight:700; }
#mute-btn{ font-family:"SF Mono",ui-monospace,monospace; font-size:11px; letter-spacing:1.5px; text-transform:uppercase;
  color:var(--ink-dim); cursor:pointer; padding:6px 14px; border-radius:var(--rad-sm); margin-left:auto;
  background:linear-gradient(#241f1b,#1a1714); border:1px solid #0e0b0a; }
#mute-btn:hover{ border-color:var(--red-deep); }
#mute-btn.muted{ color:#fff; background:linear-gradient(180deg, rgba(255,90,77,.28), rgba(255,90,77,.08));
  border-color:var(--red); box-shadow:0 0 18px rgba(255,90,77,.4); }

/* ============ MAIN GRID LAYOUT ============ */
.main{ display:grid; grid-template-columns: 1fr 372px; gap:14px; align-items:start; }
.col-left{display:flex; flex-direction:column; gap:14px;}
.col-right{display:flex; flex-direction:column; gap:14px;}
.mod-head{ display:flex; align-items:center; justify-content:space-between; padding:9px 14px 7px;
  border-bottom:1px solid var(--panel-edge); box-shadow:0 1px 0 rgba(255,255,255,.04); }
.mod-head .hint{font-size:9px; color:var(--ink-ghost); letter-spacing:1.5px;}

/* ============ CHANNEL STRIPS (voices) ============ */
.strips{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; padding:14px; }
.strip{ --accent:var(--amber); background:linear-gradient(180deg,#241f1b,#1b1714); border-radius:var(--rad-sm);
  border:1px solid #0e0b0a; box-shadow:inset 0 1px 0 rgba(255,255,255,.05), inset 0 -2px 6px rgba(0,0,0,.55);
  padding:12px 12px 14px; display:flex; flex-direction:column; gap:10px; position:relative; overflow:hidden; }
.strip::before{ content:""; position:absolute; top:0; left:0; right:0; height:3px; background:var(--accent);
  box-shadow:0 0 12px var(--accent); opacity:.9; }
.strip-head{display:flex; align-items:center; justify-content:space-between;}
.strip-role{ font-size:11px; font-weight:800; letter-spacing:2px; text-transform:uppercase; color:var(--accent); }
.strip-num{font-size:9px; color:var(--ink-ghost); letter-spacing:1px;}
.strip-device{ font-family:"SF Mono",ui-monospace,monospace; font-size:13px; font-weight:700; color:var(--ink);
  text-transform:uppercase; letter-spacing:1px; padding:5px 8px; border-radius:5px;
  background:linear-gradient(#15110f,#0c0908); box-shadow:inset 0 1px 2px rgba(0,0,0,.7); border:1px solid #000; text-align:center; }
.strip-now{ font-family:"SF Mono",ui-monospace,monospace; font-size:10.5px; color:var(--ink-dim);
  min-height:15px; text-align:center; letter-spacing:.4px; }
.strip-now b{color:var(--accent);}
.strip-body{display:flex; gap:12px; align-items:stretch; height:118px;}
.ladder{ display:flex; flex-direction:column-reverse; gap:3px; flex:none; width:14px; justify-content:flex-start; }
.ladder i{ height:8px; border-radius:2px; background:#140f0d; box-shadow:inset 0 1px 1px rgba(0,0,0,.7); border:1px solid #0a0706; }
.ladder i.on{background:var(--green); box-shadow:0 0 7px var(--green);}
.ladder i.on.warn{background:var(--amber); box-shadow:0 0 7px var(--amber);}
.ladder i.on.peak{background:var(--red); box-shadow:0 0 8px var(--red);}
.fader-track{ flex:1; position:relative; border-radius:5px; margin:0 auto; width:30px;
  background:linear-gradient(90deg,#0a0706 0%,#1d1815 12%,#1d1815 88%,#0a0706 100%); box-shadow:inset 0 0 4px rgba(0,0,0,.9); }
.fader-track::before{ content:""; position:absolute; left:50%; top:6px; bottom:6px; width:3px; transform:translateX(-50%);
  background:linear-gradient(#000,#060403); box-shadow:inset 0 0 2px rgba(0,0,0,.9); border-radius:2px; }
.fader-cap{ --pos:.5; position:absolute; left:50%; transform:translate(-50%,50%);
  bottom:calc(6px + var(--pos) * (100% - 40px)); width:30px; height:22px; border-radius:4px;
  background:linear-gradient(180deg,#4a423c 0%,#332c27 48%,#1c1815 52%,#2a2420 100%);
  box-shadow:0 2px 4px rgba(0,0,0,.7), inset 0 1px 1px rgba(255,255,255,.25); border:1px solid #0c0908; }
.fader-cap::after{ content:""; position:absolute; left:4px; right:4px; top:50%; height:2px; transform:translateY(-50%);
  background:var(--accent); box-shadow:0 0 6px var(--accent); border-radius:2px; }
.strip-foot{display:flex; align-items:center; justify-content:space-between; gap:8px;}
.mini-led{ width:9px;height:9px;border-radius:50%; flex:none; background:#140f0d; box-shadow:inset 0 1px 1px rgba(0,0,0,.8); }
.mini-led.on{background:var(--accent); box-shadow:0 0 9px var(--accent);}
.strip-stat{font-size:8.5px; letter-spacing:1.6px; color:var(--ink-faint); text-transform:uppercase;}

/* ============ FORCE STEP-SEQUENCER GRID ============ */
.force-wrap{padding:12px 14px 16px;}
.force-grid{ display:grid; grid-template-columns: 64px repeat(8, 1fr); gap:6px; }
.fg-corner{font-size:8px; color:var(--ink-ghost); letter-spacing:1px; display:flex; align-items:flex-end; padding-bottom:4px;}
.fg-colhead{ font-size:9px; color:var(--ink-faint); text-align:center; font-weight:700; letter-spacing:1px; padding-bottom:3px; }
.fg-colhead .role{display:block; font-size:7px; color:var(--ink-ghost); letter-spacing:.5px; margin-top:1px;}
.fg-rowhead{ display:flex; flex-direction:column; justify-content:center; font-size:8.5px; color:var(--ink-faint);
  letter-spacing:.6px; text-align:right; padding-right:8px; }
.fg-rowhead b{color:var(--ink-dim); font-size:10px;}
.cell{ aspect-ratio:1/1; border-radius:5px; position:relative; background:linear-gradient(180deg,#1a1512,#0f0b09);
  box-shadow:inset 0 1px 2px rgba(0,0,0,.7), inset 0 -1px 0 rgba(255,255,255,.025); border:1px solid #0a0706; }
.cell.zone-rhythm{background:linear-gradient(180deg,#1b1411,#100b09);}
.cell.zone-bass{background:linear-gradient(180deg,#141622,#0c0d12);}
.cell.zone-chord{background:linear-gradient(180deg,#1d1219,#110a0e);}
.cell.lit{ border-color:rgba(255,255,255,.25); }
.cell.lit::after{ content:""; position:absolute; inset:3px; border-radius:3px; }
.cell.lit.rhythm::after{background:radial-gradient(circle at 50% 40%,#ffe1a6,var(--amber) 60%,var(--amber-deep)); box-shadow:0 0 14px var(--amber);}
.cell.lit.bass::after{background:radial-gradient(circle at 50% 40%,#c7d8ff,var(--blue) 60%,#2d52c4); box-shadow:0 0 14px var(--blue);}
.cell.lit.chord::after{background:radial-gradient(circle at 50% 40%,#ffc8ea,var(--magenta) 60%,#a23b78); box-shadow:0 0 14px var(--magenta);}
.cell.mpc::after{ background:radial-gradient(circle at 50% 40%,#bff5ff,var(--cyan) 62%,#1d8e98) !important; box-shadow:0 0 14px var(--cyan) !important; }
.cell .pulse{ position:absolute; inset:-2px; border-radius:6px; pointer-events:none; border:1.5px solid rgba(255,255,255,.5); opacity:0; }
.cell.lit .pulse{animation:cellpulse 1.6s ease-out infinite;}
@keyframes cellpulse{0%{opacity:.5; transform:scale(.85);}100%{opacity:0; transform:scale(1.15);}}
.force-legend{ display:flex; gap:18px; margin-top:14px; flex-wrap:wrap; align-items:center; font-size:9px; color:var(--ink-faint); letter-spacing:1px; }
.lg{display:flex; align-items:center; gap:6px;}
.lg .sw{width:11px;height:11px;border-radius:3px;}
.lg .sw.rhythm{background:var(--amber); box-shadow:0 0 8px var(--amber);}
.lg .sw.bass{background:var(--blue); box-shadow:0 0 8px var(--blue);}
.lg .sw.chord{background:var(--magenta); box-shadow:0 0 8px var(--magenta);}
.lg .sw.mpc{background:var(--cyan); box-shadow:0 0 8px var(--cyan);}
/* global mute: desaturate lit cells so a muted rig can't read as live output */
body[data-muted="true"] .cell.lit::after{ filter:saturate(.18) brightness(.7); }
body[data-muted="true"] .cell.lit .pulse{ animation:none; }
body[data-muted="true"] .tally.live .lamp{ animation:none; }

/* ============ K-BOARD CUE ============ */
.kboard{padding:13px 16px 15px;}
.kb-screen{ margin-top:9px; border-radius:7px; padding:13px 15px; min-height:58px; display:flex; align-items:center; gap:13px;
  background:radial-gradient(120% 120% at 0% 0%, rgba(70,214,224,.08), transparent 60%), linear-gradient(180deg,#0d1314,#080c0d);
  box-shadow:inset 0 1px 3px rgba(0,0,0,.8), inset 0 0 22px rgba(70,214,224,.05); border:1px solid #06090a; position:relative; overflow:hidden; }
.kb-screen::before{ content:""; position:absolute; inset:0; pointer-events:none;
  background:repeating-linear-gradient(0deg, rgba(70,214,224,.05) 0 1px, transparent 1px 3px); opacity:.5; }
.kb-icon{ width:40px;height:40px;border-radius:8px; flex:none; position:relative;
  background:linear-gradient(180deg,#142022,#0a1112); box-shadow:inset 0 1px 1px rgba(70,214,224,.2);
  display:flex; align-items:center; justify-content:center; }
.kb-keys{display:flex; gap:1.5px; height:20px;}
.kb-keys i{width:3px; background:#27464a; border-radius:0 0 1px 1px;}
.kb-keys i.act{background:var(--cyan); box-shadow:0 0 7px var(--cyan);}
.kb-text{font-family:"SF Mono",ui-monospace,monospace; font-size:14px; color:var(--cyan); letter-spacing:.4px; text-shadow:0 0 9px rgba(70,214,224,.5);}
.kb-text.idle{color:var(--ink-ghost); text-shadow:none; font-style:italic;}
.kb-tag{position:absolute; top:9px; right:14px; font-size:8px; letter-spacing:2px; color:var(--ink-ghost);}

/* ============ ACTION LOG (paper tape) ============ */
.log{padding:0;}
.log-tape{padding:8px 10px 12px; display:flex; flex-direction:column; gap:5px; max-height:230px; overflow:auto;}
.log-line{ display:flex; align-items:center; gap:10px; font-family:"SF Mono",ui-monospace,monospace; font-size:11px;
  padding:7px 11px; border-radius:6px; background:linear-gradient(90deg,#1d1814,#191410);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.03); border-left:3px solid var(--ink-ghost); color:var(--ink-dim); }
.log-line.fresh{border-left-color:var(--amber); color:var(--ink); background:linear-gradient(90deg,#241c12,#1d1610);}
.log-line .lt{font-size:8px; color:var(--ink-ghost); flex:none; width:24px; text-align:right;}
.log-line .verb{color:var(--gold); font-weight:700;}
.log-line.fresh .verb{color:var(--amber);}

/* ============ DJ / RIG STATUS ============ */
.rig{padding:13px 15px 15px;}
.rig-grid{display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-top:9px;}
.deck{ padding:10px 12px; border-radius:7px; background:linear-gradient(180deg,#1d1814,#130f0c);
  box-shadow:inset 0 1px 2px rgba(0,0,0,.6); border:1px solid #0a0706; }
.deck .dl{font-size:8.5px; letter-spacing:2px; color:var(--ink-faint); display:flex; justify-content:space-between;}
.deck .dv{font-family:"SF Mono",ui-monospace,monospace; font-size:15px; margin-top:4px; color:var(--ink-dim);}
.deck .dv.live{color:var(--cyan); text-shadow:0 0 9px rgba(70,214,224,.5);}
.xf-wrap{grid-column:span 2; margin-top:4px;}
.xf-label{font-size:8.5px; letter-spacing:2px; color:var(--ink-faint); display:flex; justify-content:space-between; margin-bottom:6px;}
.xf{ position:relative; height:18px; border-radius:9px;
  background:linear-gradient(90deg,#5a8cff22,#0c0908 18%,#0c0908 82%,#46d6e022); box-shadow:inset 0 1px 3px rgba(0,0,0,.8); border:1px solid #000; }
.xf .knob{ --p:.5; position:absolute; top:50%; left:calc(var(--p) * 100%); transform:translate(-50%,-50%);
  width:16px;height:26px;border-radius:4px; background:linear-gradient(180deg,#4a423c,#221d1a);
  box-shadow:0 2px 4px rgba(0,0,0,.7), inset 0 1px 1px rgba(255,255,255,.25); border:1px solid #0a0706; }
.squid-row{ grid-column:span 2; display:flex; align-items:center; justify-content:space-between; margin-top:2px; padding:8px 12px; border-radius:7px;
  background:linear-gradient(180deg,#1d1814,#130f0c); box-shadow:inset 0 1px 2px rgba(0,0,0,.6); border:1px solid #0a0706; }
.squid-row .sl{font-size:8.5px; letter-spacing:2px; color:var(--ink-faint);}
.squid-tracks{display:flex; gap:4px;}
.squid-tracks i{ width:14px;height:14px;border-radius:3px; background:linear-gradient(#2a3a2e,#16241a);
  box-shadow:inset 0 1px 1px rgba(255,255,255,.1); border:1px solid #0a0706; }
.squid-tracks i.muted{background:linear-gradient(#3a2222,#1d1010); box-shadow:inset 0 1px 1px rgba(255,90,77,.3);}

/* ============ RAW STATE PANEL ============ */
.raw{padding:0;}
.raw-head{ display:flex; align-items:center; justify-content:space-between; padding:9px 14px 7px;
  border-bottom:1px solid var(--panel-edge); box-shadow:0 1px 0 rgba(255,255,255,.04); }
.toggle{ display:flex; align-items:center; gap:8px; cursor:pointer; user-select:none; }
.toggle .sw{ width:34px;height:18px;border-radius:10px; position:relative; background:#15110f;
  box-shadow:inset 0 1px 2px rgba(0,0,0,.8); border:1px solid #000; transition:background .15s; }
.toggle .sw::after{ content:""; position:absolute; top:2px; left:2px; width:13px;height:12px; border-radius:7px;
  background:linear-gradient(#4a423c,#221d1a); box-shadow:0 1px 2px rgba(0,0,0,.6); transition:left .15s; }
.toggle.on .sw{background:linear-gradient(90deg,var(--amber-deep),var(--amber));}
.toggle.on .sw::after{left:19px;}
.toggle .tl{font-size:9px; letter-spacing:2px; color:var(--ink-faint); text-transform:uppercase;}
.raw-body{ padding:12px 14px 14px; max-height:360px; overflow:auto; }
#raw{ margin:0; font-family:"SF Mono",ui-monospace,monospace; font-size:11px; line-height:1.55;
  color:var(--ink-dim); white-space:pre-wrap; word-break:break-word; tab-size:2; }
.raw-body.hidden{display:none;}
.jk{color:var(--cyan);} .js{color:var(--gold);} .jn{color:var(--green);} .jb{color:var(--magenta);} .jnull{color:var(--ink-ghost);}

.foot{ margin-top:16px; display:flex; align-items:center; justify-content:space-between; font-size:9px; letter-spacing:2px; color:var(--ink-ghost); padding:0 4px; }
.foot .scr-row{display:flex; gap:14px;}
::-webkit-scrollbar{width:9px;height:9px;}
::-webkit-scrollbar-track{background:#100c0a;}
::-webkit-scrollbar-thumb{background:#322b26; border-radius:5px;border:2px solid #100c0a;}
.pill{ display:inline-flex; align-items:center; gap:6px; font-size:9px; letter-spacing:1.5px; padding:4px 10px; border-radius:20px;
  background:linear-gradient(#241c12,#1a140e); border:1px solid var(--amber-deep); color:var(--gold); text-transform:uppercase; font-weight:700; }
.pill .dot{width:6px;height:6px;border-radius:50%;background:var(--amber); box-shadow:0 0 7px var(--amber);}
</style>
</head>
<body data-muted="false">
<div class="console">

  <!-- ================= TOP BRIDGE ================= -->
  <div class="bridge">
    <div class="module brand">
      <div class="brand-row">
        <div class="logo-dot"></div>
        <div>
          <h1>ORCHESTRA</h1>
          <div class="sub">AI&nbsp;ORCHESTRATOR · STUDIO&nbsp;CONSOLE</div>
        </div>
      </div>
      """
    + _switcher("console")
    + """
    </div>

    <div class="module transport">
      <div class="readout">
        <div class="rl">Tempo</div>
        <div class="lcd big"><span id="bpm">124</span><span style="font-size:13px;color:var(--ink-faint);">&nbsp;BPM</span></div>
      </div>
      <div class="readout">
        <div class="rl">Bar</div>
        <div class="lcd med" id="bar">64</div>
      </div>
      <div class="readout">
        <div class="rl">Since&nbsp;Change</div>
        <div class="lcd med green" id="bsc">0</div>
      </div>
      <div class="readout">
        <div class="rl">Target</div>
        <div class="pill" style="margin-top:4px;"><span class="dot"></span><span id="rd-target">PRO3</span></div>
      </div>
    </div>

    <div class="module master-right">
      <div>
        <div class="rotary" id="section-rotary">
          <div class="ticks" id="rotary-ticks"></div>
          <div class="cap"></div>
          <div class="pointer"></div>
        </div>
        <div class="section-name" id="section">DROP</div>
      </div>
      <div class="energy-stack">
        <div class="module-label">Energy</div>
        <div class="energy-label" id="energy">HIGH</div>
        <div class="seg" id="energy-seg"></div>
        <div class="tally" id="master-tally">
          <span class="lamp"></span><span class="t" id="rd-tally">LIVE</span>
        </div>
      </div>
    </div>
  </div>

  <!-- ============= OUTPUT-MUTED banner + override control deck ============= -->
  <div id="muted-banner"><span class="bead"></span>Output Muted — the human has the wheel</div>
  <div class="module controls">
    <div class="ctl-group">
      <span class="ctl-lab">Section</span>
      """
    + _SECTION_BUTTONS
    + """
    </div>
    <div class="ctl-group">
      <span class="ctl-lab">Energy</span>
      """
    + _ENERGY_BUTTONS
    + r"""
    </div>
    <button id="mute-btn" hx-post="/intent"
            hx-vals='js:{kind: document.body.dataset.muted === "true" ? "unmute" : "mute"}'
            hx-swap="none">Mute / Unmute AI</button>
  </div>

  <!-- ================= MAIN ================= -->
  <div class="main">

    <!-- LEFT COLUMN -->
    <div class="col-left">

      <!-- CHANNEL STRIPS -->
      <div class="module">
        <div class="mod-head">
          <span class="module-label">Voice&nbsp;Channels</span>
          <span class="hint">MELODY · BASS · CHORD · PAD → DEVICE</span>
        </div>
        <div class="strips" id="strips"></div>
      </div>

      <!-- FORCE GRID -->
      <div class="module">
        <div class="mod-head">
          <span class="module-label">Force&nbsp;Clip&nbsp;Matrix · 8×8</span>
          <span class="hint">TRK 0–3 RHYTHM · 4–5 BASS/MEL · 6–7 CHORD/LEAD</span>
        </div>
        <div class="force-wrap">
          <div class="force-grid" id="force-grid"></div>
          <div class="force-legend">
            <div class="lg"><span class="sw rhythm"></span>Rhythm / Perc</div>
            <div class="lg"><span class="sw bass"></span>Bass / Melodic</div>
            <div class="lg"><span class="sw chord"></span>Chord / Lead</div>
            <div class="lg"><span class="sw mpc"></span>MPC clip</div>
            <div class="lg" style="margin-left:auto;">ROWS&nbsp;↑&nbsp;sparse → climactic</div>
          </div>
        </div>
      </div>

      <!-- K-BOARD CUE -->
      <div class="module">
        <div class="mod-head">
          <span class="module-label">K-Board · Listening&nbsp;Cue</span>
          <span class="hint">user_input → AI</span>
        </div>
        <div class="kboard">
          <div class="kb-screen">
            <span class="kb-tag">PERFORMER</span>
            <div class="kb-icon"><div class="kb-keys" id="kb-keys"></div></div>
            <div class="kb-text" id="kb-text">—</div>
          </div>
        </div>
      </div>

    </div><!-- /col-left -->

    <!-- RIGHT COLUMN -->
    <div class="col-right">

      <!-- ACTION LOG -->
      <div class="module log">
        <div class="mod-head">
          <span class="module-label">Decision&nbsp;Log · last_actions</span>
          <span class="hint">8-BAR CYCLE</span>
        </div>
        <div class="log-tape" id="log-tape"></div>
      </div>

      <!-- RIG STATUS -->
      <div class="module rig">
        <div class="mod-head" style="margin:-13px -15px 0; padding:9px 14px 7px;">
          <span class="module-label">Rig · DJ&nbsp;Link &amp;&nbsp;Squid</span>
          <span class="hint">STAGE 4–5</span>
        </div>
        <div class="rig-grid">
          <div class="deck">
            <div class="dl"><span>CDJ&nbsp;A</span><span id="cdj-a-bpm">—</span></div>
            <div class="dv" id="cdj-a-track">no track</div>
          </div>
          <div class="deck">
            <div class="dl"><span>CDJ&nbsp;B</span><span id="cdj-b-bpm">—</span></div>
            <div class="dv" id="cdj-b-track">no track</div>
          </div>
          <div class="xf-wrap">
            <div class="xf-label"><span>A</span><span>CROSSFADER</span><span>B</span></div>
            <div class="xf"><div class="knob" id="xf-knob"></div></div>
          </div>
          <div class="squid-row">
            <span class="sl">SQUID&nbsp;TRACKS</span>
            <div class="squid-tracks" id="squid-tracks"></div>
          </div>
        </div>
      </div>

      <!-- RAW JSON -->
      <div class="module raw">
        <div class="raw-head">
          <span class="module-label">Raw&nbsp;Session&nbsp;State</span>
          <div class="toggle on" id="raw-toggle">
            <span class="tl">JSON</span><span class="sw"></span>
          </div>
        </div>
        <div class="raw-body" id="raw-body">
          <pre id="raw">connecting&hellip;</pre>
        </div>
      </div>

    </div><!-- /col-right -->
  </div><!-- /main -->

  <div class="foot">
    <span>ORCHESTRA · STUDIO CONSOLE MK&nbsp;I</span>
    <div class="scr-row">
      <span class="screw"></span><span class="screw"></span><span class="screw"></span>
    </div>
    <span>render(state) · SSE-READY</span>
  </div>

</div>

<script>"""
    + _SWITCHER_STICK_JS
    + r"""
/* =====================================================================
   CONSTANTS / HELPERS
   ===================================================================== */
const SECTIONS = ["intro","verse","build","drop","breakdown","outro"];
const ENERGY_ORDER = ["low","medium","high"];
const VOICE_ROLES = ["melody","bass","chord","pad"];
const VOICE_ACCENT = {melody:"var(--v-melody)",bass:"var(--v-bass)",chord:"var(--v-chord)",pad:"var(--v-pad)"};
const ENERGY_PIPS = {low:2, medium:4, high:6};

function trackZone(t){ if(t<=3) return "rhythm"; if(t<=5) return "bass"; return "chord"; }
function noteName(n){
  if(n===null||n===undefined) return null;
  const names=["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"];
  return names[((n%12)+12)%12] + (Math.floor(n/12)-1);
}
function el(id){return document.getElementById(id);}
function set(node, html){ if(node) node.innerHTML = html; }

/* =====================================================================
   ONE-TIME SCAFFOLD (structure that doesn't depend on state)
   ===================================================================== */
(function scaffold(){
  const ticks = el("rotary-ticks");
  const N = SECTIONS.length;
  let th = "";
  for(let i=0;i<N;i++){
    const ang = -135 + (i/(N-1))*270;
    th += `<i style="transform:translate(-50%,-100%) rotate(${ang}deg)"></i>`;
  }
  ticks.innerHTML = th;
  el("energy-seg").innerHTML = Array.from({length:6},()=>`<span class="pip"></span>`).join("");
  el("kb-keys").innerHTML = Array.from({length:13},()=>`<i></i>`).join("");
  el("squid-tracks").innerHTML = Array.from({length:8},()=>`<i></i>`).join("");
  const tog = el("raw-toggle"), body = el("raw-body");
  tog.addEventListener("click", ()=>{
    const on = tog.classList.toggle("on");
    body.classList.toggle("hidden", !on);
  });
})();

/* =====================================================================
   render(state) — single source of truth, driven by the SSE stream:
     es.onmessage = e => render(JSON.parse(e.data))
   Every visual below is derived purely from `state`, using the real
   SessionState field names.
   ===================================================================== */
function render(state){
  const s = state || {};

  /* ---- master transport ---- */
  set(el("bpm"), (s.bpm != null ? Number(s.bpm).toFixed(1) : "—"));
  set(el("bar"), s.bar != null ? s.bar : 0);
  const since = s.bars_since_change != null ? s.bars_since_change : 0;
  const sinceNode = el("bsc");
  set(sinceNode, since);
  sinceNode.className = "lcd med " + (since <= 1 ? "green" : (since >= 6 ? "cyan" : ""));
  set(el("rd-target"), (s.performance_target || "—").toUpperCase());

  /* ---- section rotary + name ---- */
  const secIdx = Math.max(0, SECTIONS.indexOf(s.section));
  el("section-rotary").style.setProperty("--val", (SECTIONS.length>1 ? secIdx/(SECTIONS.length-1) : 0));
  set(el("section"), (s.section || "—").toUpperCase());

  /* ---- energy meter ---- */
  const energy = s.energy || "low";
  set(el("energy"), energy.toUpperCase());
  const pips = el("energy-seg").children;
  const onCount = ENERGY_PIPS[energy] != null ? ENERGY_PIPS[energy] : 0;
  for(let i=0;i<pips.length;i++){
    pips[i].className = "pip" + (i < onCount ? " on " + energy : "");
  }

  /* ---- master mute / live tally + the contract mute carriers ---- */
  const muted = !!s.muted;
  const tally = el("master-tally");
  tally.className = "tally " + (muted ? "muted" : "live");
  set(el("rd-tally"), muted ? "MUTED" : "LIVE");
  // The single mute carriers the smoke test reads: body dataset + banner + button.
  document.body.dataset.muted = muted ? "true" : "false";
  el("muted-banner").classList.toggle("on", muted);
  el("mute-btn").classList.toggle("muted", muted);

  renderStrips(s);
  renderForce(s);
  renderKboard(s);
  renderLog(s);
  renderRig(s);
  renderControls(s);

  set(el("raw"), highlightJSON(s));
}

/* ---------- voice strips ---------- */
function renderStrips(s){
  const va = s.voice_assignments || {};
  const energy = s.energy || "low";
  const baseLevel = {low:.34, medium:.62, high:.9}[energy] != null ? {low:.34, medium:.62, high:.9}[energy] : .5;
  const muted = !!s.muted;

  function cueFor(role, dev){
    if(dev==="pro2" && s.pro2_note!=null) return `note <b>${noteName(s.pro2_note)}</b>`;
    if(dev==="prophet6" && Array.isArray(s.prophet6_notes) && s.prophet6_notes.length)
      return "chord <b>" + s.prophet6_notes.map(noteName).join(" ") + "</b>";
    if((dev==="volca"||dev==="volcas") && s.volca_last) return `<b>${s.volca_last}</b>`;
    return null;
  }

  let html = "";
  VOICE_ROLES.forEach((role, i)=>{
    const dev = (va[role] || "—");
    const accent = VOICE_ACCENT[role];
    const cue = cueFor(role, dev);
    const lvl = muted ? 0.06 : Math.min(1, Math.max(.12, baseLevel + (i-1.5)*0.06 + (cue?0.1:0)));
    const ledN = Math.round(lvl*8);
    let ladder = "";
    for(let k=0;k<8;k++){
      const on = k < ledN;
      const cls = k>=7 ? "peak" : (k>=5 ? "warn" : "");
      ladder += `<i class="${on?"on "+cls:""}"></i>`;
    }
    html += `
      <div class="strip" style="--accent:${accent}">
        <div class="strip-head">
          <span class="strip-role">${role}</span>
          <span class="strip-num">CH ${i+1}</span>
        </div>
        <div class="strip-device">${String(dev).toUpperCase()}</div>
        <div class="strip-now">${cue || (muted?'<span style="color:var(--ink-ghost)">muted</span>':'<span style="color:var(--ink-ghost)">idle</span>')}</div>
        <div class="strip-body">
          <div class="ladder">${ladder}</div>
          <div class="fader-track"><div class="fader-cap" style="--pos:${lvl.toFixed(2)}"></div></div>
        </div>
        <div class="strip-foot">
          <span class="mini-led ${(cue && !muted)?"on":""}"></span>
          <span class="strip-stat">${muted?"MUTE":(cue?"SIGNAL":"ARMED")}</span>
        </div>
      </div>`;
  });
  set(el("strips"), html);
}

/* ---------- Force 8×8 step matrix ---------- */
function renderForce(s){
  const active = new Set((s.active_clips||[]).map(c=>c[0]+","+c[1]));
  const mpc = new Set((s.mpc_active_clips||[]).map(c=>c[0]+","+c[1]));
  const ROLE_HEAD = ["RHY","RHY","RHY","RHY","BASS","MEL","CHRD","LEAD"];
  const SCENE_LABEL = ["sparse","sparse","medium","medium","full","full","climax","climax"];

  let html = `<div class="fg-corner">SCN&nbsp;\\&nbsp;TRK</div>`;
  for(let t=0;t<8;t++){
    html += `<div class="fg-colhead">${t}<span class="role">${ROLE_HEAD[t]}</span></div>`;
  }
  for(let scene=7; scene>=0; scene--){
    html += `<div class="fg-rowhead"><b>${scene}</b><br>${SCENE_LABEL[scene]}</div>`;
    for(let t=0;t<8;t++){
      const key = t+","+scene;
      const zone = trackZone(t);
      const lit = active.has(key);
      const isMpc = mpc.has(key);
      const cls = ["cell","zone-"+zone];
      if(lit){ cls.push("lit", zone); }
      if(isMpc){ cls.push("lit","mpc"); }
      html += `<div class="${cls.join(" ")}"><span class="pulse"></span></div>`;
    }
  }
  set(el("force-grid"), html);
}

/* ---------- K-Board cue ---------- */
function renderKboard(s){
  const ui = (s.user_input || "").trim();
  const txt = el("kb-text");
  const keys = el("kb-keys").children;
  if(ui){
    txt.className = "kb-text";
    txt.textContent = '"' + ui + '"';
    let h = 0; for(const ch of ui) h = (h*31 + ch.charCodeAt(0)) >>> 0;
    for(let i=0;i<keys.length;i++){
      keys[i].className = ((h >> i) & 1) ? "act" : "";
    }
  } else {
    txt.className = "kb-text idle";
    txt.textContent = "performer silent — no input";
    for(let i=0;i<keys.length;i++) keys[i].className = "";
  }
}

/* ---------- decision log (newest first) ---------- */
function renderLog(s){
  const acts = (s.last_actions||[]).slice();
  if(!acts.length){
    set(el("log-tape"), `<div class="log-line"><span class="lt">··</span>awaiting first decision…</div>`);
    return;
  }
  const rev = acts.slice().reverse();
  let html = "";
  rev.forEach((a, i)=>{
    const sp = a.indexOf(" ");
    const verb = sp>0 ? a.slice(0,sp) : a;
    const rest = sp>0 ? a.slice(sp+1) : "";
    const fresh = i===0;
    html += `<div class="log-line ${fresh?"fresh":""}">
        <span class="lt">${i===0?"NOW":(-i)}</span>
        <span><span class="verb">${verb}</span> ${rest}</span>
      </div>`;
  });
  set(el("log-tape"), html);
}

/* ---------- rig: DJ decks, crossfader, squid ---------- */
function renderRig(s){
  function deck(trackId, bpm, trackNode, bpmNode){
    const tn = el(trackNode), bn = el(bpmNode);
    if(trackId==null){
      tn.textContent = "no track"; tn.className = "dv";
      bn.textContent = "—";
    } else {
      tn.textContent = "TRK " + trackId; tn.className = "dv live";
      bn.textContent = (bpm!=null ? Number(bpm).toFixed(1)+" BPM" : "—");
    }
  }
  deck(s.cdj_a_track, s.cdj_a_bpm, "cdj-a-track","cdj-a-bpm");
  deck(s.cdj_b_track, s.cdj_b_bpm, "cdj-b-track","cdj-b-bpm");

  const xf = (typeof s.crossfader_position==="number") ? s.crossfader_position : 0.5;
  el("xf-knob").style.setProperty("--p", xf);

  const muted = new Set(s.squid_muted_tracks||[]);
  const patterns = s.squid_patterns || {};
  const st = el("squid-tracks").children;
  for(let i=0;i<st.length;i++){
    const m = muted.has(i);
    st[i].className = m ? "muted" : "";
    st[i].title = m ? `track ${i} muted` : (patterns[i]!=null ? `pattern ${patterns[i]}` : `track ${i}`);
  }
}

/* ---------- mark which override buttons match the live section/energy ---------- */
function renderControls(s){
  document.querySelectorAll(".ov-section").forEach(b =>
    b.classList.toggle("cur", b.dataset.section === s.section));
  document.querySelectorAll(".ov-energy").forEach(b =>
    b.classList.toggle("cur", b.dataset.energy === s.energy));
}

/* ---------- syntax-highlighted JSON ---------- */
function highlightJSON(obj){
  let json = JSON.stringify(obj, null, 2);
  json = json.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
  return json.replace(
    /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+\-]?\d+)?)/g,
    (m)=>{
      let cls = "jn";
      if(/^"/.test(m)){ cls = /:$/.test(m) ? "jk" : "js"; }
      else if(/true|false/.test(m)){ cls = "jb"; }
      else if(/null/.test(m)){ cls = "jnull"; }
      return `<span class="${cls}">${m}</span>`;
    }
  );
}

/* =====================================================================
   SSE wiring — subscribe to the live SessionState stream.
   ===================================================================== */
const es = new EventSource("/state");
es.onmessage = (ev) => { try { render(JSON.parse(ev.data)); } catch (e) {} };
</script>
</body>
</html>
"""
)


# =====================================================================
# /wiring — the patchbay / rack-reference page (second page of the dashboard)
# =====================================================================
# A "Reason rack flipped around to see the cabling" view of the WHOLE studio rig.
# It is ONE layout (HTML/CSS/JS) themed by per-skin TOKENS so it wears the SAME
# skin as the front dashboard and switches with it — we do NOT duplicate the
# layout per skin. The page loads its model from /wiring.json (devices +
# connections + the live-detected auto_connected ids) and offers:
#   * FRONT — devices as faceplate cards, grouped into rack sections, dimmed if
#     their stage isn't active yet.
#   * BACK (patchbay) — the cables drawn between devices, COLOUR-CODED by signal
#     type (with a legend) and styled by STATUS: LIVE (auto-detected), connected
#     (manually ticked), or not-connected (dashed/dim).
#   * a CSS 3D rotateY flip to go front<->back, and per-stage + overall tallies.
# Hybrid status: auto_connected ids start as LIVE and are NOT manually
# toggleable; every other cable is click-to-toggle, persisted in localStorage.

# Per-skin THEME TOKENS. Each maps to CSS custom properties on the wiring page's
# :root; the layout reads ONLY these tokens so a new skin is just a new dict.
# `sig` are the eight signal-type legend colours (keys == web_wiring.SIGNAL_TYPES).
_WIRING_THEMES: dict[str, dict] = {
    "hud": {
        "bg": (
            "radial-gradient(1200px 720px at 78% -8%, rgba(255,46,136,0.10), transparent 60%),"
            "radial-gradient(1000px 700px at 6% 110%, rgba(60,120,255,0.10), transparent 55%),"
            "linear-gradient(180deg,#0a0c14,#05060a 60%,#030407)"
        ),
        "panel": "rgba(18,22,34,0.66)",
        "panel_edge": "rgba(120,150,220,0.18)",
        "card": "linear-gradient(180deg, rgba(255,255,255,0.04), rgba(255,255,255,0.012))",
        "ink0": "#eef2ff",
        "ink1": "#aeb8d8",
        "ink2": "#6c7494",
        "ink3": "#444c68",
        "accent": "#ff2e88",
        "accent_glow": "rgba(255,46,136,0.55)",
        "ok": "#46f0c0",
        "mono": "'SF Mono','JetBrains Mono','Fira Code',ui-monospace,Menlo,monospace",
        "sans": "'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',system-ui,sans-serif",
        "radius": "14px",
        "sig": {
            "usb_midi": "#46f0c0",
            "din_midi": "#5fd07a",
            "cv_gate": "#ff6a3d",
            "audio": "#ff2e88",
            "ethernet_prodjlink": "#7aa2ff",
            "ethernet_link": "#39b6ff",
            "analog_sync": "#ffcf4d",
            "digital_coax": "#a06bff",
        },
    },
    "console": {
        "bg": (
            "radial-gradient(1200px 700px at 18% -10%, #2a2320 0%, transparent 60%),"
            "radial-gradient(1000px 800px at 110% 120%, #251f1c 0%, transparent 55%),"
            "#15110f"
        ),
        "panel": "linear-gradient(180deg,#221d1a,#1a1614)",
        "panel_edge": "#0d0b0a",
        "card": "linear-gradient(180deg,#241f1b,#1b1714)",
        "ink0": "#f3ece2",
        "ink1": "#b6a899",
        "ink2": "#7c7066",
        "ink3": "#564d46",
        "accent": "#f5a623",
        "accent_glow": "rgba(245,166,35,0.55)",
        "ok": "#5fd07a",
        "mono": "'SF Mono',ui-monospace,'Roboto Mono',Menlo,Consolas,monospace",
        "sans": "'Helvetica Neue',Inter,Arial,system-ui,sans-serif",
        "radius": "10px",
        "sig": {
            "usb_midi": "#f5a623",
            "din_midi": "#ffcf6b",
            "cv_gate": "#ff5a4d",
            "audio": "#e35fb0",
            "ethernet_prodjlink": "#5a8cff",
            "ethernet_link": "#46d6e0",
            "analog_sync": "#5fd07a",
            "digital_coax": "#a06bff",
        },
    },
}

# Human-readable signal labels for the legend (one source, both skins).
_SIGNAL_LABELS = {
    "usb_midi": "USB MIDI",
    "din_midi": "DIN MIDI",
    "cv_gate": "CV / Gate",
    "audio": "Audio",
    "ethernet_prodjlink": "Pro DJ Link",
    "ethernet_link": "Ableton Link",
    "analog_sync": "Analog Sync",
    "digital_coax": "Digital Coax",
}


def _wiring_root_vars(theme: dict) -> str:
    """Render a theme dict into a CSS :root custom-property block."""
    sig_vars = "".join(
        f"  --sig-{name.replace('_', '-')}:{color};\n"
        for name, color in theme["sig"].items()
    )
    return (
        ":root{\n"
        "  color-scheme:dark;\n"
        f"  --bg:{theme['bg']};\n"
        f"  --panel:{theme['panel']};\n"
        f"  --panel-edge:{theme['panel_edge']};\n"
        f"  --card:{theme['card']};\n"
        f"  --ink-0:{theme['ink0']};\n"
        f"  --ink-1:{theme['ink1']};\n"
        f"  --ink-2:{theme['ink2']};\n"
        f"  --ink-3:{theme['ink3']};\n"
        f"  --accent:{theme['accent']};\n"
        f"  --accent-glow:{theme['accent_glow']};\n"
        f"  --ok:{theme['ok']};\n"
        f"  --mono:{theme['mono']};\n"
        f"  --sans:{theme['sans']};\n"
        f"  --radius:{theme['radius']};\n" + sig_vars + "}"
    )


# The layout's CSS — token-driven, identical across skins (only the :root vars
# above change). The 3D flip is a `.flip-stage` perspective with two faces
# (`.face-front` / `.face-back`); a `.flipped` class on the stage rotateY(180deg)s.
_WIRING_CSS = r"""
*{box-sizing:border-box;margin:0;padding:0;}
html,body{height:100%;}
body{
  font-family:var(--sans); color:var(--ink-0); background:var(--bg);
  min-height:100vh; -webkit-font-smoothing:antialiased; padding:16px 20px 24px;
}
a{color:inherit;}
.wrap{max-width:1480px; margin:0 auto; display:flex; flex-direction:column; gap:16px;}

/* ---- header ---- */
.whead{ display:flex; align-items:center; gap:18px; flex-wrap:wrap;
  background:var(--panel); border:1px solid var(--panel-edge); border-radius:var(--radius);
  padding:12px 18px; }
.wbrand{ display:flex; align-items:center; gap:12px; }
.wbrand .logo{ width:30px; height:30px; border-radius:8px; flex:none;
  background:radial-gradient(circle at 32% 28%, var(--accent), #7a1840 80%);
  box-shadow:0 0 18px var(--accent-glow); }
.wbrand b{ font-size:15px; letter-spacing:4px; font-weight:800; display:block; line-height:1; }
.wbrand span{ font-family:var(--mono); font-size:9px; letter-spacing:2.5px; color:var(--ink-2);
  text-transform:uppercase; }
.whead .spacer{ flex:1; }
.flip-btn{ font-family:var(--mono); font-size:11px; letter-spacing:1.5px; text-transform:uppercase;
  color:var(--ink-0); cursor:pointer; padding:8px 16px; border-radius:9px;
  background:var(--card); border:1px solid var(--accent); box-shadow:0 0 12px var(--accent-glow);
  transition:all .15s ease; }
.flip-btn:hover{ filter:brightness(1.15); }
.flip-btn .who{ color:var(--accent); font-weight:800; }

/* skin switcher (same control as the dashboard) */
.skin-switch{ display:inline-flex; align-items:center; gap:6px; font-family:var(--mono);
  font-size:9px; letter-spacing:1.5px; text-transform:uppercase; padding:5px 9px;
  border-radius:999px; border:1px solid var(--panel-edge); background:var(--card); }
.skin-switch .skin-lab{ color:var(--ink-3); }
.skin-switch .skin-link{ color:var(--ink-2); text-decoration:none; padding:2px 6px;
  border-radius:6px; transition:color .15s, background .15s; }
.skin-switch .skin-link:hover{ color:var(--ink-0); }
.skin-switch .skin-link.on{ color:#fff; background:var(--accent-glow); font-weight:700; }
.skin-switch .nav-dash, .skin-switch .nav-rack{ color:var(--accent); }

/* overall tally chip */
.tally-chip{ font-family:var(--mono); font-size:11px; letter-spacing:1px; text-transform:uppercase;
  padding:7px 13px; border-radius:999px; border:1px solid var(--panel-edge); background:var(--card);
  color:var(--ink-1); }
.tally-chip b{ color:var(--accent); font-weight:800; }
.tally-chip .live{ color:var(--ok); }

/* ---- legend ---- */
.legend{ display:flex; flex-wrap:wrap; gap:14px; align-items:center;
  background:var(--panel); border:1px solid var(--panel-edge); border-radius:var(--radius); padding:10px 16px; }
.legend .lg{ display:flex; align-items:center; gap:7px; font-family:var(--mono); font-size:9.5px;
  letter-spacing:1px; text-transform:uppercase; color:var(--ink-1); }
.legend .lg .sw{ width:22px; height:3px; border-radius:2px; }
.legend .stat-key{ margin-left:auto; display:flex; gap:14px; }
.legend .stat-key .sk{ display:flex; align-items:center; gap:6px; font-family:var(--mono);
  font-size:9.5px; letter-spacing:1px; text-transform:uppercase; color:var(--ink-2); }
.legend .stat-key .ln{ width:24px; height:0; border-top:3px solid var(--ink-3); }
.legend .stat-key .ln.live{ border-top-style:solid; border-color:var(--ok); box-shadow:0 0 6px var(--ok); }
.legend .stat-key .ln.connected{ border-top-style:solid; border-color:var(--ink-1); }
.legend .stat-key .ln.off{ border-top-style:dashed; border-color:var(--ink-3); }

/* ---- 3D flip stage ---- */
.flip-stage{ position:relative; perspective:2400px; }
.flip-faces{ position:relative; transform-style:preserve-3d; transition:transform .8s cubic-bezier(.2,.7,.2,1); }
.flip-stage.flipped .flip-faces{ transform:rotateY(180deg); }
.face{ backface-visibility:hidden; -webkit-backface-visibility:hidden; top:0; left:0; right:0; }
/* The face NOT driving the height is absolutely positioned and hidden behind.
   Default: FRONT drives height, BACK is absolute+rotated. When `.flipped`, we
   swap them so the (taller/shorter) BACK drives the height and is fully shown. */
.face-back{ position:absolute; transform:rotateY(180deg); }
.flip-stage.flipped .face-front{ position:absolute; }
.flip-stage.flipped .face-back{ position:relative; }

/* ---- rack sections (FRONT) ---- */
.rack{ display:flex; flex-direction:column; gap:14px; }
.rack-section{ background:var(--panel); border:1px solid var(--panel-edge); border-radius:var(--radius);
  padding:12px 14px; }
.rack-section > h3{ font-family:var(--mono); font-size:10px; letter-spacing:3px; text-transform:uppercase;
  color:var(--ink-2); margin-bottom:10px; display:flex; align-items:center; gap:8px; }
.rack-section > h3 .gt{ color:var(--ink-3); }
.dev-row{ display:grid; grid-template-columns:repeat(auto-fill, minmax(168px,1fr)); gap:10px; }
.dev-card{ position:relative; background:var(--card); border:1px solid var(--panel-edge);
  border-radius:10px; padding:10px 12px; min-height:74px; overflow:hidden;
  border-top:3px solid var(--accent); }
.dev-card.dim{ opacity:0.34; filter:saturate(0.5); }
.dev-card .dn{ font-family:var(--mono); font-size:12px; font-weight:800; letter-spacing:.5px;
  color:var(--ink-0); text-transform:uppercase; }
.dev-card .dr{ font-size:10.5px; color:var(--ink-2); margin-top:5px; line-height:1.3; }
.dev-card .dstage{ position:absolute; top:8px; right:9px; font-family:var(--mono); font-size:8px;
  letter-spacing:1px; color:var(--ink-3); padding:2px 6px; border-radius:5px;
  border:1px solid var(--panel-edge); }
.dev-card.dim .dstage{ color:var(--accent); border-color:var(--accent); }

/* ---- patchbay (BACK) ---- */
.patch{ display:flex; flex-direction:column; gap:14px; }
.stage-block{ background:var(--panel); border:1px solid var(--panel-edge); border-radius:var(--radius);
  padding:12px 14px; }
.stage-block > h3{ font-family:var(--mono); font-size:10px; letter-spacing:3px; text-transform:uppercase;
  color:var(--ink-2); margin-bottom:10px; display:flex; align-items:center; gap:10px; }
.stage-block > h3 .stally{ font-size:9.5px; color:var(--ink-1); }
.stage-block > h3 .stally b{ color:var(--accent); }
.stage-block > h3 .stally.done b{ color:var(--ok); }
.cables{ display:grid; grid-template-columns:repeat(auto-fill, minmax(330px,1fr)); gap:8px; }
.cable{ display:grid; grid-template-columns:auto 1fr auto; align-items:center; gap:10px;
  background:var(--card); border:1px solid var(--panel-edge); border-radius:9px; padding:9px 12px;
  cursor:pointer; transition:border-color .15s, opacity .15s; }
.cable.locked{ cursor:default; }
.cable .ends{ min-width:0; }
.cable .ep{ font-family:var(--mono); font-size:11px; color:var(--ink-0); white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis; }
.cable .ep .jk{ color:var(--ink-3); }
.cable .arrow{ color:var(--ink-3); font-size:10px; }
.cable .wire{ width:30px; height:0; align-self:center; }
.cable .badge{ font-family:var(--mono); font-size:8px; letter-spacing:1px; text-transform:uppercase;
  padding:3px 7px; border-radius:999px; white-space:nowrap; }
/* status styling — the wire + the badge + the whole card read the state */
.cable[data-status="off"]{ opacity:0.5; }
.cable[data-status="off"] .wire{ border-top:2px dashed currentColor; }
.cable[data-status="off"] .badge{ color:var(--ink-3); border:1px solid var(--ink-3); }
.cable[data-status="connected"]{ opacity:1; }
.cable[data-status="connected"] .wire{ border-top:3px solid currentColor; }
.cable[data-status="connected"] .badge{ color:var(--ink-0); border:1px solid var(--ink-1); }
.cable[data-status="live"]{ opacity:1; }
.cable[data-status="live"] .wire{ border-top:3px solid currentColor; box-shadow:0 2px 8px currentColor; }
.cable[data-status="live"] .badge{ color:#06120e; background:var(--ok); font-weight:800; }
.cable[data-status="connected"]:hover, .cable[data-status="off"]:hover{ border-color:var(--accent); }

::-webkit-scrollbar{ width:8px; height:8px; }
::-webkit-scrollbar-thumb{ background:rgba(255,255,255,0.10); border-radius:4px; }
"""


def _wiring_page(active: str) -> str:
    """Build the full /wiring HTML page for one skin (themed by its tokens).

    ONE layout (``_WIRING_CSS`` + the body + the render script); only the
    ``:root`` token block changes per skin, so adding a skin is a new theme dict.
    The page fetches ``/wiring.json`` and renders the FRONT (faceplate cards) +
    BACK (patchbay), applying the hybrid auto/manual status and persisting manual
    toggles in localStorage.
    """
    theme = _WIRING_THEMES.get(active, _WIRING_THEMES[DEFAULT_SKIN])
    root_vars = _wiring_root_vars(theme)
    switcher = _wiring_switcher(active)
    # The signal label + status maps are passed to the page as JSON for the
    # legend + badges (single source — Python side).
    sig_labels_js = json.dumps(_SIGNAL_LABELS)
    return (
        """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ORCHESTRA — Rack Wiring</title>
<style>
"""
        + root_vars
        + _WIRING_CSS
        + """
</style>
</head>
<body data-skin=\""""
        + active
        + """\">
  <div class="wrap">
    <header class="whead">
      <div class="wbrand">
        <div class="logo"></div>
        <div><b>ORCHESTRA</b><span>Rack Wiring &middot; Patchbay</span></div>
      </div>
      <button class="flip-btn" id="flip-btn">Flip rack &rarr; <span class="who" id="face-name">PATCHBAY</span></button>
      <div class="spacer"></div>
      <div class="tally-chip" id="overall-tally">&mdash;</div>
      """
        + switcher
        + """
    </header>

    <div class="legend" id="legend"></div>

    <div class="flip-stage" id="flip-stage">
      <div class="flip-faces" id="flip-faces">
        <section class="face face-front">
          <div class="rack" id="rack"></div>
        </section>
        <section class="face face-back">
          <div class="patch" id="patch"></div>
        </section>
      </div>
    </div>
  </div>

<script>"""
        + _WIRING_STICK_JS
        + r"""
  const SIGNAL_LABELS = """
        + sig_labels_js
        + r""";
  const $ = (id) => document.getElementById(id);
  const LS_PREFIX = "orch.wire.";   // localStorage key per connection id
  const GROUP_LABELS = {
    host:"Host & Interfaces", studio:"Studio Instruments", volca:"Volca Rack",
    mix:"Mixers & Sub-mixers", dj:"DJ Performance Rig", net:"Networking", out:"Output"
  };

  let MODEL = { devices: [], connections: [], auto_connected: [] };
  let AUTO = new Set();          // connection ids detected LIVE
  let DEVByKey = {};

  /* status for a connection id: "live" (auto, locked), "connected" or "off". */
  function statusFor(id){
    if(AUTO.has(id)) return "live";
    let saved = null;
    try { saved = localStorage.getItem(LS_PREFIX + id); } catch(e){}
    return saved === "1" ? "connected" : "off";
  }
  function sigColor(sig){ return getComputedStyle(document.documentElement)
      .getPropertyValue("--sig-" + sig.replace(/_/g,"-")).trim() || "var(--ink-2)"; }

  function devLabel(key){ const d = DEVByKey[key]; return d ? d.label : key; }
  function jackText(ep){ return ep.jack ? ` <span class="jk">${ep.jack}</span>` : ""; }

  /* ---------- FRONT: faceplate cards grouped into rack sections ---------- */
  function renderFront(){
    const groups = {};
    MODEL.devices.forEach(d => { (groups[d.group] = groups[d.group] || []).push(d); });
    const order = ["host","studio","volca","mix","dj","net","out"];
    let html = "";
    order.forEach(g => {
      const list = groups[g]; if(!list || !list.length) return;
      html += `<div class="rack-section"><h3>${GROUP_LABELS[g]||g} <span class="gt">&middot; ${list.length}</span></h3><div class="dev-row">`;
      list.forEach(d => {
        const dim = d.stage > ACTIVE_STAGE() ? " dim" : "";
        html += `<div class="dev-card${dim}">
            <div class="dstage">S${d.stage}</div>
            <div class="dn">${d.label}</div>
            <div class="dr">${d.role}</div>
          </div>`;
      });
      html += `</div></div>`;
    });
    $("rack").innerHTML = html;
  }

  /* The "active stage" for dimming = the highest stage that is fully connected
     (every cable in it live-or-connected), defaulting to at least Stage 1. */
  function ACTIVE_STAGE(){
    let active = 1;
    for(let st=1; st<=5; st++){
      const cables = MODEL.connections.filter(c => c.stage === st);
      if(cables.length && cables.every(c => statusFor(c.id) !== "off")) active = st;
      else break;
    }
    return active;
  }

  /* ---------- BACK: the patchbay, grouped by stage ---------- */
  function renderBack(){
    let html = "";
    for(let st=1; st<=5; st++){
      const cables = MODEL.connections.filter(c => c.stage === st);
      if(!cables.length) continue;
      const done = cables.filter(c => statusFor(c.id) !== "off").length;
      const allDone = done === cables.length;
      html += `<div class="stage-block"><h3>Stage ${st}
          <span class="stally${allDone?" done":""}"><b>${done}</b>/${cables.length} connected</span></h3>
          <div class="cables">`;
      cables.forEach(c => {
        const status = statusFor(c.id);
        const color = sigColor(c.signal);
        const locked = AUTO.has(c.id) ? " locked" : "";
        const badge = status === "live" ? "LIVE" : SIGNAL_LABELS[c.signal] || c.signal;
        html += `<div class="cable${locked}" data-id="${c.id}" data-status="${status}"
              style="color:${color}" title="${c.note||""}">
            <span class="ends">
              <span class="ep">${devLabel(c.from.device)}${jackText(c.from)}</span>
              <span class="ep"><span class="arrow">&darr;</span> ${devLabel(c.to.device)}${jackText(c.to)}</span>
            </span>
            <span class="wire"></span>
            <span class="badge">${badge}</span>
          </div>`;
      });
      html += `</div></div>`;
    }
    $("patch").innerHTML = html;
    // wire up manual toggles (live cables are locked / non-toggleable)
    $("patch").querySelectorAll(".cable:not(.locked)").forEach(el => {
      el.addEventListener("click", () => toggleCable(el.dataset.id));
    });
  }

  function toggleCable(id){
    if(AUTO.has(id)) return;                 // live cables are not manual
    const cur = statusFor(id) === "connected";
    try { localStorage.setItem(LS_PREFIX + id, cur ? "0" : "1"); } catch(e){}
    renderBack();                            // re-tally this stage
    renderTally();
    renderFront();                           // dimming may have changed
  }

  /* ---------- legend (signal colours + status key) ---------- */
  function renderLegend(){
    const sigs = [...new Set(MODEL.connections.map(c => c.signal))];
    let html = "";
    sigs.forEach(sig => {
      html += `<span class="lg"><span class="sw" style="background:${sigColor(sig)}"></span>${SIGNAL_LABELS[sig]||sig}</span>`;
    });
    html += `<span class="stat-key">
        <span class="sk"><span class="ln live"></span>Live</span>
        <span class="sk"><span class="ln connected"></span>Connected</span>
        <span class="sk"><span class="ln off"></span>Pending</span>
      </span>`;
    $("legend").innerHTML = html;
  }

  /* ---------- overall tally ---------- */
  function renderTally(){
    const total = MODEL.connections.length;
    let connected = 0, live = 0;
    MODEL.connections.forEach(c => {
      const st = statusFor(c.id);
      if(st === "live"){ live++; connected++; }
      else if(st === "connected"){ connected++; }
    });
    $("overall-tally").innerHTML =
      `<b>${connected}</b>/${total} cables &middot; <span class="live">${live} live</span>`;
  }

  /* ---------- flip control ---------- */
  let flipped = false;
  function applyFlip(){
    $("flip-stage").classList.toggle("flipped", flipped);
    // The button names the face you'll flip TO (front shows -> PATCHBAY).
    $("face-name").textContent = flipped ? "FACEPLATES" : "PATCHBAY";
  }
  $("flip-btn").addEventListener("click", () => { flipped = !flipped; applyFlip(); });

  function renderAll(){
    DEVByKey = {}; MODEL.devices.forEach(d => DEVByKey[d.key] = d);
    renderLegend(); renderFront(); renderBack(); renderTally();
  }

  /* ---------- load the model ---------- */
  fetch("/wiring.json").then(r => r.json()).then(data => {
    MODEL = data;
    AUTO = new Set(data.auto_connected || []);
    renderAll();
  }).catch(e => {
    $("patch").innerHTML = '<div class="stage-block"><h3>could not load /wiring.json</h3></div>';
  });
</script>
</body>
</html>
"""
    )


# The wiring pages, one per skin (same registry shape as SKINS).
WIRING_PAGES: dict[str, str] = {name: _wiring_page(name) for name in ("hud", "console")}


# The skin registry the server picks from. DEFAULT_SKIN re-exported from config so
# there is ONE default-skin name across the codebase (config validates ORCH_SKIN
# against config.SKINS; the values live here). Keep these keys == config.SKINS.
SKINS: dict[str, str] = {
    "hud": _HUD_PAGE,
    "console": _CONSOLE_PAGE,
}

__all__ = ["SKINS", "DEFAULT_SKIN", "WIRING_PAGES"]
