pblearn
=======

Version |release|.

pblearn is a local (non-web) tool for proficiency-based, or mastery-based,
learning, used from the command line or a desktop GUI
(``python3 -m pblearn gui``, see :doc:`gui`). Students work auto-graded
and handwritten exercises, and move on only after they have shown
mastery of the prerequisites.

The program asks questions which each have a globally unique **id**. The
questions can also *teach* one or more **concepts**, such as ``loops``
or ``output``. A **module** is a directory of questions. A goal may name
any of the three; naming a concept or a module expands to every question
that belongs to it.

Two aspects set this program apart:

* Teachers can require **handwritten work**, which the student submits as a
  photo — for now, only JPEG and PNG files are supported.
* pblearn **builds the tree of prerequisites automatically** from whatever
  question modules are loaded, so learning resources from different sources
  can be combined.

pblearn's core (everything except the GUI) is written in Python 3.8+ using
only the standard library; the GUI adds ``pywebview`` for the window
itself and, for ``code_handwritten`` questions specifically, ``pytesseract``
and Tesseract OCR. A teacher can also mint password-locked, GUI-only
clones of a plan for students (see :doc:`locked-clones`), which needs
``cryptography``, and ``qrcode``/``Pillow`` for its certificates;
batch-verifying several certificates from the GUI and exporting the
results as a spreadsheet needs ``openpyxl`` on top of that — again,
nothing ordinary pblearn use requires. The whole project is released
under the BSD 3-Clause license.

Data lives in ``~/.pblearn`` (override with ``--home`` or
``$PBLEARN_HOME``). Set ``$EDITOR`` for code questions.

Docs: ``cd docs && make html``, then open
``docs/_build/html/index.html``.

Run tests: ``python3 -m unittest discover -s tests``

.. toctree::
   :maxdepth: 2
   :caption: Contents

   quickstart
   gui
   practice
   goals
   plans
   questions/index
   locked-clones
   architecture
   api
   credits
   additional_reasoning
