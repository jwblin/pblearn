"""Paths and names shared between the installer and the launcher.

Duplicated into each PyInstaller build independently -- the same
lesson ``packaging/pblearn.spec``'s own ``MERGE()`` removal already
taught (see its own comment on why): a small module copied into two
outputs is simpler and safer than any cross-output sharing mechanism,
and PyInstaller's ``Analysis()`` already does this copying for us as
long as both specs' ``pathex`` include this file's own parent
directory.
"""

import json
import os
import platform
import sys
import uuid

ENV_NAME = "pblearn"


def isolated_conda_prefix():
    """The fixed, pblearn-dedicated fallback conda install location,
    used only when no usable existing conda is found (see
    :func:`find_existing_conda`).

    Deliberately independent of :func:`pblearn.store.default_home`
    (a *data* location a locked clone or test run can redirect
    anywhere) -- this is an *installation* location that must never
    move with it, and never touches any conda/Anaconda install the
    user might already have for unrelated purposes.
    """
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "pblearn", "conda")
    return os.path.expanduser("~/.pblearn/conda")


def _pblearn_state_dir():
    """Where pblearn's own small installer-state files live (the
    install record) -- not the conda install itself, which may live
    somewhere else entirely if an existing conda was reused.
    """
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "pblearn")
    return os.path.expanduser("~/.pblearn")


def install_record_path():
    """Path to the small JSON file recording which conda installation
    and environment name the installer actually used.

    Records a *pair* -- ``{"conda_root": ..., "env_name": ...}`` --
    not just a root, since the env name is not hardcoded to the
    literal ``"pblearn"`` everywhere (see :func:`resolve_env_name`
    for why). Both the installer (on a repeat run) and the launcher
    read this one file rather than each independently recomputing a
    root or a name, which could disagree with what was actually used
    (e.g. if the user installs a new conda after pblearn's env
    already exists elsewhere, or if a name collision forced a
    different name than the default on a previous run).
    """
    return os.path.join(_pblearn_state_dir(), "install.json")


def install_log_path():
    """Path to a persistent, plain-text copy of everything the
    installer's own progress window showed -- conda/pip output
    included -- so a failed or silently-incomplete install can still
    be diagnosed after the window itself is closed. A real Windows
    install once completed looking entirely normal while actually
    leaving a broken environment behind (``pblearn`` itself was
    never installed into it); the window's own in-memory log doesn't
    survive being closed, which this file is for.
    """
    return os.path.join(_pblearn_state_dir(), "install.log")


def launcher_log_path():
    """Path to a persistent, plain-text log of the launcher's own
    ``conda run`` invocation -- stdout and stderr both, since the
    launcher has no console to show either in. A silent failure
    there (the real GUI process exiting with an error) previously
    looked identical to "the user didn't double-click anything" from
    the outside -- confirmed directly on a real Windows machine,
    where ``pblearn.exe`` ran, exited, and showed absolutely nothing,
    for a real, underlying ``ModuleNotFoundError``.
    """
    return os.path.join(_pblearn_state_dir(), "launcher.log")


def read_install_record():
    """The previously-written ``(conda_root, env_name)`` pair, or
    ``None`` if no install has completed on this machine yet.
    """
    path = install_record_path()
    if not os.path.exists(path):
        return None

    with open(path, encoding="utf-8") as f:
        record = json.load(f)

    return record["conda_root"], record["env_name"]


def write_install_record(conda_root, env_name):
    """Persist the ``(conda_root, env_name)`` pair actually used, so
    every later install/launch reads it back instead of re-deciding.
    """
    path = install_record_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"conda_root": conda_root, "env_name": env_name}, f)


def find_existing_conda():
    """A conda installation's root directory the installer can reuse
    instead of installing a whole separate Miniforge, or ``None``.

    Checks ``shutil.which("conda")`` first -- respects whatever the
    user's own shell/PATH already resolves -- then a fixed list of
    common install directories per OS, since many real installs
    (including this project's own dev machine) never add themselves
    to a *non-interactive* script's PATH at all, only to an
    interactive shell's startup files.
    """
    import shutil

    which = shutil.which("conda")
    if which:
        # which resolves to .../bin/conda (POSIX) or
        # .../Scripts/conda.exe (Windows) -- walk up to the
        # installation root the rest of this module expects.
        root = os.path.dirname(os.path.dirname(which))
        if os.path.isdir(root):
            return root

    if sys.platform == "win32":
        home = os.path.expanduser("~")
        candidates = [
            os.path.join(home, "anaconda3"),
            os.path.join(home, "miniconda3"),
            os.path.join(home, "miniforge3"),
            r"C:\ProgramData\Anaconda3",
        ]
    else:
        candidates = [
            os.path.expanduser("~/anaconda3"),
            os.path.expanduser("~/miniconda3"),
            os.path.expanduser("~/miniforge3"),
            "/opt/anaconda3",
            "/opt/miniconda3",
            "/opt/homebrew/Caskroom/miniforge/base",
        ]

    for candidate in candidates:
        if os.path.exists(conda_exe(candidate)):
            return candidate

    return None


def conda_exe(root):
    """``root``'s own conda entry point, by absolute path -- never
    assumed to be on ``PATH``.
    """
    if sys.platform == "win32":
        return os.path.join(root, "condabin", "conda.bat")
    return os.path.join(root, "bin", "conda")


def env_dir(root, env_name):
    """The named environment's own directory under ``root``."""
    return os.path.join(root, "envs", env_name)


def env_python(root, env_name):
    """The named environment's own python interpreter, by absolute
    path -- used only for the one-time pip-install step; the
    launcher itself never invokes this directly (see
    ``launcher.py``'s own docstring for why a bare python executable
    isn't enough for day-to-day runs).
    """
    if sys.platform == "win32":
        return os.path.join(env_dir(root, env_name), "python.exe")
    return os.path.join(env_dir(root, env_name), "bin", "python")


def env_exists(root, env_name):
    """Whether ``env_name`` already exists under ``root`` -- checked
    directly against the filesystem rather than parsing
    ``conda env list`` output, since a conda environment is, by
    conda's own convention, just a directory under ``envs/``.
    """
    return os.path.isdir(env_dir(root, env_name))


def resolve_env_name(root):
    """The environment name to use under ``root``: ``ENV_NAME``
    (``"pblearn"``) if that's free there, otherwise a short generated
    name guaranteed free.

    A freshly-installed isolated Miniforge is a brand-new conda root
    with nothing in it, so ``ENV_NAME`` is always free there -- a
    collision can only happen on the reuse-an-existing-conda path, if
    that conda already has some *unrelated* environment named
    ``"pblearn"``. Rather than treat that as a reason to abandon
    reuse (and pay for a whole separate Miniforge download+install
    just because of a name string), generate a short, disambiguated
    alternative instead, verified free rather than merely assumed to
    be (trivial cost, guarantees no collision instead of trusting a
    short hex suffix is merely unlikely to clash).
    """
    if not env_exists(root, ENV_NAME):
        return ENV_NAME

    while True:
        candidate = "%s-%s" % (ENV_NAME, uuid.uuid4().hex[:8])
        if not env_exists(root, candidate):
            return candidate


def miniforge_asset_name():
    """This machine's Miniforge3 installer asset filename.

    Mirrors conda-forge/miniforge's real release naming (confirmed
    directly against the GitHub API's own release asset list, not
    guessed): ``Miniforge3-<OS>-<arch>.sh`` on Linux/macOS,
    ``Miniforge3-Windows-<arch>.exe`` on Windows.
    ``platform.machine()`` reads the real host architecture at
    runtime, independent of which architecture this installer binary
    itself was built for.
    """
    machine = platform.machine().lower()
    arch = {
        "amd64": "x86_64",
        "x86_64": "x86_64",
        "arm64": "arm64",
        "aarch64": "aarch64",
    }.get(machine, machine)

    if sys.platform == "win32":
        return "Miniforge3-Windows-%s.exe" % arch
    if sys.platform == "darwin":
        return "Miniforge3-MacOSX-%s.sh" % arch
    return "Miniforge3-Linux-%s.sh" % arch
