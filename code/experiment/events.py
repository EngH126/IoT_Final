"""Events shared by the serial and pipelined experiment runners."""

from dataclasses import dataclass, field
from time import monotonic
from typing import Literal

from ranging.phase import PhaseEstimate
from session.beepbeep_session import RoundResult


@dataclass(frozen=True)
class ExperimentEvent:
    kind: Literal[
        "listening", "connecting", "ready", "round_started", "result",
        "diagnostic", "tracking_state", "measurement_finished", "stopped",
    ]
    message: str = ""
    result: RoundResult | None = None
    timestamp: float = field(default_factory=monotonic)
    round_id: int | None = None
    source: Literal["absolute", "phase"] = "absolute"
    tracking_state: Literal["calibrating", "tracking", "reacquiring"] | None = None
    phase: PhaseEstimate | None = None
