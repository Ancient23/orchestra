"""Playwright browser smoke test for the AI Music Orchestrator dashboard.

Drives a REAL chromium against a REAL uvicorn server (run_dashboard.py) on
127.0.0.1:8791. Verifies the dashboard renders the seeded state, then exercises
human overrides (force a different section + energy, toggle mute) and asserts
the change is reflected both in GET /state.json and in the live-updating DOM.

The override buttons POST via htmx loaded from a CDN (unpkg). For a hermetic /
network-independent test we drive the section/energy/mute intents via the
page's APIRequestContext (page.request.post) — identical server logic to a
click — and then assert the SSE-driven DOM live region updates. We ALSO try a
real button click (best-effort, htmx) and note whether it worked.

Run via uv with ephemeral deps (does NOT mutate repo deps):

    uv run --with playwright --with uvicorn --with fastapi \
        --with python-multipart --with httpx \
        python scripts/ui_smoke/test_dashboard_playwright.py

Exits non-zero on any failed assertion. Always tears down browser + server.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

HOST = "127.0.0.1"
PORT = 8791
BASE = f"http://{HOST}:{PORT}"

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
LAUNCHER = HERE / "run_dashboard.py"
ARTIFACTS = HERE / "artifacts"
SHOT_INITIAL = ARTIFACTS / "01_dashboard_initial.png"
SHOT_AFTER = ARTIFACTS / "02_dashboard_after_override.png"

# Seeded state (must match run_dashboard.build_control()).
SEED_BPM = "124.0"
SEED_SECTION = "verse"
SEED_ENERGY = "low"
# Overrides we will force (deliberately DIFFERENT from the seed).
NEW_SECTION = "drop"
NEW_ENERGY = "high"

# (name, passed) accumulated for the final report.
_results: list[tuple[str, bool, str]] = []


def record(name: str, passed: bool, detail: str = "") -> None:
    _results.append((name, passed, detail))
    status = "PASS" if passed else "FAIL"
    line = f"[{status}] {name}"
    if detail:
        line += f" -- {detail}"
    print(line, flush=True)


def check(name: str, cond: bool, detail: str = "") -> bool:
    record(name, bool(cond), detail)
    return bool(cond)


def wait_for_server(proc: subprocess.Popen, timeout_s: float = 20.0) -> bool:
    """Poll GET /state.json until it returns 200 (server up)."""
    deadline = time.time() + timeout_s
    last_err = ""
    while time.time() < deadline:
        if proc.poll() is not None:
            return False  # subprocess died
        try:
            with urllib.request.urlopen(f"{BASE}/state.json", timeout=1.5) as r:
                if r.status == 200:
                    return True
        except Exception as e:  # noqa: BLE001 - connection refused while booting
            last_err = repr(e)
        time.sleep(0.25)
    print(f"[wait_for_server] timed out; last error: {last_err}", flush=True)
    return False


def fetch_state() -> dict:
    with urllib.request.urlopen(f"{BASE}/state.json", timeout=3) as r:
        return json.loads(r.read().decode())


def main() -> int:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)

    server_log_path = ARTIFACTS / "server.log"
    server_log = open(server_log_path, "w")

    env = dict(os.environ)
    # Ensure the repo root is importable so `orchestrator` resolves.
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")

    proc = subprocess.Popen(
        [sys.executable, str(LAUNCHER)],
        cwd=str(REPO_ROOT),
        stdout=server_log,
        stderr=subprocess.STDOUT,
        env=env,
    )

    browser = None
    pw = None
    ok = True
    try:
        if not check(
            "server_started",
            wait_for_server(proc),
            f"GET {BASE}/state.json returned 200 within timeout",
        ):
            return 1

        # Sanity: seeded snapshot before any UI action.
        seed = fetch_state()
        check(
            "seed_state_json",
            seed.get("section") == SEED_SECTION
            and seed.get("energy") == SEED_ENERGY
            and abs(float(seed.get("bpm", 0)) - 124.0) < 0.01
            and seed.get("muted") is False,
            f"section={seed.get('section')} energy={seed.get('energy')} "
            f"bpm={seed.get('bpm')} muted={seed.get('muted')}",
        )

        pw = sync_playwright().start()
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()

        console_errs: list[str] = []
        page.on(
            "console",
            lambda m: console_errs.append(m.text) if m.type == "error" else None,
        )

        page.goto(BASE + "/", wait_until="domcontentloaded", timeout=15000)

        # --- (c) dashboard rendered: heading + seeded state in DOM ---------
        check(
            "page_title",
            page.title() == "AI Music Orchestrator",
            f"title={page.title()!r}",
        )
        # The Performance HUD brands with a wordmark (ORCHESTRA + tagline)
        # instead of a plain <h1>; assert the brand text is present.
        check(
            "heading_present",
            "ORCHESTRA" in page.locator(".brand").inner_text().upper(),
            page.locator(".brand").inner_text(),
        )

        # The HUD is populated by the first SSE frame (EventSource /state). The
        # #section / #energy live regions render the value UPPERCASED (it's a
        # stage readout), so match case-insensitively. Wait for the live region
        # to reflect the seeded values.
        try:
            expect(page.locator("#section")).to_have_text(
                re.compile(SEED_SECTION, re.I), timeout=6000
            )
            expect(page.locator("#energy")).to_have_text(
                re.compile(SEED_ENERGY, re.I), timeout=6000
            )
            expect(page.locator("#bpm")).to_have_text(SEED_BPM, timeout=6000)
            seeded_dom = True
            detail = (
                f"section={page.locator('#section').inner_text()} "
                f"energy={page.locator('#energy').inner_text()} "
                f"bpm={page.locator('#bpm').inner_text()}"
            )
        except Exception as e:  # noqa: BLE001
            seeded_dom = False
            detail = f"DOM did not reflect seeded state: {e!r}"
        check("seed_state_dom", seeded_dom, detail)

        # raw region should have left the 'connecting…' placeholder.
        raw_text = page.locator("#raw").inner_text()
        check(
            "sse_live_region_active",
            "connecting" not in raw_text and SEED_SECTION in raw_text,
            f"#raw starts: {raw_text[:60]!r}",
        )

        # --- (d) screenshot initial -----------------------------------------
        page.screenshot(path=str(SHOT_INITIAL), full_page=True)
        check(
            "screenshot_initial_written",
            SHOT_INITIAL.exists() and SHOT_INITIAL.stat().st_size > 0,
            f"{SHOT_INITIAL} ({SHOT_INITIAL.stat().st_size if SHOT_INITIAL.exists() else 0} bytes)",
        )

        # --- (e) exercise overrides -----------------------------------------
        # Primary path (hermetic, no CDN dependency): drive intents via the
        # page's APIRequestContext. Same server logic as a button click.
        r_sec = page.request.post(
            BASE + "/intent", form={"kind": "section", "value": NEW_SECTION}
        )
        check(
            "intent_section_post_ok",
            r_sec.ok and r_sec.json().get("applied", {}).get("value") == NEW_SECTION,
            f"status={r_sec.status} body={r_sec.text()[:120]}",
        )
        r_en = page.request.post(
            BASE + "/intent", form={"kind": "energy", "value": NEW_ENERGY}
        )
        check(
            "intent_energy_post_ok",
            r_en.ok and r_en.json().get("applied", {}).get("value") == NEW_ENERGY,
            f"status={r_en.status} body={r_en.text()[:120]}",
        )
        r_mute = page.request.post(BASE + "/intent", form={"kind": "mute"})
        check(
            "intent_mute_post_ok",
            r_mute.ok and r_mute.json().get("muted") is True,
            f"status={r_mute.status} body={r_mute.text()[:120]}",
        )

        # Best-effort: also try a REAL button click (htmx). This needs the CDN
        # htmx to have loaded; we don't fail the suite if the network is absent,
        # but we report it. We click the 'breakdown' section button (a third
        # value) so a working click is distinguishable from the API posts.
        htmx_loaded = page.evaluate("() => typeof window.htmx !== 'undefined'")
        click_worked = False
        click_detail = f"htmx_loaded={htmx_loaded}"
        if htmx_loaded:
            try:
                page.get_by_role("button", name="breakdown").click(timeout=3000)
                # drainer applies within ~0.2s; allow the queue to flush.
                deadline = time.time() + 3.0
                while time.time() < deadline:
                    if fetch_state().get("section") == "breakdown":
                        click_worked = True
                        break
                    time.sleep(0.1)
                click_detail = f"htmx click -> section=breakdown applied={click_worked}"
                if click_worked:
                    # Re-assert our intended NEW_SECTION via API so the final
                    # screenshot/assertions are deterministic ('drop').
                    page.request.post(
                        BASE + "/intent",
                        form={"kind": "section", "value": NEW_SECTION},
                    )
            except Exception as e:  # noqa: BLE001
                click_detail = f"htmx click raised: {e!r}"
        # This is informational (not a hard gate): record but always 'passed'
        # as long as either htmx click worked OR the API path is what we rely on.
        record(
            "button_click_htmx_best_effort",
            True,
            click_detail
            + (" (API path is the asserted path)" if not click_worked else ""),
        )

        # --- (f) assert change reflected: /state.json -----------------------
        # Give the drainer time to apply section/energy (mute is immediate).
        deadline = time.time() + 4.0
        applied = {}
        while time.time() < deadline:
            applied = fetch_state()
            if (
                applied.get("section") == NEW_SECTION
                and applied.get("energy") == NEW_ENERGY
                and applied.get("muted") is True
            ):
                break
            time.sleep(0.15)
        check(
            "override_reflected_state_json",
            applied.get("section") == NEW_SECTION
            and applied.get("energy") == NEW_ENERGY
            and applied.get("muted") is True,
            f"section={applied.get('section')} energy={applied.get('energy')} "
            f"muted={applied.get('muted')}",
        )

        # --- (f) assert change reflected: live DOM (next SSE tick ~1s) ------
        try:
            expect(page.locator("#section")).to_have_text(
                re.compile(NEW_SECTION, re.I), timeout=5000
            )
            expect(page.locator("#energy")).to_have_text(
                re.compile(NEW_ENERGY, re.I), timeout=5000
            )
            dom_override_ok = True
            dom_detail = (
                f"section={page.locator('#section').inner_text()} "
                f"energy={page.locator('#energy').inner_text()}"
            )
        except Exception as e:  # noqa: BLE001
            dom_override_ok = False
            dom_detail = f"{e!r}"
        check("override_reflected_dom", dom_override_ok, dom_detail)

        # Mute should flip the body attribute + show the banner via SSE render.
        try:
            expect(page.locator("body")).to_have_attribute(
                "data-muted", "true", timeout=5000
            )
            expect(page.locator("#muted-banner")).to_have_class(
                re.compile(r"\bon\b"), timeout=5000
            )
            mute_dom_ok = True
            mute_detail = "body[data-muted]=true and #muted-banner has class 'on'"
        except Exception as e:  # noqa: BLE001
            mute_dom_ok = False
            mute_detail = f"{e!r}"
        check("mute_reflected_dom", mute_dom_ok, mute_detail)

        # --- (g) screenshot after override ----------------------------------
        page.screenshot(path=str(SHOT_AFTER), full_page=True)
        check(
            "screenshot_after_written",
            SHOT_AFTER.exists() and SHOT_AFTER.stat().st_size > 0,
            f"{SHOT_AFTER} ({SHOT_AFTER.stat().st_size if SHOT_AFTER.exists() else 0} bytes)",
        )

        # Bad-value intent should 400 (cheap negative test).
        r_bad = page.request.post(
            BASE + "/intent", form={"kind": "section", "value": "nope"}
        )
        check(
            "bad_intent_400",
            r_bad.status == 400,
            f"status={r_bad.status} body={r_bad.text()[:120]}",
        )

    except Exception as e:  # noqa: BLE001 - top-level guard so teardown runs
        ok = False
        record("test_harness_exception", False, repr(e))
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if pw is not None:
                pw.stop()
        except Exception:  # noqa: BLE001
            pass
        # Tear down server.
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        server_log.flush()
        server_log.close()

    # --- final report --------------------------------------------------------
    failures = [n for (n, p, _d) in _results if not p]
    print("\n==== SUMMARY ====", flush=True)
    for name, passed, detail in _results:
        print(
            f"  {'PASS' if passed else 'FAIL'}  {name}"
            + (f"  ({detail})" if detail else ""),
            flush=True,
        )
    print(
        f"==== {len(_results) - len(failures)}/{len(_results)} assertions passed ====",
        flush=True,
    )

    # Tail of server log for visibility.
    try:
        tail = server_log_path.read_text().strip().splitlines()[-15:]
        print("\n---- server.log (tail) ----", flush=True)
        print("\n".join(tail), flush=True)
    except Exception:  # noqa: BLE001
        pass

    return 0 if (ok and not failures) else 1


if __name__ == "__main__":
    sys.exit(main())
