import runpy
import sys
from .cli import main

# Internal re-entry point for a frozen (PyInstaller) build only: see
# grading.py's _run_python docstring. Checked before any argparse
# setup, since "--pblearn-internal-run" is never a real pblearn
# subcommand and must never reach the normal CLI dispatch.
if len(sys.argv) == 3 and sys.argv[1] == "--pblearn-internal-run":
    runpy.run_path(sys.argv[2], run_name="__main__")
    sys.exit(0)

sys.exit(main())
