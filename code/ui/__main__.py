"""Launch the acoustic ranging workbench."""

import argparse
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from .lab import LabWindow
from .theme import install
from .window import TITLE, RecordingWindow


def choose_mode(root):
    root.title(TITLE)
    root.geometry("580x180")
    install(root)
    frame = ttk.Frame(root, padding=20)
    frame.pack(fill="both", expand=True)

    def launch(window_class):
        frame.destroy()
        window_class(root)

    for title, window_class in (("课堂展示", RecordingWindow), ("实验记录", LabWindow)):
        button = ttk.Button(frame, text=title, style="Action.TButton",
                            command=lambda selected=window_class: launch(selected))
        button.pack(side="left", fill="both", expand=True, padx=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("classroom", "experiment"), help="Skip the screen for choosing a mode.")
    parser.add_argument("--file", type=Path, help="Select a CLI recording, including a live file that will be created.")
    parser.add_argument("--debug-b", action="store_true", help="Record the classroom anchor's B sweep diagnostics.")
    args = parser.parse_args()
    if args.mode == "experiment" and (args.file is not None or args.debug_b):
        parser.error("--file and --debug-b are for classroom mode.")
    root = tk.Tk()
    if args.mode == "experiment":
        LabWindow(root)
    elif args.mode == "classroom" or args.file is not None or args.debug_b:
        RecordingWindow(root, args.file, debug_b=args.debug_b)
    else:
        choose_mode(root)
    root.mainloop()


if __name__ == "__main__":
    main()
