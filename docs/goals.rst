Goals
=====

A **goal** is something you want to learn or be assessed on. You choose goals
with the ``goal`` command, and pblearn builds your :doc:`plan <plans>` from
them: the goals plus every prerequisite they need. This page explains what
a goal can be and how to add, remove, list and clear them.

The :doc:`GUI <gui>` has its own equivalent of ``goal add``/``remove``
in its "Change plan…" dialog, validated the same way described below.

.. code-block:: console

   $ python3 -m pblearn goal add intro_python
   Goals: intro_python
   $ python3 -m pblearn goal add trace.exam
   Goals: intro_python, trace.exam
   $ python3 -m pblearn goal remove intro_python
   Goals: trace.exam
   $ python3 -m pblearn goal list
   Goals: trace.exam

Every ``goal`` command finishes by printing your current goals.

Goals and saved plans
----------------------

Your goals are what a saved plan is made of, so the ``goal`` commands interact
with :doc:`plans`:

* **No plan is active:** your goals are simply unsaved working goals. Use
  ``plan save NAME`` when you want to keep them.
* **A plan is active:** every change to the goals is saved into that plan
  automatically, and pblearn tells you:

  .. code-block:: console

     $ python3 -m pblearn goal add py.types
     Goals: py.loops, py.types
     Note: plan 'loops' is active, so this change was saved into it. To work on
     a different plan, use 'pblearn plan new NAME'.

  The note appears only when the goals actually changed. To start a different
  plan without inheriting the current goals, use ``plan new NAME``.

What a goal can be
------------------

A goal name can be any of three things:

question id
   A single question, such as ``py.loops``. The plan contains that question
   and its prerequisites.

concept
   A concept that questions teach, such as ``loops``. The concept becomes a
   node in the tree, with every loaded question that teaches it as a child.
   Written as ``N of name`` instead (for example ``2 of output``), only N
   of them are children, the same way a ``requires:`` pool works; see
   `Pooling a concept goal`_ below.

module name
   A whole module, such as ``intro_python``. The plan contains every question
   in the module.

Unlike a concept goal, a module goal does not get a shared node per
concept -- every question in the module becomes its own separate entry
in the plan, since a module goal still expands through
:meth:`Library.expand <pblearn.library.Library.expand>` the same way a
question id does. For a module where each concept has only a handful
of questions this stays readable, but for a module with many questions
per concept, the default tree can show a very large number of
same-looking entries. Pair the goal with ``--sum-by-concepts`` (see
:doc:`plans`, "Reading the plan") to see one node per *concept*
instead, with that concept's own questions listed beneath it:

.. code-block:: console

   $ python3 -m pblearn goal add intro_pfs_practice
   $ python3 -m pblearn plan --sum-by-concepts

The GUI's Plan pane always shows this concept-level view, with no
equivalent flag needed; see :doc:`gui`.

Names are checked when you add them. An unknown name is an error (exit code 1)
and **nothing is changed**, even if other names in the same command were
valid:

.. code-block:: console

   $ python3 -m pblearn goal add py.types nope
   error: unknown question, module or concept: 'nope'
   $ python3 -m pblearn goal list
   Goals: (none)

Use ``pblearn modules`` to see the loaded modules, and ``pblearn plan NAME``
to preview what a name would expand to (see :doc:`plans`).

.. _pooling-a-concept-goal:

Pooling a concept goal
----------------------

A concept goal always becomes its own node in the tree, with its
providers as children, rather than each provider becoming a separate
top-level goal -- even a plain one with just a single provider:

.. code-block:: console

   $ python3 -m pblearn goal add quoting
   Goals: quoting
   $ python3 -m pblearn plan
   [ ] quoting
    └─ [ ] Printing with quotes  (py.print4)  ← pool: 1 of 1 in 'quoting'

   0 of 1 questions mastered.  ([✓] mastered, [?] awaiting review)

The concept line has no id, since the concept is not itself a question,
but it does have a mark: ``✓`` once every one of its children in the plan
is mastered, blank otherwise (it has no ``?`` pending state of its own).
Mastering ``py.print4`` flips it:

.. code-block:: console

   $ python3 -m pblearn plan
   [✓] quoting
    └─ [✓] Printing with quotes  (py.print4)  ← pool: 1 of 1 in 'quoting'

   1 of 1 questions mastered.  ([✓] mastered, [?] awaiting review)

The "questions mastered" count only ever counts real questions, never the
concept line itself, even though the concept line now has a mark of its
own. A plain goal like this includes *every* provider (labeled ``M of
M``), which can be a lot if many questions happen to teach the same
concept. Writing the goal as ``N of name`` instead, the same syntax a
``requires:`` pool uses (see :ref:`pool-selection`), makes only N of them
children. Two concept goals, however they are each written, always render
as separate, sibling nodes like this -- never merged together or
flattened into their providers:

.. code-block:: console

   $ python3 -m pblearn goal add "2 of output"
   Goals: quoting, 2 of output
   $ python3 -m pblearn plan
   [✓] quoting
    └─ [✓] Printing with quotes  (py.print4)  ← pool: 1 of 1 in 'quoting'
   [ ] output
    ├─ [ ] Printing output  (py.print)  ← pool: 2 of 3 in 'output'
    └─ [ ] Printing two lines  (py.print2)  ← pool: 2 of 3 in 'output'

   1 of 3 questions mastered.  ([✓] mastered, [?] awaiting review)

Asking an ``N of`` goal for more providers than exist is an error, caught
immediately by ``goal add``:

.. code-block:: console

   $ python3 -m pblearn goal add "5 of output"
   error: goal '5 of output' requires 5 of 'output' but only 3 available

Which providers are chosen follows the same rules as any other pool, and
can change between runs as you master things or struggle with one; see
:ref:`pool-selection` and :ref:`struggling-questions`. A question id or
module name goal is unaffected by any of this: it still expands to the
question (and its prerequisites) or to every question in the module,
exactly as before.

.. _resizing-a-pool:

Resizing a pool elsewhere in the plan
--------------------------------------

An explicit pool goal does more than add its own node to the tree: if
the same concept is *also* needed as a pool somewhere deeper in your
plan -- in a prerequisite's own ``requires:``, not something you
typed -- the goal's own N overrides the count used there too. A plain
``requires: 2 of output`` written into a question's own content stays
2 for every student by default; adding ``2 of output`` (or any other
N) as one of *your* goals changes how many you personally need,
without touching that file.

.. code-block:: console

   $ python3 -m pblearn goal add trace.exam
   $ python3 -m pblearn plan
   [ ] Handwritten function trace (instructor graded)  (trace.exam)
    └─ [ ] Trace a loop by hand  (trace.loop)
        └─ [ ] Functions  (py.functions)
            └─ [ ] Loops  (py.loops)
                └─ [ ] Conditionals  (py.conditionals)
                    └─ [ ] Data types  (py.types)
                        └─ [ ] Variables and arithmetic  (py.variables)
                            ├─ [ ] Printing output  (py.print)  ← pool: 2 of 3 in 'output'
                            └─ [ ] Printing two lines  (py.print2)  ← pool: 2 of 3 in 'output'

   0 of 9 questions mastered.  ([✓] mastered, [?] awaiting review)
   $ python3 -m pblearn goal add "3 of output"
   Goals: trace.exam, 3 of output
   $ python3 -m pblearn plan
   [ ] Handwritten function trace (instructor graded)  (trace.exam)
    └─ [ ] Trace a loop by hand  (trace.loop)
        └─ [ ] Functions  (py.functions)
            └─ [ ] Loops  (py.loops)
                └─ [ ] Conditionals  (py.conditionals)
                    └─ [ ] Data types  (py.types)
                        └─ [ ] Variables and arithmetic  (py.variables)
                            ├─ [ ] Printing output  (py.print)  ← pool: 3 of 3 in 'output'
                            ├─ [ ] Printing two lines  (py.print2)  ← pool: 3 of 3 in 'output'
                            └─ [ ] Printing a number  (py.print3)  ← pool: 3 of 3 in 'output'
   [ ] output
    ├─ [ ] Printing output  (py.print)  ← pool: 3 of 3 in 'output'
    ├─ [ ] Printing two lines  (py.print2)  ← pool: 3 of 3 in 'output'
    └─ [ ] Printing a number  (py.print3)  ← pool: 3 of 3 in 'output'

   0 of 10 questions mastered.  ([✓] mastered, [?] awaiting review)

``py.variables`` itself still just says ``requires: 2 of output`` --
nothing about its content changed. This works the same way even if
the prerequisite was written as a plain, non-pooled
``requires: concept`` (no ``N of`` at all): adding a goal like
``"2 of concept"`` turns it into a pool too, not just resizes one
that already exists.

Notice the extra ``[ ] output`` root at the bottom: adding ``"3 of
output"`` is still, first and foremost, an ordinary explicit pool
goal (:ref:`pooling-a-concept-goal`), so it gets its own top-level
node in the tree too, alongside doing the resizing above. That node
is otherwise harmless to ignore -- the ``pool`` command below exists
so you rarely need to type a goal like this by hand in the first
place.

``pool`` is a convenience command for managing goals written this
way, so you do not have to hand-craft ``"N of concept"`` strings or
hunt down every concept a goal's prerequisites use:

``pool set NAME N``
   Override one concept's pool size to ``N``.

``pool set GOAL N --recursive``
   Find every concept anywhere in ``GOAL``'s prerequisites (``GOAL``
   can be a question id, module, or concept, same as any other goal)
   and turn each one into a pool of ``N`` -- whether or not it was
   already a pool. If ``GOAL`` is itself a concept, it's set too, not
   only what's beneath it. A concept with only one provider is
   skipped (there's nothing to pool among one option), and one with
   *fewer* than ``N`` providers -- ``GOAL`` itself included -- is
   capped at however many it actually has rather than erroring,
   since a single ``N`` rarely fits every concept in a tree of
   different sizes.

``pool list``
   Show the overrides currently in effect.

``pool remove NAME...``
   Drop specific overrides, reverting those concepts to whatever
   count their own content specifies.

``pool clear``
   Drop every override at once.

.. code-block:: console

   $ python3 -m pblearn goal add trace.exam
   Goals: trace.exam
   $ python3 -m pblearn pool set trace.exam 1 --recursive
   Set pool override: output=1
   $ python3 -m pblearn pool list
   output: 1
   $ python3 -m pblearn pool set output 2
   Set pool override: output=2

Running ``pool set`` again for a concept you already overrode
replaces the old value -- this is how you dial one concept back to a
different number after a recursive sweep, without having to redo the
sweep or touch anything else it set.

The recursive sweep's "turns a plain prerequisite into a pool too"
behavior is easiest to see with a prerequisite that isn't already a
pool. Here, ``demo.exam`` plainly ``requires: arith``, and ``arith``
has two providers:

.. code-block:: console

   $ python3 -m pblearn goal add demo.exam
   Goals: demo.exam
   $ python3 -m pblearn plan
   [ ] demo.exam  (demo.exam)
    └─ [ ] demo.a1  (demo.a1)

   0 of 2 questions mastered.  ([✓] mastered, [?] awaiting review)
   $ python3 -m pblearn pool set demo.exam 5 --recursive
   Set pool override: arith=2
   $ python3 -m pblearn plan
   [ ] demo.exam  (demo.exam)
    ├─ [ ] demo.a1  (demo.a1)  ← pool: 2 of 2 in 'arith'
    └─ [ ] demo.a2  (demo.a2)  ← pool: 2 of 2 in 'arith'
   [ ] arith
    ├─ [ ] demo.a1  (demo.a1)  ← pool: 2 of 2 in 'arith'
    └─ [ ] demo.a2  (demo.a2)  ← pool: 2 of 2 in 'arith'

   0 of 3 questions mastered.  ([✓] mastered, [?] awaiting review)

Asking for ``5`` picked up both providers ``arith`` actually has,
capped rather than rejected, since recursively sweeping a whole tree
almost never finds every concept with exactly the same number of
providers.

A recursive sweep started directly *from* a concept sets that
concept's own count too, not only what's beneath it -- the whole
subtree, including its own root. Here ``arith`` already has an
override of 2 from the example above, and itself requires ``sub`` (a
second plain, two-provider concept):

.. code-block:: console

   $ python3 -m pblearn pool list
   arith: 2
   $ python3 -m pblearn pool set arith 2 --recursive
   Set pool override: arith=2, sub=2
   $ python3 -m pblearn pool list
   arith: 2
   sub: 2

Sweeping recursively from a question id or module, as in the
``trace.exam`` example above, never sets anything for the name you
gave *itself* -- a question id has exactly one possible provider
(itself), so there is nothing to pool. Sweeping from a concept
behaves differently precisely because the concept itself can be
pooled, same as anything the sweep finds beneath it.

Because an override *is* just an explicit pool goal, there is nothing
extra to persist: it shows up in ``goal list`` like any other goal,
renders in the tree like any other pool, and is carried along for
free by ``plan save``/``copy``/``use`` exactly as the rest of your
goals are (:doc:`plans`). It also means ``pool clear`` (and
``pool remove``) cannot tell "a goal added to override a nested
pool" apart from "a pool goal added because you actually want it as
a goal in its own right" -- there is only one list. If you have both
kinds mixed together, ``pool clear`` removes all of them.

Goals are stored as you type them
---------------------------------

pblearn saves the *name* you gave, not the list of questions it stood for at
that moment. Concepts and modules are expanded each time the plan is built.
So a goal such as ``loops`` or ``intro_python`` picks up questions from
modules you load later, and reflects edits to the modules you already have.

Adding goals
------------

``goal add NAME...``
   Add one or more goals. Names you already have are ignored, so adding the
   same goal twice is harmless.

.. code-block:: console

   $ python3 -m pblearn goal add loops functions
   Goals: loops, functions
   $ python3 -m pblearn goal add loops
   Goals: loops, functions

You can give several names at once, and there is no limit on how many goals
you have. Goals whose prerequisites overlap are merged: a shared prerequisite
appears once in full in the tree and is marked ``↑ shown above`` where it
repeats. The goals appear as the top-level entries of the tree in the order
you added them.

Removing goals
--------------

``goal remove NAME...``
   Remove goals. Names you do not have are ignored.

.. code-block:: console

   $ python3 -m pblearn goal remove functions
   Goals: loops

Removal matches the name **exactly as you added it**. If you added the module
``intro_python``, remove it with ``intro_python``, not with the ids of its
questions. Likewise, ``py.loops`` and the concept ``loops`` may lead to the
same question, but removing one does not remove the other.

Removing a goal removes only that goal. Prerequisites that were pulled in
solely for it drop out of the plan, but any that another goal still needs
stay.

Listing goals
-------------

``goal list``
   Print your current goals without changing anything. Extra names on the
   command line are ignored.

To see the *tree* rather than just the names, use ``pblearn plan``. To see
your progress on it, use ``pblearn status``.

Clearing goals
--------------

``goal clear``
   Remove all goals.

.. code-block:: console

   $ python3 -m pblearn goal clear
   Goals: (none)
   $ python3 -m pblearn plan
   No goals yet. Try: pblearn goal add intro_python

Goals and progress
------------------

Adding, removing or clearing goals never touches your progress. Attempts are
recorded per question, so a question you have mastered stays mastered
whichever goals you have, and it will count again if you add a goal that
includes it later.

How goals are stored
--------------------

Your current goals are the ``goals`` list in ``progress.json`` in the data
directory (``~/.pblearn`` by default). See :ref:`how plans are stored
<how-plans-are-stored>` for the rest of the file.

Not yet supported
-----------------

* Dropping part of a module or concept goal (for example, keeping
  ``intro_python`` but excluding one of its questions).
* Wildcards or patterns in goal names.
* Reordering goals.
