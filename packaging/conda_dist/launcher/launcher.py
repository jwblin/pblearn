"""Finds the conda environment the installer created, then runs the
real, unfrozen GUI inside it -- with no visible console, matching the
legacy all-in-one binary's own behavior.

Deliberately uses ``conda run -n <env_name> --no-capture-output``
rather than invoking ``env_python()`` by path directly -- confirmed
directly, twice (once on real Windows 11 hardware, once again on this
project's own dev machine), that only a real conda activation (which
``conda run`` performs) puts ``java`` on ``PATH`` and sets
``JAVA_HOME``; a bare by-path ``python.exe`` call leaves it
unfindable. (OCR's own ``paddleocr``/``paddlepaddle`` need no
external binary or ``PATH`` entry at all, unlike the Tesseract this
replaced -- this activation requirement is purely about Java now.)

The GUI process's own stdout/stderr are captured and written to
:func:`common.launcher_log_path` every run, and a nonzero exit shows
a native alert pointing at that log -- confirmed directly as a real
gap on a real Windows machine: a broken install (a real
``ModuleNotFoundError`` inside the ``conda run``'d process) produced
no window, no console, no dialog, and no event-log entry at all,
completely indistinguishable from the user simply not having clicked
anything.
"""

import os
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox

from ..common import (
    conda_exe,
    env_exists,
    launcher_log_path,
    read_install_record,
)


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


def _subprocess_env(root):
    """``os.environ``, with ``<root>/bin`` prepended to ``PATH`` on
    POSIX (a no-op on Windows, which has no equivalent mechanism) --
    needed for the exact same reason :func:`install.create_environment`
    needs it (see that function's own ``_conda_env_vars`` docstring):
    ``conda_exe(root)`` is itself a ``#!/usr/bin/env python`` script
    on POSIX, confirmed directly -- so *every* invocation of it,
    launch time included, needs a ``python`` resolvable via ``PATH``,
    which nothing in this process's own inherited environment
    otherwise guarantees.

    Confirmed directly to matter in two different ways, not just
    one: with no ``python`` anywhere on ``PATH`` at all (a genuinely
    fresh machine), the launch fails outright
    ("/usr/bin/env: 'python': No such file or directory"). More
    subtly, if *some other* ``python`` happens to be resolvable via
    ``PATH`` (e.g. an unrelated, already-installed Anaconda) that
    isn't this installation's own, ``conda_exe(root)`` still runs --
    but conda's own CLI derives its install root from whichever
    Python actually executed it, so it silently resolves environments
    under *that other* installation instead of ``root``, producing a
    confusing ``EnvironmentLocationNotFound`` naming the wrong path
    entirely, not an obviously-PATH-related error.
    """
    if sys.platform == "win32":
        return None

    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(
        [os.path.join(root, "bin"), env.get("PATH", "")]
    )

    return env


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

    result = subprocess.run(
        _run_command(root, env_name),
        capture_output=True,
        text=True,
        env=_subprocess_env(root),
        **_no_window_kwargs(),
    )

    log_path = launcher_log_path()
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(result.stdout or "")
        f.write(result.stderr or "")

    # A real pblearn.gui session normally runs for a while and exits
    # 0 when the user closes the window -- confirmed directly on a
    # real Windows machine that a *silent*, instant, code-0 exit can
    # also mean the GUI never actually started (previously
    # swallowed, with nothing visible anywhere, by a real
    # ModuleNotFoundError). Flagging strictly on a nonzero exit code
    # is deliberately simple rather than trying to guess "too fast to
    # be real" -- the log file is there for exactly the cases this
    # check alone can't catch.
    if result.returncode != 0:
        _show_alert(
            "pblearn didn't start correctly (exit code %d).\n\n"
            "Log: %s" % (result.returncode, log_path)
        )
