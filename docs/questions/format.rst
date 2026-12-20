Question file format
====================

Each question is one Markdown file with a short front matter block followed by
the prompt. The front matter is a small ``key: value`` format (it is not full
YAML), with ``- item`` lines for lists.

.. code-block:: text

   ---
   id: py.loops
   type: code
   title: Loops
   teaches: loops
   requires: conditionals
   ---
   Define `total(nums)` returning the sum of a list of numbers using a loop.

   ```starter
   def total(nums):
       pass
   ```

   ```tests
   assert total([]) == 0
   assert total([1, 2, 3]) == 6
   ```

The first ``---`` marks the start of the front matter; the second marks
its end. Everything from there to the end of the file is the prompt --
by default, just that: plain prose, with no fenced block required at all.
A question needs a fenced block only when its own type calls for one (for
example ``code``, which needs at least a ``tests`` or ``expected`` block;
see :ref:`the code-type section below <code-languages>`) -- an
``mc``/``short`` question with no
code to show or run, like the ``py.freezing_point`` example further down,
is just prompt text, no fences anywhere.

Front matter keys
-----------------

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Key
     - Meaning
   * - ``id``
     - **Required.** Globally unique identifier, for example ``py.loops``.
   * - ``type``
     - **Required.** ``mc``, ``short``, ``code``, ``handwritten`` or
       ``code_handwritten``.
   * - ``title``
     - Display name. Defaults to the id.
   * - ``teaches``
     - Concepts this question assesses. Comma-separated or a ``-`` list.
   * - ``requires``
     - Question ids or concepts that must be mastered first,
       comma-separated or a ``-`` list for more than one. May use
       ``N of name`` (see :ref:`pool-selection`). Use a ``-`` list when an
       entry contains a comma.
   * - ``mastery``
     - Consecutive correct attempts needed. Default 2 (1 for handwritten).
   * - ``language``
     - ``code``/``code_handwritten`` only: ``python`` (default) or
       ``java``. See :ref:`the code-type section below
       <code-languages>`.
   * - ``test_framework``
     - ``code``/``code_handwritten`` only, alongside a ``tests``
       block: how it's interpreted. Defaults per ``language``
       (``script`` for python, ``plain-main`` for java) -- see
       :ref:`code-testing`.
   * - ``choices``
     - ``mc`` only: a ``-`` list of the options (at most 26), shown
       as a, b, c...
   * - ``answer``
     - ``mc``: the correct letter. ``short``: one or more accepted answers.
   * - ``rubric``
     - ``handwritten``: a ``-`` list of criteria shown to the student.
   * - ``self_grade``
     - ``handwritten``: ``true`` lets the student grade their own work.

A multi-value key can be written either way in the same file. Here
``requires`` is comma-separated, and ``answer`` is a ``-`` list because
one of its entries contains a comma:

.. code-block:: text

   ---
   id: py.freezing_point
   type: short
   title: Freezing point of water
   teaches: numeric_types
   requires: conditionals, loops
   answer:
     - 0
     - zero, approximately
   ---
   What temperature, in Celsius, does water freeze at?

A key may contain letters, digits, ``_``, ``.`` and ``-``. Writing a key
outside that set, or a line that isn't ``key: value`` or an indented
``- item``, is a malformed front matter line. A question file's own
filename, by contrast, has no character restriction at all: pblearn takes
the id from the front matter, never from the filename (see
:ref:`naming-conventions`).

Question types
--------------

``mc`` (multiple choice)
   Needs ``choices`` (at most 26 entries -- one per letter, ``a``
   through ``z``) and a one-letter ``answer``. By default, options
   are presented in the order written -- the letter a choice is
   lettered with (``a``, ``b``, ``c``, ...) is simply its position in
   the ``choices`` list, so changing that order changes which letter
   is correct. The home-wide ``mc.randomize_choices`` setting instead
   reshuffles the choices (and recomputes which letter is then
   correct) every time the question is shown, without changing the
   question file itself; ``answer`` always names the letter for the
   order as written here. See :doc:`../practice`'s "Randomized
   multiple-choice order" section.

   Each entry of ``choices`` must fit on one line -- front matter
   isn't YAML, so a ``-`` list item can't span multiple lines. If the
   correct answer is inherently multi-line (e.g. a printed 2-D
   array), use a ``code`` question with an ``expected`` block
   instead, not ``mc``.

``short`` (short answer)
   Needs ``answer``. Matching ignores case and extra whitespace. An answer
   starting with ``re:`` is a regular expression that must match the whole
   response.

.. _math-expr:

``math_expr`` (math expression/equation)
   Needs ``answer`` -- one or more acceptable canonical answers, in
   either plain calculator-ish syntax (``2x + 4``, ``x^2``,
   ``sqrt(x)``) or real LaTeX (``\frac{1}{2}x``). Unlike ``short``,
   matching is by *symbolic equivalence*, not string comparison: a
   student's ``2*(x+2)`` matches a canonical ``2x+4`` even though
   neither string looks like the other. More than one entry means
   more than one *non-equivalent* correct answer (e.g. "give a root
   of x^2-5x+6=0": ``2`` or ``3``) -- a match against any one entry
   counts as correct, not all of them.

   The student types into the same single-line box ``short`` uses, in
   either syntax -- no per-question flag needed. Grading tries
   sympy's own syntax first, then falls back to LaTeX; a canonical
   or student answer written as an equation (``2x + 3 = 9``) is
   matched by comparing solution sets, so a bare value (``3``) or an
   equation restating the same solution (``x = 3``) both match it.

   Grading runs sympy in an **isolated subprocess**, through the same
   interpreter-resolution precedence ``code`` questions use (see
   :ref:`grading-toolchain` below) -- not a stylistic choice, but a
   direct response to a real finding: parsing untrusted text with
   sympy's parser is not safely sandboxable in the same process that
   serves the GUI and holds the student's progress file. Like
   ``code``, this is process isolation for reliability, **not** a
   security sandbox -- see ``wiki/decisions/math-expression-grading.md``
   in the project repository for the full finding and reasoning
   (project wiki, not part of these published docs, but linked here
   since it's load-bearing for how this type is graded).

   Needs ``sympy`` installed in whichever interpreter grading
   resolves to (``antlr4-python3-runtime==4.10``, an exact pin, too,
   for the LaTeX fallback) -- see :ref:`grading-toolchain` in
   :doc:`../installation`. If sympy isn't available there, the
   question shows a clear message and **no attempt is recorded**,
   the same environment-problem handling ``code``'s missing-JDK case
   already gets.

   .. note::

      Checking is by equivalence only, not by *form* -- a "factor
      this" question would currently accept a correct-but-unfactored
      answer. There's no structural (e.g. "must be a product of
      linear factors") check yet; write form-sensitive questions as
      ``short`` with a regex, or ``code``, until one exists.

.. _code-languages:

``code``
   The student edits a file in the question's ``language`` (``python``
   by default; see below). Grading needs at least one of these
   fenced blocks — both are checked if both are given, a failing
   ``tests`` always reported before ``expected`` is even checked:

   * ``tests``: checks the submission beyond just its printed output
     -- see :ref:`code-testing` for how, with examples, since it
     differs by language.
   * ``expected``: the exact output the program must print.

   Optional blocks: ``starter`` (initial file contents) and ``stdin`` (text
   fed to the program's standard input).

   ``language: java``: the student's ``starter``/``solution`` is
   compiled then run (``javac``/``java``), so grading needs a JDK
   installed. The submitted source's top-level public class must be
   named ``Main``; Java itself requires the file name to match the
   class name, so pblearn always writes it to a file named
   ``Main.java`` regardless of what the student names their class —
   naming it something else is simply a compile error, reported the
   same way any other compile error is. A compile error is its own
   feedback category, distinct from a runtime failure: practice mode
   shows the compiler's own message (there's no short "exception
   class name" to extract from a compile error the way a runtime
   traceback has one — see :ref:`practice-mode`). If ``javac``/
   ``java`` aren't installed, the question shows a clear message and
   **no attempt is recorded** — a missing JDK is an environment
   problem, not a wrong answer.

   There is **no equivalent check for a missing third-party Java
   library** (a ``.jar``, or compiled ``.class`` files, that a
   question's own code needs beyond the JDK's own standard library)
   — only the JDK itself is checked for, the way described just
   above. If a ``language: java`` question needs something like
   that, it must already be on the classpath via
   ``grading.java.extra_path`` in ``.pblearnrc`` (a directory of
   ``.jar``/``.class`` files — see :ref:`grading-toolchain` in
   :doc:`../installation` for the exact setting) *before* anyone ever
   attempts the question; if it genuinely isn't there, the compiler
   or the JVM reports it the ordinary way (a compile error naming
   the missing class, or a runtime ``ClassNotFoundException``),
   graded exactly like any other bug in the submission — with no
   special message pointing out that it's a missing dependency
   rather than a real mistake, unlike the ``python`` case below.

   ``language: python`` (the default) questions get one more check,
   the same "environment problem, not a wrong answer" treatment:
   before a student's submission is even run, pblearn statically
   scans the question's own ``solution`` block for ``import``
   statements and checks whether each one is actually importable in
   the interpreter that grades this question. If one isn't, **no
   attempt is recorded**, and the message says the pblearn conda
   environment is missing that package and to add it with ``conda
   install``/``pip install`` — see :ref:`conda-env-info` in
   :doc:`../installation` for how to find that environment's own name
   and location. This only ever inspects ``solution``, since that's
   the question author's own reference code, not anything the
   student submitted.

   Separately, if the *student's own* submission fails because of an
   unresolvable import (rather than the reference solution), the
   attempt is still graded the ordinary wrong way — a package that's
   genuinely missing from this environment and a name the student
   simply made up produce the exact same error, and pblearn has no
   way to tell those apart. The feedback does get one extra, fixed
   sentence added either way ("Your answer is trying to use a module
   that is not installed."), shown regardless of :ref:`practice mode
   <practice-mode>`, since naming *that* an import failed isn't a
   hint about the solution — it's exactly what the student's own
   ``import`` line already said.

   *Which* interpreter/compiler actually grades a question (and what
   it can additionally import beyond its own standard library) is
   configurable, and differs between a packaged binary and running
   from source — see :ref:`grading-toolchain` in :doc:`../installation`
   for the full precedence.

``handwritten``
   No auto-grading. An optional ``solution`` block is shown after submission
   when ``self_grade`` is true.

   .. note::

      Not yet fully supported when the student and the instructor
      don't share a data directory (the same machine, or a shared/
      network drive): ``pblearn review`` only works against the
      submitting student's own ``progress.json``, and pblearn has no
      networking of its own to get a verdict back to a remote
      student. See :doc:`../practice`'s "Handwritten work" section.

``code_handwritten``
   The student submits a photo of handwritten code instead of typing it
   from scratch: it's OCR'd into the same editor a ``code`` question
   uses, where they can fix OCR mistakes before running it. Needs at
   least one of a ``tests`` or ``expected`` block, exactly like
   ``code`` (both checked if both are given) — there's no
   ``starter`` block, since the OCR'd handwriting is the starting point
   instead. The edited code must stay at least 80% similar (by text
   content, not exact bytes) to what was actually handwritten, or the
   attempt is rejected before grading and nothing is recorded — this
   stops a token handwritten submission followed by writing the real
   answer directly in the editor. See :ref:`handwritten-code` for how a
   student actually submits one, from either interface.

.. _code-testing:

Code testing
------------

A ``tests`` block checks a ``code``/``code_handwritten`` submission
beyond just its printed output -- how depends on ``test_framework``,
which defaults per ``language`` (``test_framework: script`` for
python, ``test_framework: plain-main`` for java): ``script`` and
``plain-main`` are each a literal, registered ``test_framework``
value, not a description of a general style, which is why they're
typeset as code throughout this page.

``test_framework: script`` (python's default, and only framework
today): the block is Python, appended directly after the student's
code and run as one script.

.. code-block:: text

   ```starter
   def total(nums):
       pass
   ```

   ```tests
   assert total([]) == 0
   assert total([1, 2, 3]) == 6
   ```

The student's own code runs first, then the ``tests`` block's
``assert`` statements, in the same process -- so they can reference
any name (a function, a variable) the student's own code defined at
the top level. The whole thing is one ``python -I`` run: if it exits
without an error, ``tests`` passed. If an ``expected`` block is also
given, it's checked against that same run's stdout, since a passing
``assert`` prints nothing of its own.

``test_framework: plain-main`` (java's default): the block is Java,
auto-wrapped into a generated ``Tests`` class's ``main()`` method and
compiled *alongside* the student's ``Main.java`` -- not appended into
it.

.. code-block:: text

   ```starter
   public class Main {
       public static int sum(int[] nums) {
           // your code here
           return 0;
       }
   }
   ```

   ```tests
   assert Main.sum(new int[] {1, 2, 3}) == 6;
   assert Main.sum(new int[] {}) == 0;
   ```

This runs as `javac Main.java Tests.java` then `java -ea -cp <dir>
Tests` -- a **separate** program from the student's own ``Main``, so
unlike python's ``script`` framework it cannot see any of ``Main``'s
local variables, only its ``public static`` methods (``Main.sum``
above). A java question using ``tests`` therefore needs ``Main`` to
expose a named method for the tests to call, rather than only
printing from ``main()`` the way an ``expected``-only question can.
``-ea`` is what makes a bare ``assert`` statement actually throw on
failure -- Java disables ``assert`` by default, so without it every
``tests`` block would silently "pass" regardless of content. Don't
name your own class ``Tests`` -- that name is reserved for the
generated harness. If an ``expected`` block is also given, it's
checked from a **second, separate** run of ``Main`` itself (compiled
and run exactly as an ``expected``-only question would be) -- the
``Tests`` run never touches ``Main``'s own stdout, since it isn't
the thing printing it.

Either way, a failing ``tests`` block is always reported before
``expected`` is even checked.

Fenced blocks
-------------

A fenced block's tag -- the word right after its own opening three
backticks (for example, ``tests`` names a ``tests`` block) -- is
either one of eight reserved names, or anything else, including no
tag at all. The two kinds behave completely differently:

``starter``, ``tests``, ``solution``, ``expected``, ``stdin``, ``learn_more``, ``learn_more_correct``, ``learn_more_incorrect`` (reserved)
   Removed from the prompt and stored on the question instead --
   never shown to the student as part of the prompt text itself.
   These eight are the only tags pblearn ever treats specially; see
   :ref:`the code-type section above <code-languages>` and
   :ref:`code-testing` for what each of the first five does for a
   ``code``/``code_handwritten`` question, and :doc:`../practice`'s
   "Learn more" section for the last three.

Anything else, tagged or untagged (not reserved)
   Left completely untouched: the fence stays in the prompt body,
   exactly as written, and is shown to the student as an ordinary
   part of the question. A plain syntax-highlighting language name
   such as python or java has no special meaning to pblearn at all --
   an untagged fence (no word after the opening backticks) is treated
   exactly the same way, just with nothing to discard.

   A tagged example, alongside two reserved blocks (``starter``,
   ``tests``) for contrast:

   .. code-block:: text

      ---
      id: py.loops
      type: code
      title: Loops
      teaches: loops
      requires: conditionals
      ---
      Here's `total` called on a short list:

      ```python
      total([1, 2, 3])  # 6
      ```

      Define `total(nums)` returning the sum of a list of numbers using a loop.

      ```starter
      def total(nums):
          pass
      ```

      ```tests
      assert total([]) == 0
      assert total([1, 2, 3]) == 6
      ```

   The ``python`` fence above isn't a reserved name -- it could just
   as well be ``java``, ``text``, or any other word, or left out
   entirely. ``starter``/``tests``, by contrast, *are* reserved, so
   they're removed from the prompt and stored on the question instead.

   An **untagged** example -- no word at all after the opening
   backticks, common for an ``mc``/``short`` question showing a
   snippet to read rather than run:

   .. code-block:: text

      ---
      id: py.while_trace
      type: mc
      title: Predicting the output of a while loop using continue
      teaches: control_flow
      choices:
        - 8
        - 10
      answer: a
      ---
      Without running any code, what does the following program print?

      ```
      count = 0
      total = 0
      while count < 4:
          count += 1
          if count == 2:
              continue
          total += count
      print(total)
      ```

   Same rule as the tagged case: this fence has no reserved name
   (here, no name at all), so it stays in the prompt untouched.

   How a kept fence actually looks to the student, tagged or
   untagged, differs by interface. The CLI (``pblearn practice``/
   ``show``) prints the prompt completely raw -- the backtick fence
   is shown as literal characters, with no rendering of any kind. The
   GUI renders a multi-line fence as a proper, unflattened code
   block, the fence markers and any tag removed from the display.

.. warning::

   Code answers run in a separate Python process with a 5 second time limit
   (``language: java`` instead compiles and runs with the JDK, under its own,
   longer timeouts), but **neither is a security sandbox**. Only load
   modules you trust, and only load question content you trust.
