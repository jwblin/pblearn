"""Entry point PyInstaller builds ``installer.spec`` from.

Resolves the two data files ``installer.spec`` bundles alongside this
binary -- ``environment.yml`` and the already-built launcher payload
-- relative to ``sys._MEIPASS`` (PyInstaller's own extraction
directory when frozen) or this file's own directory (an unfrozen
``python -m`` run, for local testing).
"""

import os
import sys

from .ui import run_installer_ui


def _bundled_path(*parts):
    """A data file PyInstaller bundled alongside this binary, or
    (unfrozen) the same layout under this package's own directory.
    """
    base = getattr(sys, "_MEIPASS", os.path.dirname(__file__))
    return os.path.join(base, *parts)


def main():
    """Runs the installer UI against the bundled ``environment.yml``
    and launcher payload.
    """
    environment_yml_path = _bundled_path("environment.yml")
    if sys.platform == "win32":
        launcher_name = "pblearn-launch.exe"
    elif sys.platform == "darwin":
        # A whole .app bundle (a directory, built by launcher.spec's
        # own BUNDLE()), not a single file -- see
        # install_desktop_shortcut()'s darwin branch, which
        # shutil.copytree()s this path as-is.
        launcher_name = "pblearn-launch.app"
    else:
        launcher_name = "pblearn-launch"
    launcher_payload_path = _bundled_path(launcher_name)
    run_installer_ui(environment_yml_path, launcher_payload_path)


if __name__ == "__main__":
    main()
