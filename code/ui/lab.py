"""Trial metadata, summaries, and exports for completed experiment recordings."""

import tkinter as tk
from tkinter import filedialog, ttk
from pathlib import Path

from metrics import TrialCondition, summarize_groups, write_rounds_csv, write_summaries_csv

from .labels import REASONS, SOURCES
from .theme import number


DISTANCE = "距离影响"
ORIENTATION = "设备朝向"
SIGNAL = "信号参数与信噪比"
REFRESH = "移动刷新率"

class LabView:
    def __init__(self, dashboard):
        self.root = dashboard.winfo_toplevel()
        self.kind = tk.StringVar(dashboard, DISTANCE)
        self.reference = tk.StringVar(dashboard)
        self.orientation = tk.StringVar(dashboard, "未标注")
        self.repeat = tk.StringVar(dashboard, "1")
        self.scene = tk.StringVar(dashboard)
        self.noise = tk.StringVar(dashboard)
        self._last_kind = None
        self._trials = {}
        self._last_row = 0
        self._valid_count = 0

        self.distance = tk.StringVar(dashboard, "—")
        self.error = tk.StringVar(dashboard, "—")
        self.rate = tk.StringVar(dashboard, "—")
        self.count = tk.StringVar(dashboard, "0 / 0")
        self.export_info = tk.StringVar(dashboard)
        self._build(dashboard)

    def _build(self, parent):
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(1, weight=1)
        stats = ttk.Frame(parent, style="Panel.TFrame")
        stats.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        for column, (label, value) in enumerate((
            ("最近有效距离", self.distance), ("本轮绝对误差", self.error),
            ("全程有效刷新率", self.rate), ("有效 / 总读数", self.count),
        )):
            stats.columnconfigure(column, weight=1)
            metric = ttk.Frame(stats, style="Panel.TFrame", padding=(8, 2))
            metric.grid(row=0, column=column, sticky="ew")
            ttk.Label(metric, text=label, style="Muted.TLabel").pack(anchor="w")
            ttk.Label(metric, textvariable=value, style="Value.TLabel").pack(anchor="w", pady=(3, 0))

        tabs = self.result_tabs = ttk.Notebook(parent)
        tabs.grid(row=1, column=0, sticky="nsew")
        self.rows = self._table(tabs, "逐条数据", (
            ("序号", 44), ("来源", 74), ("距离 m", 66), ("误差 cm", 67),
            ("A→B dB", 66), ("B→A dB", 66), ("导频 dB", 70), ("结果", 100),
        ))
        self.rows.tag_configure("miss", foreground="#815023", background="#fcf2e8")
        self.summary = self._table(tabs, "本次摘要", (("指标", 155), ("结果", 220)))
        self.groups = self._table(tabs, "条件汇总", (
            ("方法与条件", 250), ("次数", 47), ("有效率", 65), ("误差均值 cm", 88),
            ("方差 cm²", 75), ("刷新率 Hz", 79),
        ))
        actions = ttk.Frame(parent, style="Panel.TFrame")
        actions.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        self.export_buttons = []
        for label, filename, writer in (
            ("导出逐轮 CSV", "逐轮测距.csv", write_rounds_csv),
            ("导出摘要 CSV", "实验摘要.csv", write_summaries_csv),
        ):
            button = ttk.Button(actions, text=label, state="disabled",
                                command=lambda name=filename, save=writer: self._export(name, save))
            button.pack(side="left", padx=(0, 8))
            self.export_buttons.append(button)
        ttk.Label(actions, textvariable=self.export_info, style="Muted.TLabel").pack(side="left")

    def _table(self, tabs, title, columns):
        frame = ttk.Frame(tabs, padding=(4, 5), style="Panel.TFrame")
        tabs.add(frame, text=title)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        ids = tuple(str(index) for index in range(len(columns)))
        table = ttk.Treeview(frame, columns=ids, show="headings", height=8)
        table.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(frame, orient="vertical", command=table.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(frame, orient="horizontal", command=table.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        for identifier, (heading, width) in zip(ids, columns):
            table.heading(identifier, text=heading)
            table.column(identifier, width=width, minwidth=width, anchor="w", stretch=True)
        return table

    def controls(self, parent, add_field):
        parent.columnconfigure(1, weight=1)
        add_field(parent, 0, 0, "实验类型", self.kind, choices=(DISTANCE, ORIENTATION, SIGNAL, REFRESH))
        self.reference_entry = add_field(parent, 1, 0, "距离真值 m", self.reference)
        add_field(parent, 2, 0, "目标朝向", self.orientation, choices=("未标注", "正对", "侧对", "背对"))
        add_field(parent, 3, 0, "重复编号", self.repeat)
        add_field(parent, 4, 0, "场景", self.scene)
        add_field(parent, 5, 0, "噪声条件", self.noise)

    def update_controls(self, active):
        kind = self.kind.get()
        if not active and kind != self._last_kind:
            if kind == ORIENTATION:
                self.reference.set("3")
            elif self._last_kind == ORIENTATION:
                self.reference.set("")
            self._last_kind = kind
        self.reference_entry.configure(state="disabled" if active or kind == REFRESH else "normal")

    def condition(self, role):
        kind = self.kind.get()
        reference = None
        if kind != REFRESH and (role == "anchor" or self.reference.get().strip()):
            try:
                reference = float(self.reference.get())
            except ValueError as exc:
                raise ValueError("请填写实际测得的距离真值（米）。") from exc
            if reference <= 0:
                raise ValueError("距离真值必须大于 0。")
        orientation = self.orientation.get()
        if kind == ORIENTATION and role == "anchor" and orientation == "未标注":
            raise ValueError("请为朝向实验选择正对、侧对或背对。")
        try:
            repeat = int(self.repeat.get())
        except ValueError as exc:
            raise ValueError("重复编号必须是正整数。") from exc
        return TrialCondition(
            kind, reference, "" if orientation == "未标注" else orientation, repeat,
            self.scene.get().strip(), self.noise.get().strip(),
        )

    def begin(self, _condition):
        self._last_row = self._valid_count = 0
        for variable in (self.distance, self.error, self.rate):
            variable.set("—")
        self.count.set("0 / 0")
        self.export_info.set("")
        for table in (self.rows, self.summary):
            table.delete(*table.get_children())
        self.result_tabs.select(0)

    def record(self, row):
        if row.distance_m is not None:
            self.distance.set(number(row.distance_m, "m", 3))
            self._valid_count += 1
        error_cm = _scale(row.absolute_error_m, 100)
        self.error.set(number(error_cm, "cm"))
        self.count.set(f"{self._valid_count} / {row.round_id}")
        reason = REASONS.get(row.reason, row.reason or "有效")
        item = self.rows.insert("", "end", values=(
            row.round_id, SOURCES[row.source], number(row.distance_m, digits=3), number(error_cm),
            number(row.snr_a_to_b_db), number(row.snr_b_to_a_db), number(row.pilot_snr_db), reason,
        ), tags=("miss",) if row.distance_m is None else ())
        self.rows.see(item)
        self._last_row = row.round_id

    def finish(self, snapshot, path):
        if not snapshot.finished:
            return
        for row in snapshot.rounds:
            if row.round_id > self._last_row:
                self.record(row)
        stats = snapshot.summary()
        self.rate.set(number(stats.effective_hz, "Hz"))
        values = (
            ("实验条件", _group_label(snapshot)),
            ("重复编号", snapshot.condition.repeat),
            ("测量时长", number(stats.duration_s, "s")),
            ("有效 / 总读数", f"{stats.valid_rounds} / {stats.total_rounds}"),
            ("有效率", _percent(stats.valid_fraction)),
            ("全程有效刷新率", number(stats.effective_hz, "Hz")),
            ("绝对误差均值", number(_scale(stats.mean_absolute_error_m, 100), "cm")),
            ("绝对误差样本方差", number(_scale(stats.absolute_error_variance_m2, 10000), "cm²")),
            ("A→B 平均信噪比", _snr(stats.mean_snr_a_to_b_db, stats.snr_a_to_b_count)),
            ("B→A 平均信噪比", _snr(stats.mean_snr_b_to_a_db, stats.snr_b_to_a_count)),
        )
        for row in values:
            self.summary.insert("", "end", values=row)
        self.result_tabs.select(1)
        self._trials[path] = snapshot
        trials = self._trials.values()
        groups = summarize_groups(trials, key=_group_key)
        labels = {_group_key(trial): _group_label(trial) for trial in trials}
        self.groups.delete(*self.groups.get_children())
        for key, group in groups.items():
            self.groups.insert("", "end", values=(
                labels[key], group.trial_count, _percent(group.valid_fraction),
                number(_scale(group.mean_absolute_error_m, 100)),
                number(_scale(group.absolute_error_variance_m2, 10000)), number(group.effective_hz),
            ))
        for button in self.export_buttons:
            button.configure(state="normal")

    def _export(self, filename, writer):
        destination = filedialog.asksaveasfilename(
            parent=self.root, initialfile=filename, defaultextension=".csv",
            filetypes=(("CSV 文件", "*.csv"),),
        )
        if destination:
            try:
                writer(destination, self._trials.values())
            except OSError as exc:
                self.export_info.set(f"导出失败：{exc}")
            else:
                self.export_info.set(f"已导出 {Path(destination).name}")


def _scale(value, factor):
    return None if value is None else value * factor


def _percent(value):
    return "—" if value is None else f"{100 * value:.1f}%"


def _snr(value, count):
    return "—" if value is None else f"{value:.2f} dB（{count} 轮）"


def _group_key(trial):
    c = trial.condition
    settings = {"audio_mode": "duplex", **trial.settings}
    parameters = tuple((name, value) for name, value in sorted(settings.items()) if name.startswith(
        ("chirp_", "audio_", "a_self_", "b_self_", "sound_speed_", "round_gap", "phase_",
         "distance_offset_"),
    ))
    return (
        settings.get("method"), settings.get("role"), settings.get("scheduling"),
        settings.get("target_device"),
        c.experiment, c.reference_m,
        c.orientation, c.scene, c.noise_condition, parameters,
    )


def _group_label(trial):
    c, settings = trial.condition, trial.settings
    schedule = {"pipeline": "流水线", "serial": "串行"}.get(settings.get("scheduling"))
    parts = [settings.get("method", "BeepBeep")]
    if settings.get("target_device") == "android":
        parts.append("安卓手机")
    if settings.get("audio_mode") == "split":
        parts.append("分离录放")
    offset = settings.get("distance_offset_m", 0.0)
    if offset:
        parts.append(f"补偿 {offset:+g} m")
    if schedule is not None:
        parts.append(schedule)
    parts.append(c.experiment)
    if c.reference_m is not None:
        parts.append(f"{c.reference_m:g} m")
    parts.extend(label for label in (c.orientation, c.scene, c.noise_condition) if label)
    if c.experiment == SIGNAL:
        parts.append(
            f"{settings['chirp_start_hz']:g}–{settings['chirp_end_hz']:g} Hz"
            f" · {settings['chirp_duration_ms']:g} ms · 振幅 {settings['chirp_amplitude']:g}"
        )
    return " · ".join(parts)
