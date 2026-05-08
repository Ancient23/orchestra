# orchestra — Architecture Spec

> Status: research + spec only. No implementation lands until Filip reviews.
> Companion to `PRD.md` (intent), `software-stack-and-starter.md` (system),
> `wiring-and-setup-guide.md` (studio), `orchestrator.py` (Stage 1 reference).

---

## 1. Executive summary

This spec freezes the public API for `core/`, the runtime coordinator design
on Claude Agent SDK, and the per-track entry-point contracts for the three
software tracks (`tracks/studio`, `tracks/sequencer`, `tracks/dj`). The shape
is the same one `software-stack-and-starter.md` sketched, but the contracts
here are concrete enough to build against in parallel worktrees without
three subagents inventing three slightly-different `BarClock`s.

The key change from `orchestrator.py` is *factoring*, not behaviour. Today
the script glues together a manual `BarClock`, a hand-written `MusicAgent`
that calls `AsyncAnthropic.messages.create` directly, a `ForceController`
with hardcoded MIDI conventions, and a `SessionState` dataclass — all in one
file. The spec extracts those into `core/` with a `Provider` interface in
front of the LLM call, replaces the manual clock with `aalink` from Stage 2
onward, and routes the runtime decision loop through Claude Agent SDK so the
Stage-4 sequencer (Track B) and the future agent-shape upgrades on Track A
can use coordinator/subagent and tool-restriction primitives without code
rewrites. The legacy `orchestrator.py` keeps working throughout — it stays
the Stage 1 regression check, importing from `core/` once the extract is
done but never dropping any of its three CLI commands.

---

## 2. `core/` API surface

The shared package. Every track imports from here. Build it first, freeze
the public API early, then spawn parallel track work.

### 2.1 `core/clock.py` — bar/beat clock

Two implementations behind one protocol. `ManualClock` is the Stage 1
fallback (works without Link peers). `LinkClock` is Stage 2+, uses `aalink`,
and is preferred whenever the `aalink` extra is installed and at least one
Link peer (Force, MPC) is on the network.

```python
# core/clock.py
from typing import Protocol, runtime_checkable, Callable
from dataclasses import dataclass

@runtime_checkable
class Clock(Protocol):
    bpm: float
    beats_per_bar: int

    @property
    def beat(self) -> float: ...
    @property
    def bar(self) -> float: ...
    @property
    def phase(self) -> float:
        """Current position within the bar in [0, beats_per_bar)."""
        ...

    async def sync(self, quantum_bars: int = 1) -> None:
        """Wake at the next quantum_bars boundary."""
        ...

    def on_tempo_change(self, callback: Callable[[float], None]) -> None:
        """Register callback fired when external tempo changes (Link only;
        no-op on ManualClock)."""
        ...


class ManualClock:
    """Monotonic-time clock. Stage 1 default. No external sync."""
    def __init__(self, bpm: float = 124.0, beats_per_bar: int = 4) -> None: ...


class LinkClock:
    """aalink-backed clock. Stage 2+. Joins an Ableton Link session."""
    def __init__(
        self,
        bpm: float = 124.0,
        beats_per_bar: int = 4,
        *,
        loop: "asyncio.AbstractEventLoop | None" = None,
    ) -> None: ...

    @property
    def num_peers(self) -> int: ...
```

Notes:

- `aalink.Link` exposes `.beat`, `.phase`, `.time`, `.tempo`, `.quantum`,
  and `.sync(n, offset=...)` returning a `Future` that resolves on the
  next nth beat. `LinkClock` wraps these; it does **not** expose the raw
  `Link` object, so swapping libraries later is local.
- `phase` is in beat units (0 ≤ phase < beats_per_bar) — derived from
  `aalink.phase` on `LinkClock`, computed locally on `ManualClock`.
- Tests must verify `quantum_bars=8` syncs land on the same Link timeline
  beat as the Force's bar 8 (i.e. set Link `quantum` to `beats_per_bar`).
- Dependencies: `asyncio`, `aalink` (optional extra, gated import).

### 2.2 `core/state.py` — session state + extension protocol

```python
# core/state.py
from dataclasses import dataclass, field, asdict
from typing import Protocol, Any
import json, time

@dataclass
class SessionState:
    bpm: float
    bar: int
    bars_since_change: int
    section: str = "intro"           # enum-ish; see TOOLS.set_section
    energy: str = "low"              # "low" | "medium" | "high"
    active_clips: list[tuple[int, int]] = field(default_factory=list)  # [(track, scene)]
    last_actions: list[dict] = field(default_factory=list)             # last 5
    started_at: float = field(default_factory=time.monotonic)

    # Track-specific extensions live in this bag. Each track owns its own
    # key namespace: state.extensions["studio"], state.extensions["dj"].
    extensions: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, default=str)

    def record_action(self, tool: str, inp: dict, max_history: int = 5) -> None:
        self.last_actions.append({"tool": tool, "input": inp})
        self.last_actions = self.last_actions[-max_history:]


class StateExtension(Protocol):
    """A track's contribution to SessionState. Tracks register one extension
    each. The extension owns reading/writing under its key in
    state.extensions[<key>]."""
    key: str  # e.g. "studio" | "sequencer" | "dj"

    def initial(self) -> dict[str, Any]:
        """Initial value for state.extensions[self.key]."""
        ...

    def snapshot(self, state: SessionState) -> dict[str, Any]:
        """Optionally enrich state.extensions[self.key] just before
        Provider.decide() is called (e.g. read latest CDJ BPM)."""
        ...
```

Why the extensions bag instead of subclassing: the runtime composes one
`SessionState` across all active tracks (Stage 5 is studio + dj
simultaneously). Subclasses don't compose; a flat extensions dict does.

Concrete contents per track (frozen now to prevent drift):

| Track | `extensions[key]` shape |
|---|---|
| `"studio"` | `{"voices": {...}, "active_clips": [...], "kboard_recent": [...]}` |
| `"sequencer"` | `{"squid_patterns": {track: [16-step grid]}, "muted_tracks": [...]}` |
| `"dj"` | `{"cdj_a": {bpm, beat, track}, "cdj_b": {...}, "crossfader": float, "djm_filters": {...}}` |

Top-level fields (`section`, `energy`, etc.) stay shared across tracks
because they describe the *set*, not a track.

Dependencies: stdlib only.

### 2.3 `core/llm/base.py` — provider interface

```python
# core/llm/base.py
from typing import Protocol, AsyncIterator, Literal, TypedDict, Any

class Action(TypedDict):
    tool: str
    input: dict[str, Any]

class DecisionRequest(TypedDict):
    state_json: str             # SessionState.to_json()
    system_prompt: str
    tools: list[dict]           # JSONSchema tool defs
    max_tokens: int             # default 1024
    deadline_ms: int            # provider should abort if exceeded
    cache_breakpoint: str | None  # for prompt caching; usually system prompt hash

class Provider(Protocol):
    name: Literal["claude", "mlx"]

    async def decide(self, req: DecisionRequest) -> list[Action]:
        """One-shot. Function shape. Used by Track A (studio)."""
        ...

    async def decide_stream(self, req: DecisionRequest) -> AsyncIterator[Action]:
        """Streaming. Yields actions as they're decoded. Used by Track B
        (sequencer) where pattern-generation can take seconds and we want
        to start dispatching early actions while later ones are still
        being produced. Optional — providers may raise NotImplementedError."""
        ...
```

Notes:

- The provider is **not** the agent loop. It's a single-shot decision
  primitive. The agent loop (with tool-result feedback, multi-turn
  reasoning) is the Agent SDK's job for Track B. See §3.
- `cache_breakpoint` is a prompt-caching marker — Claude provider sets
  `cache_control: ephemeral` on the system prompt; MLX provider ignores it.
- Recommendation on streaming: §5.

Dependencies: stdlib only (Protocol, TypedDict).

### 2.4 `core/llm/claude.py` — Claude provider

```python
# core/llm/claude.py
from anthropic import AsyncAnthropic
from .base import Provider, DecisionRequest, Action

class ClaudeProvider:
    name = "claude"

    def __init__(
        self,
        model: str = "claude-opus-4-7",
        client: AsyncAnthropic | None = None,
    ) -> None: ...

    async def decide(self, req: DecisionRequest) -> list[Action]:
        # client.messages.create with tools, prompt-caching on system prompt,
        # timeout = req["deadline_ms"]/1000. Translates tool_use blocks to
        # Action list. Mirrors orchestrator.py:MusicAgent.decide.
        ...

    async def decide_stream(self, req): ...   # see §5 recommendation
```

Dependencies: `anthropic` SDK.

### 2.5 `core/llm/mlx.py` — local MLX provider (stub-or-full per §5)

```python
# core/llm/mlx.py
class MLXProvider:
    name = "mlx"

    def __init__(
        self,
        model_path: str,                     # e.g. "mlx-community/Llama-3.3-70B-Instruct-4bit"
        max_tokens: int = 1024,
        device: str = "gpu",
    ) -> None:
        try:
            import mlx_lm  # noqa
        except ImportError as e:
            raise RuntimeError(
                "MLX provider not installed; install with `uv add mlx-lm`"
            ) from e

    async def decide(self, req): ...
    async def decide_stream(self, req): ...
```

Notes:

- 70B-class model at Q4 needs ~42 GB; Mac Studio M2/M3 Ultra at 64 GB+
  is the floor for live use. M4 Max 128 GB is comfortable.
- Tool-call format: MLX models don't natively emit Anthropic-shaped
  `tool_use` blocks. Provider must prompt the model to emit JSON matching
  the tool schema and parse it (a small wrapper, ~50 lines). Off-the-shelf
  Llama 3.3 70B Instruct works for this with a "respond with one of these
  JSON shapes" prompt; Qwen 2.5 32B is the smaller fallback.
- §5 recommends what level of implementation to commit to.

Dependencies: `mlx-lm` (optional extra), gated import.

### 2.6 `core/agent.py` — `MusicAgent` and the runtime coordinator

This is where Claude Agent SDK is used. Two classes: `MusicAgent` (function
shape, wraps a `Provider`) and `RuntimeCoordinator` (agent shape, wraps
Claude Agent SDK).

```python
# core/agent.py
from typing import AsyncIterator
from .llm.base import Provider, Action
from .state import SessionState
from .tools import ToolRegistry

class MusicAgent:
    """Function shape. One Provider.decide() per cycle. Track A default."""
    def __init__(
        self,
        provider: Provider,
        tools: ToolRegistry,
        system_prompt: str,
    ) -> None: ...

    async def decide(self, state: SessionState) -> list[Action]:
        ...


class RuntimeCoordinator:
    """Agent shape. Wraps Claude Agent SDK's ClaudeSDKClient. The
    coordinator is itself a Claude session whose tools include MIDI/CV
    actions plus an Agent tool that can spawn workers for slow tasks
    (pattern generation, audio analysis). Track B uses this; Track A
    can opt in (see PRD's function-vs-agent fork)."""

    def __init__(
        self,
        tools: ToolRegistry,
        workers: dict[str, "WorkerSpec"],   # subagent definitions
        system_prompt: str,
        deadline_ms: int = 10_000,          # agent-shape budget
    ) -> None: ...

    async def decide(self, state: SessionState) -> AsyncIterator[Action]:
        """Streams actions as the coordinator emits tool_use blocks.
        Caller dispatches each action immediately to keep the bar window."""
        ...

    async def shutdown(self) -> None:
        """Drain any in-flight subagent messages and disconnect."""
        ...


@dataclass
class WorkerSpec:
    description: str
    prompt: str
    tools: list[str]
    model: str | None = None      # e.g. "sonnet" for cheaper subagents
    max_turns: int | None = None
```

How `RuntimeCoordinator` actually calls the SDK:

```python
# Pseudocode (in core/agent.py)
from claude_agent_sdk import ClaudeSDKClient, ClaudeAgentOptions, AgentDefinition

class RuntimeCoordinator:
    async def _ensure_client(self):
        if self._client is None:
            opts = ClaudeAgentOptions(
                system_prompt=self.system_prompt,
                allowed_tools=[*self.tools.names, "Agent"],   # Agent for subagent spawn
                mcp_servers={"orchestra": self.tools.as_mcp_server()},
                agents={
                    name: AgentDefinition(
                        description=spec.description,
                        prompt=spec.prompt,
                        tools=spec.tools,
                        model=spec.model,
                        maxTurns=spec.max_turns,
                    )
                    for name, spec in self.workers.items()
                },
                permission_mode="acceptEdits",   # no human-in-loop at runtime
                max_turns=8,                     # safety cap per cycle
                include_partial_messages=False,  # we want completed tool_use blocks
            )
            self._client = await ClaudeSDKClient(options=opts).__aenter__()

    async def decide(self, state):
        await self._ensure_client()
        await self._client.query(
            f"State:\n```json\n{state.to_json()}\n```\nMake your next decision."
        )
        async for msg in self._client.receive_response():
            if hasattr(msg, "content"):
                for block in msg.content:
                    if getattr(block, "type", None) == "tool_use" and block.name not in ("Agent", "Task"):
                        yield {"tool": block.name, "input": block.input}
```

Why both classes coexist: Track A wants <800ms p95 and predictability;
`MusicAgent` is one provider call and done. Track B wants the coordinator
to *plan* (read setlist, generate a pattern via a worker, then emit it
to the Squid); `RuntimeCoordinator`'s subagent + multi-turn shape fits.
The PRD's function-vs-agent fork is exactly the choice between these two
classes. Both share the same `ToolRegistry`, so a tool wired into one
works in the other.

Dependencies: `claude-agent-sdk`, `core/llm/base`, `core/tools`, `core/state`.

### 2.7 `core/tools.py` — tool registry, MCP bridge, dispatch

The crux: tools must work in **both** the function-shape `MusicAgent`
(plain Anthropic tool definitions) and the agent-shape `RuntimeCoordinator`
(MCP server inside Claude Agent SDK). The registry produces both shapes
from one definition.

```python
# core/tools.py
from typing import Callable, Any, Awaitable
from dataclasses import dataclass
from .state import SessionState
from .llm.base import Action

ToolHandler = Callable[[dict, SessionState], Awaitable[None]]
# Handler dispatches the action's side effects (MIDI send, state mutation).

@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict          # JSONSchema
    handler: ToolHandler
    provider: str = "claude"    # "claude" | "mlx" — for per-tool routing
    # If provider=="mlx", MusicAgent routes this tool's decisions through
    # MLXProvider even when the cycle's primary provider is claude.

class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None: ...
    def names(self) -> list[str]: ...

    def as_anthropic_tools(self) -> list[dict]:
        """[{name, description, input_schema}, ...] for messages.create(tools=...)."""
        ...

    def as_mcp_server(self) -> "McpSdkServerConfig":
        """Builds a claude_agent_sdk in-process MCP server. Each Tool becomes
        a @tool-decorated handler. Used by RuntimeCoordinator."""
        ...

    async def dispatch(self, action: Action, state: SessionState) -> None:
        """Function-shape executor. Looks up the tool, runs the handler,
        records the action in state.last_actions."""
        ...
```

Concrete handler example (this is the contract; tracks register tools
following this shape):

```python
# tracks/studio/devices/force.py
from core.tools import Tool

async def _launch_clip_handler(inp: dict, state: SessionState) -> None:
    track, scene = inp["track"], inp["scene"]
    FORCE.launch_clip(track, scene)         # the actual MIDI send
    studio = state.extensions.setdefault("studio", {})
    clips = studio.setdefault("active_clips", [])
    studio["active_clips"] = [c for c in clips if c[0] != track] + [(track, scene)]

LAUNCH_FORCE_CLIP = Tool(
    name="launch_force_clip",
    description="Fire a clip on the Akai Force at (track, scene)...",
    input_schema={
        "type": "object",
        "properties": {
            "track": {"type": "integer", "minimum": 0, "maximum": 7},
            "scene": {"type": "integer", "minimum": 0, "maximum": 7},
        },
        "required": ["track", "scene"],
    },
    handler=_launch_clip_handler,
)
```

Dependencies: `claude-agent-sdk` (for the MCP server bridge), `core/state`,
`core/llm/base`.

### 2.8 `core/midi.py` — port discovery, mido helpers, async send

The current single-file `mido` usage is fine for Stage 1 — `mido.open_output`
returns a thread-safe port and `port.send()` is non-blocking enough for one
message at a time. The proper async idiom is:

```python
# core/midi.py
from typing import Iterable
import asyncio
import mido

def find_port(hint: str, *, output: bool = True) -> str: ...

class AsyncMidiOut:
    """Thin async wrapper over mido. Maintains a single asyncio.Queue
    per port and a worker task that drains it via run_in_executor.

    Why not just call port.send() directly: it's fine for one-shot sends
    but blocks the event loop briefly on macOS under load. For SysEx
    dumps (Track B's Squid pattern writes can be 500+ bytes) we want
    that off the loop."""

    def __init__(self, port_name: str) -> None: ...
    async def send(self, msg: mido.Message) -> None: ...
    async def send_many(self, msgs: Iterable[mido.Message]) -> None: ...
    def close(self) -> None: ...

# For Stage 1 the orchestrator's existing pattern (port.send inside an
# async function, no executor) is acceptable — Track A device modules
# can use either AsyncMidiOut or direct port.send. AsyncMidiOut is the
# default for Track B/C.
```

The current `orchestrator.py` `await asyncio.sleep(seconds)` between MIDI
sends is *not* a performance hack — it's the bar-clock waiting for the next
boundary. That stays. The thing that becomes async-cleaner with Link is
that `clock.sync(8)` already awaits on Link's scheduler thread, no extra
sleep needed.

Dependencies: `mido`, `python-rtmidi`, `asyncio`.

### 2.9 Module dependency graph

```mermaid
flowchart TD
    state[core/state.py] --> tools[core/tools.py]
    state --> agent[core/agent.py]
    base[core/llm/base.py] --> claude[core/llm/claude.py]
    base --> mlx[core/llm/mlx.py]
    base --> agent
    tools --> agent
    midi[core/midi.py] -.used by.-> studio[tracks/studio]
    midi -.used by.-> seq[tracks/sequencer]
    clock[core/clock.py] --> studio
    clock --> seq
    agent --> studio
    agent --> seq
    agent --> dj[tracks/dj]
```

`core/clock.py` and `core/midi.py` have no dependencies on the rest of
`core/` — they're leaves. Tracks consume them directly. `core/agent.py`
sits at the top and consumes everything else.

---

## 3. Runtime coordinator design

Two execution modes, one per shape. Both run in a single Python process.

### 3.1 Function shape (Track A default)

```mermaid
flowchart LR
    Clock[core/clock.LinkClock] -->|sync 8| Loop[run_loop]
    Loop -->|state| Agent[core/agent.MusicAgent]
    Agent -->|DecisionRequest| Provider[ClaudeProvider.decide]
    Provider -->|tool_use blocks| Agent
    Agent -->|list of Action| Loop
    Loop -->|dispatch| Registry[ToolRegistry.dispatch]
    Registry -->|handler| Devices[(Force / Pro 3 / mioXM)]
    Registry -->|mutate| State[(SessionState)]
    State -.read.-> Loop
```

Mirrors `orchestrator.py:loop_ai`. Single `client.messages.create` call per
8 bars, ≤800 ms p95. State mutation is in the handler, not the agent.

### 3.2 Agent shape (Track B; Track A optional later)

```mermaid
flowchart LR
    Clock[core/clock.LinkClock] -->|sync N| Coordinator[RuntimeCoordinator.decide]
    Coordinator -->|inject state JSON| SDK[ClaudeSDKClient]
    SDK -->|tool_use: write_squid_pattern| Bridge[MCP server bridge]
    SDK -->|Agent: pattern_generator| Worker[Worker subagent]
    Worker -->|tools=mlx_generate| MLX[(local MLX)]
    Worker -->|final result text| SDK
    Bridge -->|dispatch| Registry[ToolRegistry.dispatch]
    Registry -->|SysEx| Squid[(Toraiz Squid)]
    Registry -.mutate.-> State[(SessionState)]
    State -.injected next cycle.-> Coordinator
```

Concrete actor map:

- **Coordinator** = a `ClaudeSDKClient` instance kept alive across cycles
  (one connect, many `query()` calls). Receives `SessionState` JSON each
  cycle as a user message.
- **Workers (subagents)** = `AgentDefinition` entries. Examples worth
  defining:
  - `pattern_generator` (Track B) — tools = `["mlx_generate", "Read"]`,
    model = `"sonnet"` (or whatever; orchestration logic is cheap).
    Generates a 16-step pattern, returns JSON.
  - `audio_listener` (Track C) — tools = `["read_djm_features"]`, returns
    spectral analysis text.
  - `setlist_planner` (Track A agent-shape upgrade) — tools = `["Read"]`,
    plans next 32 bars given setlist file.
- **Tool calls flow** through the in-process MCP server built by
  `ToolRegistry.as_mcp_server()`. The handlers write to `SessionState` and
  emit MIDI; nothing crosses a process boundary.
- **Shared state**: `SessionState` is **not** passed to subagents directly.
  Subagents see only the prompt the coordinator sends them (per the SDK:
  "The only channel from parent to subagent is the Agent tool's prompt
  string"). The coordinator must include the relevant slice of state in
  that prompt. *In practice that means subagents get a frozen snapshot,
  not a live reference — fine for our use case (subagent runs 1–5s, state
  hasn't materially changed).*
- **Streaming**: the coordinator's `decide()` is an `AsyncIterator[Action]`.
  As each `tool_use` block arrives in a streamed `AssistantMessage`, the
  caller can dispatch immediately. This shaves perceived latency on Track B
  pattern dumps.

### 3.3 Failure modes during a live set

| Failure | Function shape | Agent shape |
|---|---|---|
| Claude API timeout | `Provider.decide()` raises after `deadline_ms`, loop logs and skips one cycle (matches today's `orchestrator.py` `try/except`) | `RuntimeCoordinator` calls `client.interrupt()`, drains messages, sends a follow-up "be brief" prompt or skips |
| Claude API 429/5xx | Same — skip one cycle | Same — interrupt, log, skip; or fall back to MLX provider if configured |
| MIDI port disappears mid-set | Handler catches `mido.MidiError`, logs, marks tool degraded for N bars | Same |
| Claude Agent SDK process state corrupted | n/a | Coordinator reconnects: `await coordinator.shutdown(); coordinator = RuntimeCoordinator(...)` |
| `aalink` reports zero peers (Force unplugged) | Clock falls through to internal tempo, set continues | Same |

The skip-one-cycle behaviour from `orchestrator.py` stays the default
fallback at every layer. Local-MLX fallback is opt-in via configuration —
see §5 recommendation 4.

---

## 4. Per-track entry points

Tracks own their device drivers and CLI, import everything else from `core/`.
Device-module internals are explicitly out of scope here — the contract is
just the package surface.

### 4.1 `tracks/studio/`

```
tracks/studio/
├── __init__.py
├── cli.py                  # typer app: list-ports, random, ai
├── prompts.py              # SYSTEM_PROMPT, tool descriptions
├── devices/
│   ├── force.py            # ForceController + force tools
│   ├── pro3.py             # Pro 3 CC tools
│   ├── kboard.py           # K-Board listener (Stage 1 modes)
│   ├── mpc.py              # Stage 2
│   ├── pro2.py             # Stage 2
│   ├── prophet6.py         # Stage 2
│   └── volcas.py           # Stage 3
├── state_extension.py      # studio StateExtension implementation
└── runtime.py              # build MusicAgent + run_loop entrypoint
```

Imports from `core/`:

- `core.clock.{LinkClock, ManualClock}` (Stage 1 `ManualClock`, Stage 2+ `LinkClock`)
- `core.state.{SessionState, StateExtension}`
- `core.agent.MusicAgent` (function shape default)
- `core.tools.{Tool, ToolRegistry}`
- `core.midi.{find_port, AsyncMidiOut}`
- `core.llm.claude.ClaudeProvider`

CLI commands (must keep parity with `orchestrator.py`):

```
uv run orchestra-studio list-ports
uv run orchestra-studio random
uv run orchestra-studio ai
```

These are the same three commands `orchestrator.py` exposes today, just
relocated. The legacy `python orchestrator.py <cmd>` path stays runnable
in parallel — see §6.

### 4.2 `tracks/sequencer/`

```
tracks/sequencer/
├── __init__.py
├── cli.py                  # typer: write-pattern, run
├── prompts.py
├── devices/
│   └── squid.py            # SysEx pattern writer + tools
├── workers.py              # AgentDefinitions: pattern_generator
├── state_extension.py
└── runtime.py              # build RuntimeCoordinator + run_loop
```

Imports from `core/`:

- `core.agent.RuntimeCoordinator` (agent shape — that's the whole point of
  this track)
- `core.tools.{Tool, ToolRegistry}`
- `core.midi.AsyncMidiOut` (SysEx dumps via `send_many`)
- `core.clock.LinkClock`
- `core.llm.claude.ClaudeProvider`, `core.llm.mlx.MLXProvider`
  (pattern_generator subagent routes to MLX if configured)

`workers.py` is the only place outside `core/agent.py` that constructs
`AgentDefinition` instances — keeps the SDK surface localized.

### 4.3 `tracks/dj/`

```
tracks/dj/
├── __init__.py
├── cli.py                  # typer: monitor, run
├── prompts.py
├── devices/
│   ├── prodj_listener.py   # python-prodj-link wrapper
│   └── djm.py              # DJM-A9 MIDI CC tools
├── state_extension.py
└── runtime.py              # event-driven loop (NOT bar-locked)
```

Imports from `core/`:

- `core.state.{SessionState, StateExtension}`
- `core.tools.{Tool, ToolRegistry}`
- `core.midi.{find_port, AsyncMidiOut}` (DJM control)
- `core.agent.MusicAgent` — but invoked **on Pro DJ Link events**, not
  bar boundaries. The track's `runtime.py` owns the listener loop.

Track C does **not** use the bar clock at all — its triggers are CDJ events
from `python-prodj-link` callbacks. The PRD's <50ms reaction budget rules
out the agent shape for the inner loop; function shape with a tight
`MusicAgent` works. The provider is Claude by default; an `audio_features`
tool may route to MLX (see Tool.provider).

Note on `python-prodj-link`: confirmed Mac-compatible (uses `netifaces`,
which works on macOS); exposes BPM, beat position, track metadata via
callbacks (`set_client_keepalive_callback`, `set_client_change_callback`,
metadata callbacks). **No first-class packet replayer** for offline dev —
just unit-test fixtures under `tests/blobs/`. Recommendation: write a
small `tracks/dj/devices/replay.py` that emits the same callbacks from a
recorded pcap. Not a blocker for Stage 5 kickoff, but flag it.

---

## 5. Recommendations on the four open decisions

### 5.1 Provider streaming

**Recommendation: yes for `decide_stream`, no for `decide`. Implement
`decide()` first; defer `decide_stream()` until Track B work starts.**

Rationale:

- Track A function shape calls `Provider.decide()` once per 8 bars and
  needs ≤800ms total. The Anthropic SDK's `messages.create(stream=True)`
  doesn't measurably help here — tool_use blocks arrive late in the
  response anyway, and we'd just buffer them all to a list.
- Track B agent shape benefits: when `RuntimeCoordinator` produces a
  16-step Squid pattern, that's one tool_use with ~500 bytes of JSON. If
  the pattern is preceded by smaller actions ("set_section", "mute_track")
  in the same response, streaming lets us dispatch those before the heavy
  one finishes.
- API: keep both methods on the `Provider` Protocol. `decide_stream` may
  raise `NotImplementedError` initially. `MusicAgent` always uses
  `decide`; `RuntimeCoordinator` uses `decide_stream` if available.

**Concrete plan:** ship `decide()` on `ClaudeProvider` in the first cut.
Add `decide_stream()` when Track B's `RuntimeCoordinator` needs it. MLX
provider implements neither at first.

### 5.2 Worktree branching strategy

**Recommendation: branch all three track worktrees off a `refactor/core`
branch that's merged to `main` once `core/` API stabilizes.**

Rationale:

- The risk of branching off `main` directly is exactly what the
  three-`BarClock`s memory note warns about: tracks see different evolving
  versions of `core/` and diverge.
- The risk of `refactor/core` is slower kickoff (one extra merge step) and
  longer-lived branch. Mitigation: keep `refactor/core` to *just* the
  `core/` extract (§6 steps 1–6). Don't bundle Track A device additions
  into it.
- `orchestrator.py` stays runnable on `refactor/core` throughout (§6 hard
  rule), so the branch can be tested at every step against the Stage 1
  validation in `wiring-and-setup-guide.md`.

**Concrete sequence:**

1. Create `refactor/core` off `main`.
2. Land §6 steps 1–6 there. Stage 1 validation must pass after each step.
3. Merge `refactor/core` → `main`.
4. *Then* spawn `track-a-studio`, `track-b-sequencer`, `track-c-dj`
   worktrees off the new `main`.

### 5.3 UI scope for v0

**Recommendation: performance dashboard only. Do not include dev
orchestrator UI in v0.**

Rationale:

- Performance UI is on the critical path: live-set "what is the AI doing
  right now" view, manual override buttons, current section/energy display,
  K-Board mode toggle. Filip will use it on every gig.
- Dev orchestrator UI (live agent monitoring, worktree diffs) duplicates
  what Claude Code already shows in its TUI. The memory note
  `project_dev_runtime_orchestration.md` is explicit: dev orchestration is
  Claude Code as-is, no separate program. A dev *UI* would be a separate
  program. Skip.
- v0 web UI minimum: FastAPI mounted on the orchestrator process,
  `/state` SSE endpoint, `/intent` POST for overrides, single HTML file
  with htmx. ~300 lines including styles (matches the
  `software-stack-and-starter.md` budget).

**Frontend choice — htmx vs SolidJS:** htmx. The dashboard is reactive
display + 4–6 buttons; htmx + SSE handles that in vanilla HTML with no
build step. SolidJS only earns its keep when there's complex client-side
state — which there isn't, because `SessionState` lives in Python and
the UI is a thin projection.

If a dev-monitoring view becomes useful later, add it as a `/dev` route on
the same FastAPI app (post-v0).

### 5.4 Local model commitment level

**Recommendation: stub now, full implementation gated on Mac Studio
purchase confirmation.**

Concrete meaning:

- `core/llm/mlx.py` ships in the first cut as a real file — class
  signature, gated `import mlx_lm` that raises a clear error, methods that
  raise `NotImplementedError`. This proves the `Provider` interface is
  pluggable and unblocks the design discussion.
- `pyproject.toml` declares `mlx-lm` as an optional `[project.optional-dependencies] mlx`
  extra. `uv sync --extra mlx` installs it; default `uv sync` skips it.
- Full implementation lands when (a) Filip has the Mac Studio and (b)
  Track B work begins, since pattern generation is MLX's first real use
  case. Until both, the stub is sufficient and the API surface stays
  honest.
- Document explicitly in `core/llm/mlx.py` docstring: "this is a stub.
  The first real implementation target is Llama 3.3 70B Instruct Q4
  (~42 GB) for pattern generation under Track B. Mac Studio M4 Max 128 GB
  unified memory is the floor for comfortable use."

This is the path that costs least if Filip never installs MLX (the stub
exists, ignored) and the most-prepared if he does (interface is real).

---

## 6. Migration plan: extract `core/` from `orchestrator.py`

Each step leaves both legacy and new working. The Stage 1 validation
sequence in `wiring-and-setup-guide.md` (port enumeration → K-Board MIDI
→ Pro 3 CV → random mode → 30-min soak) must pass after every numbered
step. Run `python orchestrator.py list-ports`, `random`, `ai` after each.

**Step 1 — Create `core/` with shadow copies (no behaviour change).**
- Add `core/__init__.py`, `core/state.py`, `core/clock.py`, `core/midi.py`,
  `core/llm/base.py`, `core/llm/claude.py`, `core/llm/mlx.py` (stub),
  `core/tools.py`, `core/agent.py`.
- `core/state.SessionState` is identical to the dataclass in
  `orchestrator.py`, plus the `extensions` and `record_action`/`to_json`
  additions.
- `core/clock.ManualClock` is identical to `orchestrator.BarClock`.
- `core/llm/claude.ClaudeProvider.decide` reproduces
  `orchestrator.MusicAgent.decide` byte-for-byte, taking the system
  prompt and tools as constructor args.
- `orchestrator.py` is **untouched**. Both files exist, both work.
- Validation: `orchestrator.py random` and `ai` still work.

**Step 2 — Wire `orchestrator.py` to import from `core/`.**
- Replace the `BarClock` class in `orchestrator.py` with
  `from core.clock import ManualClock as BarClock`.
- Replace the inline `SessionState` with `from core.state import SessionState`.
- Replace `MusicAgent` body to delegate to `ClaudeProvider`. Keep the class
  name `MusicAgent` in `orchestrator.py` so the rest of the file is
  unchanged.
- `TOOLS` list and `SYSTEM_PROMPT` stay in `orchestrator.py` for now.
- Validation: `random` and `ai` produce identical behaviour to step 0.
- Diff size: ~30 lines.

**Step 3 — Move `TOOLS` and `SYSTEM_PROMPT` into the registry.**
- Create `core/tools.ToolRegistry` and `Tool` per §2.7.
- Move `launch_force_clip`, `stop_force_track`, `set_section` definitions
  out of `orchestrator.py` into a new module `tracks/studio/prompts.py`
  (only the prompt) and `tracks/studio/devices/force.py` (clip/stop tools)
  + a placeholder `tracks/studio/_section_tool.py` (the `set_section`
  pseudo-tool that just mutates state).
- `orchestrator.py` imports the registry, builds it, passes
  `tools=registry.as_anthropic_tools()` to `ClaudeProvider`.
- Validation: tool calls still resolve correctly; `ai` mode still drives
  the Force.

**Step 4 — Extract `ForceController` into `tracks/studio/devices/force.py`.**
- The class moves verbatim. `orchestrator.py` does
  `from tracks.studio.devices.force import ForceController`.
- Validation: `random` and `ai` still work. Note enumeration unchanged
  (`36 + 8*track + scene`, `100 + track`, channel 16).

**Step 5 — Add `MusicAgent` (function shape) in `core/agent.py`.**
- The class wraps `Provider` + `ToolRegistry`, exposing `decide(state)`.
- Update `orchestrator.py:loop_ai` to use it.
- Validation: identical behaviour.

**Step 6 — Set up `pyproject.toml` for the new packages and the legacy
entry point.**
- Add `core/`, `tracks/` to packages. Keep `orchestrator.py` as the
  top-level legacy file (`tool.uv` script entry; it imports from `core/`
  and `tracks/studio/` but is still a single-script command).
- Add `claude-agent-sdk` to deps (used by step 8). Add `aalink` and
  `mlx-lm` as optional extras.
- Validation: `uv sync` succeeds, the three CLI commands still work.

**At this point `core/` is extracted. Merge `refactor/core` → `main`.
Spawn track worktrees.**

**Step 7 — Add `tracks/studio/cli.py` exposing the same three commands.**
- Re-export the loop logic. `orchestrator.py` and
  `orchestra-studio` both work and produce identical behaviour. The
  Stage 1 validation sequence has TWO equivalent paths now.
- Add a deprecation note in `orchestrator.py`'s docstring pointing at
  `orchestra-studio` as the new home.

**Step 8 — Introduce `RuntimeCoordinator` (Claude Agent SDK) — *not on
Track A yet*.** Build it in `core/agent.py` and verify with a tiny smoke
test that hits `claude-opus-4-7` with one trivial tool. Track A continues
to use `MusicAgent`. This unblocks Track B.

**Step 9 — Track A: swap `ManualClock` for `LinkClock` in
`orchestra-studio` (Stage 2 hardware moment).** Behind a `--link` flag
initially; once validated against Force/MPC tempo within ±0.1 BPM, make
it the default.

**Stage 1 validation discipline throughout:** the validation test in
`wiring-and-setup-guide.md` must pass after every step. If it doesn't, the
step is not done. Specifically: `list-ports` shows the Force; `random`
fires clips on bar boundaries; `ai` makes decisions every 8 bars; 30-min
soak with no drift or tracebacks.

---

## 7. Risks and remaining open questions

Things research surfaced that the spec does not (yet) resolve.

### 7.1 Subagent state-sharing is one-way

Claude Agent SDK's subagent contract: *"The only channel from parent to
subagent is the Agent tool's prompt string."* Subagents cannot read
`SessionState` directly; the coordinator must serialize the relevant
slice into the spawn prompt. For Track B's `pattern_generator` this is
fine (the slice is just current bar + section + last 4 patterns). For
hypothetical future workers that need a live view of state, this is a
real limit. **Open: do we ever need a worker that reacts to state
changes during its run?** I think no — workers are single-shot generators
called per cycle. Filip should sanity-check.

### 7.2 Claude Agent SDK auth model

The SDK supports API key auth via `ANTHROPIC_API_KEY` (plus Bedrock,
Vertex, Foundry). The PRD mentions agent shape *can* ride on
"Claude.ai subscription OAuth" — that's the **Claude Code CLI**'s auth
path, not the Agent SDK's. Anthropic's docs explicitly say partners
"may not offer claude.ai login" for Agent SDK products. **Implication:
agent-shape Track B will burn API credits, not subscription quota.**
This contradicts the PRD bullet about subscription billing for agent
shape. Filip should reconcile — likely by acknowledging the agent-shape
loop costs more per hour than the function-shape loop, and budgeting
accordingly.

### 7.3 MIDI under load

`mido` + `python-rtmidi` are thread-safe but **not** asyncio-native.
`port.send()` returns immediately for normal Channel Voice messages but
SysEx dumps (Track B Squid patterns) can take several ms in the calling
thread. The `core/midi.AsyncMidiOut` design (queue + executor) handles
this, but I haven't measured: **how big is a typical Squid pattern
SysEx dump?** Toraiz Squid's MIDI implementation chart should answer this;
flag for Stage 4 prep.

### 7.4 aalink + Pro DJ Link timing coexistence

Stage 5 has Mac on **both** the Ableton Link network (Stage 2 onward) and
the Pro DJ Link network. They report tempo independently. The PRD
"three things to verify" demands ±0.1 BPM agreement across all three
networks (Pro DJ Link, Ableton Link, analog Volca sync). The orchestrator
will need a designated *master* tempo source per session. **Open: is the
master always the CDJ via Pro DJ Link when DJ side is active, with Link
slaving to it?** That's the natural choice but `aalink` doesn't expose
"set tempo from external source" — only `link.tempo = x`. This works but
needs explicit policy in `core/clock.LinkClock`. Defer to Stage 5 design.

### 7.5 Web UI auth on stage

The web UI runs locally on the Mac. If a tablet on stage talks to it over
local network, **what stops a curious crowd member from hitting `/intent`?**
Probably nothing matters because the network is a private Wi-Fi hotspot,
but worth noting before the first real gig. Out of scope for v0; revisit
when a setlist gets loaded and the UI starts mutating it.

### 7.6 python-prodj-link offline development

Confirmed: no first-class packet replayer. The repo has unit-test packet
fixtures (`tests/blobs/`) but those drive the parser, not the live
callback API. Track C will need a `replay.py` shim that reads a `.pcap`
and emits `client_change`/metadata callbacks at recorded timestamps.
Estimated 100–200 lines. Not a Stage 5 blocker — just a Stage 5
prerequisite that should be flagged in that track's kickoff.

### 7.7 K-Board input modes — still a PRD-level open question

The PRD lists three modes (performance / listening / conductor); Stage 1
implements none. This spec doesn't pick one either, because it's a
musical decision, not an architectural one. The architectural piece —
how a K-Board listener writes into `SessionState.extensions["studio"]
["kboard_recent"]` — is settled (`tracks/studio/devices/kboard.py` runs
its own asyncio task, mutates state). Which mode to *implement* first
remains Filip's call.

---

*End of spec. Review-first targets: §2.6 (the function-vs-agent split in
the agent module), §3 (whether the streaming-on-yield coordinator design
matches your mental model for Track B), §5 (the four recommendations),
and §7.2 (the auth-billing reconciliation, which contradicts a PRD
bullet).*
