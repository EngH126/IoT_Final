"""Configure a BeepBeep session without loading the audio driver in Tk."""

import json
from math import isfinite
import subprocess
import sys
import tkinter as tk
from tkinter import ttk


DEVICE_QUERY = """
import json
import sounddevice as sd
print(json.dumps({
    'devices': list(sd.query_devices()),
    'apis': [api['name'] for api in sd.query_hostapis()],
    'defaults': list(sd.default.device),
}))
"""


class ClassroomControls(ttk.Frame):
    def __init__(self, parent, start, status, *, debug_b=False, anchor_only=False):
        super().__init__(parent, padding=12, style="Panel.TFrame")
        self._status = status
        self._fields = {}
        self._editable = []
        self._devices = {}
        self.role = tk.StringVar(self, "anchor")
        if not anchor_only:
            roles = ttk.Frame(self, style="Panel.TFrame")
            roles.pack(fill="x", pady=(0, 10))
            for label, role in (("锚节点 B", "anchor"), ("目标设备 A", "target")):
                radio = ttk.Radiobutton(roles, text=label, value=role, variable=self.role,
                                        command=self._role_changed, style="Panel.TRadiobutton")
                radio.pack(side="left", padx=(0, 16))
                self._editable.append(radio)

        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True)
        connection = ttk.Frame(self.tabs, padding=8, style="Panel.TFrame")
        self.parameters = ttk.Frame(self.tabs, padding=8, style="Panel.TFrame")
        self.tabs.add(connection, text="连接与设备")
        self.tabs.add(self.parameters, text="测距参数")
        connection.columnconfigure(1, weight=1)
        self.parameters.columnconfigure((1, 3), weight=1)
        self.anchor_host = tk.StringVar(self, "0.0.0.0")
        self.target_host = tk.StringVar(self)
        self.host_label = ttk.Label(connection, style="Panel.TLabel")
        self.host_label.grid(row=0, column=0, sticky="w", padx=(0, 7), pady=4)
        self.host_entry = ttk.Entry(connection, width=16)
        self.host_entry.grid(row=0, column=1, sticky="ew", pady=4)
        self._editable.append(self.host_entry)
        self._field(connection, 1, 0, "TCP 端口", "port", "8765")
        self.peer_box = self._field(connection, 2, 0, "目标设备", "target-device", "安卓手机",
                                    choices=("安卓手机", "电脑"))
        self.input_box = self._field(connection, 3, 0, "麦克风", "input-device", "", choices=(), width=28)
        self.output_box = self._field(connection, 4, 0, "扬声器", "output-device", "", choices=(), width=28)
        refresh = ttk.Button(connection, text="刷新设备", command=self.refresh_devices)
        refresh.grid(row=5, column=1, sticky="w", pady=(4, 0))
        self._editable.append(refresh)
        for row, (label, option, value) in enumerate((
            ("录音声道数", "input-channels", "1"), ("播放声道数", "output-channels", "1"),
            ("录音声道索引", "input-channel", "0"),
        ), start=6):
            self._field(connection, row, 0, label, option, value)

        options = (
            ("采样率 Hz", "sample-rate", "48000"), ("扫频时长 ms", "duration-ms", "50"),
            ("起始频率 Hz", "start-hz", "2000"), ("结束频率 Hz", "end-hz", "6000"),
            ("振幅", "amplitude", "0.15"), ("检测超时 s", "chirp-timeout", "0.8"),
            ("轮间隔 s", "round-gap", "0.05"), ("读数上限", "rounds", "15"),
            ("A 自录距离 m", "a-self-m", "0"), ("B 自录距离 m", "b-self-m", "0"),
            ("声速 m/s", "sound-speed", "343"),
        )
        for index, (label, option, default) in enumerate(options):
            widget = self._field(self.parameters, index // 2, index % 2 * 2, label, option, default)
            if option == "rounds":
                self.rounds_entry = widget
        self.absolute_rounds = self._fields["rounds"]
        self.phase_rounds = tk.StringVar(self, "1200")
        scheduling = ("串行",) if debug_b else ("串行", "流水线")
        self.scheduling_box = self._field(
            self.parameters, 5, 2, "轮次调度", "scheduling", "串行", choices=scheduling,
        )
        self.phase_scheduling = tk.StringVar(self, "串行")
        tracking = ("完整测距",) if debug_b else ("完整测距", "相位追踪")
        self.tracking_box = self._field(
            self.parameters, 6, 0, "测距模式", "tracking", "完整测距", choices=tracking, width=10,
        )
        self.tracking_box.bind("<<ComboboxSelected>>", self._tracking_changed)
        self.start_button = ttk.Button(self, command=start, style="Action.TButton")
        self.start_button.pack(fill="x", pady=(10, 0))
        self._role_changed()
        self.refresh_devices()

    def _field(self, parent, row, column, label, option, value, *, choices=None, width=8):
        ttk.Label(parent, text=label, style="Panel.TLabel").grid(
            row=row, column=column, sticky="w", padx=(0, 7), pady=4,
        )
        variable = tk.StringVar(self, value)
        if choices is None:
            widget = ttk.Entry(parent, textvariable=variable, width=width)
        else:
            widget = ttk.Combobox(parent, textvariable=variable, values=choices, state="readonly", width=width)
        widget.grid(row=row, column=column + 1, sticky="ew", pady=4)
        self._fields[option] = variable
        self._editable.append(widget)
        return widget

    def _role_changed(self):
        anchor = self.role.get() == "anchor"
        self.host_label.configure(text="监听地址" if anchor else "锚节点 IP")
        self.host_entry.configure(textvariable=self.anchor_host if anchor else self.target_host)
        self.peer_box.state(("!disabled",) if anchor else ("disabled",))
        self.tabs.tab(self.parameters, state="normal" if anchor else "disabled")
        self.start_button.configure(text="开始监听" if anchor else "开始测距")

    def _phase_enabled(self):
        return self._fields["tracking"].get() == "相位追踪"

    def _tracking_changed(self, _event=None):
        phase = self._phase_enabled()
        self._fields["rounds"] = self.phase_rounds if phase else self.absolute_rounds
        self.rounds_entry.configure(textvariable=self._fields["rounds"])
        self.scheduling_box.configure(
            textvariable=self.phase_scheduling if phase else self._fields["scheduling"],
        )
        self.scheduling_box.state(("disabled",) if phase else ("!disabled",))

    def refresh_devices(self):
        try:
            result = subprocess.run([sys.executable, "-c", DEVICE_QUERY], capture_output=True, check=True,
                                    timeout=6, encoding="utf-8")
            inventory = json.loads(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            self._status.set("读取录放设备失败，请刷新设备")
            return
        self._devices = {f"{d['index']} · {d['name']} [{inventory['apis'][d['hostapi']]}]": d
                         for d in inventory["devices"]}
        for kind, box, preferred, default in zip(("input", "output"), (self.input_box, self.output_box),
                                                 (9, 8), inventory["defaults"]):
            active = box.get()
            labels = [label for label, device in self._devices.items() if device[f"max_{kind}_channels"] > 0]
            box.configure(values=labels)
            by_index = {self._devices[label]["index"]: label for label in labels}
            preferred_label = by_index.get(preferred, "")
            if "[Windows WASAPI]" not in preferred_label:
                preferred_label = ""
            initial = preferred_label or by_index.get(default, "") or next(iter(labels), "")
            box.set(active if active in labels else initial)
        self._status.set("待开始")

    def set_active(self, active):
        state = "disabled" if active else "!disabled"
        for widget in (*self._editable, self.start_button):
            widget.state((state,))
        if not active:
            self._role_changed()
            self._tracking_changed()

    def _number(self, option, convert, minimum, maximum=None):
        try:
            value = convert(self._fields[option].get())
        except ValueError:
            raise ValueError(f"请输入有效数值（{option}）") from None
        if not isfinite(value) or value < minimum or (maximum is not None and value > maximum):
            raise ValueError(f"数值超出范围（{option}）")
        return value

    def _run_limits(self):
        return {"rounds": self._number("rounds", int, 5 if self._phase_enabled() else 1)}

    def command(self):
        role = self.role.get()
        host = self.host_entry.get().strip()
        if not host:
            raise ValueError("请填写锚节点 IP" if role == "target" else "请填写监听地址")
        capture, playback = (self._devices.get(box.get()) for box in (self.input_box, self.output_box))
        if capture is None or playback is None:
            raise ValueError("请选择麦克风和扬声器")
        if capture["hostapi"] != playback["hostapi"]:
            raise ValueError("全双工要求麦克风和扬声器使用同一种音频接口")
        input_channels = self._number("input-channels", int, 1, min(2, capture["max_input_channels"]))
        output_channels = self._number("output-channels", int, 1, min(2, playback["max_output_channels"]))
        options = {
            "host": host, "port": self._number("port", int, 1, 65535), "audio-mode": "duplex",
            "input-device": capture["index"], "output-device": playback["index"],
            "input-channels": input_channels, "output-channels": output_channels,
            "input-channel": self._number("input-channel", int, 0, input_channels - 1),
        }
        if role == "anchor":
            rate = self._number("sample-rate", int, 1)
            start = self._number("start-hz", float, 1)
            end = self._number("end-hz", float, 1)
            duration = self._number("duration-ms", float, 1)
            timeout = self._number("chirp-timeout", float, 0.02)
            if not start < end < rate / 2:
                raise ValueError("扫频起始频率须低于结束频率，结束频率须低于采样率的一半")
            if timeout <= duration / 1000 + 0.02:
                raise ValueError("检测超时须大于扫频时长加 20 ms")
            target = "android" if self._fields["target-device"].get() == "安卓手机" else "computer"
            phase = self._phase_enabled()
            scheduling = "serial" if phase or self._fields["scheduling"].get() == "串行" else "pipeline"
            options.update({"target-device": target, "method": "BeepBeep", "scheduling": scheduling,
                            "tracking": "phase" if phase else "absolute",
                            "sample-rate": rate, "start-hz": start, "end-hz": end,
                            "duration-ms": duration, "chirp-timeout": timeout})
            options.update({key: self._number(key, float, limit) for key, limit in
                            (("round-gap", 0), ("a-self-m", 0), ("b-self-m", 0), ("sound-speed", 1))})
            options["amplitude"] = self._number("amplitude", float, 0.000001, 1)
            options.update(self._run_limits())
        args = ["-m", "experiment", role]
        for option, value in options.items():
            args.extend((f"--{option}", str(value)))
        return args
