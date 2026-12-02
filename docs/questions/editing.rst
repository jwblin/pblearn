Creating, removing, copying and moving questions
=================================================

``pblearn questions`` also has four actions for managing individual question
files, so you don't have to create, move or edit them by hand with an
editor and a terminal alone. Each takes a question id and, unlike
:doc:`listing`, actually changes files on disk.

Creating a question
--------------------

``questions new ID --module NAME`` scaffolds one question file in an
existing module, the same way :ref:`modules new <scaffolding-a-module>`
scaffolds a whole module:

.. code-block:: console

   $ python3 -m pblearn questions new my_module.q1 --module my_module
   Created question 'my_module.q1' in
     /home/me/.pblearn/modules/my_module/questions/my_module.q1.md
   Edit it, then try: pblearn show my_module.q1

.. code-block:: text

   ---
   id: my_module.q1
   type: short
   title: my_module.q1
   teaches: example
   answer: 4
   ---
   Replace this with your own question. This one just asks: what is
   2 + 2?

It writes a complete, valid question of the requested type — meant to be
edited, not left as-is. Options:

``--module NAME``
   Required. The module to add it to; it must already exist (see
   :doc:`modules`).

``--type TYPE``
   One of ``mc``, ``short``, ``code``, ``handwritten`` or
   ``code_handwritten`` (see :doc:`format` for what each needs).
   Defaults to ``short``, the simplest.

``--title TEXT``
   The question's title. Defaults to the id.

``ID`` must be a new, globally unique id (letters, digits, ``_``, ``.`` and
``-``; the same rule as plan and module names), and the destination module
must not be one bundled with pblearn itself.

Copying a question
--------------------

``questions copy ID NEWID`` duplicates an existing question under a new id,
in its own module by default, or elsewhere with ``--module``:

.. code-block:: console

   $ python3 -m pblearn questions copy my_module.q1 my_module.q1b
   Copied 'my_module.q1' to 'my_module.q1b' in
     /home/me/.pblearn/modules/my_module/questions/my_module.q1b.md
   $ python3 -m pblearn questions copy my_module.q1 other_module.q1 \
       --module other_module
   Copied 'my_module.q1' to 'other_module.q1' in
     /home/me/.pblearn/modules/other_module/questions/other_module.q1.md

Only the front-matter ``id:`` line changes; everything else — every other
field, its formatting, and the whole prompt and its blocks — is copied
byte-for-byte. A new id is required because a question's id must be unique
across every loaded module; there is no way to have two files answer to the
same id at once, which is exactly what distinguishes copying from moving,
below. As with ``new``, the destination module must already exist and must
not be bundled with pblearn itself.

Copying never breaks anything, since it only adds a file: nothing else
references ``NEWID`` yet.

Moving a question
--------------------

``questions move ID --module NAME`` relocates a question into a different
module, keeping its id:

.. code-block:: console

   $ python3 -m pblearn questions move my_module.q1b --module other_module
   Moved 'my_module.q1b' from 'my_module' to 'other_module'

Keeping the id is deliberate: since goals name a question by id, and
mastery is recorded against a question's id rather than its module (see
:ref:`how mastery is saved <how-mastery-is-saved>`), a move leaves every
goal, saved plan and ``requires:`` naming that id resolving exactly as
before, and any mastery already earned toward it still counts:

.. code-block:: console

   $ python3 -m pblearn plan
   Plan: demo
   [ ] my_module.q1  (my_module.q1b)

   0 of 1 questions mastered.  ([✓] mastered, [?] awaiting review)
   Order: my_module.q1b

This is what tells a move apart from a copy-then-remove: nothing needs
updating afterward. The new copy is written and left in place before the
original is removed, so a failure partway through (the destination already
having a same-named file, for instance) leaves the original untouched.
Moving refuses if the question is already in the target module, or if
either module bundled with pblearn itself is involved on either end.

Removing a question
--------------------

``questions remove ID`` permanently deletes one question file:

.. code-block:: console

   $ python3 -m pblearn questions remove my_module.q1
   error: this will permanently delete
     /home/me/.pblearn/modules/my_module/questions/my_module.q1.md
     current goals references my_module.q1
     plan 'mine' references my_module.q1
   rerun with --force to confirm
   $ python3 -m pblearn questions remove my_module.q1 --force
   Deleted question 'my_module.q1' from
     /home/me/.pblearn/modules/my_module/questions/my_module.q1.md
   This breaks the following until you update them:
     current goals references my_module.q1
     plan 'mine' references my_module.q1

Like :ref:`modules delete <deleting-a-module>`, it needs ``--force`` and
warns about what depends on the question either way, rather than blocking
on it: any current goal or saved plan naming this id directly, and any
other question whose ``requires`` would go unsatisfied without it — either
because it named this id directly, or because it named a concept this
question was one of the providers of, and removing it would drop the
remaining count below what a ``N of name`` pool needs. Removing a question
bundled with pblearn itself is refused.

Deleting a question never touches your goals, saved plans or progress
(mastery already recorded for the id is simply orphaned, the same as
described for :ref:`modules delete <deleting-a-module>`); it only deletes
the one file.
