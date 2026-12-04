"""Connect a mobile target to the fixed anchor and agree on a ranging profile."""

from math import isfinite
import socket

from .channel import RangingChannel
from .protocol import JsonConnection, ProtocolError


DEFAULT_PORT = 8765
DEFAULT_TIMEOUT = 10.0
PROTOCOL_VERSION = 2


class _Session:
    _anchor = False

    def __init__(self, sock, timeout=DEFAULT_TIMEOUT, *, cancel_event=None):
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError("Timeout must be positive and finite.")
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._connection = JsonConnection(sock, timeout, cancel_event)
        self._timeout = timeout
        self._cancel = cancel_event
        self._state = "new"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._connection.close()
        self._state = "closed"

    def open_channel(self, *, pipelined):
        self._require_state("ready")
        self._state = "ranging"
        return RangingChannel(self._connection, self._timeout, pipelined=pipelined,
                              anchor=self._anchor, cancel_event=self._cancel)

    def _require_state(self, state):
        if self._state != state:
            raise RuntimeError(f"Expected session state {state}, found {self._state}.")

    def _receive(self, *expected):
        message = self._connection.receive()
        if message["type"] not in expected:
            raise ProtocolError(f"Expected {' or '.join(expected)}, got {message['type']}.")
        return message


class TargetSession(_Session):
    """A connects to the anchor and asks it to start a ranging session."""

    @classmethod
    def connect(cls, host, port=DEFAULT_PORT, timeout=DEFAULT_TIMEOUT, *, cancel_event=None):
        sock = socket.create_connection((host, port), timeout=timeout)
        try:
            return cls(sock, timeout, cancel_event=cancel_event)
        except Exception:
            sock.close()
            raise

    def start(self, acoustic_profile):
        self._require_state("new")
        self._connection.send({
            "type": "start", "version": PROTOCOL_VERSION, "acoustic_profile": acoustic_profile,
        })
        message = self._receive("ready", "rejected")
        if message["type"] == "rejected":
            raise ProtocolError(str(message.get("reason", "Peer rejected the session.")))
        if type(message.get("version")) is not int or message["version"] != PROTOCOL_VERSION:
            raise ProtocolError("Incompatible session protocol version. Update both devices.")
        self._state = "ready"


class AnchorSession(_Session):
    """B accepts the session and drives acoustic rounds after the handshake."""

    _anchor = True

    def accept_start(self, acoustic_profile):
        self._require_state("new")
        message = self._receive("start")
        reason = None
        if type(message.get("version")) is not int or message["version"] != PROTOCOL_VERSION:
            reason = "Incompatible session protocol version. Update both devices."
        elif message.get("acoustic_profile") != acoustic_profile:
            reason = ("Both devices must use the same acoustic profile, scheduling mode, "
                      "ranging method, and tracking mode.")
        if reason is not None:
            self._connection.send({"type": "rejected", "reason": reason})
            raise ProtocolError(reason)
        self._connection.send({"type": "ready", "version": PROTOCOL_VERSION})
        self._state = "ready"
