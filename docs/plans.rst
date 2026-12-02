Plans
=====

A **plan** is the tree of questions pblearn builds for your goals: the goals
themselves plus every prerequisite they need, in a study order. You can save
plans under names and switch between them. This page explains how plans are
created, stored, changed and switched. A plan is always built from each
loaded question's own ``teaches:``/``requires:`` front matter, never from
a module's planning notes (e.g. a content module's own ``CONCEPT_TREE.md``,
if it has one) -- those are authoring documentation, not something pblearn
reads.

The pblearn :doc:`GUI <gui>` interface has fewer options than the CLI's
plan-related commands.  For instance, the CLI has commands that enable you
to display the plan tree in different forms.  However, the GUI enables the
user to interact with the plan and the questions that are part of the plan
in a natural way that better supports the proficiency-based learning process.
Still, the GUI has its own equivalents of
``new``/``save``/``use``/``delete``/``copy`` in its "Change plan…"
dialog, with similar guards as described below for the pblearn CLI's
commands, so plan management is reasonably well-supported in the GUI.

.. code-block:: console

   $ python3 -m pblearn plan new fall-course intro_python
   $ python3 -m pblearn plan new exam-prep trace.exam
   $ python3 -m pblearn plan list
     fall-course: intro_python
   * exam-prep: trace.exam
   $ python3 -m pblearn plan use fall-course

Reading the plan
----------------

.. code-block:: text

   [ ] Handwritten function trace (instructor graded)  (trace.exam)
    └─ [ ] Trace a loop by hand  (trace.loop)
        └─ ...
            └─ [ ] Variables and arithmetic  (py.variables)
                ├─ [ ] Printing output  (py.print)  ← pool: 2 of 3 in 'output'
                └─ [ ] Printing two lines  (py.print2)  ← pool: 2 of 3 in 'output'

Each line is one question. Its children are the direct prerequisites that
must be mastered first. The mark in the brackets is ``✓`` for mastered,
``?`` for a handwritten submission awaiting review, and blank otherwise. A
``← pool`` note means the question was chosen from a pool (see
:ref:`pool-selection`). ``↑ shown above`` marks a question that has already
appeared elsewhere in the tree. A child's own corner lands under its
parent's mark -- the middle of its ``[X]`` -- not under the bracket's
first character.

``--concise``, on either ``plan`` or ``status``, drops each question's
title and ``← pool`` note, leaving just the mark and id:

.. code-block:: text

   [ ] trace.exam
    └─ [ ] trace.loop
        └─ ...
            └─ [ ] py.variables
                ├─ [ ] py.print
                └─ [ ] py.print2

A concept goal's own line is unaffected either way, since it never had a
title or its own pool note to begin with; see :ref:`pooling-a-concept-goal`.

``--sum-by-concepts`` replaces the question tree above with a *concept*
tree: each line is a concept, not a question, and its children are the
other concepts its questions depend on. Underneath each concept, every
question in the plan that teaches it is listed, with its own mark. An
untaught question (no ``teaches:`` at all, such as a handwritten
assessment like ``trace.exam``) is skipped transparently rather than
shown as an empty node -- this is the one view where such questions
don't appear. "Questions:" and a child concept's own bracket both line
up under this concept's name, and a ``│`` continues down through the
"Questions:" block to complete the connector into the child's own
``└─``/``├─`` corner:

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

``py.print`` and ``py.print2`` both teach ``output``, so they're merged
into that one concept node rather than shown twice; ``output`` has no
concept children of its own, so no ``│`` continues past its
"Questions:" block. A concept's own mark is ``✓`` only once every
question listed under it is mastered -- a stricter, different thing
than a question of that concept merely *unlocking*; see
:ref:`concept-mastery-vs-unlocking`. ``--concise`` combines with
``--sum-by-concepts`` the normal way, dropping each listed question's
title.

A concept reached more than once -- whether as a shared dependency of
two different branches, or because it's *also* one of your goals in
its own right -- is rendered in full the first time and marked
``↑ shown above`` every time after, same as a repeated question in the
plain tree. Adding both ``types`` and ``variables`` as goals shows this:
``variables`` is a prerequisite of ``types``, so it's listed there in
full; as a separate top-level goal it would otherwise repeat its whole
"Questions:" block, so it's deduped instead:

.. code-block:: text

   [ ] types
    │  Questions:
    │     [ ] py.types
    └─ [ ] variables
        │  Questions:
        │     [ ] py.variables
        └─ [ ] output
               Questions:
                  [ ] py.print
                  [ ] py.print2
   [ ] variables  ↑ shown above

``--sum-by-progress`` is the same concept tree as ``--sum-by-concepts``,
but each concept shows ``[mastered/total]`` in place of a mark, with no
"Questions:" list underneath -- the count already says how much of it
is done. Since ``--concise`` has nothing left to drop here, it has no
effect, and the ``--sum-by`` options can't be combined with each other.
The same ``types``/``variables`` goals as above:

.. code-block:: text

   [0/1] types
      └─ [0/1] variables
            └─ [0/2] output
   [0/1] variables  ↑ shown above

A child's own bracket lines up under its parent's *name*, same as
``--sum-by-concepts``' "Questions:" label -- it can't line up under
the mark itself, since ``[mastered/total]`` is a different width on
every line. A repeated concept is deduped the same way
``--sum-by-concepts`` dedupes a repeated "Questions:" block: since
``[mastered/total]`` only ever depends on which concept it is, not on
where it's reached from, showing it again would be identical every
time -- and, worse than merely redundant, could make the remaining
total look bigger than it really is.

``--sum-by-progress-graphics`` is the same view again, but each
concept shows a fill-progression circle instead of
``[mastered/total]``: ``○`` for 0% mastered, increasingly filled
through the thirds, and solid only at 100%:

.. list-table::
   :header-rows: 1
   :widths: 15 85

   * - Mark
     - Meaning
   * - ``○``
     - 0% mastered
   * - ``◔``
     - more than 0%, up to and including 1/3
   * - ``◑``
     - more than 1/3, up to and including 2/3
   * - ``◕``
     - more than 2/3, less than 100%
   * - ``●``
     - 100% mastered

The same ``types``/``variables`` goals once more:

.. code-block:: text

   ○ types
   └─ ○ variables
      └─ ○ output
   ○ variables  ↑ shown above

Same always-dedup rule as ``--sum-by-progress``, but a different
alignment rule: a bare circle has no brackets around it, so there's
no "name" for a child to line up under the way ``[mastered/total]``
does. Instead, a child's own corner lines up directly under the
*circle itself* -- the same thing ``render_tree`` does for its
``[X]`` mark, simplified, since there's no bracket here to offset
from. ``variables``' corner sits right under ``types``'s circle, and
``output``'s sits right under ``variables``'s.

Creating a plan
---------------

You never write a plan by hand. You choose *goals*, and pblearn derives the
plan from them:

.. code-block:: console

   $ python3 -m pblearn goal add trace.exam
   Goals: trace.exam
   $ python3 -m pblearn plan

A goal may be a question id, a concept, or a module name. Naming a concept or
module adds every question that belongs to it. ``goal add`` checks each name
first; if any name is unknown it prints an error and changes nothing.

Until you save it, this set of goals is **unsaved**: it is your working goals
and has no name. To start a named plan from scratch, use ``plan new`` (see
below).

Previewing without saving
-------------------------

``plan`` accepts names of its own, which are shown without being saved or
switched to. Each name is looked up as a **saved plan first**; if it isn't
one, it is treated as a goal (a question id, concept, or module name)
instead, same as adding it with ``goal add`` would. Either way, pblearn
prints the same prerequisite tree, mastery count and study order that
``pblearn plan`` shows for your current goals (see `Reading the plan`_
above) — just built from the named plan or goal instead, and without
changing anything:

.. code-block:: console

   $ python3 -m pblearn plan loops-review
   Plan: loops-review (preview)
   [ ] Loops  (py.loops)
    └─ [ ] Conditionals  (py.conditionals)
        └─ [ ] Data types  (py.types)
            └─ [ ] Variables and arithmetic  (py.variables)
                ├─ [ ] Printing output  (py.print)  ← pool: 2 of 3 in 'output'
                └─ [ ] Printing two lines  (py.print2)  ← pool: 2 of 3 in 'output'

   0 of 6 questions mastered.  ([✓] mastered, [?] awaiting review)
   Order: py.print → py.print2 → py.variables → py.types → py.conditionals → py.loops

Here ``loops-review`` is a saved plan (not the active one); its tree is
shown exactly as if you had switched to it, but ``fall-course`` is still
active underneath, untouched. Other names work the same way, and produce
the same kind of output — a bare goal just skips the ``Plan: ... (preview)``
header, since it is not a saved plan:

.. code-block:: console

   $ python3 -m pblearn plan py.loops
   $ python3 -m pblearn plan intro_python trace_practice
   $ python3 -m pblearn plan loops-review py.print3

The last example combines a saved plan with an extra goal in one preview,
merging their trees the same way multiple goals are merged (see
`Creating a named plan`_ above). Previewing a saved plan with no goals says
so rather than showing an empty tree. Your current goals, and every saved
plan, are left exactly as they were.

Creating a named plan
---------------------

``plan new NAME [GOAL...]``
   Create a plan called ``NAME`` with the given goals (or none) and switch to
   it. Your previous goals are not carried over.

.. code-block:: console

   $ python3 -m pblearn plan new loops py.loops
   Created plan 'loops': py.loops (now active)
   $ python3 -m pblearn plan new blank
   Created plan 'blank': (no goals) (now active)
   $ python3 -m pblearn goal add py.types

A plan can have any number of goals. List them all after the name, or add
them one at a time while the plan is active:

.. code-block:: console

   $ python3 -m pblearn plan new both trace.exam py.loops
   Created plan 'both': trace.exam, py.loops (now active)
   $ python3 -m pblearn goal add py.types

The tree for a multi-goal plan shows each goal as a root, with shared
prerequisites listed once in full and marked ``↑ shown above`` where they
repeat.

This is the safest way to start a plan, because it never inherits goals from
whatever you were doing before. ``plan new`` refuses if ``NAME`` already exists
(add ``--force`` to replace it) or if your current goals are unsaved (save them
first with ``plan save NAME``, or add ``--force`` to discard them).

Saving plans
------------

``plan save NAME``
   Save your current goals under ``NAME`` and make it the **active** plan.
   Note that this saves *all* of your current goals, including any left over
   from before; use ``plan new`` to start clean.

``plan save NAME GOAL...``
   Save a plan made of the given goals without switching to it. Your current
   goals stay as they are (unless ``NAME`` is already the active plan, in
   which case its goals change).

Plan names may contain letters, digits, ``_``, ``.`` and ``-`` and must start
with a letter or digit. Saving over an existing plan needs ``--force``, unless
it is the active plan.

.. code-block:: console

   $ python3 -m pblearn plan save fall-course
   Saved plan 'fall-course': intro_python (now active)
   $ python3 -m pblearn plan save fall-course py.loops --force

The ``save``, ``new``, ``use``, ``list`` and ``delete`` words are actions, so
``pblearn plan save`` always means the action, not a preview of a goal named
``save``.

Listing plans
-------------

``plan list`` shows every saved plan with its goals. The active plan is marked
with ``*``. If your current goals are not saved, they are listed underneath.

.. code-block:: console

   $ python3 -m pblearn plan list
   * fall-course: intro_python
     exam-prep: trace.exam

While a plan is active, ``plan`` and ``status`` print ``Plan: NAME`` above the
tree.

Switching plans
---------------

``plan use NAME``
   Make ``NAME`` the active plan. Its goals replace your current goals.

Switching keeps all your progress. Attempts are recorded per question, not per
plan, so mastery you earned under one plan counts in every plan that includes
the same questions.

Switching plans never changes your settings, either -- and just as
importantly, a setting you turned on *stays* on and keeps applying once you
switch, rather than resetting or staying behind with the plan you left.
``mastery.override``, ``pool.require_full`` and every other
``.pblearnrc``/Settings-panel value (see :ref:`question-mastery`) are
home-wide: they apply to every question in whichever plan is currently
active, not just the plan that was active when you set them. For example,
if you turn on ``pool.require_full`` while working through ``fall-course``,
then switch to ``exam-prep``, ``exam-prep``'s own pools are *also* held to
their full established size -- the setting followed you to the new plan,
it did not stay behind with the old one. A plan is just a different goal
list for the same settings to apply to, not a separate configuration of
its own.

If your current goals are **unsaved**, ``plan use`` refuses, so you do not lose
them by accident:

.. code-block:: console

   $ python3 -m pblearn plan use exam-prep
   error: current goals are not saved; run 'pblearn plan save NAME' first, or
   use --force to discard

Save them first with ``plan save NAME``, or add ``--force`` to discard them.

Changing a plan
---------------

Change a plan by changing its goals:

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Command
     - Effect
   * - ``goal add NAME...``
     - Add goals. Their prerequisites join the plan.
   * - ``goal remove NAME...``
     - Remove goals. Names must match what you added, exactly.
   * - ``goal clear``
     - Remove all goals.
   * - ``goal list``
     - Show the current goals.

**When a plan is active, these changes are saved into it automatically.**
There is no separate "update" step: the active plan is your current goals.
Whenever a ``goal`` command actually changes the goals of a saved plan,
pblearn says so:

.. code-block:: console

   $ python3 -m pblearn goal add py.types
   Goals: py.loops, py.types
   Note: plan 'loops' is active, so this change was saved into it. To work on
   a different plan, use 'pblearn plan new NAME'.

The note is not shown when nothing changed, when you only list goals, or when
your goals are unsaved. If you would rather keep a saved plan as it is, start
a separate one with ``plan new NAME`` before adding goals.

Things to know:

* **Progress is never lost.** Adding or removing goals does not touch your
  attempts.
* **Removing a goal removes only that goal.** Prerequisites that were pulled
  in solely for it drop out of the plan, but any that another goal still
  needs stay.
* ``goal remove`` matches the names you added. If you added the module name
  ``intro_python``, remove it with ``intro_python``, not with the ids of its
  individual questions.

To change the *shape* of a plan (which prerequisites a question has) rather
than its goals, edit the ``requires`` lines of the question files. See
:doc:`questions/format` and :doc:`questions/modules`.

Deleting a plan
---------------

``plan delete NAME`` removes a saved plan. If it was the active plan, your
current goals stay as they were but become unsaved. Deleting a plan never
deletes progress.

Copying a plan
--------------

``plan copy SRC DST``
   Save ``DST`` as a copy of ``SRC``'s current goals.

.. code-block:: console

   $ python3 -m pblearn plan copy fall-course fall-course-remedial
   Copied plan 'fall-course' to 'fall-course-remedial': intro_python

The two plans are independent from that point on: editing one's goals (by
switching to it and running ``goal add``/``goal remove``, or with
``plan save DST GOAL...``) does not change the other. The same name rules
and overwrite guard as ``plan save`` apply to ``DST``; add ``--force`` to
replace an existing plan (this is never needed for the currently active
plan, which is always allowed to receive a copy). ``SRC`` must already be a
saved plan, and ``SRC`` and ``DST`` must be different names.

**The copy already has every attempt recorded toward its questions**, with
nothing extra to carry over. This falls out of how progress is stored (see
:ref:`how mastery is saved <how-mastery-is-saved>` and `How plans are
stored`_ below): attempts belong to a question id, not to a plan, so any
plan whose goals include a question you have already worked on sees that
history, whether the plan existed at the time or was copied in afterwards.
Copying a plan is really just duplicating which questions it points at; the
mastery those questions carry follows automatically.

If ``DST`` happens to be the active plan, copying onto it also replaces your
current goals with the copied ones, the same way ``plan use`` would.

Resetting a question affects every plan that uses it
------------------------------------------------------

``pblearn reset ID`` (see :ref:`undoing mastery <undoing-mastery>` in
:doc:`practice`) erases a question's attempt history. It takes only a
question id, not a plan name, and it is not scoped to the active plan: it
changes that question's mastery everywhere, in every saved plan whose goals
include it, plus your current unsaved goals if they include it too.

.. code-block:: console

   $ python3 -m pblearn plan list
   * fall-course: intro_python
     fall-course-remedial: intro_python
   $ python3 -m pblearn reset py.print
   Cleared 2 attempt(s) for 'py.print'; it is no longer mastered.

Here, resetting ``py.print`` un-masters it in both ``fall-course`` and
``fall-course-remedial`` at once, even though only ``fall-course`` is active,
because the two plans share that question rather than each keeping a
separate copy of its history. This is the same sharing that lets
:ref:`pool selection <pool-selection>` and `Copying a plan`_ work the way
they do; there is nothing plan-specific about a reset to undo it with.

There is no way to un-master a question in just one plan and leave it
mastered in the others: both ways of undoing mastery act on the question
itself, not on a plan. The only difference between them is whether the
earlier attempts survive: ``pblearn practice ID``, answered incorrectly,
adds an ``incorrect`` attempt on top of the history; ``reset`` erases the
history instead (see :ref:`undoing mastery <undoing-mastery>`).

.. _how-plans-are-stored:

How plans are stored
--------------------

Three things are stored in ``progress.json`` in the data directory
(``~/.pblearn`` by default):

``goals``
   Your current goals.

``plans``
   Each saved plan's name and its list of goals.

``active``
   The name of the active plan, or nothing if your goals are unsaved.

The plan **tree** itself is never stored. It is rebuilt from the goals, the
loaded modules and your progress every time you run ``plan``, ``status``,
``next`` or ``practice``. Two consequences follow:

* A saved plan always reflects the modules currently loaded. If you add a
  module that offers a new prerequisite, or edit a question's ``requires``,
  the plan changes the next time you look at it.
* Pool choices update with your progress. For a requirement such as
  ``2 of output`` -- or a goal written the same way, see
  :ref:`pooling-a-concept-goal` -- questions you have already mastered are
  preferred, and a question you are struggling with (repeated wrong
  answers) is passed over for a fresh one where possible, so the questions
  shown may change as you work (see :ref:`pool-selection` and
  :ref:`struggling-questions`).

Because a plan is only a list of goal names, it is easy to copy or share:
duplicate one locally with ``plan copy SRC DST`` (see above), or send someone
the goal names so they can run ``plan save NAME GOAL...`` themselves.

Separate data directories
-------------------------

For fully separate students or courses, with their own progress, use
different data directories with ``--home`` or the ``PBLEARN_HOME``
environment variable:

.. code-block:: console

   $ python3 -m pblearn --home ~/pblearn-course-a goal add intro_python
   $ export PBLEARN_HOME=~/pblearn-course-b

Each directory has its own goals, plans, progress, submissions and working
files, so nothing is shared between them.

Not yet supported
-----------------

* Exporting a plan to a file, or importing one.
* Renaming a plan.
* Pinning which pool questions a plan uses.
