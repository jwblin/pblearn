# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: builds the conda-distribution installer, a
single onefile binary with no ``collect_all()`` calls -- nothing it
bundles lives in this binary itself; every real Python/native
dependency gets installed into the conda environment instead. See
packaging/conda_dist/__init__.py for why ``packaging/`` itself must
never become a real Python package, and why ``pathex`` below points
at it rather than the repo root.

Must be run *after* launcher.spec has already produced its own
output (and, on macOS, after build.yml's own "Zip the launcher .app
for embedding" step) -- this spec embeds that build's binary (a
single flat zip of the whole ``.app``, on macOS) as data, copied or
extracted out by install.py's install_desktop_shortcut() at install
time. See .github/workflows/build.yml's ``build-conda-dist`` job for
the build order this depends on.

Run from the repo root:
``pyinstaller packaging/conda_dist/installer/installer.spec``.
"""

import os
import sys

block_cipher = None
packaging_dir = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(SPEC)))
)
root = os.path.dirname(packaging_dir)

if sys.platform == "win32":
    launcher_name = "pblearn-launch.exe"
elif sys.platform == "darwin":
    # A flat zip of the whole .app, not the .app directory itself --
    # see this spec's own module docstring and build.yml's "Zip the
    # launcher .app for embedding" step for why: a real macOS install
    # found the bundled .app directory simply missing at runtime
    # despite a clean, error-free CI build, very likely PyInstaller's
    # own onefile runtime extraction failing silently on the .app
    # bundle's internal symlinks.
    launcher_name = "pblearn-launch-app.zip"
else:
    launcher_name = "pblearn-launch"

launcher_built_path = os.path.join(root, "dist", launcher_name)

datas = [
    (os.path.join(packaging_dir, "environment.yml"), "."),
    # pblearn's own source tree, plus the packaging metadata
    # install.py's pip_install_pblearn() needs to `pip install` it
    # into the conda environment -- environment.yml only lists
    # conda-forge dependencies, never pblearn itself. See
    # pyproject.toml's own header comment at the repo root.
    (os.path.join(root, "pblearn"), "pblearn_src/pblearn"),
    (os.path.join(root, "pyproject.toml"), "pblearn_src"),
    (os.path.join(root, "MANIFEST.in"), "pblearn_src"),
]

if os.path.exists(launcher_built_path):
    datas.append((launcher_built_path, "."))
# else: a local test build of installer.spec run on its own, without
# building launcher.spec first (and, on macOS, zipping its output)
# -- install.py's own shortcut-placement step would then be given a
# nonexistent path at install time. Fine for exercising everything
# else about the installer; CI's build-conda-dist job always does
# both steps first for a real release, per that job's own ordering.

a = Analysis(
    [os.path.join(packaging_dir, "conda_dist", "installer", "__main__.py")],
    pathex=[packaging_dir],
    datas=datas,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# icon= is left unset (PyInstaller's default) until a real icon asset
# exists at these paths -- not a blocker for a first working build.
_ico = os.path.join(packaging_dir, "icons", "pblearn.ico")
_icns = os.path.join(packaging_dir, "icons", "pblearn.icns")

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="pblearn-install",
    console=False,
    icon=_ico if os.path.exists(_ico) else None,
)

if sys.platform == "darwin":
    app = BUNDLE(
        exe,
        name="pblearn-install.app",
        icon=_icns if os.path.exists(_icns) else None,
        bundle_identifier="org.pblearn.installer",
    )
