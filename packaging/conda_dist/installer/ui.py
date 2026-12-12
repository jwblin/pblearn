"""The installer's ``tkinter`` (stdlib) progress window.

Chosen over any richer GUI toolkit because this binary's own
PyInstaller freeze has almost no native surface at all -- unlike the
GUI's own ``pywebview``-based window, `tkinter` carries essentially
none of the native-dependency fragility that made the legacy
all-in-one binary so hard to get right.

:func:`run_installer_ui` drives :func:`.install.run_install` from a
background thread (so the window keeps repainting during a
multi-minute conda solve) via a thread-safe ``queue.Queue``, polled by
the main thread's own `tkinter` event loop -- never touched directly
from the background thread, since `tkinter` is not thread-safe.
"""

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .install import run_install

_POLL_MS = 100


class _InstallerWindow:
    """The installer's single window: a status label, a progress
    bar, and a scrolling log of conda/pip's own streamed output.
    """

    def __init__(self, root):
        """Builds the widgets and starts polling the progress queue;
        does not itself start the install -- see
        :func:`run_installer_ui`.
        """
        self.root = root
        root.title("Installing pblearn")
        root.geometry("520x360")

        self.status_var = tk.StringVar(value="Starting...")
        status_label = ttk.Label(root, textvariable=self.status_var)
        status_label.pack(fill="x", padx=12, pady=(12, 4))

        self.progress = ttk.Progressbar(root, mode="determinate")
        self.progress.pack(fill="x", padx=12, pady=(0, 8))

        log_frame = ttk.Frame(root)
        log_frame.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        self.log_text = tk.Text(log_frame, state="disabled", wrap="word")
        scrollbar = ttk.Scrollbar(
            log_frame, command=self.log_text.yview, orient="vertical"
        )
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def set_status(self, text):
        """Updates the single-line status message above the log."""
        self.status_var.set(text)

    def set_progress(self, fraction):
        """Sets the progress bar to ``fraction`` (0..1)."""
        self.progress["value"] = fraction * 100

    def append_log(self, text):
        """Appends one line to the scrolling log, auto-scrolling to
        the bottom so the latest conda/pip output is always visible.
        """
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.configure(state="disabled")
        self.log_text.see("end")

    def show_done(self):
        """Switches the status line to a finished state."""
        self.set_status("Done -- you can close this window.")
        self.progress["value"] = 100

    def show_error(self, message):
        """Pops a native error dialog, since a failed install needs
        the user's attention even if they've looked away from the
        log.
        """
        messagebox.showerror("pblearn install failed", message)


def run_installer_ui(environment_yml_path, launcher_payload_path):
    """Opens the progress window and runs the installer in a
    background thread, blocking until the window is closed.
    """
    root = tk.Tk()
    window = _InstallerWindow(root)
    events = queue.Queue()

    def worker():
        """Runs the headless install, posting every status update
        onto ``events`` instead of touching any widget directly.
        """
        try:
            run_install(
                environment_yml_path,
                launcher_payload_path,
                on_progress=lambda frac: events.put(("progress", frac)),
                on_line=lambda text: events.put(("line", text)),
            )
            events.put(("done", None))
        except Exception as exc:  # noqa: BLE001 -- surfaced to the user
            events.put(("error", str(exc)))

    def poll():
        """Drains whatever events arrived since the last poll and
        applies them to the window, then reschedules itself -- the
        only code in this module allowed to touch `tkinter` widgets
        from outside the main thread's own call stack.
        """
        try:
            while True:
                kind, payload = events.get_nowait()
                if kind == "progress":
                    window.set_progress(payload)
                elif kind == "line":
                    window.set_status(payload)
                    window.append_log(payload)
                elif kind == "done":
                    window.show_done()
                    return
                elif kind == "error":
                    window.show_error(payload)
                    return
        except queue.Empty:
            pass
        root.after(_POLL_MS, poll)

    threading.Thread(target=worker, daemon=True).start()
    root.after(_POLL_MS, poll)
    root.mainloop()
