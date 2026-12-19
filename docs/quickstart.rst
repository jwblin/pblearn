Quick start
===========

Run pblearn from the project directory with ``python3 -m pblearn``. For
a desktop window instead of the command line, run ``python3 -m pblearn
gui`` — see :doc:`gui` for its options; goals and plans are still set
up the CLI way described below first.

.. code-block:: console

   $ python3 -m pblearn modules
   $ python3 -m pblearn goal add trace.exam
   $ python3 -m pblearn plan
   $ python3 -m pblearn practice

Installation
------------

Information about installing packaged binaries and obtaining the
source code are in the ``README.md`` file at
https://github.com/jwblin/pblearn. For details on the installation
process and dependencies, see :doc:`installation`.

A first session
---------------

#. ``goal add`` chooses what you want to learn. A goal may be a question id,
   a concept, or a whole module name (for example ``intro_python``).
#. ``plan`` prints the prerequisite tree pblearn built for your goals,
   followed by a study order.
#. ``practice`` starts the next question whose prerequisites are all
   mastered. Code questions write a starter file into your data directory and
   open ``$EDITOR`` (if it is set); otherwise pblearn asks you to edit the
   file yourself and press Enter.
#. ``status`` shows the same tree with progress marks.

Commands
--------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Command
     - Description
   * - ``goal add NAME...``
     - Add goals (question ids, concepts or module names). See
       :doc:`goals`.
   * - ``goal clear``
     - Remove all goals.
   * - ``goal list``
     - Show the current goals.
   * - ``goal remove NAME...``
     - Remove the named goals.
   * - ``gui [--debug]``
     - Launch the desktop GUI (needs ``pywebview``). Same as running
       ``python3 -m pblearn.gui`` directly. See :doc:`gui`.
   * - ``modules [--paths] [--full]``
     - List the loaded question modules with question count and license. See
       :ref:`inspecting-modules`.
   * - ``modules delete NAME [--dir DIR] [--force]``
     - Permanently delete a module's directory; refuses without ``--force``.
       See :doc:`questions/modules`.
   * - ``modules new NAME [--dir DIR] [--license L] [--description D]``
     - Create a new module directory with a sample question. See
       :doc:`questions/modules`.
   * - ``next``
     - Show which question to work on next.
   * - ``plan [NAME...] [--concise] [--sum-by-concepts] [--sum-by-progress]
       [--sum-by-progress-graphics]``
     - Show the prerequisite tree and study order. Defaults to your goals.
       A NAME previews a saved plan, or else a goal, without switching or
       saving. ``--concise`` drops titles and pool notes, showing just
       each line's mark and id. ``--sum-by-concepts`` shows concepts and
       their dependencies instead of questions, with the plan's
       questions for each concept listed beneath it. ``--sum-by-progress``
       is like ``--sum-by-concepts``, but each concept shows
       ``[mastered/total]`` instead of a mark and question list.
       ``--sum-by-progress-graphics`` is the same, but with a
       fill-progression circle instead of ``[mastered/total]``. All
       three are mutually exclusive, and the two ``--sum-by-progress*``
       options are unaffected by ``--concise``. See :doc:`plans`.
   * - ``plan copy SRC DST``
     - Save DST as an independent copy of SRC's goals; attempt history is
       already shared, so mastery carries over. See :doc:`plans`.
   * - ``plan delete NAME``
     - Delete a saved plan.
   * - ``plan list``
     - List saved plans; ``*`` marks the active one.
   * - ``plan new NAME [GOAL...]``
     - Create a new plan with the given goals and switch to it. See
       :doc:`plans`.
   * - ``plan save NAME [GOAL...]``
     - Save your goals (or the given goals) as a named plan. See
       :doc:`plans`.
   * - ``plan use NAME``
     - Switch to a saved plan.
   * - ``pool set NAME N [--recursive]``
     - Override a pooled concept's size; with ``--recursive``, every
       pooled concept reachable from ``NAME``. See
       :ref:`resizing-a-pool`.
   * - ``pool list``
     - Show the pool overrides currently in effect.
   * - ``pool remove NAME...``
     - Drop specific overrides.
   * - ``pool clear``
     - Drop every override at once.
   * - ``practice [ID]``
     - Attempt a question. Defaults to the next available one.
   * - ``questions [--module M] [--type T] [--sort KEY] [--full]``
     - List every installed question with its front matter entries. See
       :ref:`inspecting-questions`.
   * - ``questions copy ID NEWID [--module M]``
     - Duplicate a question under a new id. See :doc:`questions/editing`.
   * - ``questions move ID --module M``
     - Relocate a question to another module, keeping its id. See
       :doc:`questions/editing`.
   * - ``questions new ID --module M [--type T] [--title T]``
     - Create a new question in an existing module. See
       :doc:`questions/editing`.
   * - ``questions remove ID [--force]``
     - Permanently delete a question; refuses without ``--force``. See
       :doc:`questions/editing`.
   * - ``reset ID``
     - Erase a question's attempt history, undoing its mastery.
   * - ``review``
     - List handwritten submissions awaiting instructor review.
   * - ``review --fail ID``
     - Mark a pending submission incorrect.
   * - ``review --pass ID``
     - Mark a pending submission correct.
   * - ``show ID``
     - Print a question without attempting it.
   * - ``status [--concise] [--sum-by-concepts] [--sum-by-progress]
       [--sum-by-progress-graphics]``
     - Show the tree with mastery marks and a progress count.
       ``--concise`` drops titles and pool notes, showing just each
       line's mark and id. The three ``--sum-by-*`` options show
       concepts instead of questions; see ``plan`` above.

This table covers the core workflow; home-wide settings commands
(``mastery``, ``pool``, ``code``, ``similarity``, ``mc``,
``type-mix``, ``learn-more``, ``practice-mode``) are documented in
their own sections of :doc:`practice` instead, each alongside the
``.pblearnrc`` setting and GUI control it corresponds to.

Global options go before the command:

``--home DIR``
   Data directory. Defaults to ``$PBLEARN_HOME`` or ``~/.pblearn``.

``--modules DIR``
   Load an extra module directory. May be repeated.

``--only-modules NAME``
   Load only these modules, wherever found (bundled modules included). May
   be repeated; also settable as the comma-separated
   ``$PBLEARN_ONLY_MODULES``. See :ref:`loading-only-certain-modules`.

``--version``
   Print the version and exit.

Pressing ``Ctrl+C`` or ``Ctrl+D`` at a prompt cancels cleanly (exit code 130).
Nothing is recorded for a cancelled attempt.

Where your data lives
---------------------

.. code-block:: text

   ~/.pblearn/
       progress.json     goals, saved plans and every attempt
       work/             your working files for code questions
       submissions/      copies of submitted handwritten work
       modules/          optional extra question modules
       .pblearnrc        optional settings file
       gui.log           GUI-only: stderr from the last launch

``.pblearnrc`` is a small, optional settings file; see :ref:`pblearnrc`.

Reading the plan
----------------

``plan`` and ``status`` can show the tree in five ways, chosen with the
options from the table above. See :doc:`plans`, "Reading the plan" for
what each part of the output means and why.

Default: one line per question, prerequisites indented beneath it.

.. code-block:: text

   [ ] Handwritten function trace (instructor graded)  (trace.exam)
    └─ [ ] Trace a loop by hand  (trace.loop)
        └─ ...
            └─ [ ] Variables and arithmetic  (py.variables)
                ├─ [ ] Printing output  (py.print)  ← pool: 2 of 3 in 'output'
                └─ [ ] Printing two lines  (py.print2)  ← pool: 2 of 3 in 'output'

``--concise`` drops each question's title and pool note, leaving just
the mark and id:

.. code-block:: text

   [ ] trace.exam
    └─ [ ] trace.loop
        └─ ...
            └─ [ ] py.variables
                ├─ [ ] py.print
                └─ [ ] py.print2

``--sum-by-concepts`` shows concepts instead of questions, each
followed by the plan questions that teach it:

.. code-block:: text

   [ ] functions
    │  Questions:
    │     [ ] Functions  (py.functions)
    └─ [ ] loops
        │  Questions:
        │     [ ] Loops  (py.loops)
        └─ [ ] conditionals
            │  Questions:
            │     [ ] Conditionals  (py.conditionals)
            └─ [ ] types
                │  Questions:
                │     [ ] Data types  (py.types)
                └─ [ ] variables
                    │  Questions:
                    │     [ ] Variables and arithmetic  (py.variables)
                    └─ [ ] output
                           Questions:
                              [ ] Printing output  (py.print)
                              [ ] Printing two lines  (py.print2)

``--sum-by-progress`` is the same concept tree, but each concept shows
``[mastered/total]`` instead of a mark and question list:

.. code-block:: text

   [0/1] types
      └─ [0/1] variables
            └─ [0/2] output

``--sum-by-progress-graphics`` is the same again, with a
fill-progression circle (``○ ◔ ◑ ◕ ●``, empty to full) instead of
``[mastered/total]``:

.. code-block:: text

   ○ types
   └─ ○ variables
      └─ ○ output
