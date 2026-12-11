# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: builds two executables from one Analysis each --
a console CLI (``pblearn-cli``) and a windowed, double-click GUI
(``pblearn``) -- plus, on macOS, wraps the GUI one in a proper
``.app``. See wiki/decisions/packaging-pyinstaller-ci.md for why two
executables and why numpy/matplotlib/pandas/scikit-learn/the JRE/
Tesseract need the explicit handling below.

Run from the repo root: ``pyinstaller packaging/pblearn.spec``.
"""

import os
import sys

from PyInstaller.utils.hooks import collect_all

block_cipher = None
root = os.path.dirname(os.path.dirname(os.path.abspath(SPEC)))

# numpy/matplotlib/pandas/scikit-learn are never imported by pblearn's
# own code -- only by student-submitted question content, invisible
# to PyInstaller's static import analysis -- so they're forced in
# explicitly, which also pulls in their own hook-numpy.py/
# hook-matplotlib.py/hook-pandas.py/hook-sklearn.py data files
# (matplotlib's mpl-data, etc.) that would otherwise be skipped too.
# "sklearn", not "scikit-learn", below -- collect_all() keys on the
# actual importable module name, not the PyPI distribution name;
# confirmed directly, "scikit-learn" silently collects nothing at all
# (a warning, not an error) rather than failing loudly.
#
# sympy/antlr4 need the exact same explicit treatment for a different
# reason: grading.grade_math_expr's "import sympy" lives inside a
# *string* (the verification script template it writes to a temp
# file and runs), not a real import statement anywhere in pblearn's
# own source -- just as invisible to PyInstaller's static analysis as
# a student's own "import numpy" is. "antlr4", not
# "antlr4-python3-runtime" -- same importable-name-vs-PyPI-name split
# as sklearn/scikit-learn above.
#
# pythonnet needs the exact same explicit treatment, for a different
# reason, specific to Windows: pywebview's winforms.py backend
# bridges to .NET via pythonnet's `clr` module, which needs its own
# Python.Runtime.dll *and* a sibling Python.Runtime.deps.json sitting
# next to it -- a real user's own Windows binary reproduced exactly
# this directly ("Failed to resolve Python.Runtime.Loader.Initialize"),
# confirmed by checking pythonnet's actual wheel contents:
# PyInstaller's own binary analysis finds and copies the .dll itself
# (since Python has to load it), but has no way to know about the
# .deps.json sitting beside it -- that relationship is enforced by
# .NET's own hosting/dependency-resolution convention, entirely
# outside Python's import system, so only an explicit collect_all()
# (data *and* binaries, same as every other entry here) brings both
# files along together. Unlike everything else in this loop,
# pythonnet genuinely isn't installed at all outside Windows --
# pywebview's own dependency on it is marked
# `sys_platform == "win32"` (confirmed directly in its wheel
# metadata) -- so it's collected separately, guarded by platform,
# rather than added to the shared list below: calling collect_all()
# on a package that was never pip-installed raises, which would
# otherwise break the macOS/Linux builds that never needed it at all.
hiddenimports = []
collected_datas = []
collected_binaries = []
for pkg in (
    "numpy",
    "matplotlib",
    "pandas",
    "sklearn",
    "sympy",
    "antlr4",
):
    datas, binaries, imports = collect_all(pkg)
    collected_datas += datas
    collected_binaries += binaries
    hiddenimports += imports

if sys.platform == "win32":
    datas, binaries, imports = collect_all("pythonnet")
    collected_datas += datas
    collected_binaries += binaries
    hiddenimports += imports

datas = collected_datas + [
    (os.path.join(root, "pblearn", "modules"), "pblearn/modules"),
    (os.path.join(root, "pblearn", "gui", "static"), "pblearn/gui/static"),
    (os.path.join(root, "LICENSE"), "."),
    (os.path.join(root, "docs", "credits.rst"), "docs"),
]

if sys.platform.startswith("linux"):
    # install-linux.sh turns this onedir build into a real
    # double-clickable app-menu entry -- see packaging/pblearn.desktop
    # and packaging/install-linux.sh's own docstring-equivalent
    # comment for why a bare extracted ELF binary isn't enough.
    datas += [
        (
            os.path.join(root, "packaging", "pblearn.desktop"),
            ".",
        ),
        (
            os.path.join(root, "packaging", "install-linux.sh"),
            ".",
        ),
    ]

# Staged by the CI workflow (see .github/workflows/build.yml) before
# this spec runs -- a jlinked JRE under build/jre, a Tesseract binary
# (+ shared libs + eng.traineddata) under build/tesseract. Guarded so
# a local test build without either staged still succeeds -- Java/OCR
# then simply fall back to PATH via grading.bundled_bin(), exactly as
# an unfrozen run always has.
for src, dest in (
    (os.path.join(root, "build", "jre"), "jre"),
    (os.path.join(root, "build", "tesseract"), "tesseract"),
):
    if os.path.isdir(src):
        datas.append((src, dest))

a_cli = Analysis(
    [os.path.join(root, "pblearn", "__main__.py")],
    pathex=[root],
    datas=datas,
    binaries=collected_binaries,
    hiddenimports=hiddenimports,
)

a_gui = Analysis(
    [os.path.join(root, "packaging", "gui_entry.py")],
    pathex=[root],
    datas=datas,
    binaries=collected_binaries,
    hiddenimports=hiddenimports,
)

# No MERGE() between a_cli/a_gui, deliberately -- it used to be here,
# sharing every binary the two executables have in common (numpy,
# pandas, sklearn, sympy, the JRE, Tesseract, even Python itself) via
# PyInstaller-generated symlinks from one COLLECT()'s output into the
# other's, to avoid shipping two full copies. Removed after a real
# user's macOS build turned out broken in two different ways at
# once: pblearn.app (the BUNDLE()-wrapped GUI target) ended up with
# *no* Python runtime at all under Contents/Frameworks -- MERGE() had
# put the only real copy under pblearn-cli's own _internal/, with no
# working cross-reference back into the .app -- while pblearn-cli's
# own copy of that same real file failed macOS's library-signature
# validation at load time ("library load disallowed by system
# policy"). Both point at the same place: PyInstaller's per-output
# macOS ad-hoc codesigning pass doesn't handle MERGE()-rewritten
# (symlinked) entries correctly. Every shared binary is now a real,
# independently-collected copy in *each* output -- a larger download
# (each of pblearn/pblearn-cli carries its own full copy of
# numpy/pandas/scikit-learn/sympy/the JRE/etc.), but it removes the
# entire class of cross-output bug this was, which a Linux dev
# machine with no real Mac to iteratively test against can't safely
# debug further. See wiki/decisions/packaging-pyinstaller-ci.md's
# Follow-on section for the full incident.

pyz_cli = PYZ(a_cli.pure, a_cli.zipped_data, cipher=block_cipher)
pyz_gui = PYZ(a_gui.pure, a_gui.zipped_data, cipher=block_cipher)

# icon= is left unset (PyInstaller's default) until a real icon asset
# exists at these paths -- not a blocker for a first working build.
_icns = os.path.join(root, "packaging", "icons", "pblearn.icns")
_ico = os.path.join(root, "packaging", "icons", "pblearn.ico")

exe_cli = EXE(
    pyz_cli,
    a_cli.scripts,
    [],
    exclude_binaries=True,
    name="pblearn-cli",
    console=True,
)

exe_gui = EXE(
    pyz_gui,
    a_gui.scripts,
    [],
    exclude_binaries=True,
    name="pblearn",
    console=False,
    icon=_ico if os.path.exists(_ico) else None,
)

coll_cli = COLLECT(
    exe_cli,
    a_cli.binaries,
    a_cli.zipfiles,
    a_cli.datas,
    name="pblearn-cli",
)

coll_gui = COLLECT(
    exe_gui,
    a_gui.binaries,
    a_gui.zipfiles,
    a_gui.datas,
    name="pblearn",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll_gui,
        name="pblearn.app",
        icon=_icns if os.path.exists(_icns) else None,
        bundle_identifier="org.pblearn.app",
    )
