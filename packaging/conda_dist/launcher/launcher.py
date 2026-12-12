"""Finds the conda environment the installer created, then runs the
real, unfrozen GUI inside it -- silently, with no visible console,
matching the legacy all-in-one binary's own behavior.

Deliberately uses ``conda run -n <env_name> --no-capture-output``
rather than invoking ``env_python()`` by path directly -- confirmed
directly, twice (once on real Windows 11 hardware, once again on this
project's own dev machine), that only a real conda activation (which
``conda run`` performs) puts ``java``/``tesseract`` on ``PATH`` and
sets ``JAVA_HOME``; a bare by-path ``python.exe`` call leaves them
unfindable.
"""

import subprocess
import sys
import tkinter as tk
from tkinter import messagebox

from ..common import conda_exe, env_exists, read_install_record


def _show_alert(message):
    """A native alert dialog with no other window needed -- used
    only for the "please run the installer first" case; the normal
    launch path never shows anything, console or window, of its own.
    """
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("pblearn", message)
    root.destroy()


def _no_window_kwargs():
    """Subprocess kwargs suppressing a visible console window on
    Windows -- **unverified on real hardware**, flagged as an open
    risk in the Phase 1 plan; POSIX needs nothing extra since
    ``conda run`` itself has no console window to suppress.
    """
    if sys.platform != "win32":
        return {}
    return {
        "creationflags": subprocess.CREATE_NO_WINDOW,
    }


def _run_command(root, env_name):
    """The ``conda run`` invocation launching the real GUI.

    Windows' ``conda.bat`` is a batch file, not a directly executable
    binary -- wrapped in ``cmd /c`` so ``subprocess.run`` can invoke
    it without ``shell=True`` (which would otherwise show its own
    console window). This wrapping is one of the plan's explicitly
    flagged, not-yet-verified-on-real-hardware risks.
    """
    cmd = [
        conda_exe(root),
        "run",
        "-n",
        env_name,
        "--no-capture-output",
        "python",
        "-m",
        "pblearn.gui",
    ]
    if sys.platform == "win32":
        return ["cmd", "/c"] + cmd
    return cmd


def main():
    """Launches pblearn's GUI from its installed conda environment,
    or shows an alert if the installer hasn't been run yet.
    """
    record = read_install_record()
    if record is None:
        _show_alert(
            "pblearn isn't installed yet. Please run the pblearn "
            "installer first."
        )
        return

    root, env_name = record
    if not env_exists(root, env_name):
        _show_alert(
            "pblearn's installed environment is missing. Please "
            "run the pblearn installer again to repair it."
        )
        return

    subprocess.run(_run_command(root, env_name), **_no_window_kwargs())
