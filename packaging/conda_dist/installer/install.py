"""Core, UI-free installer logic: find-or-install conda, create the
pinned environment, pip-install the webview stack, then leave a
permanent shortcut behind.

No ``tkinter``/UI import here -- :mod:`.ui` drives this module from a
background thread via ``on_progress``/``on_line`` callbacks each
long-running step takes, keeping this module independently testable
headless (no display needed).
"""

import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

from ..common import (
    ENV_NAME,
    conda_exe,
    env_exists,
    env_python,
    find_existing_conda,
    isolated_conda_prefix,
    miniforge_asset_name,
    read_install_record,
    resolve_env_name,
    write_install_record,
)

MINIFORGE_BASE_URL = (
    "https://github.com/conda-forge/miniforge/releases/latest/download/"
)

# Deliberately conservative, cross-platform, not tuned to the edge of
# the real number: a complete fresh install (Miniforge's own base
# conda, environment.yml's pinned conda-forge packages, the
# pip-installed webview stack, the OCR stack, and pblearn itself)
# measured ~5.6GB total end to end on a real Linux install -- the
# worst-case platform, since only Linux needs pywebview[qt]'s own
# bundled Chromium-based WebEngine (measured directly, ~478MB on its
# own) rather than delegating to an OS-provided webview the way
# Windows/macOS do. paddleocr/paddlepaddle alone measured ~790MB (see
# wiki/decisions/ocr-package-investigation.md). Rounded up from that
# real ~5.6GB total, not shaved close to it.
_ESTIMATED_INSTALL_BYTES = 6 * 1024**3

# How much *additional* free space this installer insists stays
# available after a successful install, on top of the install's own
# footprint -- requested directly: leaving a user's disk with only a
# few MB free right after installing is a bad experience this
# installer shouldn't set someone up for, even though it isn't
# itself the direct cause of whatever fills the rest of the disk
# later.
_MIN_FREE_AFTER_INSTALL_BYTES = 3 * 1024**3


class InsufficientDiskSpaceError(Exception):
    """Raised by :func:`check_disk_space` when the target drive
    doesn't have enough free space for a safe install. Caught the
    same generic way every other ``run_install()`` failure already
    is (:func:`.ui.run_installer_ui`'s own ``except Exception``), so
    this needs no special handling of its own to reach the user.
    """

    pass


def _existing_ancestor(path):
    """The nearest existing directory on ``path``'s own chain of
    parents. :func:`shutil.disk_usage` needs a path that actually
    exists, but the real install target (a not-yet-created
    ``~/.pblearn/conda``, or a brand-new named environment under a
    reused conda) often doesn't yet -- the drive it would live on is
    the same either way, so checking the nearest real ancestor
    directory gives the same answer.
    """
    path = os.path.abspath(path)

    while not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            # The filesystem root itself always exists -- this is
            # here only so a surprising path can never loop forever,
            # not because real callers are expected to reach it.
            return path
        path = parent

    return path


def check_disk_space(root):
    """Raises InsufficientDiskSpaceError if the drive ``root`` would
    live on doesn't have enough free space to both complete the
    install and leave a reasonable amount left over afterward -- see
    ``_ESTIMATED_INSTALL_BYTES``/``_MIN_FREE_AFTER_INSTALL_BYTES`` for
    where both numbers come from.

    Checked once, upfront, in :func:`run_install`, before any
    download or install step has touched anything -- failing here
    never leaves a half-finished environment behind the way failing
    partway through a conda solve or a ``pip install`` could.
    """
    free = shutil.disk_usage(_existing_ancestor(root)).free
    needed = _ESTIMATED_INSTALL_BYTES + _MIN_FREE_AFTER_INSTALL_BYTES

    if free < needed:
        raise InsufficientDiskSpaceError(
            "Not enough free disk space to install pblearn safely: "
            "this needs roughly %.1fGB for the install itself, plus "
            "%.1fGB free afterward, but only %.1fGB is currently "
            "available at %s. Free up some space and try again."
            % (
                _ESTIMATED_INSTALL_BYTES / 1024**3,
                _MIN_FREE_AFTER_INSTALL_BYTES / 1024**3,
                free / 1024**3,
                root,
            )
        )


def download_miniforge(dest_dir, on_progress):
    """Download this machine's Miniforge installer into ``dest_dir``,
    reporting fractional (0..1) byte progress, and return its path.
    """
    os.makedirs(dest_dir, exist_ok=True)
    name = miniforge_asset_name()
    dest = os.path.join(dest_dir, name)

    def _hook(block_count, block_size, total_size):
        """``urlretrieve``'s reporthook signature -- translates to
        ``on_progress(0..1)``.
        """
        if total_size > 0:
            on_progress(min(block_count * block_size / total_size, 1.0))

    urllib.request.urlretrieve(MINIFORGE_BASE_URL + name, dest, _hook)

    return dest


def run_miniforge_installer(installer_path, prefix):
    """Run the downloaded Miniforge installer silently into
    ``prefix``.

    POSIX: ``-b`` (batch/non-interactive) ``-p <prefix>`` -- the
    installer's own documented unattended-install invocation.
    Windows (NSIS): ``/InstallationType=JustMe`` (never touches
    another account or needs admin), ``/RegisterPython=0`` (doesn't
    fight any existing system Python association),
    ``/AddToPath=0`` (this install is pblearn-dedicated; the
    launcher finds it via the install record, so it should never
    leak onto a user's general PATH), ``/S`` (silent),
    ``/D=<prefix>`` last, no quotes, no trailing backslash (NSIS's
    own ``/D`` syntax requirement).
    """
    if sys.platform == "win32":
        cmd = [
            installer_path,
            "/InstallationType=JustMe",
            "/RegisterPython=0",
            "/AddToPath=0",
            "/S",
            "/D=" + prefix,
        ]
    else:
        os.chmod(
            installer_path,
            os.stat(installer_path).st_mode | stat.S_IEXEC,
        )
        cmd = ["bash", installer_path, "-b", "-p", prefix]

    subprocess.run(cmd, check=True)


def _extract_zip_preserving_symlinks(zip_path, dest_dir):
    """Extracts ``zip_path`` into ``dest_dir``, manually restoring
    Unix symlinks and permission bits.

    ``zipfile.extractall()`` does neither on its own -- confirmed
    directly, not assumed: a symlinked entry came out as a plain
    file literally containing its own target path as text, and an
    executable lost its executable bit entirely, unlike what the
    system ``zip``/``unzip`` tools most developers are used to would
    do. Needed for a macOS ``.app`` bundle specifically, which
    commonly has internal symlinks (e.g. Resources -> ../Frameworks)
    and always has at least one real executable inside.
    """
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            target = os.path.join(dest_dir, info.filename)
            mode = info.external_attr >> 16

            if stat.S_ISLNK(mode):
                os.makedirs(os.path.dirname(target), exist_ok=True)
                os.symlink(zf.read(info.filename).decode(), target)
            elif info.filename.endswith("/"):
                os.makedirs(target, exist_ok=True)
            else:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if mode:
                    os.chmod(target, mode)


_ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]")
_C0_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _clean_terminal_text(text):
    """Strips ANSI escape sequences and other C0 control characters
    (backspace included) from ``text``, keeping only printable
    characters plus ordinary whitespace.

    conda's own progress spinner (``Verifying transaction: |/-\\``)
    animates in place on a real terminal via exactly this combination
    -- cursor-hide/color CSI sequences plus backspace characters
    erasing and redrawing the spinner glyph -- confirmed directly on
    a real Windows run of ``pblearn-install``: a plain ``tkinter.Text``
    widget has no concept of either, so it inserts them as literal
    control characters, which Windows' font fallback then renders as
    unreadable box/private-use-area glyphs instead of silently
    discarding them the way a real terminal emulator would.
    """
    return _C0_CONTROL_RE.sub("", _ANSI_CSI_RE.sub("", text))


def _run_streaming(cmd, on_line, env=None):
    """Run ``cmd``, calling ``on_line(text)`` for each stdout/stderr
    line as it arrives, so a progress window can show real
    solver/download chatter during the slowest steps instead of a
    frozen-looking bar. Raises ``CalledProcessError`` on a nonzero
    exit, same as ``check=True`` would. ``env``, if given, replaces
    the subprocess's environment entirely (the caller is responsible
    for layering onto ``os.environ`` itself if it wants to keep it).
    """
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    for line in proc.stdout:
        cleaned = _clean_terminal_text(line.rstrip())
        if cleaned:
            on_line(cleaned)
    code = proc.wait()

    if code != 0:
        raise subprocess.CalledProcessError(code, cmd)


def _conda_env_vars(root):
    """``os.environ``, with ``CONDA_CHANNEL_PRIORITY`` forced to
    ``"strict"`` for this one subprocess call -- confirmed directly
    as the correct mechanism: ``environment.yml`` has no
    ``channel_priority:`` field of its own (conda's own parser
    rejects it outright, "EnvironmentSectionNotValid"), and this
    avoids permanently rewriting a reused, pre-existing conda
    installation's own ``.condarc``.

    Also prepends ``<root>/bin`` to ``PATH`` on POSIX (a no-op on
    Windows, where this specific mechanism doesn't exist at all) --
    confirmed directly as a real, reproducible failure without it: a
    freshly installed, never-``conda activate``-d base environment's
    own tooling can rely on a bare ``python`` resolving via
    ``/usr/bin/env`` (at least one conda-forge package's own internal
    step does exactly this), which nothing here otherwise guarantees
    -- a genuinely fresh machine with no pre-existing
    ``python``-aliased interpreter (confirmed directly: a real,
    default Ubuntu 22.04 install ships only ``python3``, no bare
    ``python`` at all) has no other way to satisfy it. Invoking
    ``conda`` by its own absolute path -- this project's own
    convention, since nothing here ever assumes a real shell
    activation happened -- does not itself add the base
    environment's own ``bin/`` to ``PATH`` the way activation would;
    this reproduces just that one effect, narrowly, without a full
    activation.
    """
    env = dict(os.environ, CONDA_CHANNEL_PRIORITY="strict")

    if sys.platform != "win32":
        env["PATH"] = os.pathsep.join(
            [os.path.join(root, "bin"), env.get("PATH", "")]
        )

    return env


def create_environment(root, env_name, environment_yml_path, on_line):
    """Create or update ``env_name`` under conda installation ``root``
    from the pinned ``environment.yml``.

    If the environment doesn't exist yet: a plain
    ``conda env create``. If it already exists (re-running the
    installer later -- by accident, or deliberately to repair/
    upgrade -- must not crash): ``conda env update --prune`` instead,
    idempotent and safe to re-run, handling both "nothing changed"
    and "a later pblearn release shipped a changed environment.yml"
    the same way. If ``update`` itself fails (a truly corrupted
    leftover environment from a prior half-finished install), falls
    back to removing it and creating fresh.
    """
    exe = conda_exe(root)
    conda_env_vars = _conda_env_vars(root)

    if not env_exists(root, env_name):
        on_line("Creating the pblearn environment...")
        _run_streaming(
            [exe, "env", "create", "-f", environment_yml_path, "-n", env_name],
            on_line,
            env=conda_env_vars,
        )
        return

    on_line("Updating the pblearn environment...")

    try:
        _run_streaming(
            [
                exe,
                "env",
                "update",
                "-f",
                environment_yml_path,
                "-n",
                env_name,
                "--prune",
            ],
            on_line,
            env=conda_env_vars,
        )
    except subprocess.CalledProcessError:
        on_line(
            "Existing pblearn environment looks corrupted -- " "recreating it."
        )
        _run_streaming(
            [exe, "env", "remove", "-n", env_name, "--yes"],
            on_line,
            env=conda_env_vars,
        )
        _run_streaming(
            [exe, "env", "create", "-f", environment_yml_path, "-n", env_name],
            on_line,
            env=conda_env_vars,
        )


def pip_install_webview_stack(root, env_name, on_line):
    """``pip install`` ``pywebview`` (+ ``pythonnet`` on Windows,
    its own bundled Qt/Chromium webview on Linux) as the final,
    deliberately-separate-from-conda step -- always strictly after
    the conda environment is fully solved and created, matching the
    validated-safe ordering (conda's solver has no visibility into
    what pip changes inside the same environment, and vice versa).

    Windows (WebView2) and macOS (WKWebView) each have exactly one
    real, OS-provided webview pywebview delegates to -- confirmed
    directly, those two platforms never needed anything beyond
    plain ``pywebview`` itself. Linux has no such OS-provided choice
    (see wiki/decisions/gui-technology-choice.md's own "Linux
    specifically: backend choice isn't fully settled yet" section,
    which flagged this as an open packaging decision never actually
    closed before this installer shipped) -- confirmed directly, a
    real install on a real Ubuntu machine created a fully working
    conda environment and still failed at GUI launch with
    ``webview.errors.WebViewException: You must have either QT or
    GTK with Python extensions installed``, since plain ``pywebview``
    alone provides neither. ``pywebview[qt]`` (pulling in ``QtPy``/
    ``PyQt6``/``PyQt6-WebEngine``) is picked over the GTK option
    specifically because it's self-contained via pip alone -- GTK's
    ``webkit2gtk`` is a system package conda/pip can't install,
    which would mean every Linux user needing a separate manual step
    this installer can't do for them.
    """
    if sys.platform == "win32":
        packages = ["pywebview", "pythonnet"]
    elif sys.platform.startswith("linux"):
        packages = ["pywebview[qt]"]
    else:
        packages = ["pywebview"]

    _run_streaming(
        [env_python(root, env_name), "-m", "pip", "install"] + packages,
        on_line,
    )


def pip_install_ocr_stack(root, env_name, on_line):
    """``pip install`` ``paddlepaddle``/``paddleocr`` (the
    ``code_handwritten`` OCR engine -- see
    wiki/decisions/ocr-package-investigation.md), the same
    deliberately-separate-from-conda step as
    :func:`pip_install_webview_stack`, for the same reason: confirmed
    directly that neither package is on conda-forge at all (checked
    conda-forge's own package index directly, not inferred from a
    failed solve), so pip is the only option, and it must run after
    the conda environment is fully solved and created, same as the
    webview stack.

    ``paddlepaddle`` is pinned to an *exact* version, not left to
    pick whatever's newest -- confirmed directly as a real,
    version-sensitive dependency, not a defensive guess: a real
    install some time after this project's own original OCR
    investigation (which tested against ``paddlepaddle`` 3.0.0)
    picked up 3.3.1 instead, with real, different behavior under the
    same ``pblearn/gui/ocr.py`` code -- 3.3.1 needs
    ``enable_mkldnn=False`` to avoid a real crash during text
    detection (a genuine gap in that release's oneDNN/PIR operator
    support), but setting that same flag against the *older* 3.0.0
    (still installed in this project's own dev environment) causes a
    different, worse failure: a hard process exit with no Python
    traceback at all, confirmed directly, not merely suspected.
    ``ocr.py``'s own ``_get_ocr_engine()`` already checks
    ``paddle.__version__`` at runtime and only applies that flag for
    the 3.3.x series it was actually verified against, so this pin
    isn't the only thing standing between a real install and that
    crash -- but it's still what keeps a real install matching
    exactly the version combination that check, and the OCR results
    themselves, were verified against, the same reasoning
    ``ocr.py``'s own ``_OCR_VERSION`` pin already uses. ``paddleocr``
    is pinned alongside it for the same reason -- compatibility
    between the two isn't guaranteed across arbitrary version
    combinations either, and this exact pair is what was actually
    tested. Re-check both pins together, and the version check in
    ``ocr.py``, whenever either package gets a newer public release
    -- don't carry any of it forward from memory.
    """
    _run_streaming(
        [env_python(root, env_name), "-m", "pip", "install"]
        + ["paddlepaddle==3.3.1", "paddleocr==3.8.0"],
        on_line,
    )


def pip_install_pblearn(root, env_name, pblearn_source_path, on_line):
    """``pip install``s pblearn's own source tree into the newly
    created environment.

    This is the one package ``environment.yml`` deliberately never
    lists -- it's this repo's own code, not a conda-forge dependency
    -- but a real Windows install otherwise completing successfully
    while leaving this step out entirely went unnoticed through
    every round of local testing (which only checked that the
    installer/launcher binaries themselves ran without crashing, not
    that the real GUI they're supposed to launch actually comes up)
    until a real end-to-end run surfaced
    ``ModuleNotFoundError: No module named 'pblearn'`` the moment the
    launcher tried to start it. ``--no-build-isolation``: the
    environment's own ``setuptools`` (already present via
    conda-forge's ``python`` package) builds the wheel directly,
    avoiding a second, redundant network fetch of ``setuptools``/
    ``wheel`` into a throwaway build environment for a package this
    small.
    """
    _run_streaming(
        [
            env_python(root, env_name),
            "-m",
            "pip",
            "install",
            "--no-build-isolation",
            pblearn_source_path,
        ],
        on_line,
    )


def verify_pblearn_importable(root, env_name):
    """Raises ``RuntimeError`` with the real traceback text if
    ``pblearn.gui`` still can't be imported in the environment just
    set up, so a broken install is reported loudly and immediately,
    rather than only ever discovered later, silently, when the
    launcher's own GUI process exits with no window and nothing
    else to show for it.

    ``-I`` (isolated mode), same reason ``grading.py``'s own
    unfrozen code path always uses it: without it, this check could
    pass for the wrong reason if the installer's own current working
    directory happens to contain an unrelated ``pblearn/`` directory
    (Python always puts the current directory on ``sys.path``
    otherwise) -- confirmed directly, this exact false pass happened
    while testing this very function from this repo's own root.
    """
    result = subprocess.run(
        [env_python(root, env_name), "-I", "-c", "import pblearn.gui"],
        capture_output=True,
        text=True,
    )

    if result.returncode != 0:
        raise RuntimeError(
            "pblearn was installed, but importing pblearn.gui still "
            "fails in the new environment:\n" + result.stderr
        )


def _ensure_conda_available(root, on_progress, on_line):
    """Download and silently install Miniforge into ``root`` if it
    isn't already a usable conda installation there.

    True only for a fresh isolated prefix (or a previously-recorded
    isolated root that never finished a prior install attempt) --
    an existing conda ``find_existing_conda()`` detected, or a
    previously-recorded root that got this far before, always
    already has ``conda_exe()`` present.

    Downloads into a throwaway ``tempfile.TemporaryDirectory()``, not
    a subdirectory of ``root`` itself: confirmed directly on a real
    install (the reuse-existing-conda path failing, triggering this
    fallback for the first time in practice) that a ``root/_download``
    subdirectory makes ``root`` already exist and be non-empty by the
    time the Miniforge installer script runs against it with its own
    ``-p root`` -- that script refuses outright ("ERROR: File or
    directory already exists", reproduced directly by rerunning the
    same downloaded script against a fresh, otherwise-untouched
    directory), since it expects to create ``root`` itself. A
    ``with`` block also cleans up on a failed install, unlike the
    previous unconditional `shutil.rmtree` after
    ``run_miniforge_installer``, which never ran at all if that step
    raised.
    """
    if os.path.exists(conda_exe(root)):
        return

    on_line("Downloading Miniforge...")
    with tempfile.TemporaryDirectory() as download_dir:
        installer_path = download_miniforge(download_dir, on_progress)

        on_line("Installing Miniforge...")
        run_miniforge_installer(installer_path, root)


def _create_environment_reusing_or_isolated(
    environment_yml_path, on_progress, on_line
):
    """First-ever-run environment creation: try to reuse an existing
    conda installation, falling back to a fresh, isolated Miniforge
    install if none is found, or if creating the environment against
    an existing one fails for *any* reason -- too old to support
    ``channel_priority: strict``, broken/stale configuration, or (the
    real case that surfaced this fallback's necessity) an old
    classic-solver conda getting OOM-killed collecting channel
    metadata on a memory-constrained machine. "Detect and reuse" is a
    pure optimization with a robust fallback, never a hard
    requirement. Returns the ``(conda_root, env_name)`` pair actually
    used, with the environment already created.
    """
    reused_root = find_existing_conda()

    if reused_root is not None:
        candidate_env = resolve_env_name(reused_root)
        on_line("Found an existing conda install -- trying to reuse it...")
        try:
            create_environment(
                reused_root, candidate_env, environment_yml_path, on_line
            )
            return reused_root, candidate_env
        except subprocess.CalledProcessError:
            on_line(
                "Reusing the existing conda install failed -- "
                "falling back to a dedicated, isolated install."
            )

    root, env_name = isolated_conda_prefix(), ENV_NAME
    _ensure_conda_available(root, on_progress, on_line)
    create_environment(root, env_name, environment_yml_path, on_line)

    return root, env_name


def _windows_desktop_path():
    """The user's *real* Desktop folder on Windows.

    Deliberately not ``os.path.join(os.path.expanduser("~"),
    "Desktop")`` -- that guess breaks outright for a large, common
    population of real machines: Windows 11 (notably Windows 11
    Home, where OneDrive's own setup flow enables this by default)
    frequently redirects Desktop into OneDrive
    (``~\\OneDrive\\Desktop``), confirmed directly on a real
    machine, where the naive guess pointed at a directory that
    doesn't exist at all. The registry's own ``User Shell Folders``
    key is what Windows itself and real Windows applications use to
    resolve the current Desktop location, honoring any redirection
    (OneDrive's or a administrator-configured folder-redirection
    policy's); reading it directly avoids a ``pywin32``/``ctypes``
    dependency for the one value needed here. Falls back to the
    naive guess only if the registry read fails for any reason
    (e.g. a non-standard Windows configuration missing this key) --
    a fallback, not the primary mechanism, the inverse of before.
    """
    import winreg

    fallback = os.path.join(os.path.expanduser("~"), "Desktop")

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer"
            r"\User Shell Folders",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "Desktop")
    except OSError:
        return fallback

    return os.path.expandvars(value) or fallback


def _win_copy_shortcut(src, dest, success_message, on_line):
    """Copies the launcher to ``dest`` via a write-then-rename, then
    reports ``success_message`` -- or, on failure, a specific reason,
    without raising.

    ``shutil.copy2`` straight onto ``dest`` opens it for writing
    directly, which fails outright if a previous version of the
    launcher is still running from that exact path -- confirmed
    directly on a real Windows machine: a reinstall failed with
    ``PermissionError`` against a Desktop shortcut the *previous*
    launcher process (which the user hadn't realized was still
    running -- see :mod:`..launcher.launcher`'s own hard-exit fix for
    why that could happen at all) still had open, and because the
    original code raised instead of continuing, the Start Menu copy
    that comes after it was skipped too, for a target that was never
    locked at all. Windows allows renaming (even over) an in-use
    file's directory entry even when it won't allow overwriting its
    contents directly in place, so copying to a temporary name first
    and renaming into place works even while the old target is still
    open; never raising here, and reporting per destination, means
    one locked target no longer blocks every other one.
    """
    try:
        tmp = dest + ".new"
        shutil.copy2(src, tmp)
        os.replace(tmp, dest)
        on_line(success_message)
    except OSError as exc:
        on_line(
            "Could not update %s (%s) -- if pblearn is currently "
            "running, close it and re-run this installer." % (dest, exc)
        )


def install_desktop_shortcut(launcher_payload_path, on_line):
    """Copy the bundled, already-built launcher to a permanent,
    double-clickable location, so the end user never needs to keep
    the original installer zip around, or touch a command line,
    before *or after* install.

    Windows: copies to a per-user AppData location, the Desktop, and
    the Start Menu (a real ``.lnk`` needs COM/``pywin32``, not
    stdlib -- a plain copied ``.exe`` is the pragmatic v1, a real
    shortcut a legitimate, separate follow-up). macOS: copies the
    ``.app`` bundle into ``~/Applications`` -- per-user, no
    admin/root needed. Linux: copies the launcher ELF under
    ``~/.pblearn/bin`` and writes a ``.desktop`` entry pointing at it
    -- the same mechanism ``packaging/install-linux.sh``/
    ``pblearn.desktop`` already do today, just run automatically
    here instead of needing a separate manual terminal step.

    Every copy destination reports its own outcome via ``on_line``,
    success or skip -- a silent ``if os.path.isdir(...):`` guard
    around the Desktop copy once hid a real bug (the Desktop path
    itself was wrong, not legitimately absent) behind what looked
    like a deliberate, quiet no-op; confirmed directly on a real
    machine where the Desktop copy never happened and nothing in
    the installer's own log said so.
    """
    if sys.platform == "win32":
        appdata_dir = os.path.join(
            os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "pblearn"
        )
        os.makedirs(appdata_dir, exist_ok=True)
        _win_copy_shortcut(
            launcher_payload_path,
            os.path.join(appdata_dir, "pblearn.exe"),
            "Shortcut saved to %s" % appdata_dir,
            on_line,
        )

        desktop = _windows_desktop_path()
        if os.path.isdir(desktop):
            _win_copy_shortcut(
                launcher_payload_path,
                os.path.join(desktop, "pblearn.exe"),
                "Desktop shortcut added.",
                on_line,
            )
        else:
            on_line(
                "Could not find your Desktop folder (%s) -- skipping "
                "the Desktop shortcut; the Start Menu one and %s "
                "still work." % (desktop, appdata_dir)
            )

        start_menu = os.path.join(
            os.environ.get("APPDATA", ""),
            "Microsoft",
            "Windows",
            "Start Menu",
            "Programs",
        )
        if os.path.isdir(start_menu):
            _win_copy_shortcut(
                launcher_payload_path,
                os.path.join(start_menu, "pblearn.exe"),
                "Start Menu shortcut added.",
                on_line,
            )
        else:
            on_line(
                "Could not find your Start Menu folder (%s) -- "
                "skipping that shortcut." % start_menu
            )
        return

    if sys.platform == "darwin":
        apps_dir = os.path.expanduser("~/Applications")
        os.makedirs(apps_dir, exist_ok=True)
        dest = os.path.join(apps_dir, "pblearn.app")
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        # launcher_payload_path is a flat zip of the whole .app
        # bundle, not the bundle itself -- see installer.spec's own
        # comment for why (PyInstaller's onefile runtime extraction
        # silently losing the bundle's internal symlinks, confirmed
        # directly on a real macOS install: the bundled .app was
        # simply missing at this exact point, despite a clean,
        # error-free CI build). Extracted to a throwaway temp dir
        # first, then moved into place, since the zip's own root
        # entry is named "pblearn-launch.app", not "pblearn.app".
        with tempfile.TemporaryDirectory() as tmp_dir:
            _extract_zip_preserving_symlinks(launcher_payload_path, tmp_dir)
            shutil.move(os.path.join(tmp_dir, "pblearn-launch.app"), dest)
        on_line("pblearn.app added to %s" % apps_dir)
        return

    bin_dir = os.path.expanduser("~/.pblearn/bin")
    os.makedirs(bin_dir, exist_ok=True)
    launcher_dest = os.path.join(bin_dir, "pblearn-launch")
    shutil.copy2(launcher_payload_path, launcher_dest)
    os.chmod(launcher_dest, os.stat(launcher_dest).st_mode | stat.S_IEXEC)

    apps_dir = os.path.expanduser("~/.local/share/applications")
    os.makedirs(apps_dir, exist_ok=True)
    with open(
        os.path.join(apps_dir, "pblearn.desktop"), "w", encoding="utf-8"
    ) as f:
        f.write(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=pblearn\n"
            "Exec=%s\n"
            "Terminal=false\n" % launcher_dest
        )
    on_line("pblearn added to your application menu.")


def run_install(
    environment_yml_path,
    pblearn_source_path,
    launcher_payload_path,
    on_progress,
    on_line,
):
    """Run the full install sequence end to end: resolve (or reuse) a
    conda installation and environment name, create/update the
    environment, pip-install pblearn itself plus the webview and OCR
    stacks, verify the result actually imports, and leave a permanent
    shortcut behind.

    ``on_progress(0..1)`` is driven only during the Miniforge
    download itself (the one step with a meaningful byte-count
    fraction); every other step reports via ``on_line(text)``
    instead, since conda/pip's own streamed output is the most useful
    "it's still working" signal during a multi-minute solve.

    A prior run's install record, if any, is trusted as-is -- no
    re-deciding, no re-detecting, no new name generated, so
    re-running the installer later is idempotent rather than
    wasteful or confusing. Only a first-ever run on this machine goes
    through the reuse-existing-conda-or-install-isolated decision
    (see :func:`_create_environment_reusing_or_isolated`).

    Disk space is checked first, before any of that -- against
    whichever root the rest of this function would actually pick
    (the existing record's own root; otherwise whatever
    :func:`.common.find_existing_conda` would reuse, or
    :func:`.common.isolated_conda_prefix` as the fallback it would
    fall back to), computed the same side-effect-free way
    :func:`_create_environment_reusing_or_isolated` itself decides,
    without yet acting on it.
    """
    existing_record = read_install_record()

    if existing_record is not None:
        root = existing_record[0]
    else:
        root = find_existing_conda() or isolated_conda_prefix()

    on_line("Checking available disk space...")
    check_disk_space(root)

    if existing_record is not None:
        root, env_name = existing_record
        _ensure_conda_available(root, on_progress, on_line)
        create_environment(root, env_name, environment_yml_path, on_line)
    else:
        root, env_name = _create_environment_reusing_or_isolated(
            environment_yml_path, on_progress, on_line
        )

    write_install_record(root, env_name)

    on_line("Installing pblearn...")
    pip_install_pblearn(root, env_name, pblearn_source_path, on_line)

    on_line("Finishing up...")
    pip_install_webview_stack(root, env_name, on_line)
    pip_install_ocr_stack(root, env_name, on_line)

    on_line("Verifying the install...")
    verify_pblearn_importable(root, env_name)

    on_line("Setting up a shortcut...")
    install_desktop_shortcut(launcher_payload_path, on_line)

    on_line("Done.")
