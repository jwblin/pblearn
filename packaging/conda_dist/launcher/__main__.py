"""Entry point PyInstaller builds ``launcher.spec`` from."""

# Absolute, not "from .launcher import main": see
# conda_dist/installer/__main__.py's identical comment -- a
# PyInstaller-frozen build runs this file as a bare top-level script
# with no parent package, where a relative import fails outright.
from conda_dist.launcher.launcher import main

if __name__ == "__main__":
    main()
