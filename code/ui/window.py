"""Tkinter controls for an experiment running on a background thread."""

from queue import Empty, Queue
from threading import Thread
from time import monotonic
import tkinter as tk
from tkinter import ttk

import sounddevice as sd

from experiment import (
    AVAILABLE_METHODS, DEFAULT_METHOD, AudioSettings, ChirpSettings, Experiment, ExperimentConfig,
    ExperimentMetrics, PhaseSettings,
)
from experiment.controller import DEFAULT_ROUND_GAP
from session.beepbeep_session import DEFAULT_PORT

from .classroom import ClassroomView
from .labels import REASONS
from .lab import LabView
from .theme import FONT, NAVY, install

SCHEDULING = {"流水线": "pipeline", "串行": "serial"}
ABSOLUTE_MODE = "全程完整测距"
PHASE_MODE = "完整测距 + 相位追踪"
MODE_TITLES = {"classroom": "课堂展示", "experiment": "实验记录"}
TITLE = "声波测距工作台"


class ExperimentWindow:
    def __init__(self, root, mode="experiment"):
        self.root = root
        self.mode = mode
        self.experiment = None
        self.metrics = None
        self.events = Queue()
        self.stopping = False
        self.closing = False
        self._next_tick = 0.0
        self._editable = []
        self._anchor_only = set()
        self._host_api_by_device = {}

        self.role = tk.StringVar(root, "target")
        self.method = tk.StringVar(root, DEFAULT_METHOD)
        self.tracking = tk.StringVar(root, ABSOLUTE_MODE)
        self.scheduling = tk.StringVar(root, next(iter(SCHEDULING)))
        self.phase_scheduling = tk.StringVar(root, "串行")
        self.target_host = tk.StringVar(root)
        self.anchor_host = tk.StringVar(root, "0.0.0.0")
        self.port = tk.StringVar(root, str(DEFAULT_PORT))
        self.input_device = tk.StringVar(root)
        self.output_device = tk.StringVar(root)
        self.advanced = {}

        self.status = tk.StringVar(root, "待配置")
        self.status_detail = tk.StringVar(root)

        root.title(f"{TITLE} · {MODE_TITLES[mode]}")
        root.geometry("1120x700" if mode == "classroom" else "1220x750")
        root.minsize(960, 640)
        root.protocol("WM_DELETE_WINDOW", self.close)
        install(root)
        self._build()
        self._role_changed()
        self.refresh_devices()
        self._poll_after = root.after(50, self._poll_events)

    def _build(self):
        header = tk.Frame(self.root, bg=NAVY, padx=24, pady=16)
        header.pack(fill="x")
        tk.Label(header, text=TITLE, bg=NAVY, fg="#ffffff",
                 font=(FONT, 21, "bold")).pack(side="left")
        tk.Label(header, text=MODE_TITLES[self.mode], bg=NAVY, fg="#dcebf6",
                 font=(FONT, 11)).pack(side="right")

        body = ttk.Frame(self.root)
        body.pack(fill="both", expand=True, padx=16, pady=16)
        body.columnconfigure(0, minsize=365)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        controls = ttk.Frame(body, style="Panel.TFrame", padding=(13, 13))
        controls.grid(row=0, column=0, sticky="nsew", padx=(0, 13))
        controls.columnconfigure(0, weight=1)
        controls.rowconfigure(1, weight=1)

        dashboard = ttk.Frame(body, style="Panel.TFrame", padding=16)
        dashboard.grid(row=0, column=1, sticky="nsew")
        self.view = ClassroomView(dashboard) if self.mode == "classroom" else LabView(dashboard)

        roles = ttk.Frame(controls, style="Panel.TFrame")
        roles.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        for label, value in (("目标设备 A", "target"), ("锚节点 B", "anchor")):
            button = ttk.Radiobutton(
                roles, text=label, value=value, variable=self.role,
                command=self._role_changed, style="Panel.TRadiobutton",
            )
            button.pack(side="left", padx=(0, 16))
            self._editable.append((button, "normal"))

        self.tabs = ttk.Notebook(controls)
        self.tabs.grid(row=1, column=0, sticky="nsew")
        connection = self.connection = ttk.Frame(self.tabs, padding=9, style="Panel.TFrame")
        parameters = ttk.Frame(self.tabs, padding=9, style="Panel.TFrame")
        self.tabs.add(connection, text="连接与设备")
        if self.mode == "experiment":
            self.conditions = ttk.Frame(self.tabs, padding=9, style="Panel.TFrame")
            self.tabs.add(self.conditions, text="实验条件")
        self.tabs.add(parameters, text="测距参数")
        connection.columnconfigure(1, weight=1)
        parameters.columnconfigure(1, weight=1)
        parameters.columnconfigure(3, weight=1)

        self._entry(connection, 0, 0, "测距方法", self.method, choices=AVAILABLE_METHODS)
        self._entry(connection, 1, 0, "距离更新", self.tracking, choices=(ABSOLUTE_MODE, PHASE_MODE))
        self.host_label = ttk.Label(connection, style="Panel.TLabel")
        self.host_label.grid(row=2, column=0, sticky="w", pady=5, padx=(0, 8))
        self.host_entry = ttk.Entry(connection, width=22)
        self.host_entry.grid(row=2, column=1, sticky="ew", pady=5)
        self._editable.append((self.host_entry, "normal"))
        self._entry(connection, 3, 0, "TCP 端口", self.port)
        self.input_box = self._device_box(connection, 4, "麦克风", self.input_device)
        self.output_box = self._device_box(connection, 5, "扬声器", self.output_device)
        refresh = ttk.Button(connection, text="刷新设备", command=self.refresh_devices)
        refresh.grid(row=6, column=1, sticky="w", pady=(5, 3))
        self._editable.append((refresh, "normal"))
        if self.mode == "experiment":
            self.view.controls(self.conditions, self._entry)

        self._build_parameters(parameters)
        buttons = ttk.Frame(controls, style="Panel.TFrame")
        buttons.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        buttons.columnconfigure((0, 1), weight=1)
        self.start_button = ttk.Button(buttons, command=self.start, style="Action.TButton")
        self.start_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.stop_button = ttk.Button(buttons, command=self.stop, state="disabled")
        self.stop_button.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        ttk.Label(controls, textvariable=self.status, style="Value.TLabel").grid(
            row=3, column=0, sticky="w", pady=(9, 0),
        )
        ttk.Label(controls, textvariable=self.status_detail, wraplength=300,
                  style="Muted.TLabel").grid(row=4, column=0, sticky="w")

    def _entry(self, parent, row, column, label, variable, *, anchor_only=False, choices=None):
        ttk.Label(parent, text=label, style="Panel.TLabel").grid(
            row=row, column=column, sticky="w", padx=(0, 7), pady=4,
        )
        state = "normal"
        if choices is None:
            entry = ttk.Entry(parent, textvariable=variable, width=8)
        else:
            state = "readonly"
            entry = ttk.Combobox(parent, textvariable=variable, values=choices, state=state, width=9)
            entry.bind("<<ComboboxSelected>>", lambda _: self._update_controls())
        entry.grid(row=row, column=column + 1, sticky="ew", padx=(0, 9), pady=4)
        self._editable.append((entry, state))
        if anchor_only:
            self._anchor_only.add(entry)
        return entry

    def _device_box(self, parent, row, label, variable):
        ttk.Label(parent, text=label, style="Panel.TLabel").grid(row=row, column=0, sticky="w")
        box = ttk.Combobox(parent, textvariable=variable, state="readonly", width=22)
        box.grid(row=row, column=1, sticky="ew", pady=5)
        self._editable.append((box, "readonly"))
        return box

    def _build_parameters(self, parent):
        fields = (
            ("rate", "采样率", 48000, False), ("input_channels", "录音声道数", 1, False),
            ("input_channel", "录音声道索引", 0, False), ("output_channels", "播放声道数", 1, False),
            ("start_hz", "起始频率 Hz", 2000, False), ("end_hz", "结束频率 Hz", 6000, False),
            ("duration", "信号时长 ms", 50, False), ("amplitude", "信号振幅", 0.15, False),
            ("gap", "轮间隔 s", DEFAULT_ROUND_GAP, True), ("rounds", "读数上限", "", True),
            ("self_a", "A 自录距离 m", 0, True), ("self_b", "B 自录距离 m", 0, True),
            ("speed", "声速 m/s", 343, True),
        )
        for index, (key, label, default, anchor_only) in enumerate(fields):
            var = tk.StringVar(self.root, str(default))
            self.advanced[key] = var
            self._entry(parent, index // 2, (index % 2) * 2, label, var, anchor_only=anchor_only)
        self.scheduling_box = self._entry(
            parent, 6, 2, "轮次调度", self.scheduling, choices=tuple(SCHEDULING),
        )

    def _phase_selected(self):
        return self.tracking.get() == PHASE_MODE

    def _role_changed(self):
        target = self.role.get() == "target"
        self.host_entry.configure(textvariable=self.target_host if target else self.anchor_host)
        self.host_label.configure(text="锚节点 IP" if target else "监听地址")
        self.start_button.configure(text="开始测距" if target else "启动监听")
        self.stop_button.configure(text="结束测距" if target else "停止监听 / 测距")
        self._update_controls()

    def _update_controls(self):
        active = self.experiment is not None
        target = self.role.get() == "target"
        phase = self._phase_selected()
        for widget, idle_state in self._editable:
            unavailable = (widget in self._anchor_only and target) or (
                widget is self.scheduling_box and phase
            )
            state = "disabled" if active or unavailable else idle_state
            widget.configure(state=state)
        self.scheduling_box.configure(textvariable=self.phase_scheduling if phase else self.scheduling)
        self.start_button.configure(state="disabled" if active else "normal")
        self.stop_button.configure(state="normal" if active and not self.stopping else "disabled")
        if self.mode == "experiment":
            self.view.update_controls(active)

    def refresh_devices(self):
        try:
            devices = sd.query_devices()
            host_apis = sd.query_hostapis()
        except sd.PortAudioError as exc:
            self.status_detail.set(f"读取音频设备失败：{exc}")
            return
        wasapi = next((api for api in host_apis if "WASAPI" in api["name"]), {})
        self._host_api_by_device = {index: device["hostapi"] for index, device in enumerate(devices)}
        for kind, box, selected, system_default in (
            ("input", self.input_box, self.input_device, sd.default.device[0]),
            ("output", self.output_box, self.output_device, sd.default.device[1]),
        ):
            choices = {}
            built_in = None
            built_in_names = ("麦克风", "microphone") if kind == "input" else ("扬声器", "speaker")
            for index, device in enumerate(devices):
                if device[f"max_{kind}_channels"] > 0:
                    api_name = host_apis[device["hostapi"]]["name"]
                    choices[index] = f"{index}  {device['name']}  [{api_name}]"
                    name = device["name"].lower()
                    if (built_in is None and "WASAPI" in api_name and "realtek" in name
                            and any(hint in name for hint in built_in_names)):
                        built_in = index
            box.configure(values=tuple(choices.values()))
            if selected.get() not in choices.values():
                default = wasapi.get(f"default_{kind}_device", system_default)
                selected.set(choices.get(built_in) or choices.get(default) or
                             choices.get(system_default) or
                             next(iter(choices.values()), ""))
        self.status_detail.set(
            "" if self.input_device.get() and self.output_device.get()
            else "缺少可用的麦克风或扬声器。"
        )

    def _config(self):
        target = self.role.get() == "target"
        fields = {key: var.get().strip() for key, var in self.advanced.items()}
        if not self.input_device.get() or not self.output_device.get():
            raise ValueError("请选择麦克风和扬声器。")
        host = (self.target_host if target else self.anchor_host).get().strip()
        if not host:
            raise ValueError("请输入锚节点 IP 或本机监听地址。")
        input_id = int(self.input_device.get().split(maxsplit=1)[0])
        output_id = int(self.output_device.get().split(maxsplit=1)[0])
        if self._host_api_by_device[input_id] != self._host_api_by_device[output_id]:
            raise ValueError("请选择同一种音频接口的麦克风和扬声器，例如两项都带 Windows WASAPI。")
        audio = AudioSettings(
            sample_rate=int(fields["rate"]),
            input_device=input_id,
            output_device=output_id,
            input_channels=int(fields["input_channels"]),
            output_channels=int(fields["output_channels"]),
            input_channel=int(fields["input_channel"]),
        )
        chirp = ChirpSettings(
            float(fields["duration"]) / 1000, float(fields["start_hz"]),
            float(fields["end_hz"]), float(fields["amplitude"]),
        )
        phase = self._phase_selected()
        return ExperimentConfig(
            self.role.get(), host, int(self.port.get()), audio, chirp,
            round_limit=int(fields["rounds"]) if not target and fields["rounds"] else None,
            round_gap=float(fields["gap"]) if not target else DEFAULT_ROUND_GAP,
            sound_speed=float(fields["speed"]) if not target else 343.0,
            a_self_m=float(fields["self_a"]) if not target else 0.0,
            b_self_m=float(fields["self_b"]) if not target else 0.0,
            scheduling="serial" if phase else SCHEDULING[self.scheduling.get()],
            method=self.method.get(),
            tracking=PhaseSettings() if phase else None,
        )

    def start(self):
        if self.experiment is not None:
            return
        try:
            config = self._config()
        except ValueError as exc:
            self.status.set("配置有误")
            self.status_detail.set(str(exc))
            return
        try:
            condition = self.view.condition(config.role)
        except ValueError as exc:
            self.status.set("配置有误")
            self.status_detail.set(str(exc))
            self.tabs.select(self.conditions if self.mode == "experiment" else self.connection)
            return

        self.metrics = ExperimentMetrics(config, condition)
        self.experiment = Experiment(config)
        self.stopping = False
        self.view.begin(condition)
        self.status.set("正在启动")
        self.status_detail.set("")
        self._update_controls()
        Thread(target=self._run_experiment, args=(self.experiment,), name="ranging-session").start()

    def _run_experiment(self, experiment):
        error = None
        try:
            experiment.run(self.events.put)
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        finally:
            self.events.put(("finished", error))

    def stop(self):
        if self.experiment is not None and not self.stopping:
            self.stopping = True
            self.status.set("正在停止")
            self.status_detail.set("")
            self.experiment.stop()
            self._update_controls()

    def close(self):
        if self.experiment is None:
            self.root.after_cancel(self._poll_after)
            self.root.destroy()
            return
        self.closing = True
        self.stop()

    def _poll_events(self):
        while True:
            try:
                event = self.events.get_nowait()
            except Empty:
                break
            if isinstance(event, tuple):
                _, error = event
                self.experiment = None
                self.stopping = False
                if self.metrics is not None:
                    self.view.tick(self.metrics.trial)
                    self.view.finish(self.metrics.trial.snapshot())
                if self.closing:
                    self.root.destroy()
                    return
                self.status.set("运行失败" if error else "已停止")
                self.status_detail.set(error or "")
                self._update_controls()
            else:
                self._handle_event(event)
        now = monotonic()
        if self.experiment is not None and now >= self._next_tick:
            self.view.tick(self.metrics.trial)
            self._next_tick = now + 0.2
        poll_ms = 20 if self.experiment is not None and self._phase_selected() else 50
        self._poll_after = self.root.after(poll_ms, self._poll_events)

    def _handle_event(self, event):
        row = self.metrics.on_event(event)
        if row is not None:
            self.view.record(row)
            if self.mode == "classroom" and not self.stopping and not self._phase_selected():
                self.status.set("测距中" if row.distance_m is not None else "本轮无有效结果")
        elif self.stopping:
            return
        elif event.kind == "tracking_state":
            status = {
                "calibrating": "正在校准",
                "tracking": "相位追踪中" if self.role.get() == "anchor" else "正在发送导频",
                "reacquiring": "正在重新测距",
            }
            self.status.set(status[event.tracking_state])
            self.status_detail.set(REASONS.get(event.message, event.message))
        elif event.kind == "diagnostic" and self.mode == "experiment":
            self.status_detail.set(event.message)
        elif event.kind in ("listening", "connecting", "ready"):
            status = {
                "listening": "等待目标端", "connecting": "正在连接", "ready": "测距中",
            }[event.kind]
            self.status.set(status)
            self.status_detail.set(event.message)
