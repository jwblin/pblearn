Architecture
============

Data flows from question files to a library, to a plan, to the interactive
session; progress is persisted separately. Two front ends drive this same
pipeline: the CLI (``cli.py``) and the desktop GUI (``gui/``, see
`GUI front end`_ below) — neither one is aware of the other.

.. code-block:: text

   question files --> Library --> build_plan --> session --> CLI / GUI
                                                     |
                                                   Store (progress.json)

High-level pattern
-------------------

pblearn's core is a single-process tool, not a client/server or web
application — true of both the CLI and the GUI, even though the GUI opens
a window. Each invocation of ``python3 -m pblearn`` (or
``python3 -m pblearn.gui``) does the same four things and exits (the GUI's
"exits" is when its window closes):

#. Load every question file into an in-memory :doc:`Library <questions/index>`.
#. Load the on-disk :class:`~pblearn.store.Store` (goals, plans, attempts).
#. Derive a :class:`~pblearn.graph.Plan` from the library and the student's
   mastered questions.
#. Run one command against that plan (show it, grade an attempt, edit goals,
   ...) and, if anything changed, save the store.

The pattern this produces is closer to **pure computation over a persisted
log** than to a typical stateful application:

* The plan is *never stored*. It is a pure function of the loaded questions
  and the set of mastered question ids, so :func:`~pblearn.graph.build_plan`
  can be called as often as needed and always reflects the current modules
  and progress.
* Progress is an *append-only history* of attempts. Nothing is mutated in
  place; mastery, streaks and "is this unlocked" are all derived by reducing
  that history (see :func:`~pblearn.session.mastered`,
  :func:`~pblearn.store.Store.streak`). A saved plan is the one piece of
  named, mutable state, and even it is just a list of goal names.

There is no ORM, no schema migration and no service boundary: the "database"
is a single JSON file, read whole into memory and written back atomically.

Repository structure
---------------------

.. code-block:: text

   pblearn/                  the installable package
       __main__.py             `python3 -m pblearn` entry point
       cli.py                  argument parsing and command dispatch
       question.py              Question dataclass + front matter parser
       rc.py                     reads/writes .pblearnrc (matplotlibrc-style)
       library.py               loads modules, indexes id/module/concept
       graph.py                 build_plan, pool selection, tree rendering
       grading.py                per-type auto-graders
       session.py                mastery rules, the interactive attempt flow
       store.py                  JSON-backed goals, plans, attempts
       clone.py                  locked-clone KDF/encryption/signing primitives
       mint.py                   teacher: build locked-clone bundles from a plan
       badge.py                  mastery-certificate payload/QR-PNG rendering
       verify.py                 teacher: check a certificate against a roster
       gui/                      desktop GUI (pywebview); see below
           __main__.py              `python3 -m pblearn.gui` entry point
           bridge.py                the Api class (the GUI's own js_api)
           ocr.py                   OCR + handwritten-similarity check
           static/                  index.html/app.js/style.css
       modules/                  the bundled, BSD-licensed question modules
           intro_python/
               module.json
               questions/*.md
           intro_java/
               module.json
               questions/*.md
           trace_practice/
               module.json
               questions/*.md
   tests/
       test_pblearn.py          the whole test suite (see below)
   docs/                       this Sphinx documentation (see docs/conf.py)
   notes/                      the original design notes (not shipped code)
   README.md, CLAUDE.md, LICENSE

A **question module** (``pblearn/modules/<name>/``) is data, not code: a
``module.json`` with the module's metadata and a ``questions/`` directory of
Markdown files, discoverable in the same shape whether it is bundled, sits in
``~/.pblearn/modules``, or is pointed to with ``--modules`` or
``PBLEARN_MODULE_PATH``. See :doc:`questions/modules`.

GUI front end
---------------

``pblearn/gui/`` is a second driver over the exact same
``library``/``graph``/``session``/``grading`` layers ``cli.py`` already
uses — not a separate implementation of pblearn's logic, just a second
way to call into it (see :doc:`gui` for how to actually use it, and
:ref:`gui-technology-reasoning`/:ref:`gui-layout-reasoning` for why it
looks the way it does). It follows the same layering rule as the CLI
(nothing below ``session.py`` knows it exists), with one deliberate,
narrow exception: ``session.py``'s handwritten-code attempt flow
imports OCR support from ``pblearn.gui.ocr`` — but only inside the one
function that needs it, and only when a ``code_handwritten`` question
is actually attempted, so importing ``pblearn.session``/``pblearn.cli``
(as every other command, and the whole test suite, already does)
never requires the GUI's extra dependencies.

Those extra dependencies — ``pywebview`` for the window itself, and
``paddleocr``/``paddlepaddle`` for OCR — are why the GUI is a separate
subpackage rather than part of the stdlib-only core described below:
nothing outside ``pblearn/gui/`` imports any of them. Running
``python3 -m pblearn.gui`` starts a local, loopback-only HTTP server
(serving ``gui/static/`` to the native window itself — never reachable
from outside the machine) and a native window whose JavaScript calls
into a small bridge class, ``Api`` (``bridge.py``), over pywebview's own
``js_api`` mechanism. ``Api``'s methods are themselves thin: they call
straight into ``session``/``graph``/``grading``, the same functions the
CLI calls, and return plain JSON-serializable data.

Architecture rules
-------------------

These constraints are what keep the pipeline in "High-level pattern" true;
please preserve them when changing the code.

* **Layered, one-directional imports, no cycles.** Each module only imports
  from modules below it:

  .. code-block:: text

     question  <-  library  <-  graph  <-  session  <-  cli
     rc  <-----------|                        ^-------  gui/
     grading  <-----------------------------|
     store  <----------------------------------------  cli, gui/
     condaenv  <--------------------------------------  cli, gui/

  ``question.py``, ``rc.py``, ``grading.py`` and ``condaenv.py`` do not
  import any other ``pblearn`` module. ``cli.py`` is the only module that
  imports :mod:`argparse` or reads ``sys.argv``; nothing below it knows it
  is being driven by a command line, or (for ``gui/``) a desktop window — see
  `GUI front end`_ above for its one narrow, deliberate exception to this.

  The locked-clone subsystem (:doc:`locked-clones`) is a mostly
  separate layering of its own, rooted at ``clone.py`` — a true leaf,
  like ``rc.py`` — rather than threaded through the core pipeline
  above:

  .. code-block:: text

     clone  <-  store                 (store.py's optional at-rest encryption)
     clone  <-  library               (library.py's optional at-rest encryption)
     clone  <-  badge  <-  verify     (certificate signing/checking)
     clone, library, store  <-  mint  (teacher-side bundle creation)
     clone, badge  <-  gui/bridge.py  (lock gate, certificate generation)
     clone, mint, verify  <-  cli.py  (the mint/verify subcommands)

  ``store.py`` and ``library.py`` are the exceptions to
  "``question.py``, ``rc.py`` and ``grading.py`` import nothing else"
  above: each imports ``clone.py`` for its own optional ``key=``
  at-rest encryption (``progress.json`` for the one, every module
  file under a locked clone's own ``modules/`` -- including
  ``module.json`` -- for the other, since a question's ``tests``/
  ``expected``/``answer:`` is the answer key for it), and nothing
  else.
* **Single owner per resource.** Only ``library.py`` walks module
  directories on disk; only ``store.py`` reads or writes
  ``progress.json``; only ``rc.py`` reads or writes ``.pblearnrc``;
  only ``clone.py`` reads or writes ``clone.json``/``clone.key``;
  only ``grading.py`` spawns the student's code as a subprocess; only
  ``session.py`` talks to the user (through the ``IO`` class). If you need
  one of these things, call through that module rather than reaching
  around it. The GUI's Settings panel (``bridge.py``) goes through
  ``rc.write_rc()`` for this reason, rather than writing the file
  itself.
* **The plan is derived, never edited.** Code must not mutate a
  :class:`~pblearn.graph.Plan` in place or cache one across commands; call
  :func:`~pblearn.graph.build_plan` again. The only thing worth persisting
  is the *inputs* to that function (goals and attempts).
* **Progress is append-only.** Add a new attempt record with
  :meth:`Store.record <pblearn.store.Store.record>` rather than editing an
  old one. There are two sanctioned exceptions:
  :meth:`~pblearn.store.Store.resolve_pending`, which flips a ``pending``
  handwritten attempt to ``correct``/``incorrect`` once an instructor has
  reviewed it, and :meth:`~pblearn.store.Store.reset` (the ``reset``
  command), which erases a question's history outright rather than
  appending to it.
* **Standard library only, Python 3.8+ syntax, for the core.** Everything
  under ``pblearn/`` except ``gui/`` has no third-party runtime dependency,
  so a student can run the CLI with nothing but a Python interpreter.
  ``pblearn/gui/`` is the one deliberate exception (see `GUI front end`_
  above) — it needs ``pywebview``, and ``paddleocr``/``paddlepaddle``
  for ``code_handwritten`` questions specifically. ``clone.py`` is a
  second, narrower exception: it needs ``cryptography``, imported
  lazily inside only the functions that actually
  encrypt/decrypt/sign/verify (the same lazy-import precedent
  ``session.py`` already set for ``paddleocr``), so a plain
  ``import pblearn.clone`` — and therefore
  ordinary pblearn use of any kind — never requires it. ``badge.py``
  adds ``qrcode``/``Pillow`` the same lazy way, inside
  :func:`~pblearn.badge.render_png` only. These three only matter for
  minting a clone, unlocking one in the GUI, or generating/verifying a
  certificate — see :doc:`locked-clones`. Avoid syntax newer than 3.8
  everywhere (for example, no ``match`` statements, no ``:=`` in
  older-incompatible positions).
* **80-column lines, and a docstring on every class, method and function**,
  including nested helpers and test methods, with blank lines separating the
  logical steps inside a function. See ``CLAUDE.md`` for the reasoning; run
  ``black -l 80`` before committing.

Data flow and communication
----------------------------

Everything is an in-process Python function call; there is no network layer
and no message serialization between components. The only two forms of
inter-process communication are: spawning the student's code as a
subprocess to grade it (:mod:`pblearn.grading`), and spawning ``$EDITOR``
to let the student write it (:meth:`~pblearn.session.IO.edit`). Persistence
is a single JSON document, not a set of API calls:

.. code-block:: text

   Question files (Markdown + front matter)
       |  parse_question()                     [question.py]
       v
   Library.questions / .modules / .concepts     [library.py]
       |  build_plan(lib, goals, mastered)
       v
   Plan (goals, edges, order, pools)            [graph.py]
       |  rendered by render_tree() / read by session.py
       v
   CLI command (plan / status / practice / ...) [cli.py, session.py]
       |  grade_*() for the student's answer      [grading.py]
       |  record() / save_plan() / etc.
       v
   Store.data  --save()-->  progress.json (atomic: write .tmp, os.replace)

``progress.json`` is the single point of truth for a data directory, holding
three things: the current ``goals``, the ``attempts`` history keyed by
question id, and the named ``plans`` plus which one is ``active``. Because
:meth:`Store.save() <pblearn.store.Store.save>` copies the current goals into
the active plan before writing, editing goals and saving a plan are the same
underlying write; there is no separate synchronization step to forget.

External integrations
----------------------

pblearn makes no network calls and has no accounts, servers or APIs, with
one narrow, deliberate exception: the GUI's "Help" rail button. Every
other integration is with the local machine only:

* **The filesystem**, for question modules, ``progress.json``, code answers
  under ``work/``, and handwritten submissions copied into ``submissions/``
  (see :doc:`quickstart` for the layout under ``$PBLEARN_HOME``).
* **A Python subprocess** (``python -I``), used to run a student's code
  answer with a timeout. This is process isolation for reliability, not a
  security sandbox (see Known limitations below).
* **A Java compiler and runtime** (``javac``/``java``), used the same
  way for a ``language: java`` question (see
  :doc:`questions/format`). Optional: not needed at all unless such a
  question is actually attempted, and a missing JDK is reported
  plainly rather than failing some other way.
* **The user's ``$EDITOR``**, invoked via :mod:`subprocess` when set, for
  editing code answers.
* **Environment variables** as the only configuration mechanism:
  ``PBLEARN_HOME``, ``PBLEARN_MODULE_PATH`` and ``EDITOR``.
* **The internet**, only for the GUI's "Help" rail button
  (:meth:`~pblearn.gui.bridge.Api.open_docs`): a real request against
  the publicly hosted docs URL, to confirm it's actually reachable,
  then ``webbrowser.open()`` (stdlib, no new dependency) to open it
  in the default browser -- or, if that request fails, a dialog
  saying internet access is needed, instead of a browser window
  popping up to its own generic connection error. No other part of
  pblearn ever does this, and this one call is never made except in
  direct response to that one click.

Development-only tooling sits outside the shipped package: `black` for
formatting and `Sphinx` for this documentation (``docs/conf.py``). Neither
is imported by ``pblearn`` itself or required to run it.

Testing expectations
----------------------

All tests live in one file, ``tests/test_pblearn.py``, using
:mod:`unittest` (no third-party test runner):

.. code-block:: console

   $ python3 -m unittest discover -s tests                        # all tests
   $ python3 -m unittest tests.test_pblearn.T.test_pool_selection  # one test

Conventions to follow when adding tests:

* Every test gets its own throwaway data directory. ``setUp`` creates a
  ``tempfile.TemporaryDirectory()`` and a fresh ``Store``/``Library`` on it;
  never point a test at the real ``~/.pblearn``.
* Console interaction is scripted with ``ScriptIO`` (a small ``IO``
  subclass in the test file) instead of touching a real terminal or editor:
  it replays a queue of answers and writes fixed "edited" file contents.
* CLI-level tests go through ``main([...], io)`` (via the ``_cli`` helper)
  and assert on the returned exit code and the captured output, rather than
  calling internal functions directly, whenever the behavior under test is
  something a user would see.
* Close every file you open in a test (use ``with open(...)``). Run
  ``python3 -m unittest discover -s tests`` with
  ``-W error::ResourceWarning`` before committing to catch any that leak.
* A stale ``Store`` object silently overwrites newer on-disk state when
  saved; if a test mixes direct ``Store`` calls with CLI calls (which open
  their own ``Store``), re-open a fresh ``Store`` before asserting on disk
  state.
* New question types, CLI subcommands or grading rules should add at least
  one test that exercises them end to end (through ``build_plan`` and/or
  ``main``), not just a unit test of the helper function.
* A handful of tests exercise ``language: java`` grading (and the
  bundled ``intro_java`` module) against a real JDK, rather than
  mocking ``javac``/``java`` -- same approach the existing OCR tests
  take with a real PaddleOCR install. Run
  ``javac -version``/``java -version`` first if those tests fail
  unexpectedly.
* Format before committing (``black -l 80 pblearn tests --check``), and
  rebuild the docs (``cd docs && make html``, which treats warnings as
  errors) whenever ``.rst`` files or docstrings referenced by ``api.rst``
  change.

.. _naming-conventions:

Naming conventions
---------------------

* **Question ids** are globally unique and, by convention, namespaced with
  a prefix based on the module's name and a dot: 
  ``py.loops``, ``trace.exam``. The prefix does not have to match the
  actual module name, though it can and often does.  This is
  a convention enforced only by the "duplicate id" check in
  :meth:`Library.add_module <pblearn.library.Library.add_module>`, not by
  the id format itself. See :ref:`namespacing-reasoning` for why ids are
  namespaced this way while concepts deliberately are not. Ids are
  case-sensitive: ``Library.questions`` (:class:`~pblearn.library.Library`)
  is a plain dict keyed by the id exactly as written, so ``py.loops`` and
  ``py.Loops`` are two distinct, non-colliding ids, not a duplicate.
* **Question filenames need not match the question's id.**
  :meth:`Library.add_module <pblearn.library.Library.add_module>` reads
  every ``*.md`` file under a module's ``questions/`` directory and takes
  the id from its front matter; it never compares that to the filename, so
  the file can be named anything. The bundled modules do this
  inconsistently on purpose, to make the point: ``trace_exam.md`` has
  ``id: trace.exam``, and ``functions.md`` has ``id: py.functions``.
  ``pblearn questions new``/``copy``/``move`` always name the file
  ``<id>.md`` regardless, purely as that tooling's own convention for
  keeping files recognizable at a glance, not because pblearn requires it.
  pblearn enforces no character restriction of its own on a filename
  either; whatever the filesystem accepts for a file ending in ``.md`` is
  fine.
* **Front matter keys** (the word before the ``:`` on a front matter line,
  e.g. ``teaches`` in ``teaches: loops``) may contain letters, digits,
  ``_``, ``.`` and ``-``, matched by ``_parse_front_matter``'s regex in
  :mod:`pblearn.question`. This covers every recognized key (see
  :doc:`questions/format`) as well as any question-specific custom key a
  module author adds, which ``Question.meta`` keeps around unused. Keys are
  case-sensitive and never normalized, so a front matter line starting
  ``ID:`` (rather than ``id:``) does not satisfy the required ``id``
  field; ``parse_question`` would reject the file with ``missing 'id'``.
* **Concepts** (``teaches``/``requires`` values) are lower-case, single
  words describing what is learned: ``loops``, ``output``, ``functions``.
  A pool requirement is written ``N of concept`` (for example
  ``2 of output``); see :ref:`pool-selection`.
* **Module names** (the ``name`` field in ``module.json``) match their
  directory name and use ``lower_snake_case``: ``intro_python``,
  ``trace_practice``. That case is only a convention; the name is read
  from ``module.json`` as-is and used as a case-sensitive dict key
  (``Library.modules``), so ``intro_python`` and ``Intro_Python`` would
  load as two unrelated modules, not the same one.
* **Python code** follows standard ``snake_case`` for functions, methods and
  variables, and ``CapWords`` for classes (``Question``, ``Library``,
  ``Plan``, ``Store``). A leading underscore marks a module-private helper
  not part of the public API (``_run``, ``_handwritten``, ``_progress_note``,
  ``_fmt``, ``_PLAN_NAME``). Module-level constants are
  ``UPPER_SNAKE_CASE`` (``TYPES``, ``PLAN_ACTIONS``, ``UNSAVED_MSG``,
  ``TIMEOUT``).
* **Tests** are methods named ``test_<behavior being checked>`` on the
  single ``T`` class in ``tests/test_pblearn.py``, described in a one-line
  docstring rather than a long method name.
* **Documentation pages** are one ``.rst`` file per topic, named with a
  single lower-case word or short phrase matching its section
  (``quickstart.rst``, ``practice.rst``, ``goals.rst``, ``plans.rst``), with
  related pages grouped into a subdirectory plus ``index.rst`` when a topic
  grows enough to need more than one page (``questions/``).

Known limitations
-----------------

* Code is not run in a real sandbox.
* OCR exists for ``code_handwritten`` questions specifically (code, via a
  handwritten photo); there is still no handwriting verification or OCR
  for diagrams, or anything beyond code.
* There is no support yet for paid or remotely fetched modules.
* Questions are not randomized.
* The GUI's own interface is thinner than the CLI's: no module/
  question CRUD and no instructor review — CLI only for now. See
  :doc:`gui` and :doc:`practice` for what it does cover (goal/plan
  management, including ``plan copy``, and the concept-tree Plan pane
  are both there now).
* Locked clones (:doc:`locked-clones`) deter casual tampering; they
  do not stop a technically capable student who rebuilds pblearn from
  its own public source. The certificate's signature is the one part
  of this that's genuinely unforgeable without a clone's own private
  key.
