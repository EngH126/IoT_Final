"""Large readouts for live distance and effective refresh rate."""

import tkinter as tk

from metrics import TrialCondition

from .theme import ACCENT, FONT, INK, number


class ClassroomView:
    def __init__(self, dashboard):
        self.distance = tk.StringVar(dashboard, "—")
        self.rate = tk.StringVar(dashboard, "—")
        distance_card, _ = self._card(dashboard, "最近有效距离", self.distance, "#e8f4f2", ACCENT)
        distance_card.pack(fill="both", expand=True, pady=(0, 10))
        rate_card, self.rate_heading = self._card(
            dashboard, "有效测距刷新率（近 5 秒）", self.rate, "#e8eef8", "#245183",
        )
        rate_card.pack(fill="both", expand=True)

    def _card(self, parent, title, value, background, accent):
        card = tk.Frame(parent, bg=background, padx=24, pady=14)
        card.rowconfigure(0, weight=1)
        content = tk.Frame(card, bg=background)
        content.grid(row=0, column=0, sticky="w")
        heading = tk.Label(content, text=title, bg=background, fg=INK, font=(FONT, 15, "bold"))
        heading.pack(anchor="w")
        tk.Label(content, textvariable=value, bg=background, fg=accent,
                 font=(FONT, 40, "bold")).pack(anchor="w")
        return card, heading

    def condition(self, _role):
        return TrialCondition("课堂展示")

    def begin(self, _condition):
        self.distance.set("—")
        self.rate.set("—")
        self.rate_heading.configure(text="有效测距刷新率（近 5 秒）")

    def record(self, row):
        if row.distance_m is not None:
            self.distance.set(number(row.distance_m, "m", 3))

    def tick(self, trial):
        self.rate.set(number(trial.recent_hz(), "Hz"))

    def finish(self, snapshot):
        if snapshot.finished:
            self.rate.set(number(snapshot.summary().effective_hz, "Hz"))
            self.rate_heading.configure(text="有效测距刷新率（全程平均）")
