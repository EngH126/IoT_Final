"""Shared colors and widget styles for both desktop modes."""

from tkinter import ttk


FONT = "Microsoft YaHei UI"
BG = "#edf2f7"
PANEL = "#ffffff"
INK = "#14263b"
MUTED = "#4e6379"
NAVY = "#152e48"
ACCENT = "#146968"


def install(root):
    root.configure(background=BG)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=(FONT, 10), foreground=INK)
    style.configure("TFrame", background=BG)
    style.configure("Panel.TFrame", background=PANEL)
    style.configure("Panel.TLabel", background=PANEL)
    style.configure("Muted.TLabel", background=PANEL, foreground=MUTED)
    style.configure("Section.TLabel", background=PANEL, font=(FONT, 14, "bold"))
    style.configure("Value.TLabel", background=PANEL, foreground=ACCENT, font=(FONT, 16, "bold"))
    style.configure("Panel.TRadiobutton", background=PANEL)
    style.map("Panel.TRadiobutton", background=[("active", PANEL)])
    style.configure("TButton", padding=(10, 7))
    style.configure("Action.TButton", background=ACCENT, foreground="white", padding=(12, 8))
    style.map("Action.TButton",
              background=[("disabled", "#dce5eb"), ("active", "#105351")],
              foreground=[("disabled", MUTED)])
    style.configure("Mode.TButton", background="#e5edf5", foreground=NAVY,
                    padding=14, font=(FONT, 18, "bold"))
    style.map("Mode.TButton", background=[("active", "#d5e4f0")])
    style.configure("TNotebook", background=PANEL, borderwidth=0)
    style.configure("TNotebook.Tab", padding=(9, 6))
    style.map("TNotebook.Tab", background=[("selected", "#e2eef1")])
    style.configure("Treeview", rowheight=27, background=PANEL, fieldbackground=PANEL)
    style.configure("Treeview.Heading", font=(FONT, 9, "bold"), background="#e8eff5")


def number(value, unit="", digits=2):
    return "—" if value is None else f"{value:.{digits}f}{' ' + unit if unit else ''}"
