Practice
========

``pblearn practice`` runs one attempt at a question: it shows the prompt,
collects your answer, grades it, records the result, and reports whether
you got it right. This page explains what happens during an attempt for
each question type, the important difference between running it with no
id and running it against a question you name explicitly, and the ideas
behind mastery, automatic scaffolding, pool selection and handwritten
work.

.. note::

   The ``practice`` *command* described on this page is not the same
   thing as **Practice Mode**, a separate, home-wide setting covered
   at the end of this page (see :ref:`practice-mode`). Running
   ``pblearn practice`` is how you attempt a question at all, under
   either mode -- it works the same whether Practice Mode is on or
   off. Practice Mode instead changes what mastery, locking and pool
   selection themselves *mean* while it's on (every question
   unlocked, one correct attempt masters a question for good, and so
   on) -- it's a mode you turn on, not an action you take.

What one attempt does
----------------------

Whatever the question type, an attempt always ends the same way: the
result (``correct`` or ``incorrect``) is appended to that question's
attempt history (see :ref:`how mastery is saved <how-mastery-is-saved>`),
and pblearn tells you whether you got it right. On a correct answer it
also reports your progress toward mastery, or announces mastery if you
have just reached it:

.. code-block:: console

   $ python3 -m pblearn practice py.functions
   == Functions  [py.functions] ==
   Which keyword sends a value back to the caller of a function?
   Answer: return
   Correct!
   Mastery progress: 1/2 correct in a row.

How you answer depends on the question's type:

``mc`` and ``short``
   pblearn prints the prompt (and, for ``mc``, the lettered choices) and
   asks for your answer directly at the terminal. An ``mc`` question
   supports at most 26 choices (one per letter, ``a`` through ``z``);
   a module author is very unlikely to ever write a question anywhere
   near that many, but it's a hard ceiling pblearn enforces when the
   question is loaded.

``code``
   pblearn writes a starter file into your data directory (under
   ``work/``), the first time only, then opens it in ``$EDITOR`` if that is
   set, or otherwise asks you to edit the file yourself and press Enter
   when you are done. It then grades whatever the file contains.

   Most questions are Python; a question whose front matter sets
   ``language: java`` instead compiles and runs your file with the
   JDK (see :ref:`the language field <code-languages>` in
   :doc:`questions/format`) -- its
   work file lives at ``work/<id>/Main.java`` rather than
   ``work/<id>.py``, since Java requires the file name to match its
   public class name. If no JDK is installed, the question says so
   plainly and **records nothing** -- that's a setup problem on your
   machine, not a wrong answer.

``handwritten``
   pblearn shows the rubric, if the question has one, and asks for the path
   to a scan, photo or PDF of your work. The file is copied into your data
   directory. What happens next depends on the question: if it is
   self-graded, you compare your work against the posted solution yourself;
   otherwise the attempt is recorded as ``pending`` until an instructor
   runs ``pblearn review`` (see `Handwritten work`_ below).

``code_handwritten``
   pblearn asks for the path to a photo of your handwritten code, OCRs
   it into your work file, and opens it the same way a ``code`` question
   would — you edit it there, not from a blank starting point. It then
   grades whatever the file contains, the same as ``code``, as long as
   your edit stayed close enough to what was actually handwritten (see
   :ref:`handwritten-code` below).

.. note::

   A ``code``/``code_handwritten`` question's feedback on a *wrong*
   answer depends on which mode you're in -- see :ref:`practice-mode`
   at the end of this page. Under proficiency mode (the default), a
   failing attempt just says ``Incorrect.`` with no further detail,
   by design: proficiency mode is for testing what you actually know,
   not for coaching you through the answer. Under Practice Mode, the
   same failure instead shows real detail -- the failing exception's
   class name (e.g. ``NameError``, never its message or a full
   traceback), the real "timed out" message for an infinite loop, the
   actual expected-vs-your-output diff, or, for a ``language: java``
   question specifically, the Java compiler's own error message for a
   compile error (there's no short "exception class name" to extract
   from a compile error the way a runtime failure has one).

Pressing ``Ctrl+C`` or ``Ctrl+D`` at any prompt cancels the attempt
cleanly; nothing is recorded for it.

Practicing without an id
--------------------------

.. code-block:: console

   $ python3 -m pblearn practice

With no id, pblearn picks a question for you: the first one in your plan's
study order that is not already mastered, not already awaiting review, and
**unlocked** — meaning every one of its own prerequisites in the plan is
already mastered. If nothing in your plan currently qualifies (everything
is mastered, everything left is locked or pending, or you have no goals
at all), it says so instead of guessing:

.. code-block:: console

   $ python3 -m pblearn practice
   Nothing to practice right now.

This is the guided, "don't let me get ahead of myself" way to work through
a plan: you are never offered a question whose prerequisites you have not
already shown mastery of.

If a question needs more than one correct attempt in a row to reach
mastery (the default is two), getting it right once does not mean
you are offered that same question again right away. pblearn checks
whether anything else in your plan is already available and hasn't
just been answered correctly — if so, it offers that instead, and
comes back to the first question's next attempt once nothing else is
available. Only once every other available question is itself
mid-streak like this does the same question come up again, picking
whichever of them you last practiced longest ago. An incorrect
answer is unaffected: you are offered that same question again
immediately, while the mistake is still fresh.

Practicing a specific id
---------------------------

.. code-block:: console

   $ python3 -m pblearn practice ID

Naming a question id skips the selection above entirely. pblearn grades
that exact question, unconditionally, as long as it is a loaded question
id — there is no check of whether it is unlocked, whether its
prerequisites are mastered, or even whether it belongs to your current
goals at all. You can attempt, and fully master, a question whose own
prerequisites are still untouched:

.. code-block:: console

   $ python3 -m pblearn plan
   Plan: demo
   [ ] Handwritten function trace (instructor graded)  (trace.exam)
    └─ [ ] Trace a loop by hand  (trace.loop)
        └─ [ ] Functions  (py.functions)
            └─ [ ] Loops  (py.loops)
                └─ ...
   $ python3 -m pblearn practice py.functions
   == Functions  [py.functions] ==
   Which keyword sends a value back to the caller of a function?
   Answer: return
   Correct!
   Mastery progress: 1/2 correct in a row.
   $ python3 -m pblearn practice py.functions
   == Functions  [py.functions] ==
   Which keyword sends a value back to the caller of a function?
   Answer: return
   Correct!
   ★ Mastered Functions!
   $ python3 -m pblearn status
   Plan: demo
   [ ] Handwritten function trace (instructor graded)  (trace.exam)
    └─ [ ] Trace a loop by hand  (trace.loop)
        └─ [✓] Functions  (py.functions)
            └─ [ ] Loops  (py.loops)
                └─ ...

Here, ``py.functions`` shows ``[✓]`` even though ``py.loops`` and
everything below it are still unmastered. Nothing about the tree or the
plan enforces the lock once you name a question directly: "locked" is a
concept in the *suggestion* logic behind bare ``practice`` (and
``pblearn next``), not a restriction that grading itself checks. This is
also how you deliberately un-master a question — see `Undoing mastery`_
below — by naming it and answering incorrectly on purpose.

An id that is not a loaded question is rejected without recording
anything:

.. code-block:: console

   $ python3 -m pblearn practice nope
   unknown id 'nope'

.. _question-mastery:

Question Mastery
-----------------

A question is **mastered** after a number of *consecutive* correct
attempts.  That number is given by its ``mastery`` value.  An incorrect
attempt resets the streak to zero. A question unlocks only when all of
its prerequisites in the plan are mastered.

This is a different thing from a *concept* being mastered -- a
question's own mastery is just its own consecutive-correct streak,
while a concept is only fully mastered once every question that
teaches it is. See :ref:`concept-mastery-vs-unlocking` below for
that distinction, alongside the related one between a concept being
fully mastered and a question merely unlocking.


What is ``mastery`` set to
~~~~~~~~~~~~~~~~~~~~~~~~~~

The ``mastery`` value is set to 2 by default, 1 for handwritten questions.
In general, you only set the ``mastery`` value to 1 if the question is
so basic that there is no reason to require multiple consecutive correct
attempts of the question for mastery.

``.pblearnrc``'s ``mastery.default``/``mastery.handwritten`` (see
:ref:`.pblearnrc <pblearnrc>`) change these two built-in defaults, but
only for a question that doesn't set its own ``mastery:`` -- one that
does is unaffected. To override *every* question's mastery threshold
unconditionally, including ones that do set their own ``mastery:``,
set ``mastery.override`` instead, with ``pblearn mastery set N``
(``pblearn mastery clear`` to unset it again, or bare ``pblearn
mastery`` to show the current value):

.. code-block:: console

   $ python3 -m pblearn mastery set 1
   Set mastery override: 1

This never edits a question file -- it only changes how many
consecutive correct attempts *this data directory* needs to call any
question mastered, the same student/home-side override category as
:ref:`pool-selection`'s own ``pool set``. The same two actions are
available from the GUI's Settings panel; see :doc:`gui`.


.. _how-mastery-is-saved:

How mastery is saved
~~~~~~~~~~~~~~~~~~~~

pblearn does not store a "mastered" flag. Instead, every attempt is appended
to an attempt history, and mastery is derived from that history each time it
is needed.

Each time you answer a question, an attempt record is appended to the
``attempts`` table in ``progress.json``, keyed by question id:

.. code-block:: json

   "attempts": {
     "py.print": [
       {"t": 1758000000.0, "result": "correct"},
       {"t": 1758000005.0, "result": "correct"}
     ]
   }

``result`` is ``"correct"``, ``"incorrect"``, or ``"pending"`` for
handwritten work awaiting instructor review. Nothing is ever edited in
place: an incorrect answer does not erase earlier attempts, it just adds
another record. The write itself is atomic, using a temporary file and
:func:`os.replace`, so an interrupted save cannot corrupt your progress; see
:doc:`architecture`.

To decide whether a question is mastered, pblearn walks that question's
attempts backwards, skipping any ``pending`` ones, and counts consecutive
``correct`` results until it reaches an ``incorrect`` attempt (or runs out).
Mastery is then just that streak compared against the question's
``mastery`` threshold. Because nothing is cached, this is recomputed from
the raw history every time the plan is built or ``status`` is shown, so
there is no stored value that can drift out of sync with the attempts.

One exception is a pending handwritten attempt: reviewing it with
``pblearn review`` changes that existing record to ``correct`` or
``incorrect`` instead of adding a new one (see `Handwritten work`_ below).

.. _undoing-mastery:

Undoing mastery
~~~~~~~~~~~~~~~~

There is no direct way to mark a mastered question "not mastered"; instead,
you change its attempt history, in one of two ways:

* **Attempt it again.** ``pblearn practice ID`` grades an explicitly named
  question even if it is already mastered (unlike plain ``pblearn practice``,
  which skips mastered questions). Answering it incorrectly appends an
  ``incorrect`` attempt, which resets the streak to zero, the same as it
  would for any other question. Earlier attempts are kept.
* **Reset it.** ``pblearn reset ID`` is the other exception to progress
  being append-only: it erases every attempt recorded for that question,
  leaving no history at all rather than adding an ``incorrect`` one.

.. code-block:: console

   $ python3 -m pblearn reset py.print
   Cleared 2 attempt(s) for 'py.print'; it is no longer mastered.

Resetting a question does not touch any other question's history, even one
that shares a pool with it (see :ref:`pool-selection`), and it cannot be
undone.


Automatic scaffolding
----------------------

A question lists what it *requires* as question ids or concepts. Because
requirements are matched against every loaded module, one module can build on
another without referring to it. For example, a handwritten-tracing module
can require the concept ``functions`` and rely on whichever loaded module
teaches it.

From the goals, pblearn adds every transitive prerequisite, checks for cycles
(reported as an error), and produces a study order in which prerequisites come
first.

When a concept is taught by several questions, pblearn picks providers in this
order:

#. questions already in the plan (so shared prerequisites are not duplicated),
#. questions you have already mastered,
#. questions you are not struggling with (see :ref:`struggling-questions`),
#. otherwise the first one loaded.

The plan is recomputed from your current progress every time, so the questions
it selects can change as you master things. You can save sets of goals as
named plans and switch between them; see :doc:`plans`.

.. _pool-selection:

Pool selection
---------------

A requirement written as ``N of name`` is satisfied by mastering any *N*
distinct questions that provide ``name``:

.. code-block:: text

   requires: 2 of output

The plan includes *N* of the *M* available questions, chosen by the rules
above, and labels them in the tree. Mastering a pool question that is not
currently shown still counts, and it will be preferred the next time the plan
is built. Asking for more questions than exist is an error.

A concept *goal* (not only a ``requires:`` field) is pooled the same way:
it always becomes its own node in the tree with its providers as
children, and ``N of name`` syntax (``goal add "2 of output"``) narrows
those children to N instead of every provider. See
:ref:`pooling-a-concept-goal`.

Example
~~~~~~~

The bundled ``intro_python`` module teaches ``output`` with three separate
questions, ``py.print``, ``py.print2`` and ``py.print3``. Rather than require
all three, ``py.variables`` requires only two of them:

.. code-block:: text

   ---
   id: py.variables
   type: code
   title: Variables and arithmetic
   teaches: variables
   requires: 2 of output
   ---
   Create variables `width = 6` and `height = 7`, then print their product.

Running ``pblearn plan py.variables`` produces:

.. code-block:: console

   $ python3 -m pblearn plan py.variables
   [ ] Variables and arithmetic  (py.variables)
    ├─ [ ] Printing output  (py.print)  ← pool: 2 of 3 in 'output'
    └─ [ ] Printing two lines  (py.print2)  ← pool: 2 of 3 in 'output'

   0 of 3 questions mastered.  ([✓] mastered, [?] awaiting review)
   Order: py.print → py.print2 → py.variables

``py.print3`` is not shown at all: it teaches ``output`` too, but the
requirement only needs two providers, and pblearn already has two chosen
(the first two loaded, since none is mastered yet). If ``py.print3`` were
mastered instead, the next time the plan was built it would take the place
of whichever of ``py.print``/``py.print2`` is not mastered, since mastered
providers are preferred over unmastered ones.

What the pool note means
~~~~~~~~~~~~~~~~~~~~~~~~~

The ``← pool: N of M in 'name'`` note on a line means that question is not an
unconditional prerequisite; it is one of the *N* providers pblearn chose, out
of the *M* questions that teach ``name``, to satisfy an ``N of name``
requirement on its parent. In the example above, ``2 of 3 in 'output'`` says
the parent (``py.variables``) needs any two of the three questions that teach
``output``, and this particular question is one of the two currently picked
to fill that requirement.

The note is informational, not a separate kind of prerequisite: mastering a
pool question counts exactly like mastering any other prerequisite, and the
parent unlocks once enough of its pool members (and everything else it
requires) are mastered. What can change between runs is *which* questions
carry the note, since the choice is remade from your current progress every
time the plan is built; the requirement it satisfies and the count needed do
not change. A question with no ``← pool`` note, such as ``py.variables``
itself here, is required unconditionally: there is no substitute for it.

.. _concept-mastery-vs-unlocking:

Concept mastery is a stricter, different thing than a question unlocking
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

These two things are easy to conflate, since they usually move
together, but they answer different questions and can genuinely
diverge:

* **A question unlocks** once its own ``requires:`` is satisfied --
  for a pool requirement (``N of name``), that means *any* N of the
  *M* questions that teach ``name``, not all of them. This is what
  :ref:`pool-selection` and "What the pool note means" above are
  about.
* **A concept is fully mastered** only once *every* question that
  teaches it -- everywhere it appears in the current plan, not just
  however many some one pool requirement needed -- is itself
  mastered. This is the rule behind a concept's own ``✓`` mark in
  ``--sum-by-concepts``/``--sum-by-progress`` (:doc:`plans`) and the
  GUI's concept pie chart (:doc:`gui`).

The ``output``/``py.variables`` example already used throughout this
page shows the difference directly: ``py.variables`` needs only
``2 of output``, so it unlocks the moment any two of ``py.print``,
``py.print2``, ``py.print3`` are mastered. If all three of those
questions are also present in the plan (for example, because the
goal names the whole ``intro_python`` module, not just
``py.variables``), ``output`` itself is *not* fully mastered at that
point -- it needs all three, not two. ``py.variables`` correctly
unlocks already; the ``output`` concept's own mark/pie chart
correctly still shows less than 100% at the same time. Neither is
wrong; they're reporting two different things that happen to share
the same concept name.

If you'd rather these two things never diverge, ``.pblearnrc``'s
``pool.require_full`` setting (``pblearn pool require-full``, back
to normal with ``pblearn pool allow-partial``) makes every
concept-based requirement resolve to that concept's one *established*
pool size everywhere, overriding a question's own, possibly smaller
``requires:`` count -- so ``py.variables`` above would need all
three of ``py.print``/``py.print2``/``py.print3``, not just two, and
unlocking and full concept mastery become the same thing. The
established size is an explicit :ref:`pool-selection` override for
that concept if you've set one (with ``pool set`` or an explicit
pool goal); only a concept with no such override falls back to every
loaded provider. Like ``mastery.override`` above, this never edits a
question file, and the same toggle is available from the GUI's
Settings panel; see :doc:`gui`.

.. _struggling-questions:

Struggling questions are swapped out
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A pool's provider choice also tracks whether a question has turned into
repeated wrong answers rather than genuine progress. A question is
**struggling** once it has 3 consecutive incorrect attempts (pending ones
are skipped, same as for mastery), and stays struggling until 2
consecutive correct answers clear it: one correct answer on its own is not
enough. Both counts are checked automatically from the attempt history;
there is no front matter key to set per question.

A struggling provider ranks below every fresh, unmastered candidate for a
pool, so as soon as an alternative exists, the plan swaps it in instead --
the same way a mastered provider is preferred over an unmastered one. If
every remaining provider for a pool is already struggling, there is no
fresh alternative left; pblearn then picks whichever struggling provider
was least recently attempted, so the others get more time before being
asked for again rather than the same one being asked for indefinitely.

Like mastery, struggling status is derived from the attempt history every
time the plan is built; nothing extra is stored. Swapping providers does
not erase the one swapped out: if it is ever revisited, by
``pblearn practice ID`` or because it becomes the least-recently-attempted
fallback, 2 consecutive correct answers on it still clear struggling the
normal way.

.. _type-mix:

Biasing pool selection by question type
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The rules above (prefer already-chosen, then mastered, then not
struggling, then load order) decide *which* providers fill a pool,
but say nothing about question *type* -- a concept with both ``code``
and ``mc`` providers could end up mostly one or the other by
accident. ``.pblearnrc``'s ``type_mix.<concept>`` setting lets you
bias that choice toward a given ratio, set with ``pblearn type-mix
set``:

.. code-block:: console

   $ python3 -m pblearn type-mix set booleans_operators code=80 mc=10 short=10
   Set type mix for 'booleans_operators': code=80,mc=10,short=10

The numbers are relative weights, not required to sum to 100 --
``code=8,mc=1,short=1`` picks in exactly the same proportions.
Whatever pool size is already in effect (an explicit ``N of name``,
``pool.require_full``, or just however many a bare concept reference
needs) is unchanged; the mix only decides *which* of that many get
picked, same as the preference rules above already do. If honoring
the exact ratio would need more questions of some type than the
concept actually has, that type contributes everything it has and
the shortfall goes to the other configured types instead, so a
lopsided real-world mix (say, nine ``code`` questions and one ``mc``)
never blocks a pool from reaching its required size. ``pblearn
type-mix clear CONCEPT`` removes the setting for one concept; bare
``pblearn type-mix`` (or ``type-mix list``) shows every concept
currently configured.

To apply the same weights to every concept at once instead of naming
them one at a time, add ``--all-unconfigured`` -- **after** every
``TYPE=PCT``, the same ordering :ref:`pooling-a-concept-goal`'s own
``pool set GOAL N --recursive`` already requires (a single
"catch-all" positional argument and a flag can't cleanly be
interleaved):

.. code-block:: console

   $ python3 -m pblearn type-mix set code=80 mc=10 short=10 --all-unconfigured
   Set type mix for 25 unconfigured concept(s): code=80,mc=10,short=10

This is a **one-time bulk write, not a living default**: it only
touches concepts that don't already have their own ``type_mix`` entry
*at the moment it runs*, writing the exact same per-concept entries
``type-mix set CONCEPT ...`` would have written one at a time, with
no ongoing memory that they were bulk-applied. A concept added later
(importing another module, say) is not automatically covered --
running ``--all-unconfigured`` again fills in whatever is
unconfigured *then*, without touching anything that already has an
entry (bulk-applied earlier or set individually, no distinction
between the two). Running it when every concept is already configured
is a clean no-op:

.. code-block:: console

   $ python3 -m pblearn type-mix set code=1 --all-unconfigured
   Every current concept already has a type mix configured.

The same options are available from the GUI's Settings panel, under
"Question type mix" (the equivalent button is labeled "Apply to all
current unconfigured concepts…", spelling out the same one-time,
current-concepts-only scope); see :doc:`gui`.

This is based on each question's own **authored** type (``code``,
``mc``, ``short``, etc., straight from its front matter) --
deliberately *not* the type a question is actually practiced as,
which a per-concept ``code_handwritten`` count (see `Requiring
handwritten code for some of a concept's code questions`_) can remap
at the moment a student answers it. These are different concerns:
``type_mix`` decides which *authored* questions get selected into a
pool; ``code_handwritten`` decides how a selected ``code`` question
is then practiced. Keeping ``type_mix`` on the authored type means a
configured ratio means the same thing whether or not that unrelated
setting happens to be on -- a concept whose ``code_handwritten``
count covers some or all of its code questions never makes a
configured ``code=80`` entry select from an empty bucket.

Handwritten work
------------------

.. note::

   Not yet fully supported when the student and the instructor don't
   share a data directory (the same machine, or a shared/network
   drive). pblearn has no server or networking component of its own
   (it runs entirely on the student's machine), so there is currently
   no built-in way to get a submission to, or a verdict back from, an
   instructor who isn't already working against the same ``--home``.
   Getting the file itself to the instructor always needs some
   out-of-band channel (email, a shared drive, a USB stick) — that
   part is inherent to pblearn staying local-only — but getting the
   instructor's pass/fail verdict back into the student's own
   progress file has no supported mechanism yet either; this is
   planned future work.

A handwritten question asks the student to submit a file (a scan, photo or
PDF). The file is copied into ``submissions/``. What happens next depends on
the question:

* With ``self_grade: true`` the student sees the posted solution and marks
  their own work correct or incorrect.
* Otherwise the attempt is **pending** until an instructor runs
  ``pblearn review --pass ID`` or ``--fail ID``.

A pending attempt does not break or extend the correct-answer streak, and the
question is not offered again until it has been reviewed.

.. _handwritten-code:

Handwritten code
-------------------

A ``code_handwritten`` question is a different idea from plain
``handwritten`` work: there is no instructor review step at all, and no
rubric to grade against. Instead, a photo of your handwritten code is
turned into an editable starting point, and then graded exactly like any
other ``code`` question. This works the same way whether you use the CLI
or the GUI (``python3 -m pblearn.gui``) — only how you provide the photo
differs:

* **CLI:** ``practice`` asks for a path to the photo, the same prompt a
  plain ``handwritten`` question uses.
* **GUI:** an "Upload handwritten" button, shown only for this question
  type, opens a native file picker.

Either way, the photo must be a JPEG or PNG — a clear message explains
why if it isn't, before anything is OCR'd. Once OCR'd, the resulting text
opens in the same editor a ``code`` question uses (``$EDITOR`` on the
CLI, the in-window editor in the GUI), where you fix any OCR mistakes
before running it.

When you submit, your edited code is compared against the original OCR'd
text. If a minimum similarity is configured (see below) and your edit has
drifted below it, the attempt is rejected *before* grading, and nothing
is recorded:

.. code-block:: console

   $ python3 -m pblearn practice ch1
   == Print a greeting  [ch1] ==
   Write a program that prints exactly `Hello, world!`.
   Path to a photo/scan of your handwritten code: scan.png
   OCR'd text written to .../work/ch1.py -- edit it, then save.
   Edit .../work/ch1.py, save, then press Enter...
   Your edited code is only 12% similar to your handwritten upload
   (need at least 80%). Make sure your final code stays close to what
   you handwrote, or re-upload.

This exists so that handwriting a token amount and then writing the real
solution directly in the editor doesn't work — your final answer has to
actually resemble what you handwrote. Once your edit is close enough, it
is graded the normal ``code`` way (a ``tests`` or ``expected`` block;
see :doc:`questions/format`), and mastery works exactly like any other
``code`` question.

.. _handwritten-similarity:

How similar an edit has to stay
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

**The default is 0%**, which never rejects anything -- real OCR can
do a poor job even on neat handwriting, so requiring your final code
to resemble its own OCR'd transcription by default would often
reject correctly-handwritten work for the wrong reason. The
mechanism above still exists, and is still home-wide configurable,
in case you want to turn it back on:

.. code-block:: console

   $ python3 -m pblearn similarity set 80
   Set minimum handwritten similarity: 80%
   $ python3 -m pblearn similarity
   Minimum handwritten similarity: 80%
   $ python3 -m pblearn similarity clear
   Cleared the minimum similarity (back to the default, 0%).

This persists as ``.pblearnrc``'s ``ocr.min_similarity`` -- a single,
home-wide 0-100 percent, the same student/home-side override category
as ``mastery.override`` and ``pool.require_full`` (see
:ref:`question-mastery`): it applies without editing any question
file or the active plan's goals. The GUI's own Settings dialog has
the same control, in its "Code questions" section, alongside the
per-concept handwritten-requirement settings below.

Requiring handwritten code for some of a concept's code questions
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

To require the handwritten-photo flow above for some, all, or none of
a *concept*'s ``code`` questions, without editing any question file,
use ``pblearn code set|clear|list``:

.. code-block:: console

   $ python3 -m pblearn code set while_loops_basic 2
   Set code_handwritten to 2 for 'while_loops_basic'.
   $ python3 -m pblearn code list
   while_loops_basic: 2
   $ python3 -m pblearn practice py.print4
   == Printing with quotes  [py.print4] ==
   Write a program that prints exactly `She said, "Hello!"` (including the
   double quotes).
   Path to a photo/scan of your handwritten code: scan.png

``N`` is a count, not a percentage -- set it to ``0`` (the default
for a concept with no entry at all) to require none, to a specific
small number, or to the literal ``all`` to cover every eligible
question regardless of how many that turns out to be. Clear a
concept's count entirely with ``pblearn code clear CONCEPT``, or set
the same count for every concept that doesn't already have its own
entry in one step with ``pblearn code set N --all-unconfigured`` (the
flag last, after ``N``) -- a one-time bulk stamp, not a living
default: a concept added later by importing another module is not
retroactively covered.

**Which specific questions are chosen is automatic, not something you
control directly.** Among a concept's own ``code`` questions, exactly
the ones that teach *only* that one concept are eligible -- a
question that teaches more than one concept is never eligible for
*any* concept's count, and always stays typed. Among the eligible
ones, which specific ``N`` become handwritten is decided by a
deterministic, stable shuffle (seeded from the concept and its own
candidate questions, never from attempt history), so it stays the
same across reloads and never flickers as you practice, rather than
always picking the same early-sorting questions.

If a concept's configured count is higher than how many questions are
actually eligible, ``code set``/``code list`` say so right away
instead of silently capping it:

.. code-block:: console

   $ python3 -m pblearn code set while_loops_basic 20
   Set code_handwritten to 20 for 'while_loops_basic'.
   warning: 'while_loops_basic' has only 6 eligible code question(s)
   (questions that teach more than one concept are excluded); 6 will
   be handwritten, not 20.

This never edits a question file -- it only changes how a ``code``
question is practiced in *this data directory*, the same
student/home-side override category as ``mastery.override`` and
:ref:`pool-selection`'s own ``pool require-full``. A question that is
already ``code_handwritten``, or any other type, is unaffected. The
same actions are available from the GUI's Settings panel, including
the same shortfall warning as a dialog -- shown every time you leave
Settings (applying or just closing it) for as long as the shortfall
stands, not just once; see :doc:`gui`.

.. _practice-mode:

Practice Mode
--------------

Proficiency mode -- everything above -- is pblearn's default: a
question unlocks only once its prerequisites are mastered, mastery
takes a correct streak, and pool members are chosen by a mastery/
struggling/load-order preference. **Practice Mode** is a home-wide
toggle that relaxes all of that for low-stakes, exploratory practice
-- reviewing for an exam, or just poking at a module's questions
without worrying about "unlocking" anything:

* Every question in the plan is available right away, regardless of
  prerequisites.
* One correct attempt, ever, is enough to master a question for
  good -- it is never un-mastered by a later wrong attempt the way
  ``pblearn practice ID`` normally un-masters one.
* A question's ``solution`` block, if it has one, is shown right
  after every attempt, correct or not -- immediate, formative
  feedback that proficiency mode deliberately withholds (seeing the
  answer early there would undercut genuine mastery).
* Pool selection for a concept is unconfined by mastery, struggling
  or load order: it uses a stable, seeded-random order instead,
  seeded only from the concept, its candidate questions and the
  current goals -- never from attempt history -- so the pick stays
  the same across repeated plan views and only changes when the
  actual candidates or goals do, not on every re-render.
* A ``code``/``code_handwritten`` question's feedback on a wrong
  answer gets real detail instead of a bare ``Incorrect.``: the
  failing exception's class name (never its message or a full
  traceback), the actual "timed out" message for an infinite loop,
  or the real expected-vs-your-output diff -- the same formative
  stance as showing ``solution`` above, now extended to grading
  feedback too.

Turn it on with ``pblearn practice-mode enable`` (``disable`` to go
back, bare ``practice-mode`` to show the current state):

.. code-block:: console

   $ python3 -m pblearn practice-mode enable
   Practice mode enabled.

This is a ``.pblearnrc`` setting, like ``mastery.override`` and the
per-concept ``code_handwritten`` count -- it never touches a question
file or the active plan's goals. Because practice mode makes mastery
trivial, setting ``mastery.override`` while it is on has no effect;
``pblearn mastery set`` still accepts it (in case you turn practice
mode back off later) but warns that it currently does nothing. The
GUI's Settings panel presents this as an explicit "Practice Mode" /
"Proficiency Mode" toggle, greying out the now-inert "Mastery
override" field whenever Practice Mode is selected; see :doc:`gui`.

A certificate generated while practice mode is on is marked with a
prominent warning (both in the certificate image itself and in
``pblearn verify``'s output) rather than silently looking like an
ordinary mastery claim -- it was earned under relaxed rules, not
genuine proficiency.

.. _mc-randomize:

Randomized multiple-choice order
----------------------------------

By default, an ``mc`` question's choices are always shown in the
order the module author wrote them, and the letter each choice gets
(``a``, ``b``, ...) is always the same every time that question is
shown. **Randomized choice order** is a home-wide toggle that instead
reshuffles a question's choices -- and recomputes which letter is
then correct -- freshly every single time it's displayed, so the
same question never has a "the answer is always b" tell across
repeated attempts.

Turn it on with ``pblearn mc randomize`` (``no-randomize`` to go
back, bare ``mc`` to show the current state):

.. code-block:: console

   $ python3 -m pblearn mc randomize
   Multiple-choice order will now be randomized.

This is a ``.pblearnrc`` setting (``mc.randomize_choices``), like
``practice.mode`` -- it never touches a question file, and an
author's own ``choices:``/``answer:`` front matter is never rewritten
on disk; only what's displayed (and graded against) for one attempt
changes. The GUI's Settings panel presents this as a plain checkbox;
see :doc:`gui`.

.. _learn-more:

Learn more
----------

A question can optionally carry a bit of further-reading text --
a textbook section, a link, anything pointing the student toward
the concept in more depth -- shown right after an attempt,
independently of the pass/fail feedback and (if on) the Practice
Mode solution reveal. Two home-wide settings control when it's
shown, one for a wrong answer and one for a right one, so a
student reviewing a mistake can get different framing than one who
already got it right and wants to go further:

.. code-block:: console

   $ python3 -m pblearn learn-more wrong enable
   Learn-more will now be shown after a wrong answer.
   $ python3 -m pblearn learn-more right enable
   Learn-more will now be shown after a right answer.
   $ python3 -m pblearn learn-more
   Learn-more is shown after a wrong answer.
   Learn-more is shown after a right answer.

(``disable`` reverses either one; bare ``learn-more`` always shows
both current states.) These persist as ``.pblearnrc``'s
``learn_more.on_wrong``/``learn_more.on_right``, the same way
``mc.randomize_choices`` does, and apply regardless of Practice
Mode. The GUI's Settings panel presents this as two checkboxes; see
:doc:`gui`.

The text itself comes from a question's own ``learn_more``,
``learn_more_correct`` and/or ``learn_more_incorrect`` fenced
blocks (see :doc:`questions/format`): an outcome-specific block
(``learn_more_correct`` on a right answer, ``learn_more_incorrect``
on a wrong one) wins when the question has one; otherwise the
generic ``learn_more`` block covers both outcomes; a question with
neither simply shows nothing, regardless of either setting.
