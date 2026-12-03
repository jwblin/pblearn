Appendix: Additional architectural reasoning
=============================================

This appendix records design discussions that are more detailed, or more
narrative, than :doc:`architecture` needs for day-to-day reference: the
alternatives considered and rejected, and why, for decisions the main page
only states the outcome of.

.. _namespacing-reasoning:

Naming conventions
-------------------

Question ids and concepts look similar -- both are short, lower-case,
dotted-or-underscored strings written in a question's front matter -- but
pblearn enforces uniqueness for one and deliberately not for the other,
and that split was a deliberate choice, not an oversight.

**Question ids are globally unique**, checked at module-load time by
:meth:`Library.add_module <pblearn.library.Library.add_module>`, which
raises ``LibraryError`` on any duplicate rather than silently overwriting
one question with another. One alternative considered was removing the
need for the "namespace by convention" (``py.loops``, ``trace.exam``)
entirely, by having pblearn auto-prefix every id with its module name.
This was rejected: it would have broken ``questions move``'s explicit
guarantee that an id stays stable across a module change (so every
``requires:``/goal/plan reference to it keeps resolving after the move) --
moving a question would instead silently change its global id, which is
worse than today's loud ``LibraryError``, and it would also have required
migrating every existing id, doc example and ``progress.json`` file, plus
making already-prefixed ids more verbose for no real benefit.

**Concepts, by contrast, are deliberately not namespaced.** A concept is
just a lower-case word (``loops``, ``output``, ``functions``), resolved
globally across every loaded module by design -- the same mechanism that
lets ``trace_practice`` require ``intro_python``'s ``functions`` concept
with zero coordination between authors, and that pool selection
(``2 of output``) relies on. This is a feature, not a gap: namespacing
concepts by module would defeat the point of letting independently
written modules interoperate without prior coordination.

The cost of that design is that a concept name can collide by accident
between two unrelated, independently-authored modules (e.g. two
introductory programming modules both choosing ``for_loops``), and
pblearn has no way to tell that apart from deliberate reuse by name
alone. Rather than try to prevent it, ``pblearn modules --full`` detects
and reports it: a "Concepts taught by more than one module" section
lists any concept whose providers span more than one module (a
same-module pool is left out, since that's always intentional), so
someone combining modules from different sources can confirm by hand
that any overlap is deliberate. See :doc:`questions/modules` for the full
behavior, and ``notes/question_related_namespace.txt`` in the repository
for the complete discussion this section summarizes.

.. _selecting-questions:

Selecting questions
--------------------

:doc:`practice`'s "Automatic scaffolding" section lists the order
pblearn picks a provider in when a concept has several questions that
teach it. Each step earns its place in that order for a different
reason.

**Questions already in the plan come first, for plan economy.** If a
question is already required somewhere else in the tree -- a shared
prerequisite of another goal, or another pool's chosen member -- reusing
it here avoids pulling in a separate, redundant question that teaches
the same thing just because this particular requirement happened to be
resolved on its own. A smaller tree with fewer distinct questions is the
point, not an accident.

**Questions already mastered come next, so earned credit is never
wasted.** If a student has already proven mastery of a concept through
one provider -- for any reason, possibly a goal entirely unrelated to
the one being resolved now -- preferring it lets a pool-satisfying
requirement unlock using that proof rather than demanding fresh mastery
of a *different* provider of the same concept just because this pool's
membership happened to land on it. This is also what keeps a plan
*stable* session to session: once a provider is mastered and chosen, it
keeps winning over anything unmastered, so the plan doesn't bounce the
student onto a different, untouched provider for no reason. It is not
about review: a mastered question is never re-presented by
``next_question`` on its own; the only way to see one again is the
deliberate ``pblearn practice ID``.

**Questions not currently struggling come next, so a student can't
"master" a concept by brute-forcing the same few questions.** Without
this tier, the stability the mastered-preference rule provides has a
dark side: once a student masters any N providers from a pool, those N
rank ahead of every other candidate on every future rebuild, forever,
with no mechanism to ever pull in a fresh one from a potentially much
larger set. A question flagged struggling (three consecutive wrong
answers, cleared only by two consecutive right ones; see
:ref:`struggling-questions`) ranks below every fresh candidate, so the
plan swaps in an alternative rather than asking for the same question
indefinitely. If every remaining candidate is already struggling, the
one least recently attempted is used, so attempts spread out across the
pool rather than hammering whichever one is currently in front of the
student.

**Load order is the final tie-break, deliberately not randomness.**
:func:`~pblearn.graph.build_plan` is a pure function, recomputed fresh on
every ``plan``/``status``/``practice`` call from the same inputs (see
:doc:`architecture`'s "the plan is derived, never edited" rule); calling
it twice with nothing changed must produce the same plan. A genuinely
random tie-break was considered and rejected for exactly this reason: it
would mean two consecutive looks at the same plan, with no progress made
in between, could show a different question each time. Load order gives
a deterministic, if arbitrary, answer once nothing else distinguishes
the remaining candidates, preserving that guarantee.

.. _plan-behaviors:

Plan behaviors
--------------

A plan is derived fresh every time (see :doc:`architecture`'s "the plan
is derived, never edited" rule), which has consequences worth spelling
out: what can change about a plan mid-session with no goal ever touched,
what that costs in terms of effort guarantees, and why a goal can be a
specific question id rather than only a concept or module.

**A plan can change mid-session even though no goal was added or
removed.** Provider choice for a pool (``N of name``, or a plain concept
requirement with more than one loaded provider -- the ``N of`` syntax
only controls the ``← pool`` display note, not the selection logic) is
reranked by :func:`~pblearn.graph.build_plan` on every call: providers
already in the plan first, then mastered ones, then ones that are not
struggling, then load order; if every remaining candidate is struggling,
the least-recently-attempted one is used instead (see
:ref:`struggling-questions`). So a provider can be swapped out purely
because the student gave three consecutive wrong answers on it, or
swapped back in once that clears, with nothing about the student's goals
changing at all. Because resolving a chosen provider also resolves that
provider's *own* ``requires:``, a swap can change more than one leaf:
one candidate might have no prerequisites while another pulls in a pool
of its own, so a whole sub-branch's shape and size can shift, not just
which single question is named.

**None of this guarantees comparable effort between different pool
members.** ``N of M`` guarantees a *count* -- exactly N providers
mastered satisfies the requirement, regardless of which N -- not *how
much work* reaching that count takes. Providers can differ in their own
prerequisite depth (one could be a leaf, another could itself require
mastering a further pool of things first), and the ranking has no notion
of "comparable depth" to prefer one over the other on that basis.
Mastery and struggling are both derived purely from a question's own
attempt history, so a question's inherent difficulty is never tracked or
normalized against any other question's. Which providers a given
student happens to encounter first, and so masters or struggles with,
depends on load order and that student's own progress -- so two students
satisfying "the same" pool requirement can end up doing genuinely
different amounts of work to get there. Guaranteeing effort parity,
rather than just a count, would need a different mechanism entirely,
such as a declared difficulty or depth tag, which pblearn does not have.

**A goal can be a question id, not only a concept or module, so an
assignment can name one specific, non-interchangeable deliverable.** The
quickstart's own worked example, ``goal add trace.exam``, is exactly
this: one particular handwritten capstone exercise, not "practice this
concept via any provider." A concept or module goal expands to *every*
provider instead (see :meth:`Library.expand
<pblearn.library.Library.expand>`) -- the right tool when providers
genuinely are interchangeable, the wrong one when the point is "complete
this one exam." Removing id-as-goal would force wrapping every such
assignment in an artificial single-member concept or module just to name
it, for assessments that were never meant to have substitutes in the
first place.

.. _gui-technology-reasoning:

GUI technology choice
-----------------------

:doc:`gui`/:doc:`architecture`'s "GUI front end" section describe
``pblearn/gui/`` as it is; this section is why it is pywebview rather
than one of the alternatives tried first.

Two requirements shaped the comparison: real rendered math (pblearn's
own ``$$...$$`` notation), and distribution as a plain local,
double-clickable app for a student working alone -- never a hosted
service. **Tkinter**, despite being the only truly stdlib option, was
ruled out on real evidence, not a hunch: a throwaway comparison demo
showed text rendering badly -- traced to Anaconda's bundled Tcl/Tk not
resolving system fonts correctly and silently falling back to a
decades-old bitmap font, a packaging problem specific to which Python
build ships Tk, not a flaw in Tkinter generally, but exactly the kind
of fragility that matters when end users are not developers who can
debug it. **Tkinter plus matplotlib's mathtext** fixed the math
rendering but not the font/layout fragility, and still offered none of
CSS's layout flexibility. **Qt with ``QWebEngineView``** would have
given the same real-browser rendering pywebview does, but bundles its
own Chromium -- a much heavier install for a benefit pywebview gets
for free by delegating to the operating system's own webview instead.
A **local server plus the student's own browser** was the simplest to
build but the weakest fit for "an app": a visible browser tab and a
background server process with its own lifecycle to manage, not a
single native window. **pywebview** was chosen because it needs no
bundled rendering engine (unlike Qt) and does not depend on a
particular Python distribution's own font/widget support (unlike
Tkinter): it opens a native window around whichever webview the
operating system already provides, giving real HTML/CSS/KaTeX
rendering without either of the other options' costs.

.. _gui-layout-reasoning:

Practice-screen layout
-------------------------

The GUI's practice screen (see :doc:`gui`) went through a hand-drawn
sketch and several rounds of an interactive mockup before any real
code was written. One choice from that process is worth recording,
since it removed two controls the sketch originally had: **a Stop
button and a "Next until stop" button, both dropped**, not because
they would be hard to build, but because nothing in pblearn's own
architecture gives them anything to do. :doc:`architecture`'s "the
plan is derived, never edited" and "progress is append-only" rules
mean there is no persisted "session" a Stop button could interrupt --
``build_plan`` is recomputed fresh on every call, and every attempt is
recorded immediately and independently, so there is no in-progress
unit of work smaller than "one question" sitting half-done that
stopping could roll back. "Next until stop" -- auto-advancing through
several questions in a row -- has no CLI equivalent either:
``pblearn practice`` always grades exactly one question and returns.
Building either button would have meant inventing new behavior the
rest of pblearn does not have, rather than exposing behavior that
already exists -- noted as a plausible *future* feature, not ruled out
as a bad idea, but cut from this first version on that basis. What the
window keeps instead is covered in :doc:`gui`.
