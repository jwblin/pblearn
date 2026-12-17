Appendix: Development notes
============================

Notes for anyone building, testing, or maintaining pblearn itself,
rather than just using it.

Docs: ``cd docs && make html``, then open
``docs/_build/html/index.html``.

Run tests: ``python3 -m unittest discover -s tests``

Continuous integration
-----------------------

Two GitHub Actions workflows build and publish everything released
from this repository:

**Conda-distributed installer** (``.github/workflows/build.yml``):
on a ``vX.Y.Z`` tag push (or a manual run, for testing), a matrix
builds, for Ubuntu, Windows, and macOS (both Apple Silicon and
Intel), a small *installer* and *launcher* pair -- two separate
PyInstaller specs, not one. The installer creates a pinned conda
environment from ``packaging/environment.yml`` and ``pip install``s
pblearn itself into it; the launcher is the double-clickable
shortcut left behind, which just runs the real, unfrozen GUI inside
that environment via ``conda run``. Nothing scientific-stack, JDK,
or Tesseract related is bundled into either binary -- that's the
whole point of this approach over the retired all-in-one binary it
replaced (see ``wiki/decisions/conda-distribution.md`` for why, and
``wiki/development/packaging-pyinstaller-ci.md`` for that retired
binary's own build history). On an actual version tag, a final job
collects all four installer zips and publishes them as downloadable
assets on a GitHub Release -- linked directly from ``README.md``'s
own "Install pblearn" section.

**Documentation** (``.github/workflows/docs.yml``): on every push to
``main``, this rebuilds the Sphinx docs and deploys them to GitHub
Pages. ``docs/_build/`` itself stays gitignored and is never
committed -- it is fully determined by the ``.rst`` sources above it,
so the workflow simply regenerates it fresh each time rather than the
repository tracking generated output.
