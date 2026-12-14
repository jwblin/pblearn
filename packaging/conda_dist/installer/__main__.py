"""Entry point PyInstaller builds ``installer.spec`` from.

Resolves the data ``installer.spec`` bundles alongside this binary
-- ``environment.yml``, pblearn's own source tree (``pblearn_src``),
and the already-built launcher payload -- relative to
``sys._MEIPASS`` (PyInstaller's own extraction directory when
frozen) or this file's own directory (an unfrozen ``python -m`` run,
for local testing).
"""

import os
import sys

# Absolute, not "from .ui import ...": a PyInstaller-frozen build
# runs this file as a bare top-level script with no parent package,
# where a relative import fails outright ("attempted relative
# import with no known parent package") -- confirmed by actually
# running the frozen pblearn-install binary on Windows, not assumed;
# see pblearn/__main__.py's own identical comment/fix. An absolute
# import resolves the same way under both `python -m
# conda_dist.installer` (packaging/ is on sys.path either way) and
# the frozen build (installer.spec's pathex is packaging/, so
# conda_dist is discoverable and gets bundled in whole).
from conda_dist.installer.ui import run_installer_ui


def _bundled_path(*parts):
    """A data file PyInstaller bundled alongside this binary, or
    (unfrozen) the same layout under this package's own directory.
    """
    base = getattr(sys, "_MEIPASS", os.path.dirname(__file__))
    return os.path.join(base, *parts)


def main():
    """Runs the installer UI against the bundled ``environment.yml``,
    pblearn source tree, and launcher payload -- or, given
    ``-h``/``--help``, prints usage and returns without starting a
    real install. Confirmed directly as a real gap on a real macOS
    run: a user trying ``--help`` first, to read the installer's own
    options before committing to anything, instead got a full,
    unstoppable install start with no warning.
    """
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(
            "pblearn-install: sets up a conda environment and a "
            "launcher shortcut for pblearn.\n"
            "Takes no options -- just run it."
        )
        return

    environment_yml_path = _bundled_path("environment.yml")
    pblearn_source_path = _bundled_path("pblearn_src")
    if sys.platform == "win32":
        launcher_name = "pblearn-launch.exe"
    elif sys.platform == "darwin":
        # A flat zip of the whole .app, not the .app directory
        # itself -- see installer.spec's own comment for why
        # (PyInstaller's onefile runtime extraction silently losing
        # the bundle's internal symlinks, confirmed on a real macOS
        # install). install_desktop_shortcut()'s darwin branch
        # extracts this zip rather than shutil.copytree()ing a
        # directory.
        launcher_name = "pblearn-launch-app.zip"
    else:
        launcher_name = "pblearn-launch"
    launcher_payload_path = _bundled_path(launcher_name)
    run_installer_ui(
        environment_yml_path, pblearn_source_path, launcher_payload_path
    )


if __name__ == "__main__":
    main()
