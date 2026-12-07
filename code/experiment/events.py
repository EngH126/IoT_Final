"""Events shared by the serial and pipelined experiment runners."""

from dataclasses import dataclass, field
from time import monotonic
from typing import TYPE_CHECKING, Literal

from ranging.phase import PhaseEstimate
from session.results import RoundResult

if TYPE_CHECKING:
    from .controller import ExperimentConfig


@dataclass(frozen=True)
class ExperimentEvent:
    kind: Literal[
        "listening", "connecting", "ready", "round_started", "result",
        "diagnostic", "tracking_state", "phase_diagnostic", "measurement_finished", "stopped",
    ]
    message: str = ""
    result: RoundResult | None = None
    timestamp: float = field(default_factory=monotonic)
    round_id: int | None = None
    source: Literal["absolute", "phase"] = "absolute"
    tracking_state: Literal["calibrating", "tracking", "reacquiring"] | None = None
    phase: PhaseEstimate | None = None
    config: "ExperimentConfig | None" = None
    phase_diagnostic: dict | None = None
