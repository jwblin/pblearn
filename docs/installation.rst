Installation
============

There are two genuinely different ways to run pblearn today, and
most of this page is about how they differ for dependencies — what a
question can actually import/use when it's auto-graded. An earlier,
now-retired packaged-binary method is covered separately, at the
bottom of this page, for anyone still using that old download.

Conda-distributed, or running from source
---------------------------------------------

**Conda-distributed** ("installer + launcher") is the recommended
way to install pblearn without a command line: download and run a
small installer once (see `README.md
<https://github.com/jwblin/pblearn>`_'s "Install pblearn" section),
which creates a dedicated `conda <https://conda.io>`_ environment
with everything pblearn needs, then leaves a launcher shortcut
behind. From then on, that shortcut runs the real
``python -m pblearn.gui`` inside that environment. Technically this
is *unfrozen* — ``sys.frozen`` is false, same as "running from
source" below — but unlike a typical from-source run, nobody needs
to install or configure a Java toolchain or the OCR packages by
hand: the installer pip-installs ``paddleocr``/``paddlepaddle``
straight into the environment (see `Dependencies by feature`_
below), and the launcher's own environment activation (``conda run
-n <env> --no-capture-output``) guarantees ``java`` already resolves
on ``PATH`` (and ``JAVA_HOME`` is set) before pblearn ever starts,
confirmed directly against a real conda installation. See `Which
interpreter/compiler grades a question`_ below for exactly how this
fits into that precedence.

Before downloading or installing anything, the installer checks that
the drive it would install onto actually has enough free space —
roughly 6GB for the install itself (the largest single pieces are
the OCR packages, ``paddleocr``/``paddlepaddle`` at ~790MB, and, on
Linux specifically, the GUI's own bundled web-rendering engine) plus
a 3GB cushion left over afterward. If there isn't enough, it stops
immediately with a clear message naming how much is needed and how
much is actually available, rather than starting a multi-gigabyte
download and failing partway through with a half-finished
environment left behind.

**Running from source** ("unfrozen") means cloning the repository and
running ``python3 -m pblearn`` yourself, as :doc:`quickstart`
describes — you supply the Python interpreter (and whatever it has
installed, including any Java toolchain and the OCR packages),
stdlib-only for pblearn's own core.

Which one you're using matters most for ``code``/``code_handwritten``
questions (see :ref:`the code-type section <code-languages>` in
:doc:`questions/format`): *which* interpreter/compiler actually
grades a submission, and what that interpreter/compiler can import,
depends on it — see `Which interpreter/compiler grades a question`_
below.

.. _conda-env-info:

Finding the conda environment pblearn is using
------------------------------------------------

A conda-distributed install creates its own dedicated conda
environment (see above) — if you ever need to add a package to it
directly (``conda install``/``pip install``, e.g. because a question
needs something not already there), you need that environment's
exact name and location first. Two ways to find it, without touching
a terminal yourself if you don't want to:

* **The GUI's About window** (the rail's "About" button) shows the
  conda environment's name and full path, right under the version
  number — or says "Not running inside a conda environment" if the
  GUI itself isn't currently running inside one (e.g. a from-source
  run with no conda active).
* **The command line**: ``pblearn env`` prints the same two things,
  plus the exact Python interpreter being used (``sys.executable``)
  either way — shown even when not running inside a conda
  environment at all, since that's still the one concrete fact that
  explains why a package isn't being found: it names exactly which
  ``python`` ``conda install``/``pip install`` needs to target.

Either reports the *currently running* process's own environment,
nothing pre-recorded or assumed — including when an environment's
interpreter is invoked directly by its full path
(``~/anaconda3/envs/<name>/bin/python3 -m pblearn env``) rather than
via ``conda activate``/``conda run``: that bypasses conda's own
activation entirely, so neither ``CONDA_PREFIX`` nor
``CONDA_DEFAULT_ENV`` get set, but the directory the interpreter
itself lives in is still detectably a conda environment (every one
has its own ``conda-meta/`` subdirectory), so this is detected either
way.

Once you have the path, activate it directly
(``conda activate <path>``, or ``<path>/bin/conda`` on its own) before
running ``conda install``/``pip install`` — installing into the
*wrong* environment (e.g. your own shell's default one, if different)
would add the package somewhere pblearn itself never looks.

.. _macos-gatekeeper:

macOS: clearing the quarantine flag before first launch
----------------------------------------------------------

The downloaded installer (and, on macOS, every double-click binary
pblearn has ever shipped) is ad-hoc signed — needed just to let it
run at all on Apple Silicon — but not notarized by Apple, which
needs a paid Apple Developer Program account this project doesn't
have. The practical effect: the first time you run a freshly
downloaded ``pblearn-install.app``, macOS refuses to open it,
reacting to the ``com.apple.quarantine`` flag a browser puts on
anything it downloads. Unlike the milder "unidentified developer"
warning some unsigned apps get, this one offers no "Open Anyway"
button anywhere in System Settings → Privacy & Security — the
quarantine flag has to be cleared directly:

.. code-block:: console

   $ xattr -cr /path/to/pblearn-install.app

(Type ``xattr -cr `` with a trailing space in Terminal, then drag
the downloaded ``pblearn-install.app`` itself from Finder into the
Terminal window to fill in the exact path, rather than typing it by
hand.) This is a one-time step per download — running it again
afterward works normally.

**One open question, genuinely unverified** (no Mac available to
confirm this on): whether the *launcher* shortcut the installer
copies into ``~/Applications/pblearn.app`` afterward — written
locally on the machine itself, never downloaded by a browser —
inherits a quarantine flag from the installer's own extended
attributes, needs no clearing at all, or needs its own separate
``xattr -cr`` despite never having been downloaded directly. If the
installed shortcut refuses to open with the same "can't be opened"
message after a successful install, try:

.. code-block:: console

   $ xattr -cr ~/Applications/pblearn.app

as a fallback before assuming something else is wrong.

.. _windows-smartscreen:

Windows: getting past "Windows protected your PC" on first launch
--------------------------------------------------------------------

The downloaded installer (``pblearn-install.exe``) isn't code-signed
— that needs a paid code-signing certificate, which this project
doesn't have. The practical effect: Microsoft Defender SmartScreen
shows a blue "Windows protected your PC" screen the first time you
run it, since it has no reputation built up for an unsigned,
rarely-downloaded binary.

Click **"More info"** on that screen, then click the **"Run
anyway"** button that appears underneath once you do. This is a
one-time step per download.

Dependencies by feature
------------------------

Nothing beyond pblearn's stdlib-only core is needed for ordinary use
(auto-graded ``mc``/``short``/``code`` questions, handwritten work,
goals and plans). Extra dependencies are needed only for specific
features, and only when running from source — a conda-distributed
install already bundles all of them:

* The GUI (``python3 -m pblearn gui``) needs ``pywebview``.
* ``code_handwritten`` questions (OCR'ing a photo of handwritten
  code) need ``paddleocr`` and ``paddlepaddle`` -- roughly 790MB
  installed (``paddlepaddle`` itself is about 700MB of that; the
  rest is ``paddleocr``/``paddlex`` plus the OCR model weights they
  download on first use). This is a meaningfully larger dependency
  than most of pblearn's other optional pieces, chosen deliberately
  anyway: being able to grade handwritten work at all, not just
  typed code, is one of pblearn's distinguishing features (see
  "What this is" in the project's own ``CLAUDE.md``), and a
  genuinely working OCR engine is what makes that feature usable in
  practice rather than just nominally supported. See
  ``wiki/decisions/ocr-package-investigation.md`` in the repository
  (not published with these docs) for how this package was chosen
  over the alternatives that were tried.
* ``math_expr`` questions (see :ref:`the math_expr section <math-expr>`
  in :doc:`questions/format`) need ``sympy``, plus an *exact*-pinned
  ``antlr4-python3-runtime`` (never "latest") if any student might
  type LaTeX instead of plain syntax -- the required pin is coupled
  to the exact ``sympy`` version installed (``sympy``'s own
  ``parse_latex()`` checks it); re-check it (see
  packaging/environment.yml) whenever ``sympy`` is bumped, rather
  than carrying the number forward from memory.
* Minting password-locked clones (:doc:`locked-clones`) needs
  ``cryptography``, plus ``qrcode``/``Pillow`` for certificate
  images.
* Batch-verifying certificates from the GUI and exporting the
  results as a spreadsheet needs ``openpyxl`` on top of that.

This doesn't cover what a ``code``/``code_handwritten`` question's
*own* submitted source can import (``numpy``/``matplotlib``/
``pandas``/``scikit-learn``) — see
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
--no-capture-output`` activation step already guarantees ``java``
resolves correctly before pblearn even starts, so nobody has to do
that by hand. (OCR's ``paddleocr``/``paddlepaddle`` need no ``PATH``
activation at all, unlike the Tesseract they replaced -- they're
plain pip-installed packages the installer already put straight
into the environment's ``site-packages``.)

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

Legacy: the retired packaged binary (v0.1.12)
-------------------------------------------------

Before the conda-distributed installer above, pblearn shipped as a
single, double-click ``.app``/``.exe``/Linux build per OS with a
Python runtime, a minimal Java runtime, and Tesseract OCR all bundled
directly inside — "frozen," in the sense that ``sys.frozen`` is true
inside a PyInstaller build. This method was retired as of v0.1.13,
after real-hardware testing across all three OSes showed the
all-in-one approach fundamentally fragile to keep maintaining (a
long tail of platform-specific packaging bugs, culminating in a
Windows GUI launch failure specific to PyInstaller-freezing that
real testing confirmed had no practical fix within that approach).
The last version built this way, **v0.1.12**, remains downloadable
for anyone still using it; no newer version of it exists or will be
built.

.. list-table::
   :header-rows: 1

   * - OS
     - Zipped
     - Unzipped
   * - macOS (Apple Silicon)
     - 482.3 MB
     - 1051.5 MB
   * - macOS (Intel)
     - 511.5 MB
     - 1099.0 MB
   * - Windows
     - 395.9 MB
     - 852.1 MB
   * - Ubuntu / Linux
     - 488.0 MB
     - 1132.7 MB

Download: `v0.1.12 release assets
<https://github.com/jwblin/pblearn/releases/tag/v0.1.12>`_. Unzip,
then **macOS**: double-click ``pblearn.app``. **Windows**:
double-click ``pblearn.exe``. **Ubuntu/Linux**: run
``sh install-linux.sh`` once from inside the extracted folder, then
launch "pblearn" from your application menu like any other app. A
``pblearn-cli``/``pblearn-cli.exe`` ships alongside the GUI binary in
the same folder, for anyone who specifically wants terminal/
scripting access.

**macOS, one-time per download**: ``pblearn.app`` and ``pblearn-cli``
each carry their own independent copy of the Python runtime, and so
their own independent quarantine flag — clearing only one leaves the
other still quarantined, surfacing the same refusal the first time
*it's* run, for its own copy. Clear the whole extracted folder at
once instead of either binary individually:
``xattr -cr /path/to/the/extracted/folder``.

**Windows, one-time per download**: same SmartScreen screen as the
current installer (see above) — the two separate executables
(``pblearn.exe``/``pblearn-cli.exe``) each trigger their own warning
once, since they're separate files.

**Packaged binary (frozen) toolchain precedence**, for reference:

* **Python**: (1) ``grading.python.interpreter`` in
  :ref:`.pblearnrc <pblearnrc>`, if set; (2) a real ``python3``/
  ``python`` discovered on ``PATH``, if your machine happens to have
  one installed; (3) otherwise, the Python bundled inside the binary
  itself — stdlib plus ``numpy``/``matplotlib``/``pandas``/
  ``scikit-learn``/``sympy``/``antlr4-python3-runtime`` only, nothing
  else.
* **Java**, and any future compiled/interpreted language: (1)
  ``grading.java.interpreter`` (a JDK/JRE home directory, the same
  way ``JAVA_HOME`` conventionally works), if set; (2) discovered on
  ``PATH``; (3) otherwise, the JRE bundled inside the binary — a
  minimal one (``java.base``/``jdk.compiler`` modules only), missing
  parts of a typical JDK's standard library (for example
  ``java.desktop``/AWT-Swing, ``java.sql``, ``java.xml``).
