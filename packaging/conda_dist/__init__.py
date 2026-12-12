"""Shared code for pblearn's conda-based installer and launcher.

Deliberately its own top-level package (``conda_dist``), not nested
under a ``packaging`` package -- ``packaging`` is also the name of a
very widely used third-party library (a transitive dependency of
setuptools, pip, and several of pblearn's own conda-forge
dependencies). Adding ``packaging/__init__.py`` would shadow that
real library for anything importing it while this repo's
``packaging/`` directory sits on ``sys.path``. Each PyInstaller spec
in this directory points its own ``pathex`` at ``packaging/`` itself
(not the repo root), so ``conda_dist`` is the package name actually
seen, with nothing above it.
"""
