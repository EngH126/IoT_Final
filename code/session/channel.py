"""Route control and measurement messages over one TCP stream."""

from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from time import monotonic

from .protocol import ProtocolError


class RangingChannel:
    _CONTROL = {"begin", "armed", "stop", "stopped", "phase_state", "pilot_stop", "pilot_stopped"}
    _MEASUREMENT = {"timing", "result"}

    def __init__(self, connection, timeout, *, pipelined, anchor, cancel_event):
        self._connection = connection
        self._timeout = timeout
        self._control = Queue(maxsize=4 if pipelined else 256)
        self._measurements = Queue(maxsize=4) if pipelined else self._control
        self._anchor = anchor
        self._cancel = cancel_event
        self._stop_sent = False
        self.peer_stop = Event()
        self._send_lock = Lock()
        self._closed = Event()
        self._failure = None
        self._reader = Thread(target=self._read_messages, name="ranging-tcp-reader")

    def __enter__(self):
        self._reader.start()
        return self

    def __exit__(self, *_):
        self._closed.set()
        self._connection.shutdown()
        self._reader.join()

    def send(self, message_type, **fields):
        with self._send_lock:
            self._connection.send({"type": message_type, **fields})

    def control(self, *expected, round_id=None, request_stop=False):
        return self._expect(self._control, expected, round_id, request_stop=request_stop)

    def measurement(self, expected, round_id):
        return self._expect(self._measurements, (expected,), round_id)

    def finish(self):
        """Close an anchor-driven run after all results are sent."""
        self.send("stop")
        self.control("stopped")

    def _read_messages(self):
        try:
            while not self._closed.is_set():
                message = self._connection.receive(ignore_cancel=True)
                kind = message["type"]
                if kind == "stop_requested" and self._anchor:
                    self.peer_stop.set()
                elif kind in self._CONTROL:
                    self._control.put_nowait(message)
                elif kind in self._MEASUREMENT:
                    self._measurements.put_nowait(message)
                else:
                    raise ProtocolError(f"Unexpected ranging message {kind!r}.")
        except (OSError, Full) as exc:
            self._failure = ProtocolError("Too many queued ranging messages.") if isinstance(exc, Full) else exc

    def _expect(self, inbox, expected, round_id, *, request_stop=False):
        deadline = monotonic() + self._timeout
        while True:
            if (request_stop and not self._anchor and not self._stop_sent
                    and self._cancel is not None and self._cancel.is_set()):
                self.send("stop_requested")
                self._stop_sent = True
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for {', '.join(expected)}.")
            try:
                message = inbox.get(timeout=min(remaining, 0.05))
            except Empty:
                if self._failure is not None:
                    raise self._failure
                if self._closed.is_set():
                    raise ConnectionError("Ranging channel closed.")
                continue
            if message["type"] not in expected:
                raise ProtocolError(f"Expected {', '.join(expected)}, got {message['type']}.")
            if round_id is not None and (
                type(message.get("round")) is not int or message["round"] != round_id
            ):
                raise ProtocolError(f"Expected round {round_id}, got {message.get('round')!r}.")
            return message
