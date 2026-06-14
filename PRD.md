# AI Music Orchestrator — PRD

## What this is

A Python orchestrator that turns Claude into the musical brain of a hardware studio. Every 8 bars of a live set, the orchestrator sends current session state to Claude and gets back actions — clip launches, track stops, parameter changes, section transitions — which it translates into MIDI/CV commands to drive hardware: an Akai Force, Sequential synths, eventually MPC, Volcas, Toraiz Squid, and a full Pro DJ Link rig.

This document captures the product intent. For hardware wiring see [wiring-and-setup-guide.md](wiring-and-setup-guide.md). For technical architecture and stage roadmap see [software-stack-and-starter.md](software-stack-and-starter.md).

## Who it's for

Me. One person, one studio. An experiment to find out whether AI-driven hardware orchestration produces musically interesting results in live performance, and to develop the system that lets it do so. Multi-user, multi-studio, anyone-else's-rig support, and productization are explicitly out of scope until the core loop works for me.

## Goals

1. **Prove the loop end-to-end at Stage 1.** Mac + Force + Pro 3 + K-Board, one Python file, Claude making decisions every 8 bars, MIDI flowing, audio coming out of monitors. If the loop doesn't work in this minimal config, no amount of additional gear will fix it.
2. **Build incrementally through five hardware stages.** Each stage adds capability without breaking the previous one. The orchestrator is co-designed with the gear it controls.
3. **AI makes musically coherent decisions, not random ones.** Restraint matters. A good live set spends 4–8 bars in a state before changing. Silence is a tool. The agent's tool definitions and system prompt encode this taste.
4. **The system is debuggable and inspectable.** Single source of truth for session state. Direct SDK calls, no framework abstractions until I need them. Print logs by default. When something goes wrong I should be able to see what state Claude was looking at when it made the decision.

## Non-goals

- **No multi-user, multi-studio, productization.** This is mine.
- **No web UI yet.** CLI first. Add a UI when state visualization actually matters in performance.
- **No Ableton Live in the loop.** Pure-hardware orchestration is the cleaner architecture.
- **No agent framework abstractions** (LangChain/LangGraph) at any stage. Anthropic Agent SDK is on the table later — see "function vs agent" below — but only if its specific shape pays off, not as ceremony.
- **Tests are scoped to the I/O seam, not live hardware.** Originally Stage 1 had no tests (live-hardware-dependent; unit-testing MIDI senders felt like busywork). That's been revised: MIDI/CV/Link and the Anthropic client sit behind injectable backends, so a `FakeMidiBackend` + fake client let us assert on the exact bytes/requests with no gear and no paid API calls. This is the verification mechanism the autonomous implementation loop (`docs/roadmap/`) relies on. We still don't test live-hardware behavior in CI — that lives in the studio hardware-verification checklist.
- **No local LLM at Stage 1–3.** Cloud Claude is the brain. Local models earn their keep at Stage 4–5 for specific tasks (pattern generation, audio analysis).

## Success criteria

**Stage 1** — orchestrator at minimum viable scope:
- `list-ports` shows the Force.
- `random` mode fires clips on bar boundaries for 30+ minutes without crashing or timing drift.
- `ai` mode makes musically sensible decisions every 8 bars for a 30-minute session: builds and releases energy, doesn't fire 8 things at once, uses stops as much as launches, transitions sections coherently.
- Pro 3 receives CV from Force and produces audible notes that track the Force's pitch output.

**Stage 2** — multi-source studio:
- All three Link-capable devices (Mac, Force, MPC) agree on tempo within ±0.1 BPM.
- AI orchestrates across voices in a single decision cycle: e.g., "Pro 3 plays the bassline while Prophet-6 holds the chord pad."
- Mackie sums the studio cleanly, no obvious phase or level issues.

**Stage 3+** — per-stage criteria added as we get there. See roadmap below.

**Cross-stage** — AI decision cycle (state → Claude → actions → MIDI) completes in under 800ms p95 in function shape, or under ~10s in agent shape, leaving room within an 8-bar window at typical tempos.

## Key architectural decision: function shape vs agent shape

This is the most important live decision and it shapes everything downstream. Both are valid; they're different products musically.

**Function shape** — what Stage 1 code does:
- One `client.messages.create` call per 8-bar cycle, fixed tool set, returns 1–3 actions, executor runs them.
- ~800ms latency. A few cents per cycle at Opus pricing with prompt caching; well under a dollar an hour.
- API-key auth via `ANTHROPIC_API_KEY`.
- Predictable, debuggable, simple. Claude is a function the script calls.

**Agent shape** — opt in later if triggers hit:
- Each 8-bar cycle triggers a Claude Agent SDK session.
- Inside the cycle: Claude can read files (setlist, song structure), query state via tools, reason in steps, plan ahead, then emit actions.
- Higher latency budget per cycle (~3–10s) — still fits a 15s window at 124 BPM.
- Can ride on Claude.ai subscription OAuth (no per-call API billing, but coupled to subscription rate limits).
- Less predictable per cycle, capable of richer behavior.

**Triggers for switching to agent shape:**
- Setlist awareness — the AI knows it's playing a planned 60-minute set with an arc, not just reacting bar-to-bar.
- K-Board listening history actually informs decisions ("user has been holding sustained low chords for 32 bars — deep mood, build slowly"). Requires reasoning over a rolling window, not a snapshot.
- Planning ahead beyond the current 8 bars ("we're 16 bars into a drop, breakdown in 8 bars — plan the transition").
- Conductor mode on the K-Board firing complex multi-tool gestures from a single keypress.

**Default**: function shape until at least one trigger hits. The Agent SDK adds ceremony when the loop is single-shot. Don't pre-build the agent shape; re-evaluate the fork at Stage 2 with concrete need.

## Roadmap

Five hardware stages, each tied to software changes. Full detail in `software-stack-and-starter.md`.

| Stage | Hardware adds | Software adds |
|---|---|---|
| 1 | Force, Pro 3, K-Board | Single-file orchestrator, function shape, 3 tools |
| 2 | MPC, Pro 2, Prophet-6, Mackie, mioXM | Module split, aalink, more tools, voice assignment |
| 3 | 9 Volcas, SQ-1 | `play_volca` tool, texture-palette concept |
| 4 | Toraiz Squid | Squid controller over documented MIDI (transport + mute/unmute + pattern-select); AI *arranges* pre-loaded patterns, not notes |
| 5 | CDJs, DJM-A9, DJS-1000 | Pro DJ Link listener, DJ tools, full live rig |

## Open questions

- **K-Board input modes at Stage 1.** ~~Software-stack doc names three (performance, listening, conductor) but Stage 1 starter doesn't implement any of them. Decide which to build first and when.~~ **Resolved:** listening mode shipped first; performance mode (notes routed to an AI-selected target synth) shipped next; conductor mode deferred to Stage 2.
- **How to evaluate "musically sensible."** Right now it's vibes. Do I need a concrete eval — recorded sessions, A/B listening, anything quantifiable? Probably not at Stage 1, flag for Stage 2.
- **Failure modes during a live set.** API call times out mid-set: currently the loop skips one cycle and continues. Good enough, or do I want a fallback (random mode? cached prior decision? local LLM at Stage 5)?
- **Persistence between sessions.** Should the orchestrator remember what it did last set, what worked, what didn't? Out of scope at Stage 1; revisit if interesting.
- **Squid integration shape at Stage 4.** ~~AI writes patterns to the Squid via SysEx.~~ **Resolved:** research (against the 177-page Operating Instructions + the v1.10 firmware addendum) found **no public Squid SysEx pattern-dump format** — the SQUID exposes only documented MIDI transport/clock + Note-record + front-panel mute/pattern-select to an external host. Stage 4 is reshaped: the AI *arranges* pre-loaded Squid patterns (transport, mute/unmute, pattern-select) rather than serializing note patterns. Offline SMF import via the closed SQUID Manager app is a possible future between-sets path, out of scope for the live loop.

## Cross-doc dependencies

The three docs serve different purposes and need to stay in sync:

- **`wiring-and-setup-guide.md`** describes the studio (cabling, channel allocation, sync networks). Update when hardware is added/removed/rewired.
- **`software-stack-and-starter.md`** describes the system (architecture, stack choices, stage-by-stage software roadmap). Update when the architectural shape changes (function vs agent, single-file vs modules, swapping a library).
- **This PRD** describes the intent (what we're building, why, success criteria, the function-vs-agent fork). Update when goals, scope, success criteria, or who this is for changes.

When in doubt: wiring guide = studio, software-stack = system, PRD = intent.
