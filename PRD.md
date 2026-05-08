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
- **No tests at Stage 1.** The loop is live-hardware-dependent and unit tests for MIDI senders are mostly busywork. Revisit when reliability becomes a real concern.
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
- Same `ANTHROPIC_API_KEY` auth as function shape. Claude.ai subscription OAuth is **not** available for Agent SDK products — that path is reserved for Claude Code itself. Per Anthropic's partner docs, products built on the Agent SDK "may not offer claude.ai login." Agent shape therefore costs more API credits per cycle than function shape (multi-turn reasoning + subagent spawns), not free-from-subscription. Budget accordingly.
- Less predictable per cycle, capable of richer behavior.

**Triggers for switching to agent shape:**
- Setlist awareness — the AI knows it's playing a planned 60-minute set with an arc, not just reacting bar-to-bar.
- K-Board listening history actually informs decisions ("user has been holding sustained low chords for 32 bars — deep mood, build slowly"). Requires reasoning over a rolling window, not a snapshot.
- Planning ahead beyond the current 8 bars ("we're 16 bars into a drop, breakdown in 8 bars — plan the transition").
- Conductor mode on the K-Board firing complex multi-tool gestures from a single keypress.

**Default**: function shape until at least one trigger hits. The Agent SDK adds ceremony when the loop is single-shot. Don't pre-build the agent shape; re-evaluate the fork at Stage 2 with concrete need.

## Software organization: three parallel tracks

The 5-stage *hardware* roadmap maps to **3 parallel software tracks** for implementation. Tracks are picked by protocol and abstraction level, not by gear count:

- **Track A — `tracks/studio/`** — Stages 1+2+3 (Force, MPC, Sequentials, Volcas). Shared MIDI orchestration core, function shape, fast cycles. Stages 1–3 share enough core code to develop together.
- **Track B — `tracks/sequencer/`** — Stage 4 (Toraiz Squid). AI thinks in *patterns*, not notes. SysEx pattern dumps. Likely agent shape. Fully separable from Track A.
- **Track C — `tracks/dj/`** — Stage 5 (CDJs, DJM-A9, DJS-1000). Pro DJ Link / Ethernet protocol. Event-driven, not bar-locked. Fully separable.

A shared `core/` package holds the bar clock, `SessionState`, `MusicAgent`, tool primitives, and the LLM provider abstraction. Build `core/` first, then spawn parallel track work — otherwise three subagents will write three slightly-different `BarClock`s.

Software prototyping does not require physical wiring. Squid SysEx can be written to a file and validated; Pro DJ Link has a packet replayer. Tracks B and C can be prototyped in parallel with Track A.

## Dev-time vs runtime orchestration

Two systems share a coordinator-and-workers pattern but **not source code**:

- **Dev-time orchestration: use Claude Code as-is.** Opus 4.7 drives the work, spawns subagents in worktrees for parallel builds. No separate "dev orchestrator" Python program — Claude Code already provides Task tool, worktree isolation, git integration.
- **Music orchestration runtime: a separate Python program built on Claude Agent SDK.** Same coordinator+worker pattern, but with hardware I/O (MIDI/CV/SysEx), bar-locked deadlines, fallback paths.

The reuse is in **design vocabulary**, not source. Both systems speak coordinator/worker/tool/state primitives, named consistently across docs and code. A dev agent reading runtime code recognizes the structure; a runtime debugger uses the same words a dev agent uses.

## Roadmap

Five hardware stages, each tied to software changes. Full detail in `software-stack-and-starter.md`.

| Stage | Track | Hardware adds | Software adds |
|---|---|---|---|
| 1 | A — studio | Force, Pro 3, K-Board | Single-file orchestrator, function shape, 3 tools |
| 2 | A — studio | MPC, Pro 2, Prophet-6, Mackie, mioXM | Module split, `aalink`, more tools, voice assignment |
| 3 | A — studio | 9 Volcas, SQ-1 | `play_volca` tool, texture-palette concept |
| 4 | B — sequencer | Toraiz Squid | SysEx pattern writes, AI thinks in patterns not notes |
| 5 | C — dj | CDJs, DJM-A9, DJS-1000 | Pro DJ Link listener, DJ tools, full live rig |

## Open questions

- **K-Board input modes at Stage 1.** Software-stack doc names three (performance, listening, conductor) but Stage 1 starter doesn't implement any of them. Decide which to build first and when.
- **How to evaluate "musically sensible."** Right now it's vibes. Do I need a concrete eval — recorded sessions, A/B listening, anything quantifiable? Probably not at Stage 1, flag for Stage 2.
- **Failure modes during a live set.** API call times out mid-set: currently the loop skips one cycle and continues. Good enough, or do I want a fallback (random mode? cached prior decision? local LLM)? Provider abstraction makes the local-LLM fallback more tractable.
- **Persistence between sessions.** Should the orchestrator remember what it did last set, what worked, what didn't? Out of scope at Stage 1; revisit if interesting.
- **Provider streaming.** Should `Provider.decide()` support streaming Claude responses (matters for agent shape, Track B), or just request → action list (Track A)? Decide at `core/` design.
- **Worktree branching strategy.** Track worktrees off `main` directly, or off a `refactor/core` branch merged once `core/` stabilizes? Latter is safer, slower.
- **UI scope for v0.** Performance dashboard only, or include dev-orchestrator UI (live agent monitoring, worktree diffs)? Performance UI is on the critical path; dev UI is bonus.
- **Local model commitment.** MLX on Mac Studio actively planned, or aspirational? Gates how much `core/llm/mlx.py` to implement now.

## Cross-doc dependencies

The three docs serve different purposes and need to stay in sync:

- **`wiring-and-setup-guide.md`** describes the studio (cabling, channel allocation, sync networks). Update when hardware is added/removed/rewired.
- **`software-stack-and-starter.md`** describes the system (architecture, stack choices, stage-by-stage software roadmap). Update when the architectural shape changes (function vs agent, single-file vs modules, swapping a library).
- **This PRD** describes the intent (what we're building, why, success criteria, the function-vs-agent fork). Update when goals, scope, success criteria, or who this is for changes.

When in doubt: wiring guide = studio, software-stack = system, PRD = intent.
