"""Sphinx configuration for the pblearn documentation."""

import os
import sys

sys.path.insert(0, os.path.abspath(".."))

from pblearn import __version__  # noqa: E402

project = "pblearn"
author = "Johnny Lin"
copyright = "2026, Johnny Lin"
release = __version__

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.viewcode",
]

autodoc_member_order = "bysource"
# pblearn.gui needs these to actually run, but autodoc imports the real
# module to pull docstrings -- mocked so the docs still build without
# them installed, same as the CLI itself needs none of them.
autodoc_mock_imports = ["webview", "pytesseract", "PIL"]
exclude_patterns = ["_build"]
html_theme = "alabaster"
