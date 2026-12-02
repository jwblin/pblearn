"""Entry script for the double-click, console-less GUI build.

Calls straight into ``pblearn.gui.__main__.main()`` -- the same
function ``cli.py``'s own ``gui`` subcommand dispatches to -- instead
of ``cli.main()``, which requires a subcommand
(``add_subparsers(..., required=True)``) and would just be a usage
error on a zero-argument double-click launch. The console CLI
(``pblearn/__main__.py``) is still built separately for terminal use;
this is only the windowed target's own entry point.
"""

import sys

from pblearn.gui.__main__ import main

sys.exit(main([]))
