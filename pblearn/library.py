"""Loading question modules (possibly from several sources) into one library."""

import hashlib
import json
import os
import random

from . import clone
from .question import (
    parse_question,
    QuestionError,
    DEFAULT_MASTERY,
    HANDWRITTEN_MASTERY,
)
from .rc import (
    RCError,
    rc_bool,
    rc_code_handwritten,
    rc_int,
    rc_module_paths,
    rc_type_mix,
)


class LibraryError(Exception):
    """Raised for unknown names or unresolvable requirements in the library."""

    pass


def stable_shuffle(seed_parts, items):
    """Deterministically shuffle ``items`` (returns a new list;
    ``items`` itself is untouched), seeded from ``seed_parts`` (an
    iterable of strings, joined with ``"|"``) via ``hashlib.sha256``
    -- not Python's built-in ``hash()``, which is salted per-process
    by ``PYTHONHASHSEED`` and would make an identical seed shuffle
    differently across process runs (see
    :func:`pblearn.graph._stable_random_key`, this function's
    original home before it was extracted here, for the exact class
    of bug that discipline exists to avoid).

    Shared by :func:`pblearn.graph._stable_random_key` (pool
    selection order under ``practice_mode``) and
    :meth:`Library.resolve_code_handwritten_ids` (which of a
    concept's own ``code`` questions practice as handwritten) --
    both need the same "same input in, same shuffle out, forever"
    guarantee, so the seeding technique lives in one place rather
    than two copies that could quietly drift apart. Lives here, not
    in :mod:`pblearn.graph`, because :mod:`pblearn.graph` already
    imports from this module, never the reverse -- putting it here
    keeps that one-directional dependency intact.
    """
    seed_text = "|".join(seed_parts)
    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()

    shuffled = list(items)
    random.Random(digest).shuffle(shuffled)
    return shuffled


class Library:
    """All questions from every loaded module, indexed by id, module and
    concept.
    """

    def __init__(
        self,
        only=None,
        mastery_default=DEFAULT_MASTERY,
        handwritten_mastery=HANDWRITTEN_MASTERY,
        key=None,
        mastery_override=None,
        require_full_pools=False,
        code_handwritten=None,
        type_mix=None,
        practice_mode=False,
        randomize_mc_choices=False,
        learn_more_on_wrong=False,
        learn_more_on_right=False,
        min_similarity=0,
    ):
        """Create an empty library.

        If ``only`` is given (an iterable of module names), ``add_module``
        skips loading any module whose name is not in it.
        ``mastery_default``/``handwritten_mastery`` are passed to
        :func:`~pblearn.question.parse_question` for every question that
        doesn't set its own ``mastery:`` front matter key. ``key`` (from
        :func:`pblearn.clone.derive_key`), if given, means every module
        file ``add_module`` reads is encrypted (a locked clone's own
        frozen ``modules/`` -- see :mod:`pblearn.mint`) and must be
        decrypted first; the default ``None`` reads plain text exactly
        as before, so every other caller is unaffected. ``mastery_override``,
        if given, is a single mastery threshold used for *every* loaded
        question unconditionally -- unlike ``mastery_default``, which
        only fills in for a question that doesn't set its own
        ``mastery:``, this overrides even one that does (see
        :func:`pblearn.session.effective_mastery`, which is what
        actually consults it; ``Question.mastery`` itself is
        unaffected, so a caller that reads it directly still sees the
        question's own, un-overridden value). ``require_full_pools``
        is read by every :func:`~pblearn.graph.build_plan` caller
        (``plan.require_full_pools=lib.require_full_pools``) rather
        than read from ``.pblearnrc`` separately at each call site --
        living here means it automatically inherits the same
        locked-clone protection ``mastery_override`` already gets via
        :func:`~pblearn.library.load_library`'s ``home=None`` branch,
        with no separate case needed to keep a locked clone from
        honoring a hand-edited ``.pblearnrc``. ``code_handwritten``
        is ``{concept: count}`` -- the *raw* setting, read from
        ``.pblearnrc``'s ``code_handwritten.<concept>`` keys (see
        :func:`pblearn.rc.rc_code_handwritten`). It is not consulted
        directly at practice time; it only seeds
        :meth:`resolve_code_handwritten_ids`, which precomputes
        ``self.code_handwritten_ids`` -- the actual set of ``code``
        question ids :func:`pblearn.session.effective_type` reports
        as ``code_handwritten`` -- once, right after every module has
        been loaded (see :func:`load_library`). This has to be
        precomputed rather than resolved lazily per call:
        ``effective_type(lib, q)`` only ever sees one question at a
        time, with no visibility into how many other ``code``
        questions share its concept or which of them have already
        been decided. ``type_mix`` is ``{concept: {type: weight}}``,
        read by :func:`~pblearn.graph.build_plan`'s provider-choice
        logic to bias which questions fill a concept's pool (or its
        single pick, when there's no explicit pool) toward the
        configured type ratio. ``type`` here is deliberately a
        question's own *authored* ``type`` (``Question.type``,
        straight from front matter) -- never the *effective* type
        :func:`pblearn.session.effective_type` computes (which the
        per-concept ``code_handwritten.<concept>`` count can remap to
        ``code_handwritten``). These are different concerns: which
        questions get selected to fill a pool (``type_mix``) vs. how
        a selected ``code`` question is then practiced
        (``code_handwritten``). Bucketing by effective type instead
        would make ``type_mix``'s meaning depend on an unrelated
        setting -- a concept whose ``code_handwritten`` count covers
        all of its code questions would make every one of them look
        like ``code_handwritten`` to the selector, silently emptying
        a configured ``code=80`` bucket unless a matching
        ``code_handwritten=80`` entry also existed. Keeping it on the
        raw, authored type means a ``type_mix`` entry means the same
        thing regardless of that unrelated setting.
        ``practice_mode`` is the same idea for a wider set of
        behaviors at once (see :mod:`pblearn.session`'s
        ``mastered``/``unlocked``/``next_question``/``attempt`` and
        :func:`pblearn.graph.build_plan`'s provider-choice logic):
        every plan question becomes available regardless of
        prerequisites, one correct attempt (ever, not a trailing
        streak) is enough to master a question, a question's
        ``solution`` block (if any) is shown right after every
        attempt, and pool selection for a concept uses a stable,
        seeded-random order instead of the usual mastery/struggling/
        load-order preference -- see
        :func:`pblearn.graph._stable_random_key` for why this stays
        deterministic (seeded from the concept, its candidates and
        the goal list, never from attempt/mastery state) rather than
        reshuffling on every call. ``randomize_mc_choices``, when
        true, is read by :func:`pblearn.session.shuffled_mc` (via
        :func:`pblearn.session.attempt`) and
        :meth:`pblearn.gui.bridge.Api.get_current` to reshuffle an
        ``mc`` question's ``choices`` (and recompute which letter is
        then correct) every time it's shown, rather than always in
        its authored order -- unlike ``practice_mode``'s pool-order
        randomization, this is deliberately re-rolled on every
        display, not stable per student+question, so it carries no
        seeding concern of its own. ``learn_more_on_wrong``/
        ``learn_more_on_right`` are read by
        :func:`pblearn.session._show_learn_more` (via
        :func:`pblearn.session.attempt` and
        :func:`pblearn.session._code_handwritten`) and
        :meth:`pblearn.gui.bridge.Api.submit` to decide whether to
        show a question's resolved ``learn_more`` text (see
        :func:`pblearn.session.learn_more_text`) after a wrong or a
        right attempt, independently -- unlike ``practice_mode``'s
        own ``solution``-block reveal, this pair applies regardless
        of ``practice_mode``.
        ``min_similarity`` is a single, home-wide 0-100 percent --
        how similar an edited ``code_handwritten`` submission must
        stay to its own OCR'd handwritten original before
        :func:`pblearn.gui.ocr.check_similarity` (via
        :func:`pblearn.session.attempt`'s ``_code_handwritten`` branch
        and :meth:`pblearn.gui.bridge.Api.submit`) will grade it at
        all; a literal ``0`` here, not an import of
        ``pblearn.gui.ocr.DEFAULT_MIN_SIMILARITY``, since nothing
        under ``pblearn.gui`` may ever be imported from this core
        module (see ``pblearn/gui/__init__.py``'s own docstring) --
        the two defaults are kept in sync by convention, documented
        in both places, not by a shared constant.
        """
        self.modules = {}  # name -> metadata dict (+ "questions": [ids])
        self.questions = {}  # id -> Question
        self.concepts = {}  # concept -> [question ids] in load order
        self.only = set(only) if only else None
        self.mastery_default = mastery_default
        self.handwritten_mastery = handwritten_mastery
        self.key = key
        self.mastery_override = mastery_override
        self.require_full_pools = require_full_pools
        self.code_handwritten = code_handwritten or {}
        # Both derived; see resolve_code_handwritten_ids() below.
        self.code_handwritten_ids = set()
        self.code_handwritten_shortfalls = {}
        self.type_mix = type_mix or {}
        self.practice_mode = practice_mode
        self.randomize_mc_choices = randomize_mc_choices
        self.learn_more_on_wrong = learn_more_on_wrong
        self.learn_more_on_right = learn_more_on_right
        self.min_similarity = min_similarity

    def code_handwritten_candidates(self, concept):
        """Sorted ids of ``concept``'s own ``type == "code"``
        questions whose ``teaches`` has exactly one entry.

        A question that teaches more than one concept is excluded
        entirely from this feature -- never a candidate for *any*
        concept's ``code_handwritten`` count, always practiced
        typed. This only restricts candidacy for this feature's own
        flag; it has no effect on which concepts the question can
        still be offered to satisfy via the normal
        ``requires:``/pool machinery (``self.concepts`` still lists
        it under every concept it teaches, untouched).

        Excluding rather than letting a multi-concept question count
        toward every concept it teaches avoids one concept's count
        silently absorbing a question a *different* concept's count
        also claims (an unresolvable double-claim once two counts
        disagree on it), at the cost of a multi-concept question
        never being eligible at all -- moot for every question
        bundled today, since each one's ``teaches`` has exactly one
        entry.

        Shared by :meth:`resolve_code_handwritten_ids` and by
        ``cli.py``/``gui/bridge.py``, which both need to report a
        shortfall (a configured count exceeding how many eligible
        questions actually exist) using the exact same eligibility
        rule, not a second copy of it.
        """
        return sorted(
            qid
            for qid in self.concepts.get(concept, ())
            if self.questions[qid].type == "code"
            and len(self.questions[qid].teaches) == 1
        )

    def resolve_code_handwritten_ids(self):
        """Recompute ``self.code_handwritten_ids`` (the ``code``
        question ids :func:`pblearn.session.effective_type` reports
        as ``code_handwritten`` instead) and
        ``self.code_handwritten_shortfalls`` (``{concept:
        {"requested", "available"}}`` for every concept whose
        configured count exceeds how many eligible candidates it
        actually has), from ``self.code_handwritten``
        (``{concept: count}``, where ``count`` is a non-negative int
        or the literal ``"all"``).

        Called once, by :func:`load_library`, right after every
        module path has been added -- not lazily per call (see
        :meth:`__init__`'s docstring for why).

        Deterministic: the same counts and the same loaded content
        always produce the same sets, via :func:`stable_shuffle` --
        the same sha256-seeded technique
        :func:`pblearn.graph._stable_random_key` uses for pool
        selection under ``practice_mode`` -- seeded from the concept
        name and its own sorted candidate ids only, never from
        attempt/mastery/goal state, so this changes only when
        ``.pblearnrc`` or the loaded module content itself changes,
        never between calls for the same inputs.

        ``"all"`` always picks every eligible candidate and can never
        be short, by definition. A plain count is capped at the
        eligible candidate count; a count above that is recorded in
        ``code_handwritten_shortfalls`` rather than silently capped
        with no trace.
        """
        ids = set()
        shortfalls = {}

        for concept, count in self.code_handwritten.items():
            candidates = self.code_handwritten_candidates(concept)
            available = len(candidates)

            if count == "all":
                picked = available
            else:
                picked = min(available, count)
                if count > available:
                    shortfalls[concept] = {
                        "requested": count,
                        "available": available,
                    }

            if picked <= 0:
                continue

            seed_parts = (concept, ",".join(candidates))
            ids.update(stable_shuffle(seed_parts, candidates)[:picked])

        self.code_handwritten_ids = ids
        self.code_handwritten_shortfalls = shortfalls

    def _read_text(self, path):
        """Read a module file's text, decrypting first if this library
        has a key (see :meth:`__init__`).
        """
        with open(path, "rb") as f:
            raw = f.read()

        if self.key is not None:
            raw = clone.decrypt_bytes(self.key, raw)

        return raw.decode("utf-8")

    def add_module(self, path):
        """Load one module directory.

        It holds ``module.json`` and Markdown files under ``questions/``.

        A module whose name is already loaded, or not named in ``only``
        (see :meth:`__init__`), is skipped.
        """
        meta = json.loads(self._read_text(os.path.join(path, "module.json")))

        name = meta["name"]
        if self.only is not None and name not in self.only:
            return

        if name in self.modules:
            return

        meta["questions"] = []
        meta["path"] = path
        self.modules[name] = meta

        qdir = os.path.join(path, "questions")
        for root, _dirs, files in sorted(os.walk(qdir)):
            for fn in sorted(files):
                if not fn.endswith(".md"):
                    continue

                p = os.path.join(root, fn)
                q = parse_question(
                    self._read_text(p),
                    p,
                    self.mastery_default,
                    self.handwritten_mastery,
                )

                if q.id in self.questions:
                    raise LibraryError(
                        "duplicate question id %r (%s)" % (q.id, p)
                    )

                q.module = name
                self.questions[q.id] = q
                meta["questions"].append(q.id)

                for c in q.teaches:
                    self.concepts.setdefault(c, []).append(q.id)

    def add_path(self, path):
        """Add a module dir, or a dir containing module dirs."""
        if not os.path.isdir(path):
            return

        if os.path.exists(os.path.join(path, "module.json")):
            self.add_module(path)
            return

        for sub in sorted(os.listdir(path)):
            full = os.path.join(path, sub)
            if os.path.exists(os.path.join(full, "module.json")):
                self.add_module(full)

    def expand(self, name):
        """A goal name may be a question id, a module name, or a concept."""
        if name in self.questions:
            return [name]
        if name in self.modules:
            return list(self.modules[name]["questions"])
        if name in self.concepts:
            return list(self.concepts[name])

        raise LibraryError("unknown question, module or concept: %r" % name)


def bundled_modules_dir():
    """Absolute path to the modules bundled with pblearn itself."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "modules")


def default_paths(home):
    """Return the module search paths: bundled (unless
    ``modules.include_bundled: false`` in ``.pblearnrc``),
    ``<home>/modules``, ``$PBLEARN_MODULE_PATH``, and ``modules.path``
    from ``.pblearnrc``.

    ``<home>/modules`` is always included -- it's already something
    the user directly controls, not a "default" in the sense
    ``modules.include_bundled`` means.
    """
    try:
        include_bundled = rc_bool(home, "modules.include_bundled", True)
        rc_paths = rc_module_paths(home)
    except RCError as e:
        raise LibraryError(str(e))

    paths = [bundled_modules_dir()] if include_bundled else []
    paths.append(os.path.join(home, "modules"))

    extra = os.environ.get("PBLEARN_MODULE_PATH", "")
    paths += [p for p in extra.split(os.pathsep) if p]

    paths += rc_paths

    return paths


def default_only(explicit=()):
    """Return the module names to load exclusively, or None for no filter.

    Combines ``explicit`` (from repeated ``--only-modules`` flags) with the
    comma-separated ``$PBLEARN_ONLY_MODULES``.
    """
    names = list(explicit)
    extra = os.environ.get("PBLEARN_ONLY_MODULES", "")
    names += [n for n in extra.split(",") if n]

    return set(names) or None


def load_library(paths, only=None, home=None, key=None):
    """Build a Library from a list of module or module-collection paths.

    If ``only`` is given (see :func:`default_only`), every module not named
    in it is skipped, wherever it is found, bundled modules included.
    Raises LibraryError if a name in ``only`` matches no loaded module.

    If ``home`` is given, ``.pblearnrc``'s ``mastery.default`` and
    ``mastery.handwritten`` settings (see :func:`pblearn.rc.rc_int`)
    override :data:`~pblearn.question.DEFAULT_MASTERY` and
    :data:`~pblearn.question.HANDWRITTEN_MASTERY` for every question
    loaded that doesn't set its own ``mastery:``. ``mastery.override``,
    ``pool.require_full``, every ``code_handwritten.<concept>``,
    ``practice.mode``, ``mc.randomize_choices``,
    ``learn_more.on_wrong``, ``learn_more.on_right``,
    ``ocr.min_similarity`` and every ``type_mix.<concept>`` (see
    :meth:`Library.__init__`,
    :func:`pblearn.rc.rc_code_handwritten`,
    :func:`pblearn.rc.rc_type_mix`) are read the same way, from the
    same ``home``. ``home`` may be a directory
    path (its on-disk ``.pblearnrc`` is read) or an already-loaded
    settings dict -- see :func:`pblearn.rc.rc_int`'s own
    ``_settings_for`` helper -- which is how a locked clone's own
    frozen settings (captured by the teacher at mint time, decrypted
    from ``clone.json``) apply without ever reading a file from the
    bundle; passing ``home=None`` instead (as a locked clone with no
    frozen settings to apply does) means none of these nine settings
    apply at all, with no separate case needed to exclude a locked
    clone from any of them specifically.

    ``key``, if given, is passed straight through to :class:`Library`
    -- every path here is then expected to hold encrypted module
    files (a locked clone's own ``modules/``), so this should never be
    combined with paths holding plain-text modules (bundled modules,
    ``$PBLEARN_MODULE_PATH``, etc.) in the same call.
    """
    mastery_default, handwritten_mastery = DEFAULT_MASTERY, HANDWRITTEN_MASTERY
    mastery_override = None
    require_full_pools = False
    code_handwritten = {}
    type_mix = {}
    practice_mode = False
    randomize_mc_choices = False
    learn_more_on_wrong = False
    learn_more_on_right = False
    min_similarity = 0  # ocr.DEFAULT_MIN_SIMILARITY, kept in sync by convention
    if home is not None:
        try:
            mastery_default = rc_int(home, "mastery.default", DEFAULT_MASTERY)
            handwritten_mastery = rc_int(
                home, "mastery.handwritten", HANDWRITTEN_MASTERY
            )
            mastery_override = rc_int(home, "mastery.override", None)
            require_full_pools = rc_bool(home, "pool.require_full", False)
            code_handwritten = rc_code_handwritten(home)
            type_mix = rc_type_mix(home)
            practice_mode = rc_bool(home, "practice.mode", False)
            randomize_mc_choices = rc_bool(home, "mc.randomize_choices", False)
            learn_more_on_wrong = rc_bool(home, "learn_more.on_wrong", False)
            learn_more_on_right = rc_bool(home, "learn_more.on_right", False)
            min_similarity = rc_int(home, "ocr.min_similarity", 0)
        except RCError as e:
            raise LibraryError(str(e))

    lib = Library(
        only=only,
        mastery_default=mastery_default,
        handwritten_mastery=handwritten_mastery,
        key=key,
        mastery_override=mastery_override,
        require_full_pools=require_full_pools,
        code_handwritten=code_handwritten,
        type_mix=type_mix,
        practice_mode=practice_mode,
        randomize_mc_choices=randomize_mc_choices,
        learn_more_on_wrong=learn_more_on_wrong,
        learn_more_on_right=learn_more_on_right,
        min_similarity=min_similarity,
    )
    for p in paths:
        lib.add_path(p)

    lib.resolve_code_handwritten_ids()

    if only:
        missing = set(only) - set(lib.modules)
        if missing:
            raise LibraryError(
                "unknown module(s) in --only-modules: %s"
                % ", ".join(sorted(missing))
            )

    return lib
