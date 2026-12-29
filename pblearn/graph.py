"""Automatic scaffolding: build the dependency tree for a set of goals."""

import re

from .library import LibraryError, stable_shuffle


class CycleError(LibraryError):
    """Raised when the prerequisites form a cycle."""

    pass


class Plan:
    """A scaffolded set of questions: the goals, prerequisite edges and study
    order.
    """

    def __init__(self, goals, edges, order, pools=None):
        """Store the goals, the qid -> prerequisites mapping, the topological
        order and the pool annotations.
        """
        self.goals = goals  # question ids the user asked for
        self.edges = edges  # qid -> [prerequisite qids]
        self.order = order  # topological order, prerequisites first
        self.pools = pools or {}  # (qid, prereq) -> "N of M 'name'"


def providers(lib, name):
    """Return the question ids that satisfy a requirement (an id or a concept).

    Raises LibraryError if no loaded module provides it.
    """
    if name in lib.questions:
        return [name]
    if name in lib.concepts:
        return lib.concepts[name]

    raise LibraryError(
        "unmet requirement %r: no loaded module provides it" % name
    )


def parse_requirement(req):
    """Split a requirement into (count, name).

    ``"output"`` means one provider of ``output``; ``"2 of output"`` means any
    two distinct providers (a pool selection).
    """
    m = re.match(r"^(\d+)\s+of\s+(\S+)$", req.strip())
    if m:
        return int(m.group(1)), m.group(2)

    return 1, req.strip()


def _apportion(weights, total, caps):
    """``{type: count}`` summing to ``min(total, sum(caps.get(t, 0) for
    t in weights))``, apportioned across ``weights`` by largest
    remainder, each type's count never exceeding ``caps.get(type, 0)``.

    Weights are relative, not required to sum to any particular total
    -- ``{"code": 8, "mc": 1, "short": 1}`` apportions identically to
    ``{"code": 80, "mc": 10, "short": 10}``. If honoring every type's
    ideal share would exceed its own cap, the excess is redistributed
    among the types still under their cap, proportionally to their
    own weight, repeating until every slot is placed or every type is
    at its cap -- so a type with too few candidates to fill its ideal
    share never blocks the rest from reaching ``total``, it just
    contributes less than its weight alone would suggest. Does not
    raise; a leftover below ``total`` (when ``weights``' own types
    can't supply enough between them) is the caller's job to fill
    from elsewhere, e.g. an unconfigured type.

    A tie between two types' fractional remainders (which gets the
    one leftover slot after flooring) is broken by ``weights``' own
    iteration order -- whichever type is listed first in the
    configured ``type_mix`` entry -- rather than a plain ``set``,
    whose iteration order for string keys depends on
    ``PYTHONHASHSEED`` and would otherwise make an identical
    ``.pblearnrc`` produce a different pool across process runs,
    breaking the determinism :func:`_select_by_type_mix` promises.
    """
    result = {t: 0 for t in weights}
    active = {t: True for t in weights if caps.get(t, 0) > 0}
    remaining = min(total, sum(caps.get(t, 0) for t in weights))

    while remaining > 0 and active:
        weight_sum = sum(weights[t] for t in active)
        raw = {t: remaining * weights[t] / weight_sum for t in active}
        share = {t: int(raw[t]) for t in active}

        room = {t: caps.get(t, 0) - result[t] for t in active}
        over_cap = False
        for t in active:
            if share[t] > room[t]:
                share[t] = room[t]
                over_cap = True

        if not over_cap:
            leftover = remaining - sum(share.values())
            by_remainder = sorted(
                active, key=lambda t: raw[t] - int(raw[t]), reverse=True
            )
            for t in by_remainder:
                if leftover <= 0:
                    break
                if share[t] < room[t]:
                    share[t] += 1
                    leftover -= 1

        progressed = False
        for t in list(active):
            if share[t] > 0:
                result[t] += share[t]
                remaining -= share[t]
                progressed = True
            if result[t] >= caps.get(t, 0):
                active.pop(t, None)

        if not progressed:
            break

    return result


def _stable_random_key(concept, opts, goal_names):
    """A deterministic pseudo-random sort key for each id in
    ``opts``, as a ``{id: index}`` map -- used in place of ``rank()``
    under ``lib.practice_mode`` (see :func:`build_plan`) so pool
    selection is unconfined by mastery/struggling/load order, per the
    project owner's explicit request, while staying stable (same
    seed in, same order out) across repeated calls for the same
    loaded content and goals.

    Seeded from ``concept``, the sorted candidate ids and the sorted
    goal list -- deliberately never from attempt/mastery/struggling
    state, so answering questions elsewhere never reshuffles this
    concept's pick, and a mere re-render (no content or goal change)
    never flickers either. Delegates the actual seeding/shuffling to
    :func:`pblearn.library.stable_shuffle` (built from
    ``hashlib.sha256``, not Python's built-in ``hash()``, which is
    salted per-process by ``PYTHONHASHSEED`` -- the exact class of
    nondeterminism ``_apportion``'s own tie-break was fixed to avoid;
    using it here would make an identical ``.pblearnrc`` and goal
    list pick a different pool across process runs), shared with
    :meth:`pblearn.library.Library.resolve_code_handwritten_ids`,
    which needs the same guarantee.
    """
    seed_parts = (
        concept,
        ",".join(sorted(opts)),
        ",".join(sorted(goal_names)),
    )
    shuffled = stable_shuffle(seed_parts, opts)

    return {qid: i for i, qid in enumerate(shuffled)}


def _select_by_type_mix(lib, concept, opts, count, rank):
    """Choose ``count`` of ``opts`` honoring ``lib.type_mix[concept]``
    (a ``{type: weight}`` dict keyed by each question's own
    *authored* ``type`` -- see :class:`pblearn.library.Library`'s
    ``type_mix`` docstring for why this is deliberately not the
    *effective* type a per-concept ``code_handwritten`` count can
    remap to), or plain ``rank()``-only selection (today's behavior,
    unchanged) if
    ``concept`` has no configured mix.

    Deterministic: the same ``opts``/``rank`` in always produces the
    same selection out, same as the rest of :func:`build_plan` --
    never a random sample, so the plan doesn't reshuffle between
    calls with no new attempts. Within whatever gets allocated to one
    type, candidates of that type are still chosen via ``rank()``'s
    existing preference order (already in the plan, then mastered,
    then not struggling, then oldest-attempted), so mastery/struggle
    fairness is preserved per type, not overridden by it. This still
    holds under ``lib.practice_mode``, where ``build_plan`` passes a
    seeded-random ``rank`` (see :func:`_stable_random_key`) instead of
    the usual preference order -- it's a *different* deterministic
    function of ``opts``, not a loss of determinism, so "same in,
    same out" is unaffected either way; only what "preference order"
    means has changed.
    """
    ranked = sorted(opts, key=rank)
    mix = lib.type_mix.get(concept)
    if not mix:
        return ranked[:count]

    buckets = {}
    for qid in ranked:
        buckets.setdefault(lib.questions[qid].type, []).append(qid)

    caps = {t: len(qids) for t, qids in buckets.items()}
    weights = {t: w for t, w in mix.items() if t in caps}

    if not weights:
        return ranked[:count]

    picked = _apportion(weights, count, caps)

    selected = []
    for t, n in picked.items():
        selected.extend(buckets[t][:n])

    if len(selected) < count:
        # The configured types, even taken in full, can't fill every
        # slot -- spill into whatever's left (an unconfigured type, or
        # simply more candidates than any configured type's own cap
        # allowed room for), in plain rank() order.
        selected_set = set(selected)
        for qid in ranked:
            if len(selected) >= count:
                break
            if qid not in selected_set:
                selected.append(qid)
                selected_set.add(qid)

    selected_set = set(selected)
    return [qid for qid in ranked if qid in selected_set]


def build_plan(
    lib,
    goal_names,
    mastered=frozenset(),
    struggling=frozenset(),
    last_attempt=None,
    require_full_pools=False,
):
    """Expand goal names and pull in all transitive prerequisites.

    Where a concept has several providers, prefer ones already in the plan,
    then mastered ones, then ones not in ``struggling``, then the first
    loaded.  If every remaining candidate is struggling, the one least
    recently attempted (by ``last_attempt``, a qid -> timestamp mapping) is
    used, so no single question is asked for indefinitely.  A requirement of
    the form ``N of name`` pulls in N distinct providers.

    A *goal* that is a concept behaves the same way, whether written as an
    explicit pool (``"2 of output"``) or bare (``"output"``): the concept
    name itself becomes a node in the plan, labeled with a pool note, with
    its chosen providers as children, rather than each provider becoming
    its own separate top-level goal.  A bare concept goal simply chooses
    every provider (``N`` equals the total available) instead of some
    smaller ``N``.  A question id or module name goal still expands via
    :meth:`Library.expand`.  Raises CycleError on cycles.

    An explicit pool goal (``"N of concept"``) also overrides the count
    used for that same concept everywhere it appears as a *nested*
    ``requires:`` reference deeper in the tree -- a student-side way to
    turn any prerequisite into a pool (or resize one that already is
    one) without editing content, by adding the goal that names the
    desired N.  This applies even to a plain, non-pooled
    ``requires: concept`` reference: once overridden, it is picked and
    displayed exactly like a pool, not merely resized.

    It also caps a *module* goal's own expansion: a module name
    otherwise expands to every one of its own questions unconditionally
    (unlike every other goal/requirement form here), with no notion of
    a pool at all. Reported directly: a module that itself teaches a
    concept with more questions than an active override allows made
    that override a silent no-op, since these end up as genuine
    required goals in ``plan.order``, not mere pool candidates -- a
    real gap, not just a display issue in whatever renders the plan
    afterward. A module's own questions are grouped by taught concept,
    and any concept with more candidates than its override allows is
    trimmed to exactly that many (via the same selection every other
    pool here already uses, so the same mastery/struggling/load-order
    preference applies). A question that teaches another, non-overridden
    concept too is never trimmed on that account alone -- only one whose
    *every* taught concept is capped, and which wasn't picked for any of
    them, is left out.

    ``require_full_pools``, if true, makes every concept-based
    requirement (an explicit pool, a bare multi-provider concept
    reference, or a goal-level pool) for the same concept resolve to
    the *same* count: the concept's established pool size, which is
    an explicit ``goal_pool_overrides`` entry if one is set for that
    concept (from a ``pool set``-style goal or an explicit pool
    goal), else every one of its providers. A question's own
    ``requires: N of concept`` never sets this pool size itself --
    that front-matter count only ever controls that one question's
    unlocking when ``require_full_pools`` is off, exactly as today --
    so under this setting it's simply overridden by the concept's
    pool size instead, the same way a bare reference is (see
    ``pblearn.cli``'s ``pool require-full``/``allow-partial``).

    Under ``lib.practice_mode``, provider choice for every concept
    (pooled or not) is made by a stable, seeded-random order instead
    of the mastery/struggling/load-order preference above -- see
    :func:`_stable_random_key`/``rank_for`` below, and
    ``pblearn.library.Library``'s ``practice_mode`` docstring for why.
    """
    last_attempt = last_attempt or {}
    edges, chosen, pools = {}, set(), {}

    goal_pool_overrides = {}
    for g in goal_names:
        count, name = parse_requirement(g)
        if g.strip() != name:
            goal_pool_overrides[name] = count

    def rank(o):
        """Sort key for provider choice; lower sorts first.

        The second element only matters within the struggling tier, where
        it breaks ties by oldest last attempt; elsewhere it is constant, so
        a stable sort keeps ties in load order.
        """
        if o in chosen:
            return (0, 0)
        if o in mastered:
            return (1, 0)
        if o not in struggling:
            return (2, 0)

        return (3, last_attempt.get(o, 0))

    def rank_for(name, opts):
        """The provider-choice rank function to use for ``name``'s
        ``opts``: the usual mastery/struggling/load-order ``rank``,
        or, under ``lib.practice_mode``, a stable, seeded-random order
        (see :func:`_stable_random_key`) that is unconfined by any of
        that -- a fresh map per call, since ``opts`` differs by call
        site, but deterministic for the same ``name``/``opts``/
        ``goal_names``, not reshuffled on every :func:`build_plan`
        call.
        """
        if not lib.practice_mode:
            return rank

        key = _stable_random_key(name, opts, goal_names)
        return lambda o: (key[o], 0)

    def visit(qid):
        """Recursively add a question's chosen prerequisites to ``edges``."""
        if qid in edges:
            return

        edges[qid] = []
        for req in lib.questions[qid].requires:
            count, name = parse_requirement(req)
            content_pooled = req.strip() != name
            opts = providers(lib, name)
            full_pool = require_full_pools and len(opts) > 1

            count = goal_pool_overrides.get(
                name, len(opts) if full_pool else count
            )
            pooled = content_pooled or name in goal_pool_overrides or full_pool

            if count > len(opts):
                raise LibraryError(
                    "%s requires %d of %r but only %d available"
                    % (qid, count, name, len(opts))
                )

            for pick in _select_by_type_mix(
                lib, name, opts, count, rank_for(name, opts)
            ):
                if pooled:
                    pools[(qid, pick)] = "%d of %d in %r" % (
                        count,
                        len(opts),
                        name,
                    )

                chosen.add(pick)
                if pick not in edges[qid]:
                    edges[qid].append(pick)

                visit(pick)

    goals = []
    for g in goal_names:
        count, name = parse_requirement(g)
        explicit_pool = g.strip() != name
        bare_concept = (
            not explicit_pool
            and name in lib.concepts
            and name not in lib.questions
            and name not in lib.modules
        )

        if not explicit_pool and not bare_concept:
            expanded = lib.expand(g)

            # A module (or question id) goal otherwise includes every
            # one of its questions unconditionally -- unlike every
            # other goal/requirement form here, with no notion of a
            # pool at all. Reported directly: a whole-module goal
            # silently made a separate "N of concept" pool override a
            # no-op whenever that module itself taught more than N
            # questions for that concept, since nothing here ever
            # consulted goal_pool_overrides -- a real gap, not just a
            # display issue, since these end up as genuine required
            # goals in plan.order, not mere pool candidates. Grouping
            # by taught concept and capping each overridden one to its
            # own N (via the same rank_for()/_select_by_type_mix()
            # selection every other pool already uses, for the same
            # preference order) fixes both the Plan pane's own count
            # and the actual "what must be mastered to move on" gating
            # at once, since both read from plan.order/plan.edges --
            # no separate fix needed in get_plan_tree()'s own concept
            # summary. The existing recursive=True case (a concept and
            # all its prerequisites) needs no extra handling either:
            # it already populates goal_pool_overrides for the whole
            # swept set before build_plan() ever runs.
            concept_candidates = {}
            for qid in expanded:
                for concept in lib.questions[qid].teaches:
                    if concept in goal_pool_overrides:
                        concept_candidates.setdefault(concept, []).append(qid)

            kept_by_concept = {}
            for concept, candidates in concept_candidates.items():
                n = goal_pool_overrides[concept]
                if len(candidates) <= n:
                    kept_by_concept[concept] = set(candidates)
                else:
                    kept_by_concept[concept] = set(
                        _select_by_type_mix(
                            lib,
                            concept,
                            candidates,
                            n,
                            rank_for(concept, candidates),
                        )
                    )

            for qid in expanded:
                taught = lib.questions[qid].teaches
                # A question that teaches nothing, or teaches at least
                # one concept with no override, is never capped out --
                # only one whose *every* taught concept is overridden
                # can be dropped, and only if it wasn't selected for
                # any of them.
                all_capped = bool(taught) and all(
                    c in goal_pool_overrides for c in taught
                )
                if all_capped and not any(
                    qid in kept_by_concept[c] for c in taught
                ):
                    continue

                if qid not in goals:
                    goals.append(qid)
                chosen.add(qid)
            continue

        opts = providers(lib, name)
        if explicit_pool and count > len(opts):
            raise LibraryError(
                "goal %r requires %d of %r but only %d available"
                % (g, count, name, len(opts))
            )

        if require_full_pools:
            pick_count = goal_pool_overrides.get(name, len(opts))
        else:
            pick_count = count if explicit_pool else len(opts)
        if name not in goals:
            goals.append(name)

        edges[name] = []
        for pick in _select_by_type_mix(
            lib, name, opts, pick_count, rank_for(name, opts)
        ):
            pools[(name, pick)] = "%d of %d in %r" % (
                pick_count,
                len(opts),
                name,
            )
            chosen.add(pick)
            if pick not in edges[name]:
                edges[name].append(pick)

            visit(pick)

    for g in goals:
        visit(g)

    order, state = [], {}

    def topo(qid, stack):
        """Depth-first post-order visit that appends prerequisites before
        dependents.
        """
        if state.get(qid) == 2:
            return

        if state.get(qid) == 1:
            raise CycleError(
                "prerequisite cycle: " + " -> ".join(stack + [qid])
            )

        state[qid] = 1
        for p in edges[qid]:
            topo(p, stack + [qid])

        state[qid] = 2
        order.append(qid)

    for g in goals:
        topo(g, [])

    return Plan(goals, edges, order, pools)


def prerequisite_concepts(lib, plan):
    """Every concept referenced by some question's ``requires:`` in
    ``plan.order`` -- pooled or not.

    This is what a recursive pool-size override discovers: every
    concept actually reachable through the real, already-ranked tree
    (a bare question id is excluded, since it has exactly one
    possible provider and nothing to pool), whether content already
    wrote it as a pool or not -- "recursive" means turning every
    prerequisite concept into a pool of N, not only resizing ones
    that already happen to be pools. Reusing an already-built
    ``Plan`` rather than a separate tree walk means only concepts the
    plan would actually use are reported, not every theoretical
    provider of every concept anywhere. A goal's own top-level
    explicit pool (not reached via any question's ``requires:``) is
    not included -- callers that want to also resize it set it
    directly, since that's always itself, never something discovered.
    """
    concepts = set()
    for qid in plan.order:
        if qid not in lib.questions:
            continue

        for req in lib.questions[qid].requires:
            _, name = parse_requirement(req)
            if name in lib.concepts:
                concepts.add(name)

    return concepts


class ConceptSummary:
    """A concept-level view of a Plan, built by :func:`summarize_by_concepts`."""

    def __init__(self, roots, concept_edges, concept_questions):
        """Store the root concepts, concept -> [prerequisite concepts], and
        concept -> [plan question ids teaching it, in plan order].
        """
        self.roots = roots
        self.concept_edges = concept_edges
        self.concept_questions = concept_questions


def _nearest_taught(lib, plan, qid, cache):
    """Concepts taught at or below ``qid``: its own, if it teaches any,
    else the nearest taught concepts of its prerequisites, skipping
    transparently through anything that teaches nothing (an assessment
    question with no ``teaches:``, or a goal pool's own concept node,
    whose concept is reconstructed independently of this call anyway).

    Memoized in ``cache``, since the same qid is often reached from many
    branches. The underlying plan is already guaranteed acyclic (``
    build_plan`` raises ``CycleError`` first), so this always terminates.
    """
    if qid in cache:
        return cache[qid]

    if qid in lib.questions and lib.questions[qid].teaches:
        result = list(lib.questions[qid].teaches)
    else:
        result = []
        for p in plan.edges.get(qid, []):
            for c in _nearest_taught(lib, plan, p, cache):
                if c not in result:
                    result.append(c)

    cache[qid] = result
    return result


def _check_concept_cycles(concept_edges, roots):
    """Raise CycleError if the derived concept graph has a cycle.

    Merging several questions into one concept node can introduce a
    cycle even though the question-level plan has none, so this is
    checked separately rather than relying on ``build_plan``'s own check.
    """
    state = {}

    def visit(c, stack):
        """Depth-first visit, raising on a repeat within the same path."""
        if state.get(c) == 2:
            return

        if state.get(c) == 1:
            raise CycleError(
                "concept prerequisite cycle: " + " -> ".join(stack + [c])
            )

        state[c] = 1
        for p in concept_edges.get(c, []):
            visit(p, stack + [c])

        state[c] = 2

    for r in roots:
        visit(r, [])


def summarize_by_concepts(lib, plan):
    """Collapse a Plan into a concept-level view.

    A concept's children are the other concepts its teaching questions
    depend on, found by looking past each of its own prerequisites to
    the nearest question that actually teaches something (see
    :func:`_nearest_taught`) -- so an untaught assessment question, or a
    goal pool's own concept node, is skipped transparently rather than
    breaking the chain. Each concept also keeps the list of plan
    questions that teach it, in plan order. Raises CycleError if the
    derived concept graph has a cycle.
    """
    cache = {}
    concept_edges, concept_questions = {}, {}

    for qid in plan.order:
        if qid not in lib.questions:
            continue

        own = lib.questions[qid].teaches
        if not own:
            continue

        prereqs = []
        for p in plan.edges.get(qid, []):
            for c in _nearest_taught(lib, plan, p, cache):
                if c not in prereqs:
                    prereqs.append(c)

        for c in own:
            questions = concept_questions.setdefault(c, [])
            if qid not in questions:
                questions.append(qid)

            deps = concept_edges.setdefault(c, [])
            for p in prereqs:
                if p not in deps:
                    deps.append(p)

    roots = []
    for g in plan.goals:
        for c in _nearest_taught(lib, plan, g, cache):
            if c not in roots:
                roots.append(c)

    _check_concept_cycles(concept_edges, roots)

    return ConceptSummary(roots, concept_edges, concept_questions)


def concept_depths(summary):
    """Longest-path depth of every concept in ``summary``, roots at 0.

    A concept's depth is the length of its longest chain of
    prerequisites back to a root (goal) concept -- the more
    conservative measurement when a concept has more than one path
    into it: it only counts as deeper than another once *every* path
    into it has gone that far, not just one. Computed via a
    topological order (the same depth-first ``state`` dict
    :func:`_check_concept_cycles` already uses, safe to reuse since
    the derived graph is already known to be acyclic by the time this
    runs) followed by a forward relaxation pass.
    """
    order = []
    state = {}

    def visit(c):
        """Depth-first visit, recording a reverse topological order."""
        if state.get(c) == 2:
            return

        state[c] = 1
        for p in summary.concept_edges.get(c, []):
            visit(p)

        state[c] = 2
        order.append(c)

    for r in summary.roots:
        visit(r)

    depth = {r: 0 for r in summary.roots}
    for c in reversed(order):
        for p in summary.concept_edges.get(c, []):
            depth[p] = max(depth.get(p, 0), depth.get(c, 0) + 1)

    return depth


def mastered_concept_tree(summary, mastered):
    """Prune ``summary`` to only concepts that are themselves fully
    mastered -- every question that teaches it, anywhere in the plan,
    is in ``mastered`` -- recursively, as a root or as a child.

    This is a stricter, different thing than a question merely
    *unlocking* (see "Concept mastery is a stricter, different thing
    than a question unlocking" in ``docs/practice.rst``): a concept
    that isn't itself fully mastered doesn't appear here at all, even
    if something depending on it has already unlocked because a pool
    requirement only needed some of its questions, not all of them.
    The nesting (root -> children -> ...) already reads goal-end to
    foundational-end without needing any separate ordering or label.

    A concept reached again via a different parent is included once,
    in full, and emitted as ``{"name": c, "repeat": True}`` every
    time after -- the same "already shown" convention
    :func:`render_tree`/:func:`render_concept_summary` use, so a
    diamond-shaped dependency doesn't get expanded twice.

    Returns a list of root nodes, each ``{"name", "children"}`` (or
    just ``{"name", "repeat": True}`` for a repeat).
    """

    def fully_mastered(c):
        """True if every question teaching ``c`` in the plan is
        mastered, and there's at least one -- an untaught/empty
        concept is never considered mastered.
        """
        qids = summary.concept_questions.get(c, [])
        return bool(qids) and all(q in mastered for q in qids)

    seen = set()

    def build(c):
        """Build c's node, recursing into only its fully-mastered
        children.
        """
        if c in seen:
            return {"name": c, "repeat": True}

        seen.add(c)
        children = [
            build(p)
            for p in summary.concept_edges.get(c, [])
            if fully_mastered(p)
        ]

        return {"name": c, "children": children}

    return [build(c) for c in summary.roots if fully_mastered(c)]


def render_tree(lib, plan, mark=lambda qid: " ", concise=False):
    """Render the plan as an indented text tree, one line per question.

    ``mark(qid)`` supplies the status character shown in the brackets. A
    pool goal (``"N of name"``) adds a node for the concept itself, with no
    id, since it is not a question; its children are the chosen providers,
    same as any other prerequisite. The concept's own mark is ``✓`` when
    every one of those children is mastered (``mark(child) == "✓"``), else
    blank; it has no ``?`` (pending) state of its own.

    ``concise`` drops each question's title and any ``← pool`` note,
    showing only its mark and id; a concept node is unaffected, since its
    line never had a title or its own pool note to begin with.
    """
    lines, seen = [], set()

    def walk(qid, prefix, last, root, parent=None):
        """Append the line for ``qid`` and recurse into its prerequisites."""
        if qid in lib.questions:
            if concise:
                label = "[%s] %s" % (mark(qid), qid)
            else:
                q = lib.questions[qid]
                label = "[%s] %s  (%s)" % (mark(qid), q.title, qid)
        else:
            kids = plan.edges[qid]
            concept_mark = (
                "✓" if kids and all(mark(k) == "✓" for k in kids) else " "
            )
            label = "[%s] %s" % (concept_mark, qid)

        branch = "" if root else ("└─ " if last else "├─ ")
        again = qid in seen and plan.edges[qid]

        pool = None if concise else plan.pools.get((parent, qid))
        if pool:
            label += "  ← pool: " + pool

        lines.append(
            prefix + branch + label + ("  ↑ shown above" if again else "")
        )

        if again:
            return

        seen.add(qid)
        kids = plan.edges[qid]

        # One column wider than branch's own width, so a child's own
        # corner lands under this line's mark character (the middle of
        # "[X]"), matching render_concept_summary's convention, rather
        # than under "[" itself.
        ext = " " if root else ("    " if last else "│   ")
        for i, k in enumerate(kids):
            walk(k, prefix + ext, i == len(kids) - 1, False, qid)

    for g in plan.goals:
        walk(g, "", True, True)

    return "\n".join(lines)


def render_concept_summary(lib, summary, mark=lambda qid: " ", concise=False):
    """Render a ConceptSummary as an indented text tree, one concept per
    node, each followed by the plan questions that teach it.

    ``mark(qid)`` is the same per-question callback ``render_tree`` takes.
    A concept's own mark is ``✓`` once every question listed under it is
    mastered, else blank. ``concise`` drops each listed question's title,
    showing only its mark and id; the "Questions:" label and the concept
    line itself are unaffected, since neither is a title or pool note.

    Unlike ``render_tree``, children are indented to line up under this
    concept's *name* (after its ``[mark] `` bracket), not just past its
    branch character: a question-tree child's own title text needn't
    align with anything above it, but here "Questions:" and a child
    concept's own bracket both need to sit under the same concept's name
    for the tree to read as "these belong to that concept." A child
    concept's own branch character (``└─``/``├─``) lands exactly where a
    continuing ``│`` was drawn through the "Questions:" block above it,
    completing the connector rather than leaving the corner floating.
    """
    lines, seen = [], set()

    def question_line(qid):
        """Format one question's line under a concept's question list."""
        if concise:
            return "[%s] %s" % (mark(qid), qid)

        q = lib.questions[qid]
        return "[%s] %s  (%s)" % (mark(qid), q.title, qid)

    def walk(concept, prefix, last, root):
        """Append the lines for ``concept`` and recurse into the other
        concepts its questions depend on.
        """
        qids = summary.concept_questions.get(concept, [])
        concept_mark = (
            "✓" if qids and all(mark(q) == "✓" for q in qids) else " "
        )
        branch = "" if root else ("└─ " if last else "├─ ")

        # Unlike render_tree's leaf question, a repeated leaf concept
        # isn't free to redraw: it carries a whole "Questions:" block,
        # not just one line, so every repeat is deduped here -- not
        # only ones with further concept children of their own.
        again = concept in seen

        lines.append(
            prefix
            + branch
            + "[%s] %s" % (concept_mark, concept)
            + ("  ↑ shown above" if again else "")
        )

        if again:
            return

        seen.add(concept)

        # Width of this concept's own "[mark] " is always 4 columns; a
        # child's branch (if any) consumes the first 3 of the next 4,
        # so "Questions:"/children line up under this concept's name
        # while a child's own bracket still lands one column later.
        ext = "" if root else ("   " if last else "│  ")
        child_prefix = prefix + ext + " "

        kids = summary.concept_edges.get(concept, [])
        link = "│  " if kids else "   "

        lines.append(child_prefix + link + "Questions:")
        for qid in qids:
            lines.append(child_prefix + link + "   " + question_line(qid))

        for i, k in enumerate(kids):
            walk(k, child_prefix, i == len(kids) - 1, False)

    for r in summary.roots:
        walk(r, "", True, True)

    return "\n".join(lines)


def _render_concept_progress_tree(summary, mark, format_mark, align_under_name):
    """Shared walker behind ``render_concept_progress`` and
    ``render_concept_progress_graphics``: an indented text tree, one
    concept per node, each showing ``format_mark(done, total)`` (a
    self-contained mark string, its own trailing space included) in
    place of a mark. There is no "Questions:" sub-list and no
    ``concise`` option: both views are already as compact as
    ``render_concept_summary`` gets with ``concise=True``, so there's
    nothing further for ``--concise`` to drop.

    Two different alignment rules, chosen by ``align_under_name``:

    - ``True`` (``render_concept_progress``'s ``"[M/N] "``): the mark
      string's width varies with ``done``/``total`` (more digits), so
      there's no single character inside it to anchor on. A child
      instead lines up under this concept's *name*, the same
      convention ``render_concept_summary`` uses for its "Questions:"
      block, recomputed fresh per node from that node's own mark
      string's length.
    - ``False`` (``render_concept_progress_graphics``'s bare glyph): the
      mark *is* its own anchor, with no surrounding brackets, so a
      child lines up directly under this concept's own mark character
      instead -- the same thing ``render_tree`` does for its "[X] "
      mark, generalized to a mark with no brackets around it at all.

    Always dedups a repeat (``concept in seen``, unconditionally):
    ``format_mark(done, total)`` is a pure function of the concept, so
    repeating it is never just an extra line -- it's identical content
    that risks making the remaining total look bigger than it is.
    """
    lines, seen = [], set()

    def walk(concept, prefix, last, root):
        """Append the line for ``concept`` and recurse into the other
        concepts its questions depend on.
        """
        qids = summary.concept_questions.get(concept, [])
        total = len(qids)
        done = sum(1 for q in qids if mark(q) == "✓")

        branch = "" if root else ("└─ " if last else "├─ ")
        kids = summary.concept_edges.get(concept, [])
        again = concept in seen

        mark_str = format_mark(done, total)

        if align_under_name and len(branch) + len(mark_str) < 3:
            # A root's mark_str can be narrower than a child's own
            # branch (3 columns) on its own -- e.g. a short count like
            # "[0/1] ". Padded with extra trailing spaces so the name
            # (and so the column a child aligns under) is never closer
            # than 3 columns from the start of this line, the same way
            # every other mark_str here has always naturally been.
            mark_str += " " * (3 - len(branch) - len(mark_str))

        lines.append(
            prefix
            + branch
            + mark_str
            + concept
            + ("  ↑ shown above" if again else "")
        )

        if again:
            return

        seen.add(concept)

        cont = "" if root else ("│" if not last else " ")
        if align_under_name:
            # Columns from prefix to where this concept's own name
            # starts; a child's own branch (always 3 columns) consumes
            # the last 3 of that, so its bracket lands there too.
            own_width = len(branch) + len(mark_str)
            child_prefix = prefix + cont + " " * (own_width - 3 - len(cont))
        else:
            # A child's own branch replaces this concept's branch
            # one-for-one (both always 3 columns), so a child's corner
            # lands exactly where this concept's own mark character is.
            child_prefix = prefix + cont + " " * (len(branch) - len(cont))

        for i, k in enumerate(kids):
            walk(k, child_prefix, i == len(kids) - 1, False)

    for r in summary.roots:
        walk(r, "", True, True)

    return "\n".join(lines)


def render_concept_progress(lib, summary, mark=lambda qid: " "):
    """Render a ConceptSummary as an indented text tree, one concept per
    node, each showing ``[mastered/total]`` in place of a mark -- how
    many of the plan questions that teach it are mastered, out of how
    many there are.
    """
    return _render_concept_progress_tree(
        summary,
        mark,
        lambda done, total: "[%d/%d] " % (done, total),
        align_under_name=True,
    )


# Circle glyphs for render_concept_progress_graphics, empty to full:
# WHITE CIRCLE, CIRCLE WITH UPPER RIGHT QUADRANT BLACK, CIRCLE WITH
# RIGHT HALF BLACK, CIRCLE WITH ALL BUT UPPER LEFT QUADRANT BLACK,
# BLACK CIRCLE.
_PROGRESS_CIRCLES = "○◔◑◕●"


def _progress_circle(done, total):
    """The fill-progression circle for ``done`` out of ``total``,
    bucketed by exact thirds (not a rounded percentage): empty at 0,
    full only at 100%, and the two middle glyphs split at 1/3 and 2/3.
    """
    if done == 0:
        return _PROGRESS_CIRCLES[0]
    if done == total:
        return _PROGRESS_CIRCLES[4]
    if 3 * done <= total:
        return _PROGRESS_CIRCLES[1]
    if 3 * done <= 2 * total:
        return _PROGRESS_CIRCLES[2]
    return _PROGRESS_CIRCLES[3]


def render_concept_progress_graphics(lib, summary, mark=lambda qid: " "):
    """Render a ConceptSummary as an indented text tree, one concept per
    node, each showing a fill-progression circle in place of a mark:
    empty for 0% mastered, increasingly filled through the thirds, and
    solid only at 100% -- see ``_progress_circle``. A child's own
    corner lines up directly under its parent's circle (not its name,
    unlike ``render_concept_progress``): a bare glyph is its own
    anchor, with no brackets to force a different convention.
    """
    return _render_concept_progress_tree(
        summary,
        mark,
        lambda done, total: _progress_circle(done, total) + " ",
        align_under_name=False,
    )
