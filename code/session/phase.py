"""Control the anchor's pilot between ordinary serial absolute ranging rounds."""

from .beepbeep_session import AnchorSession, TargetSession


class PhaseTargetSession(TargetSession):
    def finish_phase(self, reason):
        self._require_state("ready")
        self._send("finish_phase", reason=reason)
        self._receive("phase_finished", ignore_cancel=True)


class PhaseAnchorSession(AnchorSession):
    def finish_phase(self, cancel_playback):
        self._require_state("ready")
        message = self._receive("finish_phase")
        cancel_playback.set()
        reason = message.get("reason")
        if not isinstance(reason, str) or not reason or len(reason) > 120:
            self._bad_message("Peer sent an invalid phase completion reason.")
        self._send("phase_finished")
        return reason
