"""Select a mode and launch the acoustic ranging workbench."""

import argparse
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from .theme import install
from .window import MODE_TITLES, TITLE, RecordingWindow


def choose_mode(root, path, debug_b=False):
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
        RecordingWindow(root, mode, path, debug_b=debug_b)

    for column, (mode, title) in enumerate(MODE_TITLES.items()):
        ttk.Button(
            launcher, text=title, style="Mode.TButton",
            command=lambda selected=mode: launch(selected),
        ).grid(row=0, column=column, sticky="nsew", padx=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=MODE_TITLES, help="Skip the startup mode selection.")
    parser.add_argument("--file", type=Path, help="Select a CLI recording, including a live file that will be created.")
    parser.add_argument("--debug-b", action="store_true", help="Record the classroom anchor's B sweep diagnostics.")
    args = parser.parse_args()
    root = tk.Tk()
    if args.mode:
        RecordingWindow(root, args.mode, args.file, debug_b=args.debug_b)
    else:
        choose_mode(root, args.file, debug_b=args.debug_b)
    root.mainloop()


if __name__ == "__main__":
    main()
