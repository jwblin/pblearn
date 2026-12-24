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
autodoc_mock_imports = ["webview", "paddleocr"]
exclude_patterns = ["_build"]
html_theme = "alabaster"
# First real use: screenshots of the GUI's Plan pane buttons in
# gui.rst. Not needed before, so this wasn't previously set at all.
html_static_path = ["_static"]

# Sphinx 5.2+ defaults to listing every autodoc-documented class/
# function/method as its own toctree/sidebar entry under "API
# reference" -- noisy next to every other page's handful of named
# subsections. Only suppresses those autodoc object entries; ordinary
# RST section headings (every other page's subsections) are
# unaffected. No-op on an older local Sphinx that predates this
# option (e.g. 5.0.2), which never showed the entries anyway.
toc_object_entries = False
