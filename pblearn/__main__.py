import runpy
import sys

# Absolute, not "from .cli import main": a PyInstaller-frozen build
# runs this file as a bare top-level script with no parent package,
# where a relative import fails outright ("attempted relative import
# with no known parent package") before even reaching the sentinel
# check below -- confirmed by actually running the frozen pblearn-cli
# binary, not assumed. An absolute import resolves the same way under
# both `python -m pblearn` (pblearn is still on sys.path either way)
# and the frozen build (the whole pblearn package is bundled in).
from pblearn.cli import main

# Internal re-entry point for a frozen (PyInstaller) build only: see
# grading.py's _run_python docstring. Checked before any argparse
# setup, since "--pblearn-internal-run" is never a real pblearn
# subcommand and must never reach the normal CLI dispatch.
if len(sys.argv) == 3 and sys.argv[1] == "--pblearn-internal-run":
    runpy.run_path(sys.argv[2], run_name="__main__")
    sys.exit(0)

sys.exit(main())
