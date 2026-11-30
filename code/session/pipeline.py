"""Route control and measurement messages over one TCP stream."""

from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from time import monotonic

from .protocol import ProtocolError


class PipelineChannel:
    _CONTROL = {"begin", "armed", "stop", "stopped"}
    _MEASUREMENT = {"timing", "result"}

    def __init__(self, connection, timeout):
        self._connection = connection
        self._timeout = timeout
        self._control = Queue(maxsize=4)
        self._measurements = Queue(maxsize=4)
        self._send_lock = Lock()
        self._closed = Event()
        self._failure = None
        self._reader = Thread(target=self._read_messages, name="beepbeep-tcp-reader")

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

    def control(self, *expected, round_id=None, cancel=None):
        return self._expect(self._control, expected, round_id, cancel)

    def measurement(self, expected, round_id):
        return self._expect(self._measurements, (expected,), round_id, cancel=None)

    def _read_messages(self):
        try:
            while not self._closed.is_set():
                message = self._connection.receive(ignore_cancel=True)
                kind = message["type"]
                if kind in self._CONTROL:
                    self._control.put_nowait(message)
                elif kind in self._MEASUREMENT:
                    self._measurements.put_nowait(message)
                else:
                    raise ProtocolError(f"Unexpected pipeline message {kind!r}.")
        except (OSError, Full) as exc:
            self._failure = ProtocolError("Too many queued pipeline messages.") if isinstance(exc, Full) else exc

    def _expect(self, inbox, expected, round_id, cancel):
        deadline = monotonic() + self._timeout
        while True:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Session cancelled.")
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for {', '.join(expected)}.")
            try:
                message = inbox.get(timeout=min(remaining, 0.05))
            except Empty:
                if self._failure is not None:
                    raise self._failure
                if self._closed.is_set():
                    raise ConnectionError("Pipeline closed.")
                continue
            if message["type"] not in expected:
                raise ProtocolError(f"Expected {', '.join(expected)}, got {message['type']}.")
            if round_id is not None and (
                type(message.get("round")) is not int or message["round"] != round_id
            ):
                raise ProtocolError(f"Expected round {round_id}, got {message.get('round')!r}.")
            return message
