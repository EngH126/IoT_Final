"""Launch the acoustic ranging classroom display."""

import argparse
from pathlib import Path
import tkinter as tk

from .window import RecordingWindow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("classroom",), help="Launch the classroom display (the default).")
    parser.add_argument("--file", type=Path, help="Select a CLI recording, including a live file that will be created.")
    parser.add_argument("--debug-b", action="store_true", help="Record the classroom anchor's B sweep diagnostics.")
    args = parser.parse_args()
    root = tk.Tk()
    RecordingWindow(root, args.file, debug_b=args.debug_b)
    root.mainloop()


if __name__ == "__main__":
    main()
