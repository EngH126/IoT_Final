"""Display labels for measurement sources and session reasons."""

SOURCES = {"absolute": "完整测距", "phase": "相位追踪"}

REASONS = {
    "target_no_detection": "A 漏检",
    "anchor_no_detection": "B 漏检",
    "both_no_detection": "两端漏检",
    "invalid_distance": "距离无效",
    "interrupted": "会话中断",
    "calibrating": "正在校准",
    "phase_calibration_retry": "重新采集校准样本",
    "phase_window_elapsed": "定期校准",
    "phase_capture_gap": "录音不连续",
    "phase_capture_timeout": "录音超时",
    "phase_gap": "相位采样不连续",
    "phase_invalid_audio": "音频无效",
    "phase_clipping": "录音削波",
    "phase_weak_pilot": "导频过弱",
    "phase_jump": "相位跳变过大",
    "phase_tones_disagree": "双频位移不一致",
    "phase_negative_distance": "距离无效",
}
