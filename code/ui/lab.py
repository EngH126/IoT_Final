"""Laboratory controls and automatic result archiving for the course experiments."""

import json
import tkinter as tk
from tkinter import ttk

from metrics import TrialCondition
from metrics.lab_archive import EXPERIMENT_TYPES, create_trial_directory, finish_trial

from .classroom import ClassroomView
from .classroom_controls import ClassroomControls
from .theme import number
from .window import CODE_DIR, RecordingWindow


ORIENTATIONS = {"正对": "front", "侧对": "side", "背对": "back"}
NOISE_LEVELS = {"安静": "quiet", "低噪声": "low", "较高噪声": "high", "其他": "other"}
MOTIONS = {"静止": "static", "往返移动": "moving"}


class LabControls(ClassroomControls):
    def __init__(self, parent, start, stop, status):
        super().__init__(parent, start, status, anchor_only=True)
        self.absolute_rounds.set("30")
        frame = ttk.Frame(self.tabs, padding=8, style="Panel.TFrame")
        frame.columnconfigure(1, weight=1)
        self.tabs.insert(0, frame, text="实验条件")
        labels = tuple(EXPERIMENT_TYPES.values())
        experiment = self._field(frame, 0, 0, "实验项目", "experiment", labels[0], choices=labels, width=23)
        self.distance_box = self._field(frame, 1, 0, "距离真值 m", "reference", "0.5")
        self._field(frame, 2, 0, "目标朝向", "orientation", "正对", choices=tuple(ORIENTATIONS))
        self._field(frame, 3, 0, "噪声档位", "noise", "安静", choices=tuple(NOISE_LEVELS))
        self._field(frame, 4, 0, "实测噪声 dBA（选填）", "dba", "")
        self._field(frame, 5, 0, "实验场地", "scene", "")
        self._field(frame, 6, 0, "重复编号", "repeat", "1")
        self.motion_box = self._field(frame, 7, 0, "运动状态", "motion", "静止", choices=tuple(MOTIONS))
        self.trajectory_box = self._field(frame, 8, 0, "移动路线", "trajectory", "0.8–1.2 m 往返")
        self._field(frame, 9, 0, "备注", "notes", "")
        self._field(frame, 10, 0, "定时停止 s（选填）", "duration-s", "")
        self.stop_button = ttk.Button(self, text="结束实验", command=stop, state="disabled")
        self.stop_button.pack(fill="x", pady=(6, 0))
        experiment.bind("<<ComboboxSelected>>", lambda _: self._change_experiment(reset_defaults=True))
        self.motion_box.bind("<<ComboboxSelected>>", lambda _: self._change_experiment())
        self._fields["duration-s"].trace_add("write", lambda *_: self._update_rounds_entry())
        self.tabs.select(frame)
        self._change_experiment()

    def _experiment_type(self):
        return next(code for code, title in EXPERIMENT_TYPES.items() if title == self._fields["experiment"].get())

    def _change_experiment(self, *, reset_defaults=False):
        kind = self._experiment_type()
        rate_test = kind == "d-refresh-rate"
        if reset_defaults:
            distances = {"a-distance": "0.5", "b-orientation": "3", "c-signal-snr": "2", "d-refresh-rate": ""}
            self._fields["reference"].set(distances[kind])
            self._fields["repeat"].set("1")
            self._fields["duration-s"].set("45" if rate_test else "")
            self._fields["motion"].set("往返移动" if rate_test else "静止")
        self.motion_box.state(("!disabled",) if rate_test else ("disabled",))
        moving = rate_test and self._fields["motion"].get() == "往返移动"
        self.trajectory_box.state(("!disabled",) if moving else ("disabled",))
        self.distance_box.state(("disabled",) if moving or kind == "b-orientation" else ("!disabled",))
        self.tracking_box.configure(values=("完整测距", "相位追踪") if rate_test else ("完整测距",))
        if not rate_test:
            self._fields["tracking"].set("完整测距")
        self._tracking_changed()

    def _tracking_changed(self, _event=None):
        super()._tracking_changed(_event)
        if self._fields.get("duration-s") is not None:
            self._update_rounds_entry()

    def _update_rounds_entry(self):
        has_duration = bool(self._fields["duration-s"].get().strip())
        self.rounds_entry.state(("disabled",) if has_duration else ("!disabled",))

    def _role_changed(self):
        super()._role_changed()
        self.start_button.configure(text="启动实验监听")

    def set_active(self, active):
        super().set_active(active)
        self.stop_button.state(("!disabled",) if active else ("disabled",))
        if not active:
            self._change_experiment()

    def condition(self):
        kind = self._experiment_type()
        def read(name):
            return self._fields[name].get().strip()

        moving = kind == "d-refresh-rate" and read("motion") == "往返移动"
        distance = None if moving or (kind == "d-refresh-rate" and not read("reference")) else (
            self._number("reference", float, 0.000001)
        )
        if not read("scene"):
            raise ValueError("请填写实验场地")
        if moving and not read("trajectory"):
            raise ValueError("请填写移动路线")
        return TrialCondition(
            experiment=kind, reference_m=distance, repeat=self._number("repeat", int, 1),
            orientation=ORIENTATIONS[read("orientation")], scene=read("scene"),
            noise_condition=NOISE_LEVELS[read("noise")],
            noise_level_dba=self._number("dba", float, 0) if read("dba") else None,
            motion="moving" if moving else "static", trajectory=read("trajectory") if moving else "",
            notes=read("notes"),
        )

    def _run_limits(self):
        if self._fields["duration-s"].get().strip():
            return {"duration-s": self._number("duration-s", float, 1)}
        return super()._run_limits()


class LabView(ClassroomView):
    def __init__(self, dashboard):
        self.summary = tk.StringVar(dashboard)
        ttk.Label(dashboard, textvariable=self.summary, justify="left", wraplength=440,
                  padding=(8, 10)).pack(side="bottom", fill="x")
        super().__init__(dashboard)

    def begin(self):
        super().begin()
        self.summary.set("")

    def finish(self, snapshot):
        super().finish(snapshot)
        stats = snapshot.summary()
        self.summary.set(
            f"有效读数 {stats.valid_rounds} / {stats.total_rounds}    用时 {stats.duration_s:.1f} s\n"
            f"平均绝对误差 {number(stats.mean_absolute_error_m, 'm', 4)}    "
            f"误差方差 {number(stats.absolute_error_variance_m2, 'm²', 6)}\n"
            f"扫频信噪比 A→B {number(stats.mean_snr_a_to_b_db, 'dB', 1)}    "
            f"B→A {number(stats.mean_snr_b_to_a_db, 'dB', 1)}"
        )


class LabWindow(RecordingWindow):
    mode_title = "实验记录"

    def __init__(self, root):
        self.directory = None
        self.close_requested = False
        super().__init__(root)

    def _make_controls(self, body):
        return LabControls(body, self.start_classroom, self.stop_experiment, self.status)

    def _make_view(self, dashboard):
        files = ttk.Frame(dashboard)
        files.pack(side="bottom", fill="x")
        self.archive_label = tk.StringVar(files)
        ttk.Label(files, textvariable=self.archive_label, wraplength=390).pack(side="left", fill="x", expand=True)
        self.copy_button = ttk.Button(files, text="复制记录目录", command=self.copy_directory, state="disabled")
        self.copy_button.pack(side="right")
        return LabView(dashboard)

    def _prepare_recording(self, args):
        condition = self.classroom.condition()
        options = {option.removeprefix("--"): value for option, value in zip(args[3::2], args[4::2], strict=True)}
        self.directory = create_trial_directory(
            CODE_DIR / "recordings" / "experiments", condition, options, args,
            {"input": self.classroom.input_box.get(), "output": self.classroom.output_box.get()},
        )
        self.archive_label.set(self.directory.name)
        self.copy_button.state(("!disabled",))
        return [*args, "--lab-trial", str(self.directory)], self.directory / "events.jsonl", condition

    def stop_experiment(self):
        if self.process is None:
            return
        try:
            (self.directory / "stop.request").touch()
        except OSError as exc:
            self.status.set(f"发送停止请求失败 · {exc}")
            return
        self.classroom.stop_button.state(("disabled",))
        self.status.set("正在结束实验并保存")

    def copy_directory(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(str(self.directory))

    def _process_finished(self, exit_code):
        try:
            meta = json.loads((self.directory / "metadata.json").read_text(encoding="utf-8"))
            status = meta["status"]
            if status == "pending":
                status = finish_trial(self.directory, successful=False, stop_reason="process_exit")
        except (OSError, ValueError, KeyError) as exc:
            self.status.set(f"统计文件保存失败 · {exc}")
        else:
            status_text = {"completed": "实验已保存", "interrupted": "已保存部分实验记录",
                           "not_started": "测距尚未开始，已保存实验条件"}
            self.status.set(status_text[status])
        if self.close_requested:
            super().close()

    def close(self):
        if self.process is not None:
            self.close_requested = True
            self.stop_experiment()
        else:
            super().close()
