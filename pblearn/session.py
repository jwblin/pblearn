"""Mastery logic and the interactive attempt flow."""

import dataclasses
import os
import random
import subprocess

from . import grading
from .graph import build_plan


class IO:
    """Console I/O; tests substitute a scripted version."""

    def say(self, text=""):
        """Display a line of text."""
        print(text)

    def ask(self, prompt):
        """Prompt the user and return their reply."""
        return input(prompt)

    def edit(self, path):
        """Let the user edit a file, via ``$EDITOR`` if set, else by waiting for
        Enter.
        """
        editor = os.environ.get("EDITOR")

        if editor:
            subprocess.call(editor.split() + [path])
        else:
            self.ask("Edit %s, save, then press Enter... " % path)


def effective_mastery(lib, qid):
    """The mastery threshold actually used for ``qid``: ``lib``'s
    home-wide override if one is set (see
    :meth:`pblearn.library.Library.__init__`), else the question's
    own (front-matter or default) value.
    """
    if lib.mastery_override is not None:
        return lib.mastery_override

    return lib.questions[qid].mastery


def shuffled_mc(q, rng=random):
    """Return a copy of ``mc`` question ``q`` with its ``choices``
    randomly reordered and ``answer`` recomputed to match, for one
    display.

    ``q`` itself (shared/cached in ``lib.questions``) is never
    mutated -- :func:`dataclasses.replace` returns a new ``Question``
    with every other field (including ``id``) unchanged, so it's
    interchangeable with ``q`` for grading
    (:func:`pblearn.grading.grade_mc` only ever reads ``.choices``/
    ``.answer``) and for recording the attempt (which uses ``q.id``,
    not the object identity). Re-rolled on every call -- unlike
    :func:`pblearn.graph._stable_random_key`'s pool-order shuffle,
    this has no stability requirement across displays, so it needs no
    seed of its own; ``rng`` defaults to the :mod:`random` module but
    accepts an injected :class:`random.Random` for deterministic
    tests. Works for any number of choices up to the 26-letter
    ceiling (see :func:`pblearn.question.parse_question`'s own check)
    -- the correct index is computed arithmetically from
    ``q.answer[0]``, never against a hard-coded choice count.
    """
    order = list(range(len(q.choices)))
    rng.shuffle(order)
    orig_index = ord(q.answer[0]) - ord("a")
    new_index = order.index(orig_index)

    return dataclasses.replace(
        q,
        choices=[q.choices[i] for i in order],
        answer=[chr(97 + new_index)],
    )


def effective_type(lib, q):
    """The question type actually used for practice dispatch: a
    ``code`` question whose id is in ``lib.code_handwritten_ids``
    (see :meth:`pblearn.library.Library.resolve_code_handwritten_ids`)
    is reported as ``code_handwritten``; every other question's own
    type is used unchanged.
    """
    if q.type == "code" and q.id in lib.code_handwritten_ids:
        return "code_handwritten"

    return q.type


def mastered(store, lib, qid):
    """True if the correct streak has reached the mastery threshold,
    or, under ``lib.practice_mode``, if any attempt ever (not just
    the trailing streak) was correct -- one correct answer masters a
    question permanently in that mode, never un-mastered by a later
    wrong one (unlike ``pblearn practice ID``'s normal streak-based
    un-mastering).
    """
    if lib.practice_mode:
        return any(a["result"] == "correct" for a in store.attempts(qid))

    return store.streak(qid) >= effective_mastery(lib, qid)


def mastered_set(store, lib):
    """Return the set of all mastered question ids."""
    return {q for q in lib.questions if mastered(store, lib, q)}


def struggling_set(store, lib):
    """Return the set of all currently struggling question ids."""
    return {q for q in lib.questions if store.struggling(q)}


def warm_set(store, lib):
    """Return the set of questions correctly answered most recently
    but not yet mastered -- partway through a multi-attempt mastery
    streak, so not asked again immediately if a fresher alternative
    is available (see :func:`next_question`).
    """
    return {
        q
        for q in lib.questions
        if not mastered(store, lib, q) and store.streak(q) > 0
    }


def last_attempt_map(store, lib):
    """Map each attempted question id to its most recent attempt time."""
    times = {}
    for q in lib.questions:
        t = store.last_attempt_time(q)
        if t is not None:
            times[q] = t

    return times


def status_mark(store, lib, qid):
    """Return the status character for a tree: ✓ mastered, ? pending review,
    else blank.
    """
    if mastered(store, lib, qid):
        return "✓"

    if store.has_pending(qid):
        return "?"

    return " "


def unlocked(store, lib, plan, qid):
    """True if every prerequisite of ``qid`` in the plan is mastered,
    or unconditionally true under ``lib.practice_mode``, which makes
    every plan question available regardless of prerequisites.
    """
    if lib.practice_mode:
        return True

    return all(mastered(store, lib, p) for p in plan.edges[qid])


def next_question(store, lib):
    """Return the next question to practice, or None.

    Among every unmastered, unlocked, non-pending question in the
    goal plan (in ``plan.order``, prerequisites first), a question
    whose last attempt wasn't correct (never attempted, or last
    attempt wrong) is preferred over a ``warm`` one -- correctly
    answered most recently but not yet mastered -- so a multi-attempt
    mastery streak doesn't mean asking the same question twice in a
    row whenever something else is already available; it comes back
    around once nothing else is. Among several warm candidates (or if
    every candidate is warm), the one attempted longest ago is used,
    so none of them waits forever for its next attempt. Deliberately
    not restricted to pool siblings specifically -- any other
    available candidate is preferred the same way, a simple
    generalization of the same idea rather than a separate pool-only
    mechanism.

    Under ``lib.practice_mode``, the cold-before-warm preference is
    dropped entirely: a question just answered (right or wrong) gets
    a fresh, large ``last_attempt`` timestamp, so ranking every
    candidate by least-recently-attempted alone already keeps it from
    being offered again immediately, without needing it to count as
    "cold" the way normal mode's un-mastered-but-wrong case does --
    cold-first there exists specifically to bring a wrong answer back
    *soon*, the opposite of what practice mode's "shouldn't
    automatically come back immediately" wants.
    """
    if not store.goals:
        return None

    last_attempt = last_attempt_map(store, lib)
    plan = build_plan(
        lib,
        store.goals,
        mastered_set(store, lib),
        struggling_set(store, lib),
        last_attempt,
        require_full_pools=lib.require_full_pools,
    )

    warm = warm_set(store, lib)
    candidates = []

    for qid in plan.order:
        if qid not in lib.questions:
            continue  # a pool goal's concept node, not a question itself

        if mastered(store, lib, qid) or store.has_pending(qid):
            continue

        if unlocked(store, lib, plan, qid):
            candidates.append(qid)

    if lib.practice_mode:
        if candidates:
            return min(candidates, key=lambda q: last_attempt.get(q, 0))
        return None

    cold = [q for q in candidates if q not in warm]
    if cold:
        return cold[0]

    if candidates:
        return min(candidates, key=lambda q: last_attempt.get(q, 0))

    return None


def show(q, io):
    """Print a question's title, prompt and (for mc) its choices."""
    io.say("\n== %s  [%s] ==" % (q.title, q.id))
    io.say(q.prompt)

    if q.type == "mc":
        for i, c in enumerate(q.choices):
            io.say("  %s) %s" % (chr(97 + i), c))


def attempt(q, lib, store, io):
    """Run one attempt; returns the result string."""
    qtype = effective_type(lib, q)
    display_q = (
        shuffled_mc(q) if qtype == "mc" and lib.randomize_mc_choices else q
    )
    show(display_q, io)

    if qtype in ("mc", "short"):
        resp = io.ask("Answer: ")
        ok, fb = (grading.grade_mc if qtype == "mc" else grading.grade_short)(
            display_q, resp
        )

    elif qtype == "math_expr":
        resp = io.ask("Answer: ")
        try:
            ok, fb = grading.grade_math_expr(
                display_q,
                resp,
                practice_mode=lib.practice_mode,
                rc_source=store.rc_source,
            )
        except grading.GradingUnavailableError as e:
            io.say(str(e))
            return "none"

    elif qtype == "code":
        path = store.work_path(q.id, q.language)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                f.write(q.blocks.get("starter", ""))

        io.edit(path)
        with open(path, encoding="utf-8") as f:
            source = f.read()

        try:
            ok, fb = grading.grade_code(
                q,
                source,
                practice_mode=lib.practice_mode,
                rc_source=store.rc_source,
            )
        except grading.GradingUnavailableError as e:
            io.say(str(e))
            return "none"

    elif qtype == "code_handwritten":
        return _code_handwritten(q, lib, store, io)

    else:
        return _handwritten(q, lib, store, io)

    result = "correct" if ok else "incorrect"
    store.record(q.id, result)
    io.say("Correct!" if ok else "Incorrect. " + fb)
    _show_solution_if_practice(q, lib, io)
    _show_learn_more(q, lib, io, ok)

    if ok:
        _progress_note(q, lib, store, io)

    return result


def _show_solution_if_practice(q, lib, io):
    """Under ``lib.practice_mode``, show ``q``'s ``solution`` block
    (if any) right after an attempt, correct or not -- formative
    feedback that normal, mastery-tracking practice doesn't give
    (there, seeing the answer early would undercut genuine mastery).
    """
    if lib.practice_mode and q.blocks.get("solution"):
        io.say("\nSolution:\n" + q.blocks["solution"])


def learn_more_text(q, ok):
    """The ``learn_more`` text to show for this outcome, or ``None``.

    An outcome-specific block (``learn_more_correct`` when ``ok``,
    ``learn_more_incorrect`` otherwise) wins when the question has
    one; failing that, the generic ``learn_more`` block covers both
    outcomes; failing that, there's nothing to show. Not
    underscore-prefixed (unlike most of this module's other helpers)
    because it's shared by :func:`attempt`/:func:`_code_handwritten`
    here and by :meth:`pblearn.gui.bridge.Api.submit`, the same way
    ``effective_type``/``mastered`` etc. already are, so the
    fallback rule lives in exactly one place.
    """
    specific = q.blocks.get(
        "learn_more_correct" if ok else "learn_more_incorrect"
    )
    return specific if specific else q.blocks.get("learn_more")


def _show_learn_more(q, lib, io, ok):
    """Show ``q``'s resolved ``learn_more`` text (see
    :func:`learn_more_text`), if any, when the matching
    ``lib.learn_more_on_wrong``/``lib.learn_more_on_right`` setting
    is on -- independent of ``practice_mode``, unlike
    :func:`_show_solution_if_practice`.
    """
    show_it = lib.learn_more_on_right if ok else lib.learn_more_on_wrong
    text = learn_more_text(q, ok) if show_it else None
    if text:
        io.say("\nLearn more:\n" + text)


def _progress_note(q, lib, store, io):
    """Announce mastery or the current streak after a correct attempt."""
    n = store.streak(q.id)
    threshold = effective_mastery(lib, q.id)
    if n >= threshold:
        io.say("★ Mastered %s!" % q.title)
    else:
        io.say("Mastery progress: %d/%d correct in a row." % (n, threshold))


def _handwritten(q, lib, store, io):
    """Collect a handwritten submission and either self-grade it or leave it
    pending review.
    """
    if q.rubric:
        io.say("Your work should show:")
        for r in q.rubric:
            io.say("  - " + r)

    src = io.ask("Path to a scan/photo/PDF of your handwritten work: ").strip()
    if not os.path.isfile(src):
        io.say("File not found; nothing recorded.")
        return "none"

    dest = store.save_submission(q.id, src)

    if q.self_grade:
        io.say("\nSolution:\n" + q.blocks.get("solution", "(none provided)"))
        ok = (
            io.ask("Does your work meet every criterion? [y/n] ")
            .strip()
            .lower()
            == "y"
        )

        store.record(q.id, "correct" if ok else "incorrect", file=dest)
        io.say("Recorded as %s." % ("correct" if ok else "incorrect"))

        if ok:
            _progress_note(q, lib, store, io)

        return "correct" if ok else "incorrect"

    store.record(q.id, "pending", file=dest)
    io.say("Submitted; waiting for instructor review (`pblearn review`).")
    _show_solution_if_practice(q, lib, io)
    return "pending"


def _code_handwritten(q, lib, store, io):
    """Collect a handwritten code photo, OCR it into the student's
    work file, let them edit it, then grade only if the edit stayed
    close enough to what was handwritten.

    Mirrors the GUI's upload-then-edit-then-submit flow (see
    ``pblearn.gui.bridge.Api.submit``/``upload_code_handwritten``),
    just with a path prompt and ``$EDITOR`` in place of a native file
    dialog and in-window editor. Imports from ``pblearn.gui`` lazily,
    here only, so the core package stays importable (and every other
    question type stays usable) without ``paddleocr``/``paddlepaddle``
    installed; only attempting a code_handwritten question needs them.
    """
    from .gui.ocr import OcrError, check_similarity, ocr_image

    src = io.ask("Path to a photo/scan of your handwritten code: ").strip()
    if not os.path.isfile(src):
        io.say("File not found; nothing recorded.")
        return "none"

    try:
        original = ocr_image(src)
        if not original.strip():
            raise OcrError(
                "Couldn't read any text from that photo. Try a "
                "clearer, more evenly-lit picture, taken straight-on."
            )
    except OcrError as e:
        io.say("Could not read that as handwritten code: %s" % e)
        return "none"

    path = store.work_path(q.id, q.language)
    with open(path, "w", encoding="utf-8") as f:
        f.write(original)

    io.say("OCR'd text written to %s -- edit it, then save." % path)
    io.edit(path)

    with open(path, encoding="utf-8") as f:
        edited = f.read()

    blocked = check_similarity(original, edited, lib.min_similarity)
    if blocked:
        io.say(blocked)
        return "none"

    try:
        ok, fb = grading.grade_code(
            q,
            edited,
            practice_mode=lib.practice_mode,
            rc_source=store.rc_source,
        )
    except grading.GradingUnavailableError as e:
        io.say(str(e))
        return "none"
    result = "correct" if ok else "incorrect"
    store.record(q.id, result)
    io.say("Correct!" if ok else "Incorrect. " + fb)
    _show_solution_if_practice(q, lib, io)
    _show_learn_more(q, lib, io, ok)

    if ok:
        _progress_note(q, lib, store, io)

    return result
