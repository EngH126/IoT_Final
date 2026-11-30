"""Select a mode and launch the acoustic ranging workbench."""

import argparse
import tkinter as tk
from tkinter import ttk

from .theme import install
from .window import MODE_TITLES, TITLE, ExperimentWindow


def choose_mode(root):
    root.title(TITLE)
    root.geometry("640x200")
    root.minsize(500, 160)
    install(root)
    launcher = ttk.Frame(root, style="Panel.TFrame", padding=22)
    launcher.pack(padx=16, pady=16, fill="both", expand=True)
    launcher.columnconfigure((0, 1), weight=1, uniform="modes")
    launcher.rowconfigure(0, weight=1)

    def launch(mode):
        launcher.destroy()
        ExperimentWindow(root, mode)

    for column, (mode, title) in enumerate(MODE_TITLES.items()):
        ttk.Button(
            launcher, text=title, style="Mode.TButton",
            command=lambda selected=mode: launch(selected),
        ).grid(row=0, column=column, sticky="nsew", padx=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=MODE_TITLES, help="Skip the startup mode selection.")
    args = parser.parse_args()
    root = tk.Tk()
    if args.mode:
        ExperimentWindow(root, args.mode)
    else:
        choose_mode(root)
    root.mainloop()


if __name__ == "__main__":
    main()
