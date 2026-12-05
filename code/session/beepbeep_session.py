"""Connect a mobile target to the fixed anchor and agree on a ranging profile."""

from base64 import b64encode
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

    def request_settings(self):
        self._require_state("new")
        self._connection.send({"type": "start", "version": PROTOCOL_VERSION})
        message = self._receive("ready", "rejected")
        if message["type"] == "rejected":
            raise ProtocolError(str(message.get("reason", "Peer rejected the session.")))
        if type(message.get("version")) is not int or message["version"] != PROTOCOL_VERSION:
            raise ProtocolError("Incompatible session protocol version. Update both devices.")
        settings = message.get("settings")
        if not isinstance(settings, dict):
            raise ProtocolError("The anchor must send its ranging settings. Update the anchor.")
        self._state = "configuring"
        return settings

    def confirm_settings(self):
        self._require_state("configuring")
        self._connection.send({"type": "configured"})
        self._state = "ready"


class AnchorSession(_Session):
    """B accepts the session and drives acoustic rounds after the handshake."""

    _anchor = True

    def accept_start(self, acoustic_profile, settings, *, android=False, waveforms=None):
        self._require_state("new")
        message = self._receive("start")
        legacy = "acoustic_profile" in message
        mobile = message.get("target_device") == "android"
        reason = None
        if type(message.get("version")) is not int or message["version"] != PROTOCOL_VERSION:
            reason = "Incompatible session protocol version. Update both devices."
        elif not legacy and android != mobile:
            reason = "Choose the matching target device type on the anchor."
        elif legacy and message["acoustic_profile"] != acoustic_profile:
            reason = "Update the target app to use the anchor's selected ranging settings."
        if reason is not None:
            self._connection.send({"type": "rejected", "reason": reason})
            raise ProtocolError(reason)
        ready = {"type": "ready", "version": PROTOCOL_VERSION}
        if not legacy:
            ready["settings"] = settings
        if mobile and not legacy:
            audio = waveforms()
            ready["audio_frames"] = {name: len(data) // 2 for name, data in audio.items()}
        self._connection.send(ready)
        if mobile and not legacy:
            self._send_waveforms(audio)
        if not legacy:
            self._receive("configured")
        self._state = "ready"

    def _send_waveforms(self, audio):
        chunk_bytes = 2400
        for name, data in audio.items():
            for offset in range(0, len(data), chunk_bytes):
                self._connection.send({
                    "type": "audio_data", "name": name, "offset": offset // 2,
                    "pcm": b64encode(data[offset:offset + chunk_bytes]).decode("ascii"),
                })
