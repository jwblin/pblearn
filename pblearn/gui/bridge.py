"""The JSON-serializable bridge exposed to the frontend as
``window.pywebview.api`` (see ``pblearn.gui.__main__``).
"""

import base64
import os
import re
import time
import urllib.request
import webbrowser

from .. import __version__, badge, clone, grading, mint, verify
from ..condaenv import conda_env_info
from ..graph import (
    build_plan,
    concept_depths,
    mastered_concept_tree,
    parse_requirement,
    prerequisite_concepts,
    providers,
    summarize_by_concepts,
)
from ..library import (
    LibraryError,
    default_only,
    default_paths,
    load_library,
)
from ..question import TYPES
from ..rc import (
    RCError,
    rc_bool,
    rc_code_handwritten,
    rc_module_paths,
    rc_type_mix,
    remove_rc,
    write_rc,
)
from ..session import (
    effective_mastery,
    effective_type,
    last_attempt_map,
    learn_more_text,
    mastered,
    mastered_set,
    next_question,
    shuffled_mc,
    status_mark,
    struggling_set,
)
from ..store import Store
from .ocr import OcrError, check_similarity, ocr_image

_GRADERS = {
    "mc": grading.grade_mc,
    "short": grading.grade_short,
    "code": grading.grade_code,
    "math_expr": grading.grade_math_expr,
}


class LockedError(Exception):
    """Raised when a locked clone's GUI methods are called before the
    password has been verified via :meth:`Api.unlock` -- surfaces to
    the frontend as a rejected call, the same as ``OcrError`` does for
    ``upload_code_handwritten``.
    """


# Same pattern cli.py's plan-name validation uses; duplicated here
# rather than imported, since gui/ deliberately never imports cli.py
# (see wiki/architecture/gui.md's layering rule).
_PLAN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

# get_about()'s own package-internal copies of docs/credits.rst and
# the root LICENSE -- not those real files directly: a pip-installed
# pblearn (the conda-distribution installer's own install path, in
# particular) only ever has the pblearn/ package itself in
# site-packages, never the repo root one level above it, so reading
# _REPO_ROOT-relative files there raised FileNotFoundError on a real
# install (confirmed from a real macOS report; see
# wiki/architecture/gui.md's Follow-on). Same "derive from __file__"
# approach library.py's own bundled_modules_dir() uses, just pointed
# at pblearn/about/ instead. Kept in sync with the real files by
# test_about_files_match_canonical_sources, not a build step -- both
# are short, rarely-changed files, so a test catching drift is
# simpler than adding real build machinery for it.
_ABOUT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "about"
)

# The Help rail icon's target -- see wiki/future-features.md's own
# "GUI: a Help button that opens the documentation in a browser"
# entry (now acted on). A publicly hosted copy, not the gitignored
# local docs/_build/html/ or anything bundled into a binary, so this
# works identically for every install (source or packaged, any OS)
# with no packaging work of its own -- the tradeoff that entry
# worked through before settling here.
_DOCS_URL = "https://jwblin.github.io/pblearn/"


def _open_home(path, key=None, frozen=None):
    """Build a fresh ``(Store, Library)`` pair pointed at ``path``,
    exactly as ``__main__.py``'s own startup does -- shared so
    :meth:`Api.change_home` doesn't duplicate that construction logic.

    If ``path`` is a password-locked clone, ``key`` (the derived key
    from a verified password, see :meth:`Api.unlock`) is required --
    without it, raises ``CloneError`` immediately rather than trying
    to parse encrypted bytes as plain JSON. This is what keeps an
    *unlocked* session's :meth:`Api.change_home`, pointed at a locked
    target, from crashing on a raw JSON-decode error.

    A locked clone also ignores an on-disk ``.pblearnrc`` entirely:
    module search is hard-pinned to its own frozen ``<path>/modules``
    directory, and mastery/struggle thresholds never read a file
    sitting in the bundle. A plain-text settings file next to an
    encrypted ``progress.json`` would otherwise let a student reopen
    the module-injection hole this feature exists to close, or worse,
    loosen mastery thresholds and then earn a *genuinely signed*
    certificate overstating real mastery. ``frozen``, if given, is the
    clone's own settings as captured by the teacher at mint time
    (decrypted from ``clone.json``'s ``frozen_settings`` by
    :meth:`Api.unlock` -- see ``mint.py``), passed as ``load_library``'s
    ``home`` and ``Store``'s ``rc_source`` in place of a path: both
    read a dict exactly like they would a real ``.pblearnrc``, just
    never touching the filesystem to get it, so this is additive
    (a teacher's legitimate settings apply) without reopening the
    file-based hole above. The same ``key`` is passed to
    ``load_library`` too: a locked clone's frozen module files (the
    answer key for every question -- ``tests``/``expected``/
    ``answer:``) are themselves encrypted by ``mint``, the same reason
    ``progress.json`` is, so reading one in a text editor doesn't just
    hand over the solution.

    Raises ``LibraryError``/``RCError``/``CloneError`` on a malformed
    ``.pblearnrc``, module path, or locked-clone state, the same as
    startup.
    """
    if clone.is_locked_clone(path):
        if key is None:
            raise clone.CloneError(
                "%r is a password-locked clone; open it from its own "
                "password gate instead." % path
            )

        frozen = frozen or {}
        store = Store(path, key=key, rc_source=frozen)
        lib = load_library(
            [os.path.join(path, "modules")], only=None, home=frozen, key=key
        )
    else:
        store = Store(path)
        lib = load_library(default_paths(path), only=default_only(), home=path)

    return store, lib


def _question_payload(q, lib):
    """Build the JSON-serializable subset of a Question for the
    frontend.

    Never includes the answer key: a code question's ``tests``/
    ``expected``/``solution`` blocks, an mc/short question's
    ``answer``, or raw front matter/paths -- only what the practice
    screen needs to display and collect a response. ``mastery`` is
    the *effective* threshold (``lib``'s home-wide override if one is
    set, see :func:`pblearn.session.effective_mastery`), not
    necessarily the question's own front-matter value. ``type`` is
    likewise the *effective* type (see
    :func:`pblearn.session.effective_type`) -- a ``code`` question
    reports ``code_handwritten`` and skips ``starter`` whenever its
    id is in ``lib.code_handwritten_ids``, so the frontend's existing
    type-driven rendering (the upload-photo button instead of the
    code editor) applies with no change of its own.
    """
    qtype = effective_type(lib, q)
    payload = {
        "id": q.id,
        "type": qtype,
        "title": q.title,
        "prompt": q.prompt,
        "mastery": effective_mastery(lib, q.id),
    }

    if qtype == "mc":
        payload["choices"] = [
            {"letter": chr(97 + i), "text": c} for i, c in enumerate(q.choices)
        ]
    elif qtype == "code":
        payload["starter"] = q.blocks.get("starter", "")
        payload["language"] = q.language
    elif qtype == "code_handwritten":
        payload["language"] = q.language

    return payload


class Api:
    """JSON-serializable bridge exposed to the frontend as
    ``window.pywebview.api``.
    """

    def __init__(self, lib, store, home=None):
        """Hold the already-loaded Library/Store for the GUI's
        lifetime.

        ``_window`` is filled in by ``__main__.py`` after
        ``webview.create_window`` returns -- it isn't available
        automatically inside a js_api method. Underscore-prefixed
        deliberately, not just by convention: pywebview's own
        ``inject_pywebview()`` (see ``webview/util.py``) recursively
        walks every *public* attribute of the js_api object to build
        ``window.pywebview.api``, and a public ``window`` attribute
        means it walks into the real pywebview ``Window`` itself --
        ``Window.native`` on Windows (a WinForms control) has
        properties whose getters do a blocking cross-thread
        ``SendMessage`` to the UI thread, which deadlocks against
        pythonnet holding the GIL during that same walk. Confirmed
        directly from a real Windows py-spy dump (two threads: one
        holding the GIL stuck in a native ``SendMessageW``, the
        WinForms UI thread stuck waiting for the GIL) -- not a timing
        fluke to route around, an attribute this walk must never
        reach at all. ``handwritten_originals``
        holds each code_handwritten question's OCR'd text, keyed by
        qid, for :meth:`submit`'s similarity check; it lives only in
        memory for this GUI session, not persisted to the Store.
        ``_mc_shuffle`` holds the most recently shuffled copy of each
        ``mc`` question, keyed by qid, whenever
        ``lib.randomize_mc_choices`` is on -- :meth:`get_current`
        populates it right after building the payload, and
        :meth:`submit` grades against it instead of the library's own
        (unshuffled) copy, since the two calls are separate round
        trips from the frontend with nothing else tying them
        together. Also kept only in memory, never persisted.
        ``dirty_answer``/``dirty_module_settings`` mirror the
        frontend's own dirty flags (see :meth:`set_dirty_state`), so
        ``__main__.py``'s ``window.events.closing`` handler can check
        them from the GUI thread without calling back into JS.
        ``frozen_settings`` is the clone's own settings snapshot
        (decrypted by :meth:`unlock`, ``None`` for an ordinary home or
        before unlocking), kept around purely so
        :meth:`generate_certificate` can report it without re-reading
        and re-decrypting ``clone.json``.

        For a password-locked clone, ``lib``/``store`` are ``None``
        at construction time (there's no password yet to decrypt
        anything with) and ``home`` is given explicitly instead; for
        an ordinary home, ``home`` is omitted and taken from
        ``store.home``. ``is_clone`` starts as computed here from
        whatever ``home`` construction was given -- never flips back
        from true to false, but an ordinary (``is_clone=False``)
        session can still flip it to true later via :meth:`open_clone`
        (the in-GUI "open a locked clone" action, for someone who
        never launched pointed at one to begin with).
        ``authenticated`` starts true for an ordinary home (nothing to
        unlock) and false for a clone, until :meth:`unlock` succeeds.
        """
        self._lib = lib
        self._store = store
        self.home = (
            home if home is not None else (store.home if store else None)
        )
        self.is_clone = bool(self.home) and clone.is_locked_clone(self.home)
        self.authenticated = not self.is_clone
        self._key = None
        self.clone_meta = None
        self.frozen_settings = None
        self._window = None
        self.handwritten_originals = {}
        self._mc_shuffle = {}
        self.dirty_answer = False
        self.dirty_module_settings = False

    def _refuse_if_clone(self):
        """Return a refusal dict if this is a locked clone, else None.

        Applied at the top of every method that would change goals,
        plans, the home directory, or module search paths -- these
        stay off-limits for a locked clone permanently, regardless of
        ``authenticated``, which is why this checks ``is_clone`` alone
        rather than also requiring auth first (a mutating call made
        before the password is even entered must be refused the same
        way, not crash on a ``None`` store).
        """
        if self.is_clone:
            return {
                "ok": False,
                "error": "This is a locked clone; its plan and "
                "modules can't be changed.",
                "needs_force": False,
            }

        return None

    def _ensure_ready(self):
        """Raise LockedError if a locked clone's password hasn't been
        verified yet.

        Called at the top of every method that reads ``self._store``/
        ``self._lib``, which are ``None`` for a clone until
        :meth:`unlock` succeeds.
        """
        if not self.authenticated:
            raise LockedError("Enter the password first.")

    def get_lock_state(self):
        """``{"is_clone", "authenticated", "no_password",
        "certificate_enabled"}`` -- the one call allowed before a
        locked clone's password has been verified.

        The last two are read straight from ``clone.json``'s own
        plaintext fields (never encrypted, so they're readable before
        any password is known, unlike almost everything else in a
        clone bundle) -- this is exactly what lets the frontend
        decide whether to show the lock screen at all, and whether to
        show the Certificate button, before a key can even be
        derived. Both default to this feature's own pre-existing
        meaning (a password is required; certificates are available)
        for a bundle minted before either field existed, or if
        ``clone.json`` can't be read at all -- a genuinely corrupt
        bundle is still reported properly once :meth:`unlock` itself
        is actually tried, this is just a safe default for the
        pre-auth hint.
        """
        no_password = False
        certificate_enabled = True

        if self.is_clone:
            try:
                meta = clone.read_clone_meta(self.home)
                no_password = meta.get("no_password", False)
                certificate_enabled = meta.get("certificate_enabled", True)
            except clone.CloneError:
                pass

        return {
            "is_clone": self.is_clone,
            "authenticated": self.authenticated,
            "no_password": no_password,
            "certificate_enabled": certificate_enabled,
        }

    def unlock(self, password):
        """Verify a locked clone's password and build its real
        Store/Library from the derived key.

        A no-op success for an ordinary (non-clone) home, so the
        frontend can always call this the same way on startup.
        ``schema_version >= 2`` (every bundle minted since
        ``frozen_settings`` was added) requires that field to be
        present and decryptable -- its absence or corruption is a
        hard error here, not a silent fall-back to compiled defaults,
        since that fall-back would otherwise be a student-favorable
        way to loosen a teacher's chosen mastery/struggle settings by
        simply deleting the field from ``clone.json``. An older
        bundle (no ``schema_version`` at all) is unaffected -- it
        never had settings to freeze in the first place, so it keeps
        unlocking with compiled defaults exactly as before. Returns
        ``{"ok", "error"}``.
        """
        if not self.is_clone:
            return {"ok": True, "error": None}

        try:
            meta = clone.read_clone_meta(self.home)
        except clone.CloneError as e:
            return {"ok": False, "error": str(e)}

        if not clone.check_password(meta, password):
            return {"ok": False, "error": "Incorrect password."}

        key = clone.derive_key(
            password,
            base64.b64decode(meta["kdf"]["salt"]),
            meta["kdf"]["iterations"],
        )

        frozen = None
        if meta.get("schema_version", 1) >= 2:
            try:
                frozen = clone.decrypt_json(key, meta["frozen_settings"])
            except (clone.CloneError, KeyError) as e:
                return {"ok": False, "error": "corrupt clone bundle: %s" % e}

        try:
            store, lib = _open_home(self.home, key=key, frozen=frozen)
        except (LibraryError, RCError, OSError, clone.CloneError) as e:
            return {"ok": False, "error": str(e)}

        self._store = store
        self._lib = lib
        self.authenticated = True
        self._key = key
        self.clone_meta = meta
        self.frozen_settings = frozen or {}

        return {"ok": True, "error": None}

    def get_current(self):
        """Return the current question's payload, or None.

        None means there is nothing to practice right now: no goals
        set, or every reachable question is mastered, locked, or
        awaiting instructor review. Calling this again after
        :meth:`submit` is how the frontend advances -- the same qid
        comes back if the question isn't mastered yet, a different
        one otherwise, since ``next_question`` is a pure function of
        the current store state.

        Under ``lib.randomize_mc_choices``, an ``mc`` question's
        choices are reshuffled here (see
        :func:`pblearn.session.shuffled_mc`) and the shuffled copy is
        cached in ``self._mc_shuffle`` so :meth:`submit` -- a separate
        call from the frontend, with nothing else connecting it back
        to this one -- grades against the same order that was just
        shown, not the library's own unshuffled copy. Called again
        for the same still-pending question (e.g. after a page
        reload), it re-rolls and overwrites the cached entry, so a
        reload simply shows a fresh shuffle rather than the one from
        before.
        """
        self._ensure_ready()

        qid = next_question(self._store, self._lib)
        if qid is None:
            return None

        q = self._lib.questions[qid]
        if (
            self._lib.randomize_mc_choices
            and effective_type(self._lib, q) == "mc"
        ):
            q = shuffled_mc(q)
            self._mc_shuffle[qid] = q
        else:
            self._mc_shuffle.pop(qid, None)

        return _question_payload(q, self._lib)

    def submit(self, qid, response):
        """Grade a response, record it, and report mastery progress.

        Handwritten questions have no file-upload/instructor-review
        flow in this slice, so they're rejected with CLI-pointing
        feedback before anything is recorded, rather than silently
        breaking the practice loop. A code_handwritten response --
        including a plain ``code`` question remapped to it because
        its id is in ``lib.code_handwritten_ids`` (see
        :func:`pblearn.session.effective_type`) -- is checked against
        its uploaded handwritten original first (see
        :meth:`_check_handwritten_similarity`); if it hasn't been
        uploaded yet, or has drifted too far from what was uploaded,
        it's rejected the same way, before anything is recorded.

        An ``mc`` response is graded against whatever shuffled copy
        :meth:`get_current` cached for ``qid`` in ``self._mc_shuffle``
        (popped here, since that presentation is now spent), falling
        back to the library's own unshuffled copy if none was cached
        -- e.g. ``lib.randomize_mc_choices`` is off, or ``submit`` was
        somehow called without a preceding ``get_current``.
        """
        self._ensure_ready()

        q = self._lib.questions[qid]
        qtype = effective_type(self._lib, q)
        if qtype == "mc":
            q = self._mc_shuffle.pop(qid, q)
        record = True

        if qtype == "handwritten":
            ok, feedback, record = (
                False,
                "Handwritten questions aren't supported here yet; "
                "use `pblearn practice` instead.",
                False,
            )
        elif qtype == "code_handwritten":
            blocked = self._check_handwritten_similarity(qid, response)
            if blocked:
                ok, feedback, record = False, blocked, False
            else:
                try:
                    ok, feedback = grading.grade_code(
                        q,
                        response,
                        practice_mode=self._lib.practice_mode,
                        rc_source=self._store.rc_source,
                    )
                except grading.GradingUnavailableError as e:
                    ok, feedback, record = False, str(e), False
        else:
            try:
                ok, feedback = _GRADERS[qtype](
                    q,
                    response,
                    practice_mode=self._lib.practice_mode,
                    rc_source=self._store.rc_source,
                )
            except grading.GradingUnavailableError as e:
                ok, feedback, record = False, str(e), False

        if record:
            self._store.record(qid, "correct" if ok else "incorrect")

        is_mastered = mastered(self._store, self._lib, qid)

        # Only computed for a genuinely graded-and-recorded attempt --
        # mirrors session.py's own _show_learn_more, which likewise
        # never runs for a rejected/unavailable attempt (record=False
        # above covers the same cases: unsupported handwritten, a
        # blocked code_handwritten similarity check, or a missing
        # JDK/grader).
        show_learn_more = (
            self._lib.learn_more_on_right
            if ok
            else self._lib.learn_more_on_wrong
        )
        learn_more = (
            learn_more_text(q, ok) if record and show_learn_more else None
        )

        # Mirrors session.py's own _show_solution_if_practice -- shown
        # for a genuinely graded-and-recorded attempt, correct or not,
        # same record gating as learn_more above.
        solution = (
            q.blocks.get("solution")
            if record and self._lib.practice_mode
            else None
        )

        return {
            "correct": ok,
            "feedback": feedback,
            "solution": solution,
            "learn_more": learn_more,
            "streak": self._store.streak(qid),
            "mastery": effective_mastery(self._lib, qid),
            "mastered": is_mastered,
            # Whether the Question pane should fetch a new question
            # (next_question()) or stay on this one ("Try again") --
            # mastered always advances; otherwise, a correct-but-not-
            # yet-mastered answer advances too, but only if
            # next_question() now recommends something other than
            # this question (see warm_set()/next_question() in
            # session.py), so the student comes back to it later
            # instead of being asked it twice in a row. An incorrect
            # answer never advances -- checked first, since under
            # practice_mode is_mastered is permanent (any attempt ever
            # correct, see session.mastered()) and would otherwise stay
            # True for a later incorrect attempt on an already-mastered
            # question.
            "advance": ok
            and (is_mastered or next_question(self._store, self._lib) != qid),
        }

    def _check_handwritten_similarity(self, qid, response):
        """Return a rejection message if ``response`` hasn't been
        uploaded yet or has drifted too far from the uploaded
        handwritten original (see ``ocr.check_similarity``); None if
        it's close enough to grade normally.
        """
        original = self.handwritten_originals.get(qid)
        if original is None:
            return "Upload your handwritten code before submitting."

        return check_similarity(original, response, self._lib.min_similarity)

    def upload_code_handwritten(self, qid):
        """Open a file dialog, OCR the picked image, and stash the
        result for :meth:`submit`'s similarity check.

        Returns the OCR'd text to load into the code editor, or None
        if the dialog was cancelled. Raises OcrError (surfaced to the
        frontend as a rejected call) if the file isn't a JPEG/PNG, or
        can't otherwise be OCR'd -- see ``ocr.py``. Also raises it if
        OCR technically succeeds but reads nothing at all (an
        all-whitespace/empty result): PaddleOCR doesn't raise for a
        photo it can't make out, e.g. too blurry or at too odd an
        angle, it just returns an empty result -- without
        this check, the editor would silently go blank with no
        indication anything went wrong (confirmed directly: a real
        upload reproduced exactly this -- no error banner, no code,
        nothing). Deliberately *not* stashed into
        ``handwritten_originals`` even for this case -- an empty
        "original" would make every later submission's similarity
        check compare against nothing, rejecting any real code at
        0% regardless of how faithfully it matches what was actually
        handwritten.
        """
        self._ensure_ready()

        import webview

        paths = self._window.create_file_dialog(
            dialog_type=webview.FileDialog.OPEN,
            file_types=(
                "Image files (*.jpg;*.jpeg;*.png)",
                "All files (*.*)",
            ),
        )
        if not paths:
            return None

        text = ocr_image(paths[0])
        if not text.strip():
            raise OcrError(
                "Couldn't read any text from that photo. Try a "
                "clearer, more evenly-lit picture, taken straight-on."
            )

        self.handwritten_originals[qid] = text

        return text

    def get_plan(self):
        """Return the current plan as a flat list of question rows.

        Each row is ``{"id", "title", "mark", "pool"}`` (mark: "✓"
        mastered, "?" awaiting review, else " ", via ``status_mark``;
        pool: the same ``"N of M in 'name'"`` note ``render_tree``
        shows as ``← pool: ...``, or None if the question wasn't
        chosen to fill a pool). Pool and concept pseudo-nodes
        themselves are skipped, the same way ``cli.py`` and
        ``next_question`` already do -- only real questions are
        listed. Empty if no goals are set.
        """
        self._ensure_ready()

        if not self._store.goals:
            return []

        plan = build_plan(
            self._lib,
            self._store.goals,
            mastered_set(self._store, self._lib),
            struggling_set(self._store, self._lib),
            last_attempt_map(self._store, self._lib),
            require_full_pools=self._lib.require_full_pools,
        )

        pool_by_qid = {}
        for (_parent, picked), note in plan.pools.items():
            pool_by_qid.setdefault(picked, note)

        return [
            {
                "id": qid,
                "title": self._lib.questions[qid].title,
                "mark": status_mark(self._store, self._lib, qid),
                "pool": pool_by_qid.get(qid),
            }
            for qid in plan.order
            if qid in self._lib.questions
        ]

    def get_plan_tree(self, current_qid=None, inverted=False):
        """Return the current plan as a concept tree for the Plan
        pane's drill-down view.

        ``{"roots": [node, ...]}``; each node is ``{"name", "done",
        "total", "depth", "poolable", "max_providers", "questions",
        "children"}`` -- ``questions`` is this concept's own plan
        questions (``{"id", "title", "mark", "current",
        "selectable"}``), ``children`` its prerequisite concept
        nodes, nested the same way, unless ``inverted`` (below).
        ``poolable`` is true whenever
        this concept has more than one provider loaded, whether or
        not it's already a pool -- :meth:`set_pool_goal` can turn
        any such concept into an explicit pool (or resize one that
        already is one), so the frontend uses this flag to decide
        whether a pool-size edit control makes sense on that row at
        all. A concept with only one provider is never poolable,
        since there's nothing to pick among. ``max_providers``
        is the total number of providers loaded anywhere for this
        concept (``total``, by contrast, only counts how many are
        *currently chosen* into the plan -- which can be fewer, e.g.
        a default ``2 of output`` pool when 3 providers actually
        exist), so the frontend can show the real ceiling an override
        could be raised to, rather than only what happens to be in
        the plan already. A concept reached again via a different
        parent (a diamond-shaped dependency) is emitted as
        ``{"name", "duplicate": True}`` with nothing else, the same
        "already shown above" convention
        ``render_concept_progress_graphics`` already uses in its text
        rendering, so a diamond doesn't blow up the payload into a
        repeated subtree.

        ``inverted=True`` draws the mirror image: ``"roots"`` are the
        most foundational concepts (no prerequisites of their own)
        instead of the goals, and a node's ``"children"`` are
        concepts that directly require it (its dependents) instead of
        its own prerequisites -- same indentation convention either
        way (a node's children are nested one level deeper), just
        rooted at the opposite end, matching the shape of
        ``CONCEPT_TREE.md``'s own "Visual outline". A foundational
        concept feeding more than one downstream branch -- the common
        case here, unlike the rarer goal-side diamond -- gets the
        same duplicate-marker treatment on its second occurrence.
        Every other field (``done``, ``total``, ``depth``,
        ``poolable``, ``max_providers``, a question's ``mark``/
        ``current``/``selectable``) is unaffected -- distance from
        the goal stays meaningful regardless of which direction the
        tree is drawn in, so none of that is recomputed.

        ``current_qid``, if given, is what the ``current`` marker is
        set from -- whatever question the frontend is actually
        displaying, which can differ from ``next_question()``'s own
        pick once the student has clicked a different, still-
        selectable question to review (that doesn't record an
        attempt, so it has no effect on what ``next_question()``
        recommends). Falls back to ``next_question()`` when not
        given, e.g. the very first render before anything has been
        fetched. This only affects which row is drawn as current --
        see below for what still gates ``selectable``.

        A question is ``selectable`` if it is already mastered (``✓``
        -- mastery is never revoked just because a *different,
        deeper* prerequisite regresses later, so a question you've
        already proven you can do stays available for review no
        matter what else happens; otherwise its own "mastered" mark
        and its row's locked state would visibly contradict each
        other), or if the depth of the concept node it's listed under
        is at least the depth of the concept of ``next_question()``'s
        own pick -- deeper or equal is always selectable (pool
        siblings are equal depth), shallower is included but not.
        Deliberately *not* based on ``current_qid``/the displayed
        question: that reflects where the student is looking, not how
        far they've actually progressed, and progress is what this
        gate is meant to track -- otherwise, reviewing an old mastered
        question would change what counts as reachable, and mastering
        the last question in a concept wouldn't unlock the next one
        until the student happened to navigate away from it. With no
        ``next_question()`` pick at all (nothing to practice, or
        everything mastered), or if it teaches no concept of its own,
        every question is selectable -- there's nothing left to be
        "ahead of". Under ``self._lib.practice_mode``, every question
        is selectable unconditionally -- its own separate gate here,
        distinct from :func:`pblearn.session.unlocked`, needs the
        same override since this method never calls ``unlocked()``
        itself.

        Empty (``{"roots": []}``) if no goals are set.
        """
        self._ensure_ready()

        if not self._store.goals:
            return {"roots": []}

        plan = build_plan(
            self._lib,
            self._store.goals,
            mastered_set(self._store, self._lib),
            struggling_set(self._store, self._lib),
            last_attempt_map(self._store, self._lib),
            require_full_pools=self._lib.require_full_pools,
        )
        summary = summarize_by_concepts(self._lib, plan)
        depths = concept_depths(summary)

        roots_for_tree = summary.roots
        children_of = summary.concept_edges

        if inverted:
            all_concepts = []  # DFS over the real (forward) graph

            def collect(c):
                """Visit c and its own prerequisites, depth-first,
                recording each concept at most once, in visit order.
                """
                if c in all_concepts:
                    return

                all_concepts.append(c)
                for p in summary.concept_edges.get(c, []):
                    collect(p)

            for r in summary.roots:
                collect(r)

            dependents = {}
            for c in all_concepts:
                for p in summary.concept_edges.get(c, []):
                    dependents.setdefault(p, []).append(c)

            roots_for_tree = [
                c for c in all_concepts if not summary.concept_edges.get(c)
            ]
            children_of = dependents

        next_qid = next_question(self._store, self._lib)
        current = current_qid if current_qid is not None else next_qid

        next_depth = None
        if next_qid is not None and self._lib.questions[next_qid].teaches:
            next_depth = max(
                depths.get(c, 0) for c in self._lib.questions[next_qid].teaches
            )

        seen = set()

        def build_node(concept):
            """Recursively build one concept's tree node, or a
            lightweight duplicate marker if already built once.
            """
            if concept in seen:
                return {"name": concept, "duplicate": True}

            seen.add(concept)
            depth = depths.get(concept, 0)
            qids = summary.concept_questions.get(concept, [])
            marks = {
                qid: status_mark(self._store, self._lib, qid) for qid in qids
            }
            done = sum(1 for m in marks.values() if m == "✓")
            max_providers = len(providers(self._lib, concept))

            return {
                "name": concept,
                "done": done,
                "total": len(qids),
                "depth": depth,
                "poolable": max_providers > 1,
                "max_providers": max_providers,
                "questions": [
                    {
                        "id": qid,
                        "title": self._lib.questions[qid].title,
                        "mark": marks[qid],
                        "current": qid == current,
                        "selectable": (
                            self._lib.practice_mode
                            or marks[qid] == "✓"
                            or next_depth is None
                            or depth >= next_depth
                        ),
                    }
                    for qid in qids
                ],
                "children": [
                    build_node(c) for c in children_of.get(concept, [])
                ],
            }

        return {"roots": [build_node(r) for r in roots_for_tree]}

    def get_question(self, qid):
        """Return a specific question's payload directly, bypassing
        ``next_question`` -- used when a Plan-pane tree row is
        clicked. Same JSON shape, and the same answer-key omission,
        as :meth:`get_current`.
        """
        self._ensure_ready()

        return _question_payload(self._lib.questions[qid], self._lib)

    def get_goals(self):
        """Return the current goal names, in the order they were
        added.
        """
        self._ensure_ready()

        return list(self._store.goals)

    def add_goal(self, name):
        """Validate and add a goal, matching ``goal add``'s own
        checks exactly: a plain name must resolve via ``lib.expand``;
        an explicit ``"N of name"`` pool goal needs at least N
        providers instead. Adding an already-present goal is a
        harmless no-op, same as the CLI.

        Returns ``{"ok": bool, "error": str|None}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        count, plain = parse_requirement(name)

        try:
            if name.strip() == plain:
                self._lib.expand(name)
            else:
                opts = providers(self._lib, plain)
                if count > len(opts):
                    raise LibraryError(
                        "goal %r requires %d of %r but only %d "
                        "available" % (name, count, plain, len(opts))
                    )
        except LibraryError as e:
            return {"ok": False, "error": str(e)}

        if name not in self._store.goals:
            self._store.goals.append(name)
        self._store.save()

        return {"ok": True, "error": None}

    def remove_goal(self, name):
        """Remove a goal; removing one that isn't present is a
        harmless no-op, matching the CLI.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        self._store.data["goals"] = [g for g in self._store.goals if g != name]
        self._store.save()

        return {"ok": True}

    def _pool_name(self, g):
        """The concept an explicit pool goal names, or None."""
        _, name = parse_requirement(g)
        return name if g.strip() != name else None

    def get_pool_goals(self):
        """Return the current explicit pool overrides as
        ``[{"name", "count"}, ...]``, sorted by concept name --
        an override is just an explicit pool goal (``"N of
        concept"``), the same one `plan copy`/`save`/`use` already
        carry along with no pool-specific code of their own; see
        :func:`pblearn.graph.build_plan`'s own docstring for how a
        nested ``requires:`` pool picks one up.
        """
        self._ensure_ready()

        entries = [
            {"name": self._pool_name(g), "count": parse_requirement(g)[0]}
            for g in self._store.goals
            if self._pool_name(g)
        ]
        return sorted(entries, key=lambda e: e["name"])

    def set_pool_goal(self, name, n, recursive=False):
        """Set a pool override to ``n``.

        Without ``recursive``, ``name`` is a concept and only it is
        set, to exactly ``n`` (an error if that exceeds its own
        provider count). With ``recursive``, ``name`` is any valid
        goal form (question id, module, or concept); every concept
        with more than one provider that
        :func:`~pblearn.graph.prerequisite_concepts` finds in
        ``name``'s own closure is set too -- pooled or not already,
        since "recursive" means turning every prerequisite concept
        into a pool of ``n``, not only resizing ones content already
        wrote that way. If ``name`` is itself a concept (not just a
        question id or module), it is swept too -- recursive sets
        the whole subtree including its own root, not just what's
        beneath it. Each concept found, root included, is capped at
        its own provider count instead of erroring, since a single
        ``n`` rarely fits every concept in a tree of different
        sizes. Either way, any existing override for an affected
        concept is replaced, not duplicated.

        Returns ``{"ok", "error"}``; a recursive call that finds
        nothing with more than one provider to pool (``name``
        included) is reported as an error too (mirroring the CLI's
        own message) rather than silently leaving the goal list
        unchanged, since nothing else would otherwise tell the
        caller the checkbox had no effect.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        try:
            if recursive:
                plan = build_plan(
                    self._lib,
                    [name],
                    mastered_set(self._store, self._lib),
                    struggling_set(self._store, self._lib),
                    last_attempt_map(self._store, self._lib),
                    require_full_pools=self._lib.require_full_pools,
                )
                found = prerequisite_concepts(self._lib, plan)
                if name in self._lib.concepts:
                    found = found | {name}
                counts = {
                    c: min(n, len(providers(self._lib, c)))
                    for c in found
                    if len(providers(self._lib, c)) > 1
                }
                if not counts:
                    return {
                        "ok": False,
                        "error": "No prerequisite concepts with more "
                        "than one provider found in %r's "
                        "prerequisites." % name,
                    }
            else:
                opts = providers(self._lib, name)
                if n > len(opts):
                    return {
                        "ok": False,
                        "error": "%r requires %d but only %d "
                        "available" % (name, n, len(opts)),
                    }
                counts = {name: n}
        except LibraryError as e:
            return {"ok": False, "error": str(e)}

        goals = [
            g for g in self._store.goals if self._pool_name(g) not in counts
        ]
        goals += [
            "%d of %s" % (count, concept)
            for concept, count in sorted(counts.items())
        ]
        self._store.data["goals"] = goals
        self._store.save()

        return {"ok": True, "error": None}

    def remove_pool_goal(self, name):
        """Remove the override for one concept, reverting it to
        content's own count. A no-op if none exists.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        self._store.data["goals"] = [
            g for g in self._store.goals if self._pool_name(g) != name
        ]
        self._store.save()

        return {"ok": True}

    def clear_pool_goals(self):
        """Remove every explicit pool override."""
        refused = self._refuse_if_clone()
        if refused:
            return refused

        self._store.data["goals"] = [
            g for g in self._store.goals if not self._pool_name(g)
        ]
        self._store.save()

        return {"ok": True}

    def get_plans(self):
        """Return every saved plan as ``{"name", "goals", "active"}``,
        sorted by name, matching ``plan list``'s display.
        """
        self._ensure_ready()

        return [
            {
                "name": name,
                "goals": list(goals),
                "active": name == self._store.active,
            }
            for name, goals in sorted(self._store.plans.items())
        ]

    def new_plan(self, name, force=False):
        """Create a new, empty, active plan, clearing current goals.

        Unlike :meth:`save_plan`, which persists the *current* goals
        under a name, this always starts empty -- matching CLI
        ``plan new`` with no goals given, the natural "start a fresh
        plan" action, for a student who already has a plan active and
        wants to begin a different one rather than repurpose it.
        Needs ``force=True`` to overwrite any existing plan of that
        name (stricter than :meth:`save_plan`'s rule: unlike saving,
        creating "new" never gets a free pass for the active plan), or
        to discard unsaved current goals (no active plan right now,
        but there are current goals) -- exactly ``plan new``'s own
        guards, checked in the same order the CLI checks them.

        Returns ``{"ok", "error", "needs_force"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        if not _PLAN_NAME.match(name):
            return {
                "ok": False,
                "error": "Plan names use letters, digits, '_', " "'.' and '-'.",
                "needs_force": False,
            }

        if name in self._store.plans and not force:
            return {
                "ok": False,
                "error": "A plan named %r already exists." % name,
                "needs_force": True,
            }

        if self._store.active is None and self._store.goals and not force:
            return {
                "ok": False,
                "error": "Current goals aren't saved. Starting a new "
                "plan will discard them.",
                "needs_force": True,
            }

        self._store.new_plan(name, [])

        return {"ok": True, "error": None, "needs_force": False}

    def save_plan(self, name, force=False):
        """Save the current goals as a named plan.

        Works for both a brand-new name and overwriting an existing
        one (``Store.save_plan(name, None)`` already handles both, the
        same as CLI ``plan save``). Overwriting a plan other than the
        currently active one needs ``force=True`` -- saving over the
        active plan is treated as just an update, same as the CLI.

        Returns ``{"ok", "error", "needs_force"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        if not _PLAN_NAME.match(name):
            return {
                "ok": False,
                "error": "Plan names use letters, digits, '_', " "'.' and '-'.",
                "needs_force": False,
            }

        replaces = name in self._store.plans and name != self._store.active
        if replaces and not force:
            return {
                "ok": False,
                "error": "A plan named %r already exists." % name,
                "needs_force": True,
            }

        self._store.save_plan(name, None)

        return {"ok": True, "error": None, "needs_force": False}

    def use_plan(self, name, force=False):
        """Make a saved plan active.

        Refuses to discard unsaved current goals unless ``force=True``
        -- there is no active plan right now, but there are current
        goals -- exactly ``plan use``'s own guard (not a comparison
        against the active plan's own saved goals).

        Returns ``{"ok", "error", "needs_force"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        if name not in self._store.plans:
            return {
                "ok": False,
                "error": "No plan named %r." % name,
                "needs_force": False,
            }

        if self._store.active is None and self._store.goals and not force:
            return {
                "ok": False,
                "error": "Current goals aren't saved. Switching "
                "plans will discard them.",
                "needs_force": True,
            }

        self._store.use_plan(name)

        return {"ok": True, "error": None, "needs_force": False}

    def copy_plan(self, src, dst, force=False):
        """Copy a saved plan's goals into another, independent plan.

        DST becomes a snapshot of SRC's current goals; mastery is
        shared by question id, not by plan, so nothing else needs
        copying. Overwriting an existing DST other than the currently
        active plan needs ``force=True`` -- :meth:`save_plan`'s
        leniency rule (a free pass for the active plan), not
        :meth:`new_plan`'s stricter one -- matching CLI ``plan
        copy``'s own guard exactly.

        Returns ``{"ok", "error", "needs_force"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        if src not in self._store.plans:
            return {
                "ok": False,
                "error": "No plan named %r." % src,
                "needs_force": False,
            }

        if src == dst:
            return {
                "ok": False,
                "error": "SRC and DST must be different plan names.",
                "needs_force": False,
            }

        if not _PLAN_NAME.match(dst):
            return {
                "ok": False,
                "error": "Plan names use letters, digits, '_', " "'.' and '-'.",
                "needs_force": False,
            }

        replaces = dst in self._store.plans and dst != self._store.active
        if replaces and not force:
            return {
                "ok": False,
                "error": "A plan named %r already exists." % dst,
                "needs_force": True,
            }

        self._store.copy_plan(src, dst)

        return {"ok": True, "error": None, "needs_force": False}

    def delete_plan(self, name):
        """Delete a saved plan; no force needed, matching the CLI.

        Returns ``{"ok", "error"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        if name not in self._store.plans:
            return {"ok": False, "error": "No plan named %r." % name}

        self._store.delete_plan(name)

        return {"ok": True, "error": None}

    def get_settings(self):
        """Return the current home directory and its module-search
        settings (or their defaults, if unset).
        """
        self._ensure_ready()

        home = self._store.home

        return {
            "home": home,
            "module_paths": rc_module_paths(home),
            "include_bundled": rc_bool(home, "modules.include_bundled", True),
        }

    def get_mastery_settings(self):
        """Return the current home-wide mastery override and
        require-full-pools flag (or their defaults, if unset).

        Reads them straight from ``self._lib`` (already resolved by
        ``load_library``) rather than re-reading ``.pblearnrc``
        directly here -- for a locked clone these are always at
        their compiled-in defaults, for the same reason
        ``save_mastery_settings`` below is refused for one.
        """
        self._ensure_ready()

        return {
            "mastery_override": self._lib.mastery_override,
            "require_full_pools": self._lib.require_full_pools,
        }

    def save_mastery_settings(self, mastery_override, require_full_pools):
        """Persist ``mastery.override``/``pool.require_full`` into
        ``.pblearnrc`` (merging with whatever else is already set
        there) and reload the library immediately, so the change
        takes effect without needing to relaunch.

        ``mastery_override`` of ``None`` clears the setting (see
        :func:`pblearn.rc.remove_rc` -- an empty string would leave
        the key present with a value ``rc_int`` can't parse, not the
        same as it being unset). Returns ``{"ok", "error"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        if mastery_override is not None and (
            not isinstance(mastery_override, int)
            or isinstance(mastery_override, bool)
            or mastery_override < 1
        ):
            # The frontend's own number input already rejects this,
            # but this mirrors cli._mastery_action's "set" validation
            # so a bad value can never reach .pblearnrc from here
            # either -- the one spot that writes it is this method.
            return {"ok": False, "error": "N must be a whole number >= 1."}

        home = self._store.home

        try:
            if mastery_override is None:
                remove_rc(home, ["mastery.override"])
            else:
                write_rc(home, {"mastery.override": str(mastery_override)})

            write_rc(
                home,
                {"pool.require_full": str(bool(require_full_pools)).lower()},
            )
            self._lib = load_library(
                default_paths(home), only=default_only(), home=home
            )
        except (LibraryError, RCError, OSError) as e:
            return {"ok": False, "error": str(e)}

        return {"ok": True, "error": None}

    def get_handwritten_similarity_settings(self):
        """Return the current home-wide ``ocr.min_similarity``
        (0-100 percent), straight from ``self._lib`` (already
        resolved by ``load_library``, defaulting to 0 if unset) --
        the same "read from ``self._lib``, not ``.pblearnrc``
        directly" reasoning as :meth:`get_mastery_settings`, so this
        is always correctly 0 (unconfigurable) for a locked clone.
        """
        self._ensure_ready()

        return {"min_similarity": self._lib.min_similarity}

    def save_handwritten_similarity_settings(self, min_similarity):
        """Persist ``ocr.min_similarity`` into ``.pblearnrc`` and
        reload the library immediately, so the change takes effect
        without needing to relaunch. Returns ``{"ok", "error"}``.

        Unlike ``mastery_override``, there is no ``None``/"unset"
        case to thread through here -- 0 is already a perfectly
        valid, meaningful value (it's the compiled-in default; see
        ``ocr.DEFAULT_MIN_SIMILARITY``), not a sentinel, so the
        frontend's own number input always sends a concrete 0-100
        int and this always writes it literally.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        if (
            not isinstance(min_similarity, int)
            or isinstance(min_similarity, bool)
            or not 0 <= min_similarity <= 100
        ):
            # The frontend's own number input already rejects this,
            # but this mirrors cli._similarity_action's "set"
            # validation so a bad value can never reach .pblearnrc
            # from here either -- the one spot that writes it is
            # this method.
            return {
                "ok": False,
                "error": "N must be a whole number from 0 to 100.",
            }

        home = self._store.home

        try:
            write_rc(home, {"ocr.min_similarity": str(min_similarity)})
            self._lib = load_library(
                default_paths(home), only=default_only(), home=home
            )
        except (LibraryError, RCError, OSError) as e:
            return {"ok": False, "error": str(e)}

        return {"ok": True, "error": None}

    def get_code_handwritten_settings(self):
        """Return the current home-wide code_handwritten setting as
        ``{concept: count}`` (``count`` a non-negative int or the
        literal ``"all"``), straight from ``self._lib`` (already
        resolved by ``load_library``), empty if none is set.
        """
        self._ensure_ready()

        return dict(self._lib.code_handwritten)

    def get_code_handwritten_shortfalls(self):
        """Return the current home-wide code_handwritten shortfalls
        as ``{concept: {"requested", "available"}}``, straight from
        ``self._lib`` (already resolved by ``load_library``), empty
        if none exist.

        Lets the frontend re-show its shortfall dialog on "Apply
        settings and exit" even when the Code-questions section
        itself wasn't touched this time (so ``save_code_handwritten_settings``
        never runs to report one directly) -- a shortfall saved in an
        earlier session is still a standing problem until the count
        or the eligible questions change, not something a single
        dismissed dialog should hide from every later Apply.
        """
        self._ensure_ready()

        return dict(self._lib.code_handwritten_shortfalls)

    def get_code_handwritten_eligible_counts(self):
        """Return ``{concept: count}`` -- how many of each concept's
        own ``code`` questions are actually eligible for this
        feature (``type == "code"`` and ``teaches`` has exactly one
        entry; see
        :meth:`pblearn.library.Library.code_handwritten_candidates`),
        so the frontend can show "N (of M eligible)" while a count is
        being configured. Distinct from :meth:`get_concept_type_counts`'s
        raw ``code`` count, which also includes questions that teach
        more than one concept and so are never eligible here.
        """
        self._ensure_ready()

        return {
            concept: len(self._lib.code_handwritten_candidates(concept))
            for concept in self._lib.concepts
        }

    def save_code_handwritten_settings(self, mix):
        """Persist ``mix`` (``{concept: count}``, ``count`` a
        non-negative int or the literal ``"all"``) as
        ``code_handwritten.<concept>`` entries into ``.pblearnrc`` --
        replacing the entire setting, not merging with what's already
        configured, since the frontend always sends its complete
        staged list (see ``app.js``'s code_handwritten section) --
        and reload the library immediately, which recomputes
        ``lib.code_handwritten_ids``/``lib.code_handwritten_shortfalls``.
        A concept missing from ``mix`` that was previously configured
        is cleared.

        Returns ``{"ok", "error", "shortfalls"}`` -- ``shortfalls``
        is the freshly-reloaded ``lib.code_handwritten_shortfalls``
        (``{}`` on failure), so the frontend can show a dialog for any
        concept whose configured count exceeds how many eligible
        questions it actually has, without a second round trip.
        """
        refused = self._refuse_if_clone()
        if refused:
            refused["shortfalls"] = {}
            return refused

        for concept, count in mix.items():
            if count == "all":
                continue

            if (
                not isinstance(count, int)
                or isinstance(count, bool)
                or count < 0
            ):
                return {
                    "ok": False,
                    "error": "count for %r must be a non-negative "
                    "integer or 'all'." % concept,
                    "shortfalls": {},
                }

        home = self._store.home

        try:
            previously = set(rc_code_handwritten(home))
            remove_rc(
                home,
                [
                    "code_handwritten.%s" % concept
                    for concept in previously - set(mix)
                ],
            )
            write_rc(
                home,
                {
                    "code_handwritten.%s" % concept: str(count)
                    for concept, count in mix.items()
                },
            )
            self._lib = load_library(
                default_paths(home), only=default_only(), home=home
            )
        except (LibraryError, RCError, OSError) as e:
            return {"ok": False, "error": str(e), "shortfalls": {}}

        return {
            "ok": True,
            "error": None,
            "shortfalls": self._lib.code_handwritten_shortfalls,
        }

    def get_practice_mode(self):
        """Return the current home-wide practice-mode flag (or its
        default, if unset).

        Reads it straight from ``self._lib`` (already resolved by
        ``load_library``) rather than re-reading ``.pblearnrc``
        directly here -- for a locked clone it's always at its
        compiled-in default, for the same reason
        ``save_practice_mode`` below is refused for one.
        """
        self._ensure_ready()

        return {"practice_mode": self._lib.practice_mode}

    def save_practice_mode(self, enabled):
        """Persist ``practice.mode`` into ``.pblearnrc`` and reload
        the library immediately, so the change takes effect without
        needing to relaunch.

        Returns ``{"ok", "error"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        home = self._store.home

        try:
            write_rc(home, {"practice.mode": str(bool(enabled)).lower()})
            self._lib = load_library(
                default_paths(home), only=default_only(), home=home
            )
        except (LibraryError, RCError, OSError) as e:
            return {"ok": False, "error": str(e)}

        return {"ok": True, "error": None}

    def get_mc_randomize(self):
        """Return the current home-wide mc-choice-randomization flag
        (or its default, if unset).

        Reads it straight from ``self._lib`` (already resolved by
        ``load_library``) rather than re-reading ``.pblearnrc``
        directly here -- for a locked clone it's always at its
        compiled-in default, for the same reason
        ``save_mc_randomize`` below is refused for one.
        """
        self._ensure_ready()

        return {"randomize_mc_choices": self._lib.randomize_mc_choices}

    def save_mc_randomize(self, enabled):
        """Persist ``mc.randomize_choices`` into ``.pblearnrc`` and
        reload the library immediately, so the change takes effect
        without needing to relaunch.

        Returns ``{"ok", "error"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        home = self._store.home

        try:
            write_rc(home, {"mc.randomize_choices": str(bool(enabled)).lower()})
            self._lib = load_library(
                default_paths(home), only=default_only(), home=home
            )
        except (LibraryError, RCError, OSError) as e:
            return {"ok": False, "error": str(e)}

        return {"ok": True, "error": None}

    def get_learn_more_settings(self):
        """Return the current home-wide learn_more-on-wrong/-right
        flags (or their defaults, if unset).

        Reads them straight from ``self._lib`` (already resolved by
        ``load_library``) rather than re-reading ``.pblearnrc``
        directly here -- for a locked clone both are always at their
        compiled-in default, for the same reason
        ``save_learn_more_settings`` below is refused for one.
        """
        self._ensure_ready()

        return {
            "learn_more_on_wrong": self._lib.learn_more_on_wrong,
            "learn_more_on_right": self._lib.learn_more_on_right,
        }

    def save_learn_more_settings(self, on_wrong, on_right):
        """Persist ``learn_more.on_wrong``/``learn_more.on_right``
        into ``.pblearnrc`` and reload the library immediately, so
        the change takes effect without needing to relaunch.

        Returns ``{"ok", "error"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        home = self._store.home

        try:
            write_rc(
                home,
                {
                    "learn_more.on_wrong": str(bool(on_wrong)).lower(),
                    "learn_more.on_right": str(bool(on_right)).lower(),
                },
            )
            self._lib = load_library(
                default_paths(home), only=default_only(), home=home
            )
        except (LibraryError, RCError, OSError) as e:
            return {"ok": False, "error": str(e)}

        return {"ok": True, "error": None}

    def get_type_mix_settings(self):
        """Return the current home-wide type_mix setting as
        ``{concept: {type: weight}}``, straight from ``self._lib``
        (already resolved by ``load_library``), empty if none is set.
        """
        self._ensure_ready()

        return dict(self._lib.type_mix)

    def get_concept_type_counts(self):
        """Return ``{concept: {type: count}}`` for every concept that
        has at least one provider -- how many questions of each
        *authored* type (never the effective type a per-concept
        ``code_handwritten`` count can remap) each concept actually
        has, so the frontend can show sensible numbers while a mix is
        being configured (e.g. warning that a type has 0 providers).
        """
        self._ensure_ready()

        counts = {}
        for concept, qids in self._lib.concepts.items():
            by_type = {}
            for qid in qids:
                t = self._lib.questions[qid].type
                by_type[t] = by_type.get(t, 0) + 1
            counts[concept] = by_type

        return counts

    def save_type_mix_settings(self, mix):
        """Persist ``mix`` (``{concept: {type: weight}}``) as
        ``type_mix.<concept>`` entries into ``.pblearnrc`` -- replacing
        the entire setting, not merging with what's already configured,
        since the frontend always sends its complete staged list (see
        ``app.js``'s type-mix section) -- and reload the library
        immediately. A concept missing from ``mix`` that was
        previously configured is cleared. Returns ``{"ok", "error"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        for concept, weights in mix.items():
            if not weights:
                return {
                    "ok": False,
                    "error": "%r needs at least one type=weight." % concept,
                }

            for qtype, weight in weights.items():
                if qtype not in TYPES:
                    return {
                        "ok": False,
                        "error": "unknown question type %r." % qtype,
                    }

                if not isinstance(weight, (int, float)) or weight <= 0:
                    return {
                        "ok": False,
                        "error": "weight for %r must be a positive "
                        "number." % qtype,
                    }

        home = self._store.home

        try:
            previously = set(rc_type_mix(home))
            remove_rc(
                home,
                ["type_mix.%s" % concept for concept in previously - set(mix)],
            )
            write_rc(
                home,
                {
                    "type_mix.%s"
                    % concept: ",".join(
                        "%s=%g" % (t, w) for t, w in weights.items()
                    )
                    for concept, weights in mix.items()
                },
            )
            self._lib = load_library(
                default_paths(home), only=default_only(), home=home
            )
        except (LibraryError, RCError, OSError) as e:
            return {"ok": False, "error": str(e)}

        return {"ok": True, "error": None}

    def get_about(self):
        """Return the About window's content: project name, version,
        the Credits page's own prose, the full BSD 3-Clause license
        text -- read from pblearn/about/'s own package-internal
        copies of ``docs/credits.rst`` and ``LICENSE`` (see
        ``_ABOUT_DIR``), not those files directly -- and the conda
        environment this process is actually running in, if any (see
        ``conda_env_info()``; ``conda_env_name``/``conda_env_path``
        are both ``None`` when not running inside one), the same
        pairing ``pblearn env`` reports on the command line.
        """
        with open(
            os.path.join(_ABOUT_DIR, "credits.rst"), encoding="utf-8"
        ) as f:
            # Drop the RST title and its "===" underline; what's left
            # (after stripping the blank line between them and the
            # prose) is just the prose itself.
            credits = "\n".join(f.read().splitlines()[2:]).strip()

        with open(os.path.join(_ABOUT_DIR, "LICENSE"), encoding="utf-8") as f:
            license_text = f.read().strip()

        conda_env_name, conda_env_path = conda_env_info()

        return {
            "name": "pblearn",
            "version": __version__,
            "credits": credits,
            "license": license_text,
            "conda_env_name": conda_env_name,
            "conda_env_path": conda_env_path,
        }

    def open_docs(self):
        """Open pblearn's publicly hosted documentation index
        (``_DOCS_URL``) in the user's default browser via the
        stdlib's own ``webbrowser.open()`` -- fits pblearn's
        stdlib-only philosophy exactly, the same reason About reads
        its own package-internal file copies instead of adding a
        dependency.

        Checks reachability first, with a real request against
        ``_DOCS_URL`` itself (not just "is there some internet") --
        if that fails for any reason (no connection, DNS failure,
        a timeout), the browser is never opened at all and
        ``{"ok": False}`` is returned instead, so the frontend can
        show its own clear "internet access is needed" message
        rather than a browser window popping up to its own generic
        "can't reach this page" error for no apparent reason.
        """
        try:
            urllib.request.urlopen(_DOCS_URL, timeout=3)
        except Exception:
            return {"ok": False}

        webbrowser.open(_DOCS_URL)

        return {"ok": True}

    def pick_directory(self):
        """Open a native "choose a folder" dialog; return the picked
        path, or None if cancelled.

        One generic method, reused by the frontend both for picking a
        new home directory and for adding a module search directory --
        the dialog itself doesn't care which it's for.
        """
        import webview

        paths = self._window.create_file_dialog(
            dialog_type=webview.FileDialog.FOLDER
        )

        return paths[0] if paths else None

    def pick_file(self, file_types=None):
        """Open a native "open file" dialog; return the chosen path,
        or None if cancelled.

        Generic, like :meth:`pick_directory` but for a file --
        currently used for picking a roster JSON file (see
        :meth:`verify_certificate` below); ``file_types`` is the same
        pywebview filter-string tuple :meth:`upload_code_handwritten`
        passes inline, exposed here as a parameter instead so this
        one method can be reused for any file-picking need, not just
        that one.
        """
        import webview

        paths = self._window.create_file_dialog(
            dialog_type=webview.FileDialog.OPEN,
            file_types=tuple(file_types) if file_types else (),
        )

        return paths[0] if paths else None

    def pick_certificate_file(self):
        """Open a file dialog for a certificate PNG and decode its
        embedded envelope.

        Returns the envelope string, or None if the dialog was
        cancelled. Raises ValueError (surfaced to the frontend as a
        rejected call, the same as :meth:`upload_code_handwritten`'s
        OcrError) if the chosen file has no embedded envelope --
        i.e. it isn't a pblearn certificate, or it was stripped.
        """
        import webview

        paths = self._window.create_file_dialog(
            dialog_type=webview.FileDialog.OPEN,
            file_types=(
                "PNG certificate (*.png)",
                "All files (*.*)",
            ),
        )
        if not paths:
            return None

        return badge.read_envelope_from_png(paths[0])

    def pick_certificate_files(self):
        """Open a multi-select file dialog for one or more certificate
        PNGs and decode each one's embedded envelope.

        Unlike :meth:`pick_certificate_file`, this never raises for a
        bad file -- one corrupt or non-certificate PNG among many
        chosen shouldn't abort the whole pick. Returns a list of
        ``{"path", "envelope", "error"}`` (one per chosen file, in
        the order chosen; ``envelope`` is None and ``error`` is set
        if that one file's embedded envelope couldn't be read), or
        ``[]`` if the dialog was cancelled.
        """
        import webview

        paths = self._window.create_file_dialog(
            dialog_type=webview.FileDialog.OPEN,
            allow_multiple=True,
            file_types=(
                "PNG certificate (*.png)",
                "All files (*.*)",
            ),
        )
        if not paths:
            return []

        rows = []
        for path in paths:
            try:
                envelope = badge.read_envelope_from_png(path)
                rows.append({"path": path, "envelope": envelope, "error": None})
            except (OSError, ValueError) as e:
                rows.append({"path": path, "envelope": None, "error": str(e)})

        return rows

    def verify_certificate(self, envelope, roster_path):
        """Check a pasted/decoded certificate envelope's signature
        against a roster file.

        A thin wrapper around :func:`pblearn.verify.verify_certificate`
        -- stateless, like :meth:`get_about`/:meth:`pick_directory`,
        so it needs no :meth:`_ensure_ready` guard and works
        regardless of auth state. Returns its ``{"ok", "error",
        "payload"}`` dict unchanged.
        """
        return verify.verify_certificate(
            envelope=envelope, roster_path=roster_path
        )

    def save_text_file(self, content, default_filename="pblearn.txt"):
        """Open a native "save" dialog and write ``content`` (plain
        text) to the chosen path, appending ``.txt`` if the typed
        name has no extension.

        Generic, like :meth:`pick_file` -- used here for downloading
        a verify-certificate result, but not specific to it. Returns
        ``{"ok", "error", "path"}``, the same shape
        :meth:`generate_certificate`'s own save dialog returns;
        ``path`` is None if the dialog was cancelled.
        """
        import webview

        paths = self._window.create_file_dialog(
            dialog_type=webview.FileDialog.SAVE,
            save_filename=default_filename,
        )
        if not paths:
            return {"ok": True, "error": None, "path": None}

        path = paths[0]
        if "." not in os.path.basename(path):
            path += ".txt"

        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

        return {"ok": True, "error": None, "path": path}

    def save_verify_results_spreadsheet(
        self, results, default_filename="pblearn-verify-results.xlsx"
    ):
        """Open a native "save" dialog and write a batch of
        verify-certificate results as a real Excel workbook.

        ``results`` is a list of ``{"label", "ok", "error",
        "payload"}`` dicts -- exactly what the frontend already has
        after running :meth:`verify_certificate` over a queue of
        certificates, plus the label it tracked for each one itself
        (a filename, or "Pasted certificate N"). One row per result,
        its own ``label`` always in the File column first: a failed
        one then writes ``"ERROR: <error>"`` into the Clone column
        and leaves the rest blank, so a tampered or otherwise-
        rejected certificate is never silently dropped from the
        record; a successful one writes ``clone_id``, ``plan_id``,
        the signed date, how many questions were mastered, the
        mastered questions themselves, the fully-mastered-concepts
        tree, and any frozen settings -- each its own column, the
        tree and settings each as one multi-line cell via
        :func:`pblearn.verify.render_mastered_concepts`.

        ``openpyxl`` is imported lazily, here only, the same
        precedent ``cryptography``/``badge.py``'s ``qrcode``/
        ``Pillow`` already set -- this is the one method that needs
        it, not pblearn as a whole. Returns ``{"ok", "error",
        "path"}``, the same shape :meth:`save_text_file` already
        uses; ``path`` is None if the dialog was cancelled.
        """
        import webview
        from openpyxl import Workbook

        paths = self._window.create_file_dialog(
            dialog_type=webview.FileDialog.SAVE,
            save_filename=default_filename,
        )
        if not paths:
            return {"ok": True, "error": None, "path": None}

        path = paths[0]
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"

        wb = Workbook()
        ws = wb.active
        ws.title = "Verify results"
        ws.append(
            [
                "File",
                "Clone",
                "Plan",
                "Signed",
                "Mastered",
                "Mastered questions",
                "Fully mastered concepts",
                "Settings",
            ]
        )

        for row in results:
            if not row["ok"]:
                ws.append([row["label"], "ERROR: %s" % row["error"]])
                continue

            payload = row["payload"]
            signed = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(payload["timestamp"])
            )
            mastered = payload["mastered"]
            concept_lines = verify.render_mastered_concepts(
                payload.get("mastered_concepts") or []
            )
            settings = payload.get("settings") or {}
            settings_lines = [
                "%s: %s" % (key, settings[key]) for key in sorted(settings)
            ]

            ws.append(
                [
                    row["label"],
                    payload["clone_id"],
                    payload["plan_id"],
                    signed,
                    len(mastered),
                    ", ".join(mastered),
                    "\n".join(concept_lines),
                    "\n".join(settings_lines),
                ]
            )

        wb.save(path)

        return {"ok": True, "error": None, "path": path}

    def mint_clones(
        self,
        count,
        out_dir,
        zip_bundles=False,
        passwords_file=None,
        no_password=False,
    ):
        """Mint ``count`` password-locked clone bundles of the
        current session's active plan -- the same thing ``pblearn
        mint --plan active`` does, from inside the window.

        Refused for a locked clone, the same category as
        :meth:`save_module_settings`: this mints clones *of* the
        current session, and needs the teacher's own real
        ``self._lib``/``self._store`` to do it, neither of which a
        clone has anything meaningful to offer. The roster is always
        written as ``pblearn-roster.json`` inside ``out_dir`` --
        unlike :func:`pblearn.mint.mint_clones`'s own default, which
        resolves against the *process's* current working directory
        (meaningless to someone using a window), this is the only
        sensible default for a GUI caller. ``passwords_file``, if
        given (picked via the already-generic :meth:`pick_file`,
        same as the roster picker in :meth:`verify_certificate`'s own
        modal), is used in order instead of generating random
        passwords -- ``mint_clones`` itself already raises
        ``MintError`` cleanly if it runs out before ``count`` is
        reached. ``no_password`` mints with a fixed, empty password
        instead (see :func:`pblearn.mint.mint_clones`'s own
        docstring), which also forces certificate generation off for
        the resulting bundle(s) -- there's no separate GUI control
        for disabling certificates independently of this, mirroring
        the CLI's own ``--no-password`` always implying
        ``--no-certificate``. Returns ``{"ok", "error", "rows",
        "roster_path"}`` -- ``rows`` is the same list of roster rows
        ``mint_clones`` itself returns (``clone_id``, ``password``
        -- ``None`` when ``no_password``, ``public_key``, ``plan_id``,
        ``minted_at``, ``bundle_path``, ``no_password``,
        ``certificate_enabled``).
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        roster_path = os.path.join(out_dir, mint.DEFAULT_ROSTER)

        try:
            rows = mint.mint_clones(
                self._lib,
                self._store,
                "active",
                out_dir,
                count,
                passwords_file=passwords_file,
                roster_path=roster_path,
                zip_bundles=zip_bundles,
                no_password=no_password,
            )
        except (LibraryError, mint.MintError) as e:
            return {
                "ok": False,
                "error": str(e),
                "rows": [],
                "roster_path": None,
            }

        return {
            "ok": True,
            "error": None,
            "rows": rows,
            "roster_path": roster_path,
        }

    def generate_certificate(self):
        """Sign the clone's current mastery state and save it as a
        certificate PNG via a native "save" file dialog.

        Requires ``is_clone`` and ``authenticated`` -- there's no
        private key to sign with, and nothing meaningful to certify,
        for an ordinary (non-clone) home. Also refused when
        ``clone_meta["certificate_enabled"]`` is false (a clone
        minted with ``--no-password``, whose signing key is shared
        across every copy of the same mint) -- there, signing
        wouldn't actually be meaningless, just untrustworthy, so it's
        refused on purpose rather than silently producing a
        certificate that looks real. Returns ``{"ok", "error",
        "path"}``; ``path`` is None if the dialog was cancelled.
        """
        if not self.is_clone:
            return {
                "ok": False,
                "error": "Only a locked clone can generate a " "certificate.",
                "path": None,
            }

        self._ensure_ready()

        if not self.clone_meta.get("certificate_enabled", True):
            return {
                "ok": False,
                "error": "Certificates are disabled for this clone -- "
                "it was minted without a password, so its signing key "
                "is shared across every copy and can't prove anything "
                "about one specific student.",
                "path": None,
            }

        import webview

        mastered = mastered_set(self._store, self._lib)
        plan = build_plan(
            self._lib,
            self._store.goals,
            mastered,
            struggling_set(self._store, self._lib),
            last_attempt_map(self._store, self._lib),
            require_full_pools=self._lib.require_full_pools,
        )
        summary = summarize_by_concepts(self._lib, plan)
        concept_tree = mastered_concept_tree(summary, mastered)

        payload = badge.build_payload(
            self.clone_meta["clone_id"],
            self.clone_meta["plan_id"],
            mastered,
            mastered_concepts=concept_tree,
            settings=self.frozen_settings,
            practice_mode=self._lib.practice_mode,
        )
        payload_bytes = badge.canonical_bytes(payload)
        private_pem = clone.read_clone_key(self.home, self._key)
        envelope = badge.sign_envelope(payload_bytes, private_pem)

        paths = self._window.create_file_dialog(
            dialog_type=webview.FileDialog.SAVE,
            save_filename="pblearn-certificate.png",
        )
        if not paths:
            return {"ok": True, "error": None, "path": None}

        path = paths[0]
        if not path.lower().endswith(".png"):
            path += ".png"

        badge.render_png(envelope, payload, path)

        return {"ok": True, "error": None, "path": path}

    def change_home(self, path):
        """Switch to a different pblearn data directory, reloading the
        Store and Library from it.

        Builds the new Store/Library before touching anything on
        ``self``, so a bad target (malformed ``.pblearnrc``, unreadable)
        leaves the running session on its previous, working home
        rather than breaking it.

        Returns ``{"ok", "error", "home"}``.
        """
        if self.is_clone:
            return {
                "ok": False,
                "error": "This is a locked clone; its plan and "
                "modules can't be changed.",
                "home": self.home,
            }

        try:
            store, lib = _open_home(path)
        except (LibraryError, RCError, OSError, clone.CloneError) as e:
            return {"ok": False, "error": str(e), "home": self._store.home}

        self._store = store
        self._lib = lib
        self.handwritten_originals = {}

        return {"ok": True, "error": None, "home": self._store.home}

    def open_clone(self, path):
        """Switch this session into a locked clone, pending its own
        password gate -- the in-GUI equivalent of launching with
        ``--home <path> gui`` from the start, for a student who can't
        or shouldn't need a terminal at all.

        Only usable from an *ordinary* (non-clone) session -- a clone
        can never switch into another clone, or back to an ordinary
        home, the same "home is fixed once entered" rule a locked
        clone already has for everything else (see
        :meth:`change_home`'s own refusal). ``path`` must already be
        a locked clone directory; an ordinary directory is refused
        here rather than silently treated as a (nonsensical)
        "unlock" attempt.

        Resets every field :meth:`unlock`/``__init__`` depend on to
        the same clean slate a freshly-launched ``--home <path> gui``
        process would start with -- this method only flips the
        backend's own state; the frontend reloads the page right
        after success, and ``app.js``'s own ``init()`` re-running
        ``get_lock_state()`` against this same, now-reset instance is
        what actually shows the password gate, the exact path a
        CLI-launched clone session already takes.

        Returns ``{"ok", "error"}``.
        """
        if self.is_clone:
            return {
                "ok": False,
                "error": "This is already a locked clone; it can't "
                "open another one.",
            }

        if not clone.is_locked_clone(path):
            return {
                "ok": False,
                "error": "%r is not a locked clone directory." % path,
            }

        self.home = path
        self.is_clone = True
        self.authenticated = False
        self._lib = None
        self._store = None
        self._key = None
        self.clone_meta = None
        self.frozen_settings = None
        self.handwritten_originals = {}
        self._mc_shuffle = {}
        self.dirty_answer = False
        self.dirty_module_settings = False

        return {"ok": True, "error": None}

    def save_module_settings(self, module_paths, include_bundled):
        """Persist ``modules.path``/``modules.include_bundled`` into
        ``.pblearnrc`` (merging with whatever else is already set
        there) and reload the library immediately, so the change takes
        effect without needing to relaunch.

        Returns ``{"ok", "error"}``.
        """
        refused = self._refuse_if_clone()
        if refused:
            return refused

        home = self._store.home
        updates = {
            "modules.path": ", ".join(module_paths),
            "modules.include_bundled": "true" if include_bundled else "false",
        }

        try:
            write_rc(home, updates)
            self._lib = load_library(
                default_paths(home), only=default_only(), home=home
            )
        except (LibraryError, RCError, OSError) as e:
            return {"ok": False, "error": str(e)}

        return {"ok": True, "error": None}

    def set_dirty_state(self, answer_dirty, module_settings_dirty):
        """Mirror the frontend's ``answerDirty``/``moduleSettingsDirty``
        flags, called from ``app.js`` whenever either changes.

        Exists so ``window.events.closing``'s handler (registered in
        ``__main__.py``) can check them before letting the window
        close -- that handler runs synchronously on the GUI thread,
        and calling back into JS (``evaluate_js``) from there would
        risk deadlocking against the same thread it needs to process
        the response on, so it reads these plain attributes instead.
        """
        self.dirty_answer = answer_dirty
        self.dirty_module_settings = module_settings_dirty

    def exit_app(self):
        """Exit pblearn immediately: ``os._exit(0)``, a hard process
        termination -- not ``window.destroy()``, not even
        ``sys.exit()``. This is the third attempt at this one method;
        see below for why the first two (a fixed delay, then a
        ``threading.Event`` + dedicated watcher thread) each looked
        right and then still hung on a real Mac, and why this one
        actually removes the race rather than just further narrowing
        it.

        The underlying problem, confirmed directly from a real Mac
        report of a hang on every exit attempt, then traced through
        pywebview's own source: every js_api call automatically
        delivers its return value back to JS afterward over an
        ``evaluate_js`` round trip (``util.js_bridge_call``, not
        something this method controls, running on a plain,
        non-daemon ``Thread`` it spawns for every single js_api
        call), which needs the webview to still exist when it runs.
        Anything this method does that leads to the window actually
        closing races that delivery -- and loses often enough to
        matter, confirmed directly, twice:

        1. **Destroy synchronously, in this call's own execution**
           (the original design): guaranteed to lose. Scheduling the
           window's close happens *before* `js_bridge_call` gets to
           schedule the return-value delivery, both onto the same GUI
           thread's run loop, so the close is always processed first.
        2. **A fixed delay** (``threading.Timer(0.3, ...)``): a
           guess, not a guarantee, correctly called out directly ("I
           can imagine whether a third-second delay is enough is
           dependent on CPU load") before it ever shipped.
        3. **A ``threading.Event`` + dedicated watcher thread that
           was never itself invoked through the js_api bridge**
           (believed, at the time, to remove the race entirely):
           still raced, in a subtler way this method's own earlier
           docstring missed. Setting the event wakes the watcher
           thread *concurrently* with this call's own thread going on
           to its automatic return-value delivery -- two independent
           threads, each scheduling their own work onto the same GUI
           run loop, with no ordering guarantee between them. Usually
           the calling thread's own immediate continuation wins
           (explaining why this looked fixed under light testing), but
           the watcher thread's wake-up-then-schedule can still win
           the race under different timing -- confirmed directly: the
           same reporting user hit the identical hang again on this
           exact design.

        **Why a hard process exit actually removes the race, not just
        narrows it further**: it doesn't try to win a race against
        `js_bridge_call`'s own continuation at all -- it ends the
        *entire process*, mid-function, before `_call()` (the
        function `js_bridge_call` spawned this call's own thread to
        run) ever gets back from ``func(*func_params)`` to its own
        ``window.evaluate_js(...)`` line. There's no return-value
        delivery left to race against, on any thread, because nothing
        downstream of this call ever executes again. Safe to do
        unconditionally here: the confirm-before-losing-unsaved-work
        question has already been asked and answered, in JS, by the
        time this is ever called (see ``app.js``'s own Exit handler),
        and every attempt is already persisted to disk the moment
        it's recorded (:meth:`pblearn.store.Store.record`), not
        buffered in memory until some graceful shutdown step -- there
        is nothing left for a graceful shutdown to protect.
        """
        os._exit(0)
