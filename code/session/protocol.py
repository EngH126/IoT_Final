"""Bounded, newline-delimited JSON over a connected TCP socket."""

import json
from select import select
from socket import SHUT_RDWR
from time import monotonic


MAX_LINE_BYTES = 4096


class ProtocolError(ConnectionError):
    """The peer sent a message outside the session protocol."""


class JsonConnection:
    def __init__(self, sock, timeout, cancel_event=None):
        self._socket = sock
        self._timeout = timeout
        self._cancel = cancel_event
        self._buffer = bytearray()
        sock.settimeout(timeout)

    def close(self):
        self._socket.close()

    def shutdown(self):
        try:
            self._socket.shutdown(SHUT_RDWR)
        except OSError:
            pass

    def send(self, message):
        data = json.dumps(message, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(data) > MAX_LINE_BYTES:
            raise ValueError("Session message exceeds the size limit.")
        self._socket.sendall(data + b"\n")

    def receive(self, *, ignore_cancel=False):
        deadline = monotonic() + self._timeout
        cancel = None if ignore_cancel else self._cancel
        while True:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Session cancelled.")
            newline = self._buffer.find(b"\n")
            if 0 <= newline <= MAX_LINE_BYTES:
                data = bytes(self._buffer[:newline])
                del self._buffer[: newline + 1]
                return _decode_message(data)
            if len(self._buffer) > MAX_LINE_BYTES:
                raise ProtocolError("Peer sent an overlong message.")
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for a session message.")
            wait = min(remaining, 0.1) if cancel is not None else remaining
            if not select((self._socket,), (), (), wait)[0]:
                continue
            chunk = self._socket.recv(MAX_LINE_BYTES + 1 - len(self._buffer))
            if not chunk:
                raise ConnectionError("Peer closed the session.")
            self._buffer.extend(chunk)


def _decode_message(data):
    try:
        message = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ProtocolError("Peer sent invalid JSON.") from exc
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise ProtocolError("Expected a JSON object with a message type.")
    return message
