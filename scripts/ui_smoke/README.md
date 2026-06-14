# Dashboard UI smoke test

A standalone, end-to-end browser smoke test for the web dashboard (B62). It is
**not** part of `pytest` — it drives a REAL chromium against a REAL uvicorn
server, so it lives here and runs on demand with ephemeral dependencies.

It does NOT touch MIDI, Anthropic, or the AI loop. `run_dashboard.py` imports
only the dependency-free / import-guarded modules (`orchestrator.state` and
`orchestrator.web`), seeds a realistic `SessionState`, and serves the FastAPI
app on `127.0.0.1:8791` with a tiny background thread that mimics `loop_ai` by
draining `/intent` overrides into the live state.

`test_dashboard_playwright.py` then:

- waits for the server, asserts the seeded `/state.json`,
- loads the page in chromium and checks the dashboard renders the seeded state,
- forces a different section + energy and toggles mute via `/intent`,
- asserts the change is reflected in both `/state.json` and the live (SSE) DOM,
- writes before/after screenshots to `artifacts/` and tails `artifacts/server.log`.

The `artifacts/` directory (screenshots + `server.log`) is regenerable and
git-ignored — do not commit it.

## Run it

The test uses only ephemeral `uv` deps and does NOT mutate the repo's
dependencies. Install the chromium browser once, then run the test:

```sh
# one-time: install the chromium browser playwright drives
uv run --with playwright --with uvicorn --with fastapi --with python-multipart --with httpx playwright install chromium

# run the smoke test (exits non-zero on any failed assertion)
uv run --with playwright --with uvicorn --with fastapi --with python-multipart --with httpx python scripts/ui_smoke/test_dashboard_playwright.py
```
