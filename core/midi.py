"""MIDI port discovery and async-friendly send wrapper."""

from __future__ import annotations

import asyncio
from typing import Iterable

import mido


def find_port(hint: str, *, output: bool = True) -> str:
    names = mido.get_output_names() if output else mido.get_input_names()
    for name in names:
        if hint.lower() in name.lower():
            return name
    direction = "output" if output else "input"
    raise RuntimeError(
        f"No MIDI {direction} port matching '{hint}'.\nAvailable: {names}"
    )


class AsyncMidiOut:
    """Queue + executor wrapper over mido. Required for SysEx-heavy tracks
    (Track B Squid pattern dumps); optional for one-message-at-a-time Track A.

    The Stage 1 orchestrator calls port.send() directly inside an async
    function — fine because individual Channel Voice messages don't block
    the loop meaningfully. SysEx dumps (500+ bytes) do, hence this class."""

    def __init__(self, port_name: str) -> None:
        self._port = mido.open_output(port_name)
        self._queue: asyncio.Queue[mido.Message | None] = asyncio.Queue()
        self._worker: asyncio.Task | None = None

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            msg = await self._queue.get()
            if msg is None:
                return
            await loop.run_in_executor(None, self._port.send, msg)

    def _ensure_worker(self) -> None:
        if self._worker is None:
            self._worker = asyncio.create_task(self._run())

    async def send(self, msg: mido.Message) -> None:
        self._ensure_worker()
        await self._queue.put(msg)

    async def send_many(self, msgs: Iterable[mido.Message]) -> None:
        self._ensure_worker()
        for msg in msgs:
            await self._queue.put(msg)

    def close(self) -> None:
        if self._worker is not None:
            self._queue.put_nowait(None)
        self._port.close()
