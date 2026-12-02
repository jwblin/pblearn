.. _inspecting-questions:

Listing questions
=================

``pblearn questions`` lists the questions of every installed module (the
bundled ones, and any others found in the places described in
:ref:`module-search-paths`), so you can see which ids and concepts are
available when choosing goals or writing ``requires`` lines.

.. code-block:: console

   $ python3 -m pblearn questions
   ID               TYPE         MODULE          TEACHES       REQUIRES
   py.conditionals  code         intro_python    conditionals  types
   py.print         code         intro_python    output        -
   py.variables     code         intro_python    variables     2 of output
   trace.exam       handwritten  trace_practice  -             trace.loop
   ...

   11 question(s).

Options:

``--module NAME``
   Only questions from that module.

``--type TYPE``
   Only questions of one type: ``mc``, ``short``, ``code``,
   ``handwritten`` or ``code_handwritten``.

``--sort KEY``
   Sort by a front matter entry instead of module load order. ``KEY`` is
   ``teaches`` or ``requires``. Values are compared as text without regard to
   case, questions that list several values are ordered by them joined
   together, and ties are ordered by id.

   ``--sort teaches`` groups the questions that assess the same concept, which
   is handy when choosing a pool for ``N of name``. Questions that teach
   nothing come last:

   .. code-block:: console

      $ python3 -m pblearn questions --sort teaches
      ID               TYPE         MODULE          TEACHES       REQUIRES
      py.conditionals  code         intro_python    conditionals  types
      py.functions     short        intro_python    functions     loops
      py.input         code         intro_python    input         variables
      py.loops         code         intro_python    loops         conditionals
      py.print         code         intro_python    output        -
      py.print2        code         intro_python    output        -
      py.print3        code         intro_python    output        -
      ...
      trace.exam       handwritten  trace_practice  -             trace.loop
      trace.loop       handwritten  trace_practice  -             functions

   ``--sort requires`` groups the questions that share prerequisites. Questions
   with no requirements come first, since they are the starting points, and a
   requirement such as ``2 of output`` is compared as written, so it sorts
   among the entries that begin with a digit:

   .. code-block:: console

      $ python3 -m pblearn questions --sort requires
      ID               TYPE         MODULE          TEACHES       REQUIRES
      py.print         code         intro_python    output        -
      py.print2        code         intro_python    output        -
      py.print3        code         intro_python    output        -
      py.variables     code         intro_python    variables     2 of output
      py.loops         code         intro_python    loops         conditionals
      ...
      py.types         mc           intro_python    types         variables

``--full``
   Print every front matter entry of each question, exactly as it is written
   in the question file, instead of the table. Entries a file leaves out are
   not shown, so this also reveals which questions rely on defaults such as
   ``mastery``.

.. code-block:: console

   $ python3 -m pblearn questions --type mc --full
   py.types  (module: intro_python)
     id: py.types
     type: mc
     title: Data types
     teaches: types
     requires: variables
     choices: int, float, str, bool
     answer: b

   1 question(s).

The filters, ``--sort`` and ``--full`` combine, and ``--module`` with an
unknown module name is an error.
List entries such as ``choices`` are shown separated by commas.
