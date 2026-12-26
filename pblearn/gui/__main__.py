"""``python3 -m pblearn.gui``: a minimal desktop GUI vertical slice.

Shows one real question at a time, grades real answers against the
same Library/Store the CLI uses, and lists the current plan's
questions read-only. The mockup's interactive concept-tree Plan pane
and its unsubmitted-draft confirm dialog are deliberately not ported
yet -- see wiki/decisions/gui-practice-screen-layout.md for that
mockup and this slice's scope.
"""

import argparse
import ctypes
import functools
import http.server
import os
import pathlib
import sys
import threading

if sys.platform.startswith("linux"):
    # Must run before `import webview` below -- a real, confirmed
    # fix for a real bug, not a defensive guess. On Linux, pywebview
    # uses PyQt6-WebEngine (see pip_install_webview_stack() in
    # packaging/conda_dist/installer/install.py); its own Qt6
    # libraries resolve their *own* dependency on `libharfbuzz.so.0`
    # to Ubuntu's *system* copy (confirmed directly: a real Ubuntu
    # 22.04 ships harfbuzz 2.7.4, which this environment's own
    # conda-forge harfbuzz -- 15.2.0 -- superseded specifically
    # because the newer one exports `hb_ft_font_get_ft_face`, which
    # 2.7.4 does not). Once Qt loads the system copy under that
    # soname -- which happens automatically the moment a real window
    # is created, well before any OCR call -- any *later* code in the
    # same process that also needs `libharfbuzz.so.0` (matplotlib's
    # own `libraqm.so.0` dependency, pulled in as a surprising
    # transitive import inside paddleocr's own package __init__, via
    # paddlex's unrelated anomaly_detection submodule) reuses that
    # same already-loaded, wrong copy instead of loading this
    # environment's own -- confirmed directly, this is exactly what
    # produced a real `OcrError` on every `code_handwritten` upload:
    # "ImportError: ...libraqm.so.0: undefined symbol:
    # hb_ft_font_get_ft_face". Explicitly loading this environment's
    # own harfbuzz first, with `RTLD_GLOBAL` so its symbols are
    # registered process-wide (not just for this one ctypes handle),
    # makes Qt's own later resolution reuse *this* correct copy
    # instead -- confirmed directly to fix the exact failure, via a
    # real pywebview/Qt window calling the real OCR code path.
    # `LD_PRELOAD` was tried first and rejected: it's inherited by
    # Qt WebEngine's own child renderer process too, which needs its
    # *own* different, self-consistent bundled library set (breaking
    # that process instead, confirmed directly) -- this ctypes-based
    # preload only affects this one process, never propagating to
    # any child process the way an environment variable would.
    # Windows (WebView2) and macOS (WKWebView) need no such fix --
    # neither bundles its own Chromium/harfbuzz the way
    # PyQt6-WebEngine does, so this conflict can't occur there.
    try:
        ctypes.CDLL(
            os.path.join(sys.prefix, "lib", "libharfbuzz.so.0"),
            mode=ctypes.RTLD_GLOBAL,
        )
    except OSError:
        pass

import webview

from .. import clone
from ..library import LibraryError
from ..rc import RCError
from ..store import default_home
from .bridge import Api, _open_home

STATIC_DIR = pathlib.Path(__file__).parent / "static"


def _start_local_server():
    """Serve ``static/`` over 127.0.0.1 on an ephemeral port, in a
    daemon thread; return ``(server, port)``.

    A real HTTP origin (not ``file://``) is needed so the frontend's
    KaTeX webfonts load without being blocked by CORS -- the same
    reason ``gui_experiments/pywebview_demo.py`` does this.
    """
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(STATIC_DIR)
    )
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    return server, server.server_address[1]


def _redirect_stderr_to_log(home):
    """Redirect the process's stderr to ``<home>/gui.log``, truncated
    fresh each launch, so there's somewhere for it to go once the GUI
    is packaged as a distributable binary with no terminal at all.

    Redirects the real OS file descriptor (:func:`os.dup2` onto fd 2),
    not just Python's own ``sys.stderr`` object: most of what this is
    for -- pywebview's GTK-import fallback traceback, libGL/Mesa
    driver errors, Qt platform warnings, and its own
    ``window.native``-introspection noise (see
    wiki/architecture/gui.md's "Environment gotcha" section) -- comes
    from native libraries writing straight to fd 2, which reassigning
    ``sys.stderr`` alone would not catch. Never restored: the rest of
    the process's life is exactly what this noise needs to stay out
    of a terminal for.
    """
    path = os.path.join(home, "gui.log")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    os.dup2(fd, sys.stderr.fileno())
    os.close(fd)


def _confirm_exit(api):
    """``window.events.closing`` handler: ask before closing if there's
    an unsubmitted answer or unsaved Settings-modal changes that would
    be lost -- the *native* close button's only path (the rail's own
    Exit button asks in JS instead, before ever calling
    :meth:`~pblearn.gui.bridge.Api.exit_app`; see ``app.js``'s own
    handler and the wiki section below for why).

    Reads ``api.dirty_answer``/``api.dirty_module_settings`` rather
    than asking the frontend directly -- this handler runs
    synchronously on the GUI thread, and ``evaluate_js`` from there
    would risk deadlocking against that same thread.

    ``create_confirmation_dialog`` itself is only safe to call from
    here on Windows: confirmed directly from pywebview 6.2.1's own
    installed source (not assumed), its Cocoa (macOS) and GTK (Linux)
    implementations both schedule the actual native dialog onto this
    same GUI thread (``AppHelper.callAfter``/``glib.idle_add``) and
    then block this thread on a ``Semaphore`` waiting for it -- a
    real, unconditional deadlock when called from the thread that
    would need to be free to run that scheduled work, not a
    theoretical one (confirmed by a real user's "spinning pinwheel of
    death," needing a Force Quit). Windows's own implementation
    (``WinForms.MessageBox.Show``) is a genuine nested native message
    loop instead, the same safety property Qt's ``exec()`` has (if
    pblearn ever ran on Qt) -- so only ``win32`` reaches the dialog at
    all; macOS/Linux just let the native close proceed without
    asking, rather than hang the whole app. See
    wiki/architecture/gui.md's "Exit confirmation" section for the
    full finding. Returning ``False`` cancels the close.
    """
    if not (api.dirty_answer or api.dirty_module_settings):
        return True

    if sys.platform != "win32":
        return True

    return api._window.create_confirmation_dialog(
        "Exit pblearn?",
        "You have an unsubmitted answer or unsaved settings that "
        "will be lost if you exit. Exit anyway?",
    )


def _set_windows_titlebar_color(window):
    """``window.events.shown`` handler, Windows only: colors the
    native title bar a light gray, matching Linux's own native look.

    Reported directly: a real user noticed Windows' title bar reads
    as plain white, giving no visible boundary between it and
    pblearn's own near-white content -- unlike Ubuntu, where it
    already renders in the desktop theme's own light gray (nothing
    pblearn sets there either; that's just Linux's own native look).
    macOS needs its own, separate fix too -- see
    ``_set_macos_titlebar_color`` below; an initial read of pywebview's
    installed ``platforms/cocoa.py`` looked like it already handled
    this for free, but a real user's screenshot proved that wrong.
    Windows has no equivalent at all: pywebview's own ``platforms/
    winforms.py`` only ever calls ``DwmSetWindowAttribute`` to toggle
    the dark/light *theme* (attributes 20 and 38,
    ``update_title_bar_theme()``), never to set an explicit color, so
    Windows' own default (plain white in Light Mode) is what shows
    through untouched.

    ``#E1E4EA`` is this project's own existing ``--border`` CSS token
    (``style.css``) -- reused here, not a new color invented just for
    this, so the title bar reads as one more extension of the app's
    already-established palette rather than something bolted on.

    ``DWMWA_CAPTION_COLOR`` (attribute 35) is the only public,
    documented Win32 API for this, and it is Windows 11 (build 22000)
    *only* -- there is no supported way to recolor a native title bar
    on Windows 10 at all. The call there returns a failure HRESULT
    rather than raising, so this silently does nothing on an
    unsupported system instead of guessing at a workaround: a plain
    white title bar on Windows 10 stays exactly as it already is, not
    worse.

    Bound to ``events.shown``, not run right after ``create_window()``
    returns: ``window.native`` (the real ``System.Windows.Forms.Form``
    -- confirmed from pywebview's own ``winforms.py``) only has a
    realized native ``Handle`` once the window has actually been
    shown, not merely constructed. The ``window`` parameter name
    itself (not ``api``/``_window``) is what makes pywebview's own
    ``Event.set()`` pass the real window object in automatically --
    confirmed directly from its installed ``event.py`` -- no
    ``functools.partial`` binding needed the way ``events.closing``
    (above) needs for ``api``.

    Not confirmed on a real Windows machine -- written from
    pywebview's own installed source and Win32 API documentation, not
    hands-on testing (this sandbox has no Windows access); please
    confirm this actually looks right the next time pblearn runs for
    real on Windows.
    """
    if sys.platform != "win32":
        return

    try:
        hwnd = window.native.Handle.ToInt32()
        dwmwa_caption_color = 35
        # COLORREF is 0x00BBGGRR, not the usual 0xRRGGBB.
        colorref = ctypes.c_int(0x00EAE4E1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd,
            dwmwa_caption_color,
            ctypes.byref(colorref),
            ctypes.sizeof(colorref),
        )
    except Exception:
        pass


def _set_macos_titlebar_color(window):
    """``window.events.shown`` handler, macOS only: gives the native
    title bar a persistent light gray, matching Linux's own native
    look, via the window's own public ``backgroundColor``/
    ``titlebarAppearsTransparent`` properties.

    Reported directly, with a screenshot, then confirmed wrong by a
    real user on a real Mac: an earlier version of this fix
    (``setNeedsDisplay_`` on the private view
    ``contentView().superview().subviews().lastObject()``, the same
    one pywebview 6.2.1's own installed ``platforms/cocoa.py`` colors
    with ``NSColor.windowBackgroundColor()`` at window-creation time)
    looked right from reading pywebview's source alone, but still
    needed a mouse hover over the title bar to actually turn gray --
    the forced repaint didn't fix it either. Rather than keep guessing
    at *why* that private, undocumented view only repaints on hover,
    this switches to a public, documented pair of ``NSWindow``
    properties instead: setting ``titlebarAppearsTransparent`` removes
    the system's own translucent title bar material entirely, so
    whatever color the window's own ``backgroundColor`` is shows
    through in its place -- normal window-chrome compositing, not a
    private view that needs a specific redraw trigger to catch up.

    ``#E1E4EA`` is this project's own existing ``--border`` CSS token
    (``style.css``), the same color ``_set_windows_titlebar_color``
    uses -- one consistent boundary color across platforms, not two
    different grays. Built via
    ``AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_``, the exact
    call pywebview's own ``cocoa.py`` uses internally
    (``BrowserView.nscolor_from_hex``) -- not relied on directly since
    that's a private class, but the same public AppKit call.
    ``AppKit`` itself is only imported here, inside the ``darwin``
    branch -- it isn't installable at all on Windows/Linux, so a
    top-level import would break those platforms; pywebview's own
    Cocoa backend already depends on it, so this adds no new
    dependency on macOS.

    Bound to ``events.shown``, matching ``_set_windows_titlebar_color``
    above, so ``window.native`` (confirmed from ``cocoa.py``:
    ``self.pywebview_window.native = self.window``, the real
    ``NSWindow``) is set before this runs; unlike the Windows case
    there's no known reason this specific pair of calls needs the
    window already on-screen, but matching the same hook keeps both
    platform fixes structurally parallel and avoids re-litigating that
    question without real hardware to test an earlier alternative
    against.

    Still not confirmed on a real Mac beyond "this is the standard,
    documented way other native Mac apps give their title bar a flat,
    non-vibrant color" -- this sandbox has no Mac access. Please
    confirm the title bar now stays gray without ever needing to
    hover the next time pblearn runs for real on macOS.
    """
    if sys.platform != "darwin":
        return

    try:
        import AppKit

        native = window.native
        native.setTitlebarAppearsTransparent_(True)
        color = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(
            0xE1 / 255, 0xE4 / 255, 0xEA / 255, 1.0
        )
        native.setBackgroundColor_(color)
    except Exception:
        pass


def main(argv=None):
    """Parse ``--home``, load the real Store/Library, and run the
    window.

    Mirrors ``cli.main()``'s own setup block and error handling, so a
    bad ``.pblearnrc`` or module path reports the same way it would
    from the CLI.

    For a password-locked clone, the real ``Store``/``Library`` are
    *not* built here at all -- there's no password yet to decrypt
    anything with. ``Api`` is constructed with ``lib=None,
    store=None, home=a.home`` instead, and the frontend shows a
    password gate (see ``app.js``'s ``init()``); the real
    ``Store``/``Library`` only get built once :meth:`Api.unlock`
    verifies the password. Either way, devtools never open for a
    locked clone, regardless of ``--debug``.
    """
    ap = argparse.ArgumentParser(description="pblearn desktop GUI")
    ap.add_argument("--home", default=default_home())
    ap.add_argument(
        "--debug",
        action="store_true",
        help="open the webview's devtools (right-click -> Inspect)",
    )
    a = ap.parse_args(argv)
    locked = clone.is_locked_clone(a.home)

    if locked:
        api = Api(None, None, home=a.home)
    else:
        try:
            store, lib = _open_home(a.home)
        except (LibraryError, RCError) as e:
            print("error: %s" % e)
            return 1

        api = Api(lib, store)

    _redirect_stderr_to_log(a.home)

    server, port = _start_local_server()

    # Not available automatically inside a js_api method (see
    # Api.upload_code_handwritten), so it's captured here instead.
    api._window = webview.create_window(
        "pblearn",
        url="http://127.0.0.1:%d/index.html" % port,
        js_api=api,
        # 1150, not 1000: at 1000 the Plan pane's header row (Expand/
        # Collapse all, End at top, Change plan..., close) sits right
        # at the edge of wrapping onto a second line -- see
        # wiki/decisions/plan-pane-concept-focus.md's window-size
        # follow-on. 1150 leaves real headroom, measured directly
        # rather than guessed.
        width=1150,
        height=640,
    )
    api._window.events.closing += functools.partial(_confirm_exit, api)
    api._window.events.shown += _set_windows_titlebar_color
    api._window.events.shown += _set_macos_titlebar_color
    webview.start(debug=a.debug and not locked)

    # os._exit(0), not server.shutdown() + a normal return: the exact
    # same class of bug Api.exit_app()'s own docstring explains in
    # depth, just reached via a different door -- the *native* close
    # button (this path) instead of the rail's own Exit button
    # (exit_app()). Confirmed directly on a real Windows machine: the
    # window closes, webview.start() returns, main() reaches this
    # point and returns 0 normally -- and the process still doesn't
    # exit, left running indefinitely with its local HTTP server
    # still listening and the whole launcher process chain above it
    # (conda run, cmd, the launcher .exe itself) still alive too,
    # completely invisible to the user. A bare `return`/`sys.exit()`
    # only raises SystemExit on *this* thread; Python won't actually
    # terminate the process while any non-daemon thread is still
    # alive, and pywebview's own Windows (WebView2/pythonnet) backend
    # apparently leaves one running after its window closes. Same
    # reasoning as exit_app() for why this is safe unconditionally:
    # nothing here is buffered for `server.shutdown()` to protect --
    # every attempt is already persisted the moment it's recorded,
    # and the OS reclaims the now-pointless localhost socket the
    # instant the process dies regardless.
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
