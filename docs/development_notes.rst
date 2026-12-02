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

**Packaged binaries** (``.github/workflows/build.yml``): on a
``vX.Y.Z`` tag push (or a manual run, for testing), a matrix builds
pblearn for Ubuntu, Windows, and macOS (both Apple Silicon and
Intel). Each build produces two executables from one PyInstaller
spec: a console CLI and a windowed, double-click GUI (wrapped in a
proper ``.app`` on macOS). A per-OS minimal Java runtime (via
``jlink``) and a Tesseract OCR binary are bundled in, so Java code
questions and handwritten-code OCR both work with nothing to install
separately. On an actual version tag, a final job collects all four
builds and publishes them as downloadable assets on a GitHub Release
-- see the "Download packaged binaries" table in ``README.md``.

**Documentation** (``.github/workflows/docs.yml``): on every push to
``main``, this rebuilds the Sphinx docs and deploys them to GitHub
Pages. ``docs/_build/`` itself stays gitignored and is never
committed -- it is fully determined by the ``.rst`` sources above it,
so the workflow simply regenerates it fresh each time rather than the
repository tracking generated output.
