Installation
============

There are three genuinely different ways to run pblearn, and most of
this page is about how they differ for dependencies — what a
question can actually import/use when it's auto-graded.

Packaged binary, conda-distributed, or running from source
-------------------------------------------------------------

**Packaged binaries** ("frozen") are the double-click `.app`/`.exe`/
Linux builds described in `README.md
<https://github.com/jwblin/pblearn>`_'s "Alternative: the legacy
all-in-one binary" section. Everything pblearn needs — a Python
runtime, a minimal Java runtime, Tesseract OCR — is bundled inside,
so a student needs nothing else installed at all. Technically,
``sys.frozen`` is true inside a PyInstaller build; every "frozen"
distinction below is really just this one flag. This is the legacy
distribution method, kept available during a transition period; see
the recommended alternative below.

**Conda-distributed** ("installer + launcher") is the recommended
way to install pblearn without a command line: download and run a
small installer once (see README.md's "Install pblearn" section),
which creates a dedicated `conda <https://conda.io>`_ environment
with everything pblearn needs, then leaves a launcher shortcut
behind. From then on, that shortcut runs the real
``python -m pblearn.gui`` inside that environment. Technically this
is *unfrozen* — ``sys.frozen`` is false, same as "running from
source" below — but unlike a typical from-source run, nobody needs
to install or configure a Java/Tesseract/Python toolchain by hand:
the launcher's own environment activation (``conda run -n <env>
--no-capture-output``) guarantees ``java``/``tesseract`` already
resolve on ``PATH`` (and ``JAVA_HOME`` is set) before pblearn ever
starts, confirmed directly against a real conda installation. See
`Which interpreter/compiler grades a question`_ below for exactly
how this fits into that precedence.

**Running from source** ("unfrozen") means cloning the repository and
running ``python3 -m pblearn`` yourself, as :doc:`quickstart`
describes — you supply the Python interpreter (and whatever it has
installed, including any Java/Tesseract toolchain), stdlib-only for
pblearn's own core.

Which one you're using matters most for ``code``/``code_handwritten``
questions (see :ref:`the code-type section <code-languages>` in
:doc:`questions/format`): *which* interpreter/compiler actually
grades a submission, and what that interpreter/compiler can import,
depends on it — see `Which interpreter/compiler grades a question`_
below.

.. _macos-gatekeeper:

macOS: clearing the quarantine flag before first launch
----------------------------------------------------------

pblearn's macOS binaries are ad-hoc signed (needed just to let them
run at all on Apple Silicon) but not notarized by Apple — that needs
a paid Apple Developer Program account, which this project doesn't
have. The practical effect: the first time you open a freshly
downloaded ``pblearn.app``, macOS refuses with "pblearn.app can't be
opened," reacting to the ``com.apple.quarantine`` flag a browser
puts on anything it downloads. Unlike the milder "unidentified
developer" warning some unsigned apps get, this one offers no
"Open Anyway" button anywhere in System Settings → Privacy &
Security — the quarantine flag has to be cleared directly.

``pblearn.app`` and ``pblearn-cli`` each carry their own independent
copy of the Python runtime (and so their own independent quarantine
flag) -- clearing only one leaves the other still quarantined,
surfacing the same "damaged, can't be opened" refusal the first time
*it's* run, for its own copy. Clear the whole extracted folder at
once instead of either binary individually:

.. code-block:: console

   $ xattr -cr /path/to/the/extracted/folder

(Type ``xattr -cr `` with a trailing space in Terminal, then drag the
*extracted folder itself* -- not ``pblearn.app`` -- from Finder into
the Terminal window to fill in the exact path, rather than typing it
by hand; ``-r`` is recursive, so one command covers everything
inside, including both binaries.) This is a one-time step per
download -- double-clicking (or running ``pblearn-cli`` from a
terminal) works normally afterward.

**Conda-distributed installer, same first-run issue, one open
question**: the downloaded ``pblearn-install`` binary itself is ad-
hoc signed the same way, and needs the exact same ``xattr -cr``
treatment the first time it's run, for the exact same reason --
Gatekeeper reacts to the quarantine flag on anything a browser
downloaded, binary size notwithstanding. What's genuinely
**unverified** (no Mac available to confirm this on): whether the
*launcher* shortcut the installer copies into ``~/Applications/
pblearn.app`` afterward -- written locally by ``shutil.copytree()``,
never itself downloaded by a browser -- inherits a quarantine flag
from the installer's own extended attributes, needs no clearing at
all, or needs its own separate ``xattr -cr`` despite never having
been downloaded directly. If the installed shortcut refuses to open
with the same "can't be opened" message after a successful install,
try:

.. code-block:: console

   $ xattr -cr ~/Applications/pblearn.app

as a fallback before assuming something else is wrong.

.. _windows-smartscreen:

Windows: getting past "Windows protected your PC" on first launch
--------------------------------------------------------------------

pblearn's Windows binaries (``pblearn.exe``/``pblearn-cli.exe`` for
the legacy all-in-one build, ``pblearn-install.exe`` for the
conda-distributed installer) aren't code-signed -- that needs a paid
code-signing certificate, which this project doesn't have. The
practical effect: Microsoft Defender SmartScreen shows a blue
"Windows protected your PC" screen the first time you run a freshly
downloaded one, since it has no reputation built up for an unsigned,
rarely-downloaded binary.

Click **"More info"** on that screen, then click the **"Run
anyway"** button that appears underneath once you do. This is a
one-time step per binary per download -- the legacy build's two
separate executables (``pblearn.exe``/``pblearn-cli.exe``) each
trigger their own warning once, same reasoning as the macOS
quarantine-flag split above (two separate files, two separate
first-run checks).

Dependencies by feature
------------------------

Nothing beyond pblearn's stdlib-only core is needed for ordinary use
(auto-graded ``mc``/``short``/``code`` questions, handwritten work,
goals and plans). Extra dependencies are needed only for specific
features, and only when running from source — a packaged binary or
a conda-distributed install already bundles all of them:

* The GUI (``python3 -m pblearn gui``) needs ``pywebview``.
* ``code_handwritten`` questions (OCR'ing a photo of handwritten
  code) need ``pytesseract`` and Tesseract OCR itself.
* ``math_expr`` questions (see :ref:`the math_expr section <math-expr>`
  in :doc:`questions/format`) need ``sympy``, plus an *exact*-pinned
  ``antlr4-python3-runtime`` (never "latest") if any student might
  type LaTeX instead of plain syntax -- the required pin is coupled
  to the exact ``sympy`` version installed (``sympy``'s own
  ``parse_latex()`` checks it), so the packaged binary's pin
  (``==4.10``, for its own bundled ``sympy``) and the conda-
  distributed environment's pin (``antlr-python-runtime=4.11``, for
  its newer bundled ``sympy``; see packaging/environment.yml) are
  deliberately different numbers, not a typo.
* Minting password-locked clones (:doc:`locked-clones`) needs
  ``cryptography``, plus ``qrcode``/``Pillow`` for certificate
  images.
* Batch-verifying certificates from the GUI and exporting the
  results as a spreadsheet needs ``openpyxl`` on top of that.

This doesn't cover what a ``code``/``code_handwritten`` question's
*own* submitted source can import (``numpy``/``matplotlib``/
``pandas``/``scikit-learn``, bundled for exactly that) — see
`Which interpreter/compiler grades a question`_ below. ``math_expr``
grading resolves its own interpreter through that exact same
precedence, since it's "run a short Python program with a timeout"
too, just a pblearn-authored one instead of a student-authored one
-- see :ref:`the math_expr section <math-expr>` in
:doc:`questions/format`.

.. _grading-toolchain:

Which interpreter/compiler grades a question
-----------------------------------------------

A ``code``/``code_handwritten`` question's ``language`` (``python``
by default, or ``java``; see :ref:`the code-type section
<code-languages>` in :doc:`questions/format`) is graded by
running an interpreter or a compiler in a separate process, and a
``math_expr`` question's answer (:ref:`the math_expr section
<math-expr>`) is checked by
running a short, pblearn-authored Python program the same way.
*Which* interpreter/compiler, and what it can additionally import
beyond its own standard library, is configurable, with this
precedence:

**Packaged binary (frozen):**

* **Python**: (1) ``grading.python.interpreter`` in
  :ref:`.pblearnrc <pblearnrc>`, if set; (2) a real ``python3``/
  ``python`` discovered on ``PATH``, if your machine happens to have
  one installed; (3) otherwise, the Python bundled inside the binary
  itself — stdlib plus ``numpy``/``matplotlib``/``pandas``/
  ``scikit-learn``/``sympy``/``antlr4-python3-runtime`` only, nothing
  else. (``sympy``/``antlr4`` are there for pblearn's own
  ``math_expr`` grading script, not student content — tier (3) still
  has to bundle them even though a student's own ``code`` submission
  has no reason to import either.)
* **Java**, and any future compiled/interpreted language: (1)
  ``grading.java.interpreter`` (a JDK/JRE home directory, the same
  way ``JAVA_HOME`` conventionally works — one setting covers both
  ``javac`` and ``java``), if set; (2) discovered on ``PATH``; (3)
  otherwise, the JRE bundled inside the binary — a minimal one
  (``java.base``/``jdk.compiler`` modules only), missing parts of a
  typical JDK's standard library (for example ``java.desktop``/
  AWT-Swing, ``java.sql``, ``java.xml``).

**Running from source (unfrozen):**

* **Python**: always whichever interpreter you ran ``python3 -m
  pblearn`` with, unconditionally — there's no fallback case for
  "the interpreter already running pblearn," so ``.pblearnrc`` and
  ``PATH`` never actually come into play for *this* choice.
* **Java**, and any future language: (1) ``grading.java.interpreter``
  in ``.pblearnrc``, if set; (2) otherwise, a bare ``PATH`` lookup
  (pblearn's long-standing default).

**Conda-distributed (launcher-run)** follows this exact same
"running from source" precedence, unmodified — the launcher runs a
real, unfrozen ``python -m pblearn.gui`` (``sys.frozen`` is false),
so Python is still whichever interpreter is running, and Java is
still ``.pblearnrc`` override first, then a bare ``PATH`` lookup.
The one real difference is *who* guarantees step (2) finds something
usable: under a typical from-source run, that's the student/teacher's
own job (installing a JDK and putting it on ``PATH`` themselves);
under conda-distributed, the launcher's own ``conda run -n <env>
--no-capture-output`` activation step already guarantees
``java``/``tesseract`` resolve correctly before pblearn even starts,
so nobody has to do that by hand.

Separately, **extra library/module search directories**
(``grading.<language>.extra_path`` in ``.pblearnrc``, a comma-
separated directory list) layer on top of whichever interpreter/
compiler the precedence above picked, in every mode including
Python's always-wins case when running from source. This is safe
regardless of which interpreter ends up running, unlike overriding
the interpreter itself: a directory of pure ``.py`` source files (or
``.java``/pre-compiled ``.class``/``.jar`` files for Java) has no
compiled-extension compatibility concern the way mixing two
different Python builds' installed packages would. See
:ref:`pblearnrc`'s own entries for ``grading.<language>.interpreter``/
``.extra_path`` for the exact setting syntax.
