Using the GUI
==============

pblearn can be used from a desktop window instead of the command
line:

.. code-block:: console

   $ python3 -m pblearn gui

This needs ``pywebview`` installed (``code_handwritten`` questions
specifically also need ``paddleocr`` and ``paddlepaddle``; see
:doc:`index`). There is a second way to start the same program,
``python3 -m pblearn.gui`` — note the ``.`` in place of the space.
This runs the GUI's own module directly, bypassing the ``pblearn``
command's argument parsing entirely, rather than going through it as
the ``gui`` subcommand the way every example on this page does. The
two start exactly the same window and take exactly the same options
below; which one you use doesn't matter. The rest of this page uses
``python3 -m pblearn gui`` throughout.

.. note::

   If you're opening a password-locked clone (see
   :doc:`locked-clones`), some additional considerations apply on
   top of everything below — a password gate before anything else,
   several controls described on this page that don't appear at
   all, and a "Certificate" button that does. See
   :doc:`locked-clones` for those.

Options
-------

Options specific to ``gui`` go *after* it; options shared with every
other ``pblearn`` command (``--home``, below) go *before* it, exactly
as for any other subcommand:

.. code-block:: console

   $ python3 -m pblearn --home DIR gui --debug

``--home DIR``
   Data directory — same meaning and default as the CLI's ``--home``
   (:doc:`quickstart`).

``--debug``
   Opens the window's devtools, for troubleshooting.

Environment variables
~~~~~~~~~~~~~~~~~~~~~~

``$PBLEARN_HOME`` works the same as ``--home`` and is read the same
way (:doc:`quickstart`).

``$PBLEARN_MODULE_PATH`` and ``$PBLEARN_ONLY_MODULES`` (extra module
directories, and loading only certain modules —
:ref:`module-search-paths`/:ref:`loading-only-certain-modules`) also
apply to the GUI, but **only as environment variables** — the CLI's own
``--modules``/``--only-modules`` flags are *not* forwarded to ``gui``
even though they're given on the same command line, since the
Settings panel inside the window already covers the same ground
(module search directories, and whether to include the bundled ones)
per data directory, with no relaunch needed:

.. code-block:: console

   $ export PBLEARN_MODULE_PATH=/path/to/extra/module
   $ export PBLEARN_ONLY_MODULES=that_module_name
   $ python3 -m pblearn gui

Watch out for one thing when you change *which* modules are loaded
for a data directory you've already used before: a goal saved under
the old module set can stop resolving under the new one, and the
window will fail to open with an error like ``unknown question,
module or concept: '...'``. Either clear the stale goal first
(``python3 -m pblearn --home DIR goal clear``, which doesn't need the
modules to resolve), or use a fresh ``--home``/``$PBLEARN_HOME``
whenever you deliberately change which modules are loaded, so an old
goal can never go stale against a new module set.

If the window fails to open, crashes, or draws as a blank/broken area
on Linux, it's almost always a graphics-driver problem with
``pywebview``'s underlying browser engine, not a pblearn issue —
setting these before launching forces software rendering instead of
the (broken, on some machines) hardware path:

.. code-block:: console

   $ export QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-software-rasterizer --no-sandbox"
   $ export QT_OPENGL=software
   $ export QT_QUICK_BACKEND=software
   $ python3 -m pblearn gui

These three are specific to whatever's actually broken on a given
machine's graphics drivers; try without them first, and only add them
if the window won't start.

The GUI's stderr — pywebview's own startup noise, graphics-driver
warnings, and any uncaught Python traceback — is redirected to
``gui.log`` in the data directory rather than the terminal, so there's
somewhere for it to go once pblearn is packaged as a binary with no
terminal at all. It's overwritten fresh each launch; if the window
won't start or behaves oddly, check there first.

What the window shows
-----------------------

The window is a 2×2 grid of four independently scrolling panes —
Question, Answer, Plan, and Feedback & Output. Each pane's own header
(a title, a toolbar, or both) stays pinned at the top of that pane
while the rest of its content scrolls underneath, so you don't lose
track of which pane you're in, or lose access to a pane's own buttons,
while scrolled partway down a long one.

* **Question** — the current question's title and prompt. pblearn's
  own ``$$...$$``/``$...$`` math notation is rendered with KaTeX.
  Text wrapped in backticks (`` `code` `` or `` ``code`` `` — either
  one or two, matched on both sides) renders as inline code; nothing
  else in the prompt is treated as Markdown, since a prompt is meant
  to be a paragraph of prose with inline code/math, not a structured
  document. The CLI shows a prompt's raw text as typed, backticks and
  all, with no rendering either way.
* **Answer** — a code editor, a list of lettered choices, or a short
  text field, depending on the question's type. For
  ``code_handwritten`` questions, an "Upload handwritten" button
  replaces typing from scratch; see :ref:`handwritten-code`.
* **Plan** — a drill-down concept tree, not a flat question list; see
  `The Plan pane's concept tree`_ below, and :ref:`gui-plan-pane-buttons`
  for what each button in its header does. It can be collapsed to let
  the Question pane use the full width. "Change plan…" in its header
  opens the goal/plan dialog described next.
* **Feedback & Output** — the result of your last submission, and
  either "Next question" or "Try again" to continue. "Next question"
  appears once you've actually mastered the question, or (see
  :doc:`practice`) a correct-but-not-yet-mastered answer finds
  something else in your plan worth doing first — you'll come back
  to this question's next attempt once nothing else is available.
  "Try again" appears for an incorrect answer, or a correct one with
  nothing else available yet; your answer is left as you entered it,
  not reset.

.. _gui-plan-pane-buttons:

The Plan pane's buttons
-------------------------

.. image:: _static/plan-pane-header.png
   :alt: The Plan pane's header, left to right: "Plan", then Change
         plan, a divider, Expand/Collapse all, the direction toggle,
         a second divider, Jump to current question, the Concept
         search box, and Close.
   :width: 500px

Left to right, grouped by *scope*: "Change plan…" sits alone first,
behind its own thin divider, since it's the only one of these that
switches to a *different* plan; everything after that divider acts on
the plan already open. Every button here is icon-only, with a
tooltip that appears on hover naming what it does.

|icon-change-plan| **Change plan…** opens the goal/plan dialog; see
`Setting goals and plans`_ below.

|icon-expand-collapse| **Expand/Collapse all** opens or closes every
concept in the tree at once — see `The Plan pane's concept tree`_
below for exactly how this interacts with a concept you've opened or
closed by hand.

|icon-direction| **Direction** flips which end of the tree sits at
the top, your goal or your most foundational concept — see
`The Plan pane's concept tree`_ below for what each ordering looks
like.

|icon-jump-current| **Jump to current question** opens and scrolls to
whichever question you're currently working on. Greyed out whenever
there's no current question to jump to.

|icon-concept-search| **Concept search** finds a concept by name
anywhere in the tree, with autocomplete suggestions as you type — see
`The Plan pane's concept tree`_ below for the full behavior.

|icon-close| **Close** collapses the whole Plan pane, letting the
Question pane use the full width; a dashed "Show plan" button takes
its place to bring it back.

.. |icon-change-plan| image:: _static/plan-btn-change-plan.png
   :width: 26px
.. |icon-expand-collapse| image:: _static/plan-btn-expand-collapse.png
   :width: 26px
.. |icon-direction| image:: _static/plan-btn-direction.png
   :width: 26px
.. |icon-jump-current| image:: _static/plan-btn-jump-current.png
   :width: 26px
.. |icon-concept-search| image:: _static/plan-concept-search.png
   :width: 68px
.. |icon-close| image:: _static/plan-btn-close.png
   :width: 26px

The Plan pane's concept tree
-----------------------------

The Plan pane shows your plan as a tree of **concepts**, with the
questions for each concept nested underneath it. The tree starts
fully collapsed every time a plan is first shown (a new goal added,
or the app just launched); click the small arrow to the left of a
concept's name to open or close it, or use Expand/Collapse all
(:ref:`gui-plan-pane-buttons` above) to do the same for every concept
at once. A concept you've opened or closed by hand stays open — and
visible, automatically opening whichever concepts now sit above it,
since the direction toggle reorganizes the tree into genuinely
different ancestors each way — across any refresh, until you change
it again or collapse everything, and a full collapse itself stays in
effect across a refresh too.

By default the tree is rooted at your goal: it sits at the top with
no indent, and each prerequisite is nested one level deeper the more
basic it is, ending with the most foundational concept furthest down
and most indented. The direction button flips this: clicking it
re-roots the same tree at its most basic concept instead — the same
indentation convention, just upside down, with the most foundational
concept at the top, flush left, and each more advanced concept nested
deeper below it. This is the same shape as a curriculum's own
concept-tree outline, read top to bottom in the order you'd actually
learn it, rather than backwards from the goal. A concept that feeds
more than one later concept is shown in full the first time and as a
short "(shown above)" line everywhere else, the same convention
already used for a concept reached twice on the goal-rooted side.
Click a "(shown above)" line to jump straight to where it's actually
shown — the tree starts fully collapsed, so that real occurrence can
be several levels deep under an unrelated-looking branch with nothing
nearby to click otherwise. Clicking the direction button again
returns to the default.

Jump to current question — since the tree no longer opens there
automatically, this is the one-click way back to it: it opens the
current question's concept and every concept above it, and scrolls to
and briefly highlights the question's own row specifically.

Type a concept's name into the Concept search box and press Enter, or
click the magnifying-glass icon inside the box itself, to find that
concept wherever it sits in the tree: it opens (showing its own
questions), every concept above it opens too, and it's scrolled into
view and briefly highlighted so it's easy to spot. A dropdown of
matching suggestions appears as you type (every concept in your
current plan if the box is empty) — use the ↑/↓ arrow keys to move
through it, or click a suggestion directly, and either one jumps
immediately, with no extra Enter or click needed afterward. An
unrecognized typed name shows an inline error instead. Either jump's
own expand sticks around just like opening a concept by hand would —
it survives picking a different question to work on next, and is
only cleared by a full collapse — only the scroll-to and brief
highlight are one-time.

Every row has a small mark on its left showing progress, in the same
mastered/awaiting-review/neither sense used throughout pblearn
(:doc:`plans`) — a green circle for a concept, a star for a question:

* A **concept's** circle fills in green like a pie chart, in
  proportion to how many of its own questions are mastered. The
  number in brackets to the right of a concept's name (for example
  ``[2/3]``) gives the same information as plain numbers: how many
  of that concept's questions you've mastered, out of how many it
  has. Whenever a concept has more than one question teaching it,
  that number is also a button: click it to set how many of them
  you personally need to master, whether or not it's already sized
  that way by content. The number may be lower than how many
  questions actually teach that concept — the edit control shows
  the true total (for example "of 3 available") and won't accept
  more than that for a single concept. This is the same thing the
  CLI's ``pool`` command does (:ref:`resizing-a-pool`) — setting a
  number here persists exactly like any other goal change, no
  separate step to save it.

  The bracket's denominator is how many of that concept's questions
  are anywhere in the *current plan* — not necessarily how many any
  one requirement of it actually needs. The two usually match (a
  bare ``2 of output`` goal pulls in exactly 2 providers, so the
  bracket reads ``[2/2]`` once both are mastered), but they can
  diverge whenever a sibling provider is *also* independently part
  of the plan for an unrelated reason — most commonly, a goal naming
  a whole module, which (see :ref:`pool-selection`) adds every one of
  its questions as its own goal. ``output`` has three questions
  (``py.print``, ``py.print2``, ``py.print3``); with ``intro_python``
  itself as the goal, all three show up under ``output`` (``[.../3]``),
  even though ``py.variables``'s own requirement is only ``2 of
  output`` and correctly unlocks the moment any two of the three are
  mastered — the concept's own pie/bracket can still read less than
  fully solid at that point, since it's counting all three, not just
  the two ``py.variables`` needed. A concept node reading less than
  100% doesn't mean something further up the tree is still locked;
  check that question's own mark, not the concept row beneath it. See
  :ref:`concept-mastery-vs-unlocking` for the general rule this
  follows from.

  The "and prerequisites" checkbox *adds* every prerequisite concept
  beneath the one you clicked to the same change — the concept you
  clicked is always set to the number you entered, checkbox or not;
  checking it additionally applies that same number to everything
  beneath it, not only prerequisites already sized that way — turning
  a plain prerequisite into a pool, not just resizing an existing
  one. Since one N rarely fits every concept's own total exactly,
  each one (the one you clicked included) is capped at however many
  questions it actually has rather than rejected — a prerequisite
  with only one question is left alone, since there's nothing to
  pick among, but the concept you clicked is still set as long as it
  has more than one. If nothing beneath the concept you clicked has
  more than one question at all, checking it changes nothing about
  the result -- clicking Set still just sets the concept you clicked,
  same as if the box had been left unchecked.
* A **question's** mark is a star: solid yellow once mastered, a
  dashed outline while a handwritten submission is awaiting
  instructor review, and a plain outline (unfilled) otherwise.
* Whichever question you're currently working on is highlighted with
  a tinted background and bolder text, in both the Question pane and
  its row here in the tree.

Click any question to switch straight to it — the same guard against
losing an unsubmitted answer that changing goals or plans already has
applies here too. Not every question is clickable, though: a question
you've already mastered is always clickable, so you can go back and
review it any time. A question you haven't reached yet is shown —
so you can see what's ahead — but greyed out and un-clickable until
its prerequisites are actually met. Retrying and failing a question
you'd already mastered only un-masters *that* question; anything
else you'd already mastered, even something built on top of it,
stays mastered and stays clickable.

Occasionally the same concept is needed in two different places in
your plan (for example, two separate goals that both build on it).
The second time it would appear, it's shown as a short
"(shown above)" line instead of repeating everything underneath it
a second time — scroll up to the first, fully-expanded copy to see
its questions.

Keyboard navigation
~~~~~~~~~~~~~~~~~~~~

Once a row in the tree has focus — click one, or arrive via Tab,
"Jump to current question", or the Concept search box — the ↑/↓ arrow
keys step to the next or previous row. Stepping onto a question row
switches straight to it, the same as clicking it (including the same
guard against losing an unsubmitted answer); stepping onto a concept
row doesn't switch anything, but still moves there, giving you a way
to mark your place while scanning down a long plan without having to
open or click on anything. This works even through a still-collapsed
concept — landing on one, or stepping past it into one of its own
questions, opens whatever's needed to make the destination visible,
the same as a Jump already does. A concept whose own questions are
all out of reach (not yet unlocked) is still a stop in both
directions rather than being skipped over silently, since there'd
otherwise be nothing there to land on at all.

Setting goals and plans
--------------------------

"Change plan…" in the Plan pane header opens a dialog with everything
:doc:`goals` and :doc:`plans` describe for the CLI, available without
leaving the window:

* **Current goals** — add one (a question id, concept, module name, or
  an explicit ``N of concept`` pool goal — the same names
  ``goal add`` (:doc:`goals`) accepts, validated the same way) or remove
  one. Changes here take effect immediately; if a plan is active, they
  save into it automatically, same as the CLI.
* **Saved plans** — "Use" switches to a saved plan; "Delete" removes
  one (asked to confirm first — unlike the CLI, where typing the
  command *is* the confirmation, a click needs its own). Switching
  plans **doesn't close the dialog**, so you can keep editing the
  newly active plan's goals right away; a "Done" button (or the ✕)
  closes it when you're finished.
* **Copy plan** — pick an existing plan from the dropdown and give it
  a new name to save an independent copy of its goals, the same as
  CLI ``plan copy SRC DST`` (:doc:`plans`). The two plans can then be
  edited separately; mastery is unaffected either way, since it's
  tracked per question, not per plan.
* **New plan** — starts a plan with no goals and switches to it. Use
  this, not "Save as…" below, when you already have a plan active and
  want to begin a different one from scratch rather than repurpose
  your current goals.
* **Save current goals as…** — persists whatever's currently set under
  a name.

An action that would silently discard something — overwriting a
different existing plan, or discarding goals that were never
saved — asks for confirmation first rather than doing it quietly,
the same two guards :doc:`plans` describes for the CLI's own
``--force`` flag.

Everything here — mastery, question types, pool selection, struggling
questions — works exactly like the CLI, since both are driven by the
same underlying library and progress file; see :doc:`practice` for how
any of it actually works.

The rail
--------

The rail along the left edge (collapsible via the hamburger icon at
its top) always shows, top to bottom: **Mint** and **Open Clone**
(ordinary homes only — hidden for a locked clone, the opposite of
Certificate below), **Certificate** (locked clones only, and not a
``--no-password`` one — see :doc:`locked-clones` — hidden
otherwise), **Verify**, **About**, **Help**, **Settings**,
**Exit**. Mint, Open Clone, Certificate and Verify are described in
their own sections below (and "Generating a certificate" in
:doc:`locked-clones` for Certificate); About shows pblearn's
version, credits and license, plus the conda environment this
process is running in (name and full path), or "Not running inside
a conda environment" otherwise -- see :ref:`conda-env-info` in
:doc:`installation` for why you'd need that; Help opens this publicly hosted
documentation site (``https://jwblin.github.io/pblearn/``) in your
default browser — needs internet access, since nothing is bundled
or built locally for this; if it can't be reached, a dialog says so
instead of opening a browser window to a generic connection error.

.. _gui-minting-clones:

Minting clones
---------------

The rail's "Mint" button builds password-locked clone bundles of
your current session, exactly as it stands right now — the same as
``pblearn mint --plan active`` (see :doc:`locked-clones`), from
inside the window, no CLI needed. It isn't shown at all for a
locked clone, since minting is something you do *from* your own
plan, not from inside an already-minted one.

* **Output directory** — "Choose output directory…" picks where the
  clone bundles (and the roster file) are created, the same as
  ``--out DIR``.
* **Number of clones** and **Also zip each bundle** — the same as
  ``--count N`` and ``--zip``.
* **Passwords** — optional; "Choose passwords file…" picks a text
  file of one password per line, used in order instead of generating
  random ones, the same as ``--passwords-file``. Leave it unset for
  random passwords (the default).
* **No password** — the same as ``--no-password`` (see
  :ref:`no-password-clones` in :doc:`locked-clones`): mints with no
  password at all, for one bundle to be copied and handed to any
  number of students, and disables the passwords-file picker above
  (the two are mutually exclusive) along with certificate generation
  for the resulting bundle(s). "Number of clones" is pinned to ``1``
  and greyed out while this is checked — a no-password bundle is
  meant to be copied as many times as needed outside pblearn, not
  minted several times over, so there's only ever one to make.

Clicking "Mint clones" creates that many bundles and shows each
one's clone id and password right there in the window — you need to
actually see and record these, the same reason the CLI prints them
rather than just reporting a count — plus where the roster file
landed (always ``pblearn-roster.json`` inside the chosen output
directory, regardless of whatever folder the GUI itself happened to
be started from). A no-password bundle shows "(no password)" in
place of one. "Download as text…" saves that same list to a file,
the same convenience :ref:`gui-verifying-a-certificate` below
already has for its own results.

Not yet available from the GUI: minting from a specific *saved*
plan instead of your current session, merging into an existing
roster elsewhere, and a standalone ``--no-certificate`` independent
of "No password" above (regular per-student passwords, but no
certificate) — these remain CLI-only for now.

Opening a clone
-----------------

The rail's "Open Clone" button is how a student opens a locked clone
with no CLI involved at all — see :doc:`locked-clones`'s "Using a
clone (student side)" for the full walkthrough. Clicking it opens a
folder picker; after confirming the picked folder, the window
reloads into that clone's own password gate (or straight into
practice, for a ``--no-password`` clone), exactly as if pblearn had
been launched pointed at it from the start. Like Mint, it isn't
shown at all once already inside a locked clone — a clone can't open
another one, or go back to an ordinary session, without exiting
pblearn and reopening it fresh.

Once inside a locked clone, two other things change alongside Mint
and Open Clone: the Plan pane's "Change plan…" (and the divider next
to it — see :ref:`gui-plan-pane-buttons`) disappears too, since a
clone can't switch to a different plan, and a "Certificate" button
appears on the rail in their place — see "Generating a certificate"
in :doc:`locked-clones` for what it does (hidden instead of shown for
a ``--no-password`` clone, which has no certificate to generate).
Everything else — Verify, About, Help, Settings, Exit, and every
other Plan pane button — stays exactly as it is in an ordinary
session.

.. _gui-verifying-a-certificate:

Verifying a certificate
-------------------------

The rail's "Verify" button checks a mastery certificate's signature
against a roster — the same thing ``pblearn verify`` does (see
:ref:`verifying-a-certificate`), from inside the window, no CLI
needed. Unlike every other rail item, it works regardless of whether
this home is a locked clone or an ordinary one, and regardless of
whether a clone has even been unlocked yet — verifying never reads
or writes anything in *this* window's own data directory, only the
certificate and roster files you pick.

You can check a whole batch of certificates in one pass, not just
one at a time:

* **Certificates to verify** — "Choose certificate file(s)…" opens a
  native file picker (pick more than one certificate PNG at once);
  each one you pick is added to the list below as its own row, with
  its embedded signed text decoded automatically. Or, on the same
  row, paste a certificate's signed text directly into the box below
  instead (for example, after scanning its QR code with a phone, the
  same case ``pblearn verify --envelope`` covers) and click "Add
  pasted certificate below" to add it to the same list and clear the
  box for the next one. Either way, any row can be removed with its
  own ✕ before verifying.
* **Roster** — "Choose roster file…" picks the ``pblearn-roster.json``
  (or wherever ``--roster`` pointed) that ``mint`` produced — one
  roster covers the whole batch, the same way it would for separate
  ``pblearn verify`` runs against the same file.

Clicking "Verify all" checks every certificate in the list against
that roster. With exactly one certificate that verifies
successfully, the full detail shows right there in the window — the
same claim the CLI prints: clone id, plan, signed date, mastered
questions, fully mastered concepts, and any settings the clone was
minted with (see :ref:`verifying-a-certificate` for what each of
those means). With more than one certificate (or a single one that
fails), each gets its own compact line instead — a ✓ with its plan
and mastered count, or a ✗ with the error (a tampered certificate or
the wrong roster, say); a failed certificate still gets its own
line, never silently dropped from the batch, but its full detail
only ever goes into the exported file below, not the on-screen
summary, which doesn't scale to a large batch:

* **"Download as text…"** saves one block per certificate (its label,
  then the same detail ``pblearn verify`` would print, or its error)
  to a plain text file, exactly like the single-certificate download
  before it — plain, selectable text you can also just read on
  screen in the file.
* **"Download as spreadsheet…"** saves a real Excel workbook (needs
  ``openpyxl`` — see :doc:`locked-clones`), one row per certificate,
  each field in its own column: the certificate's file name (or
  "Pasted certificate N"), clone, plan, signed date, how many
  questions were mastered, the mastered questions themselves, the
  fully mastered concepts (as one multi-line cell, indented the same
  way the text version is), and any settings (also one multi-line
  cell). A failed certificate's row still has its file name in the
  first column, with its error in the Clone column and the rest of
  that row left blank.

Settings
--------

The rail's "Settings" button opens a dialog covering everything
``--home``/:ref:`pblearnrc` controls from inside the window, without
needing to relaunch. Every field below is staged locally as you edit
it; nothing takes effect until you click "Apply settings and exit"
at the bottom, which applies everything in the dialog, in its
current state, in one action, then closes it -- except Module search
directories, which applies each change immediately (see below).
Closing the dialog any other way (the ✕) asks for confirmation first
if anything is staged, the same guard used everywhere else a GUI
action could otherwise silently discard something.

* **Data directory** — shows the home directory currently in use.
  "Choose…" opens a native folder picker and stages the chosen path
  (shown in the field next to it); it doesn't switch anything by
  itself.
* **Module search directories** — a list of extra directories to
  search for question modules in (the ``modules.path`` setting
  described below), plus a checkbox for whether to include pblearn's
  own bundled modules at all. Unlike every other section here, a
  change here -- adding or removing a directory, or toggling the
  checkbox -- is saved to the current home's ``.pblearnrc`` and the
  running library reloaded immediately, with no need to click "Apply
  settings and exit"; a failed save (an invalid directory) shows its
  error inline and leaves the control showing its last-good value.
  The "Code questions" and "Question type mix" concept pickers below
  are refreshed right after, so a concept gained or lost by the
  module change is reflected there without reopening the dialog.
* **Mode** — a "Practice Mode" / "Proficiency Mode" toggle for
  ``practice.mode``; see :doc:`practice`'s "Practice Mode" section
  for what each mode means. Selecting Practice Mode greys out the
  "Mastery override" field just below, since it has no effect once
  one correct attempt always masters a question.
* **Mastery & pools** — a number field for ``mastery.override``
  (blank means unset: each question keeps its own mastery value) and
  a checkbox for ``pool.require_full``; see :ref:`question-mastery`
  and :ref:`concept-mastery-vs-unlocking` for what each one does.
* **Multiple-choice order** — a checkbox for
  ``mc.randomize_choices``; see :ref:`mc-randomize` in :doc:`practice`
  for what it does.
* **Learn more** — two checkboxes, one for ``learn_more.on_wrong``
  and one for ``learn_more.on_right``; see :ref:`learn-more` in
  :doc:`practice` for what they do.
* **Code questions** — a list of concepts with a configured
  ``code_handwritten`` count (each shown as "concept: N (of M
  eligible)", or "concept: all (of M eligible)"), removable
  individually. "Add…" picks a concept from a dropdown of every
  concept with at least one eligible ``code`` question (one that
  teaches only that concept), then a single field for a count or the
  literal "all" to stage into the list. "Apply to all current
  unconfigured concepts…" does the same thing for every eligible
  concept that doesn't already have an entry, all at once, with the
  same one-time, current-concepts-only scope "Question type mix"'s
  own button has. If any concept's configured count exceeds how many
  questions were actually eligible, a dialog lists each one that came
  up short, naming what was requested and how many were actually
  available, telling you to return to Settings and fix it. This isn't
  a one-time notice -- it reappears every time you leave the Settings
  dialog (via "Apply settings and exit" *or* the ✕) for as long as
  the shortfall stands, even if you don't touch this section that
  time; see :ref:`handwritten-code`.
* **Minimum handwritten similarity** — a number field (0-100) for
  ``ocr.min_similarity``, in the same "Code questions" section; see
  :ref:`handwritten-similarity` for what it does. 0 (the default)
  accepts anything, including a ``code_handwritten`` submission
  rewritten entirely in the editor.
* **Question type mix** — a list of concepts with a configured
  ``type_mix`` (each shown as "concept: type=weight, ..."), removable
  individually. "Add…" picks a concept from a dropdown of every
  concept with at least one question, then shows one weight field per
  type that concept actually has providers of (each labeled with how
  many it has), to stage into the list. "Apply to all current
  unconfigured concepts…" does the same thing for every concept that
  doesn't already have an entry, all at once -- its weight fields are
  labeled with an aggregate count across just those concepts, since
  there's no single concept's content to scope them to. It's
  disabled once nothing is left unconfigured, and applying it twice
  in a row is a no-op the second time: it never re-touches a concept
  that already has an entry, bulk-applied or not, and a concept added
  later (say, by importing another module) is not automatically
  covered -- the button's own name spells out that it only covers
  concepts that exist *right now*. See :ref:`type-mix`. Based on each
  question's own *authored* type, never the type the "Code
  questions" setting above might remap it to.

"Apply settings and exit" applies the remaining staged sections in
order: first the Mode toggle, then the mastery/pool settings, then
the code-questions setting, then the minimum handwritten similarity,
then the question type mix — each
written into the *current* home's ``.pblearnrc`` and the running
library reloaded immediately, no relaunch needed — and only last, if
a new data directory was staged, the switch itself (asking
for confirmation first, always, unlike other goal/plan changes,
which only confirm when there's an unsubmitted answer in progress —
a different data directory means an entirely different progress
file and possibly different content, so this always asks). Applying
these settings before switching means they're saved to the home
you're leaving, not lost; if any step fails (for instance, an
invalid mastery number), its own error is shown inline and the
dialog stays open on that step, without going on to the next one or
closing.

Module search directories, the Mode toggle, the mastery/pool
settings, the code-questions setting, the minimum handwritten
similarity and the question type mix are all per-home, like goals
and plans, not global. Switching to a
different data directory shows that directory's own settings (empty,
until you set some there, or apply some there for the sections that
stay staged), not the ones in place before; switching back shows the
original ones again, unchanged. Switching *plans* within the same
home never changes any of these, in either direction — see
:doc:`plans`'s "Switching plans".

Exiting
-------

The rail's "Exit" button and the window's own close button (the ✕ in
the title bar/frame) both ask the same question before closing: if
there's an unsubmitted answer in the Answer pane, or unapplied
changes staged in the Settings dialog (an edited mastery/pool
setting, or a chosen-but-not-yet-switched-to data directory, none
yet applied via "Apply settings and exit" — module search
directories are never part of this, since they're saved the moment
they're changed), a dialog asks
whether to exit anyway and discard them. With nothing unapplied,
closing either way happens immediately, with no prompt. A plan or
goal change itself is never part of this check — those save to disk
immediately when made (see `Setting goals and plans`_ above), so
there's nothing left to lose by the time you'd exit.
