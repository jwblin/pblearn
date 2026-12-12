# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: builds pblearn's launcher, a single small
onefile binary with no native-dependency surface of its own (it only
ever shells out to ``conda run``, never imports anything of
pblearn's own scientific stack directly). See
packaging/conda_dist/__init__.py for why ``packaging/`` itself must
never become a real Python package, and why ``pathex`` below points
at it rather than the repo root.

Built *before* installer.spec in CI -- see
.github/workflows/build.yml's ``build-conda-dist`` job -- since
installer.spec embeds this build's own output as data.

Run from the repo root:
``pyinstaller packaging/conda_dist/launcher/launcher.spec``.
"""

import os
import sys

block_cipher = None
packaging_dir = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(SPEC)))
)

a = Analysis(
    [os.path.join(packaging_dir, "conda_dist", "launcher", "__main__.py")],
    pathex=[packaging_dir],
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
    name="pblearn-launch",
    console=False,
    icon=_ico if os.path.exists(_ico) else None,
)

if sys.platform == "darwin":
    # install.py's install_desktop_shortcut() shutil.copytree()s this
    # whole .app directory as the launcher payload -- onefile EXE()
    # output on the other two platforms is instead a single file,
    # copied with shutil.copy2().
    app = BUNDLE(
        exe,
        name="pblearn-launch.app",
        icon=_icns if os.path.exists(_icns) else None,
        bundle_identifier="org.pblearn.launcher",
    )
