"""MIDI backend seam — output and input, real and fake.

All MIDI output goes through a MidiBackend so the agent/controllers can be
tested with no hardware. `MidoBackend` wraps a real mido output port;
`FakeMidiBackend` records sent messages in memory for assertions in tests.

Input mirrors the output seam: incoming hardware events (the K-Board's notes
and pressure) arrive through a callback so the listener can stay hardware-free
in tests. `MidoInputBackend` wraps a real mido input port and forwards each
message to a registered callback. `FakeMidiInputBackend` opens no port — tests
call `.feed(message)` to inject SYNTHETIC events.
"""

from typing import Protocol

import mido


def find_port(hint: str, output: bool = True) -> str:
    names = mido.get_output_names() if output else mido.get_input_names()
    for name in names:
        if hint.lower() in name.lower():
            return name
    direction = "output" if output else "input"
    raise RuntimeError(
        f"No MIDI {direction} port matching '{hint}'.\nAvailable: {names}"
    )


class MidiBackend(Protocol):
    """Anything that can send a mido.Message and be closed."""

    def send(self, message: mido.Message) -> None: ...

    def close(self) -> None: ...


class MidoBackend:
    """Real backend: opens a mido output port and sends to hardware."""

    def __init__(self, port_name: str):
        self.port = mido.open_output(port_name)
        print(f"MIDI output connected via: {port_name}")

    @classmethod
    def from_hint(cls, hint: str) -> "MidoBackend":
        return cls(find_port(hint, output=True))

    def send(self, message: mido.Message) -> None:
        self.port.send(message)

    def close(self) -> None:
        self.port.close()


class FakeMidiBackend:
    """In-memory backend: records every sent message; opens no port."""

    def __init__(self):
        self.sent: list[mido.Message] = []
        self.closed = False

    def send(self, message: mido.Message) -> None:
        self.sent.append(message)

    def close(self) -> None:
        self.closed = True


class MidiInputBackend(Protocol):
    """Anything that delivers incoming mido.Messages to a callback and closes."""

    def set_callback(self, callback) -> None: ...

    def close(self) -> None: ...


class MidoInputBackend:
    """Real input backend: opens a mido input port and delivers messages to a
    callback. mido invokes the callback from its own thread when a message
    arrives — the listener it feeds only mutates simple state, no I/O."""

    def __init__(self, port_name: str):
        self._callback = None
        self.port = mido.open_input(port_name, callback=self._dispatch)
        print(f"MIDI input connected via: {port_name}")

    @classmethod
    def from_hint(cls, hint: str) -> "MidoInputBackend":
        return cls(find_port(hint, output=False))

    def _dispatch(self, message: mido.Message) -> None:
        if self._callback is not None:
            self._callback(message)

    def set_callback(self, callback) -> None:
        self._callback = callback

    def close(self) -> None:
        self.port.close()


class FakeMidiInputBackend:
    """In-memory input backend: opens no port. Tests push SYNTHETIC events with
    `.feed(message)`, which are delivered to the registered callback exactly as
    a real port would deliver them."""

    def __init__(self):
        self._callback = None
        self.closed = False

    def set_callback(self, callback) -> None:
        self._callback = callback

    def feed(self, message: mido.Message) -> None:
        if self._callback is not None:
            self._callback(message)

    def close(self) -> None:
        self.closed = True
