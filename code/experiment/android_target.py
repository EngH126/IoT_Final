"""Supply the Android target with the anchor's exact reference waveforms."""

import numpy as np

from audio.phase_pilot import PilotLayout


def android_waveforms(config, signals):
    waveforms = {"anchor": signals.anchor_signal, "target": signals.target_signal}
    phase = config.tracking
    if phase is not None:
        rate = config.audio.sample_rate
        layout = PilotLayout.for_rate(rate, phase.block_seconds, phase.window_seconds)
        waveforms["pilot"] = layout.waveform(
            rate, phase.frequencies_hz, config.chirp.amplitude, high_tone_gain=phase.high_tone_gain,
        )
    return {name: np.rint(samples * 32767).astype("<i2").tobytes()
            for name, samples in waveforms.items()}
