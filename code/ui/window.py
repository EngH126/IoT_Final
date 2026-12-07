"""Launch the ranging process and display its live classroom recording."""

from datetime import datetime
from pathlib import Path
from subprocess import Popen
import sys
import tkinter as tk
from tkinter import ttk
from uuid import uuid4

from metrics import TrialCondition
from metrics.recording import RecordedTrial, RecordingReader

from .classroom import ClassroomView
from .classroom_controls import ClassroomControls
from .theme import FONT, NAVY, install


TITLE = "声波测距工作台"
CODE_DIR = Path(__file__).resolve().parents[1]
TRACKING_STATUS = {
    "calibrating": "正在建立距离基准 · 请保持目标静止",
    "tracking": "相位追踪中",
    "reacquiring": "正在重新建立距离基准",
}


class RecordingWindow:
    def __init__(self, root, path=None, *, debug_b=False):
        self.root = root
        self.debug_b = debug_b
        self.reader = None
        self.replay = None
        self.poll = None
        self.process = None
        self.process_poll = None
        root.title(f"{TITLE} · 课堂展示")
        root.geometry("1120x680")
        root.minsize(940, 570)
        root.protocol("WM_DELETE_WINDOW", self.close)
        install(root)
        self.status = tk.StringVar(root, "待开始")
        self._build()
        if path is not None:
            self.select(path)

    def _build(self):
        header = tk.Frame(self.root, bg=NAVY, padx=20, pady=12)
        header.pack(fill="x")
        tk.Label(header, text=TITLE, bg=NAVY, fg="white", font=(FONT, 19, "bold")).pack(side="left")
        tk.Label(header, text="课堂展示", bg=NAVY, fg="white", font=(FONT, 11)).pack(side="right")

        body = ttk.Frame(self.root, padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        self.classroom = ClassroomControls(body, self.start_classroom, self.status, debug_b=self.debug_b)
        self.classroom.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        dashboard = ttk.Frame(body)
        dashboard.grid(row=0, column=1, sticky="nsew")
        self.view = ClassroomView(dashboard)
        ttk.Label(body, textvariable=self.status).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def start_classroom(self):
        if self.process is not None:
            return
        try:
            args = self.classroom.command()
        except ValueError as exc:
            self.status.set(str(exc))
            return
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = CODE_DIR / "recordings" / f"trial-classroom-{timestamp}-{uuid4().hex[:6]}.jsonl"
        command = [sys.executable, *args, "--record", str(path)]
        if self.debug_b and self.classroom.role.get() == "anchor":
            command.extend(("--debug-b-dir", str(CODE_DIR / "b-ui-debug" / path.stem)))
        try:
            self.process = Popen(command, cwd=CODE_DIR)
        except OSError as exc:
            self.status.set(f"启动测距失败 · {exc}")
            return
        self.classroom.set_active(True)
        self.select(path)
        if self.replay.trial is None and self.reader is not None:
            self.status.set("等待目标设备连接" if self.classroom.role.get() == "anchor" else "正在连接锚节点")
        self.process_poll = self.root.after(200, self._check_process)

    def _check_process(self):
        self.process_poll = None
        exit_code = self.process.poll()
        if exit_code is None:
            self.process_poll = self.root.after(200, self._check_process)
            return
        self.process = None
        self.classroom.set_active(False)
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
        self._stop_following()
        self.reader = RecordingReader(path)
        self.replay = RecordedTrial(TrialCondition("课堂展示"))
        self.view.begin()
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
                self.status.set(TRACKING_STATUS.get(self.replay.tracking_state, "正在显示测距结果"))
        except (OSError, KeyError, TypeError, RuntimeError, ValueError) as exc:
            self.status.set(f"读取记录失败 · {exc}")
            self._stop_following()
            return
        self.poll = self.root.after(100, self._follow)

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
