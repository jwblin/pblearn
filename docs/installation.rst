Installation
============

There are two genuinely different ways to run pblearn, and most of
this page is about how they differ for dependencies — what a
question can actually import/use when it's auto-graded.

Packaged binaries vs. running from source
------------------------------------------

**Packaged binaries** ("frozen") are the double-click `.app`/`.exe`/
Linux builds described in `README.md
<https://github.com/jwblin/pblearn>`_'s "Download packaged binaries"
and "Installing" sections. Everything pblearn needs — a Python
runtime, a minimal Java runtime, Tesseract OCR — is bundled inside,
so a student needs nothing else installed at all. Technically,
``sys.frozen`` is true inside a PyInstaller build; every "frozen"
distinction below is really just this one flag.

**Running from source** ("unfrozen") means cloning the repository and
running ``python3 -m pblearn`` yourself, as :doc:`quickstart`
describes — you supply the Python interpreter (and whatever it has
installed), stdlib-only for pblearn's own core.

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

Dependencies by feature
------------------------

Nothing beyond pblearn's stdlib-only core is needed for ordinary use
(auto-graded ``mc``/``short``/``code`` questions, handwritten work,
goals and plans). Extra dependencies are needed only for specific
features, and only when running from source — a packaged binary
already bundles all of them:

* The GUI (``python3 -m pblearn gui``) needs ``pywebview``.
* ``code_handwritten`` questions (OCR'ing a photo of handwritten
  code) need ``pytesseract`` and Tesseract OCR itself.
* ``math_expr`` questions (see :ref:`the math_expr section <math-expr>`
  in :doc:`questions/format`) need ``sympy``, plus
  ``antlr4-python3-runtime==4.10`` — an exact pin, not "latest" — if
  any student might type LaTeX instead of plain syntax.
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
