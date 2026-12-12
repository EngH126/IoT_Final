"""Verify anchor-selected settings and the legacy Android handshake."""

import unittest
from base64 import b64decode
from unittest.mock import Mock

from experiment.controller import AudioSettings, Experiment, ExperimentConfig
from experiment.phase import PhaseSettings
from session.beepbeep_session import AnchorSession, PROTOCOL_VERSION, TargetSession
from session.protocol import ProtocolError


class SessionSettingsTest(unittest.TestCase):
    def test_computer_target_applies_anchor_settings_before_opening_its_audio(self):
        anchor = Experiment(ExperimentConfig(
            "anchor", "127.0.0.1", audio=AudioSettings(sample_rate=44_100),
            tracking=PhaseSettings(), chirp_timeout=1.0, sound_speed=345,
        ))
        settings = {**anchor._profile(), "sample_rate": 44_100, "chirp_timeout": 1.0, "sound_speed": 345}
        target = Experiment(ExperimentConfig(
            "target", "127.0.0.1", audio=AudioSettings(input_device=9, output_device=8),
        ))
        session = TargetSession(Mock())
        connection = session._connection = Mock()
        connection.receive.return_value = {
            "type": "ready", "version": PROTOCOL_VERSION, "settings": settings,
        }
        config = target._target_config(session.request_settings())
        self.assertEqual(config.audio, AudioSettings(sample_rate=44_100, input_device=9, output_device=8))
        self.assertEqual(config.chirp, anchor.config.chirp)
        self.assertEqual((config.method, config.scheduling, config.tracking), ("BeepBeep", "serial", PhaseSettings()))
        self.assertEqual((config.chirp_timeout, config.sound_speed), (1.0, 345))
        connection.send.assert_called_once_with({"type": "start", "version": PROTOCOL_VERSION})
        session.confirm_settings()
        connection.send.assert_called_with({"type": "configured"})
        with self.assertRaises(ProtocolError):
            target._target_config({**settings, "sample_rate": 0})
        with self.assertRaises(ProtocolError):
            target._target_config({**settings, "method": "unsupported"})

    def test_computer_anchor_waits_for_configuration_confirmation(self):
        session = AnchorSession(Mock())
        connection = session._connection = Mock()
        connection.receive.side_effect = [
            {"type": "start", "version": PROTOCOL_VERSION}, {"type": "configured"},
        ]
        settings = {"method": "BeepBeep"}
        session.accept_start(settings, settings)
        connection.send.assert_called_once_with({
            "type": "ready", "version": PROTOCOL_VERSION, "settings": settings,
        })
        self.assertEqual(connection.receive.call_count, 2)

    def test_legacy_phone_receives_the_original_ready_message(self):
        anchor = Experiment(ExperimentConfig(
            "anchor", "127.0.0.1", target_device="android", scheduling="serial",
        ))
        session = AnchorSession(Mock())
        connection = session._connection = Mock()
        connection.receive.return_value = {
            "type": "start", "version": PROTOCOL_VERSION,
            "acoustic_profile": {
                "method": "BeepBeep", "scheduling": "serial", "tracking": None,
                "chirp": {"duration": 0.05, "start_hz": 2000, "end_hz": 6000, "amplitude": 0.15},
            },
        }
        session.accept_start(anchor._profile(), {}, android=True)
        connection.send.assert_called_once_with({"type": "ready", "version": PROTOCOL_VERSION})
        connection.receive.assert_called_once_with()

    def test_android_receives_pcm_chunks_then_confirms_audio_is_ready(self):
        anchor = AnchorSession(Mock())
        connection = anchor._connection = Mock()
        connection.receive.side_effect = [
            {"type": "start", "version": PROTOCOL_VERSION, "target_device": "android"},
            {"type": "configured"},
        ]
        waveforms = {"anchor": bytes(range(250)) * 13, "target": b"\x00\x01" * 3}
        anchor.accept_start({}, {"method": "BeepBeep"}, android=True, waveforms=lambda: waveforms)

        ready, *chunks = [call.args[0] for call in connection.send.call_args_list]
        self.assertEqual(ready["audio_frames"], {"anchor": 1625, "target": 3})
        self.assertEqual(ready["settings"], {"method": "BeepBeep"})
        self.assertEqual([(chunk["name"], chunk["offset"]) for chunk in chunks],
                         [("anchor", 0), ("anchor", 1200), ("target", 0)])
        for name, pcm in waveforms.items():
            self.assertEqual(b"".join(b64decode(c["pcm"]) for c in chunks if c["name"] == name), pcm)
        self.assertEqual(connection.receive.call_count, 2)
