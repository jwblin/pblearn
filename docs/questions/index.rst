Questions and modules
======================

Questions are the building blocks that goals and plans are made of. A
**module** is a directory holding a set of questions plus a small
``module.json`` file naming and licensing them, and it is how questions are
packaged for installing, sharing and combining from different sources. This
section covers how a question is written, how to see which questions and
modules are installed, and how to write, scaffold and combine modules of
your own.

.. toctree::
   :maxdepth: 1

   format
   listing
   editing
   modules

:doc:`format`
   The question file format: front matter entries, question types and the
   fenced blocks used for starter code, tests and solutions.

:doc:`listing`
   The ``pblearn questions`` command: list every installed question, filter
   it, sort it, and print its raw front matter entries.

:doc:`editing`
   Creating, copying, moving and removing individual question files with
   ``pblearn questions new|copy|move|remove``.

:doc:`modules`
   Writing question modules, where pblearn looks for them, scaffolding and
   deleting one with ``pblearn modules``, and combining modules from
   different sources.
