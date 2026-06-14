"""Agent — the Claude decision loop, the action executor, and the run loops."""

import asyncio
import random
from dataclasses import dataclass

from anthropic import AsyncAnthropic

from .clock import BarClock
from .config import (
    DECISION_INTERVAL_BARS,
    PERFORMANCE_TARGETS,
    VOICE_DEVICES,
    VOICE_ROLES,
    Config,
)
from .devices.dj import CdjController, DjmController, DjsController
from .devices.force import ForceController
from .devices.kboard import KBoardListener
from .devices.mpc import MpcController
from .devices.pro2 import Pro2Controller
from .devices.pro3 import Pro3Controller
from .devices.prophet6 import Prophet6Controller
from .devices.squid import SquidController
from .devices.volca import VolcaController
from .state import SessionControl, SessionState
from .tools import SYSTEM_PROMPT, TOOLS, VOICE_CLEAR


class MusicAgent:
    def __init__(self, config: Config | None = None, client=None):
        """Music decision agent.

        `client` is the async Anthropic client (anything exposing
        `messages.create(...)`). It is injectable so tests can pass a fake
        returning canned `tool_use` blocks — no API key, no network, no cost.
        When omitted, a real `AsyncAnthropic()` is constructed lazily on first
        `decide()` so importing/constructing the agent never needs credentials.
        """
        self.config = config or Config()
        self.client = client
        # B60 live failure-mode handling: the last decision the AI actually
        # made (the parsed action list of the most recent SUCCESSFUL call).
        # On a timeout/error mid-set we replay this rather than only skipping,
        # so the set keeps doing whatever it was last asked to do. Empty until
        # the first successful decision; an empty fallback is the safe no-op.
        self.last_decision: list[dict] = []

    def _ensure_client(self):
        # Lazy real-client construction: only when no client was injected and we
        # actually need to make a call. Keeps construction credential-free.
        if self.client is None:
            self.client = AsyncAnthropic()
        return self.client

    @staticmethod
    def _log_decision_input(state: SessionState) -> None:
        """Structured log of the EXACT state Claude saw when it decided (B60).

        Directly serves PRD goal #4 (debuggable/inspectable): "When something
        goes wrong I should be able to see what state Claude was looking at when
        it made the decision." One greppable single-line marker followed by the
        verbatim serialized SessionState — the same bytes sent in the request.
        """
        print(f"  ⟐ DECISION_INPUT bar={state.bar} state={state.to_json()}")

    async def decide(self, state: SessionState) -> list[dict]:
        # B60: log the exact state Claude is about to see, every cycle, before
        # the call — so even a call that then times out/errors leaves a record
        # of the decision input on the live print log.
        self._log_decision_input(state)

        # Prompt caching: tools + system are byte-identical every cycle, so put a
        # cache_control breakpoint on the (last) system block. Render order is
        # tools -> system -> messages, so this caches tools + system together;
        # only the per-cycle state in the user turn stays uncached. The volatile
        # state goes after the breakpoint, never in the cached prefix.
        #
        # B60 watchdog: a decision must never block the set past its cycle. We
        # bound the call two ways — a per-request SDK timeout AND an outer
        # asyncio.wait_for — because the SDK auto-retries some errors (429/5xx),
        # which could otherwise stack up well past decision_timeout_s.
        timeout_s = self.config.decision_timeout_s
        try:
            client = self._ensure_client()
            # with_options sets a per-request timeout without mutating the client;
            # guard it so injected fakes that lack with_options still work.
            if hasattr(client, "with_options"):
                client = client.with_options(timeout=timeout_s)
            message = await asyncio.wait_for(
                client.messages.create(
                    model=self.config.model,
                    max_tokens=1024,
                    system=[
                        {
                            "type": "text",
                            "text": SYSTEM_PROMPT,
                            "cache_control": {"type": "ephemeral"},
                        }
                    ],
                    tools=TOOLS,
                    messages=[
                        {
                            "role": "user",
                            "content": (
                                f"Current session state:\n```json\n{state.to_json()}\n```\n\n"
                                "Make your next decision. Respond with 1-3 tool calls."
                            ),
                        }
                    ],
                ),
                timeout=timeout_s,
            )
        except Exception as e:
            # A failed/slow decision must not kill the live set. Rather than only
            # skipping the cycle, fall back GRACEFULLY: replay the cached prior
            # decision (self.last_decision) so the set keeps doing what it was
            # last asked to do; if nothing has succeeded yet, the cached value is
            # empty — a safe no-op. Either way the executor gets a uniform list.
            kind = (
                "timed out" if isinstance(e, asyncio.TimeoutError) else f"failed: {e}"
            )
            fallback = list(self.last_decision)
            mode = (
                f"replaying cached prior decision ({len(fallback)} action(s))"
                if fallback
                else "no cached decision yet — safe no-op"
            )
            print(f"  ⚠ Agent decision {kind} — {mode}")
            return fallback

        actions = []
        for block in message.content:
            if block.type == "tool_use":
                actions.append({"tool": block.name, "input": block.input})
        # Cache only a SUCCESSFUL, non-empty decision as the fallback. A genuine
        # "hold steady" (no tool calls) returns [] but must NOT overwrite a good
        # cached decision — otherwise one quiet cycle would erase what we'd
        # replay on the next failure.
        if actions:
            self.last_decision = actions
        return actions


@dataclass
class Controllers:
    """The rig's device controllers in one container — the executor's HANDS.

    Holds the always-present ``force`` plus every optional controller (each
    ``None`` when that device isn't connected). Bundling them means call sites
    (``loop_ai``, ``main.py``) hand ONE object to the executor instead of
    threading 11-13 positional args, and adding a device is one field here + one
    registry entry, not three signature edits.
    """

    force: ForceController
    pro3: "Pro3Controller | None" = None
    kboard: "KBoardListener | None" = None
    mpc: "MpcController | None" = None
    pro2: "Pro2Controller | None" = None
    prophet6: "Prophet6Controller | None" = None
    volca: "VolcaController | None" = None
    squid: "SquidController | None" = None
    djm: "DjmController | None" = None
    djs: "DjsController | None" = None
    cdj: "CdjController | None" = None


# --- Tool handlers ---------------------------------------------------------
# One handler per AI tool, each ``(inp, state, c) -> None``. EVERY handler that
# reaches a controller does so through ``_guarded`` (below), which runs the
# controller call under a shared ``try/except ValueError`` — so a single
# out-of-range note/velocity/CC/track value is WARNED-AND-SKIPPED uniformly
# across every device tool, never raised. This is the codebase's #1 invariant
# (a bad model decision must never crash the live set), made uniform: the old
# if/elif ladder guarded the macro tools but not the play_*/param/Force paths.


def _guarded(label: str, inp: dict, fn) -> bool:
    """Run a controller call, warning-and-skipping on a ValueError.

    Returns True if the call ran without a ValueError (so callers can record
    state only on a successful send), False if it was rejected. ``fn`` is a
    zero-arg callable wrapping the controller method.
    """
    try:
        fn()
    except ValueError as e:
        print(f"  ⚠ {label} ignored — {e}")
        return False
    return True


def _h_launch_force_clip(inp, state, c):
    if _guarded(
        "launch_force_clip",
        inp,
        lambda: c.force.launch_clip(inp["track"], inp["scene"]),
    ):
        state.active_clips = [x for x in state.active_clips if x[0] != inp["track"]]
        state.active_clips.append([inp["track"], inp["scene"]])


def _h_stop_force_track(inp, state, c):
    if _guarded("stop_force_track", inp, lambda: c.force.stop_track(inp["track"])):
        state.active_clips = [x for x in state.active_clips if x[0] != inp["track"]]


def _h_launch_mpc_clip(inp, state, c):
    if c.mpc is not None:
        _guarded(
            "launch_mpc_clip",
            inp,
            lambda: c.mpc.launch_clip(inp["track"], inp["scene"]),
        )
    else:
        print(f"  ⚠ launch_mpc_clip ignored — no MPC connected ({inp})")
    # Track MPC clip state regardless so the next decision sees the intent.
    state.mpc_active_clips = [x for x in state.mpc_active_clips if x[0] != inp["track"]]
    state.mpc_active_clips.append([inp["track"], inp["scene"]])


def _h_stop_mpc_track(inp, state, c):
    if c.mpc is not None:
        _guarded("stop_mpc_track", inp, lambda: c.mpc.stop_track(inp["track"]))
    else:
        print(f"  ⚠ stop_mpc_track ignored — no MPC connected ({inp})")
    state.mpc_active_clips = [x for x in state.mpc_active_clips if x[0] != inp["track"]]


def _h_set_pro3_param(inp, state, c):
    if c.pro3 is not None:
        _guarded(
            "set_pro3_param", inp, lambda: c.pro3.set_param(inp["param"], inp["value"])
        )
    else:
        print(f"  ⚠ set_pro3_param ignored — no Pro 3 connected ({inp})")


def _h_play_pro2_note(inp, state, c):
    note = inp["note"]
    velocity = inp.get("velocity", 100)
    if c.pro2 is not None:
        _guarded("play_pro2_note", inp, lambda: c.pro2.play_note(note, velocity))
    else:
        print(f"  ⚠ play_pro2_note ignored — no Pro 2 connected ({inp})")
    # Track the Pro 2's current note regardless so the next decision sees it
    # (mono voice → at most one note held).
    state.pro2_note = note


def _h_set_pro2_param(inp, state, c):
    if c.pro2 is not None:
        _guarded(
            "set_pro2_param", inp, lambda: c.pro2.set_param(inp["param"], inp["value"])
        )
    else:
        print(f"  ⚠ set_pro2_param ignored — no Pro 2 connected ({inp})")


def _h_play_prophet6_chord(inp, state, c):
    notes = list(inp["notes"])
    velocity = inp.get("velocity", 100)
    if c.prophet6 is not None:
        _guarded(
            "play_prophet6_chord", inp, lambda: c.prophet6.play_chord(notes, velocity)
        )
    else:
        print(f"  ⚠ play_prophet6_chord ignored — no Prophet-6 connected ({inp})")
    # Track the held chord regardless so the next decision sees the harmony
    # (poly voice → a list of notes; calling again replaces the held chord).
    state.prophet6_notes = notes


def _h_play_prophet6_note(inp, state, c):
    note = inp["note"]
    velocity = inp.get("velocity", 100)
    if c.prophet6 is not None:
        _guarded(
            "play_prophet6_note", inp, lambda: c.prophet6.play_note(note, velocity)
        )
    else:
        print(f"  ⚠ play_prophet6_note ignored — no Prophet-6 connected ({inp})")
    state.prophet6_notes = [note]


def _h_set_prophet6_param(inp, state, c):
    if c.prophet6 is not None:
        _guarded(
            "set_prophet6_param",
            inp,
            lambda: c.prophet6.set_param(inp["param"], inp["value"]),
        )
    else:
        print(f"  ⚠ set_prophet6_param ignored — no Prophet-6 connected ({inp})")


def _h_play_volca(inp, state, c):
    target_volca = inp["volca"]
    note = inp["note"]
    velocity = inp.get("velocity", 100)
    if c.volca is not None:
        _guarded(
            "play_volca", inp, lambda: c.volca.play_note(target_volca, note, velocity)
        )
    else:
        print(f"  ⚠ play_volca ignored — no Volca rack connected ({inp})")
    # Record the last Volca trigger regardless so the next decision sees it
    # (the rack plays short one-shot gestures; we keep only the most recent).
    state.volca_last = [target_volca, note]


def _h_set_volca_param(inp, state, c):
    if c.volca is not None:
        _guarded(
            "set_volca_param",
            inp,
            lambda: c.volca.set_param(inp["volca"], inp["param"], inp["value"]),
        )
    else:
        print(f"  ⚠ set_volca_param ignored — no Volca rack connected ({inp})")


def _h_select_squid_pattern(inp, state, c):
    track = inp["track"]
    pattern = inp["pattern"]
    if c.squid is not None:
        if _guarded(
            "select_squid_pattern", inp, lambda: c.squid.select_pattern(track, pattern)
        ):
            # Record the arrangement only after a successful send.
            state.squid_patterns[str(track)] = pattern
    else:
        print(f"  ⚠ select_squid_pattern ignored — no Squid connected ({inp})")
        state.squid_patterns[str(track)] = pattern


def _h_set_squid_track_mute(inp, state, c):
    track = inp["track"]
    muted = inp["muted"]
    sent = True
    if c.squid is not None:
        sent = _guarded(
            "set_squid_track_mute", inp, lambda: c.squid.set_track_muted(track, muted)
        )
    else:
        print(f"  ⚠ set_squid_track_mute ignored — no Squid connected ({inp})")
    # Track which Squid tracks are muted so the next decision sees it (echoed
    # in state regardless of a connected unit, like the other devices).
    if sent:
        muted_set = set(state.squid_muted_tracks)
        if muted:
            muted_set.add(track)
        else:
            muted_set.discard(track)
        state.squid_muted_tracks = sorted(muted_set)


def _h_set_squid_transport(inp, state, c):
    squid_action = inp["action"]
    if c.squid is None:
        print(f"  ⚠ set_squid_transport ignored — no Squid connected ({inp})")
        return
    transport = {
        "start": c.squid.start,
        "stop": c.squid.stop,
        "continue": c.squid.continue_,
    }
    fn = transport.get(squid_action)
    if fn is None:
        print(f"  ⚠ set_squid_transport ignored — unknown action ({squid_action})")
        return
    _guarded("set_squid_transport", inp, fn)


def _h_set_djm_filter(inp, state, c):
    if c.djm is not None:
        _guarded(
            "set_djm_filter",
            inp,
            lambda: c.djm.set_filter(inp["channel"], inp["value"]),
        )
    else:
        print(f"  ⚠ set_djm_filter ignored — no DJM connected ({inp})")


def _h_fire_djs_sample(inp, state, c):
    if c.djs is not None:
        _guarded("fire_djs_sample", inp, lambda: c.djs.fire_sample(inp["pad"]))
    else:
        print(f"  ⚠ fire_djs_sample ignored — no DJS-1000 connected ({inp})")


def _h_load_track_on_cdj(inp, state, c):
    deck = inp["deck"]
    track_id = inp["track_id"]
    sent = True
    if c.cdj is not None:
        sent = _guarded(
            "load_track_on_cdj", inp, lambda: c.cdj.load_track(deck, track_id)
        )
    else:
        print(f"  ⚠ load_track_on_cdj ignored — no CDJ loader connected ({inp})")
    # Echo the AI's load intent into the deck's state field regardless of a
    # connected loader, so the next decision sees what it asked for. The Pro DJ
    # Link listener (B50) overwrites this with the deck's REAL loaded-track id
    # once the load lands on the network; this is just the immediate intent.
    if sent:
        if deck == "A":
            state.cdj_a_track = track_id
        elif deck == "B":
            state.cdj_b_track = track_id


def _h_set_performance_target(inp, state, c):
    target = inp["target"]
    if target not in PERFORMANCE_TARGETS:
        print(f"  ⚠ set_performance_target ignored — unknown target ({target})")
    elif c.kboard is not None:
        # Guarded like every controller call: even though `target` is in the
        # enum, set_target validates against the live vocabulary, so a guard
        # keeps a rejected re-route from crashing the set.
        if _guarded("set_performance_target", inp, lambda: c.kboard.set_target(target)):
            state.performance_target = target
            print(f"  → performance target = {target}")
    else:
        # No K-Board connected: still record the AI's intent in state so the
        # next decision sees it; nothing to route.
        state.performance_target = target
        print(f"  → performance target = {target} (no K-Board connected)")


def _h_assign_voice(inp, state, c):
    role = inp["role"]
    device = inp["device"]
    if role not in VOICE_ROLES:
        print(f"  ⚠ assign_voice ignored — unknown role ({role})")
    elif device != VOICE_CLEAR and device not in VOICE_DEVICES:
        print(f"  ⚠ assign_voice ignored — unknown device ({device})")
    else:
        # 'none' clears the role; any real device claims it. Pure planning
        # state — no MIDI is sent (the AI plays the role separately).
        state.voice_assignments[role] = None if device == VOICE_CLEAR else device
        print(f"  → voice {role} = {state.voice_assignments[role]}")


def _h_set_section(inp, state, c):
    state.section = inp["section"]
    state.energy = inp["energy"]
    print(f"  → section={inp['section']} energy={inp['energy']}")


# tool name → handler. The single dispatch table the executor walks; an unknown
# tool simply isn't here and is recorded in last_actions without side effects.
_HANDLERS = {
    "launch_force_clip": _h_launch_force_clip,
    "stop_force_track": _h_stop_force_track,
    "launch_mpc_clip": _h_launch_mpc_clip,
    "stop_mpc_track": _h_stop_mpc_track,
    "set_pro3_param": _h_set_pro3_param,
    "play_pro2_note": _h_play_pro2_note,
    "set_pro2_param": _h_set_pro2_param,
    "play_prophet6_chord": _h_play_prophet6_chord,
    "play_prophet6_note": _h_play_prophet6_note,
    "set_prophet6_param": _h_set_prophet6_param,
    "play_volca": _h_play_volca,
    "set_volca_param": _h_set_volca_param,
    "select_squid_pattern": _h_select_squid_pattern,
    "set_squid_track_mute": _h_set_squid_track_mute,
    "set_squid_transport": _h_set_squid_transport,
    "set_djm_filter": _h_set_djm_filter,
    "fire_djs_sample": _h_fire_djs_sample,
    "load_track_on_cdj": _h_load_track_on_cdj,
    "set_performance_target": _h_set_performance_target,
    "assign_voice": _h_assign_voice,
    "set_section": _h_set_section,
}


def execute_action(
    action: dict,
    force: ForceController,
    state: SessionState,
    pro3: "Pro3Controller | None" = None,
    kboard: "KBoardListener | None" = None,
    mpc: "MpcController | None" = None,
    pro2: "Pro2Controller | None" = None,
    prophet6: "Prophet6Controller | None" = None,
    volca: "VolcaController | None" = None,
    squid: "SquidController | None" = None,
    djm: "DjmController | None" = None,
    djs: "DjsController | None" = None,
    cdj: "CdjController | None" = None,
    controllers: "Controllers | None" = None,
) -> None:
    """Route one parsed AI action to its device handler.

    Backwards-compatible signature: callers may pass the controllers positionally
    /by keyword as before, OR hand a prebuilt ``Controllers`` container via
    ``controllers=`` (what ``loop_ai`` does). Dispatch goes through ``_HANDLERS``;
    every handler that reaches a controller does so under a shared ValueError
    guard, so one out-of-range value is warned-and-skipped, never raised.
    """
    c = controllers or Controllers(
        force=force,
        pro3=pro3,
        kboard=kboard,
        mpc=mpc,
        pro2=pro2,
        prophet6=prophet6,
        volca=volca,
        squid=squid,
        djm=djm,
        djs=djs,
        cdj=cdj,
    )
    tool = action["tool"]
    inp = action["input"]

    handler = _HANDLERS.get(tool)
    if handler is not None:
        handler(inp, state, c)

    state.last_actions.append({"tool": tool, "input": inp})
    state.last_actions = state.last_actions[-5:]


async def loop_random(force: ForceController, clock: BarClock) -> None:
    """Hello-world: random rhythm-track clip launches every 4 bars."""
    print(f"Random mode @ {clock.bpm} BPM. Ctrl-C to stop.")
    while True:
        await clock.sync(quantum_bars=4)
        force.launch_clip(track=random.randint(0, 3), scene=random.randint(0, 7))


async def loop_ai(
    force: ForceController,
    clock: BarClock,
    agent: MusicAgent,
    decision_interval_bars: int = DECISION_INTERVAL_BARS,
    pro3: "Pro3Controller | None" = None,
    kboard: "KBoardListener | None" = None,
    mpc: "MpcController | None" = None,
    pro2: "Pro2Controller | None" = None,
    prophet6: "Prophet6Controller | None" = None,
    volca: "VolcaController | None" = None,
    squid: "SquidController | None" = None,
    djm: "DjmController | None" = None,
    djs: "DjsController | None" = None,
    cdj: "CdjController | None" = None,
    control: "SessionControl | None" = None,
    controllers: "Controllers | None" = None,
) -> None:
    """Claude-driven decisions every decision_interval_bars bars.

    Controllers may be passed either as the individual ``pro3``/``kboard``/…
    keyword args (used by the tests) OR as a prebuilt ``Controllers`` container
    via ``controllers=`` (what ``main.py`` hands over, so the live call site
    doesn't thread 11-13 positional args). When a container is given, the
    individual keyword args are ignored.

    If a K-Board listener is connected, its rolling summary of what the human
    just played is copied into `state.user_input` right before each decision so
    the agent can respond to it, then cleared so the next window starts fresh.

    If a `control` (SessionControl, B62) is passed, the loop SHARES its
    `control.state` object with the web server (so `/state` serves live data) and,
    at the top of each cycle, applies any human overrides queued via `/intent`
    (force section/energy) BEFORE the AI decides — and skips the AI call entirely
    while `control.muted` is set, so a human can take the wheel without stopping
    the set. Without `control`, behaviour is exactly as before (headless CLI).
    """
    # One controllers container for the run — handed to the executor each action
    # so the dispatch never threads 11-13 positional args (see Controllers). Use
    # the prebuilt container if given, else assemble one from the keyword args.
    if controllers is None:
        controllers = Controllers(
            force=force,
            pro3=pro3,
            kboard=kboard,
            mpc=mpc,
            pro2=pro2,
            prophet6=prophet6,
            volca=volca,
            squid=squid,
            djm=djm,
            djs=djs,
            cdj=cdj,
        )
    # Resolve the K-Board from the container so the loop's summary/clear path uses
    # the same listener regardless of how controllers were supplied.
    kboard = controllers.kboard
    # Share the web server's state object when wired; otherwise own a fresh one.
    state = (
        control.state
        if control is not None
        else SessionState(bpm=clock.bpm, bar=0, bars_since_change=0)
    )
    state.bpm = clock.bpm
    # Reflect the K-Board's actual initial mode/target in state so the AI's
    # first decision knows where the human is routed (performance mode).
    if kboard is not None:
        state.performance_target = kboard.target
    print(
        f"AI mode @ {clock.bpm} BPM, decisions every {decision_interval_bars} bars. Ctrl-C to stop."
    )

    while True:
        await clock.sync(quantum_bars=decision_interval_bars)
        state.bar = int(clock.bar)
        state.bars_since_change += decision_interval_bars

        # Apply any human overrides queued from the web /intent endpoint BEFORE
        # the AI sees the state, so a forced section/energy frames this cycle.
        if control is not None:
            for kind, value in control.apply_overrides():
                print(f"  ⇄ override: {kind}={value}")

        if kboard is not None:
            state.user_input = kboard.summary()
            if state.user_input:
                print(f"  ♪ K-Board: {state.user_input}")

        print(
            f"\n--- bar {state.bar} | section={state.section} energy={state.energy} ---"
        )

        # Muted (B62): the human has the wheel — keep the clock/state moving and
        # human overrides flowing, but don't ask the AI or run its actions.
        if control is not None and control.muted:
            print("  🔇 AI muted — skipping decision this cycle.")
            if kboard is not None:
                kboard.clear()
            continue

        try:
            actions = await agent.decide(state)
        except Exception as e:
            print(f"  ⚠ Agent error: {e}")
            continue

        # Start the next listening window fresh once the agent has seen this one.
        if kboard is not None:
            kboard.clear()

        for action in actions:
            # Belt-and-suspenders on top of the per-handler ValueError guards:
            # NO controller exception (of any class) may escape to asyncio.run and
            # tear down the live set. One bad action is logged and skipped; the
            # loop keeps advancing. This is the codebase's #1 invariant — a single
            # bad model decision must never crash the performance.
            try:
                execute_action(action, force, state, controllers=controllers)
            except Exception as e:
                print(f"  ⚠ action skipped — {action.get('tool', '?')} raised: {e}")

        if actions:
            state.bars_since_change = 0
