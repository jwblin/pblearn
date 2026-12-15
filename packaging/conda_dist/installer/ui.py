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

import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from ..common import install_log_path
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

        # Not packed until show_done()/show_error() reveal it -- an
        # explicit button rather than auto-closing, so the user can
        # still read the final log line before dismissing the
        # window. Previously there was no way to close this window
        # at all except the OS's own title-bar control, confirmed
        # directly as confusing on a real Windows run (the window
        # just sat there once "Done." appeared, with nothing in the
        # window itself suggesting how to proceed).
        #
        # os._exit(0), not root.destroy(): a real macOS run reported
        # the installer process surviving its own error window being
        # closed, needing SIGKILL (a plain SIGTERM was ignored) --
        # the exact same class of bug the legacy GUI's own
        # exit_app() hit three times before a hard os._exit(0) fixed
        # it for good (see wiki/architecture/gui.md's own Follow-on):
        # a graceful shutdown path can race or get stuck on something
        # downstream of the button press, while a hard process exit
        # can't, by construction. Nothing here is buffered for a
        # graceful shutdown to flush -- the log file is already
        # closed by the time this button is ever shown -- so there's
        # nothing a hard exit loses that root.destroy() would have
        # saved.
        self.close_button = ttk.Button(
            root, text="Close", command=lambda: os._exit(0)
        )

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
        """Switches the status line to a finished state and reveals
        the Close button.

        "You may close this window", not just "Done." -- most
        installers stay open after a normal, successful finish
        (requested directly, after reflecting on it), rather than
        implying the window should disappear on its own.
        """
        self.set_status("Done. You may close this window.")
        self.progress["value"] = 100
        self.close_button.pack(pady=(0, 12))

    def show_error(self, message):
        """Pops a native error dialog, since a failed install needs
        the user's attention even if they've looked away from the
        log, then reveals the Close button on the main window too --
        otherwise it's left sitting open with no way to dismiss it
        once the dialog itself is closed.
        """
        messagebox.showerror(
            "pblearn install failed",
            message + "\n\nFull log: " + install_log_path(),
        )
        self.close_button.pack(pady=(0, 12))


def run_installer_ui(
    environment_yml_path, pblearn_source_path, launcher_payload_path
):
    """Opens the progress window and runs the installer in a
    background thread, blocking until the window is closed.

    Every line also goes to a persistent log file
    (:func:`common.install_log_path`) as it arrives, not just the
    window's own in-memory, closed-when-the-window-closes log --
    confirmed directly as a real gap: a real Windows run completed
    looking entirely normal while silently leaving a broken
    environment behind, discoverable afterward only because a
    separate diagnostic pass happened to still have the window's own
    log visible at the time.
    """
    root = tk.Tk()
    window = _InstallerWindow(root)
    events = queue.Queue()
    log_path = install_log_path()
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    log_file = open(log_path, "w", encoding="utf-8")

    def worker():
        """Runs the headless install, posting every status update
        onto ``events`` instead of touching any widget directly, and
        writing it straight to ``log_file`` too.
        """

        def on_line(text):
            """Relays one line of install output to both the log
            file and the progress window.
            """
            log_file.write(text + "\n")
            log_file.flush()
            events.put(("line", text))

        try:
            run_install(
                environment_yml_path,
                pblearn_source_path,
                launcher_payload_path,
                on_progress=lambda frac: events.put(("progress", frac)),
                on_line=on_line,
            )
            events.put(("done", None))
        except Exception as exc:  # noqa: BLE001 -- surfaced to the user
            log_file.write("ERROR: %s\n" % exc)
            log_file.flush()
            events.put(("error", str(exc)))
        finally:
            log_file.close()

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
