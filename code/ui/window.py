"""Read-only classroom display and post-run experiment review."""

from datetime import datetime
from math import isfinite
from pathlib import Path
from subprocess import Popen
import sys
import tkinter as tk
from tkinter import filedialog, ttk
from uuid import uuid4

from metrics.recording import RecordedTrial, RecordingReader

from .classroom import ClassroomView
from .lab import LabView
from .theme import FONT, NAVY, install


MODE_TITLES = {"classroom": "课堂展示", "experiment": "实验记录"}
TITLE = "声波测距工作台"
RECORD_FILES = (("测距记录", "*.jsonl"), ("所有文件", "*"))
CODE_DIR = Path(__file__).resolve().parents[1]
CLASSROOM_COMMAND = (
    "-m", "experiment", "anchor", "--target-device", "android", "--method", "BeepBeep",
    "--scheduling", "serial", "--audio-mode", "split", "--input-device", "9", "--output-device", "8",
    "--chirp-timeout", "0.8",
)


class RecordingWindow:
    def __init__(self, root, mode, path=None, *, debug_b=False):
        self.root = root
        self.mode = mode
        self.debug_b = debug_b
        self.round_count = None
        self.self_distance_fields = []
        self.path = None
        self.reader = None
        self.replay = None
        self.poll = None
        self.process = None
        self.process_poll = None
        root.title(f"{TITLE} · {MODE_TITLES[mode]}")
        root.geometry("760x520" if mode == "classroom" else "1160x720")
        root.minsize(*((560, 400) if mode == "classroom" else (900, 540)))
        root.protocol("WM_DELETE_WINDOW", self.close)
        install(root)
        self.file_name = tk.StringVar(root, "尚未选择记录")
        self.status = tk.StringVar(root, "请选择测距记录" if mode == "experiment" else "待开始")
        self._build()
        if path is not None:
            self.select(path)

    def _build(self):
        header = tk.Frame(self.root, bg=NAVY, padx=20, pady=12)
        header.pack(fill="x")
        tk.Label(header, text=TITLE, bg=NAVY, fg="white", font=(FONT, 19, "bold")).pack(side="left")
        tk.Label(header, text=MODE_TITLES[self.mode], bg=NAVY, fg="white", font=(FONT, 11)).pack(side="right")

        body = ttk.Frame(self.root, padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(2, weight=1)
        actions = ttk.Frame(body)
        actions.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        if self.mode == "classroom":
            self.start_button = ttk.Button(actions, text="开始测距", command=self.start_classroom,
                                           style="Action.TButton")
            self.start_button.pack(side="left", padx=(0, 8))
            if self.debug_b:
                ttk.Label(actions, text="轮数").pack(side="left", padx=(0, 4))
                self.round_count = ttk.Combobox(actions, values=("15", "45"), state="readonly", width=3)
                self.round_count.current(0)
                self.round_count.pack(side="left", padx=(0, 8))
            calibration = ttk.Frame(body)
            calibration.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 10))
            for label, option in (("手机自录距离", "--a-self-m"), ("电脑自录距离", "--b-self-m")):
                ttk.Label(calibration, text=f"{label}（m）").pack(side="left", padx=(0, 4))
                entry = ttk.Entry(calibration, width=8)
                entry.insert(0, "0")
                entry.pack(side="left", padx=(0, 12))
                self.self_distance_fields.append((label, option, entry))
        self.choose_button = ttk.Button(actions, text="选择记录", command=self.choose)
        self.choose_button.pack(side="left")
        ttk.Label(actions, textvariable=self.file_name).pack(side="left", padx=10)
        if self.mode == "experiment":
            ttk.Button(actions, text="导入已结束的记录", command=self.import_trial,
                       style="Action.TButton").pack(side="right")

        dashboard = ttk.Frame(body)
        dashboard.grid(row=2, column=1, sticky="nsew")
        self.view = ClassroomView(dashboard) if self.mode == "classroom" else LabView(dashboard)
        if self.mode == "experiment":
            conditions = ttk.Frame(body, padding=12, style="Panel.TFrame")
            conditions.grid(row=2, column=0, sticky="ns", padx=(0, 12))
            self.view.controls(conditions, self._condition_field)
            self.view.update_controls(False)
        ttk.Label(body, textvariable=self.status).grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def _condition_field(self, parent, row, column, label, variable, *, choices=None):
        ttk.Label(parent, text=label, style="Panel.TLabel").grid(row=row, column=column, sticky="w", pady=5)
        if choices is None:
            field = ttk.Entry(parent, textvariable=variable, width=14)
        else:
            field = ttk.Combobox(parent, textvariable=variable, values=choices, state="readonly", width=14)
            field.bind("<<ComboboxSelected>>", lambda _: self.view.update_controls(False))
        field.grid(row=row, column=column + 1, sticky="ew", padx=(8, 0))
        return field

    def choose(self):
        selected = filedialog.askopenfilename(parent=self.root, filetypes=RECORD_FILES)
        if selected:
            self.select(Path(selected))

    def start_classroom(self):
        if self.process is not None:
            return
        calibration_args = []
        for label, option, entry in self.self_distance_fields:
            try:
                distance = float(entry.get())
                if not isfinite(distance) or distance < 0:
                    raise ValueError
            except ValueError:
                self.status.set(f"{label}请输入大于或等于 0 的有限数值（m）")
                entry.focus_set()
                return
            calibration_args.extend((option, str(distance)))
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = CODE_DIR / f"trial-classroom-{timestamp}-{uuid4().hex[:6]}.jsonl"
        rounds = self.round_count.get() if self.round_count is not None else "15"
        command = [sys.executable, *CLASSROOM_COMMAND, *calibration_args, "--rounds", rounds, "--record", str(path)]
        if self.debug_b:
            command.extend(("--debug-b-dir", str(CODE_DIR / "b-ui-debug" / path.stem)))
        try:
            self.process = Popen(command, cwd=CODE_DIR)
        except OSError as exc:
            self.status.set(f"启动测距失败 · {exc}")
            return
        self.start_button.state(("disabled",))
        self.choose_button.state(("disabled",))
        for _, _, entry in self.self_distance_fields:
            entry.state(("disabled",))
        if self.round_count is not None:
            self.round_count.state(("disabled",))
        self.select(path)
        if self.replay.trial is None and self.reader is not None:
            self.status.set("等待安卓手机连接 · TCP 8765")
        self.process_poll = self.root.after(200, self._check_process)

    def _check_process(self):
        self.process_poll = None
        exit_code = self.process.poll()
        if exit_code is None:
            self.process_poll = self.root.after(200, self._check_process)
            return
        self.process = None
        self.start_button.state(("!disabled",))
        self.choose_button.state(("!disabled",))
        for _, _, entry in self.self_distance_fields:
            entry.state(("!disabled",))
        if self.round_count is not None:
            self.round_count.state(("!disabled",))
        if self.reader is not None:
            if self.poll is not None:
                self.root.after_cancel(self.poll)
            self._follow()
            if self.reader is not None:
                self._stop_following()
                self.status.set("测距已退出，记录不完整 · 请查看 PowerShell 输出")
        if exit_code != 0:
            self.status.set(f"测距命令退出（{exit_code}），请查看 PowerShell 输出")

    def select(self, path):
        self.path = path
        self.file_name.set(path.name)
        if self.mode == "experiment":
            self.status.set("请填写实验条件，再导入记录")
            return
        self._stop_following()
        self.reader = RecordingReader(path)
        self.replay = RecordedTrial(self.view.condition(None))
        self.view.begin(self.replay.condition)
        self.status.set("等待测距记录")
        self._follow()

    def _follow(self):
        self.poll = None
        try:
            for record in self.reader.read_available():
                row = self.replay.read(record)
                if row is not None:
                    self.view.record(row)
            trial = self.replay.trial
            if self.replay.ended:
                if trial is not None:
                    self.view.finish(trial.snapshot())
                self.status.set("测距已结束" if trial is not None else "测距尚未开始便已结束")
                self._stop_following()
                return
            if trial is not None:
                self.view.tick(trial)
                self.status.set("正在显示测距结果")
        except (OSError, KeyError, TypeError, RuntimeError, ValueError) as exc:
            self.status.set(f"读取记录失败 · {exc}")
            self._stop_following()
            return
        self.poll = self.root.after(100, self._follow)

    def import_trial(self):
        if self.path is None:
            self.status.set("请先选择测距记录")
            return
        reader = RecordingReader(self.path)
        try:
            condition = self.view.condition("anchor")
            replay = RecordedTrial(condition)
            for record in reader.read_available():
                replay.read(record)
            if replay.trial is None or not replay.ended:
                self.status.set("请在命令行测距结束后再导入")
                return
            snapshot = replay.trial.snapshot()
            self.view.begin(condition)
            self.view.finish(snapshot, self.path.resolve())
            self.status.set(f"已导入 {len(snapshot.rounds)} 条读数")
        except (OSError, KeyError, TypeError, RuntimeError, ValueError) as exc:
            self.status.set(f"导入失败 · {exc}")
        finally:
            reader.close()

    def _stop_following(self):
        if self.poll is not None:
            self.root.after_cancel(self.poll)
            self.poll = None
        if self.reader is not None:
            self.reader.close()
            self.reader = None

    def close(self):
        self._stop_following()
        if self.process_poll is not None:
            self.root.after_cancel(self.process_poll)
        self.root.destroy()
