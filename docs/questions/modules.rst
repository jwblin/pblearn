Writing question modules
========================

A module is a directory with a ``module.json`` file and a ``questions``
directory of Markdown files (subdirectories are allowed):

.. code-block:: text

   my_module/
       module.json
       questions/
           basics/
               first.md
           second.md

``module.json``:

.. code-block:: json

   {
     "name": "my_module",
     "version": "0.1",
     "license": "CC-BY-4.0",
     "description": "What this module covers."
   }

Only ``name`` is required. The license and description are shown by
``pblearn modules``, so modules distributed by others can state their own
terms.

.. _scaffolding-a-module:

Creating a module
---------------------

Rather than create this by hand, ``pblearn modules new NAME`` writes a
``module.json`` and a starter question for you:

.. code-block:: console

   $ python3 -m pblearn modules new my_module
   Created module 'my_module' in /home/me/.pblearn/modules/my_module
   Edit /home/me/.pblearn/modules/my_module/module.json,
   add question files under /home/me/.pblearn/modules/my_module/questions, then:
     pblearn modules  (auto-loaded from <home>/modules)

By default it creates the module under ``<data directory>/modules`` (see
below), so it is picked up automatically the next time you run pblearn;
no ``--modules`` flag needed. The sample question, ``questions/example.md``,
is a complete, valid question in the format described in :doc:`format`,
meant to be edited or copied rather than left as-is. Its filename doesn't
need to keep matching its id: see :ref:`naming-conventions` in
:doc:`../architecture`.

Options:

``--dir DIR``
   Create it in ``DIR`` instead of ``<data directory>/modules`` — the module
   itself still ends up at ``DIR/NAME``, so ``NAME`` is only ever typed once.
   Use this for a module you plan to keep outside your pblearn data
   directory (to version it separately, for example):

   .. code-block:: console

      $ python3 -m pblearn modules new my_module --dir /home/me/pblearn-content
      Created module 'my_module' in /home/me/pblearn-content/my_module
      Edit /home/me/pblearn-content/my_module/module.json,
      add question files under /home/me/pblearn-content/my_module/questions, then:
        pblearn --modules /home/me/pblearn-content modules

   ``--modules DIR`` (not ``DIR/NAME``) then loads it, since ``DIR`` is a
   directory *containing* module directories (see `Where modules are
   found`_ below) — and loads any other modules already sitting in ``DIR``
   too.

``--license LICENSE``
   Set ``module.json``'s ``license``. Defaults to ``unspecified``.

``--description TEXT``
   Set ``module.json``'s ``description``. Defaults to a generic one
   naming the module.

It refuses to overwrite an existing directory, and module names follow the
same rule as plan names: letters, digits, ``_``, ``.`` and ``-``.

.. _deleting-a-module:

Deleting a module
-------------------

``pblearn modules delete NAME`` permanently removes a module's directory,
question files and all:

.. code-block:: console

   $ python3 -m pblearn modules delete my_module
   error: this will permanently delete 1 question file(s) under
     /home/me/.pblearn/modules/my_module
   rerun with --force to confirm
   $ python3 -m pblearn modules delete my_module --force
   Deleted module 'my_module' (1 question file(s)) from
     /home/me/.pblearn/modules/my_module

It always reports what it is about to remove and refuses without
``--force``, since this deletes real files and cannot be undone. It finds
``NAME`` the same way pblearn loads it: wherever it is currently loaded
from, or, if it is not currently loaded (excluded by ``--only-modules``, for
example), the default location ``pblearn modules new`` would have used.
``--dir DIR`` looks for it at ``DIR/NAME`` instead — the same ``DIR`` you
would give ``modules new`` or ``--modules`` for that module, not the
module's own directory:

.. code-block:: console

   $ python3 -m pblearn modules delete my_module \
       --dir /home/me/pblearn-content --force
   Deleted module 'my_module' (1 question file(s)) from
     /home/me/pblearn-content/my_module

Deleting never touches a module bundled with pblearn itself, even with
``--force`` and even by pointing ``--dir`` at the bundled modules'
containing directory: that would damage the pblearn installation, not just
remove your own content.

Deleting a module never edits your goals, saved plans or progress, but
anything that names one of its questions, or the module itself, as a goal
stops working once it's gone: building that plan raises ``unknown question,
module or concept``. The same happens one step removed if some other,
still-loaded question requires a concept that only the deleted module
taught. Rather than find this out later, ``modules delete`` checks for both
and reports them, whether or not you pass ``--force``:

.. code-block:: console

   $ python3 -m pblearn modules delete demo_mod
   error: this will permanently delete 1 question file(s) under
     /home/me/.pblearn/modules/demo_mod
     current goals references demo_mod.example
     plan 'demo' references demo_mod.example
   rerun with --force to confirm

This is a warning, not a second confirmation step: ``--force`` still deletes
the module even when something depends on it, printing the same list
afterwards so it isn't lost. Fixing what it breaks (with ``goal remove``, or
``plan save NAME ... --force`` to redefine a saved plan) is left to you;
mastery already recorded for the deleted questions is not touched either,
and would apply again if a module providing the same question ids were
ever loaded back in (see :ref:`how mastery is saved <how-mastery-is-saved>`).

.. _module-search-paths:

Where modules are found
-----------------------

pblearn loads modules from these places, in order. A module whose name is
already loaded is skipped.

#. The modules bundled with pblearn (unless ``modules.include_bundled:
   false`` in :ref:`.pblearnrc <pblearnrc>`).
#. ``<data directory>/modules`` (``~/.pblearn/modules`` by default).
#. Each directory in ``$PBLEARN_MODULE_PATH`` (separated like ``$PATH``).
#. Each directory in ``modules.path`` in :ref:`.pblearnrc <pblearnrc>`.
#. Each ``--modules DIR`` option.

Each location may be a single module directory or a directory that contains
several module directories.

.. _pblearnrc:

.pblearnrc
----------

``.pblearnrc``, in the data directory (so ``~/.pblearn/.pblearnrc`` by
default), is a small settings file in the same style as Matplotlib's
``matplotlibrc``: one ``key: value`` per line, with ``#`` starting a
comment that runs to the end of the line (there is no quoting, so a value
cannot itself contain ``#``), and blank lines ignored. If a key is repeated,
the last one wins. It is entirely optional; nothing is read from it unless
the file exists.

``modules.path`` and ``modules.include_bundled`` can also be viewed and
changed from the GUI's Settings panel, which writes them back here for
you; see :doc:`../gui`.

.. code-block:: text

   # .pblearnrc -- pblearn settings

   modules.path: /home/me/pblearn-content, /opt/shared-pblearn-modules

   # consecutive correct attempts needed for mastery (built-in default: 2)
   mastery.default: 2
   # same, for a handwritten question specifically (built-in default: 1)
   mastery.handwritten: 1

   # consecutive incorrect attempts that flag struggling (built-in default: 3)
   struggle.threshold: 3
   # consecutive correct attempts needed to clear it (built-in default: 2)
   struggle.clear: 2

   # mastery threshold for every question, overriding even its own
   # mastery: key; unset by default
   mastery.override: 1
   # every pool-based prerequisite needs its full, established size
   # everywhere, not just enough to unlock (built-in default: false)
   pool.require_full: true

   # which interpreter/compiler grades a code question in this
   # language, and extra directories to search for its own
   # modules/classes; unset by default (see "Recognized settings" below)
   grading.python.interpreter: /usr/bin/python3
   grading.python.extra_path: /home/me/pblearn-helpers
   grading.java.interpreter: /usr/lib/jvm/openjdk-17

Recognized settings:

``modules.path``
   A comma-separated list of extra module search directories, exactly like
   ``$PBLEARN_MODULE_PATH`` or repeated ``--modules`` options, and combined
   with them; see `Where modules are found`_ above for the order they are
   searched in. Unlike the environment variable, which is meant to vary
   between shells or machines, this is a good place to point at a fixed set
   of local module directories you always want available, checked into a
   dotfile alongside the rest of your pblearn data.

``modules.include_bundled``
   A boolean (``true``/``false``, case-insensitive; built-in default:
   ``true``) controlling whether the modules bundled with pblearn
   itself are searched at all. ``<data directory>/modules`` is
   unaffected either way — it's something you already control
   directly, unlike the bundled ones.

``mastery.default``
   Overrides ``DEFAULT_MASTERY`` in :mod:`pblearn.question` (built-in
   default: ``2``), the number of consecutive correct attempts needed for
   mastery on a question that doesn't set its own ``mastery:`` front
   matter key.

``mastery.handwritten``
   The same, but for a ``handwritten`` question specifically; overrides
   ``HANDWRITTEN_MASTERY`` in :mod:`pblearn.question` (built-in default:
   ``1``). A ``code_handwritten`` question is unaffected by this
   setting — it's graded the same way a ``code`` question is, so it
   uses ``mastery.default`` instead.

``struggle.threshold``
   Overrides ``STRUGGLE_THRESHOLD`` in :mod:`pblearn.store` (built-in
   default: ``3``), the number of consecutive incorrect attempts that
   flags a question as struggling; see :ref:`struggling-questions`.

``struggle.clear``
   Overrides ``STRUGGLE_CLEAR`` in :mod:`pblearn.store` (built-in
   default: ``2``), the number of consecutive correct attempts needed to
   clear a struggling flag.

``mastery.override``
   Unset by default. If set, it is the mastery threshold used for
   *every* loaded question, unconditionally -- unlike
   ``mastery.default`` above, which only fills in for a question
   that doesn't set its own ``mastery:``, this overrides even one
   that does. It never changes a question file; only how many
   consecutive correct attempts this data directory needs to call
   any question mastered. Set it with ``pblearn mastery set N``,
   clear it with ``pblearn mastery clear``, or show the current value
   with bare ``pblearn mastery``; see :ref:`question-mastery`.

``pool.require_full``
   A boolean (built-in default: ``false``). When true, every
   concept-based prerequisite (an explicit ``N of concept``, or a
   bare ``requires: concept`` with more than one provider loaded)
   resolves to that concept's one established pool size everywhere
   it's required, overriding a question's own, possibly smaller or
   inconsistent ``requires:`` count. The established size is an
   explicit override for that concept if one is set (a ``pool set``
   goal, or an explicit pool goal), else every one of its loaded
   providers. It never changes a question file, only which
   prerequisites unlock a question and what counts as that concept
   being fully mastered. Set it with ``pblearn pool require-full``,
   and back to normal with ``pblearn pool allow-partial``; see
   :ref:`pool-selection`.

``grading.<language>.interpreter``
   Overrides which interpreter/compiler grades a ``code``/
   ``code_handwritten`` question in that language — an interpreter
   executable for Python, a JDK/JRE home directory (its own
   ``bin/java``/``bin/javac``) for Java. Unset by default; see
   :ref:`grading-toolchain` for the full precedence this fits into
   (packaged binary vs. running from source).

``grading.<language>.extra_path``
   A comma-separated list of extra directories to search for that
   language's own modules/classes while grading — pure ``.py``
   source, or ``.java``/``.class``/``.jar`` for Java — layered on top
   of whichever interpreter/compiler is actually used, regardless of
   which one that is. Unset by default (nothing extra searched); see
   :ref:`grading-toolchain`.

A malformed line (anything without a ``:``) is an error, reported the same
way any other pblearn error is, rather than silently ignored or a
traceback; the same is true of a non-integer value for one of the numeric
settings above, or a value other than ``true``/``false`` for
``modules.include_bundled`` or ``pool.require_full``. Settings pblearn
doesn't recognize are ignored, so the file can carry keys a future
version understands without breaking an older one.

.. _loading-only-certain-modules:

Loading only certain modules
-----------------------------

By default, every module found in every location above is loaded. To load
only specific ones, name them with ``--only-modules NAME`` (repeatable) or
the comma-separated ``$PBLEARN_ONLY_MODULES``:

.. code-block:: console

   $ python3 -m pblearn --only-modules intro_python modules
   intro_python 0.1  (19 questions, BSD-3-Clause)
       Introductory programming with Python.

This filters by name wherever a module is found, bundled modules included,
so it is also how you leave out a bundled module such as ``trace_practice``.
Naming a module that does not exist is an error. It does not add or narrow
which *questions* load within an included module; for that, edit the
module's question files (see :doc:`format`) or leave the whole module out.

.. _inspecting-modules:

Inspecting installed modules
----------------------------

``pblearn modules`` lists every module that was loaded, with its version,
number of questions, license and description:

.. code-block:: console

   $ python3 -m pblearn modules
   intro_python 0.1  (19 questions, BSD-3-Clause)
       Introductory programming with Python.
   trace_practice 0.1  (2 questions, BSD-3-Clause)
       Handwritten tracing exercises; depends on concepts from other modules.

``--paths``
   Also show the directory each module was loaded from. Since a module name
   that is already loaded is skipped, this tells you which copy is in use when
   the same module exists in more than one search location.

``--full``
   Show everything: the path, the concepts the module teaches, and the
   requirements its questions have that no question in the module satisfies,
   meaning what it relies on other modules for:

   .. code-block:: console

      $ python3 -m pblearn modules --full
      intro_python 0.1  (19 questions, BSD-3-Clause)
          Introductory programming with Python.
          path: /home/me/pblearn/pblearn/modules/intro_python
          teaches: conditionals, functions, input, loops, output, ...
          requires from other modules: -
      trace_practice 0.1  (2 questions, BSD-3-Clause)
          Handwritten tracing exercises; depends on concepts from other modules.
          path: /home/me/pblearn/pblearn/modules/trace_practice
          teaches: -
          requires from other modules: functions

   (``intro_python``'s ``teaches`` line is abbreviated above for space; it
   actually lists every concept across its many small exercises, in the
   order their questions were loaded.)

   A requirement that no loaded module provides at all is marked
   ``(unmet)``, which usually means a module is missing. Requirements between
   questions of the same module are not listed.

   If a concept is taught by questions in more than one module, ``--full``
   also lists it, right after the modules themselves:

   .. code-block:: console

      Concepts taught by more than one module:
          loops: intro_python, someone_elses_module

   A concept taught twice *within* one module (a pool; see
   :ref:`pool-selection`) is not flagged, since that's always intentional.
   Across modules it may be deliberate reuse, the same mechanism
   ``trace_practice`` uses to require ``intro_python``'s ``functions``, or it
   may be two independently written modules that happened to pick the same
   word for unrelated things; either way it's worth a glance before trusting
   the combination. See `Combining modules`_ below.

Combining modules
-----------------

Modules connect through *concepts*. Give a question ``teaches: loops`` and
any question in any module can say ``requires: loops``. Question ids must be
unique across everything loaded; prefixing ids with the module's subject
(``py.loops``, ``trace.exam``) avoids clashes.

Concepts, by contrast, are deliberately *not* namespaced: a single lower-case
word like ``loops`` is expected to mean the same thing everywhere, so an
unrelated module can build on one without any coordination between authors.
That's what makes combining modules possible with zero setup, but it cuts
both ways: before adding a module written by someone else, run ``pblearn
modules --full`` (with it included via ``--modules``) and check the
"Concepts taught by more than one module" list above. If a concept name
shows up there that you didn't expect, look at both modules' questions to
see whether the overlap is intentional before relying on it; pblearn has no
way to tell a deliberate shared concept from an accidental name collision on
its own.

Bundled modules
---------------

``intro_python``
   Introductory programming: output, variables, types, input, conditionals,
   loops and functions. Three questions teach ``output``, and ``variables``
   needs any two of them. Ten further freestanding questions
   (``py.print4``-``py.print8``, ``py.variables2``-``py.variables6``) each
   practice one more detail of ``print`` (quoting, blank lines, multiple
   arguments, ``end=``, ``\t``) or of variables (subtraction, swapping,
   string concatenation, incrementing, multiple assignment). Each teaches
   its own concept, distinct from ``output`` and from ``variables``, so
   they neither join the ``output`` pool nor change which question resolves
   ``py.types``'s and ``py.input``'s plain (non-pool) ``requires: variables``.

``trace_practice``
   Handwritten tracing exercises that require the concept ``functions`` from
   ``intro_python``. One is self-graded; the other waits for instructor
   review.
