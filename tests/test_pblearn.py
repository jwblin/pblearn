import base64
import ctypes
import glob
import json
import os
import random
import tempfile
import unittest
from argparse import Namespace
from unittest.mock import MagicMock, patch

import pblearn
from pblearn.cli import list_modules, list_questions, main
from pblearn.graph import (
    ConceptSummary,
    CycleError,
    _apportion,
    _progress_circle,
    _select_by_type_mix,
    build_plan,
    concept_depths,
    mastered_concept_tree,
    prerequisite_concepts,
    render_concept_progress,
    render_concept_progress_graphics,
    render_concept_summary,
    render_tree,
    summarize_by_concepts,
)
from pblearn.gui.__main__ import (
    _confirm_exit,
    _set_macos_titlebar_color,
    _set_windows_titlebar_color,
)
from pblearn.gui.bridge import _ABOUT_DIR, Api, LockedError
from pblearn.gui.ocr import DEFAULT_MIN_SIMILARITY, OcrError, ocr_image
from pblearn.library import (
    Library,
    LibraryError,
    bundled_modules_dir,
    default_only,
    default_paths,
    load_library,
)
from pblearn.question import QuestionError, parse_question
from pblearn.rc import (
    RCError,
    load_rc,
    parse_rc,
    rc_bool,
    rc_grading_toolchain,
    rc_int,
    rc_module_paths,
    rc_type_mix,
    write_rc,
)
from pblearn import badge, clone, mint, verify
from pblearn.session import (
    IO,
    attempt,
    effective_mastery,
    effective_type,
    learn_more_text,
    mastered,
    next_question,
    shuffled_mc,
    unlocked,
)
from pblearn.store import STRUGGLE_CLEAR, STRUGGLE_THRESHOLD, Store

BUNDLED_MODULES_DIR = os.path.join(os.path.dirname(pblearn.__file__), "modules")


def _bundled_question_files(module="*"):
    """Question Markdown files on disk for a bundled module, or all of them.

    Counts by walking the filesystem directly (via glob), independent of
    Library/parse_question, so tests that assert a question count do not
    need updating by hand whenever a question file is added or removed.
    """
    pattern = os.path.join(
        BUNDLED_MODULES_DIR, module, "questions", "**", "*.md"
    )
    return glob.glob(pattern, recursive=True)


def _front_matter_type(path):
    """Read a question file's ``type:`` entry straight from its text."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()

    end = lines.index("---", 1)
    for line in lines[1:end]:
        if line.startswith("type:"):
            return line.split(":", 1)[1].strip()

    return None


class ScriptIO(IO):
    """IO that replays scripted answers and writes ``code`` in place of an
    editor session.
    """

    def __init__(self, answers, code=None):
        """Set up the answer queue, the code to 'edit' in, and the captured
        output.
        """
        self.answers, self.code, self.out = list(answers), code, []

    def say(self, t=""):
        """Capture output instead of printing."""
        self.out.append(t)

    def ask(self, p):
        """Return the next scripted answer."""
        return self.answers.pop(0)

    def edit(self, path):
        """Overwrite the work file with the scripted code."""
        if self.code is not None:
            with open(path, "w") as f:
                f.write(self.code)


class T(unittest.TestCase):
    """End-to-end tests of planning, grading, mastery and handwritten flows."""

    def setUp(self):
        """Create a temp data dir, store and library for each test."""
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)
        self.lib = load_library(default_paths(self.tmp.name))

    def tearDown(self):
        """Remove the temp data dir."""
        self.tmp.cleanup()

    def test_plan_crosses_modules(self):
        """A goal in one module pulls in prerequisites from another."""
        plan = build_plan(self.lib, ["trace.exam"])

        self.assertEqual(plan.order[0], "py.print")
        self.assertIn("py.functions", plan.order)
        self.assertEqual(plan.order[-1], "trace.exam")

    def test_printing_output_is_a_pool(self):
        """In the trace.exam plan, output is satisfied by 2 of 3 print
        questions, and variables unlock only after both chosen ones.
        """
        plan = build_plan(self.lib, ["trace.exam"])
        chosen = plan.edges["py.variables"]

        self.assertEqual(len(chosen), 2)
        self.assertTrue(set(chosen) <= {"py.print", "py.print2", "py.print3"})

        self.store.data["goals"] = ["trace.exam"]
        self.store.record(chosen[0], "correct")

        self.assertEqual(next_question(self.store, self.lib), chosen[1])

        self.store.record(chosen[1], "correct")

        self.assertEqual(next_question(self.store, self.lib), "py.variables")

    def _pool_lib(self):
        """Build a library where goal ``exam`` requires 2 of 3 ``output``."""
        lib = Library()
        specs = [("exam", "requires: 2 of output\n")] + [
            (pid, "teaches: output\n") for pid in ("p1", "p2", "p3")
        ]

        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        return lib

    def test_pool_selection(self):
        """``2 of output`` pulls in exactly two distinct pool questions."""
        plan = build_plan(self._pool_lib(), ["exam"])

        self.assertEqual(plan.edges["exam"], ["p1", "p2"])
        self.assertEqual(plan.order, ["p1", "p2", "exam"])

    def test_pool_labeled_in_tree(self):
        """Pool members are labeled in the tree; other prerequisites are not."""
        lib = self._pool_lib()
        plan = build_plan(lib, ["exam"])
        lines = render_tree(lib, plan).splitlines()
        pooled = [ln for ln in lines if "pool: 2 of 3 in 'output'" in ln]

        self.assertEqual(len(pooled), 2)
        self.assertFalse("pool" in lines[0])

    def test_pool_prefers_mastered(self):
        """Mastered pool questions fill the slots before unmastered ones."""
        plan = build_plan(self._pool_lib(), ["exam"], mastered={"p2", "p3"})

        self.assertEqual(sorted(plan.edges["exam"]), ["p2", "p3"])

    def test_pool_too_big(self):
        """Requiring more pool members than exist is an error."""
        lib = Library()
        q = parse_question(
            "---\nid: a\ntype: short\nrequires: 3 of output\n"
            "answer: x\n---\nq"
        )
        lib.questions["a"] = q
        lib.concepts["output"] = ["a"]

        with self.assertRaises(LibraryError):
            build_plan(lib, ["a"])

    def test_apportion_exact_fit(self):
        """Weights divide evenly into the requested total."""
        result = _apportion(
            {"code": 80, "mc": 10, "short": 10},
            10,
            {"code": 100, "mc": 100, "short": 100},
        )

        self.assertEqual(result, {"code": 8, "mc": 1, "short": 1})

    def test_apportion_relative_weights(self):
        """Weights are relative, not required to sum to 100."""
        result = _apportion(
            {"code": 8, "mc": 1, "short": 1},
            10,
            {"code": 100, "mc": 100, "short": 100},
        )

        self.assertEqual(result, {"code": 8, "mc": 1, "short": 1})

    def test_apportion_rounding_remainder_goes_to_first_listed_type(self):
        """A tied fractional remainder is broken by dict iteration
        order (the order types were written in the mix), not a set's
        hash-dependent order -- confirmed deterministic across
        PYTHONHASHSEED elsewhere; here just checking the specific
        rule.
        """
        result = _apportion(
            {"alpha": 1, "beta": 1, "gamma": 1},
            1,
            {"alpha": 100, "beta": 100, "gamma": 100},
        )

        self.assertEqual(result, {"alpha": 1, "beta": 0, "gamma": 0})

    def test_apportion_shortfall_redistributes(self):
        """A type with too few candidates to fill its share
        contributes only what it has; the rest goes to the other
        types, proportionally.
        """
        result = _apportion(
            {"code": 80, "mc": 10, "short": 10},
            10,
            {"code": 2, "mc": 100, "short": 100},
        )

        self.assertEqual(result, {"code": 2, "mc": 4, "short": 4})

    def test_apportion_cascading_shortfall(self):
        """A second type exhausting mid-redistribution still reaches
        the requested total via the remaining type.
        """
        result = _apportion(
            {"code": 70, "mc": 20, "short": 10},
            20,
            {"code": 2, "mc": 3, "short": 100},
        )

        self.assertEqual(result, {"code": 2, "mc": 3, "short": 15})

    def test_apportion_takes_everyone_when_total_equals_capacity(self):
        """No-op case: requesting exactly as many as exist takes every
        candidate of every type, regardless of weights.
        """
        result = _apportion(
            {"code": 80, "mc": 10, "short": 10},
            12,
            {"code": 4, "mc": 4, "short": 4},
        )

        self.assertEqual(result, {"code": 4, "mc": 4, "short": 4})

    def _type_mix_lib(self):
        """Build a library where concept ``output`` has 8 ``code``, 1
        ``mc`` and 1 ``short`` provider.
        """
        lib = Library()
        specs = [("c%d" % i, "code") for i in range(1, 9)]
        specs += [("m1", "mc"), ("s1", "short")]

        for qid, qtype in specs:
            extra = (
                "choices:\n  - a\n  - b\nanswer: a\n"
                if qtype == "mc"
                else "answer: x\n"
                if qtype == "short"
                else "```expected\nx\n```\n"
            )
            body = "---\nid: %s\ntype: %s\nteaches: output\n%s---\nq\n%s" % (
                qid,
                qtype,
                extra if qtype != "code" else "",
                extra if qtype == "code" else "",
            )
            q = parse_question(body)
            lib.questions[qid] = q
            lib.concepts.setdefault("output", []).append(qid)

        return lib

    def test_select_by_type_mix_no_mix_is_unchanged(self):
        """With no type_mix configured for the concept, selection is
        byte-identical to plain rank()-based selection.
        """
        lib = self._type_mix_lib()
        plan = build_plan(lib, ["5 of output"])

        self.assertEqual(len(plan.edges["output"]), 5)
        # load order, no mastery/struggling signal: first 5 by rank(),
        # which here is just load order -- the 5 code questions.
        self.assertEqual(plan.edges["output"], ["c1", "c2", "c3", "c4", "c5"])

    def test_select_by_type_mix_applies_configured_ratio(self):
        """A configured type_mix biases pool selection toward the
        given type ratio, filling the rest from other types.
        """
        lib = self._type_mix_lib()
        lib.type_mix = {"output": {"code": 80, "mc": 10, "short": 10}}

        plan = build_plan(lib, ["10 of output"])

        picked = plan.edges["output"]
        self.assertEqual(len(picked), 10)
        by_type = {}
        for qid in picked:
            by_type.setdefault(lib.questions[qid].type, 0)
            by_type[lib.questions[qid].type] += 1

        self.assertEqual(by_type, {"code": 8, "mc": 1, "short": 1})

    def test_select_by_type_mix_single_pick_honors_mix(self):
        """The same mix also shapes a plain, non-pool bare concept
        reference (pick_count=1), not just an explicit pool.
        """
        lib = Library()
        q = parse_question(
            "---\nid: q1\ntype: short\nrequires: output\nanswer: x\n---\nq"
        )
        lib.questions["q1"] = q
        c1 = parse_question(
            "---\nid: c1\ntype: code\nteaches: output\n---\nq\n"
            "```expected\nx\n```\n"
        )
        m1 = parse_question(
            "---\nid: m1\ntype: mc\nteaches: output\nchoices:\n"
            "  - a\n  - b\nanswer: a\n---\nq"
        )
        lib.questions["c1"] = c1
        lib.questions["m1"] = m1
        lib.concepts["output"] = ["c1", "m1"]
        lib.type_mix = {"output": {"mc": 100}}

        plan = build_plan(lib, ["q1"])

        self.assertEqual(plan.edges["q1"], ["m1"])

    def test_select_by_type_mix_noop_under_require_full_pools(self):
        """When every provider is taken anyway (require_full_pools),
        a configured mix changes nothing -- there's nothing left to
        choose between.
        """
        lib = self._type_mix_lib()
        lib.type_mix = {"output": {"code": 100}}

        plan = build_plan(lib, ["output"], require_full_pools=True)

        self.assertEqual(
            sorted(plan.edges["output"]), sorted(lib.concepts["output"])
        )

    def test_goal_pool_selection(self):
        """A goal written ``N of name`` adds the concept itself as a node,
        with N chosen providers as its children, not an expansion to
        every provider.
        """
        plan = build_plan(self._pool_lib(), ["2 of output"])

        self.assertEqual(plan.goals, ["output"])
        self.assertEqual(plan.edges["output"], ["p1", "p2"])
        self.assertEqual(plan.order, ["p1", "p2", "output"])

    def test_goal_pool_rendered_as_concept_node(self):
        """The concept line has no id, just a mark; its children carry
        the pool note, same as a ``requires:`` pool.
        """
        lib = self._pool_lib()
        plan = build_plan(lib, ["2 of output"])
        lines = render_tree(lib, plan).splitlines()

        self.assertEqual(lines[0], "[ ] output")
        self.assertEqual(
            sum("pool: 2 of 3 in 'output'" in ln for ln in lines), 2
        )

    def test_concept_node_marked_mastered_when_all_children_are(self):
        """A concept's own mark is ✓ only once every child it has in the
        plan is mastered.
        """
        lib = self._pool_lib()
        plan = build_plan(lib, ["2 of output"])
        mark = lambda qid: "✓" if qid == "p1" else " "

        lines = render_tree(lib, plan, mark).splitlines()
        self.assertEqual(lines[0], "[ ] output")

        mark = lambda qid: "✓"
        lines = render_tree(lib, plan, mark).splitlines()
        self.assertEqual(lines[0], "[✓] output")

    def test_render_tree_concise_drops_title_and_pool_note(self):
        """``concise=True`` shows only the mark and id for a question,
        and leaves a concept node's line unchanged (it never had a
        title or its own pool note).
        """
        lib = self._pool_lib()
        plan = build_plan(lib, ["2 of output"])

        lines = render_tree(lib, plan, concise=True).splitlines()

        self.assertEqual(lines[0], "[ ] output")
        self.assertEqual(lines[1], " ├─ [ ] p1")
        self.assertEqual(lines[2], " └─ [ ] p2")
        self.assertFalse(any("pool" in ln for ln in lines))

    def test_pool_override_from_goal_raises_nested_count(self):
        """An explicit pool goal for a concept overrides the count used
        by a nested ``requires:`` pool for that same concept -- moving
        the gate, not just adding an independent top-level node.
        """
        plan = build_plan(self._pool_lib(), ["exam", "3 of output"])

        self.assertEqual(sorted(plan.edges["exam"]), ["p1", "p2", "p3"])

    def test_pool_override_from_goal_lowers_nested_count(self):
        """The override works in either direction -- lowering a
        nested pool's count too, not just raising it.
        """
        lib = Library()
        specs = [("exam", "requires: 3 of output\n")] + [
            (pid, "teaches: output\n") for pid in ("p1", "p2", "p3", "p4")
        ]
        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        plan = build_plan(lib, ["exam", "2 of output"])

        self.assertEqual(len(plan.edges["exam"]), 2)

    def test_pool_override_turns_a_plain_requirement_into_a_pool(self):
        """An override for a concept applies even where content wrote
        it as a plain, non-pooled ``requires: concept`` reference --
        this is what lets a recursive sweep turn a prerequisite that
        was never a pool into one, not just resize an existing pool.
        """
        lib = Library()
        specs = [("exam", "requires: output\n")] + [
            (pid, "teaches: output\n") for pid in ("p1", "p2")
        ]
        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        plan = build_plan(lib, ["exam", "2 of output"])

        self.assertEqual(sorted(plan.edges["exam"]), ["p1", "p2"])

    def test_pool_override_too_big_is_an_error(self):
        """An override that exceeds the concept's provider count still
        raises, same as an over-large count baked into content.
        """
        with self.assertRaises(LibraryError):
            build_plan(self._pool_lib(), ["exam", "4 of output"])

    def _module_lib(self, extra_question=None):
        """Build a library with a module ``m`` whose own three
        questions all teach ``output`` directly (not as a nested
        ``requires:`` of some other goal) -- a whole-module goal
        otherwise pulls in every one of them unconditionally, with no
        notion of a pool at all (the real gap this is testing). An
        optional fourth question, also in ``m``, can additionally
        teach a second, never-overridden concept.
        """
        lib = Library()
        specs = [(pid, "teaches: output\n") for pid in ("o1", "o2", "o3")]
        if extra_question:
            specs.append(
                (
                    extra_question,
                    "teaches:\n  - output\n  - other\n",
                )
            )

        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        lib.modules["m"] = {"questions": [qid for qid, _ in specs]}

        return lib

    def test_module_goal_respects_pool_override(self):
        """Reported directly: a whole-module goal made a separate
        pool override for one of its own concepts a no-op, since
        module expansion never consulted goal_pool_overrides at all.
        An explicit ``2 of output`` goal caps the module's own three
        ``output``-teaching questions down to 2, in both plan.order
        (what must be mastered) and plan.edges (the pool note's own
        count) -- not just a display artifact.
        """
        plan = build_plan(self._module_lib(), ["m", "2 of output"])

        output_qids = [q for q in ("o1", "o2", "o3") if q in plan.order]
        self.assertEqual(sorted(output_qids), ["o1", "o2"])
        self.assertEqual(sorted(plan.edges["output"]), ["o1", "o2"])
        self.assertNotIn("o3", plan.goals)

    def test_module_goal_pool_override_keeps_questions_teaching_other_concepts(
        self,
    ):
        """A module question that teaches *both* the capped concept
        and a second, never-overridden one is always kept -- cutting
        it to satisfy the first concept's cap would silently drop
        the only thing providing the second.
        """
        lib = self._module_lib(extra_question="o4")
        plan = build_plan(lib, ["m", "2 of output"])

        self.assertIn("o4", plan.order)
        self.assertIn("o4", plan.goals)

    def test_module_goal_pool_override_coexists_with_nested_requirement(self):
        """The cap applies the same way regardless of *how*
        goal_pool_overrides came to include this concept -- here,
        output is both one of module m's own concepts and a nested
        ``requires:`` of a separate goal, exercised together. This is
        also what makes bridge.py's own recursive=True sweep (a
        concept and all its prerequisites) need no extra code of its
        own here: it only ever populates goal_pool_overrides with
        more plain ``N of concept`` entries before build_plan() runs,
        never anything build_plan() itself needs to special-case.
        """
        lib = self._module_lib()
        q = parse_question(
            "---\nid: exam\ntype: short\nrequires: output\nanswer: x\n---\nq"
        )
        lib.questions["exam"] = q

        plan = build_plan(lib, ["m", "exam", "2 of output"])

        output_qids = [q for q in ("o1", "o2", "o3") if q in plan.order]
        self.assertEqual(len(output_qids), 2)

    def test_require_full_pools_overrides_an_explicit_pool_count(self):
        """With the flag, ``2 of output`` pulls in all 3 providers,
        not 2.
        """
        plan = build_plan(self._pool_lib(), ["exam"], require_full_pools=True)

        self.assertEqual(sorted(plan.edges["exam"]), ["p1", "p2", "p3"])

    def test_require_full_pools_overrides_a_bare_requirement(self):
        """With the flag, a bare ``requires: output`` (normally just
        one provider) also pulls in every provider.
        """
        lib = Library()
        specs = [("exam", "requires: output\n")] + [
            (pid, "teaches: output\n") for pid in ("p1", "p2", "p3")
        ]
        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        without_flag = build_plan(lib, ["exam"])
        self.assertEqual(len(without_flag.edges["exam"]), 1)

        with_flag = build_plan(lib, ["exam"], require_full_pools=True)
        self.assertEqual(sorted(with_flag.edges["exam"]), ["p1", "p2", "p3"])

    def test_require_full_pools_respects_a_manual_pool_set(self):
        """A manual ``pool set`` override (an explicit goal-list
        entry) IS the concept's established pool size, so it's kept,
        not blown out to every provider, while the flag is on -- the
        flag only replaces a question's own, possibly smaller or
        inconsistent ``requires:`` count with this established size,
        it doesn't force "every provider" regardless of one.
        """
        plan = build_plan(
            self._pool_lib(),
            ["exam", "2 of output"],
            require_full_pools=True,
        )

        self.assertEqual(sorted(plan.edges["exam"]), ["p1", "p2"])

    def test_prerequisite_concepts_finds_pooled_requirement(self):
        """prerequisite_concepts() reports a concept pooled by a
        question's own requires:, reached through the real, ranked
        tree.
        """
        lib = self._pool_lib()
        plan = build_plan(lib, ["exam"])

        self.assertEqual(prerequisite_concepts(lib, plan), {"output"})

    def test_prerequisite_concepts_includes_non_pooled_requirement(self):
        """A plain, non-pooled requires: reference is reported too --
        unlike the old pooled-only discovery, a recursive sweep needs
        to find every prerequisite concept, not just ones content
        already wrote as a pool.
        """
        lib = Library()
        specs = [("exam", "requires: output\n"), ("p1", "teaches: output\n")]
        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        plan = build_plan(lib, ["exam"])

        self.assertEqual(prerequisite_concepts(lib, plan), {"output"})

    def test_prerequisite_concepts_excludes_goals_own_top_level_pool(self):
        """A goal's own explicit pool isn't reported -- only concepts
        reached via some question's requires: are, since the goal
        itself is never "discovered," only set directly.
        """
        lib = self._pool_lib()
        plan = build_plan(lib, ["2 of output"])

        self.assertEqual(prerequisite_concepts(lib, plan), set())

    def test_summarize_by_concepts_skips_untaught_question(self):
        """An untaught question (``exam``, no ``teaches:``) is skipped
        transparently; its concept-taught prerequisite becomes a root.
        """
        plan = build_plan(self._pool_lib(), ["exam"], mastered={"p2", "p3"})
        summary = summarize_by_concepts(self._pool_lib(), plan)

        self.assertEqual(summary.roots, ["output"])
        self.assertNotIn("exam", summary.concept_questions)
        self.assertEqual(
            sorted(summary.concept_questions["output"]), ["p2", "p3"]
        )
        self.assertEqual(summary.concept_edges.get("output", []), [])

    def test_summarize_by_concepts_builds_concept_chain(self):
        """Each question's concept depends on the nearest taught
        concept of its own prerequisites, skipping through untaught
        questions (``trace.exam``, ``trace.loop``) transparently.
        """
        plan = build_plan(self.lib, ["trace.exam"])
        summary = summarize_by_concepts(self.lib, plan)

        self.assertEqual(summary.roots, ["functions"])
        self.assertEqual(summary.concept_edges["functions"], ["loops"])
        self.assertEqual(summary.concept_edges["loops"], ["conditionals"])
        self.assertEqual(summary.concept_edges["variables"], ["output"])
        self.assertEqual(
            sorted(summary.concept_questions["output"]),
            ["py.print", "py.print2"],
        )
        self.assertNotIn("trace.exam", summary.concept_edges)
        self.assertNotIn("trace.loop", summary.concept_edges)

    def test_summarize_by_concepts_merges_a_goal_pool_node(self):
        """A goal-level concept pool's own pseudo-node is ignored; its
        chosen providers are picked up like any other question.
        """
        plan = build_plan(self._pool_lib(), ["2 of output"])
        summary = summarize_by_concepts(self._pool_lib(), plan)

        self.assertEqual(summary.roots, ["output"])
        self.assertEqual(
            sorted(summary.concept_questions["output"]), ["p1", "p2"]
        )

    def test_summarize_by_concepts_detects_derived_cycle(self):
        """A cycle can appear in the derived concept graph even when
        the question-level plan has none (two questions each teaching
        the concept the other depends on).
        """
        lib = Library()
        specs = [
            ("q1", "teaches: X\nrequires: q2\n"),
            ("q2", "teaches: Y\n"),
            ("q3", "teaches: Y\nrequires: q4\n"),
            ("q4", "teaches: X\n"),
        ]
        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )

        plan = build_plan(lib, ["q1", "q3"])
        with self.assertRaises(CycleError):
            summarize_by_concepts(lib, plan)

    def test_concept_depths_linear_chain(self):
        """A linear chain gets consecutive depths, roots at 0."""
        summary = ConceptSummary(["A"], {"A": ["B"], "B": ["C"]}, {})

        self.assertEqual(concept_depths(summary), {"A": 0, "B": 1, "C": 2})

    def test_concept_depths_diamond_uses_longest_path(self):
        """A concept reachable via two paths of different lengths
        gets the longer one, not the shorter -- the more conservative
        reading of "deeper" when more than one path exists.
        """
        summary = ConceptSummary(
            ["A"], {"A": ["B", "D"], "B": ["C"], "D": ["C"]}, {}
        )

        self.assertEqual(concept_depths(summary)["C"], 2)

    def test_concept_depths_pool_siblings_are_equal(self):
        """Pool siblings (all direct prerequisites of the same
        concept) land at the same depth.
        """
        summary = ConceptSummary(["exam"], {"exam": ["p1", "p2", "p3"]}, {})

        depths = concept_depths(summary)
        self.assertEqual(depths["p1"], depths["p2"])
        self.assertEqual(depths["p1"], depths["p3"])

    def test_mastered_concept_tree_only_includes_fully_mastered(self):
        """A concept with any unmastered question (p3) is pruned
        entirely, even though a requirement needing fewer than all of
        its questions would already be satisfied.
        """
        summary = ConceptSummary(
            ["variables"],
            {"variables": ["output"]},
            {"variables": ["v1"], "output": ["p1", "p2", "p3"]},
        )

        tree = mastered_concept_tree(summary, {"v1", "p1", "p2"})

        self.assertEqual(tree, [{"name": "variables", "children": []}])

    def test_mastered_concept_tree_includes_a_fully_mastered_child(self):
        """Once every one of a child concept's questions is mastered
        too, it appears nested under its parent.
        """
        summary = ConceptSummary(
            ["variables"],
            {"variables": ["output"]},
            {"variables": ["v1"], "output": ["p1", "p2"]},
        )

        tree = mastered_concept_tree(summary, {"v1", "p1", "p2"})

        self.assertEqual(
            tree,
            [
                {
                    "name": "variables",
                    "children": [{"name": "output", "children": []}],
                }
            ],
        )

    def test_mastered_concept_tree_unmastered_root_is_excluded(self):
        """An unmastered root concept doesn't appear at all, even if
        it has fully-mastered children underneath it.
        """
        summary = ConceptSummary(
            ["variables"],
            {"variables": ["output"]},
            {"variables": ["v1", "v2"], "output": ["p1"]},
        )

        tree = mastered_concept_tree(summary, {"v1", "p1"})

        self.assertEqual(tree, [])

    def test_mastered_concept_tree_dedupes_a_repeated_concept(self):
        """A concept reached via two different parents is expanded
        once and marked a repeat the second time, not duplicated.
        """
        summary = ConceptSummary(
            ["a", "b"],
            {"a": ["shared"], "b": ["shared"]},
            {"a": ["qa"], "b": ["qb"], "shared": ["qs"]},
        )

        tree = mastered_concept_tree(summary, {"qa", "qb", "qs"})

        self.assertEqual(
            tree,
            [
                {
                    "name": "a",
                    "children": [{"name": "shared", "children": []}],
                },
                {"name": "b", "children": [{"name": "shared", "repeat": True}]},
            ],
        )

    def test_render_concept_summary_shows_questions_and_mastery(self):
        """Each concept line shows a mark (✓ only once every listed
        question is mastered) and its own "Questions:" sub-list.
        """
        lib = self._pool_lib()
        plan = build_plan(lib, ["2 of output"])
        mark = lambda qid: "✓" if qid == "p1" else " "

        text = render_concept_summary(
            lib, summarize_by_concepts(lib, plan), mark
        )
        lines = text.splitlines()

        self.assertEqual(lines[0], "[ ] output")
        self.assertIn("    Questions:", lines)
        self.assertIn("       [✓] p1  (p1)", lines)
        self.assertIn("       [ ] p2  (p2)", lines)

        text = render_concept_summary(
            lib, summarize_by_concepts(lib, plan), lambda qid: "✓"
        )
        self.assertTrue(text.startswith("[✓] output"))

    def test_render_concept_summary_concise(self):
        """``concise=True`` drops each question's title under a
        concept, keeping the "Questions:" label and the concept line.
        """
        lib = self._pool_lib()
        plan = build_plan(lib, ["2 of output"])

        text = render_concept_summary(
            lib, summarize_by_concepts(lib, plan), concise=True
        )
        lines = text.splitlines()

        self.assertEqual(lines[0], "[ ] output")
        self.assertIn("    Questions:", lines)
        self.assertIn("       [ ] p1", lines)
        self.assertIn("       [ ] p2", lines)

    def test_render_concept_summary_aligns_under_concept_name(self):
        """ "Questions:" and a child concept's own bracket both line up
        under the parent concept's name, with a "│" continuing through
        the "Questions:" block down to the child's own branch corner.
        """
        lib = Library()
        specs = [
            ("q1", "teaches: parent\nrequires: q2\n"),
            ("q2", "teaches: child\n"),
        ]
        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )

        plan = build_plan(lib, ["q1"])
        text = render_concept_summary(lib, summarize_by_concepts(lib, plan))
        lines = text.splitlines()

        self.assertEqual(lines[0], "[ ] parent")
        self.assertEqual(lines[1], " │  Questions:")
        self.assertEqual(lines[3], " └─ [ ] child")
        self.assertEqual(lines[0].index("parent"), lines[1].index("Q"))
        self.assertEqual(lines[0].index("parent"), lines[3].index("["))

    def test_render_concept_summary_dedups_a_shared_leaf_concept(self):
        """A leaf concept reached from two different goal roots is
        rendered in full once, then as "↑ shown above" -- unlike
        render_tree's leaf question, it isn't cheap to repeat, since
        it carries its own "Questions:" block.
        """
        lib = Library()
        specs = [
            ("q1", "teaches: A\nrequires: q3\n"),
            ("q2", "teaches: B\nrequires: q3\n"),
            ("q3", "teaches: C\n"),
        ]
        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )

        plan = build_plan(lib, ["q1", "q2"])
        text = render_concept_summary(lib, summarize_by_concepts(lib, plan))
        lines = text.splitlines()

        self.assertEqual(lines[3], " └─ [ ] C")
        self.assertIn("[ ] q3", "\n".join(lines[3:6]))
        self.assertEqual(lines[-1], " └─ [ ] C  ↑ shown above")

    def test_sum_by_concepts_end_to_end(self):
        """``plan --sum-by-concepts`` (and ``status``) render the
        concept view via the CLI.
        """
        self._cli("goal", "add", "2 of output")

        for cmd in ("plan", "status"):
            code, out = self._cli(cmd, "--sum-by-concepts")
            self.assertEqual(code, 0)
            lines = out.splitlines()
            self.assertEqual(lines[0], "[ ] output")
            self.assertIn("    Questions:", lines)

        code, out = self._cli("plan", "--sum-by-concepts", "--concise")
        self.assertEqual(code, 0)
        self.assertIn("       [ ] py.print", out.splitlines())

    def test_render_concept_progress_shows_mastered_over_total(self):
        """Each concept shows ``[mastered/total]`` from the plan
        questions that teach it, with no "Questions:" sub-list.
        """
        lib = self._pool_lib()
        plan = build_plan(lib, ["2 of output"])
        mark = lambda qid: "✓" if qid == "p1" else " "

        text = render_concept_progress(
            lib, summarize_by_concepts(lib, plan), mark
        )

        self.assertEqual(text, "[1/2] output")

    def test_render_concept_progress_aligns_under_concept_name(self):
        """A child's own bracket lines up under its parent's *name*,
        not its mark -- the mark's width varies with the digits in
        ``[mastered/total]``, so it can't be the alignment anchor the
        way render_tree's fixed-width mark is.
        """
        lib = Library()
        specs = [
            ("q1", "teaches: parent\nrequires: q2\n"),
            ("q2", "teaches: child\n"),
        ]
        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )

        plan = build_plan(lib, ["q1"])
        text = render_concept_progress(lib, summarize_by_concepts(lib, plan))
        lines = text.splitlines()

        self.assertEqual(lines[0], "[0/1] parent")
        self.assertEqual(lines[1], "   └─ [0/1] child")
        self.assertEqual(lines[0].index("parent"), lines[1].index("["))

    def test_render_concept_progress_dedups_a_shared_leaf_concept(self):
        """A leaf concept reached from two goal roots is shown in full
        once, then as "↑ shown above" -- [mastered/total] is a pure
        function of the concept, identical on every repeat, so
        repeating it risks making the remaining total look bigger than
        it is, even though it costs only one line either way.
        """
        lib = Library()
        specs = [
            ("q1", "teaches: A\nrequires: q3\n"),
            ("q2", "teaches: B\nrequires: q3\n"),
            ("q3", "teaches: C\n"),
        ]
        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )

        plan = build_plan(lib, ["q1", "q2"])
        text = render_concept_progress(lib, summarize_by_concepts(lib, plan))
        lines = text.splitlines()

        self.assertEqual(lines[1], "   └─ [0/1] C")
        self.assertEqual(lines[3], "   └─ [0/1] C  ↑ shown above")

    def test_sum_by_progress_end_to_end(self):
        """``plan --sum-by-progress`` (and ``status``) show
        [mastered/total] via the CLI, unaffected by ``--concise``.
        """
        self._cli("goal", "add", "2 of output")

        for cmd in ("plan", "status"):
            code, out = self._cli(cmd, "--sum-by-progress")
            self.assertEqual(code, 0)
            self.assertIn("[0/2] output", out.splitlines())

        code, out = self._cli("plan", "--sum-by-progress", "--concise")
        self.assertEqual(code, 0)
        self.assertIn("[0/2] output", out.splitlines())

        code, out = self._cli("plan", "--sum-by-progress", "--sum-by-concepts")
        self.assertEqual(code, 1)
        self.assertIn("can't be used together", out)

    def test_progress_circle_buckets(self):
        """0 is empty, 100% is solid, and the two middle glyphs split
        at exact thirds (not a rounded percentage).
        """
        self.assertEqual(_progress_circle(0, 5), "○")
        self.assertEqual(_progress_circle(1, 3), "◔")  # exactly 1/3
        self.assertEqual(_progress_circle(2, 6), "◔")  # exactly 1/3
        self.assertEqual(_progress_circle(2, 3), "◑")  # exactly 2/3
        self.assertEqual(_progress_circle(4, 6), "◑")  # exactly 2/3
        self.assertEqual(_progress_circle(4, 5), "◕")
        self.assertEqual(_progress_circle(1, 1), "●")

    def test_render_concept_progress_graphics_aligns_under_concept_mark(self):
        """A child's own corner lines up directly under its parent's
        circle -- a bare glyph is its own anchor, unlike
        ``render_concept_progress``'s "[M/N] ", which has to align
        under the *name* instead since it has no single anchor
        character of its own. Checked three levels deep, since a
        root's circle (no branch of its own) happens to coincide with
        where a corner would be anyway, masking a bug that only shows
        up from the second level down, where a parent's own branch
        separates its corner from its circle.
        """
        lib = Library()
        specs = [
            ("q1", "teaches: grandparent\nrequires: q2\n"),
            ("q2", "teaches: parent\nrequires: q3\n"),
            ("q3", "teaches: child\n"),
        ]
        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )

        plan = build_plan(lib, ["q1"])
        text = render_concept_progress_graphics(
            lib, summarize_by_concepts(lib, plan)
        )
        lines = text.splitlines()

        self.assertEqual(lines[0], "○ grandparent")
        self.assertEqual(lines[1], "└─ ○ parent")
        self.assertEqual(lines[2], "   └─ ○ child")
        self.assertEqual(lines[0].index("○"), lines[1].index("└"))
        self.assertEqual(lines[1].index("○"), lines[2].index("└"))

    def test_sum_by_progress_graphics_end_to_end(self):
        """``plan --sum-by-progress-graphics`` (and ``status``) show a
        fill circle via the CLI, unaffected by ``--concise``, and
        can't combine with either other ``--sum-by`` option.
        """
        self._cli("goal", "add", "2 of output")

        for cmd in ("plan", "status"):
            code, out = self._cli(cmd, "--sum-by-progress-graphics")
            self.assertEqual(code, 0)
            self.assertIn("○ output", out.splitlines())

        code, out = self._cli("plan", "--sum-by-progress-graphics", "--concise")
        self.assertEqual(code, 0)
        self.assertIn("○ output", out.splitlines())

        code, out = self._cli(
            "plan", "--sum-by-progress-graphics", "--sum-by-progress"
        )
        self.assertEqual(code, 1)
        self.assertIn("can't be used together", out)

        code, out = self._cli(
            "plan", "--sum-by-progress-graphics", "--sum-by-concepts"
        )
        self.assertEqual(code, 1)
        self.assertIn("can't be used together", out)

    def test_goal_pool_prefers_mastered(self):
        """Mastered providers fill a goal pool's slots first, same as a
        ``requires:`` pool.
        """
        plan = build_plan(self._pool_lib(), ["2 of output"], mastered={"p3"})

        self.assertIn("p3", plan.edges["output"])

    def test_bare_concept_goal_pools_all_providers(self):
        """A bare concept goal (no ``N of``) becomes a concept node too,
        with every provider as a child, labeled ``M of M``.
        """
        plan = build_plan(self._pool_lib(), ["output"])

        self.assertEqual(plan.goals, ["output"])
        self.assertEqual(sorted(plan.edges["output"]), ["p1", "p2", "p3"])
        self.assertEqual(plan.pools[("output", "p1")], "3 of 3 in 'output'")

    def test_two_independent_concept_goals_are_sibling_nodes(self):
        """Two unrelated concept goals each become their own top-level
        node; neither is flattened into individual provider goals.
        """
        lib = self._pool_lib()
        q = parse_question(
            "---\nid: c1\ntype: short\nteaches: comments\nanswer: x\n---\nq"
        )
        lib.questions["c1"] = q
        lib.concepts["comments"] = ["c1"]

        plan = build_plan(lib, ["comments", "2 of output"])

        self.assertEqual(plan.goals, ["comments", "output"])
        self.assertEqual(plan.edges["comments"], ["c1"])
        self.assertEqual(plan.edges["output"], ["p1", "p2"])

    def test_bare_id_and_module_goals_unaffected(self):
        """A question id or module name goal still expands via
        ``Library.expand``, not the concept-node treatment.
        """
        plan = build_plan(self.lib, ["trace.exam"])
        self.assertEqual(plan.goals, ["trace.exam"])

        plan = build_plan(self.lib, ["intro_python"])
        self.assertNotIn("intro_python", plan.goals)
        self.assertIn("py.loops", plan.goals)

    def test_goal_pool_too_big_is_a_clean_error(self):
        """Asking a goal pool for more providers than exist is an error,
        same message shape as a ``requires:`` pool.
        """
        with self.assertRaises(LibraryError):
            build_plan(self._pool_lib(), ["5 of output"])

    def test_next_question_skips_goal_pool_concept_node(self):
        """``next_question`` never returns the concept node itself, only
        one of its chosen providers.
        """
        self.store.data["goals"] = ["2 of output"]
        lib = self._pool_lib()

        self.assertEqual(next_question(self.store, lib), "p1")

    def test_pool_avoids_struggling_provider(self):
        """A struggling pool member is passed over for a fresh one."""
        plan = build_plan(self._pool_lib(), ["exam"], struggling={"p1"})

        self.assertEqual(plan.edges["exam"], ["p2", "p3"])

    def test_pool_falls_back_to_least_recently_struggled(self):
        """If every remaining provider is struggling, the one least
        recently attempted is used.
        """
        plan = build_plan(
            self._pool_lib(),
            ["exam"],
            struggling={"p1", "p2", "p3"},
            last_attempt={"p1": 30, "p2": 10, "p3": 20},
        )

        self.assertEqual(plan.edges["exam"], ["p2", "p3"])

    def test_next_question_prefers_a_cold_sibling_over_a_warm_one(self):
        """After one correct (but not yet mastering) answer on a pool
        member, next_question recommends an untouched sibling instead
        of asking the same one again immediately.
        """
        self.store.data["goals"] = ["2 of output"]
        lib = self._pool_lib()

        self.store.record("p1", "correct")

        self.assertEqual(next_question(self.store, lib), "p2")

    def test_next_question_returns_to_a_warm_sibling_once_both_are_warm(
        self,
    ):
        """Once every chosen pool member is warm (one correct each,
        neither mastered), the one answered longest ago comes back
        around for its next attempt -- "come back again" for the one
        not just answered.
        """
        self.store.data["goals"] = ["2 of output"]
        lib = self._pool_lib()

        self.store.record("p1", "correct")
        self.store.record("p2", "correct")

        self.assertEqual(next_question(self.store, lib), "p1")

        self.store.record("p1", "correct")

        self.assertTrue(mastered(self.store, lib, "p1"))
        self.assertEqual(next_question(self.store, lib), "p2")

    def test_next_question_still_retries_same_question_after_incorrect(
        self,
    ):
        """An incorrect answer doesn't make next_question move on to
        a sibling -- only a correct, not-yet-mastered answer does.
        """
        self.store.data["goals"] = ["2 of output"]
        lib = self._pool_lib()

        self.store.record("p1", "incorrect")

        self.assertEqual(next_question(self.store, lib), "p1")

    def test_mastered_practice_mode_any_correct_ever_and_permanent(self):
        """Under practice_mode, one correct attempt ever (not a
        trailing streak) is enough to master a question, and it stays
        mastered even after a later wrong attempt -- unlike normal
        mode's streak-based un-mastering.
        """
        lib = Library()
        q = parse_question(
            "---\nid: a\ntype: short\nmastery: 3\nanswer: x\n---\nq"
        )
        lib.questions["a"] = q
        lib.practice_mode = True

        self.store.record("a", "incorrect")
        self.assertFalse(mastered(self.store, lib, "a"))

        self.store.record("a", "correct")
        self.assertTrue(mastered(self.store, lib, "a"))

        self.store.record("a", "incorrect")
        self.assertTrue(mastered(self.store, lib, "a"))

    def test_unlocked_practice_mode_ignores_prerequisites(self):
        """Under practice_mode, unlocked() is true even for a question
        whose prerequisites are nowhere near mastered.
        """
        plan = build_plan(self.lib, ["trace.exam"])
        qid = plan.order[-1]

        self.assertFalse(unlocked(self.store, self.lib, plan, qid))

        self.lib.practice_mode = True
        self.assertTrue(unlocked(self.store, self.lib, plan, qid))

    def test_next_question_practice_mode_does_not_immediately_retry(self):
        """Under practice_mode, a wrong answer doesn't make
        next_question repeat it immediately while an untried sibling
        is still available -- the opposite of normal mode's
        cold-before-warm preference, which exists to bring a wrong
        answer back soon.
        """
        self.store.data["goals"] = ["2 of output"]
        lib = self._pool_lib()
        lib.practice_mode = True

        plan = build_plan(
            lib, self.store.goals, require_full_pools=lib.require_full_pools
        )
        chosen = plan.edges["output"]
        self.assertEqual(len(chosen), 2)

        self.store.record(chosen[0], "incorrect")

        self.assertEqual(next_question(self.store, lib), chosen[1])

    def test_practice_mode_pool_selection_ignores_mastery_and_struggling(
        self,
    ):
        """Under practice_mode, pool selection is unaffected by which
        members are mastered or struggling -- normal mode's
        mastery-first preference would pick a different pair for
        these two differing inputs; practice mode picks the same pair
        either way, since both calls share the same concept,
        candidates and goals (see graph._stable_random_key).
        """
        lib = self._pool_lib()
        lib.practice_mode = True

        plan_a = build_plan(lib, ["exam"], mastered={"p1"})
        plan_b = build_plan(lib, ["exam"], mastered={"p3"})

        self.assertEqual(plan_a.edges["exam"], plan_b.edges["exam"])

    def test_attempt_shows_solution_in_practice_mode_even_when_wrong(self):
        """Under practice_mode, a question's solution block is shown
        after every attempt, right or wrong.
        """
        q = parse_question(
            "---\nid: a\ntype: short\nanswer: 4\n---\n"
            "q\n\n```solution\nThe answer is 4.\n```\n"
        )
        lib = Library()
        lib.questions["a"] = q
        lib.practice_mode = True

        io = ScriptIO(["wrong"])
        attempt(q, lib, self.store, io)

        self.assertTrue(any("The answer is 4." in line for line in io.out))

    def test_attempt_does_not_show_solution_outside_practice_mode(self):
        """Without practice_mode, no solution text follows an attempt,
        even though the question has one.
        """
        q = parse_question(
            "---\nid: a\ntype: short\nanswer: 4\n---\n"
            "q\n\n```solution\nThe answer is 4.\n```\n"
        )
        lib = Library()
        lib.questions["a"] = q

        io = ScriptIO(["wrong"])
        attempt(q, lib, self.store, io)

        self.assertFalse(any("The answer is 4." in line for line in io.out))

    def test_learn_more_text_fallback_rule(self):
        """learn_more_text() resolves: outcome-specific block wins
        when present, else the generic learn_more block covers both
        outcomes, else None.
        """
        both = parse_question(
            "---\nid: a\ntype: short\nanswer: 4\n---\nq\n\n"
            "```learn_more\ngeneric\n```\n\n"
            "```learn_more_correct\ncorrect-specific\n```\n"
        )
        self.assertEqual(learn_more_text(both, True), "correct-specific\n")
        self.assertEqual(learn_more_text(both, False), "generic\n")

        incorrect_only = parse_question(
            "---\nid: b\ntype: short\nanswer: 4\n---\nq\n\n"
            "```learn_more_incorrect\nonly-incorrect\n```\n"
        )
        self.assertIsNone(learn_more_text(incorrect_only, True))
        self.assertEqual(
            learn_more_text(incorrect_only, False), "only-incorrect\n"
        )

        neither = parse_question("---\nid: c\ntype: short\nanswer: 4\n---\nq\n")
        self.assertIsNone(learn_more_text(neither, True))
        self.assertIsNone(learn_more_text(neither, False))

    def test_attempt_shows_learn_more_on_wrong_when_enabled(self):
        """A wrong attempt shows the resolved learn_more text when
        lib.learn_more_on_wrong is on, independent of practice_mode.
        """
        q = parse_question(
            "---\nid: a\ntype: short\nanswer: 4\n---\n"
            "q\n\n```learn_more\nSee section 6.2.4.\n```\n"
        )
        lib = Library()
        lib.questions["a"] = q
        lib.learn_more_on_wrong = True

        io = ScriptIO(["wrong"])
        attempt(q, lib, self.store, io)

        self.assertTrue(any("See section 6.2.4." in line for line in io.out))

    def test_attempt_hides_learn_more_on_wrong_when_disabled(self):
        """The same wrong attempt shows nothing when
        lib.learn_more_on_wrong is off (the default).
        """
        q = parse_question(
            "---\nid: a\ntype: short\nanswer: 4\n---\n"
            "q\n\n```learn_more\nSee section 6.2.4.\n```\n"
        )
        lib = Library()
        lib.questions["a"] = q

        io = ScriptIO(["wrong"])
        attempt(q, lib, self.store, io)

        self.assertFalse(any("See section 6.2.4." in line for line in io.out))

    def test_attempt_shows_learn_more_on_right_when_enabled(self):
        """A correct attempt shows the resolved learn_more text when
        lib.learn_more_on_right is on.
        """
        q = parse_question(
            "---\nid: a\ntype: short\nanswer: 4\n---\n"
            "q\n\n```learn_more\nSee section 6.2.4.\n```\n"
        )
        lib = Library()
        lib.questions["a"] = q
        lib.learn_more_on_right = True

        io = ScriptIO(["4"])
        attempt(q, lib, self.store, io)

        self.assertTrue(any("See section 6.2.4." in line for line in io.out))

    def test_attempt_hides_learn_more_on_right_when_disabled(self):
        """The same correct attempt shows nothing when
        lib.learn_more_on_right is off (the default).
        """
        q = parse_question(
            "---\nid: a\ntype: short\nanswer: 4\n---\n"
            "q\n\n```learn_more\nSee section 6.2.4.\n```\n"
        )
        lib = Library()
        lib.questions["a"] = q

        io = ScriptIO(["4"])
        attempt(q, lib, self.store, io)

        self.assertFalse(any("See section 6.2.4." in line for line in io.out))

    def test_code_handwritten_shows_learn_more_too(self):
        """_code_handwritten's own tail shows learn_more the same
        way attempt()'s shared tail does, for the same setting.
        """
        from unittest import mock

        q = parse_question(
            "---\nid: a\ntype: code_handwritten\n"
            "---\nq\n\n```expected\n4\n```\n\n"
            "```learn_more_correct\nNice work.\n```\n"
        )
        lib = Library()
        lib.questions["a"] = q
        lib.learn_more_on_right = True

        with tempfile.TemporaryDirectory() as scratch:
            photo = os.path.join(scratch, "photo.png")
            with open(photo, "w") as f:
                f.write("placeholder")

            with mock.patch(
                "pblearn.gui.ocr.ocr_image", return_value="print(4)"
            ), mock.patch(
                "pblearn.gui.ocr.check_similarity", return_value=None
            ):
                io = ScriptIO([photo], code="print(4)")
                attempt(q, lib, self.store, io)

        self.assertTrue(any("Nice work." in line for line in io.out))

    def test_attempt_handwritten_pending_shows_solution_in_practice_mode(
        self,
    ):
        """A non-self-grading handwritten submission also gets the
        solution shown right after it's recorded as pending, under
        practice_mode.
        """
        q = parse_question(
            "---\nid: a\ntype: handwritten\n---\n"
            "q\n\n```solution\nModel solution text.\n```\n"
        )
        lib = Library()
        lib.questions["a"] = q
        lib.practice_mode = True

        src = os.path.join(self.tmp.name, "scan.png")
        with open(src, "w", encoding="utf-8") as f:
            f.write("x")

        io = ScriptIO([src])
        result = attempt(q, lib, self.store, io)

        self.assertEqual(result, "pending")
        self.assertTrue(any("Model solution text." in line for line in io.out))

    def test_struggling_set_three_consecutive_incorrect(self):
        """A question becomes struggling after 3 consecutive wrong
        attempts, not before.
        """
        self.store.record("a", "incorrect")
        self.store.record("a", "incorrect")
        self.assertFalse(self.store.struggling("a"))

        self.store.record("a", "incorrect")
        self.assertTrue(self.store.struggling("a"))

    def test_struggling_clears_only_after_two_consecutive_correct(self):
        """One correct answer interrupts the incorrect run but does not
        clear struggling; a second consecutive correct answer does.
        """
        for _ in range(3):
            self.store.record("a", "incorrect")
        self.assertTrue(self.store.struggling("a"))

        self.store.record("a", "correct")
        self.assertTrue(self.store.struggling("a"))

        self.store.record("a", "correct")
        self.assertFalse(self.store.struggling("a"))

    def test_last_attempt_time(self):
        """``last_attempt_time`` is None until attempted, then the most
        recent attempt's timestamp.
        """
        self.assertIsNone(self.store.last_attempt_time("a"))

        self.store.record("a", "incorrect")
        first = self.store.last_attempt_time("a")
        self.store.data["attempts"]["a"][-1]["t"] = 10
        self.store.record("a", "correct")
        self.store.data["attempts"]["a"][-1]["t"] = 20

        self.assertEqual(self.store.last_attempt_time("a"), 20)
        self.assertIsNotNone(first)

    def test_next_question_swaps_out_struggling_provider(self):
        """Once a pool member starts struggling, practice moves on to a
        different, fresh provider instead of repeating it.
        """
        self.store.data["goals"] = ["exam"]
        lib = self._pool_lib()

        q = next_question(self.store, lib)
        self.assertEqual(q, "p1")

        for _ in range(3):
            self.store.record("p1", "incorrect")

        self.assertEqual(next_question(self.store, lib), "p2")

    def _cli(self, *args):
        """Run the CLI on the temp home; return (exit code, output text)."""
        io = ScriptIO([])
        code = main(["--home", self.tmp.name] + list(args), io)

        return code, "\n".join(io.out)

    def test_plan_preview_by_saved_plan_name(self):
        """``plan NAME`` previews a saved plan's tree without switching."""
        self._cli("plan", "new", "mine", "py.loops")
        self._cli("plan", "new", "other", "py.types")  # now active, not mine

        code, out = self._cli("plan", "mine")
        self.assertEqual(code, 0)
        self.assertIn("Plan: mine (preview)", out)
        self.assertIn("Loops", out)
        self.assertEqual(Store(self.tmp.name).active, "other")  # unchanged

    def test_plan_preview_falls_back_to_goal(self):
        """``plan NAME`` still previews a bare goal when NAME is not a plan."""
        code, out = self._cli("plan", "py.loops")
        self.assertEqual(code, 0)
        self.assertNotIn("Plan:", out)
        self.assertIn("Loops", out)

    def test_plan_preview_combines_plan_and_goal_names(self):
        """A saved plan name and a goal name can be previewed together."""
        self._cli("plan", "new", "mine", "py.loops")

        code, out = self._cli("plan", "mine", "py.print")
        self.assertEqual(code, 0)
        self.assertIn("Loops", out)
        self.assertIn("Printing output", out)

    def test_plan_preview_empty_saved_plan(self):
        """Previewing a saved plan with no goals says so instead of
        suggesting ``goal add``.
        """
        self._cli("plan", "new", "blank")

        code, out = self._cli("plan", "blank")
        self.assertEqual(code, 0)
        self.assertIn("'blank' has no goals.", out)
        self.assertNotIn("goal add", out)

    def test_named_plans_save_use_list(self):
        """Save current goals as a plan, switch away, switch back, list."""
        self._cli("goal", "add", "py.loops")

        code, out = self._cli("plan", "save", "course-a")
        self.assertEqual(code, 0)
        self.assertIn("now active", out)

        self._cli("plan", "save", "course-b", "py.types")
        self.assertEqual(Store(self.tmp.name).goals, ["py.loops"])

        code, out = self._cli("plan", "use", "course-b")
        self.assertEqual(code, 0)
        self.assertEqual(Store(self.tmp.name).goals, ["py.types"])

        self._cli("plan", "use", "course-a")
        self.assertEqual(Store(self.tmp.name).goals, ["py.loops"])

        code, out = self._cli("plan", "list")
        self.assertIn("* course-a: py.loops", out)
        self.assertIn("  course-b: py.types", out)

    def test_plan_new_starts_fresh(self):
        """``plan new`` creates and activates a plan without the old goals."""
        self._cli("goal", "add", "py.loops")
        self._cli("plan", "save", "old")

        code, out = self._cli("plan", "new", "fresh", "py.types")
        self.assertEqual(code, 0)
        self.assertIn("Created plan 'fresh'", out)
        self.assertIn("now active", out)

        store = Store(self.tmp.name)
        self.assertEqual(store.goals, ["py.types"])
        self.assertEqual(store.active, "fresh")
        self.assertEqual(store.plans["old"], ["py.loops"])

        self._cli("goal", "add", "py.print")

        self.assertEqual(Store(self.tmp.name).plans["old"], ["py.loops"])

    def test_plan_new_empty_and_guards(self):
        """New plans may start empty; existing names and unsaved goals guard."""
        code, out = self._cli("plan", "new", "blank")
        self.assertEqual(code, 0)
        self.assertEqual(Store(self.tmp.name).goals, [])

        self.assertEqual(self._cli("plan", "new", "blank")[0], 1)
        self.assertEqual(self._cli("plan", "new", "bad name")[0], 1)
        self.assertEqual(self._cli("plan", "new", "x", "nope")[0], 1)
        self.assertEqual(self._cli("plan", "new")[0], 1)
        self.assertEqual(self._cli("plan", "new", "blank", "--force")[0], 0)

        self._cli("plan", "delete", "blank")  # goals now unsaved
        self._cli("goal", "add", "py.loops")

        code, out = self._cli("plan", "new", "y")
        self.assertEqual(code, 1)
        self.assertIn("not saved", out)
        self.assertEqual(Store(self.tmp.name).goals, ["py.loops"])
        self.assertEqual(self._cli("plan", "new", "y", "--force")[0], 0)
        self.assertEqual(Store(self.tmp.name).goals, [])

    def test_active_plan_follows_goal_changes(self):
        """Editing goals while a plan is active updates the saved plan."""
        self._cli("goal", "add", "py.loops")
        self._cli("plan", "save", "mine")
        self._cli("goal", "add", "py.types")

        self.assertEqual(
            Store(self.tmp.name).plans["mine"], ["py.loops", "py.types"]
        )

    def test_goal_change_warns_when_plan_active(self):
        """Changing goals under an active plan warns; no-ops and unsaved
        goals do not.
        """
        code, out = self._cli("goal", "add", "py.loops")
        self.assertNotIn("Note:", out)

        self._cli("plan", "save", "mine")

        code, out = self._cli("goal", "add", "py.types")
        self.assertIn("Note: plan 'mine' is active", out)

        code, out = self._cli("goal", "add", "py.types")  # already a goal
        self.assertNotIn("Note:", out)

        code, out = self._cli("goal", "list")
        self.assertNotIn("Note:", out)

        code, out = self._cli("goal", "remove", "py.types")
        self.assertIn("Note: plan 'mine' is active", out)

    def test_goal_pool_end_to_end(self):
        """``goal add "N of concept"`` shows the concept as a plan node
        with N children, and the mastered-count summary excludes it.
        """
        code, out = self._cli("goal", "add", "2 of output")
        self.assertEqual(code, 0)

        code, out = self._cli("plan")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "[ ] output")
        self.assertEqual(sum("← pool: 2 of 3" in ln for ln in lines), 2)
        self.assertIn("0 of 2 questions mastered.", out)

        code, out = self._cli("goal", "add", "50 of output")
        self.assertEqual(code, 1)
        self.assertIn("only 3 available", out)

    def test_plan_concise_flag(self):
        """``--concise`` drops titles and pool notes, for both ``plan``
        and ``status``.
        """
        self._cli("goal", "add", "py.loops")

        for cmd in ("plan", "status"):
            code, out = self._cli(cmd, "--concise")
            self.assertEqual(code, 0)
            self.assertIn("[ ] py.loops", out)
            self.assertNotIn("Loops", out)
            self.assertNotIn("(py.loops)", out)

    def test_two_concept_goals_render_as_sibling_nodes(self):
        """A bare concept goal and a pool goal together each show up as
        their own top-level concept node, at the same indentation, not
        flattened or merged (the originally reported bug).
        """
        code, out = self._cli("goal", "add", "loops", "2 of output")
        self.assertEqual(code, 0)

        code, out = self._cli("plan")
        self.assertEqual(code, 0)
        lines = out.splitlines()

        self.assertEqual(lines[0], "[ ] loops")
        self.assertTrue(lines[1].startswith(" └─ [ ] Loops  (py.loops)"))
        self.assertIn("1 of 1 in 'loops'", lines[1])

        output_line = lines.index("[ ] output")
        self.assertTrue(
            lines[output_line + 1].startswith(" ├─ [ ] Printing output")
        )

    def test_concept_goal_mastery_mark_end_to_end(self):
        """A concept's plan line shows a check mark only once every
        provider in its pool is mastered.
        """
        code, out = self._cli("goal", "add", "quoting")
        self.assertEqual(code, 0)

        code, out = self._cli("plan")
        self.assertTrue(out.splitlines()[0].startswith("[ ] quoting"))

        Store(self.tmp.name).record("py.print4", "correct")

        code, out = self._cli("plan")
        self.assertTrue(out.splitlines()[0].startswith("[✓] quoting"))

    def test_plan_use_guards_unsaved_goals(self):
        """Switching away from unsaved goals needs --force."""
        self._cli("goal", "add", "py.loops")
        self._cli("plan", "save", "a")
        self._cli("goal", "clear")
        self._cli("plan", "save", "b", "py.types")
        self._cli("plan", "delete", "a")  # active plan removed: goals unsaved
        self._cli("goal", "add", "py.loops")

        code, out = self._cli("plan", "use", "b")
        self.assertEqual(code, 1)
        self.assertIn("not saved", out)
        self.assertEqual(Store(self.tmp.name).goals, ["py.loops"])

        code, out = self._cli("plan", "use", "b", "--force")
        self.assertEqual(code, 0)
        self.assertEqual(Store(self.tmp.name).goals, ["py.types"])

    def test_plan_save_errors(self):
        """Bad names, overwrites, unknown goals and unknown plans are errors."""
        self._cli("plan", "save", "a", "py.loops")

        self.assertEqual(self._cli("plan", "save", "bad name")[0], 1)
        self.assertEqual(self._cli("plan", "save", "a", "py.types")[0], 1)
        self.assertEqual(self._cli("plan", "save", "c", "nope")[0], 1)
        self.assertEqual(self._cli("plan", "use", "missing")[0], 1)
        self.assertEqual(self._cli("plan", "delete", "missing")[0], 1)
        self.assertNotIn("c", Store(self.tmp.name).plans)

        code, _ = self._cli("plan", "save", "a", "py.types", "--force")
        self.assertEqual(code, 0)
        self.assertEqual(Store(self.tmp.name).plans["a"], ["py.types"])

    def test_plan_switch_keeps_progress(self):
        """Mastery is shared across plans."""
        self._cli("plan", "save", "a", "py.print")
        self._cli("plan", "save", "b", "py.print")
        fresh = Store(self.tmp.name)  # self.store is stale after CLI writes
        fresh.record("py.print", "correct")
        fresh.record("py.print", "correct")
        self._cli("plan", "use", "a")

        code, out = self._cli("status")
        self.assertIn("Plan: a", out)
        self.assertIn("[✓] Printing output", out)

    def test_plan_copy_is_independent(self):
        """Copying a plan snapshots its goals; later edits do not link back."""
        self._cli("plan", "new", "a", "py.loops")

        code, out = self._cli("plan", "copy", "a", "b")
        self.assertEqual(code, 0)
        self.assertIn("Copied plan 'a' to 'b'", out)
        self.assertEqual(Store(self.tmp.name).plans["b"], ["py.loops"])

        self._cli("goal", "add", "py.types")  # edits the active plan, "a"

        store = Store(self.tmp.name)
        self.assertEqual(store.plans["a"], ["py.loops", "py.types"])
        self.assertEqual(store.plans["b"], ["py.loops"])

    def test_plan_copy_carries_attempt_history(self):
        """Mastery earned under the original plan already applies to the
        copy, because attempts belong to the question, not the plan.
        """
        self._cli("plan", "new", "a", "py.print")
        fresh = Store(self.tmp.name)  # self.store is stale after CLI writes
        fresh.record("py.print", "correct")
        fresh.record("py.print", "correct")

        self._cli("plan", "copy", "a", "b")
        code, out = self._cli("plan", "use", "b")
        self.assertEqual(code, 0)

        code, out = self._cli("status")
        self.assertIn("[✓] Printing output", out)
        self.assertIn("1 of 1 questions mastered", out)

    def test_plan_copy_onto_active_plan_updates_goals(self):
        """Copying onto the active plan updates the current goals too."""
        self._cli("plan", "new", "a", "py.loops")
        self._cli("plan", "new", "b", "py.types")

        code, out = self._cli("plan", "copy", "a", "b", "--force")
        self.assertEqual(code, 0)
        self.assertIn("now active", out)
        self.assertEqual(Store(self.tmp.name).goals, ["py.loops"])

    def test_plan_copy_errors(self):
        """Unknown SRC, an existing DST, SRC == DST and bad names are
        errors.
        """
        self._cli("plan", "new", "a", "py.loops")

        self.assertEqual(self._cli("plan", "copy")[0], 1)
        self.assertEqual(self._cli("plan", "copy", "a")[0], 1)
        self.assertEqual(self._cli("plan", "copy", "missing", "b")[0], 1)
        self.assertEqual(self._cli("plan", "copy", "a", "a")[0], 1)
        self.assertEqual(self._cli("plan", "copy", "a", "bad name")[0], 1)

        self._cli("plan", "save", "b", "py.types")  # b exists, not active
        code, out = self._cli("plan", "copy", "a", "b")
        self.assertEqual(code, 1)
        self.assertIn("use --force", out)

        code, out = self._cli("plan", "copy", "a", "b", "--force")
        self.assertEqual(code, 0)
        self.assertEqual(Store(self.tmp.name).plans["b"], ["py.loops"])

    def test_pool_set_recursive_changes_rendered_tree(self):
        """``pool set GOAL N --recursive`` finds every pooled concept
        in GOAL's closure and actually changes the plan's rendered
        tree, not just what ``pool list`` reports.
        """
        self._cli("goal", "add", "trace.exam")

        code, out = self._cli("pool", "set", "trace.exam", "3", "--recursive")
        self.assertEqual(code, 0)
        self.assertIn("output", out)

        code, out = self._cli("plan")
        self.assertIn("3 of 3 in 'output'", out)
        self.assertIn("Printing a number", out)  # the 3rd provider

    def test_pool_set_single_overrides_just_that_concept(self):
        """``pool set CONCEPT N`` (no --recursive) overrides exactly
        one concept.
        """
        self._cli("goal", "add", "trace.exam")

        code, out = self._cli("pool", "set", "output", "3")
        self.assertEqual(code, 0)

        code, out = self._cli("plan")
        self.assertIn("3 of 3 in 'output'", out)

    def test_pool_set_dials_back_an_existing_override(self):
        """Running ``pool set`` again for the same concept replaces
        the previous override, without needing --recursive again.
        """
        self._cli("goal", "add", "trace.exam")
        self._cli("pool", "set", "trace.exam", "3", "--recursive")

        code, out = self._cli("pool", "set", "output", "2")
        self.assertEqual(code, 0)

        self.assertEqual(Store(self.tmp.name).goals.count("2 of output"), 1)
        code, out = self._cli("plan")
        self.assertIn("2 of 3 in 'output'", out)

    def test_pool_list_and_clear(self):
        """``pool list`` shows current overrides; ``pool clear`` drops
        them all, reverting to content's own counts.
        """
        self._cli("goal", "add", "trace.exam")

        code, out = self._cli("pool", "list")
        self.assertEqual(code, 0)
        self.assertIn("No pool overrides", out)

        self._cli("pool", "set", "output", "3")
        code, out = self._cli("pool", "list")
        self.assertIn("output: 3", out)

        code, out = self._cli("pool", "clear")
        self.assertEqual(code, 0)
        self.assertNotIn("3 of output", Store(self.tmp.name).goals)

        code, out = self._cli("plan")
        self.assertIn("2 of 3 in 'output'", out)  # back to content's own

    def test_pool_remove_one_override(self):
        """``pool remove CONCEPT`` drops just that one override."""
        self._cli("goal", "add", "trace.exam")
        self._cli("pool", "set", "output", "3")

        code, out = self._cli("pool", "remove", "output")
        self.assertEqual(code, 0)
        self.assertNotIn("3 of output", Store(self.tmp.name).goals)

    def test_pool_set_too_big_is_a_clean_error(self):
        """An override exceeding available providers is a clean
        error, not a traceback.
        """
        self._cli("goal", "add", "trace.exam")

        code, out = self._cli("pool", "set", "output", "4")
        self.assertEqual(code, 1)
        self.assertIn("only 3 available", out)

    def test_pool_require_full_persists_and_affects_the_plan(self):
        """pool require-full is a .pblearnrc setting, not a goal, and
        a plan built afterward reflects it.
        """
        self._cli("goal", "add", "trace.exam")

        code, out = self._cli("plan")
        self.assertIn("2 of 3 in 'output'", out)

        code, out = self._cli("pool", "require-full")
        self.assertEqual(code, 0)
        self.assertEqual(Store(self.tmp.name).goals, ["trace.exam"])

        code, out = self._cli("plan")
        self.assertIn("3 of 3 in 'output'", out)

        code, out = self._cli("pool", "allow-partial")
        self.assertEqual(code, 0)

        code, out = self._cli("plan")
        self.assertIn("2 of 3 in 'output'", out)

    def test_effective_mastery_uses_override_when_set(self):
        """effective_mastery returns the library's override,
        regardless of the question's own mastery value, and falls
        back to it correctly when unset.
        """
        q = self.lib.questions["py.print"]
        self.assertEqual(effective_mastery(self.lib, q.id), q.mastery)

        self.lib.mastery_override = 5
        self.assertEqual(effective_mastery(self.lib, q.id), 5)

    def test_effective_type_remaps_only_ids_in_code_handwritten_ids(self):
        """effective_type remaps only a "code" question whose id is
        in lib.code_handwritten_ids to "code_handwritten"; every
        other type, and an already-code_handwritten question, is
        unaffected either way.
        """
        code_q = parse_question(
            "---\nid: c\ntype: code\n---\nq\n\n```expected\n1\n```\n"
        )
        ch_q = parse_question(
            "---\nid: ch\ntype: code_handwritten\n---\nq\n\n```expected\n1\n```\n"
        )
        mc_q = parse_question(
            "---\nid: m\ntype: mc\nchoices:\n  - a\n  - b\nanswer: a\n---\nq\n"
        )

        lib = Library()
        for q in (code_q, ch_q, mc_q):
            lib.questions[q.id] = q

        self.assertEqual(effective_type(lib, code_q), "code")
        self.assertEqual(effective_type(lib, ch_q), "code_handwritten")
        self.assertEqual(effective_type(lib, mc_q), "mc")

        lib.code_handwritten_ids = {"c"}

        self.assertEqual(effective_type(lib, code_q), "code_handwritten")
        self.assertEqual(effective_type(lib, ch_q), "code_handwritten")
        self.assertEqual(effective_type(lib, mc_q), "mc")

    def test_shuffled_mc_reorders_choices_for_any_count_not_just_four(self):
        """shuffled_mc reorders an mc question's choices and
        recomputes answer to match, for a choice count other than
        four -- proving the index math isn't hard-coded to any
        particular length -- and never mutates the original question.
        """
        q = parse_question(
            "---\nid: m\ntype: mc\nchoices:\n"
            "  - one\n  - two\n  - three\n  - four\n  - five\n"
            "answer: d\n---\nq\n"
        )

        shuffled = shuffled_mc(q, rng=random.Random(1234))

        self.assertEqual(sorted(shuffled.choices), sorted(q.choices))
        self.assertEqual(len(shuffled.choices), 5)
        self.assertNotEqual(shuffled.choices, q.choices)
        new_index = ord(shuffled.answer[0]) - ord("a")
        self.assertEqual(shuffled.choices[new_index], "four")
        self.assertEqual(shuffled.id, q.id)

        # The original, library-cached Question is never mutated.
        self.assertEqual(q.choices, ["one", "two", "three", "four", "five"])
        self.assertEqual(q.answer, ["d"])

    def test_attempt_does_not_randomize_mc_choices_by_default(self):
        """With lib.randomize_mc_choices left at its default (False),
        attempt() shows and grades an mc question in its authored
        order, unchanged.
        """
        q = self.lib.questions["py.types"]

        io = ScriptIO(["b"])
        result = attempt(q, self.lib, self.store, io)

        self.assertEqual(result, "correct")
        out = "\n".join(io.out)
        self.assertIn("a) int", out)
        self.assertIn("b) float", out)
        self.assertIn("c) str", out)
        self.assertIn("d) bool", out)

    def test_attempt_randomizes_mc_choices_when_enabled(self):
        """Under lib.randomize_mc_choices, attempt() shows an mc
        question's choices reshuffled and grades the response against
        that same shuffled order, not the authored one.

        random.shuffle is forced to reverse the list instead of a
        real shuffle, so the resulting order -- and which letter is
        then correct -- is known ahead of time without needing to
        inspect captured output mid-test.
        """
        self.lib.randomize_mc_choices = True
        q = self.lib.questions["py.types"]  # choices: int, float, str, bool

        with patch("pblearn.session.random.shuffle", lambda lst: lst.reverse()):
            io = ScriptIO(["c"])  # reversed: bool, str, float, int
            result = attempt(q, self.lib, self.store, io)

        self.assertEqual(result, "correct")
        out = "\n".join(io.out)
        self.assertIn("a) bool", out)
        self.assertIn("b) str", out)
        self.assertIn("c) float", out)
        self.assertIn("d) int", out)

        # The library's own cached Question is never mutated.
        self.assertEqual(q.choices, ["int", "float", "str", "bool"])
        self.assertEqual(q.answer, ["b"])

    def test_code_set_clear_and_list(self):
        """code set/clear/bare-list round-trip through .pblearnrc,
        mirroring type-mix set/clear/bare-list.
        """
        code, out = self._cli("code")
        self.assertEqual(code, 0)
        self.assertIn("No code_handwritten count configured", out)

        code, out = self._cli("code", "set", "output", "2")
        self.assertEqual(code, 0)
        self.assertIn("Set code_handwritten to 2 for 'output'", out)

        code, out = self._cli("code")
        self.assertIn("output: 2", out)

        code, out = self._cli("code", "clear", "output")
        self.assertEqual(code, 0)

        code, out = self._cli("code")
        self.assertIn("No code_handwritten count configured", out)

    def test_code_set_accepts_all(self):
        """code set CONCEPT all stores the literal 'all', never a
        shortfall warning.
        """
        code, out = self._cli("code", "set", "output", "all")
        self.assertEqual(code, 0)
        self.assertNotIn("warning", out)

        code, out = self._cli("code")
        self.assertIn("output: all", out)

    def test_code_set_rejects_bad_count(self):
        """code set CONCEPT with a non-numeric or negative count is a
        clean error, nothing written.
        """
        code, out = self._cli("code", "set", "output", "banana")
        self.assertEqual(code, 1)
        self.assertIn("error:", out)

        code, out = self._cli("code", "set", "output", "-1")
        self.assertEqual(code, 1)
        self.assertIn("error:", out)

        code, out = self._cli("code")
        self.assertIn("No code_handwritten count configured", out)

    def test_code_set_warns_on_shortfall(self):
        """code set CONCEPT N warns, right away, when N exceeds how
        many eligible code questions the concept actually has; code
        list surfaces the same shortfall afterward.
        """
        code, out = self._cli("code", "set", "output", "10")
        self.assertEqual(code, 0)
        self.assertIn("only 3 eligible code question(s)", out)
        self.assertIn("3 will be handwritten, not 10", out)

        code, out = self._cli("code")
        self.assertIn("only 3 eligible code question(s)", out)

    def test_code_set_all_unconfigured_skips_already_configured(self):
        """code set N --all-unconfigured only touches concepts with
        no existing code_handwritten entry -- output, set by hand to
        1 beforehand, stays 1, not overwritten by the bulk 2.
        """
        self._cli("code", "set", "output", "1")
        self._cli("code", "set", "2", "--all-unconfigured")

        code, out = self._cli("code")
        self.assertIn("output: 1", out)
        self.assertNotIn("output: 2", out)

    def test_code_set_all_unconfigured_reports_when_nothing_left(self):
        """code set N --all-unconfigured with every concept already
        configured reports that instead of writing anything.
        """
        self._cli("code", "set", "all", "--all-unconfigured")

        code, out = self._cli("code", "set", "1", "--all-unconfigured")
        self.assertEqual(code, 0)
        self.assertIn("already has a code_handwritten count", out)

    def test_code_all_unconfigured_rejects_other_actions(self):
        """--all-unconfigured only applies to 'set'."""
        code, out = self._cli("code", "clear", "output", "--all-unconfigured")
        self.assertEqual(code, 1)
        self.assertIn("only applies to 'set'", out)

    def test_practice_mode_set_clear_and_show(self):
        """practice-mode enable/disable/bare-show round-trip through
        .pblearnrc, mirroring code require-handwritten/allow-typed.
        """
        code, out = self._cli("practice-mode")
        self.assertEqual(code, 0)
        self.assertIn("Proficiency mode", out)

        code, out = self._cli("practice-mode", "enable")
        self.assertEqual(code, 0)
        self.assertIn("enabled", out)

        code, out = self._cli("practice-mode")
        self.assertIn("Practice mode is on", out)

        code, out = self._cli("practice-mode", "disable")
        self.assertEqual(code, 0)

        code, out = self._cli("practice-mode")
        self.assertIn("Proficiency mode", out)

    def test_practice_mode_persists_and_affects_library(self):
        """practice-mode enable is a .pblearnrc setting, not a goal,
        and a reloaded library reflects it.
        """
        self._cli("practice-mode", "enable")

        lib = load_library(default_paths(self.tmp.name), home=self.tmp.name)
        self.assertTrue(lib.practice_mode)

    def test_mc_set_clear_and_show(self):
        """mc randomize/no-randomize/bare-show round-trip through
        .pblearnrc, mirroring practice-mode enable/disable/bare-show.
        """
        code, out = self._cli("mc")
        self.assertEqual(code, 0)
        self.assertIn("fixed (not randomized)", out)

        code, out = self._cli("mc", "randomize")
        self.assertEqual(code, 0)
        self.assertIn("randomized", out)

        code, out = self._cli("mc")
        self.assertIn("is randomized", out)

        code, out = self._cli("mc", "no-randomize")
        self.assertEqual(code, 0)

        code, out = self._cli("mc")
        self.assertIn("fixed (not randomized)", out)

    def test_mc_randomize_persists_and_affects_library(self):
        """mc randomize is a .pblearnrc setting, not a goal, and a
        reloaded library reflects it.
        """
        self._cli("mc", "randomize")

        lib = load_library(default_paths(self.tmp.name), home=self.tmp.name)
        self.assertTrue(lib.randomize_mc_choices)

    def test_learn_more_set_clear_and_show(self):
        """learn-more wrong|right enable|disable/bare-show round-trip
        through .pblearnrc, mirroring mc randomize/no-randomize.
        """
        code, out = self._cli("learn-more")
        self.assertEqual(code, 0)
        self.assertIn("not shown after a wrong answer", out)
        self.assertIn("not shown after a right answer", out)

        code, out = self._cli("learn-more", "wrong", "enable")
        self.assertEqual(code, 0)
        self.assertIn("now be shown after a wrong answer", out)

        code, out = self._cli("learn-more")
        self.assertIn("is shown after a wrong answer", out)
        self.assertIn("not shown after a right answer", out)

        code, out = self._cli("learn-more", "right", "enable")
        self.assertEqual(code, 0)

        code, out = self._cli("learn-more")
        self.assertIn("is shown after a wrong answer", out)
        self.assertIn("is shown after a right answer", out)

        code, out = self._cli("learn-more", "wrong", "disable")
        self.assertEqual(code, 0)

        code, out = self._cli("learn-more")
        self.assertIn("not shown after a wrong answer", out)
        self.assertIn("is shown after a right answer", out)

    def test_learn_more_rejects_unknown_target_or_action(self):
        """An unknown which/action, or the wrong number of names, is
        a clean error, not a traceback.
        """
        code, out = self._cli("learn-more", "sideways", "enable")
        self.assertEqual(code, 1)
        self.assertIn("unknown learn-more target", out)

        code, out = self._cli("learn-more", "wrong", "maybe")
        self.assertEqual(code, 1)
        self.assertIn("unknown learn-more action", out)

        code, out = self._cli("learn-more", "wrong")
        self.assertEqual(code, 1)
        self.assertIn("usage:", out)

    def test_learn_more_persists_and_affects_library(self):
        """learn-more wrong/right enable are independent .pblearnrc
        settings, not goals, and a reloaded library reflects both.
        """
        self._cli("learn-more", "wrong", "enable")

        lib = load_library(default_paths(self.tmp.name), home=self.tmp.name)
        self.assertTrue(lib.learn_more_on_wrong)
        self.assertFalse(lib.learn_more_on_right)

    def test_mastery_set_notes_no_effect_under_practice_mode(self):
        """Setting a mastery override while practice mode is on warns
        that the override has no effect, without refusing to set it.
        """
        self._cli("practice-mode", "enable")

        code, out = self._cli("mastery", "set", "3")

        self.assertEqual(code, 0)
        self.assertIn("practice mode is on", out)
        self.assertEqual(rc_int(self.tmp.name, "mastery.override", None), 3)

    def test_type_mix_set_clear_and_list(self):
        """type-mix set/clear/list/bare-show round-trip through
        .pblearnrc.
        """
        code, out = self._cli("type-mix")
        self.assertEqual(code, 0)
        self.assertIn("No type_mix configured", out)

        code, out = self._cli("type-mix", "set", "output", "code=80", "mc=20")
        self.assertEqual(code, 0)
        self.assertIn("output", out)
        self.assertIn("code=80", out)

        code, out = self._cli("type-mix", "list")
        self.assertIn("output: code=80, mc=20", out)

        code, out = self._cli("type-mix")
        self.assertIn("output: code=80, mc=20", out)

        code, out = self._cli("type-mix", "clear", "output")
        self.assertEqual(code, 0)

        code, out = self._cli("type-mix")
        self.assertIn("No type_mix configured", out)

    def test_type_mix_set_rejects_unknown_type(self):
        """An unknown TYPE in TYPE=PCT is a clean error."""
        code, out = self._cli("type-mix", "set", "output", "nonsense=50")

        self.assertEqual(code, 1)
        self.assertIn("unknown question type", out)

    def test_type_mix_set_rejects_bad_weight(self):
        """A non-numeric or non-positive PCT is a clean error."""
        code, out = self._cli("type-mix", "set", "output", "code=abc")
        self.assertEqual(code, 1)
        self.assertIn("must be a number", out)

        code, out = self._cli("type-mix", "set", "output", "code=0")
        self.assertEqual(code, 1)
        self.assertIn("must be positive", out)

    def test_type_mix_persists_and_affects_the_plan(self):
        """type-mix set is a .pblearnrc setting, not a goal, and a
        reloaded library's build_plan reflects it.
        """
        self._cli("type-mix", "set", "output", "code=1")

        lib = load_library(default_paths(self.tmp.name), home=self.tmp.name)
        self.assertEqual(lib.type_mix, {"output": {"code": 1.0}})

    def test_type_mix_all_unconfigured_skips_already_configured(self):
        """``set TYPE=PCT ... --all-unconfigured`` (the flag must come
        last -- argparse can't split a single ``nargs="*"`` positional
        around a flag in the middle, the same existing ``pool set
        GOAL N --recursive`` ordering requirement) fills in every
        concept that doesn't already have a type_mix entry, leaving
        one that does untouched.
        """
        self._cli("type-mix", "set", "output", "code=5", "mc=5")

        code, out = self._cli(
            "type-mix", "set", "code=80", "mc=20", "--all-unconfigured"
        )

        self.assertEqual(code, 0)
        self.assertIn("unconfigured concept(s)", out)

        mix = rc_type_mix(self.tmp.name)
        self.assertEqual(mix["output"], {"code": 5.0, "mc": 5.0})
        self.assertEqual(mix["conditionals"], {"code": 80.0, "mc": 20.0})
        self.assertEqual(mix["loops"], {"code": 80.0, "mc": 20.0})

    def test_type_mix_all_unconfigured_reports_when_nothing_left(self):
        """Running --all-unconfigured again once every concept is
        already configured is a clean no-op, not an error.
        """
        self._cli("type-mix", "set", "code=1", "--all-unconfigured")

        code, out = self._cli("type-mix", "set", "code=1", "--all-unconfigured")

        self.assertEqual(code, 0)
        self.assertIn("already has a type mix configured", out)

    def test_type_mix_all_unconfigured_rejects_other_actions(self):
        """--all-unconfigured only makes sense with 'set'."""
        code, out = self._cli(
            "type-mix", "clear", "output", "--all-unconfigured"
        )

        self.assertEqual(code, 1)
        self.assertIn("only applies to 'set'", out)

    def test_code_count_persists_and_affects_practice(self):
        """code set is a .pblearnrc setting, not a goal, and a
        reloaded library reflects it via effective_type.
        """
        self._cli("code", "set", "quoting", "1")

        lib = load_library(default_paths(self.tmp.name), home=self.tmp.name)
        q = lib.questions["py.print4"]

        self.assertEqual(q.type, "code")
        self.assertEqual(effective_type(lib, q), "code_handwritten")

    def test_mastery_set_clear_and_show(self):
        """mastery set/clear/bare-show round-trip through .pblearnrc."""
        code, out = self._cli("mastery")
        self.assertEqual(code, 0)
        self.assertIn("No mastery override", out)

        code, out = self._cli("mastery", "set", "1")
        self.assertEqual(code, 0)
        self.assertIn("1", out)

        code, out = self._cli("mastery")
        self.assertIn("1", out)

        code, out = self._cli("mastery", "clear")
        self.assertEqual(code, 0)

        code, out = self._cli("mastery")
        self.assertIn("No mastery override", out)

    def test_mastery_set_rejects_non_integer(self):
        """A non-integer N is a clean error."""
        code, out = self._cli("mastery", "set", "two")
        self.assertEqual(code, 1)
        self.assertIn("whole number", out)

    def test_mastery_override_changes_how_many_attempts_are_needed(self):
        """A question whose own mastery is 2 masters after one
        correct attempt once the override is set to 1.
        """
        self._cli("mastery", "set", "1")

        io = ScriptIO(["return"])
        code = main(["--home", self.tmp.name, "practice", "py.functions"], io)

        self.assertEqual(code, 0)
        self.assertIn("Mastered", "\n".join(io.out))

    def test_similarity_set_clear_and_show(self):
        """similarity set/clear/bare-show round-trip through
        .pblearnrc.
        """
        code, out = self._cli("similarity")
        self.assertEqual(code, 0)
        self.assertIn("No minimum similarity", out)
        self.assertIn("0%", out)

        code, out = self._cli("similarity", "set", "80")
        self.assertEqual(code, 0)
        self.assertIn("80", out)

        code, out = self._cli("similarity")
        self.assertIn("80", out)

        code, out = self._cli("similarity", "clear")
        self.assertEqual(code, 0)

        code, out = self._cli("similarity")
        self.assertIn("No minimum similarity", out)

    def test_similarity_set_rejects_non_integer(self):
        """A non-integer N is a clean error."""
        code, out = self._cli("similarity", "set", "high")
        self.assertEqual(code, 1)
        self.assertIn("whole number", out)

    def test_similarity_set_rejects_out_of_range(self):
        """N outside 0-100 is a clean error, not silently clamped."""
        code, out = self._cli("similarity", "set", "150")
        self.assertEqual(code, 1)
        self.assertIn("0 to 100", out)

        code, out = self._cli("similarity", "set", "-5")
        self.assertEqual(code, 1)
        self.assertIn("0 to 100", out)

    def test_env_reports_conda_environment_when_present(self):
        """'pblearn env' prints the conda environment's name and full
        path when running inside one, plus the interpreter path.
        """
        import sys
        from unittest import mock

        with mock.patch(
            "pblearn.cli.conda_env_info",
            return_value=("pblearn", "/fake/envs/pblearn"),
        ):
            code, out = self._cli("env")

        self.assertEqual(code, 0)
        self.assertIn("pblearn", out)
        self.assertIn("/fake/envs/pblearn", out)
        self.assertIn(sys.executable, out)

    def test_env_reports_when_not_in_a_conda_environment(self):
        """'pblearn env' says so plainly when not running inside a
        conda environment at all, rather than guessing or crashing --
        but still prints the interpreter path, since that's the one
        thing it *can* tell the user regardless, and the whole reason
        a package might not be found.
        """
        import sys
        from unittest import mock

        with mock.patch(
            "pblearn.cli.conda_env_info", return_value=(None, None)
        ):
            code, out = self._cli("env")

        self.assertEqual(code, 0)
        self.assertIn("Not running inside a conda environment", out)
        self.assertIn(sys.executable, out)

    def test_env_never_touches_home(self):
        """'pblearn env' works even against a --home that doesn't
        exist at all -- it's about the Python environment, not a
        student/teacher data directory, so it must never construct a
        Store/Library first.
        """
        io = ScriptIO([])

        code = main(["--home", "/nonexistent/path/for/this/test", "env"], io)

        self.assertEqual(code, 0)

    def test_similarity_override_affects_library(self):
        """A configured ocr.min_similarity is reflected in a reloaded
        library's own min_similarity attribute.
        """
        self._cli("similarity", "set", "80")

        lib = load_library(default_paths(self.tmp.name), home=self.tmp.name)
        self.assertEqual(lib.min_similarity, 80)

    def test_pool_set_recursive_with_no_prerequisites_found(self):
        """Recursively sweeping a goal with no prerequisite concepts
        at all is reported, not an error.
        """
        self._cli("goal", "add", "py.print")

        code, out = self._cli("pool", "set", "py.print", "2", "--recursive")
        self.assertEqual(code, 0)
        self.assertIn("No prerequisite concepts", out)

    def test_pool_set_recursive_caps_a_plain_requirement_instead_of_erroring(
        self,
    ):
        """A recursive sweep turns a plain (non-pooled) prerequisite
        concept into a pool too, capped at its own provider count
        rather than erroring when N is larger than what's available.
        """
        self._cli("modules", "new", "demo")
        demo = os.path.join(self.tmp.name, "modules", "demo", "questions")
        for name in ("a1", "a2"):
            with open(os.path.join(demo, name + ".md"), "w") as f:
                f.write(
                    "---\nid: demo.%s\ntype: short\nteaches: arith\n"
                    "answer: x\n---\nq\n" % name
                )
        with open(os.path.join(demo, "exam.md"), "w") as f:
            f.write(
                "---\nid: demo.exam\ntype: short\nrequires: arith\n"
                "answer: x\n---\nq\n"
            )
        os.remove(os.path.join(demo, "example.md"))

        self._cli("goal", "add", "demo.exam")

        code, out = self._cli("pool", "set", "demo.exam", "5", "--recursive")
        self.assertEqual(code, 0)
        self.assertIn("arith=2", out)

        code, out = self._cli("plan")
        self.assertIn("2 of 2 in 'arith'", out)

    def test_pool_set_recursive_from_a_concept_also_sets_itself(self):
        """Recursively sweeping from a concept (not just a question
        id or module) sets that concept's own count too, not only
        its prerequisites -- this is the project owner's own reported
        scenario: a concept already pooled at one N, swept to a
        different N recursively, with both it and its prerequisite
        expected to end up at the new N.
        """
        self._cli("modules", "new", "demo")
        demo = os.path.join(self.tmp.name, "modules", "demo", "questions")
        with open(os.path.join(demo, "a1.md"), "w") as f:
            f.write(
                "---\nid: demo.a1\ntype: short\nteaches: arith\n"
                "requires: sub\nanswer: x\n---\nq\n"
            )
        with open(os.path.join(demo, "a2.md"), "w") as f:
            f.write(
                "---\nid: demo.a2\ntype: short\nteaches: arith\n"
                "answer: x\n---\nq\n"
            )
        for name in ("s1", "s2"):
            with open(os.path.join(demo, name + ".md"), "w") as f:
                f.write(
                    "---\nid: demo.%s\ntype: short\nteaches: sub\n"
                    "answer: x\n---\nq\n" % name
                )
        os.remove(os.path.join(demo, "example.md"))

        self._cli("goal", "add", "5 of arith")

        code, out = self._cli("pool", "set", "arith", "2", "--recursive")
        self.assertEqual(code, 0)
        self.assertIn("arith=2", out)
        self.assertIn("sub=2", out)

        code, out = self._cli("pool", "list")
        self.assertIn("arith: 2", out)
        self.assertIn("sub: 2", out)

    def test_pool_override_persists_across_plan_copy(self):
        """An override is just goal-list data, so plan copy/use carry
        it along for free, with no pool-specific code of their own.
        """
        self._cli("plan", "new", "a", "trace.exam")
        self._cli("pool", "set", "output", "3")

        self._cli("plan", "copy", "a", "b")
        self._cli("plan", "use", "b", "--force")

        code, out = self._cli("pool", "list")
        self.assertIn("output: 3", out)

        code, out = self._cli("plan")
        self.assertIn("3 of 3 in 'output'", out)

    def test_reset_clears_mastery(self):
        """Resetting a mastered question erases its history and its
        mastery, without disturbing other questions.
        """
        self.store.record("py.print", "correct")
        self.store.record("py.print", "correct")
        self.store.record("py.variables", "correct")
        self.assertTrue(mastered(self.store, self.lib, "py.print"))

        code, out = self._cli("reset", "py.print")
        self.assertEqual(code, 0)
        self.assertIn("Cleared 2 attempt(s)", out)
        self.assertIn("no longer mastered", out)

        store = Store(self.tmp.name)
        self.assertEqual(store.attempts("py.print"), [])
        self.assertFalse(mastered(store, self.lib, "py.print"))
        self.assertEqual(len(store.attempts("py.variables")), 1)
        self.assertEqual(store.attempts("py.variables")[0]["result"], "correct")

    def test_reset_errors_and_no_attempts(self):
        """Resetting an unknown id is an error; resetting a clean question
        says so instead of claiming attempts were cleared.
        """
        code, out = self._cli("reset", "nope")
        self.assertEqual(code, 1)
        self.assertIn("unknown id", out)

        code, out = self._cli("reset", "py.print")
        self.assertEqual(code, 0)
        self.assertIn("No attempts recorded", out)

    def test_old_progress_file_loads(self):
        """A progress.json without plans still loads."""
        with open(os.path.join(self.tmp.name, "progress.json"), "w") as f:
            f.write('{"goals": ["py.print"], "attempts": {}}')

        store = Store(self.tmp.name)

        self.assertEqual(store.plans, {})
        self.assertIsNone(store.active)
        self.assertEqual(store.goals, ["py.print"])

    def test_modules_new_scaffolds_a_loadable_module(self):
        """``modules new NAME`` creates a module that is loaded automatically
        and whose sample question parses and lists correctly.
        """
        code, out = self._cli("modules", "new", "my_module")
        self.assertEqual(code, 0)
        self.assertIn("Created module 'my_module'", out)

        target = os.path.join(self.tmp.name, "modules", "my_module")
        self.assertTrue(os.path.isfile(os.path.join(target, "module.json")))
        self.assertTrue(
            os.path.isfile(os.path.join(target, "questions", "example.md"))
        )

        with open(os.path.join(target, "module.json")) as f:
            meta = json.load(f)
        self.assertEqual(meta["name"], "my_module")
        self.assertEqual(meta["license"], "unspecified")

        code, out = self._cli("modules")
        self.assertIn("my_module", out)

        code, out = self._cli("questions", "--module", "my_module")
        self.assertEqual(code, 0)
        self.assertIn("my_module.example", out)

    def test_modules_new_custom_dir_license_description(self):
        """``--dir``, ``--license`` and ``--description`` override defaults.

        ``--dir`` is the directory the module lives *in*: the module itself
        ends up at ``--dir/NAME``, not at ``--dir`` directly.
        """
        parent = os.path.join(self.tmp.name, "elsewhere")
        code, out = self._cli(
            "modules",
            "new",
            "other",
            "--dir",
            parent,
            "--license",
            "CC-BY-4.0",
            "--description",
            "Custom stuff",
        )
        self.assertEqual(code, 0)
        self.assertIn("--modules %s modules" % parent, out)

        target = os.path.join(parent, "other")
        with open(os.path.join(target, "module.json")) as f:
            meta = json.load(f)
        self.assertEqual(meta["license"], "CC-BY-4.0")
        self.assertEqual(meta["description"], "Custom stuff")

        # A custom --dir is not on the default search path.
        code, out = self._cli("modules")
        self.assertNotIn("other 0.1", out)

    def test_modules_new_errors(self):
        """Missing name, a bad name and an existing target are all errors."""
        self.assertEqual(self._cli("modules", "new")[0], 1)
        self.assertEqual(self._cli("modules", "new", "bad name")[0], 1)

        self._cli("modules", "new", "dup")
        code, out = self._cli("modules", "new", "dup")
        self.assertEqual(code, 1)
        self.assertIn("already exists", out)

    def test_modules_delete_requires_force(self):
        """Deleting needs --force, and reports what would be removed."""
        self._cli("modules", "new", "my_module")
        target = os.path.join(self.tmp.name, "modules", "my_module")

        code, out = self._cli("modules", "delete", "my_module")
        self.assertEqual(code, 1)
        self.assertIn("permanently delete 1 question file(s)", out)
        self.assertIn("--force", out)
        self.assertTrue(os.path.isdir(target))  # not deleted

        code, out = self._cli("modules", "delete", "my_module", "--force")
        self.assertEqual(code, 0)
        self.assertIn("Deleted module 'my_module'", out)
        self.assertFalse(os.path.exists(target))

    def test_modules_delete_finds_module_via_modules_flag(self):
        """A module loaded via --modules is found without needing --dir."""
        outside = os.path.join(self.tmp.name, "outside")
        self._cli("modules", "new", "elsewhere", "--dir", outside)
        target = os.path.join(outside, "elsewhere")

        code, out = self._cli(
            "--modules", outside, "modules", "delete", "elsewhere", "--force"
        )
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(target))

    def test_modules_delete_refuses_bundled_module(self):
        """A bundled module is never deleted, even with --force, even by
        pointing --dir straight at it.
        """
        code, out = self._cli("modules", "delete", "intro_python", "--force")
        self.assertEqual(code, 1)
        self.assertIn("bundled with pblearn itself", out)

        bundled = os.path.join(BUNDLED_MODULES_DIR, "intro_python")
        code, out = self._cli(
            "modules",
            "delete",
            "intro_python",
            "--dir",
            BUNDLED_MODULES_DIR,
            "--force",
        )
        self.assertEqual(code, 1)
        self.assertIn("bundled with pblearn itself", out)
        self.assertTrue(os.path.isdir(bundled))  # very much not deleted

    def test_modules_delete_errors(self):
        """Missing name and a nonexistent target are errors."""
        self.assertEqual(self._cli("modules", "delete")[0], 1)

        code, out = self._cli("modules", "delete", "nope")
        self.assertEqual(code, 1)
        self.assertIn("does not exist", out)

    def test_modules_delete_warns_about_referencing_plans(self):
        """Deleting warns which current goals and saved plans reference the
        module's questions or its name, both before and after deleting.
        """
        self._cli("modules", "new", "demo_mod")
        self._cli("plan", "new", "demo", "demo_mod.example")
        self._cli("plan", "save", "other", "demo_mod.example", "py.loops")

        code, out = self._cli("modules", "delete", "demo_mod")
        self.assertEqual(code, 1)
        self.assertIn("current goals references demo_mod.example", out)
        self.assertIn("plan 'demo' references demo_mod.example", out)
        self.assertIn("plan 'other' references demo_mod.example", out)

        code, out = self._cli("modules", "delete", "demo_mod", "--force")
        self.assertEqual(code, 0)
        self.assertIn("breaks the following", out)
        self.assertIn("plan 'demo' references demo_mod.example", out)

    def test_modules_delete_warns_about_module_name_goal(self):
        """A goal that is the module's own name (not a question id) is
        also caught.
        """
        self._cli("modules", "new", "demo_mod")
        self._cli("plan", "new", "demo", "demo_mod")

        code, out = self._cli("modules", "delete", "demo_mod")
        self.assertEqual(code, 1)
        self.assertIn("plan 'demo' references demo_mod", out)

    def test_modules_delete_warns_about_unmet_concept(self):
        """Deleting the only provider of a concept another loaded question
        requires is flagged, even with no plan involved.
        """
        self._cli("modules", "new", "provider")
        provider_q = os.path.join(
            self.tmp.name, "modules", "provider", "questions", "example.md"
        )
        with open(provider_q, "w") as f:
            f.write(
                "---\nid: provider.example\ntype: short\n"
                "teaches: widgets\nanswer: 4\n---\nWhat is 2 + 2?\n"
            )

        needer_dir = os.path.join(self.tmp.name, "modules", "needer")
        os.makedirs(os.path.join(needer_dir, "questions"))
        with open(os.path.join(needer_dir, "module.json"), "w") as f:
            json.dump({"name": "needer", "version": "0.1"}, f)
        with open(os.path.join(needer_dir, "questions", "q.md"), "w") as f:
            f.write(
                "---\nid: needer.q\ntype: short\nrequires: widgets\n"
                "answer: 4\n---\nNeeds a widget.\n"
            )

        code, out = self._cli("modules", "delete", "provider")
        self.assertEqual(code, 1)
        self.assertIn(
            "'needer.q' requires 'widgets', no longer satisfiable", out
        )

    def test_modules_delete_no_warning_when_unreferenced(self):
        """A module nothing depends on is deleted without extra warnings."""
        self._cli("modules", "new", "unused")

        code, out = self._cli("modules", "delete", "unused", "--force")
        self.assertEqual(code, 0)
        self.assertNotIn("breaks", out)
        self.assertNotIn("references", out)

    def test_modules_delete_warns_even_when_not_loaded(self):
        """The impact check still works via --only-modules exclusion, by
        parsing the module directly from disk instead of the library.
        """
        self._cli("modules", "new", "demo_mod")
        self._cli("plan", "new", "demo", "demo_mod.example")

        code, out = self._cli(
            "--only-modules",
            "intro_python",
            "--only-modules",
            "trace_practice",
            "modules",
            "delete",
            "demo_mod",
        )
        self.assertEqual(code, 1)
        self.assertIn("plan 'demo' references demo_mod.example", out)

    def test_questions_new_scaffolds_a_loadable_question(self):
        """``questions new ID --module M`` writes a valid short question by
        default, and honors --type and --title.
        """
        self._cli("modules", "new", "demo")

        code, out = self._cli("questions", "new", "demo.q1", "--module", "demo")
        self.assertEqual(code, 0)
        self.assertIn("Created question 'demo.q1'", out)

        path = os.path.join(
            self.tmp.name, "modules", "demo", "questions", "demo.q1.md"
        )
        self.assertTrue(os.path.isfile(path))

        self._cli(
            "questions",
            "new",
            "demo.q2",
            "--module",
            "demo",
            "--type",
            "mc",
            "--title",
            "Pick one",
        )
        code, out = self._cli("questions", "--module", "demo", "--full")
        self.assertEqual(code, 0)
        self.assertIn("id: demo.q1", out)
        self.assertIn("type: mc", out)
        self.assertIn("title: Pick one", out)

    def test_questions_new_errors(self):
        """Bad id, duplicate id, missing/unknown module, and a bundled
        target are all errors.
        """
        self._cli("modules", "new", "demo")
        self._cli("questions", "new", "demo.q1", "--module", "demo")

        self.assertEqual(
            self._cli("questions", "new", "bad id", "--module", "demo")[0], 1
        )
        code, out = self._cli("questions", "new", "demo.q1", "--module", "demo")
        self.assertEqual(code, 1)
        self.assertIn("already exists", out)

        self.assertEqual(self._cli("questions", "new", "demo.q3")[0], 1)

        code, out = self._cli("questions", "new", "demo.q3", "--module", "nope")
        self.assertEqual(code, 1)
        self.assertIn("no module named", out)

        code, out = self._cli(
            "questions", "new", "x", "--module", "intro_python"
        )
        self.assertEqual(code, 1)
        self.assertIn("bundled with pblearn itself", out)

    def test_questions_copy_same_and_other_module(self):
        """Copying defaults to the source's own module, or a given one, and
        rewrites only the id, leaving the rest untouched.
        """
        self._cli("modules", "new", "demo")
        self._cli("modules", "new", "other")
        self._cli("questions", "new", "demo.q1", "--module", "demo")

        code, out = self._cli("questions", "copy", "demo.q1", "demo.q1b")
        self.assertEqual(code, 0)

        same_module_path = os.path.join(
            self.tmp.name, "modules", "demo", "questions", "demo.q1b.md"
        )
        self.assertTrue(os.path.isfile(same_module_path))

        code, out = self._cli(
            "questions", "copy", "demo.q1", "other.q1", "--module", "other"
        )
        self.assertEqual(code, 0)

        other_path = os.path.join(
            self.tmp.name, "modules", "other", "questions", "other.q1.md"
        )
        with open(other_path) as f:
            text = f.read()
        self.assertIn("id: other.q1\n", text)
        self.assertIn("answer: 4\n", text)  # unrelated fields untouched

    def test_questions_copy_errors(self):
        """Unknown source, a bad or existing new id, and a bundled or
        unknown destination module are all errors.
        """
        self._cli("modules", "new", "demo")
        self._cli("questions", "new", "demo.q1", "--module", "demo")

        self.assertEqual(self._cli("questions", "copy", "nope", "x")[0], 1)
        self.assertEqual(
            self._cli("questions", "copy", "demo.q1", "bad id")[0], 1
        )
        self.assertEqual(
            self._cli("questions", "copy", "demo.q1", "py.print")[0], 1
        )

        code, out = self._cli(
            "questions", "copy", "demo.q1", "x", "--module", "nope"
        )
        self.assertEqual(code, 1)
        self.assertIn("no module named", out)

        code, out = self._cli(
            "questions", "copy", "demo.q1", "x", "--module", "intro_python"
        )
        self.assertEqual(code, 1)
        self.assertIn("bundled with pblearn itself", out)

    def test_questions_move_keeps_id_so_goals_and_progress_carry_over(self):
        """Moving preserves the id, so a goal naming it and mastery already
        recorded for it both still apply after the move.
        """
        self._cli("modules", "new", "demo")
        self._cli("modules", "new", "other")
        self._cli("questions", "new", "demo.q1", "--module", "demo")
        self._cli("plan", "new", "mine", "demo.q1")

        fresh = Store(self.tmp.name)
        fresh.record("demo.q1", "correct")
        fresh.record("demo.q1", "correct")

        code, out = self._cli(
            "questions", "move", "demo.q1", "--module", "other"
        )
        self.assertEqual(code, 0)
        self.assertIn("Moved 'demo.q1' from 'demo' to 'other'", out)

        self.assertFalse(
            os.path.exists(
                os.path.join(
                    self.tmp.name, "modules", "demo", "questions", "demo.q1.md"
                )
            )
        )
        self.assertTrue(
            os.path.exists(
                os.path.join(
                    self.tmp.name, "modules", "other", "questions", "demo.q1.md"
                )
            )
        )

        code, out = self._cli("status")
        self.assertIn("[✓]", out)  # mastery carried over
        self.assertNotIn("unknown question", out)  # goal still resolves

    def test_questions_move_errors(self):
        """Unknown id, missing --module, already-there, a bundled source or
        destination, and an existing target file are all errors.
        """
        self._cli("modules", "new", "demo")
        self._cli("modules", "new", "other")
        self._cli("questions", "new", "demo.q1", "--module", "demo")

        self.assertEqual(
            self._cli("questions", "move", "nope", "--module", "other")[0], 1
        )
        self.assertEqual(self._cli("questions", "move", "demo.q1")[0], 1)

        code, out = self._cli(
            "questions", "move", "demo.q1", "--module", "demo"
        )
        self.assertEqual(code, 1)
        self.assertIn("already in module", out)

        code, out = self._cli(
            "questions", "move", "py.print", "--module", "other"
        )
        self.assertEqual(code, 1)
        self.assertIn("bundled with pblearn itself", out)

        code, out = self._cli(
            "questions", "move", "demo.q1", "--module", "intro_python"
        )
        self.assertEqual(code, 1)
        self.assertIn("bundled with pblearn itself", out)

        dest = os.path.join(
            self.tmp.name, "modules", "other", "questions", "demo.q1.md"
        )
        with open(dest, "w") as f:
            f.write("---\nid: other.filler\ntype: short\nanswer: 4\n---\nx\n")

        code, out = self._cli(
            "questions", "move", "demo.q1", "--module", "other"
        )
        self.assertEqual(code, 1)
        self.assertIn("already exists", out)
        self.assertTrue(
            os.path.exists(
                os.path.join(
                    self.tmp.name, "modules", "demo", "questions", "demo.q1.md"
                )
            )
        )  # source untouched by the failed move

    def test_questions_remove_warns_and_deletes(self):
        """Removing warns about referencing goals/plans and unsatisfiable
        requirements, with or without --force, and needs --force to act.
        """
        self._cli("modules", "new", "demo")
        self._cli("questions", "new", "demo.q1", "--module", "demo")
        self._cli("plan", "new", "mine", "demo.q1")

        path = os.path.join(
            self.tmp.name, "modules", "demo", "questions", "demo.q1.md"
        )

        code, out = self._cli("questions", "remove", "demo.q1")
        self.assertEqual(code, 1)
        self.assertIn("current goals references demo.q1", out)
        self.assertIn("plan 'mine' references demo.q1", out)
        self.assertTrue(os.path.isfile(path))

        code, out = self._cli("questions", "remove", "demo.q1", "--force")
        self.assertEqual(code, 0)
        self.assertIn("Deleted question 'demo.q1'", out)
        self.assertIn("breaks the following", out)
        self.assertFalse(os.path.exists(path))

    def test_questions_remove_pool_shortfall(self):
        """Removing a pool provider is silent while enough remain, and
        flagged once removing another would leave too few.
        """
        self._cli("modules", "new", "pool_test")
        self._cli("questions", "remove", "pool_test.example", "--force")

        for n in (1, 2, 3):
            self._cli(
                "questions",
                "new",
                "pool_test.p%d" % n,
                "--module",
                "pool_test",
            )
        with open(
            os.path.join(
                self.tmp.name,
                "modules",
                "pool_test",
                "questions",
                "needer.md",
            ),
            "w",
        ) as f:
            f.write(
                "---\nid: pool_test.needer\ntype: short\n"
                "requires: 2 of example\nanswer: 4\n---\nq\n"
            )

        code, out = self._cli("questions", "remove", "pool_test.p1", "--force")
        self.assertEqual(code, 0)
        self.assertNotIn("breaks", out)

        code, out = self._cli("questions", "remove", "pool_test.p2", "--force")
        self.assertEqual(code, 0)
        self.assertIn(
            "'pool_test.needer' requires '2 of example', "
            "no longer satisfiable",
            out,
        )

    def test_questions_remove_errors(self):
        """An unknown id and a bundled question are both errors."""
        self.assertEqual(self._cli("questions", "remove", "nope")[0], 1)

        code, out = self._cli("questions", "remove", "py.print", "--force")
        self.assertEqual(code, 1)
        self.assertIn("bundled with pblearn itself", out)

    def test_modules_default_paths_and_full(self):
        """``modules`` lists modules; --paths and --full add more detail."""
        code, out = self._cli("modules")
        self.assertEqual(code, 0)
        n = len(_bundled_question_files("intro_python"))
        self.assertIn("intro_python 0.1  (%d questions, BSD-3-Clause)" % n, out)
        self.assertNotIn("path:", out)

        code, out = self._cli("modules", "--paths")
        self.assertEqual(out.count("    path: "), 3)
        self.assertIn(os.path.join("modules", "trace_practice"), out)
        self.assertNotIn("teaches:", out)

        code, out = self._cli("modules", "--full")
        self.assertIn("    teaches: conditionals, functions", out)
        self.assertIn("    teaches: -", out)
        self.assertIn("    requires from other modules: functions", out)
        self.assertIn("    requires from other modules: -", out)

    def test_only_modules_filters_library(self):
        """``load_library(..., only=...)`` loads only the named modules."""
        lib = load_library(default_paths(self.tmp.name), only=["intro_python"])

        self.assertEqual(set(lib.modules), {"intro_python"})
        self.assertNotIn("trace.exam", lib.questions)
        self.assertIn("py.loops", lib.questions)

    def test_only_modules_unknown_name_errors(self):
        """A name in ``only`` that matches no module raises LibraryError."""
        with self.assertRaises(LibraryError):
            load_library(default_paths(self.tmp.name), only=["nope"])

    def test_default_only_combines_flag_and_env(self):
        """``default_only`` merges --only-modules with $PBLEARN_ONLY_MODULES."""
        self.assertIsNone(default_only([]))

        old = os.environ.get("PBLEARN_ONLY_MODULES")
        os.environ["PBLEARN_ONLY_MODULES"] = "b,c"
        try:
            self.assertEqual(default_only(["a"]), {"a", "b", "c"})
        finally:
            if old is None:
                del os.environ["PBLEARN_ONLY_MODULES"]
            else:
                os.environ["PBLEARN_ONLY_MODULES"] = old

    def test_cli_only_modules(self):
        """``--only-modules`` on the CLI excludes the bundled module too."""
        code, out = self._cli("--only-modules", "trace_practice", "modules")
        self.assertEqual(code, 0)
        self.assertIn("trace_practice", out)
        self.assertNotIn("intro_python", out)

        code, out = self._cli("--only-modules", "nope", "modules")
        self.assertEqual(code, 1)
        self.assertIn("unknown module(s) in --only-modules: nope", out)

    def test_parse_rc_reads_key_value_lines(self):
        """Comments and blank lines are ignored; a later key wins."""
        settings = parse_rc(
            "# a comment\n"
            "\n"
            "modules.path: /a, /b   # trailing comment\n"
            "modules.path: /c\n"
        )
        self.assertEqual(settings, {"modules.path": "/c"})

    def test_parse_rc_bad_line_errors(self):
        """A line with no colon is malformed."""
        with self.assertRaises(RCError):
            parse_rc("no colon here\n")

    def test_rc_module_paths_reads_pblearnrc(self):
        """``modules.path`` is a comma-separated list; missing file or key
        gives an empty list.
        """
        self.assertEqual(rc_module_paths(self.tmp.name), [])

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("modules.path: /a/b, /c/d\n")

        self.assertEqual(rc_module_paths(self.tmp.name), ["/a/b", "/c/d"])

    def test_pblearnrc_adds_a_module_search_path(self):
        """A directory named in .pblearnrc's modules.path is loaded, the
        same as one passed via --modules.
        """
        extra = os.path.join(self.tmp.name, "extra")
        os.makedirs(os.path.join(extra, "rc_mod", "questions"))
        with open(os.path.join(extra, "rc_mod", "module.json"), "w") as f:
            json.dump({"name": "rc_mod", "version": "0.1"}, f)
        with open(os.path.join(extra, "rc_mod", "questions", "q.md"), "w") as f:
            f.write("---\nid: rc.q\ntype: short\nanswer: 4\n---\nq\n")

        code, out = self._cli("modules")
        self.assertNotIn("rc_mod", out)

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("modules.path: %s\n" % os.path.join(extra, "rc_mod"))

        code, out = self._cli("modules")
        self.assertEqual(code, 0)
        self.assertIn("rc_mod", out)

    def test_pblearnrc_malformed_line_is_a_clean_error(self):
        """A bad .pblearnrc line is reported like any other error, not a
        traceback.
        """
        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("no colon here\n")

        code, out = self._cli("modules")
        self.assertEqual(code, 1)
        self.assertIn("bad settings line", out)

    def test_rc_int_reads_overrides_and_rejects_non_integers(self):
        """``rc_int`` returns the default when unset, the parsed value when
        set, and raises RCError for a non-integer value.
        """
        self.assertEqual(rc_int(self.tmp.name, "struggle.threshold", 3), 3)

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("struggle.threshold: 5\n")
        self.assertEqual(rc_int(self.tmp.name, "struggle.threshold", 3), 5)

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("struggle.threshold: many\n")
        with self.assertRaises(RCError):
            rc_int(self.tmp.name, "struggle.threshold", 3)

    def test_rc_bool_reads_overrides_and_rejects_invalid(self):
        """``rc_bool`` returns the default when unset, the parsed
        value (case-insensitive true/false) when set, and raises
        RCError for anything else.
        """
        self.assertTrue(rc_bool(self.tmp.name, "modules.include_bundled", True))

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("modules.include_bundled: FALSE\n")
        self.assertFalse(
            rc_bool(self.tmp.name, "modules.include_bundled", True)
        )

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("modules.include_bundled: nope\n")
        with self.assertRaises(RCError):
            rc_bool(self.tmp.name, "modules.include_bundled", True)

    def test_rc_type_mix_parses_every_configured_concept(self):
        """``rc_type_mix`` returns {} when unset, and parses every
        ``type_mix.<concept>`` key into {concept: {type: weight}}.
        """
        self.assertEqual(rc_type_mix(self.tmp.name), {})

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write(
                "type_mix.booleans_operators: code=80,mc=10,short=10\n"
                "type_mix.conditionals: code=50, short=50\n"
            )

        self.assertEqual(
            rc_type_mix(self.tmp.name),
            {
                "booleans_operators": {
                    "code": 80.0,
                    "mc": 10.0,
                    "short": 10.0,
                },
                "conditionals": {"code": 50.0, "short": 50.0},
            },
        )

    def test_rc_type_mix_rejects_malformed_entries(self):
        """A missing '=', a non-numeric weight, or a non-positive
        weight each raise RCError.
        """
        for bad in ("code", "code=abc", "code=0", "code=-5"):
            with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
                f.write("type_mix.booleans: %s\n" % bad)
            with self.assertRaises(RCError):
                rc_type_mix(self.tmp.name)

    def test_load_library_reads_type_mix(self):
        """load_library populates Library.type_mix from .pblearnrc,
        and raises LibraryError (not RCError) for a malformed entry,
        the same way every other home-wide setting does.
        """
        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("type_mix.output: code=80,mc=20\n")

        lib = load_library(default_paths(self.tmp.name), home=self.tmp.name)
        self.assertEqual(lib.type_mix, {"output": {"code": 80.0, "mc": 20.0}})

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("type_mix.output: code\n")

        with self.assertRaises(LibraryError):
            load_library(default_paths(self.tmp.name), home=self.tmp.name)

    def test_rc_grading_toolchain_parses_every_configured_language(self):
        """``rc_grading_toolchain`` returns {} when unset, and parses
        every ``grading.<language>.interpreter``/``.extra_path`` key
        into {language: {interpreter, extra_path}} -- a language with
        only one of the two fields set still gets both keys, the
        other defaulting to ``None``/``[]``.
        """
        self.assertEqual(rc_grading_toolchain(self.tmp.name), {})

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write(
                "grading.python.interpreter: /usr/bin/python3\n"
                "grading.python.extra_path: /a, /b\n"
                "grading.java.extra_path: /c\n"
            )

        self.assertEqual(
            rc_grading_toolchain(self.tmp.name),
            {
                "python": {
                    "interpreter": "/usr/bin/python3",
                    "extra_path": ["/a", "/b"],
                },
                "java": {"interpreter": None, "extra_path": ["/c"]},
            },
        )

    def test_rc_readers_accept_a_dict_directly(self):
        """``rc_int``/``rc_bool``/``rc_module_paths`` accept an
        already-loaded settings dict in place of a home path -- the
        locked-clone case, where a frozen dict decrypted from
        ``clone.json`` stands in for an on-disk ``.pblearnrc`` -- and
        never touch the filesystem to do it (a nonexistent path as
        the dict's stand-in proves this: if it fell back to disk
        access, ``load_rc`` would just return ``{}`` for a missing
        file, masking the difference, so the real proof is that a
        *present* value in the dict is honored without any file
        existing at all).
        """
        settings = {
            "struggle.threshold": "1",
            "modules.include_bundled": "false",
            "modules.path": "/a, /b",
            "type_mix.booleans": "code=1",
            "grading.python.interpreter": "/usr/bin/python3",
        }
        nonexistent = "/no/such/path/at/all"

        self.assertEqual(rc_int(settings, "struggle.threshold", 3), 1)
        self.assertFalse(rc_bool(settings, "modules.include_bundled", True))
        self.assertEqual(rc_module_paths(settings), ["/a", "/b"])
        self.assertEqual(rc_type_mix(settings), {"booleans": {"code": 1.0}})
        self.assertEqual(
            rc_grading_toolchain(settings)["python"]["interpreter"],
            "/usr/bin/python3",
        )
        self.assertEqual(rc_int(nonexistent, "struggle.threshold", 3), 3)

        with self.assertRaises(RCError):
            rc_int({"struggle.threshold": "many"}, "struggle.threshold", 3)

    def test_write_rc_creates_and_merges(self):
        """write_rc creates a fresh file when none exists, and merges
        into an existing one without touching other keys.
        """
        write_rc(self.tmp.name, {"modules.path": "/a, /b"})
        self.assertEqual(load_rc(self.tmp.name), {"modules.path": "/a, /b"})

        write_rc(self.tmp.name, {"mastery.default": "3"})
        merged = load_rc(self.tmp.name)
        self.assertEqual(merged["modules.path"], "/a, /b")
        self.assertEqual(merged["mastery.default"], "3")

        write_rc(self.tmp.name, {"modules.path": "/c"})
        overwritten = load_rc(self.tmp.name)
        self.assertEqual(overwritten["modules.path"], "/c")
        self.assertEqual(overwritten["mastery.default"], "3")

    def test_default_paths_excludes_bundled_when_disabled(self):
        """``modules.include_bundled: false`` drops the bundled modules
        dir from the search paths; it's included by default.
        """
        self.assertIn(bundled_modules_dir(), default_paths(self.tmp.name))

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("modules.include_bundled: false\n")

        self.assertNotIn(bundled_modules_dir(), default_paths(self.tmp.name))

    def test_pblearnrc_configures_mastery_defaults(self):
        """``mastery.default``/``mastery.handwritten`` from .pblearnrc apply
        to a question that doesn't set its own ``mastery:``.
        """
        mod = os.path.join(self.tmp.name, "modules", "m")
        os.makedirs(os.path.join(mod, "questions"))
        with open(os.path.join(mod, "module.json"), "w") as f:
            json.dump({"name": "m", "version": "0.1"}, f)
        with open(os.path.join(mod, "questions", "a.md"), "w") as f:
            f.write("---\nid: a\ntype: short\nanswer: x\n---\nq\n")
        with open(os.path.join(mod, "questions", "b.md"), "w") as f:
            f.write("---\nid: b\ntype: handwritten\n---\nq\n")

        lib = load_library(default_paths(self.tmp.name), home=self.tmp.name)
        self.assertEqual(lib.questions["a"].mastery, 2)
        self.assertEqual(lib.questions["b"].mastery, 1)

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("mastery.default: 4\nmastery.handwritten: 2\n")

        lib = load_library(default_paths(self.tmp.name), home=self.tmp.name)
        self.assertEqual(lib.questions["a"].mastery, 4)
        self.assertEqual(lib.questions["b"].mastery, 2)

    def test_pblearnrc_bad_mastery_default_is_a_clean_error(self):
        """A malformed mastery.default is reported, not a traceback."""
        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("mastery.default: lots\n")

        code, out = self._cli("modules")
        self.assertEqual(code, 1)
        self.assertIn("bad integer value", out)

    def test_pblearnrc_configures_struggle_thresholds(self):
        """``struggle.threshold`` from .pblearnrc swaps out a pool member
        after fewer incorrect attempts than the default.
        """
        self._cli("goal", "add", "trace.exam")
        chosen = build_plan(self.lib, ["trace.exam"]).edges["py.variables"]
        label = "(%s)" % chosen[0]

        Store(self.tmp.name).record(chosen[0], "incorrect")
        code, out = self._cli("plan")
        self.assertIn(label, out)  # default threshold of 3: not swapped

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("struggle.threshold: 1\nstruggle.clear: 1\n")

        code, out = self._cli("plan")
        self.assertNotIn(label, out)
        self.assertIn("(py.print3)", out)

    def test_store_rc_source_resolves_struggle_settings_from_a_dict(self):
        """``Store``'s ``rc_source`` resolves struggle settings from
        an already-loaded dict instead of ``home``'s own
        ``.pblearnrc`` -- the locked-clone case -- and an explicit
        ``struggle_threshold``/``struggle_clear`` kwarg still wins
        over either source.
        """
        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("struggle.threshold: 9\nstruggle.clear: 9\n")

        from_dict = Store(
            self.tmp.name,
            rc_source={"struggle.threshold": "1", "struggle.clear": "1"},
        )
        self.assertEqual(from_dict.struggle_threshold, 1)
        self.assertEqual(from_dict.struggle_clear, 1)

        explicit = Store(
            self.tmp.name,
            struggle_threshold=2,
            struggle_clear=2,
            rc_source={"struggle.threshold": "1", "struggle.clear": "1"},
        )
        self.assertEqual(explicit.struggle_threshold, 2)
        self.assertEqual(explicit.struggle_clear, 2)

    def test_modules_full_marks_unmet_requirements(self):
        """Outside requirements are listed; unmet ones are marked."""
        lib = Library()
        specs = [
            ("a1", "teaches: x\n"),
            ("a2", "requires: a1\n"),
            ("b1", "requires: x, 2 of y, ghost\n"),
        ]

        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: q\n---\nq" % (qid, extra)
            )
            for c in lib.questions[qid].teaches:
                lib.concepts.setdefault(c, []).append(qid)

        lib.questions["a1"].module = lib.questions["a2"].module = "a"
        lib.questions["b1"].module = "b"
        lib.modules["a"] = {"questions": ["a1", "a2"], "path": "/a"}
        lib.modules["b"] = {"questions": ["b1"], "path": "/b"}
        out = []

        list_modules(
            Namespace(paths=False, full=True), lib, lambda t="": out.append(t)
        )
        text = "\n".join(out)

        self.assertIn("requires from other modules: -", text)  # module a
        self.assertIn(
            "requires from other modules: x, y (unmet), ghost (unmet)", text
        )

    def test_modules_full_flags_shared_concepts(self):
        """A concept taught by more than one module is flagged; a
        same-module pool is not.
        """
        lib = Library()
        specs = [
            ("a1", "teaches: x\n"),
            ("a2", "teaches: pool\n"),
            ("a3", "teaches: pool\n"),
            ("b1", "teaches: x\n"),
            ("b2", "teaches: y\n"),
        ]

        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: q\n---\nq" % (qid, extra)
            )
            for c in lib.questions[qid].teaches:
                lib.concepts.setdefault(c, []).append(qid)

        for qid in ("a1", "a2", "a3"):
            lib.questions[qid].module = "a"
        for qid in ("b1", "b2"):
            lib.questions[qid].module = "b"
        lib.modules["a"] = {"questions": ["a1", "a2", "a3"], "path": "/a"}
        lib.modules["b"] = {"questions": ["b1", "b2"], "path": "/b"}
        out = []

        list_modules(
            Namespace(paths=False, full=True), lib, lambda t="": out.append(t)
        )
        text = "\n".join(out)

        self.assertIn("Concepts taught by more than one module:", text)
        self.assertIn("x: a, b", text)
        self.assertNotIn("pool:", text)
        self.assertNotIn("y:", text)

    def test_modules_full_omits_shared_concepts_section_when_none(self):
        """No shared-concept section appears when nothing overlaps."""
        code, out = self._cli("modules", "--full")
        self.assertEqual(code, 0)
        self.assertNotIn("Concepts taught by more than one module:", out)

    def test_questions_table_and_filters(self):
        """``questions`` lists every installed question; filters narrow it."""
        code, out = self._cli("questions")
        self.assertEqual(code, 0)
        self.assertIn("ID", out.splitlines()[0])
        self.assertIn("%d question(s)." % len(_bundled_question_files()), out)
        self.assertIn("py.variables", out)
        self.assertIn("2 of output", out)

        code, out = self._cli("questions", "--type", "handwritten")
        n = sum(
            1
            for p in _bundled_question_files()
            if _front_matter_type(p) == "handwritten"
        )
        self.assertIn("%d question(s)." % n, out)
        self.assertNotIn("py.print", out)

        code, out = self._cli("questions", "--module", "intro_python")
        n = len(_bundled_question_files("intro_python"))
        self.assertIn("%d question(s)." % n, out)
        self.assertNotIn("trace.exam", out)

        code, out = self._cli("questions", "--module", "nope")
        self.assertEqual(code, 1)
        self.assertIn("unknown module", out)

        code, out = self._cli(
            "questions", "--type", "mc", "--module", "trace_practice"
        )
        self.assertIn("No questions match.", out)

    def test_questions_sort_by_teaches(self):
        """``--sort teaches`` orders by concept; untaught questions go last."""
        lib = Library()
        specs = [
            ("q1", "teaches: zeta\n"),
            ("q2", "teaches: alpha\n"),
            ("q3", ""),
            ("q4", "teaches: Beta\n"),
            ("q5", "teaches: alpha\n"),
        ]

        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid].module = "m"

        lib.modules["m"] = {}
        out = []
        args = Namespace(module=None, type=None, sort=None, full=False)

        list_questions(args, lib, out.append)
        default = [ln.split()[0] for ln in out[1:-1]]

        out.clear()
        args.sort = "teaches"
        list_questions(args, lib, out.append)
        rows = [ln.split()[0] for ln in out[1:-1]]

        self.assertEqual(default, ["q1", "q2", "q3", "q4", "q5"])
        self.assertEqual(rows, ["q2", "q5", "q4", "q1", "q3"])

    def test_questions_sort_by_requires(self):
        """``--sort requires`` puts requirement-free questions first."""
        lib = Library()
        specs = [
            ("q1", "requires: zeta\n"),
            ("q2", "requires: alpha\n"),
            ("q3", ""),
            ("q4", "requires: Beta\n"),
            ("q5", "requires: alpha\n"),
            ("q6", "requires:\n  - alpha\n  - 2 of gamma\n"),
        ]

        for qid, extra in specs:
            lib.questions[qid] = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid].module = "m"

        lib.modules["m"] = {}
        out = []
        args = Namespace(module=None, type=None, sort="requires", full=False)

        list_questions(args, lib, out.append)
        rows = [ln.split()[0] for ln in out[1:-1]]

        self.assertEqual(rows, ["q3", "q2", "q5", "q6", "q4", "q1"])

        code, out = self._cli("questions", "--sort", "requires")
        ids = [ln.split()[0] for ln in out.splitlines()[1:-2]]

        self.assertEqual(code, 0)
        self.assertEqual(
            ids[:4], ["java.echo", "java.hello", "java.sum", "py.print"]
        )
        self.assertEqual(ids[-1], "py.types")

    def test_questions_sort_option_is_validated(self):
        """Only known sort keys are accepted, and sorting works via the CLI."""
        code, out = self._cli("questions", "--sort", "teaches")
        self.assertEqual(code, 0)
        self.assertIn("%d question(s)." % len(_bundled_question_files()), out)

        with self.assertRaises(SystemExit):
            main(["--home", self.tmp.name, "questions", "--sort", "id"])

    def test_questions_full_shows_raw_front_matter(self):
        """``--full`` prints entries as written, and only those present."""
        code, out = self._cli("questions", "--type", "mc", "--full")

        self.assertIn("py.types  (module: intro_python)", out)
        self.assertIn("  choices: int, float, str, bool", out)
        self.assertIn("  answer: b", out)
        self.assertNotIn("mastery", out)  # not written in that file
        self.assertEqual(self.lib.questions["py.print"].meta["mastery"], "1")

    def test_cancel_at_prompt(self):
        """Ctrl+C / Ctrl+D at a prompt exits cleanly and records nothing."""
        for exc in (KeyboardInterrupt, EOFError):
            io = ScriptIO([])
            io.ask = lambda prompt, exc=exc: (_ for _ in ()).throw(exc())

            code = main(["--home", self.tmp.name, "practice", "py.types"], io)

            self.assertEqual(code, 130)
            self.assertIn("Cancelled", io.out[-1])
            self.assertEqual(self.store.attempts("py.types"), [])

    def test_cycle(self):
        """Cyclic prerequisites raise CycleError."""
        lib = Library()

        for i, r in (("a", "b"), ("b", "a")):
            q = parse_question(
                "---\nid: %s\ntype: short\nrequires: %s\nanswer: x\n---\nq"
                % (i, r)
            )
            lib.questions[q.id] = q

        with self.assertRaises(CycleError):
            build_plan(lib, ["a"])

    def test_bad_question(self):
        """An unknown question type is rejected."""
        with self.assertRaises(QuestionError):
            parse_question("---\nid: x\ntype: nope\n---\n")

    def test_learn_more_blocks_round_trip_any_subset(self):
        """learn_more/learn_more_correct/learn_more_incorrect are all
        reserved fence tags, pulled out of the prompt into q.blocks;
        none is required, and any subset may be present at once.
        """
        q = parse_question(
            "---\nid: x\ntype: short\nanswer: y\n---\nq\n\n"
            "```learn_more\ngeneric\n```\n\n"
            "```learn_more_correct\ncorrect\n```\n\n"
            "```learn_more_incorrect\nincorrect\n```\n"
        )

        self.assertEqual(q.blocks["learn_more"], "generic\n")
        self.assertEqual(q.blocks["learn_more_correct"], "correct\n")
        self.assertEqual(q.blocks["learn_more_incorrect"], "incorrect\n")
        self.assertNotIn("generic", q.prompt)
        self.assertNotIn("learn_more", q.prompt)

        bare = parse_question("---\nid: y\ntype: short\nanswer: y\n---\nq\n")
        self.assertNotIn("learn_more", bare.blocks)
        self.assertNotIn("learn_more_correct", bare.blocks)
        self.assertNotIn("learn_more_incorrect", bare.blocks)

        one_only = parse_question(
            "---\nid: z\ntype: short\nanswer: y\n---\nq\n\n"
            "```learn_more_correct\njust this one\n```\n"
        )
        self.assertEqual(
            one_only.blocks, {"learn_more_correct": "just this one\n"}
        )

    def test_front_matter_key_allows_digits_dots_and_dashes(self):
        """A front matter key may contain digits, ``.`` and ``-``, not just
        letters and ``_``.
        """
        q = parse_question(
            "---\nid: x\ntype: short\nanswer: y\n"
            "x-custom.field2: kept\n---\nq"
        )

        self.assertEqual(q.meta["x-custom.field2"], "kept")

    def test_comma_separated_front_matter_list(self):
        """A comma-separated value splits into a list, trimming whitespace
        around each entry, for both ``teaches`` and ``requires``.
        """
        q = parse_question(
            "---\nid: x\ntype: short\nteaches: a, b\n"
            "requires: conditionals, loops\nanswer: y\n---\nq"
        )

        self.assertEqual(q.teaches, ["a", "b"])
        self.assertEqual(q.requires, ["conditionals", "loops"])

    def test_dash_list_front_matter(self):
        """A ``-`` list is parsed the same as a comma-separated line, for
        both ``teaches`` and ``requires``.
        """
        q = parse_question(
            "---\nid: x\ntype: short\nteaches:\n  - a\n  - b\n"
            "requires:\n  - conditionals\n  - loops\nanswer: y\n---\nq"
        )

        self.assertEqual(q.teaches, ["a", "b"])
        self.assertEqual(q.requires, ["conditionals", "loops"])

    def test_dash_list_item_may_contain_a_comma(self):
        """Only a ``-`` list lets one entry contain a literal comma; the
        same text on a single comma-separated line would split there.
        """
        dash = parse_question(
            "---\nid: x\ntype: short\nanswer:\n"
            "  - 0\n  - zero, approximately\n---\nq"
        )
        self.assertEqual(dash.answer, ["0", "zero, approximately"])

        comma = parse_question(
            "---\nid: y\ntype: short\nanswer: 0, zero, approximately\n---\nq"
        )
        self.assertEqual(comma.answer, ["0", "zero", "approximately"])

    def test_docs_format_example_parses_as_documented(self):
        """The dual comma/dash-list example in docs/questions/format.rst
        parses exactly as that page describes.
        """
        q = parse_question(
            "---\nid: py.freezing_point\ntype: short\n"
            "title: Freezing point of water\nteaches: numeric_types\n"
            "requires: conditionals, loops\nanswer:\n"
            "  - 0\n  - zero, approximately\n---\n"
            "What temperature, in Celsius, does water freeze at?\n"
        )

        self.assertEqual(q.requires, ["conditionals", "loops"])
        self.assertEqual(q.answer, ["0", "zero, approximately"])

    def test_choices_only_populated_from_a_dash_list(self):
        """Unlike ``teaches``/``requires``/``answer``, ``choices`` (and
        ``rubric``) are only recognized when written as a ``-`` list; a
        comma-separated single line leaves them empty.
        """
        dash = parse_question(
            "---\nid: x\ntype: mc\nchoices:\n  - a\n  - b\nanswer: a\n" "---\nq"
        )
        self.assertEqual(dash.choices, ["a", "b"])

        with self.assertRaises(QuestionError):
            parse_question(
                "---\nid: y\ntype: mc\nchoices: a, b\nanswer: a\n---\nq"
            )

    def test_mc_rejects_more_than_26_choices(self):
        """An mc question with up to 26 choices (one per letter)
        parses fine; 27 is rejected, since a 27th choice would need a
        letter past "z".
        """

        def choices_block(n):
            """A ``choices:`` dash list with ``n`` entries."""
            return "".join("  - c%d\n" % i for i in range(n))

        ok = parse_question(
            "---\nid: x\ntype: mc\nchoices:\n%sanswer: a\n---\nq"
            % choices_block(26)
        )
        self.assertEqual(len(ok.choices), 26)

        with self.assertRaises(QuestionError):
            parse_question(
                "---\nid: y\ntype: mc\nchoices:\n%sanswer: a\n---\nq"
                % choices_block(27)
            )

    def test_code_question_language_defaults_to_python(self):
        """A code question's ``language`` is ``"python"`` when the
        front matter doesn't set one -- every question written before
        this field existed keeps behaving exactly as before.
        """
        q = parse_question(
            "---\nid: x\ntype: code\nteaches: y\n---\nq\n\n"
            "```expected\n4\n```\n"
        )
        self.assertEqual(q.language, "python")

    def test_code_question_language_java(self):
        """A code question's ``language: java`` front matter sets
        ``Question.language``.
        """
        q = parse_question(
            "---\nid: x\ntype: code\nteaches: y\nlanguage: java\n---\nq\n\n"
            "```expected\n4\n```\n"
        )
        self.assertEqual(q.language, "java")

    def test_unknown_language_is_a_clean_error(self):
        """An unrecognized ``language:`` value is rejected the same
        way an unrecognized ``type:`` is.
        """
        with self.assertRaises(QuestionError):
            parse_question(
                "---\nid: x\ntype: code\nteaches: y\nlanguage: cobol\n"
                "---\nq\n\n```expected\n4\n```\n"
            )

    def test_test_framework_defaults_per_language(self):
        """``test_framework`` resolves to each language's own default
        when the front matter doesn't set one explicitly -- "script"
        for python (today's append-and-run behavior, predating this
        field), "plain-main" for java.
        """
        py = parse_question(
            "---\nid: x\ntype: code\nteaches: y\n---\nq\n\n"
            "```expected\n4\n```\n"
        )
        self.assertEqual(py.test_framework, "script")

        java = parse_question(
            "---\nid: x\ntype: code\nteaches: y\nlanguage: java\n---\n"
            "q\n\n```expected\n4\n```\n"
        )
        self.assertEqual(java.test_framework, "plain-main")

    def test_test_framework_explicit_value_round_trips(self):
        """An explicit ``test_framework:`` matching the language's own
        known set is accepted and stored as given.
        """
        q = parse_question(
            "---\nid: x\ntype: code\nteaches: y\nlanguage: java\n"
            "test_framework: plain-main\n---\nq\n\n```expected\n4\n```\n"
        )
        self.assertEqual(q.test_framework, "plain-main")

    def test_unknown_test_framework_is_a_clean_error(self):
        """An explicit ``test_framework:`` not registered for that
        language is rejected the same way an unrecognized ``type:``/
        ``language:`` is.
        """
        with self.assertRaises(QuestionError):
            parse_question(
                "---\nid: x\ntype: code\nteaches: y\nlanguage: java\n"
                "test_framework: junit\n---\nq\n\n```expected\n4\n```\n"
            )

    def test_java_tests_block_now_parses(self):
        """A ``tests`` block on a ``language: java`` question now
        parses successfully (the ``plain-main`` test_framework) -- the
        restriction the earlier v1 round deferred.
        """
        q = parse_question(
            "---\nid: x\ntype: code\nteaches: y\nlanguage: java\n---\n"
            "q\n\n```tests\nassert true;\n```\n"
        )
        self.assertEqual(q.test_framework, "plain-main")
        self.assertIn("tests", q.blocks)

    def test_mc_mastery_and_unlock(self):
        """Questions unlock only after their prerequisites are mastered."""
        self.store.data["goals"] = ["py.types"]

        self.assertEqual(next_question(self.store, self.lib), "py.print")

        self.store.record("py.print", "correct")

        self.assertEqual(next_question(self.store, self.lib), "py.print2")

        self.store.record("py.print2", "correct")

        self.assertEqual(next_question(self.store, self.lib), "py.variables")

    def test_code_grading(self):
        """Wrong code is graded incorrect and correct code is graded correct."""
        q = self.lib.questions["py.loops"]
        bad = ScriptIO([], "def total(n): return 0")

        self.assertEqual(attempt(q, self.lib, self.store, bad), "incorrect")

        os.remove(self.store.work_path(q.id))

        good = ScriptIO(
            [], "def total(n):\n    t = 0\n    for x in n: t += x\n    return t"
        )
        self.assertEqual(attempt(q, self.lib, self.store, good), "correct")

    def test_work_path_per_language(self):
        """work_path keeps Python's flat work/<qid>.py layout by
        default; language="java" gets its own work/<qid>/Main.java
        subdirectory instead, since Java's compiler requires the file
        name to match the public class name (always "Main") rather
        than the question id.
        """
        self.assertEqual(
            self.store.work_path("some.id"),
            os.path.join(self.tmp.name, "work", "some.id.py"),
        )
        self.assertEqual(
            self.store.work_path("some.id", "java"),
            os.path.join(self.tmp.name, "work", "some.id", "Main.java"),
        )

    def test_output_and_stdin(self):
        """Output-comparison grading feeds the stdin block to the program."""
        q = self.lib.questions["py.input"]
        self.assertEqual(
            attempt(
                q,
                self.lib,
                self.store,
                ScriptIO([], "print('Hello, ' + input() + '!')"),
            ),
            "correct",
        )

    def test_session_attempt_java_question_end_to_end(self):
        """A real bundled Java question (``intro_java``) is compiled
        and run through the normal CLI attempt() path -- the work
        file lands at work/<qid>/Main.java (store.work_path's
        per-language convention), not work/<qid>.py.
        """
        q = self.lib.questions["java.hello"]
        source = (
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            '        System.out.println("Hello, world!");\n'
            "    }\n"
            "}\n"
        )

        result = attempt(q, self.lib, self.store, ScriptIO([], source))

        self.assertEqual(result, "correct")
        path = self.store.work_path(q.id, q.language)
        self.assertEqual(os.path.basename(path), "Main.java")
        self.assertEqual(os.path.basename(os.path.dirname(path)), q.id)

    def test_session_attempt_java_unavailable_jdk_records_nothing(self):
        """A missing JDK (simulated by having grade_code raise
        GradingUnavailableError, so this test doesn't depend on
        whether a real JDK happens to be installed) shows the error
        and records no attempt -- same non-recording shape as a
        failed code_handwritten OCR read.
        """
        from unittest import mock

        from pblearn import grading

        q = self.lib.questions["java.hello"]
        io = ScriptIO([], "public class Main {}")

        with mock.patch.object(
            grading,
            "grade_code",
            side_effect=grading.GradingUnavailableError("no JDK"),
        ):
            result = attempt(q, self.lib, self.store, io)

        self.assertEqual(result, "none")
        self.assertEqual(self.store.attempts(q.id), [])
        self.assertIn("no JDK", io.out[-1])

    def _math_expr_lib(self):
        """Build a library with one standalone math_expr question, no
        prerequisites.
        """
        lib = Library()
        q = parse_question(
            "---\nid: q1\ntype: math_expr\nanswer:\n  - 2*x + 4\n"
            "---\nSimplify.\n"
        )
        lib.questions[q.id] = q

        return lib

    def test_session_attempt_math_expr_end_to_end(self):
        """attempt() dispatches math_expr through the single-line
        Answer prompt (like short) to grade_math_expr, and records
        the result the same way every other type does.
        """
        lib = self._math_expr_lib()
        io = ScriptIO(["2*(x + 2)"])

        result = attempt(lib.questions["q1"], lib, self.store, io)

        self.assertEqual(result, "correct")
        self.assertEqual(self.store.streak("q1"), 1)

    def test_session_attempt_math_expr_unavailable_sympy_records_nothing(
        self,
    ):
        """A resolved interpreter with no sympy installed (simulated)
        is reported and records no attempt -- same non-recording
        shape as a missing JDK.
        """
        from unittest import mock

        from pblearn import grading

        lib = self._math_expr_lib()
        io = ScriptIO(["2*(x + 2)"])

        with mock.patch.object(
            grading,
            "grade_math_expr",
            side_effect=grading.GradingUnavailableError("no sympy"),
        ):
            result = attempt(lib.questions["q1"], lib, self.store, io)

        self.assertEqual(result, "none")
        self.assertEqual(self.store.attempts("q1"), [])
        self.assertIn("no sympy", io.out[-1])

    def test_timeout_proficiency_mode_is_silent(self):
        """Infinite loops are stopped either way, but proficiency
        mode (the default) withholds even the timeout's own message
        -- same as the other two failure modes.
        """
        from pblearn import grading

        grading.TIMEOUT = 1

        ok, fb = grading.grade_code(
            self.lib.questions["py.print"], "while True: pass"
        )

        self.assertFalse(ok)
        self.assertEqual(fb, "")

    def test_timeout_practice_mode_shows_the_real_message(self):
        """Practice mode shows the real, already-unspecific timeout
        message -- it never revealed anything to withhold in the
        first place, but stays gated the same way for consistency.
        """
        from pblearn import grading

        grading.TIMEOUT = 1

        ok, fb = grading.grade_code(
            self.lib.questions["py.print"],
            "while True: pass",
            practice_mode=True,
        )

        self.assertFalse(ok)
        self.assertIn("Timed out", fb)

    def _tests_and_expected_question(self):
        """A code question with both a tests and an expected block,
        for exercising grade_code()'s combined-blocks behavior.
        """
        return parse_question(
            "---\nid: x\ntype: code\nteaches: y\n---\n"
            "q\n\n"
            "```tests\nassert total == 6\n```\n\n"
            "```expected\n6\n```\n"
        )

    def test_code_grading_both_blocks_pass(self):
        """A question with both a tests and an expected block passes
        when both do -- checked from a single run, since a passing
        tests block's asserts print nothing of their own.
        """
        from pblearn import grading

        q = self._tests_and_expected_question()

        ok, fb = grading.grade_code(q, "total = 1 + 2 + 3\nprint(total)")

        self.assertTrue(ok)

    def test_code_grading_both_blocks_tests_failure_reported_first(self):
        """A failing tests block is reported even if the (wrong)
        program happens to print the right text anyway -- with no
        detail at all in proficiency mode (the default), not the
        real traceback (the CLI/GUI already show their own
        "Incorrect." verdict alongside this).
        """
        from pblearn import grading

        q = self._tests_and_expected_question()

        ok, fb = grading.grade_code(q, "total = 0\nprint(6)")

        self.assertFalse(ok)
        self.assertEqual(fb, "")

    def test_code_grading_tests_failure_practice_mode_shows_error_class(
        self,
    ):
        """Practice mode names the exception class for a failing
        tests block too -- an AssertionError is still an exception --
        but never the message or the real traceback/file path.
        """
        from pblearn import grading

        q = self._tests_and_expected_question()

        ok, fb = grading.grade_code(
            q, "total = 0\nprint(6)", practice_mode=True
        )

        self.assertFalse(ok)
        self.assertEqual(fb, "AssertionError")

    def test_code_grading_both_blocks_expected_mismatch_after_tests_pass(
        self,
    ):
        """Passing tests doesn't excuse printing the wrong thing --
        expected is still checked once tests has already passed --
        but proficiency mode (the default) withholds the diff too.
        """
        from pblearn import grading

        q = self._tests_and_expected_question()

        ok, fb = grading.grade_code(q, "total = 6\nprint(total + 1)")

        self.assertFalse(ok)
        self.assertEqual(fb, "")

    def test_code_grading_expected_mismatch_practice_mode_shows_diff(self):
        """Practice mode shows the real output-vs-expected diff."""
        from pblearn import grading

        q = self._tests_and_expected_question()

        ok, fb = grading.grade_code(
            q, "total = 6\nprint(total + 1)", practice_mode=True
        )

        self.assertFalse(ok)
        self.assertIn("Expected output", fb)

    def test_code_grading_practice_mode_shows_error_class_not_message(self):
        """Practice mode's exception-class feedback is just the bare
        class name -- never the exception's own message text, which
        could otherwise echo back part of the student's own data.
        """
        from pblearn import grading

        q = self._tests_and_expected_question()

        ok, fb = grading.grade_code(
            q, "raise ValueError('leaked detail')", practice_mode=True
        )

        self.assertFalse(ok)
        self.assertEqual(fb, "ValueError")

    def _solution_question(self, solution_import):
        """A ``language: python`` code question whose own reference
        ``solution`` block imports ``solution_import`` -- for
        exercising grade_code()'s upfront missing-module check against
        the solution specifically, independent of whatever the
        student submits.
        """
        return parse_question(
            "---\nid: x\ntype: code\nteaches: y\n---\n"
            "q\n\n"
            "```solution\n%s\nprint(1)\n```\n\n"
            "```expected\n1\n```\n" % solution_import
        )

    def test_grade_code_raises_when_solution_imports_missing_module(self):
        """A reference solution that imports a module this
        environment doesn't have raises GradingUnavailableError --
        an environment problem, not a wrong answer -- before the
        student's own code is ever run at all, checked upfront
        regardless of what they submitted.
        """
        from pblearn import grading

        q = self._solution_question("import totally_fake_nonexistent_pkg_xyz")

        with self.assertRaises(grading.GradingUnavailableError) as ctx:
            grading.grade_code(q, "print(1)")

        message = str(ctx.exception)
        self.assertIn("totally_fake_nonexistent_pkg_xyz", message)
        self.assertIn("pblearn conda environment", message)
        self.assertIn("conda install", message)
        self.assertIn("pip install", message)
        self.assertIn("About window", message)
        self.assertIn("pblearn env", message)

    def test_grade_code_solution_check_ignores_available_modules(self):
        """A reference solution that only imports something genuinely
        available (stdlib, here) never raises -- grading proceeds
        normally.
        """
        from pblearn import grading

        q = self._solution_question("import os")

        ok, fb = grading.grade_code(q, "print(1)")

        self.assertTrue(ok)

    def test_grade_code_solution_check_skipped_without_a_solution_block(self):
        """A question with no solution block at all skips this check
        entirely -- nothing to statically scan, and no false
        "nothing missing" claim needed either.
        """
        from pblearn import grading

        q = self._tests_and_expected_question()

        ok, fb = grading.grade_code(q, "total = 1 + 2 + 3\nprint(total)")

        self.assertTrue(ok)

    def test_grade_code_student_import_error_graded_wrong_with_note(self):
        """The student's own code (not the solution) importing a
        module this environment doesn't have is still graded wrong,
        same as any other bug -- genuinely missing from this
        environment and a typo'd, nonexistent module name produce the
        exact same error and can't be told apart -- but gets one
        extra, unconditional note on top of the ordinary feedback,
        appended even in proficiency mode since it's environment
        information, not a hint about the solution.
        """
        from pblearn import grading

        q = self._tests_and_expected_question()
        source = (
            "import totally_fake_nonexistent_pkg_xyz\ntotal = 6\nprint(total)"
        )

        ok, fb = grading.grade_code(q, source)
        self.assertFalse(ok)
        self.assertEqual(
            fb, "Your answer is trying to use a module that is not installed."
        )

        ok, fb = grading.grade_code(q, source, practice_mode=True)
        self.assertFalse(ok)
        self.assertIn("ModuleNotFoundError", fb)
        self.assertIn(
            "Your answer is trying to use a module that is not installed.",
            fb,
        )

    def test_grade_code_other_errors_have_no_missing_module_note(self):
        """An ordinary bug (not an import problem at all) never gets
        the missing-module note tacked on -- it's specific to an
        actually-unresolvable import, not every failure.
        """
        from pblearn import grading

        q = self._tests_and_expected_question()

        ok, fb = grading.grade_code(
            q, "raise ValueError('oops')", practice_mode=True
        )

        self.assertFalse(ok)
        self.assertEqual(fb, "ValueError")

    def test_grade_code_missing_module_note_is_python_only(self):
        """The missing-module note is Python-specific -- a Java
        failure never gets it tacked on, regardless of what its own
        stderr happens to say.
        """
        from pblearn import grading

        self.assertEqual(
            grading._missing_module_note(
                "java", "ModuleNotFoundError: No module named 'x'"
            ),
            "",
        )

    def test_top_level_imports_handles_every_import_form(self):
        """import/import-as/import-dotted/from-import all resolve to
        their own top-level package name; a relative import (level >
        0) is skipped entirely, since it names nothing externally
        installable to check.
        """
        from pblearn import grading

        source = (
            "import os\n"
            "import xml.etree.ElementTree as ET\n"
            "from collections import OrderedDict\n"
            "from urllib.request import urlopen\n"
            "from . import sibling\n"
            "def f():\n"
            "    import json\n"
        )

        self.assertEqual(
            grading._top_level_imports(source),
            {"os", "xml", "collections", "urllib", "json"},
        )

    def test_top_level_imports_returns_empty_set_for_invalid_syntax(self):
        """A solution block that doesn't even parse is skipped by this
        check entirely, rather than crashing grading over unrelated
        authoring syntax this check isn't built to report on."""
        from pblearn import grading

        self.assertEqual(grading._top_level_imports("def(:::"), set())

    def _java_question(self, expected="Hello, world!"):
        """A ``language: java`` code question with an expected block,
        for exercising grade_code()'s Java runner.  No ``tests``
        block -- not yet supported for a non-Python language, see
        wiki/future-features.md.
        """
        return parse_question(
            "---\nid: x\ntype: code\nteaches: y\nlanguage: java\n---\n"
            "q\n\n```expected\n%s\n```\n" % expected
        )

    def test_java_grading_compile_and_run_passes(self):
        """A correct Java solution is compiled, run, and graded
        correct against the expected block.
        """
        from pblearn import grading

        q = self._java_question()
        source = (
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            '        System.out.println("Hello, world!");\n'
            "    }\n"
            "}\n"
        )

        ok, fb = grading.grade_code(q, source)

        self.assertTrue(ok)

    def test_java_grading_wrong_output(self):
        """A Java program that compiles and runs cleanly but prints
        the wrong thing is graded incorrect, with the real diff shown
        only in practice mode -- same shape as the Python case.
        """
        from pblearn import grading

        q = self._java_question()
        source = (
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            '        System.out.println("Goodbye!");\n'
            "    }\n"
            "}\n"
        )

        ok, fb = grading.grade_code(q, source)
        self.assertFalse(ok)
        self.assertEqual(fb, "")

        ok, fb = grading.grade_code(q, source, practice_mode=True)
        self.assertFalse(ok)
        self.assertIn("Expected output", fb)

    def test_java_grading_compile_error(self):
        """A Java compile error is its own outcome, distinct from a
        runtime failure: proficiency mode shows nothing, practice
        mode shows the compiler's own message -- there's no
        "exception class name" to extract from a compile error the
        way a runtime failure has one.
        """
        from pblearn import grading

        q = self._java_question()
        source = "this is not java"

        ok, fb = grading.grade_code(q, source)
        self.assertFalse(ok)
        self.assertEqual(fb, "")

        ok, fb = grading.grade_code(q, source, practice_mode=True)
        self.assertFalse(ok)
        self.assertNotEqual(fb, "")
        self.assertIn("error", fb.lower())

    def test_java_grading_runtime_exception(self):
        """A Java program that compiles but throws at runtime is
        graded incorrect, proficiency mode showing no detail, practice
        mode showing the real exception class name (via
        _error_class_name_java, which reads the *first* line of a Java
        stack trace -- unlike _error_class_name, which reads a Python
        traceback's last line and would never have matched this at
        all).
        """
        from pblearn import grading

        q = self._java_question()
        source = (
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            "        int[] a = new int[1];\n"
            "        System.out.println(a[5]);\n"
            "    }\n"
            "}\n"
        )

        ok, fb = grading.grade_code(q, source)
        self.assertFalse(ok)
        self.assertEqual(fb, "")

        ok, fb = grading.grade_code(q, source, practice_mode=True)
        self.assertFalse(ok)
        self.assertEqual(fb, "ArrayIndexOutOfBoundsException")

    def test_java_grading_timeout(self):
        """An infinite-looping Java program is stopped by the run
        timeout, proficiency mode withholding even that message, same
        as the Python case.
        """
        from pblearn import grading

        old_timeout = grading.JAVA_RUN_TIMEOUT
        grading.JAVA_RUN_TIMEOUT = 1
        try:
            q = self._java_question()
            source = (
                "public class Main {\n"
                "    public static void main(String[] args) {\n"
                "        while (true) {}\n"
                "    }\n"
                "}\n"
            )

            ok, fb = grading.grade_code(q, source)
            self.assertFalse(ok)
            self.assertEqual(fb, "")

            ok, fb = grading.grade_code(q, source, practice_mode=True)
            self.assertFalse(ok)
            self.assertIn("Timed out", fb)
        finally:
            grading.JAVA_RUN_TIMEOUT = old_timeout

    def test_java_grading_stdin(self):
        """A stdin block is fed to the Java program's standard input,
        same mechanism as the Python case.
        """
        from pblearn import grading

        q = parse_question(
            "---\nid: x\ntype: code\nteaches: y\nlanguage: java\n---\n"
            "q\n\n```stdin\nAda\n```\n\n```expected\nHello, Ada!\n```\n"
        )
        source = (
            "import java.util.Scanner;\n"
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            "        Scanner s = new Scanner(System.in);\n"
            '        System.out.println("Hello, " + s.nextLine() + "!");\n'
            "    }\n"
            "}\n"
        )

        ok, fb = grading.grade_code(q, source)

        self.assertTrue(ok)

    def _java_tests_question(
        self, tests_body="assert Main.sum(new int[]{1, 2, 3}) == 6;"
    ):
        """A ``language: java`` question with a ``tests`` block (the
        ``plain-main`` test_framework), for exercising
        grade_code()'s Java tests-harness runner.
        """
        return parse_question(
            "---\nid: x\ntype: code\nteaches: y\nlanguage: java\n---\n"
            "q\n\n```tests\n%s\n```\n" % tests_body
        )

    def test_java_tests_plain_main_passes(self):
        """A correct solution exposing the method the tests block
        calls is graded correct.
        """
        from pblearn import grading

        q = self._java_tests_question()
        source = (
            "public class Main {\n"
            "    public static int sum(int[] nums) {\n"
            "        int total = 0;\n"
            "        for (int n : nums) { total += n; }\n"
            "        return total;\n"
            "    }\n"
            "}\n"
        )

        ok, fb = grading.grade_code(q, source)

        self.assertTrue(ok)

    def test_java_tests_plain_main_fails(self):
        """A wrong implementation fails the tests block; proficiency
        mode shows nothing, practice mode shows the failing assert's
        class name (AssertionError).
        """
        from pblearn import grading

        q = self._java_tests_question()
        source = (
            "public class Main {\n"
            "    public static int sum(int[] nums) {\n"
            "        return 0;\n"
            "    }\n"
            "}\n"
        )

        ok, fb = grading.grade_code(q, source)
        self.assertFalse(ok)
        self.assertEqual(fb, "")

        ok, fb = grading.grade_code(q, source, practice_mode=True)
        self.assertFalse(ok)
        self.assertEqual(fb, "AssertionError")

    def test_java_tests_plain_main_ea_actually_enabled(self):
        """A bare `assert false;` must actually fail -- proving
        assertions are really active (`java -ea`), not silently
        disabled the way they are by default in Java. If this ever
        passed, every plain-main tests block would "pass" regardless
        of its own content.
        """
        from pblearn import grading

        q = self._java_tests_question(tests_body="assert false;")

        ok, fb = grading.grade_code(q, "public class Main {}")

        self.assertFalse(ok)

    def test_java_tests_plain_main_compile_error_in_harness(self):
        """The tests block calling a method Main doesn't define is an
        ordinary compile_error, javac's own message explaining why --
        the same feedback category a plain compile error in Main
        itself already gets.
        """
        from pblearn import grading

        q = self._java_tests_question()

        ok, fb = grading.grade_code(
            q, "public class Main {}", practice_mode=True
        )

        self.assertFalse(ok)
        self.assertIn("cannot find symbol", fb)

    def test_java_tests_reported_before_expected_even_when_expected_would_match(
        self,
    ):
        """tests and expected are two separate runs for Java (unlike
        Python's single combined run) -- but the priority is the
        same: a failing tests block is reported even when the
        program's own output would otherwise have matched expected.
        """
        from pblearn import grading

        q = parse_question(
            "---\nid: x\ntype: code\nteaches: y\nlanguage: java\n---\n"
            "q\n\n```tests\nassert false;\n```\n\n```expected\nHello\n```\n"
        )
        source = (
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            '        System.out.println("Hello");\n'
            "    }\n"
            "}\n"
        )

        ok, fb = grading.grade_code(q, source, practice_mode=True)

        self.assertFalse(ok)
        self.assertEqual(fb, "AssertionError")
        self.assertNotIn("Expected output", fb)

    def test_java_tests_plain_main_timeout(self):
        """An infinite loop inside a method the tests block calls is
        stopped by the same run timeout as any other Java run.
        """
        from pblearn import grading

        old_timeout = grading.JAVA_RUN_TIMEOUT
        grading.JAVA_RUN_TIMEOUT = 1
        try:
            q = self._java_tests_question(tests_body="Main.spin();")
            source = (
                "public class Main {\n"
                "    public static void spin() {\n"
                "        while (true) {}\n"
                "    }\n"
                "}\n"
            )

            ok, fb = grading.grade_code(q, source, practice_mode=True)

            self.assertFalse(ok)
            self.assertIn("Timed out", fb)
        finally:
            grading.JAVA_RUN_TIMEOUT = old_timeout

    def test_java_grading_unavailable_jdk_raises_without_grading(self):
        """A missing ``javac``/``java`` raises GradingUnavailableError
        rather than being graded as an ordinary wrong answer -- a
        missing JDK is an environment problem, not the student's
        fault, and must never affect mastery/struggling state (see
        wiki/decisions/multi-language-code-questions.md). Mocking
        ``_run_with_timeout`` (the actual compile/run entry point,
        not the bare ``subprocess.run`` it no longer calls directly
        -- see that function's own docstring for why) is the one
        place a mock is the right tool here, since a real dev/CI
        environment may or may not have a JDK installed either way --
        this test must pass regardless.
        """
        from unittest import mock

        from pblearn import grading

        q = self._java_question()

        with mock.patch.object(
            grading,
            "_run_with_timeout",
            side_effect=FileNotFoundError("no javac"),
        ):
            with self.assertRaises(grading.GradingUnavailableError):
                grading.grade_code(q, "public class Main {}")

    def test_resolve_python_command_unfrozen_always_sys_executable(self):
        """Unfrozen: unconditionally [sys.executable, "-I"], even
        with an rc override configured -- there's no failure case for
        "the interpreter already running pblearn" to fall through
        from, so the override never actually applies to this axis.
        """
        from pblearn import grading

        argv, extra_path = grading._resolve_python_command(
            {"grading.python.interpreter": "/some/other/python"}
        )

        self.assertEqual(argv, [grading.sys.executable, "-I"])
        self.assertEqual(extra_path, [])

    def test_resolve_python_command_frozen_tiers(self):
        """Frozen: (1) an rc-overridden interpreter wins first, with
        no -I; (2) else a discovered python3/python on PATH, also no
        -I; (3) else the frozen binary itself via
        --pblearn-internal-run (today's only behavior) -- -I is moot
        there either way, see _run_python's own docstring.
        """
        from unittest import mock

        from pblearn import grading

        with mock.patch.object(grading.sys, "frozen", True, create=True):
            argv, extra_path = grading._resolve_python_command(
                {
                    "grading.python.interpreter": "/opt/py/bin/python3",
                    "grading.python.extra_path": "/a",
                }
            )
            self.assertEqual(argv, ["/opt/py/bin/python3"])
            self.assertEqual(extra_path, ["/a"])

            with mock.patch.object(
                grading.shutil,
                "which",
                side_effect=lambda n: (
                    "/usr/bin/python3" if n == "python3" else None
                ),
            ):
                argv, _ = grading._resolve_python_command(None)
                self.assertEqual(argv, ["/usr/bin/python3"])

            with mock.patch.object(grading.shutil, "which", return_value=None):
                argv, _ = grading._resolve_python_command(None)
                self.assertEqual(
                    argv,
                    [grading.sys.executable, "--pblearn-internal-run"],
                )

    def test_resolve_java_bin_tiers(self):
        """(1) an rc-overridden JDK/JRE home's own bin/<name>, if it
        exists; (2) $JAVA_HOME/bin/<name>, if set and it exists; (3)
        <name> discovered on PATH if frozen (today's *unfrozen*
        behavior, now also available frozen); (4) the bundled JRE if
        frozen and nothing else resolved; unfrozen with no override
        and no JAVA_HOME, a bare PATH lookup (today's only behavior,
        unchanged).

        Fixture files are named via ``_exe_name()``, not a bare
        ``"javac"``/``"java"`` literal -- on Windows a real JDK's own
        binary is ``javac.exe``, and a test fixture matching the bare
        name instead would pass while validating nothing real (the
        actual bug this generalization fixes: the previous version
        of this test used a bare name, which happened to also match
        the pre-fix code's own bug, so it never caught that a real
        Windows JDK's ``bin\\java.exe`` was never actually found by
        name).
        """
        from unittest import mock

        from pblearn import grading

        # JAVA_HOME must not leak in from the real environment running
        # this test -- cleared for every assertion below except the
        # one that specifically tests it.
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JAVA_HOME", None)

            self.assertEqual(grading._resolve_java_bin("javac", None), "javac")

            jdk_home = os.path.join(self.tmp.name, "jdk")
            os.makedirs(os.path.join(jdk_home, "bin"))
            javac_path = os.path.join(
                jdk_home, "bin", grading._exe_name("javac")
            )
            with open(javac_path, "w") as f:
                f.write("")

            rc_source = {"grading.java.interpreter": jdk_home}
            self.assertEqual(
                grading._resolve_java_bin("javac", rc_source), javac_path
            )
            # "java" wasn't actually created under jdk_home/bin, so this
            # falls through past tier 1 even with the override configured.
            self.assertEqual(
                grading._resolve_java_bin("java", rc_source), "java"
            )

            # Tier 2: JAVA_HOME, checked ahead of PATH/bundled discovery
            # and regardless of sys.frozen -- confirmed directly as the
            # real-world fix: a conda-installed JDK sets JAVA_HOME to
            # its own real JVM, bypassing the launcher shim a bare PATH
            # lookup would otherwise find (see _run_java's own
            # docstring for why that shim matters).
            java_home = os.path.join(self.tmp.name, "java_home")
            os.makedirs(os.path.join(java_home, "bin"))
            java_path = os.path.join(
                java_home, "bin", grading._exe_name("java")
            )
            with open(java_path, "w") as f:
                f.write("")
            os.environ["JAVA_HOME"] = java_home
            self.assertEqual(grading._resolve_java_bin("java", None), java_path)
            # javac wasn't created under java_home/bin either, so this
            # falls through past tier 2 the same way.
            self.assertEqual(grading._resolve_java_bin("javac", None), "javac")
            os.environ.pop("JAVA_HOME", None)

        with mock.patch.object(grading.sys, "frozen", True, create=True):
            with mock.patch.object(
                grading.shutil, "which", return_value="/usr/bin/javac"
            ):
                self.assertEqual(
                    grading._resolve_java_bin("javac", None),
                    "/usr/bin/javac",
                )

            with mock.patch.object(grading.shutil, "which", return_value=None):
                # No bundled jre/ staged alongside this test binary,
                # so bundled_bin() itself falls back to the bare name
                # -- see its own docstring.
                self.assertEqual(
                    grading._resolve_java_bin("javac", None), "javac"
                )

    def test_run_with_timeout_kills_the_whole_process_tree(self):
        """A regression test for a real bug: a launcher shim that
        spawns a *child* process and does not exit itself (exactly
        what conda's java.exe/javac.exe do on Windows, confirmed
        directly) must not hang _run_with_timeout forever.

        The shim script below spawns a grandchild that inherits the
        same stdout pipe and just sleeps -- if only the direct child
        (the shim) were killed, as plain subprocess.run's own timeout
        handling does, the grandchild would still hold that pipe
        open and the post-kill communicate() would never see EOF,
        hanging indefinitely instead of raising TimeoutExpired. This
        asserts the whole call returns promptly instead -- if the
        process-tree kill in _kill_process_tree were removed, this
        test would hang rather than fail, the same symptom the real
        bug had.
        """
        import subprocess
        import time

        from pblearn import grading

        shim = os.path.join(self.tmp.name, "shim.py")
        with open(shim, "w", encoding="utf-8") as f:
            f.write(
                "import subprocess, sys, time\n"
                "subprocess.Popen([sys.executable, '-c', "
                "'import time; time.sleep(60)'])\n"
                "time.sleep(60)\n"
            )

        start = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            grading._run_with_timeout(
                [grading.sys.executable, shim],
                capture_output=True,
                text=True,
                timeout=1,
            )
        elapsed = time.monotonic() - start

        self.assertLess(
            elapsed,
            15,
            "took %.1fs -- the grandchild was likely never killed" % elapsed,
        )

    def test_bundled_bin_unfrozen_returns_bare_name(self):
        """Unfrozen: always the bare name, unconditionally -- there's
        no bundled anything to look for.
        """
        from pblearn import grading

        self.assertEqual(
            grading.bundled_bin("tesseract", "tesseract"), "tesseract"
        )

    def test_bundled_bin_finds_a_plain_onedir_layout(self):
        """Frozen, with the bundled subdir sitting directly next to
        sys.executable (a plain PyInstaller onedir build --
        pblearn-cli everywhere, and pblearn itself on Linux/Windows):
        finds it there, the simpler/original case.
        """
        from unittest import mock

        from pblearn import grading

        exe_dir = os.path.join(self.tmp.name, "onedir")
        os.makedirs(os.path.join(exe_dir, "tesseract"))
        binary = os.path.join(
            exe_dir, "tesseract", grading._exe_name("tesseract")
        )
        with open(binary, "w") as f:
            f.write("")

        with mock.patch.object(
            grading.sys, "frozen", True, create=True
        ), mock.patch.object(
            grading.sys, "executable", os.path.join(exe_dir, "pblearn")
        ):
            self.assertEqual(
                grading.bundled_bin("tesseract", "tesseract"), binary
            )

    def test_bundled_bin_finds_a_macos_app_bundle_layout(self):
        """Frozen, with the bundled subdir only reachable via macOS's
        BUNDLE() relocation (Contents/Resources/, one level up and
        over from Contents/MacOS/<executable> where sys.executable
        lives, not sitting directly next to it) -- the real bug,
        reported directly from a packaged macOS pblearn.app: OCR
        failed with "Tesseract... not installed", even though
        Tesseract genuinely was bundled, because the first (onedir)
        candidate never existed there and nothing else was tried.
        """
        from unittest import mock

        from pblearn import grading

        app_root = os.path.join(self.tmp.name, "pblearn.app", "Contents")
        macos_dir = os.path.join(app_root, "MacOS")
        resources_dir = os.path.join(app_root, "Resources")
        os.makedirs(macos_dir)
        os.makedirs(os.path.join(resources_dir, "tesseract"))
        binary = os.path.join(
            resources_dir, "tesseract", grading._exe_name("tesseract")
        )
        with open(binary, "w") as f:
            f.write("")

        with mock.patch.object(
            grading.sys, "frozen", True, create=True
        ), mock.patch.object(
            grading.sys, "executable", os.path.join(macos_dir, "pblearn")
        ):
            self.assertEqual(
                grading.bundled_bin("tesseract", "tesseract"), binary
            )

    def test_bundled_bin_falls_back_to_bare_name_when_neither_exists(self):
        """Frozen, but nothing staged at either candidate location:
        the bare name, same as unfrozen -- callers already treat this
        as "fall back to PATH" (see bundled_bin's own docstring).
        """
        from unittest import mock

        from pblearn import grading

        exe_dir = os.path.join(self.tmp.name, "empty")
        os.makedirs(exe_dir)

        with mock.patch.object(
            grading.sys, "frozen", True, create=True
        ), mock.patch.object(
            grading.sys, "executable", os.path.join(exe_dir, "pblearn")
        ):
            self.assertEqual(
                grading.bundled_bin("tesseract", "tesseract"), "tesseract"
            )

    def test_extra_path_writable(self):
        """Every configured directory must be writable for this to
        be true -- checked directly (os.access), and an empty
        extra_path is trivially writable.
        """
        import sys

        from pblearn import grading

        self.assertTrue(grading._extra_path_writable([]))

        writable_dir = os.path.join(self.tmp.name, "writable")
        os.makedirs(writable_dir)
        self.assertTrue(grading._extra_path_writable([writable_dir]))

        if sys.platform == "win32":
            # Confirmed directly: os.chmod doesn't make a directory
            # non-writable on Windows -- only the read-only file
            # attribute is affected, and it doesn't restrict
            # directory writes the way POSIX permission bits do, so
            # os.access(..., W_OK) still returns True regardless.
            self.skipTest(
                "os.chmod can't make a directory non-writable on " "Windows"
            )

        readonly_dir = os.path.join(self.tmp.name, "readonly")
        os.makedirs(readonly_dir)
        os.chmod(readonly_dir, 0o500)
        try:
            self.assertFalse(
                grading._extra_path_writable([writable_dir, readonly_dir])
            )
        finally:
            os.chmod(readonly_dir, 0o700)

    def test_python_extra_path_end_to_end(self):
        """A real rc-configured extra_path directory holding a pure
        Python helper module is actually importable at grading time,
        via the bootstrap script's sys.path[0:0] insertion -- -I
        would otherwise make this invisible, since it ignores
        PYTHONPATH outright.
        """
        from pblearn import grading

        helpers_dir = os.path.join(self.tmp.name, "helpers")
        os.makedirs(helpers_dir)
        with open(os.path.join(helpers_dir, "helper.py"), "w") as f:
            f.write("def add(a, b):\n    return a + b\n")

        q = parse_question(
            "---\nid: x\ntype: code\nteaches: y\n---\n"
            "q\n\n```expected\n5\n```\n"
        )

        ok, fb = grading.grade_code(
            q,
            "import helper\nprint(helper.add(2, 3))",
            rc_source={"grading.python.extra_path": helpers_dir},
        )

        self.assertTrue(ok, fb)

    def test_java_extra_path_end_to_end(self):
        """A real rc-configured extra_path directory holding a raw,
        uncompiled .java helper class is found and compiled via the
        classpath's own implicit sourcepath behavior, with no special
        flag needed -- confirmed directly with a real javac/java run
        during planning; this is the regression test for it.
        """
        from pblearn import grading

        helpers_dir = os.path.join(self.tmp.name, "helpers")
        os.makedirs(helpers_dir)
        with open(os.path.join(helpers_dir, "Helper.java"), "w") as f:
            f.write(
                "public class Helper {\n"
                "    public static int add(int a, int b) {\n"
                "        return a + b;\n"
                "    }\n"
                "}\n"
            )

        q = self._java_question(expected="5")
        source = (
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            "        System.out.println(Helper.add(2, 3));\n"
            "    }\n"
            "}\n"
        )

        ok, fb = grading.grade_code(
            q,
            source,
            rc_source={"grading.java.extra_path": helpers_dir},
        )

        self.assertTrue(ok, fb)

    def _math_expr_question(self, answers, prompt="Simplify."):
        """A math_expr question with the given list of acceptable
        canonical answers, for grade_math_expr tests.
        """
        ans_lines = "\n".join("  - %s" % a for a in answers)
        return parse_question(
            "---\nid: x\ntype: math_expr\nteaches: y\nanswer:\n%s\n"
            "---\n%s\n" % (ans_lines, prompt)
        )

    def test_math_expr_sympy_syntax_equivalent(self):
        """An unsimplified but equivalent sympy-syntax answer
        ("2(x+2)" for canonical "2x+4") is correct -- the whole point
        of symbolic equivalence over string matching.
        """
        from pblearn import grading

        q = self._math_expr_question(["2*x + 4"])

        ok, fb = grading.grade_math_expr(q, "2*(x + 2)")

        self.assertTrue(ok, fb)

    def test_math_expr_sympy_syntax_mismatch(self):
        """A genuinely wrong answer is reported as such, with a
        generic (not equation-leaking) message in practice mode.
        """
        from pblearn import grading

        q = self._math_expr_question(["2*x + 4"])

        ok, fb = grading.grade_math_expr(q, "2*x + 5", practice_mode=True)

        self.assertFalse(ok)
        self.assertEqual(fb, "Not equivalent to the expected answer.")

    def test_math_expr_latex_input_equivalent(self):
        """Real LaTeX input (backslash commands, \\left/\\right
        delimiters) is parsed and checked the same way as plain
        sympy syntax -- confirmed directly during planning that
        sympy's own LaTeX parser handles this once
        antlr4-python3-runtime is installed.
        """
        from pblearn import grading

        q = self._math_expr_question(["x**2 + 2*x + 1"])

        ok, fb = grading.grade_math_expr(q, r"\left(x+1\right)^{2}")

        self.assertTrue(ok, fb)

    def test_math_expr_unparseable_answer(self):
        """Garbage input is a parse error, not a crash -- the
        practice-mode message names only the exception class, never
        its message (same discipline as grade_code's error
        feedback). "@@@###", not e.g. "2 + + + *" -- confirmed
        directly that sympy's LaTeX parser is lenient enough to
        error-recover a trailing "*" chain into just "2", so this
        needs input that fails *both* parsers to actually exercise
        the parse-error path rather than a quiet LaTeX fallback.
        """
        from pblearn import grading

        q = self._math_expr_question(["2*x + 4"])

        ok, fb = grading.grade_math_expr(q, "@@@###", practice_mode=True)

        self.assertFalse(ok)
        self.assertIn("Could not parse", fb)
        self.assertNotIn("@@@###", fb)

    def test_math_expr_multiple_answers_matches_any(self):
        """A question with more than one non-equivalent correct
        answer (e.g. "give a root of x^2-5x+6=0": 2 or 3) accepts a
        match against any entry in answer:, not just the first.
        """
        from pblearn import grading

        q = self._math_expr_question(["2", "3"])

        ok, fb = grading.grade_math_expr(q, "3")

        self.assertTrue(ok, fb)

    def test_math_expr_equation_vs_equation(self):
        """A canonical equation ("2x+3=9") matches a student's
        equivalent equation ("x=3") by comparing solution sets, not
        by comparing the two equations' own syntax.
        """
        from pblearn import grading

        q = self._math_expr_question(["2*x + 3 = 9"])

        ok, fb = grading.grade_math_expr(q, "x = 3")
        self.assertTrue(ok, fb)

        ok, fb = grading.grade_math_expr(q, "x = 4", practice_mode=True)
        self.assertFalse(ok)

    def test_math_expr_equation_vs_bare_value(self):
        """A canonical equation also matches a bare value that
        satisfies it, without the student needing to restate the
        variable -- "3" alone answers "2x+3=9" the same as "x=3".
        """
        from pblearn import grading

        q = self._math_expr_question(["2*x + 3 = 9"])

        ok, fb = grading.grade_math_expr(q, "3")

        self.assertTrue(ok, fb)

    def test_math_expr_unavailable_sympy_raises(self):
        """A resolved interpreter with no sympy installed is an
        environment problem, not a wrong answer -- same
        GradingUnavailableError shape as a missing JDK, detected
        from the subprocess's own stdout rather than assumed.
        """
        from unittest import mock

        from pblearn import grading

        q = self._math_expr_question(["2*x + 4"])

        with mock.patch.object(
            grading.subprocess,
            "run",
            return_value=mock.Mock(stdout="GRADING_UNAVAILABLE\n"),
        ):
            with self.assertRaises(grading.GradingUnavailableError):
                grading.grade_math_expr(q, "2*x + 4")

    def test_math_expr_code_injection_attempt_never_marked_correct(self):
        """The load-bearing regression test for
        wiki/decisions/math-expression-grading.md: a dunder-chain/
        __import__ exploit string, submitted as the student's
        response, is never marked correct -- confirmed directly, not
        assumed, since this is exactly the shape of attack the design
        doc exists to call out.

        This does NOT assert that the exploit does no OS-level
        damage -- it demonstrably can (see
        test_math_expr_code_injection_side_effect_is_not_prevented
        right below), the same accepted risk tier as `code`
        questions already carry. What subprocess isolation actually
        buys, and what this test actually pins, is narrower but still
        real: the grading *verdict* can't be gamed by code that runs
        during parsing, and nothing here ever touches the parent
        pblearn process's own live objects or progress file.
        """
        from pblearn import grading

        q = self._math_expr_question(["2*x + 4"])

        for exploit in (
            '__import__("os").system("echo PWNED")',
            "().__class__.__bases__[0].__subclasses__()",
        ):
            ok, fb = grading.grade_math_expr(q, exploit, practice_mode=True)
            self.assertFalse(ok, "exploit was marked correct: %r" % exploit)

    def test_math_expr_code_injection_side_effect_is_not_prevented(self):
        """Documents, rather than hides, a real finding from planning:
        sympy's parse_expr runs on untrusted text with Python's own
        eval() and no restricted namespace (a restricted one was
        tried and found incomplete -- a dunder-chain object-graph
        walk still escapes it -- so grading.py doesn't bother with
        one at all, relying on subprocess isolation instead). A
        canary file that an __import__-based exploit tries to create
        really does get created, on the real filesystem, from inside
        the short-lived grading subprocess.

        This is the exact same risk tier README.md's "Known prototype
        limits" already discloses for `code` questions ("runs in a
        plain subprocess with a timeout, not a real sandbox") --
        math_expr answers get the identical caveat, not a worse one
        and not a false guarantee of a better one. See
        wiki/decisions/math-expression-grading.md for the full
        reasoning this test exists to keep honest.
        """
        from pblearn import grading

        q = self._math_expr_question(["2*x + 4"])
        canary_dir = tempfile.mkdtemp()
        canary = os.path.join(canary_dir, "canary.txt")
        # Forward slashes, not canary's own native separator: this
        # payload is embedded inside a double-quoted string literal
        # that's itself tokenized as Python source a second time, by
        # sympy's parse_expr -- a raw Windows path's backslashes
        # (e.g. "\Users\...") would be misread as escape sequences
        # there (confirmed directly: "\U" not followed by 8 hex
        # digits is an invalid \UXXXXXXXX escape, so the whole
        # exploit string fails to parse and never runs at all, rather
        # than demonstrating the limitation this test exists to
        # document). Forward slashes sidestep that entirely and work
        # fine as a Windows path too.
        canary_posix = canary.replace("\\", "/")

        ok, fb = grading.grade_math_expr(
            q,
            '__import__("os").system("echo PWNED > %s")' % canary_posix,
            practice_mode=True,
        )

        self.assertFalse(ok)
        self.assertTrue(
            os.path.exists(canary),
            "expected the known, documented limitation (OS-level "
            "side effects from inside the grading subprocess are "
            "not prevented) -- if this now fails, subprocess "
            "isolation has started containing more than it used to, "
            "and wiki/decisions/math-expression-grading.md's "
            "security framing should be revisited (good news, but "
            "update the docs rather than just deleting this test).",
        )

    def test_handwritten_flow(self):
        """Handwritten work is pending until reviewed; self-graded work records
        at once.
        """
        f = os.path.join(self.tmp.name, "scan.png")
        with open(f, "w") as fh:
            fh.write("x")
        q = self.lib.questions["trace.exam"]

        self.assertEqual(
            attempt(q, self.lib, self.store, ScriptIO([f])), "pending"
        )
        self.assertFalse(mastered(self.store, self.lib, q.id))

        self.store.resolve_pending(q.id, True)

        self.assertTrue(mastered(self.store, self.lib, q.id))

        s = self.lib.questions["trace.loop"]
        self.assertEqual(
            attempt(s, self.lib, self.store, ScriptIO([f, "y"])), "correct"
        )

    def _mc_lib(self):
        """Build a library with one standalone mc question, no
        prerequisites.
        """
        lib = Library()
        q = parse_question(
            "---\nid: q1\ntype: mc\nchoices:\n  - a\n  - b\n"
            "answer: b\n---\nwhich?"
        )
        lib.questions[q.id] = q

        return lib

    def test_gui_subcommand_dispatches_to_gui_main(self):
        """``pblearn gui`` forwards --home (and --debug) to the GUI's
        own main(), bypassing Store/Library construction entirely --
        pblearn.cli._load_gui_main is monkeypatched so this never
        actually imports pywebview or opens a window.
        """
        calls = []

        def fake_load_gui_main():
            """Return a fake gui_main that records its argv."""

            def fake_gui_main(argv):
                """Record the forwarded argv and succeed."""
                calls.append(argv)
                return 0

            return fake_gui_main

        original = pblearn.cli._load_gui_main
        pblearn.cli._load_gui_main = fake_load_gui_main
        self.addCleanup(
            lambda: setattr(pblearn.cli, "_load_gui_main", original)
        )

        code, _ = self._cli("gui", "--debug")

        self.assertEqual(code, 0)
        self.assertEqual(calls, [["--home", self.tmp.name, "--debug"]])

    def test_gui_subcommand_reports_missing_pywebview_cleanly(self):
        """A missing pywebview install is a clean error, not a
        traceback.
        """

        def fake_load_gui_main():
            """Simulate pywebview not being installed."""
            raise ImportError("No module named 'webview'")

        original = pblearn.cli._load_gui_main
        pblearn.cli._load_gui_main = fake_load_gui_main
        self.addCleanup(
            lambda: setattr(pblearn.cli, "_load_gui_main", original)
        )

        code, out = self._cli("gui")

        self.assertEqual(code, 1)
        self.assertIn("pywebview", out)

    def test_gui_bridge_empty_without_goals(self):
        """With no goals, get_current/get_plan report nothing to do."""
        api = Api(self.lib, self.store)

        self.assertIsNone(api.get_current())
        self.assertEqual(api.get_plan(), [])

    def test_gui_bridge_mc_question_payload_pairs_letters(self):
        """An mc question's payload pairs each choice with a letter and
        never includes the answer key.
        """
        self.store.data["goals"] = ["q1"]
        api = Api(self._mc_lib(), self.store)

        payload = api.get_current()

        self.assertEqual(
            payload["choices"],
            [{"letter": "a", "text": "a"}, {"letter": "b", "text": "b"}],
        )
        self.assertNotIn("answer", payload)

    def test_gui_bridge_code_question_payload_excludes_answer_key(self):
        """A code question's payload has starter code but no answer key."""
        self.store.data["goals"] = ["py.print"]
        api = Api(self.lib, self.store)

        payload = api.get_current()

        self.assertIn("# your code here", payload["starter"])
        self.assertNotIn("blocks", payload)
        self.assertNotIn("expected", payload)

    def test_gui_bridge_payload_reports_language(self):
        """A code question's payload carries its language -- "python"
        for every question written before this field existed, the
        question's own value otherwise -- so the frontend can show a
        non-Python label without inferring it from anything else.
        """
        self.store.data["goals"] = ["py.print"]
        api = Api(self.lib, self.store)
        self.assertEqual(api.get_current()["language"], "python")

        self.store.data["goals"] = ["java.hello"]
        api = Api(self.lib, self.store)
        self.assertEqual(api.get_current()["language"], "java")

    def test_gui_bridge_submit_java_question(self):
        """A real bundled Java question is graded correctly through
        Api.submit(), the response coming straight from the browser's
        editor contents (a plain string, no work file involved on
        this path).
        """
        self.store.data["goals"] = ["java.hello"]
        api = Api(self.lib, self.store)

        result = api.submit(
            "java.hello",
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            '        System.out.println("Hello, world!");\n'
            "    }\n"
            "}\n",
        )

        self.assertTrue(result["correct"])
        self.assertEqual(self.store.streak("java.hello"), 1)

    def test_gui_bridge_submit_java_unavailable_jdk_records_nothing(self):
        """A missing JDK (simulated, so this doesn't depend on
        whether a real JDK happens to be installed) is reported in
        the response without ever calling store.record -- an
        environment problem must not affect mastery/struggling state.
        """
        from unittest import mock

        from pblearn import grading
        from pblearn.gui import bridge

        self.store.data["goals"] = ["java.hello"]
        api = Api(self.lib, self.store)

        # _GRADERS["code"] is bound to grading.grade_code once at
        # import time, so patching grading.grade_code itself wouldn't
        # reach it -- patch the dict entry submit() actually uses.
        with mock.patch.dict(
            bridge._GRADERS,
            {
                "code": mock.Mock(
                    side_effect=grading.GradingUnavailableError("no JDK")
                )
            },
        ):
            result = api.submit("java.hello", "public class Main {}")

        self.assertFalse(result["correct"])
        self.assertIn("no JDK", result["feedback"])
        self.assertEqual(self.store.attempts("java.hello"), [])

    def test_gui_bridge_submit_math_expr_end_to_end(self):
        """submit() dispatches math_expr through the generic
        _GRADERS[qtype] path (unlike code_handwritten, which has its
        own branch) straight to grade_math_expr.
        """
        self.store.data["goals"] = ["q1"]
        api = Api(self._math_expr_lib(), self.store)

        result = api.submit("q1", "2*(x + 2)")

        self.assertTrue(result["correct"])
        self.assertEqual(self.store.streak("q1"), 1)

    def test_gui_bridge_submit_math_expr_unavailable_sympy_records_nothing(
        self,
    ):
        """A resolved interpreter with no sympy installed (simulated)
        is reported without ever calling store.record -- same
        non-recording shape as a missing JDK.
        """
        from unittest import mock

        from pblearn import grading
        from pblearn.gui import bridge

        self.store.data["goals"] = ["q1"]
        api = Api(self._math_expr_lib(), self.store)

        # _GRADERS["math_expr"] is bound to grading.grade_math_expr
        # once at import time, so patching grading.grade_math_expr
        # itself wouldn't reach it -- patch the dict entry submit()
        # actually uses, same as the Java-equivalent test above.
        with mock.patch.dict(
            bridge._GRADERS,
            {
                "math_expr": mock.Mock(
                    side_effect=grading.GradingUnavailableError("no sympy")
                )
            },
        ):
            result = api.submit("q1", "2*(x + 2)")

        self.assertFalse(result["correct"])
        self.assertIn("no sympy", result["feedback"])
        self.assertEqual(self.store.attempts("q1"), [])

    def test_gui_bridge_code_handwritten_ids_payload_and_submit(self):
        """With py.print's id in lib.code_handwritten_ids, its
        payload reports "code_handwritten" and drops "starter"
        (mirroring a genuine code_handwritten question's payload),
        and submit() routes it through the handwritten similarity
        check instead of grading the response directly.
        """
        self.store.data["goals"] = ["py.print"]
        self.lib.code_handwritten_ids = {"py.print"}
        api = Api(self.lib, self.store)

        payload = api.get_current()

        self.assertEqual(payload["type"], "code_handwritten")
        self.assertNotIn("starter", payload)

        result = api.submit("py.print", "print('Hello, world!')")

        self.assertFalse(result["correct"])
        self.assertIn("Upload your handwritten code", result["feedback"])
        self.assertEqual(self.store.attempts("py.print"), [])

        api.handwritten_originals["py.print"] = "print('Hello, world!')"
        result = api.submit("py.print", "print('Hello, world!')")

        self.assertTrue(result["correct"])
        self.assertEqual(len(self.store.attempts("py.print")), 1)

    def test_gui_bridge_incorrect_then_correct_keeps_same_question(self):
        """A wrong mc submission leaves get_current() on the same
        question; two right ones afterward master it (default mastery
        is 2 consecutive correct, and the incorrect one doesn't count).
        """
        self.store.data["goals"] = ["q1"]
        api = Api(self._mc_lib(), self.store)

        wrong = api.submit("q1", "a")
        self.assertFalse(wrong["correct"])
        self.assertEqual(api.get_current()["id"], "q1")

        api.submit("q1", "b")
        right = api.submit("q1", "b")
        self.assertTrue(right["correct"])
        self.assertTrue(right["mastered"])

    def test_gui_bridge_submit_advance_true_with_a_cold_sibling_available(
        self,
    ):
        """A correct-but-not-yet-mastered answer reports advance=True
        when an untouched pool sibling is available to switch to --
        the Question pane should fetch a new question, not retry.
        """
        lib = self._pool_lib()
        store = Store(self.tmp.name)
        store.data["goals"] = ["2 of output"]
        api = Api(lib, store)

        result = api.submit("p1", "x")

        self.assertTrue(result["correct"])
        self.assertFalse(result["mastered"])
        self.assertTrue(result["advance"])

    def test_gui_bridge_submit_advance_false_with_no_sibling_available(
        self,
    ):
        """A correct-but-not-yet-mastered answer reports advance=False
        when there's no sibling to switch to -- the Question pane
        should stay on the same question ("Try again").
        """
        self.store.data["goals"] = ["q1"]
        api = Api(self._mc_lib(), self.store)

        result = api.submit("q1", "b")

        self.assertTrue(result["correct"])
        self.assertFalse(result["mastered"])
        self.assertFalse(result["advance"])

    def test_gui_bridge_submit_incorrect_after_practice_mode_mastery(self):
        """Under practice_mode, re-submitting a wrong answer to an
        already-permanently-mastered question (session.mastered()'s
        "any attempt ever correct" rule) still reports correct=False
        and advance=False for *this* attempt, even though mastered
        stays True -- the bug behind a GUI screenshot showing
        "Correct! Mastered ...!" for a wrong resubmission, since the
        frontend's own verdict text used to check result.mastered
        before result.correct.
        """
        lib = self._mc_lib()
        lib.practice_mode = True
        self.store.data["goals"] = ["q1"]
        api = Api(lib, self.store)

        right = api.submit("q1", "b")
        self.assertTrue(right["correct"])
        self.assertTrue(right["mastered"])

        wrong = api.submit("q1", "a")

        self.assertFalse(wrong["correct"])
        self.assertTrue(wrong["mastered"])
        self.assertFalse(wrong["advance"])

    def test_gui_bridge_handwritten_submit_is_rejected(self):
        """submit() rejects a handwritten question before recording
        anything, with feedback pointing at the CLI.
        """
        api = Api(self.lib, self.store)
        q = self.lib.questions["trace.exam"]

        result = api.submit(q.id, "irrelevant")

        self.assertFalse(result["correct"])
        self.assertIn("pblearn practice", result["feedback"])
        self.assertEqual(self.store.attempts(q.id), [])

    def test_gui_bridge_get_plan_excludes_pool_pseudo_node(self):
        """get_plan() never lists a goal pool's own concept pseudo-node,
        only the real questions chosen to fill it.
        """
        self.store.data["goals"] = ["2 of output"]
        api = Api(self._pool_lib(), self.store)

        ids = [r["id"] for r in api.get_plan()]

        self.assertNotIn("output", ids)
        self.assertEqual(set(ids), {"p1", "p2"})

    def test_gui_bridge_full_practice_loop(self):
        """get_current/submit walk a real goal end to end, matching
        mastered() at every step and finishing with nothing left to do.
        """
        self.store.data["goals"] = ["py.types"]
        api = Api(self.lib, self.store)

        responses = {
            "py.print": "print('Hello, world!')",
            "py.print2": "print('Hello')\nprint('world')",
            "py.print3": "print(2026)",
            "py.variables": "width = 6\nheight = 7\nprint(width * height)",
            "py.types": "b",
        }

        seen = []
        for _ in range(10):
            q = api.get_current()
            if q is None:
                break

            seen.append(q["id"])
            result = api.submit(q["id"], responses[q["id"]])
            self.assertTrue(result["correct"])
            self.assertEqual(
                result["mastered"], mastered(self.store, self.lib, q["id"])
            )

            if not result["mastered"]:
                # mastery needs more than one correct attempt here
                result = api.submit(q["id"], responses[q["id"]])
                self.assertTrue(result["mastered"])

        self.assertIsNone(api.get_current())
        self.assertIn("py.print", seen)
        self.assertIn("py.variables", seen)
        self.assertEqual(seen[-1], "py.types")

    def _code_handwritten_lib(self):
        """Build a library with one standalone code_handwritten
        question, no prerequisites.
        """
        lib = Library()
        q = parse_question(
            "---\nid: ch1\ntype: code_handwritten\n---\n"
            "Print the number 4.\n\n"
            "```expected\n4\n```\n"
        )
        lib.questions[q.id] = q

        return lib

    def test_gui_bridge_code_handwritten_similarity_constant(self):
        """The compiled-in default minimum similarity is 0% -- the
        gate exists but doesn't reject anything unless a teacher
        configures ``ocr.min_similarity`` back up.
        """
        self.assertEqual(DEFAULT_MIN_SIMILARITY, 0)

    def test_gui_bridge_code_handwritten_blocks_without_upload(self):
        """submit() rejects a code_handwritten response before any
        upload has happened, recording nothing.
        """
        self.store.data["goals"] = ["ch1"]
        api = Api(self._code_handwritten_lib(), self.store)

        result = api.submit("ch1", "print(4)")

        self.assertFalse(result["correct"])
        self.assertIn("Upload your handwritten code", result["feedback"])
        self.assertEqual(self.store.attempts("ch1"), [])

    def test_gui_bridge_code_handwritten_blocks_dissimilar_edit(self):
        """An edit that drifts too far from the uploaded handwritten
        text is rejected before grading, recording nothing, once a
        teacher configures a non-zero ``min_similarity`` (0 is the
        new default, which never rejects on its own -- see
        ``test_gui_bridge_code_handwritten_similarity_constant``).
        """
        self.store.data["goals"] = ["ch1"]
        api = Api(self._code_handwritten_lib(), self.store)
        api._lib.min_similarity = 80
        api.handwritten_originals["ch1"] = "x = 1"

        result = api.submit("ch1", "print(4)")  # unrelated to "x = 1"

        self.assertFalse(result["correct"])
        self.assertIn("similar", result["feedback"])
        self.assertEqual(self.store.attempts("ch1"), [])

    def test_gui_bridge_code_handwritten_allows_minor_ocr_fixes(self):
        """Small edits (fixing an OCR misread) stay within a
        configured similarity threshold and get graded normally.
        """
        self.store.data["goals"] = ["ch1"]
        api = Api(self._code_handwritten_lib(), self.store)
        api._lib.min_similarity = 80
        api.handwritten_originals["ch1"] = "pr1nt(4)"  # OCR: i -> 1

        result = api.submit("ch1", "print(4)")

        self.assertTrue(result["correct"])
        self.assertEqual(len(self.store.attempts("ch1")), 1)

    def test_gui_bridge_code_handwritten_grades_when_similar_enough(self):
        """An exact match is graded normally and recorded, even
        against a configured similarity threshold.
        """
        self.store.data["goals"] = ["ch1"]
        api = Api(self._code_handwritten_lib(), self.store)
        api._lib.min_similarity = 80
        api.handwritten_originals["ch1"] = "print(4)"

        result = api.submit("ch1", "print(4)")

        self.assertTrue(result["correct"])
        self.assertEqual(len(self.store.attempts("ch1")), 1)

    def test_gui_bridge_code_handwritten_default_allows_blank_rewrite(self):
        """With the new default (min_similarity=0), a completely
        rewritten answer -- the project owner's own motivating case,
        since real OCR often reads neat handwriting poorly -- is
        graded normally rather than rejected.
        """
        self.store.data["goals"] = ["ch1"]
        api = Api(self._code_handwritten_lib(), self.store)
        api.handwritten_originals["ch1"] = "garbled ocr nonsense #!@"

        result = api.submit("ch1", "print(4)")

        self.assertTrue(result["correct"])
        self.assertEqual(len(self.store.attempts("ch1")), 1)

    def test_gui_bridge_upload_code_handwritten_blank_ocr_result(self):
        """upload_code_handwritten raises OcrError, rather than
        silently returning empty text, when OCR reads nothing at all
        from the photo (PaddleOCR returns an empty result rather than
        raising for one it can't make out -- a real upload reproduced
        exactly this: the editor went blank with no error shown at
        all). Also confirms the blank result is never stashed as the
        handwritten original -- that would make a later real edit's
        similarity check compare against nothing, rejecting it at 0%
        regardless of how faithful it is.
        """
        from unittest import mock

        class _FakeWindow:
            """Returns a fixed photo path instead of a real dialog."""

            def create_file_dialog(self, **kwargs):
                return ["/fake/photo.png"]

        self.store.data["goals"] = ["ch1"]
        api = Api(self._code_handwritten_lib(), self.store)
        api._window = _FakeWindow()

        with mock.patch("pblearn.gui.bridge.ocr_image", return_value="   \n  "):
            with self.assertRaises(OcrError) as ctx:
                api.upload_code_handwritten("ch1")

        self.assertIn("Couldn't read any text", str(ctx.exception))
        self.assertNotIn("ch1", api.handwritten_originals)

    def _handwritten_code_image(self, text):
        """Save a synthetic "handwritten" photo of ``text`` and return
        its path, for exercising the real OCR pipeline in a test.
        """
        from PIL import Image, ImageDraw, ImageFont

        path = os.path.join(self.tmp.name, "scan.png")
        img = Image.new("RGB", (500, 90), color="white")
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=40)
        draw.text((10, 20), text, fill="black", font=font)
        img.save(path)

        return path

    def test_session_code_handwritten_ocrs_edits_and_grades(self):
        """attempt() on a code_handwritten question OCRs the photo,
        lets the student edit the work file, and grades the edit for
        real once it stays close enough to the original -- twice,
        since the default mastery is 2 consecutive correct attempts.
        """
        lib = self._code_handwritten_lib()

        for _ in range(2):
            src = self._handwritten_code_image("print(4)")
            result = attempt(
                lib.questions["ch1"],
                lib,
                self.store,
                ScriptIO([src], code="print(4)"),
            )
            self.assertEqual(result, "correct")

        self.assertTrue(mastered(self.store, lib, "ch1"))

    def test_session_code_handwritten_blocks_dissimilar_edit(self):
        """A final edit unrelated to the handwritten photo is blocked
        before grading, recording nothing, once a teacher configures
        a non-zero ``min_similarity`` (0 is the new default).
        """
        lib = self._code_handwritten_lib()
        lib.min_similarity = 80
        src = self._handwritten_code_image("x = 1")

        result = attempt(
            lib.questions["ch1"],
            lib,
            self.store,
            ScriptIO([src], code="print(4)"),
        )

        self.assertEqual(result, "none")
        self.assertEqual(self.store.attempts("ch1"), [])

    def test_session_code_handwritten_missing_file(self):
        """A nonexistent image path records nothing, same as a plain
        handwritten question's missing-file case.
        """
        lib = self._code_handwritten_lib()

        result = attempt(
            lib.questions["ch1"],
            lib,
            self.store,
            ScriptIO([os.path.join(self.tmp.name, "nope.png")]),
        )

        self.assertEqual(result, "none")
        self.assertEqual(self.store.attempts("ch1"), [])

    def test_session_code_handwritten_blank_ocr_result(self):
        """A photo OCR reads nothing at all from (PaddleOCR returns
        an empty result rather than raising -- a real photo reproduced
        this directly: too blurry/oddly angled to make out) is
        reported clearly and records nothing, instead of silently
        writing an empty work file and leaving the student to
        discover it's blank themselves.
        """
        from unittest import mock

        lib = self._code_handwritten_lib()

        with tempfile.TemporaryDirectory() as scratch:
            photo = os.path.join(scratch, "photo.png")
            with open(photo, "w") as f:
                f.write("placeholder")

            with mock.patch(
                "pblearn.gui.ocr.ocr_image", return_value="   \n  "
            ):
                io = ScriptIO([photo])
                result = attempt(lib.questions["ch1"], lib, self.store, io)

        self.assertEqual(result, "none")
        self.assertEqual(self.store.attempts("ch1"), [])
        self.assertIn("Couldn't read any text", "\n".join(io.out))

    def test_session_code_handwritten_ids_routes_a_code_question_through_ocr(
        self,
    ):
        """With its id in lib.code_handwritten_ids, attempt() routes
        a plain "code" question through the same OCR/photo flow a
        genuine code_handwritten question uses, rather than opening
        $EDITOR on a work file.
        """
        lib = self._code_handwritten_lib()
        lib.questions["ch1"].type = "code"  # now a plain code question
        lib.code_handwritten_ids = {"ch1"}
        src = self._handwritten_code_image("print(4)")

        result = attempt(
            lib.questions["ch1"],
            lib,
            self.store,
            ScriptIO([src], code="print(4)"),
        )

        self.assertEqual(result, "correct")

    def test_gui_bridge_get_plan_pool_field(self):
        """A pooled question's row carries the CLI's own pool note; a
        non-pooled question's row carries None.
        """
        self.store.data["goals"] = ["exam"]
        api = Api(self._pool_lib(), self.store)

        rows = {r["id"]: r for r in api.get_plan()}

        self.assertIn("2 of 3 in 'output'", rows["p1"]["pool"])
        self.assertIsNone(rows["exam"]["pool"])

    def test_gui_bridge_get_plan_tree_empty_without_goals(self):
        """With no goals, get_plan_tree() has no roots."""
        api = Api(self.lib, self.store)

        self.assertEqual(api.get_plan_tree(), {"roots": []})

    def test_gui_bridge_get_plan_tree_shape_and_selectable_boundary(self):
        """The deepest (currently-practiced) concept's questions are
        selectable; a shallower concept nearer the goal is shown but
        not selectable yet.
        """
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)

        tree = api.get_plan_tree()

        self.assertEqual(len(tree["roots"]), 1)
        functions = tree["roots"][0]
        self.assertEqual(functions["name"], "functions")
        self.assertEqual(functions["depth"], 0)
        self.assertFalse(functions["questions"][0]["selectable"])

        def find(node, name):
            """Depth-first search for a concept node by name."""
            if node["name"] == name:
                return node
            for child in node.get("children", []):
                found = find(child, name)
                if found:
                    return found
            return None

        output = find(functions, "output")
        self.assertIsNotNone(output)
        ids = {q["id"]: q for q in output["questions"]}
        self.assertTrue(ids["py.print"]["current"])
        self.assertTrue(ids["py.print"]["selectable"])
        self.assertTrue(ids["py.print2"]["selectable"])
        self.assertTrue(output["poolable"])
        self.assertFalse(functions["poolable"])

        # total only counts the 2 providers chosen into the plan by
        # default; max_providers is the true ceiling of 3 loaded.
        self.assertEqual(output["total"], 2)
        self.assertEqual(output["max_providers"], 3)

    def test_gui_bridge_get_plan_tree_inverted_roots_at_foundational_concept(
        self,
    ):
        """inverted=True draws the mirror image: roots become the
        most foundational concepts (no prerequisites of their own),
        and a node's children become its dependents instead of its
        prerequisites.
        """
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)

        tree = api.get_plan_tree()
        self.assertEqual([r["name"] for r in tree["roots"]], ["functions"])

        inverted = api.get_plan_tree(inverted=True)
        self.assertEqual([r["name"] for r in inverted["roots"]], ["output"])

        output = inverted["roots"][0]
        self.assertEqual([c["name"] for c in output["children"]], ["variables"])

    def test_gui_bridge_get_plan_tree_inverted_dedups_a_shared_foundation(
        self,
    ):
        """A foundational concept feeding more than one downstream
        branch is built in full once and shown as a duplicate marker
        everywhere else it's reached, the same convention a
        goal-side diamond already gets.
        """
        lib = Library()
        specs = [
            ("c1", "teaches: c\nrequires: x, y\n"),
            ("p1", "teaches: x\n"),
            ("p2", "teaches: y\n"),
        ]
        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        store = Store(self.tmp.name)
        store.data["goals"] = ["c1"]
        api = Api(lib, store)

        tree = api.get_plan_tree(inverted=True)

        names = [r["name"] for r in tree["roots"]]
        self.assertEqual(sorted(names), ["x", "y"])

        first, second = tree["roots"]
        self.assertEqual(first["children"][0]["name"], "c")
        self.assertNotIn("duplicate", first["children"][0])
        self.assertEqual(
            second["children"][0], {"name": "c", "duplicate": True}
        )

    def test_gui_bridge_get_plan_tree_inverted_keeps_the_same_node_fields(
        self,
    ):
        """Inverting the tree only reorganizes it -- a concept's own
        done/total/depth/poolable/max_providers, and each of its
        questions' mark/current/selectable, are identical either way.
        """
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)

        def find(tree, name):
            """Depth-first search for a concept node by name."""
            for root in tree["roots"]:
                stack = [root]
                while stack:
                    node = stack.pop()
                    if node["name"] == name:
                        return node
                    stack.extend(node.get("children", []))
            return None

        goal_rooted = find(api.get_plan_tree(), "output")
        foundation_rooted = find(api.get_plan_tree(inverted=True), "output")

        for key in ("done", "total", "depth", "poolable", "max_providers"):
            self.assertEqual(goal_rooted[key], foundation_rooted[key])

        goal_ids = {q["id"]: q for q in goal_rooted["questions"]}
        foundation_ids = {q["id"]: q for q in foundation_rooted["questions"]}
        for qid in goal_ids:
            for key in ("mark", "current", "selectable"):
                self.assertEqual(goal_ids[qid][key], foundation_ids[qid][key])

    def test_gui_bridge_get_plan_tree_current_qid_overrides_next_question(
        self,
    ):
        """current_qid anchors the "current" marker to whatever's
        actually on screen, not next_question()'s own pick --
        clicking a pool sibling doesn't record an attempt, so
        next_question() wouldn't move on its own.
        """
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)

        def find_output(tree):
            """Depth-first search for the "output" concept node."""
            for node in tree["roots"]:
                stack = [node]
                while stack:
                    n = stack.pop()
                    if n["name"] == "output":
                        return n
                    stack.extend(n.get("children", []))
            return None

        default_ids = {
            q["id"]: q for q in find_output(api.get_plan_tree())["questions"]
        }
        self.assertTrue(default_ids["py.print"]["current"])
        self.assertFalse(default_ids["py.print2"]["current"])

        overridden_ids = {
            q["id"]: q
            for q in find_output(api.get_plan_tree(current_qid="py.print2"))[
                "questions"
            ]
        }
        self.assertFalse(overridden_ids["py.print"]["current"])
        self.assertTrue(overridden_ids["py.print2"]["current"])

    def test_gui_bridge_get_plan_tree_selectable_tracks_progress_not_display(
        self,
    ):
        """Mastering the last question in a concept unlocks the next
        (shallower) one immediately, even while current_qid still
        points at the just-finished, now-fully-mastered question --
        selectable must track next_question()'s own pick (overall
        progress), not whatever's still displayed, or the newly
        unlocked concept would stay greyed out until the student
        happened to navigate away.
        """
        self.store.data["goals"] = ["trace.exam"]
        self.store.record("py.print", "correct")
        self.store.record("py.print", "correct")
        self.store.record("py.print2", "correct")
        self.store.record("py.print2", "correct")
        api = Api(self.lib, self.store)

        def find(tree, name):
            """Depth-first search for a concept node by name."""
            for node in tree["roots"]:
                stack = [node]
                while stack:
                    n = stack.pop()
                    if n["name"] == name:
                        return n
                    stack.extend(n.get("children", []))
            return None

        # as if "Next question" hasn't been clicked yet -- the
        # just-mastered py.print2 is still what's on screen
        tree = api.get_plan_tree(current_qid="py.print2")

        variables = find(tree, "variables")
        self.assertTrue(variables["questions"][0]["selectable"])

    def test_gui_bridge_get_plan_tree_mastered_question_stays_selectable(
        self,
    ):
        """A question that's already mastered stays selectable for
        review even after a different, deeper prerequisite regresses
        and drops the "next" pick back below it -- mastery is never
        revoked just because something else regressed, so a mastered
        mark and a locked row would otherwise visibly contradict each
        other.
        """
        self.store.data["goals"] = ["trace.exam"]
        self.store.record("py.print", "correct")
        self.store.record("py.print", "correct")
        self.store.record("py.print2", "correct")
        self.store.record("py.print2", "correct")
        self.store.record("py.variables", "correct")
        self.store.record("py.variables", "correct")
        api = Api(self.lib, self.store)

        def find(tree, name):
            """Depth-first search for a concept node by name."""
            for node in tree["roots"]:
                stack = [node]
                while stack:
                    n = stack.pop()
                    if n["name"] == name:
                        return n
                    stack.extend(n.get("children", []))
            return None

        # revisit py.print (already mastered) and get it wrong,
        # un-mastering it -- next_question() falls back to depth 5
        self.store.record("py.print", "incorrect")

        tree = api.get_plan_tree(current_qid="py.print")

        variables = find(tree, "variables")
        self.assertEqual(variables["questions"][0]["mark"], "✓")
        self.assertTrue(variables["questions"][0]["selectable"])

    def test_gui_bridge_get_plan_tree_dedupes_shared_concept(self):
        """A concept reached from two different goal roots is
        emitted once in full, then again only as a lightweight
        duplicate marker -- mirrors render_concept_summary's own
        "shown above" dedup, without a graph.py text-renderer in
        between.
        """
        lib = Library()
        specs = [
            ("q1", "teaches: A\nrequires: q3\n"),
            ("q2", "teaches: B\nrequires: q3\n"),
            ("q3", "teaches: C\n"),
        ]
        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        store = Store(self.tmp.name)
        store.data["goals"] = ["q1", "q2"]
        api = Api(lib, store)

        tree = api.get_plan_tree()

        names = [r["name"] for r in tree["roots"]]
        self.assertEqual(names, ["A", "B"])

        first_child = tree["roots"][0]["children"][0]
        second_child = tree["roots"][1]["children"][0]
        self.assertEqual(first_child["name"], "C")
        self.assertNotIn("duplicate", first_child)
        self.assertEqual(second_child, {"name": "C", "duplicate": True})

    def test_gui_bridge_get_question_matches_get_current_payload(self):
        """get_question(qid) returns the same payload shape
        get_current() would for that id, with no answer-key leakage.
        """
        self.store.data["goals"] = ["py.print"]
        api = Api(self.lib, self.store)

        current = api.get_current()
        direct = api.get_question("py.print")

        self.assertEqual(direct, current)
        self.assertNotIn("blocks", direct)

    def test_ocr_image_rejects_non_image_extension(self):
        """ocr_image refuses anything that isn't a .jpg/.jpeg/.png,
        before even trying to read it.
        """
        with self.assertRaises(OcrError) as ctx:
            ocr_image("/tmp/whatever.pdf")

        self.assertIn("JPEG or PNG", str(ctx.exception))

    def test_ocr_image_reads_real_text(self):
        """A real PaddleOCR pass on a generated image recovers
        legible printed text.
        """
        from PIL import Image, ImageDraw, ImageFont

        path = os.path.join(self.tmp.name, "code.png")
        img = Image.new("RGB", (400, 100), color="white")
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=48)
        draw.text((10, 20), "PRINT 4", fill="black", font=font)
        img.save(path)

        text = ocr_image(path)

        self.assertIn("PRINT", text.upper())

    def test_downscaled_path_leaves_small_images_unchanged(self):
        """An image already within _MAX_LONG_SIDE is returned as-is --
        no temp file written, nothing to clean up.
        """
        from PIL import Image

        from pblearn.gui.ocr import _downscaled_path

        path = os.path.join(self.tmp.name, "small.png")
        Image.new("RGB", (400, 100), color="white").save(path)

        self.assertEqual(_downscaled_path(path), path)

    def test_downscaled_path_shrinks_oversized_images(self):
        """An image whose long side exceeds _MAX_LONG_SIDE comes back
        as a different path, downscaled to fit it -- confirmed
        directly (wiki/decisions/ocr-package-investigation.md's
        "Round 3") that PaddleOCR's own internal auto-resize past
        this same threshold produces measurably worse recognized text
        than doing it ourselves first.
        """
        from PIL import Image

        from pblearn.gui.ocr import _MAX_LONG_SIDE, _downscaled_path

        path = os.path.join(self.tmp.name, "huge.png")
        Image.new("RGB", (5000, 3000), color="white").save(path)

        resized_path = _downscaled_path(path)
        try:
            self.assertNotEqual(resized_path, path)
            with Image.open(resized_path) as resized:
                self.assertEqual(max(resized.size), _MAX_LONG_SIDE)
                self.assertEqual(
                    resized.size, (_MAX_LONG_SIDE, int(_MAX_LONG_SIDE * 3 / 5))
                )
        finally:
            os.remove(resized_path)

    def test_ocr_image_cleans_up_its_own_resized_temp_file(self):
        """ocr_image() itself doesn't leak the temp file
        _downscaled_path() creates for an oversized photo -- real OCR
        still runs against the downscaled copy, not the original.
        """
        from PIL import Image, ImageDraw, ImageFont

        path = os.path.join(self.tmp.name, "huge_code.png")
        img = Image.new("RGB", (4500, 1200), color="white")
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=200)
        draw.text((40, 400), "PRINT 4", fill="black", font=font)
        img.save(path)

        before = set(os.listdir(tempfile.gettempdir()))
        text = ocr_image(path)
        after = set(os.listdir(tempfile.gettempdir()))

        self.assertIn("PRINT", text.upper())
        self.assertEqual(before, after)

    def test_gui_bridge_get_goals(self):
        """get_goals() reflects store.goals exactly."""
        self.store.data["goals"] = ["py.print", "py.types"]
        api = Api(self.lib, self.store)

        self.assertEqual(api.get_goals(), ["py.print", "py.types"])

    def test_gui_bridge_add_goal_valid_plain_name(self):
        """A valid plain goal name is accepted and persisted."""
        api = Api(self.lib, self.store)

        result = api.add_goal("py.print")

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(self.store.goals, ["py.print"])
        self.assertEqual(Store(self.tmp.name).goals, ["py.print"])

    def test_gui_bridge_add_goal_invalid_name(self):
        """An unresolvable goal name is rejected, recording nothing."""
        api = Api(self.lib, self.store)

        result = api.add_goal("nope.nothing")

        self.assertFalse(result["ok"])
        self.assertIn("unknown", result["error"])
        self.assertEqual(self.store.goals, [])

    def test_gui_bridge_add_goal_pool_requirement(self):
        """A valid "N of name" pool goal is accepted."""
        api = Api(self._pool_lib(), self.store)

        result = api.add_goal("2 of output")

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(self.store.goals, ["2 of output"])

    def test_gui_bridge_add_goal_pool_too_large(self):
        """A pool goal asking for more providers than exist is
        rejected.
        """
        api = Api(self._pool_lib(), self.store)

        result = api.add_goal("5 of output")

        self.assertFalse(result["ok"])
        self.assertIn("only 3 available", result["error"])
        self.assertEqual(self.store.goals, [])

    def test_gui_bridge_add_goal_duplicate_is_noop(self):
        """Re-adding an existing goal doesn't duplicate it."""
        api = Api(self.lib, self.store)
        api.add_goal("py.print")

        result = api.add_goal("py.print")

        self.assertTrue(result["ok"])
        self.assertEqual(self.store.goals, ["py.print"])

    def test_gui_bridge_remove_goal(self):
        """remove_goal drops the named goal; removing a missing one
        is a harmless no-op, matching the CLI.
        """
        self.store.data["goals"] = ["py.print", "py.types"]
        api = Api(self.lib, self.store)

        api.remove_goal("py.print")
        self.assertEqual(self.store.goals, ["py.types"])

        result = api.remove_goal("nonexistent")
        self.assertEqual(result, {"ok": True})
        self.assertEqual(self.store.goals, ["py.types"])

    def test_gui_bridge_get_plans(self):
        """get_plans() reflects store.plans/active correctly."""
        self.store.save_plan("alpha", ["py.print"])
        self.store.new_plan("beta", ["py.types"])
        api = Api(self.lib, self.store)

        self.assertEqual(
            api.get_plans(),
            [
                {"name": "alpha", "goals": ["py.print"], "active": False},
                {"name": "beta", "goals": ["py.types"], "active": True},
            ],
        )

    def test_gui_bridge_new_plan_starts_empty_and_active(self):
        """new_plan always starts with no goals and makes itself
        active, clearing whatever current goals existed -- distinct
        from save_plan, which persists them.
        """
        self.store.new_plan("old", ["py.print"])  # active, has goals
        api = Api(self.lib, self.store)

        result = api.new_plan("fresh")

        self.assertEqual(
            result, {"ok": True, "error": None, "needs_force": False}
        )
        reopened = Store(self.tmp.name)
        self.assertEqual(reopened.active, "fresh")
        self.assertEqual(reopened.plans["fresh"], [])
        self.assertEqual(reopened.goals, [])

    def test_gui_bridge_new_plan_existing_name_needs_force(self):
        """new_plan refuses to overwrite any existing plan name --
        even the active one -- without force; retrying with it
        succeeds.
        """
        self.store.new_plan("mine", ["py.print"])  # active
        api = Api(self.lib, self.store)

        blocked = api.new_plan("mine")
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["needs_force"])
        self.assertEqual(Store(self.tmp.name).plans["mine"], ["py.print"])

        allowed = api.new_plan("mine", force=True)
        self.assertTrue(allowed["ok"])
        self.assertEqual(Store(self.tmp.name).plans["mine"], [])

    def test_gui_bridge_new_plan_blocks_unsaved_goals(self):
        """Starting a new plan while current goals are unsaved, with
        no active plan at all, is blocked without force, and succeeds
        with it.
        """
        self.store.data["goals"] = ["py.print"]  # unsaved, no active plan
        api = Api(self.lib, self.store)

        blocked = api.new_plan("fresh")
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["needs_force"])

        allowed = api.new_plan("fresh", force=True)
        self.assertTrue(allowed["ok"])
        self.assertEqual(Store(self.tmp.name).goals, [])

    def test_gui_bridge_save_plan_fresh_name(self):
        """Saving a brand-new plan name works without force."""
        self.store.data["goals"] = ["py.print"]
        api = Api(self.lib, self.store)

        result = api.save_plan("mine")

        self.assertEqual(
            result, {"ok": True, "error": None, "needs_force": False}
        )
        self.assertEqual(Store(self.tmp.name).plans["mine"], ["py.print"])

    def test_gui_bridge_save_plan_over_active_needs_no_force(self):
        """Saving over the currently active plan is just an update,
        no force required -- matching cli.py's own ``save`` rule.
        """
        self.store.new_plan("mine", ["py.print"])  # active
        self.store.data["goals"] = ["py.types"]
        api = Api(self.lib, self.store)

        result = api.save_plan("mine")

        self.assertTrue(result["ok"])
        self.assertEqual(Store(self.tmp.name).plans["mine"], ["py.types"])

    def test_gui_bridge_save_plan_over_other_needs_force(self):
        """Saving over a different existing plan needs force; retrying
        with it succeeds.
        """
        self.store.save_plan("a", ["py.print"])  # not active
        self.store.new_plan("b", ["py.types"])  # active
        self.store.data["goals"] = ["py.variables"]
        api = Api(self.lib, self.store)

        blocked = api.save_plan("a")
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["needs_force"])
        self.assertEqual(Store(self.tmp.name).plans["a"], ["py.print"])

        allowed = api.save_plan("a", force=True)
        self.assertTrue(allowed["ok"])
        self.assertEqual(Store(self.tmp.name).plans["a"], ["py.variables"])

    def test_gui_bridge_use_plan(self):
        """Switching plans is allowed with no guard at all once some
        plan is already active -- regardless of whether the current
        (unsaved) goals differ from it, matching cli.py's own guard,
        which only checks "is anything unsaved with NO active plan at
        all," not "does this diverge from the active plan." Switching
        to an unknown name errors.
        """
        self.store.save_plan("a", ["py.print"])  # not active
        self.store.new_plan("b", ["py.types"])  # active
        api = Api(self.lib, self.store)

        result = api.use_plan("a")

        self.assertEqual(
            result, {"ok": True, "error": None, "needs_force": False}
        )
        self.assertEqual(Store(self.tmp.name).active, "a")

        missing = api.use_plan("nope")
        self.assertFalse(missing["ok"])
        self.assertFalse(missing["needs_force"])

    def test_gui_bridge_use_plan_blocks_unsaved_goals(self):
        """Switching plans while current goals are unsaved, with no
        active plan at all, is blocked without force, and succeeds
        with it.
        """
        self.store.save_plan("a", ["py.print"])
        self.store.data["goals"] = ["py.types"]  # unsaved, no active plan
        api = Api(self.lib, self.store)

        blocked = api.use_plan("a")
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["needs_force"])
        self.assertIsNone(Store(self.tmp.name).active)

        allowed = api.use_plan("a", force=True)
        self.assertTrue(allowed["ok"])
        self.assertEqual(Store(self.tmp.name).active, "a")

    def test_gui_bridge_copy_plan_creates_independent_copy(self):
        """Copying onto a brand-new name duplicates SRC's goals; the
        two plans are then editable independently.
        """
        self.store.save_plan("a", ["py.print"])
        api = Api(self.lib, self.store)

        result = api.copy_plan("a", "b")

        self.assertEqual(
            result, {"ok": True, "error": None, "needs_force": False}
        )
        fresh = Store(self.tmp.name)
        self.assertEqual(fresh.plans["b"], ["py.print"])

        fresh.save_plan("b", ["py.types"])
        self.assertEqual(Store(self.tmp.name).plans["a"], ["py.print"])

    def test_gui_bridge_copy_plan_missing_src_is_an_error(self):
        """Copying from an unknown plan name errors, no force offered."""
        api = Api(self.lib, self.store)

        result = api.copy_plan("nope", "b")

        self.assertFalse(result["ok"])
        self.assertFalse(result["needs_force"])

    def test_gui_bridge_copy_plan_same_name_is_an_error(self):
        """SRC and DST must be different plan names."""
        self.store.save_plan("a", ["py.print"])
        api = Api(self.lib, self.store)

        result = api.copy_plan("a", "a")

        self.assertFalse(result["ok"])
        self.assertFalse(result["needs_force"])

    def test_gui_bridge_copy_plan_invalid_dst_name_is_an_error(self):
        """An invalid DST name errors, no force offered."""
        self.store.save_plan("a", ["py.print"])
        api = Api(self.lib, self.store)

        result = api.copy_plan("a", "bad name")

        self.assertFalse(result["ok"])
        self.assertFalse(result["needs_force"])

    def test_gui_bridge_copy_plan_existing_dst_needs_force_unless_active(self):
        """Copying onto an existing, non-active plan needs force;
        copying onto the currently active plan's own name needs none
        at all, matching save_plan's leniency rule.
        """
        self.store.save_plan("a", ["py.print"])  # not active
        self.store.save_plan("b", ["py.old"])  # not active
        self.store.new_plan("c", ["py.types"])  # active
        api = Api(self.lib, self.store)

        blocked = api.copy_plan("a", "b")
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["needs_force"])

        allowed = api.copy_plan("a", "b", force=True)
        self.assertTrue(allowed["ok"])
        self.assertEqual(Store(self.tmp.name).plans["b"], ["py.print"])

        onto_active = api.copy_plan("a", "c")
        self.assertEqual(
            onto_active, {"ok": True, "error": None, "needs_force": False}
        )
        self.assertEqual(Store(self.tmp.name).plans["c"], ["py.print"])

    def test_gui_bridge_get_pool_goals_empty(self):
        """With no explicit pool goals, get_pool_goals() is empty."""
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)

        self.assertEqual(api.get_pool_goals(), [])

    def test_gui_bridge_set_pool_goal_single(self):
        """set_pool_goal(name, n) without recursive overrides exactly
        one concept, and the override actually changes the plan.
        """
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)

        result = api.set_pool_goal("output", 3)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(api.get_pool_goals(), [{"name": "output", "count": 3}])
        fresh = Store(self.tmp.name)
        plan = build_plan(self.lib, fresh.goals)
        self.assertEqual(len(plan.edges["py.variables"]), 3)

    def test_gui_bridge_set_pool_goal_recursive(self):
        """recursive=True finds every pooled concept reachable from
        the given goal and overrides all of them.
        """
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)

        result = api.set_pool_goal("trace.exam", 3, recursive=True)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(api.get_pool_goals(), [{"name": "output", "count": 3}])

    def test_gui_bridge_set_pool_goal_dials_back(self):
        """Setting the same concept again replaces the previous
        override rather than adding a second one.
        """
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)

        api.set_pool_goal("trace.exam", 3, recursive=True)
        api.set_pool_goal("output", 2)

        self.assertEqual(api.get_pool_goals(), [{"name": "output", "count": 2}])
        self.assertEqual(Store(self.tmp.name).goals.count("2 of output"), 1)

    def test_gui_bridge_set_pool_goal_too_big_is_an_error(self):
        """An override exceeding available providers is a clean
        error, nothing recorded.
        """
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)

        result = api.set_pool_goal("output", 4)

        self.assertFalse(result["ok"])
        self.assertIn("only 3 available", result["error"])
        self.assertEqual(api.get_pool_goals(), [])

    def test_gui_bridge_set_pool_goal_recursive_with_no_prerequisites_is_an_error(
        self,
    ):
        """A recursive sweep that finds nothing to pool is reported
        as an error (mirroring the CLI's own message) rather than
        silently leaving the goal list unchanged. ``py.print`` is a
        leaf question id (not a concept), with no requires of its
        own, so there is nothing anywhere for the sweep to find.
        """
        self.store.data["goals"] = ["3 of output"]
        api = Api(self.lib, self.store)

        result = api.set_pool_goal("py.print", 2, recursive=True)

        self.assertFalse(result["ok"])
        self.assertIn("No prerequisite concepts", result["error"])
        self.assertEqual(api.get_pool_goals(), [{"name": "output", "count": 3}])

    def test_gui_bridge_set_pool_goal_recursive_also_sets_the_clicked_concept(
        self,
    ):
        """A recursive sweep started from a concept (not just a
        question id or module) sets that concept's own count too,
        not only its prerequisites -- "recursive" means the whole
        subtree including its own root.
        """
        lib = Library()
        specs = [
            ("x1", "teaches: x\nrequires: y\n"),
            ("x2", "teaches: x\n"),
        ] + [(qid, "teaches: y\n") for qid in ("y1", "y2")]
        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        store = Store(self.tmp.name)
        store.data["goals"] = ["2 of x"]
        api = Api(lib, store)

        result = api.set_pool_goal("x", 2, recursive=True)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(
            api.get_pool_goals(),
            [{"name": "x", "count": 2}, {"name": "y", "count": 2}],
        )

    def test_gui_bridge_set_pool_goal_recursive_pools_a_plain_requirement(
        self,
    ):
        """A recursive sweep turns a plain (non-pooled) prerequisite
        concept into a pool too, capped at its own provider count
        instead of erroring -- this is the actual point of
        "recursive": every prerequisite becomes a pool of N, not just
        ones content already wrote that way.
        """
        lib = Library()
        specs = [("exam", "requires: arith\n")] + [
            (qid, "teaches: arith\n") for qid in ("a1", "a2")
        ]
        for qid, extra in specs:
            q = parse_question(
                "---\nid: %s\ntype: short\n%sanswer: x\n---\nq" % (qid, extra)
            )
            lib.questions[qid] = q
            for c in q.teaches:
                lib.concepts.setdefault(c, []).append(qid)

        store = Store(self.tmp.name)
        store.data["goals"] = ["exam"]
        api = Api(lib, store)

        result = api.set_pool_goal("exam", 5, recursive=True)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(api.get_pool_goals(), [{"name": "arith", "count": 2}])

    def test_gui_bridge_get_plan_tree_marks_own_top_level_pool_poolable(self):
        """A concept added directly as its own top-level explicit
        pool goal (not reached as a nested pool anywhere else) is
        still poolable in the tree -- the edit control must not be
        limited to concepts nested under some other goal.
        """
        self.store.data["goals"] = ["3 of output"]
        api = Api(self.lib, self.store)

        tree = api.get_plan_tree()

        self.assertEqual(len(tree["roots"]), 1)
        root = tree["roots"][0]
        self.assertEqual(root["name"], "output")
        self.assertTrue(root["poolable"])

    def test_gui_bridge_remove_and_clear_pool_goals(self):
        """remove_pool_goal drops one override; clear_pool_goals
        drops all of them.
        """
        self.store.data["goals"] = ["trace.exam"]
        api = Api(self.lib, self.store)
        api.set_pool_goal("trace.exam", 3, recursive=True)

        api.remove_pool_goal("output")
        self.assertEqual(api.get_pool_goals(), [])

        api.set_pool_goal("output", 3)
        api.clear_pool_goals()
        self.assertEqual(api.get_pool_goals(), [])

    def test_gui_bridge_pool_goal_persists_across_plan_copy(self):
        """A pool override is just goal-list data, so plan copy
        carries it along with no pool-specific code of its own.
        """
        self.store.new_plan("a", ["trace.exam"])
        api = Api(self.lib, self.store)
        api.set_pool_goal("output", 3)

        api.copy_plan("a", "b")

        self.assertIn("3 of output", Store(self.tmp.name).plans["b"])

    def test_gui_bridge_delete_plan(self):
        """Deleting an existing plan works with no force needed;
        deleting an unknown name errors.
        """
        self.store.save_plan("a", ["py.print"])
        api = Api(self.lib, self.store)

        result = api.delete_plan("a")

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertNotIn("a", Store(self.tmp.name).plans)

        missing = api.delete_plan("nope")
        self.assertFalse(missing["ok"])

    def test_gui_bridge_get_settings(self):
        """get_settings reflects the current home and .pblearnrc's
        module-search settings, or their defaults when unset.
        """
        api = Api(self.lib, self.store)

        settings = api.get_settings()

        self.assertEqual(settings["home"], self.tmp.name)
        self.assertEqual(settings["module_paths"], [])
        self.assertTrue(settings["include_bundled"])

        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("modules.path: /a, /b\nmodules.include_bundled: false\n")

        settings = api.get_settings()
        self.assertEqual(settings["module_paths"], ["/a", "/b"])
        self.assertFalse(settings["include_bundled"])

    def test_gui_bridge_get_about(self):
        """get_about reports the real project name, pblearn's own
        __version__, the Credits page's prose (title/underline
        stripped), and the full LICENSE text, read directly from
        both files rather than duplicated anywhere.
        """
        api = Api(self.lib, self.store)

        about = api.get_about()

        self.assertEqual(about["name"], "pblearn")
        self.assertEqual(about["version"], pblearn.__version__)
        self.assertIn("Claude Code", about["credits"])
        self.assertNotIn("Credits", about["credits"].splitlines()[0])
        self.assertTrue(about["license"].startswith("BSD 3-Clause License"))
        self.assertIn("Copyright (c)", about["license"])

    def test_gui_bridge_get_about_reports_conda_env_when_present(self):
        """get_about() surfaces the same (name, path) pair
        conda_env_info() returns -- the same information `pblearn
        env` reports on the command line.
        """
        from unittest import mock

        api = Api(self.lib, self.store)

        with mock.patch(
            "pblearn.gui.bridge.conda_env_info",
            return_value=("pblearn", "/fake/envs/pblearn"),
        ):
            about = api.get_about()

        self.assertEqual(about["conda_env_name"], "pblearn")
        self.assertEqual(about["conda_env_path"], "/fake/envs/pblearn")

    def test_gui_bridge_get_about_reports_no_conda_env_when_absent(self):
        """Not running inside a conda environment at all (e.g. a
        from-source run) reports both fields as None, rather than
        guessing or omitting them.
        """
        from unittest import mock

        api = Api(self.lib, self.store)

        with mock.patch(
            "pblearn.gui.bridge.conda_env_info", return_value=(None, None)
        ):
            about = api.get_about()

        self.assertIsNone(about["conda_env_name"])
        self.assertIsNone(about["conda_env_path"])

    def test_gui_bridge_open_docs_opens_browser_when_reachable(self):
        """open_docs() checks the real docs URL's reachability first,
        then opens it in the default browser and reports ok -- both
        calls targeting the same URL, so a fast-but-wrong DNS/
        connection answer for some other host could never produce a
        false "reachable."
        """
        from unittest import mock

        from pblearn.gui import bridge

        api = Api(self.lib, self.store)

        with mock.patch(
            "pblearn.gui.bridge.urllib.request.urlopen"
        ) as urlopen, mock.patch(
            "pblearn.gui.bridge.webbrowser.open"
        ) as browser_open:
            result = api.open_docs()

        self.assertEqual(result, {"ok": True})
        urlopen.assert_called_once_with(bridge._DOCS_URL, timeout=3)
        browser_open.assert_called_once_with(bridge._DOCS_URL)

    def test_gui_bridge_open_docs_reports_unreachable_without_opening_browser(
        self,
    ):
        """If the reachability check fails for any reason (no
        connection, DNS failure, timeout), the browser is never
        opened at all -- so a user without internet access never
        sees their own browser pop up to a generic "can't reach this
        page" error, just pblearn's own clear message (see the
        frontend's own helpModalMessage handling in app.js).
        """
        from unittest import mock
        from urllib.error import URLError

        api = Api(self.lib, self.store)

        with mock.patch(
            "pblearn.gui.bridge.urllib.request.urlopen",
            side_effect=URLError("no route to host"),
        ), mock.patch("pblearn.gui.bridge.webbrowser.open") as browser_open:
            result = api.open_docs()

        self.assertEqual(result, {"ok": False})
        browser_open.assert_not_called()

    def test_about_files_match_canonical_sources(self):
        """pblearn/about/'s own copies of credits.rst and LICENSE --
        kept so get_about() reads something that's actually present
        in a pip-installed pblearn, see _ABOUT_DIR's own comment --
        must stay byte-identical to the real docs/credits.rst and
        root LICENSE they're copied from, since nothing enforces that
        at build time.
        """
        repo_root = os.path.dirname(
            os.path.dirname(os.path.abspath(pblearn.__file__))
        )

        for name, canonical in (
            ("credits.rst", os.path.join(repo_root, "docs", "credits.rst")),
            ("LICENSE", os.path.join(repo_root, "LICENSE")),
        ):
            with open(os.path.join(_ABOUT_DIR, name), encoding="utf-8") as f:
                packaged_text = f.read()

            with open(canonical, encoding="utf-8") as f:
                canonical_text = f.read()

            self.assertEqual(
                packaged_text,
                canonical_text,
                "pblearn/about/%s has drifted from %s" % (name, canonical),
            )

    def test_gui_bridge_change_home_success_swaps_store_and_lib(self):
        """A valid target directory becomes the new store/lib, and the
        cached handwritten originals are cleared.
        """
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        api = Api(self.lib, self.store)
        api.handwritten_originals["some.id"] = "stale"

        result = api.change_home(other.name)

        self.assertEqual(
            result, {"ok": True, "error": None, "home": other.name}
        )
        self.assertEqual(api._store.home, other.name)
        self.assertEqual(api.handwritten_originals, {})

    def test_gui_bridge_change_home_bad_target_keeps_previous(self):
        """A malformed .pblearnrc at the target leaves the running
        session on its previous, working home.
        """
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        with open(os.path.join(other.name, ".pblearnrc"), "w") as f:
            f.write("no colon here\n")
        api = Api(self.lib, self.store)

        result = api.change_home(other.name)

        self.assertFalse(result["ok"])
        self.assertIn("bad settings line", result["error"])
        self.assertIs(api._store, self.store)
        self.assertIs(api._lib, self.lib)

    def test_gui_bridge_save_module_settings_persists_and_reloads(self):
        """save_module_settings writes a merged .pblearnrc and reloads
        the library in place, so a newly-added module directory's
        questions are loadable immediately, without a relaunch.
        """
        extra = os.path.join(self.tmp.name, "extra", "new_mod")
        os.makedirs(os.path.join(extra, "questions"))
        with open(os.path.join(extra, "module.json"), "w") as f:
            json.dump({"name": "new_mod", "version": "0.1"}, f)
        with open(os.path.join(extra, "questions", "q.md"), "w") as f:
            f.write("---\nid: new.q\ntype: short\nanswer: 4\n---\nq\n")
        with open(os.path.join(self.tmp.name, ".pblearnrc"), "w") as f:
            f.write("mastery.default: 3\n")
        api = Api(self.lib, self.store)

        result = api.save_module_settings([extra], False)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertIn("new.q", api._lib.questions)
        rc = load_rc(self.tmp.name)
        self.assertEqual(rc["modules.path"], extra)
        self.assertEqual(rc["modules.include_bundled"], "false")
        self.assertEqual(rc["mastery.default"], "3")

    def test_gui_bridge_mastery_settings_round_trip(self):
        """get_mastery_settings/save_mastery_settings round-trip
        through .pblearnrc, reflected immediately in api._lib.
        """
        api = Api(self.lib, self.store)

        self.assertEqual(
            api.get_mastery_settings(),
            {"mastery_override": None, "require_full_pools": False},
        )

        result = api.save_mastery_settings(1, True)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(
            api.get_mastery_settings(),
            {"mastery_override": 1, "require_full_pools": True},
        )

        result = api.save_mastery_settings(None, False)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(
            api.get_mastery_settings(),
            {"mastery_override": None, "require_full_pools": False},
        )
        self.assertNotIn("mastery.override", load_rc(self.tmp.name))

    def test_gui_bridge_handwritten_similarity_settings_round_trip(self):
        """get_handwritten_similarity_settings/
        save_handwritten_similarity_settings round-trip through
        .pblearnrc, reflected immediately in api._lib.
        """
        api = Api(self.lib, self.store)

        self.assertEqual(
            api.get_handwritten_similarity_settings(), {"min_similarity": 0}
        )

        result = api.save_handwritten_similarity_settings(80)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(
            api.get_handwritten_similarity_settings(), {"min_similarity": 80}
        )

    def test_gui_bridge_save_handwritten_similarity_settings_rejects_bad_input(
        self,
    ):
        """A non-integer, out-of-range, or boolean value is rejected,
        with nothing written.
        """
        api = Api(self.lib, self.store)

        for bad in (-1, 101, 2.5, True, "80"):
            result = api.save_handwritten_similarity_settings(bad)
            self.assertFalse(result["ok"])
            self.assertIn("whole number", result["error"])

        self.assertEqual(
            api.get_handwritten_similarity_settings(), {"min_similarity": 0}
        )

    def test_gui_bridge_code_handwritten_settings_round_trip(self):
        """get_code_handwritten_settings/save_code_handwritten_settings
        round-trip through .pblearnrc, reflected immediately in
        api._lib; dropping a concept from a later save clears it
        (replace, not merge).
        """
        api = Api(self.lib, self.store)

        self.assertEqual(api.get_code_handwritten_settings(), {})

        result = api.save_code_handwritten_settings({"output": 2})

        self.assertEqual(result["ok"], True)
        self.assertEqual(result["error"], None)
        self.assertEqual(result["shortfalls"], {})
        self.assertEqual(api.get_code_handwritten_settings(), {"output": 2})

        result = api.save_code_handwritten_settings({"quoting": "all"})

        self.assertEqual(result["ok"], True)
        self.assertEqual(
            api.get_code_handwritten_settings(), {"quoting": "all"}
        )

    def test_gui_bridge_save_code_handwritten_settings_reports_shortfalls(self):
        """A concept configured above its eligible candidate count is
        reported in the save response's shortfalls, without failing
        the save.
        """
        api = Api(self.lib, self.store)

        result = api.save_code_handwritten_settings({"output": 10})

        self.assertTrue(result["ok"])
        self.assertEqual(
            result["shortfalls"], {"output": {"requested": 10, "available": 3}}
        )

    def test_gui_bridge_save_code_handwritten_settings_rejects_bad_input(self):
        """A non-integer, negative, or boolean count (other than the
        literal "all") is rejected, with nothing written.
        """
        api = Api(self.lib, self.store)

        for bad in (-1, 1.5, True, "banana"):
            result = api.save_code_handwritten_settings({"output": bad})
            self.assertFalse(result["ok"])
            self.assertIsNotNone(result["error"])

        self.assertEqual(api.get_code_handwritten_settings(), {})

    def test_gui_bridge_get_code_handwritten_eligible_counts(self):
        """get_code_handwritten_eligible_counts reports each concept's
        single-concept-teaches "code" question count, distinct from
        get_concept_type_counts' raw (unfiltered) count.
        """
        api = Api(self.lib, self.store)

        counts = api.get_code_handwritten_eligible_counts()

        self.assertEqual(counts["output"], 3)
        self.assertEqual(counts["quoting"], 1)

    def test_gui_bridge_get_code_handwritten_shortfalls(self):
        """get_code_handwritten_shortfalls reports a standing
        shortfall straight from self.lib, independent of whether
        save_code_handwritten_settings was just called -- what lets
        the GUI re-show its dialog on a later Apply that never
        touches the code-questions section.
        """
        api = Api(self.lib, self.store)

        self.assertEqual(api.get_code_handwritten_shortfalls(), {})

        api.save_code_handwritten_settings({"output": 10})

        self.assertEqual(
            api.get_code_handwritten_shortfalls(),
            {"output": {"requested": 10, "available": 3}},
        )

    def test_gui_bridge_practice_mode_round_trip(self):
        """get_practice_mode/save_practice_mode round-trip through
        .pblearnrc, reflected immediately in api._lib.
        """
        api = Api(self.lib, self.store)

        self.assertEqual(api.get_practice_mode(), {"practice_mode": False})

        result = api.save_practice_mode(True)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(api.get_practice_mode(), {"practice_mode": True})

        result = api.save_practice_mode(False)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(api.get_practice_mode(), {"practice_mode": False})

    def test_gui_bridge_get_mc_randomize_round_trip(self):
        """get_mc_randomize/save_mc_randomize round-trip through
        .pblearnrc, reflected immediately in api._lib.
        """
        api = Api(self.lib, self.store)

        self.assertEqual(
            api.get_mc_randomize(), {"randomize_mc_choices": False}
        )

        result = api.save_mc_randomize(True)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(api.get_mc_randomize(), {"randomize_mc_choices": True})

        result = api.save_mc_randomize(False)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(
            api.get_mc_randomize(), {"randomize_mc_choices": False}
        )

    def test_gui_bridge_get_learn_more_settings_round_trip(self):
        """get_learn_more_settings/save_learn_more_settings round-trip
        through .pblearnrc, reflected immediately in api._lib.
        """
        api = Api(self.lib, self.store)

        self.assertEqual(
            api.get_learn_more_settings(),
            {"learn_more_on_wrong": False, "learn_more_on_right": False},
        )

        result = api.save_learn_more_settings(True, False)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(
            api.get_learn_more_settings(),
            {"learn_more_on_wrong": True, "learn_more_on_right": False},
        )

        result = api.save_learn_more_settings(True, True)

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(
            api.get_learn_more_settings(),
            {"learn_more_on_wrong": True, "learn_more_on_right": True},
        )

    def test_gui_bridge_submit_learn_more_key(self):
        """submit()'s result carries the resolved learn_more text
        only when the matching setting is on, mirroring
        session._show_learn_more exactly.
        """
        q = parse_question(
            "---\nid: m\ntype: short\nanswer: 4\n---\nq\n\n"
            "```learn_more\ngeneric\n```\n\n"
            "```learn_more_incorrect\nwrong-specific\n```\n"
        )
        lib = Library()
        lib.questions[q.id] = q
        store = Store(self.tmp.name)
        store.data["goals"] = ["m"]
        api = Api(lib, store)

        result = api.submit("m", "nope")
        self.assertIsNone(result["learn_more"])

        lib.learn_more_on_wrong = True
        result = api.submit("m", "nope")
        self.assertEqual(result["learn_more"], "wrong-specific\n")

        lib.learn_more_on_right = True
        result = api.submit("m", "4")
        self.assertEqual(result["learn_more"], "generic\n")

    def test_gui_bridge_submit_solution_key(self):
        """submit()'s result carries q's solution block only under
        lib.practice_mode, shown for both a correct and an incorrect
        attempt alike -- mirrors session._show_solution_if_practice
        exactly, including that it's independent of right/wrong
        (unlike learn_more, which is gated separately per outcome).
        """
        q = parse_question(
            "---\nid: m\ntype: short\nanswer: 4\n---\nq\n\n"
            "```solution\n4\n```\n"
        )
        lib = Library()
        lib.questions[q.id] = q
        store = Store(self.tmp.name)
        store.data["goals"] = ["m"]
        api = Api(lib, store)

        result = api.submit("m", "nope")
        self.assertIsNone(result["solution"])

        lib.practice_mode = True
        result = api.submit("m", "nope")
        self.assertEqual(result["solution"], "4\n")

        result = api.submit("m", "4")
        self.assertEqual(result["solution"], "4\n")

    def test_gui_bridge_get_current_submit_mc_shuffle_round_trip(self):
        """Under lib.randomize_mc_choices, get_current() shows a
        reshuffled mc question and caches the shuffle, so a later
        submit() -- a separate call, with nothing else tying it back
        to the one before -- grades against that same shuffled order,
        not the library's own unshuffled copy.
        """
        lib = Library()
        q = parse_question(
            "---\nid: m\ntype: mc\nchoices:\n"
            "  - one\n  - two\n  - three\n  - four\nanswer: a\n---\nq\n"
        )
        lib.questions[q.id] = q
        store = Store(self.tmp.name)
        store.data["goals"] = ["m"]
        lib.randomize_mc_choices = True

        api = Api(lib, store)

        with patch("pblearn.session.random.shuffle", lambda lst: lst.reverse()):
            payload = api.get_current()

        self.assertEqual(
            [c["text"] for c in payload["choices"]],
            ["four", "three", "two", "one"],
        )

        # "one" (originally "a") is now last, at letter "d".
        result = api.submit("m", "d")

        self.assertTrue(result["correct"])

        # The library's own cached Question is never mutated.
        self.assertEqual(q.choices, ["one", "two", "three", "four"])
        self.assertEqual(q.answer, ["a"])

    def test_gui_bridge_get_plan_tree_selectable_always_true_in_practice_mode(
        self,
    ):
        """Under practice_mode, every question is selectable, even
        one whose concept is shallower than next_question()'s own
        pick -- get_plan_tree's own separate selectable gate needs
        the same override session.unlocked() gets.
        """
        self.store.data["goals"] = ["trace.exam"]
        self.lib.practice_mode = True
        api = Api(self.lib, self.store)

        tree = api.get_plan_tree()
        functions = tree["roots"][0]

        self.assertTrue(functions["questions"][0]["selectable"])

    def test_gui_bridge_type_mix_settings_round_trip(self):
        """get_type_mix_settings/save_type_mix_settings round-trip
        through .pblearnrc, reflected immediately in api._lib, and a
        concept dropped from a later save is cleared (replace, not
        merge).
        """
        api = Api(self.lib, self.store)

        self.assertEqual(api.get_type_mix_settings(), {})

        result = api.save_type_mix_settings(
            {
                "output": {"code": 80, "mc": 20},
                "numeric_types": {"mc": 100},
            }
        )

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(
            api.get_type_mix_settings(),
            {
                "output": {"code": 80, "mc": 20},
                "numeric_types": {"mc": 100},
            },
        )

        result = api.save_type_mix_settings({"output": {"code": 80}})

        self.assertEqual(result, {"ok": True, "error": None})
        self.assertEqual(api.get_type_mix_settings(), {"output": {"code": 80}})

    def test_gui_bridge_save_type_mix_settings_rejects_bad_input(self):
        """An unknown type, a non-positive weight, or an empty mix for
        a concept are each rejected with a clean error, nothing
        written.
        """
        api = Api(self.lib, self.store)

        self.assertFalse(
            api.save_type_mix_settings({"output": {"nonsense": 50}})["ok"]
        )
        self.assertFalse(
            api.save_type_mix_settings({"output": {"code": 0}})["ok"]
        )
        self.assertFalse(api.save_type_mix_settings({"output": {}})["ok"])
        self.assertEqual(api.get_type_mix_settings(), {})

    def test_gui_bridge_get_concept_type_counts(self):
        """get_concept_type_counts reports each concept's authored
        type breakdown, for the Settings UI to show while a mix is
        being configured.
        """
        api = Api(self.lib, self.store)

        counts = api.get_concept_type_counts()

        self.assertEqual(counts["output"], {"code": 3})

    def test_gui_bridge_set_dirty_state(self):
        """set_dirty_state mirrors the frontend's two dirty flags."""
        api = Api(self.lib, self.store)

        self.assertFalse(api.dirty_answer)
        self.assertFalse(api.dirty_module_settings)

        api.set_dirty_state(True, True)

        self.assertTrue(api.dirty_answer)
        self.assertTrue(api.dirty_module_settings)

    def test_gui_bridge_exit_app_calls_os_exit(self):
        """exit_app() terminates the process immediately via
        os._exit(0) -- a hard exit, not window.destroy(), not
        sys.exit(). Mocked, since calling the real os._exit would
        kill the test runner process itself; this only confirms
        exit_app() reaches for the right tool, with the right code.

        No window.destroy() call to assert the absence of any more:
        a hard process exit means nothing downstream of this call
        ever runs again, on any thread -- there's no return-value
        delivery left to race against window teardown at all (see
        exit_app()'s own docstring for the two prior, each-eventually-
        still-racy designs this replaced).
        """
        api = Api(self.lib, self.store)

        with patch("pblearn.gui.bridge.os._exit") as mock_exit:
            api.exit_app()

        mock_exit.assert_called_once_with(0)

    def test_confirm_exit_allows_close_when_clean(self):
        """_confirm_exit allows closing with no confirmation when
        nothing is dirty.
        """
        api = Api(self.lib, self.store)

        self.assertTrue(_confirm_exit(api))

    def test_confirm_exit_asks_when_dirty_on_windows(self):
        """On win32, _confirm_exit defers to the native confirmation
        dialog when something is dirty, returning whatever it returns
        -- WinForms.MessageBox.Show runs its own nested message loop,
        confirmed safe to call from this handler unlike Cocoa/GTK
        (see the next two tests).
        """

        class _FakeWindow:
            """Records the confirmation prompt and returns a fixed
            reply.
            """

            def __init__(self, reply):
                """Remember the reply to give back."""
                self.reply = reply
                self.calls = []

            def create_confirmation_dialog(self, title, message):
                """Record the call and return the fixed reply."""
                self.calls.append((title, message))
                return self.reply

        api = Api(self.lib, self.store)
        api.dirty_answer = True
        api._window = _FakeWindow(False)

        with patch("sys.platform", "win32"):
            self.assertFalse(_confirm_exit(api))
            self.assertEqual(len(api._window.calls), 1)

            api._window.reply = True
            self.assertTrue(_confirm_exit(api))

    def test_confirm_exit_skips_native_dialog_on_macos(self):
        """On darwin, _confirm_exit lets the close proceed without
        ever calling create_confirmation_dialog, even when dirty --
        confirmed directly from pywebview's own installed Cocoa
        source that this call deadlocks when invoked from this
        handler's own thread (AppHelper.callAfter schedules the
        dialog onto the same thread this would then block waiting
        for). A window whose create_confirmation_dialog raises proves
        it's genuinely never called, not just returning a convenient
        value.
        """

        class _ExplodingWindow:
            """A window that fails the test if its confirmation
            dialog is ever actually invoked.
            """

            def create_confirmation_dialog(self, title, message):
                """Fail -- this must never be called on macOS."""
                raise AssertionError(
                    "create_confirmation_dialog must not be called "
                    "on macOS; it would deadlock the GUI thread"
                )

        api = Api(self.lib, self.store)
        api.dirty_answer = True
        api._window = _ExplodingWindow()

        with patch("sys.platform", "darwin"):
            self.assertTrue(_confirm_exit(api))

    def test_confirm_exit_skips_native_dialog_on_linux(self):
        """Same as the macOS case, for Linux's GTK backend -- its own
        create_confirmation_dialog has the identical
        schedule-then-block-the-same-thread shape (glib.idle_add +
        Semaphore), confirmed directly from the installed source.
        """

        class _ExplodingWindow:
            """A window that fails the test if its confirmation
            dialog is ever actually invoked.
            """

            def create_confirmation_dialog(self, title, message):
                """Fail -- this must never be called on Linux."""
                raise AssertionError(
                    "create_confirmation_dialog must not be called "
                    "on Linux; it would deadlock the GUI thread"
                )

        api = Api(self.lib, self.store)
        api.dirty_answer = True
        api._window = _ExplodingWindow()

        with patch("sys.platform", "linux"):
            self.assertTrue(_confirm_exit(api))

    def test_titlebar_color_noop_on_macos(self):
        """_set_windows_titlebar_color never touches window.native at
        all on macOS -- pywebview's own Cocoa backend already colors
        the title bar itself (confirmed directly from its installed
        source), so this function exists only to cover Windows. A
        window whose .native raises proves it's genuinely never
        accessed, not just harmlessly accessed and ignored.
        """

        class _ExplodingWindow:
            """Fails the test if .native is ever accessed on a
            non-Windows platform.
            """

            @property
            def native(self):
                """Fail -- must not be read on a non-Windows platform."""
                raise AssertionError(
                    "window.native must not be touched on a "
                    "non-Windows platform"
                )

        with patch("sys.platform", "darwin"):
            _set_windows_titlebar_color(_ExplodingWindow())  # must not raise

    def test_titlebar_color_noop_on_linux(self):
        """Same as the macOS case -- Linux's own native title bar
        already renders in the desktop theme's own light gray with
        nothing pblearn sets either.
        """

        class _ExplodingWindow:
            """Fails the test if .native is ever accessed on a
            non-Windows platform.
            """

            @property
            def native(self):
                """Fail -- must not be read on a non-Windows platform."""
                raise AssertionError(
                    "window.native must not be touched on a "
                    "non-Windows platform"
                )

        with patch("sys.platform", "linux"):
            _set_windows_titlebar_color(_ExplodingWindow())  # must not raise

    def test_titlebar_color_calls_dwm_api_on_windows(self):
        """On win32, calls DwmSetWindowAttribute with the real window
        handle, DWMWA_CAPTION_COLOR (35), and this project's own
        --border color translated to a COLORREF (0x00BBGGRR, not the
        usual 0xRRGGBB) -- this sandbox has no real ctypes.windll (it
        only exists on an actual Windows Python build), so
        pblearn.gui.__main__'s own `ctypes` reference is swapped for a
        fake one that still uses the real c_int/byref/sizeof (so the
        actual value written is genuinely checked, not just that some
        call happened).
        """

        class _FakeHandle:
            """A window handle that always reports the same int."""

            def ToInt32(self):
                """Return a fixed, recognizable handle value."""
                return 12345

        class _FakeNative:
            """Mimics pywebview's own System.Windows.Forms.Form."""

            Handle = _FakeHandle()

        class _FakeWindow:
            """A window whose .native is the fake Forms object above."""

            native = _FakeNative()

        fake_ctypes = MagicMock()
        fake_ctypes.c_int = ctypes.c_int
        fake_ctypes.sizeof = ctypes.sizeof
        # The real byref() returns an opaque, hard-to-introspect
        # ctypes proxy object; swapped for the identity function so
        # the plain c_int instance itself reaches the assertions below.
        fake_ctypes.byref = lambda x: x

        with patch("sys.platform", "win32"), patch(
            "pblearn.gui.__main__.ctypes", fake_ctypes
        ):
            _set_windows_titlebar_color(_FakeWindow())

        dwm_call = fake_ctypes.windll.dwmapi.DwmSetWindowAttribute.call_args
        hwnd, attribute, colorref, size = dwm_call.args
        self.assertEqual(hwnd, 12345)
        self.assertEqual(attribute, 35)
        self.assertEqual(colorref.value, 0x00EAE4E1)
        self.assertEqual(size, ctypes.sizeof(ctypes.c_int))

    def test_titlebar_color_swallows_failure_on_windows(self):
        """A DwmSetWindowAttribute call that fails outright (simulating
        Windows 10, where DWMWA_CAPTION_COLOR doesn't exist -- the real
        API returns a failure HRESULT there rather than raising, but
        this must tolerate a raise too) is swallowed silently rather
        than crashing the GUI's own startup sequence.
        """

        class _FakeWindow:
            """A window whose .native raises -- stands in for any
            native-interop failure, not just this one specific cause.
            """

            @property
            def native(self):
                """Simulate a native-interop failure."""
                raise OSError("simulated native failure")

        with patch("sys.platform", "win32"):
            _set_windows_titlebar_color(_FakeWindow())  # must not raise

    def test_macos_titlebar_color_noop_on_windows(self):
        """_set_macos_titlebar_color never touches window.native at
        all on Windows -- that platform gets its own, separate fix
        (_set_windows_titlebar_color) instead. A window whose .native
        raises proves it's genuinely never accessed, not just
        harmlessly accessed and ignored.
        """

        class _ExplodingWindow:
            """Fails the test if .native is ever accessed on a
            non-macOS platform.
            """

            @property
            def native(self):
                """Fail -- must not be read on a non-macOS platform."""
                raise AssertionError(
                    "window.native must not be touched on a "
                    "non-macOS platform"
                )

        with patch("sys.platform", "win32"):
            _set_macos_titlebar_color(_ExplodingWindow())  # must not raise

    def test_macos_titlebar_color_noop_on_linux(self):
        """Same as the Windows case -- Linux's own native title bar
        already renders in the desktop theme's own light gray with
        nothing pblearn sets either.
        """

        class _ExplodingWindow:
            """Fails the test if .native is ever accessed on a
            non-macOS platform.
            """

            @property
            def native(self):
                """Fail -- must not be read on a non-macOS platform."""
                raise AssertionError(
                    "window.native must not be touched on a "
                    "non-macOS platform"
                )

        with patch("sys.platform", "linux"):
            _set_macos_titlebar_color(_ExplodingWindow())  # must not raise

    def test_macos_titlebar_color_sets_background_on_macos(self):
        """On darwin, sets titlebarAppearsTransparent and gives the
        window an explicit backgroundColor built from this project's
        own --border token (#E1E4EA) -- a public, documented NSWindow
        property pair, not a private view this wasn't able to fully
        verify on real hardware (see this function's own docstring
        for why a prior, hover-dependent approach was replaced).
        AppKit itself isn't installed on this non-macOS test runner,
        so a fake module is injected into sys.modules for the
        function's own local ``import AppKit`` to pick up.
        """

        class _FakeColor:
            """A fake NSColor sentinel, not a real color object."""

        class _FakeNSColor:
            """Mimics AppKit.NSColor's own class-side factory method."""

            calls = []

            @staticmethod
            def colorWithSRGBRed_green_blue_alpha_(r, g, b, a):
                """Record the exact RGBA this was called with."""
                _FakeNSColor.calls.append((r, g, b, a))
                return _FakeColor()

        class _FakeAppKit:
            """A fake AppKit module standing in for the real
            framework, which only exists on macOS.
            """

            NSColor = _FakeNSColor

        class _FakeNative:
            """Mimics pywebview's own Cocoa NSWindow."""

            def __init__(self):
                """Start with no calls recorded."""
                self.transparent = None
                self.background_color = None

            def setTitlebarAppearsTransparent_(self, value):
                """Record the exact flag this was called with."""
                self.transparent = value

            def setBackgroundColor_(self, color):
                """Record the exact color object this was called
                with.
                """
                self.background_color = color

        fake_native = _FakeNative()

        class _FakeWindow:
            """A window whose .native is the fake NSWindow above."""

            native = fake_native

        with patch("sys.platform", "darwin"), patch.dict(
            "sys.modules", {"AppKit": _FakeAppKit}
        ):
            _set_macos_titlebar_color(_FakeWindow())

        self.assertTrue(fake_native.transparent)
        self.assertIsInstance(fake_native.background_color, _FakeColor)
        self.assertEqual(
            _FakeNSColor.calls, [(0xE1 / 255, 0xE4 / 255, 0xEA / 255, 1.0)]
        )

    def test_macos_titlebar_color_swallows_failure_on_macos(self):
        """A failure reaching the native window (simulating any
        native-interop failure, not just one specific cause) is
        swallowed silently rather than crashing the GUI's own startup
        sequence.
        """

        class _FakeWindow:
            """A window whose .native raises -- stands in for any
            native-interop failure, not just this one specific cause.
            """

            @property
            def native(self):
                """Simulate a native-interop failure."""
                raise OSError("simulated native failure")

        with patch("sys.platform", "darwin"):
            _set_macos_titlebar_color(_FakeWindow())  # must not raise

    def test_macos_titlebar_color_swallows_missing_appkit(self):
        """A broken/missing pyobjc install (AppKit failing to import)
        is swallowed too -- this function's own local ``import AppKit``
        is the one new way it could fail that the Windows fix never
        had to handle.
        """

        class _FakeWindow:
            """A window whose .native is never reached, since the
            import itself fails first.
            """

            native = None

        with patch("sys.platform", "darwin"), patch.dict(
            "sys.modules", {"AppKit": None}
        ):
            _set_macos_titlebar_color(_FakeWindow())  # must not raise


class CloneTests(unittest.TestCase):
    """Tests for pblearn.clone's KDF/encryption/signing primitives."""

    def setUp(self):
        """Fix a cheap iteration count and a salt for speed."""
        self.salt = b"0123456789abcdef"
        self.iterations = 1000

    def _key(self, password):
        """Derive a key for `password` with this test's fixed salt."""
        return clone.derive_key(password, self.salt, self.iterations)

    def test_derive_key_is_deterministic(self):
        """The same password/salt/iterations always derive the same key."""
        self.assertEqual(self._key("hunter2"), self._key("hunter2"))
        self.assertNotEqual(self._key("hunter2"), self._key("other"))

    def test_check_password_true_and_false(self):
        """check_password matches the real password, rejects a wrong one."""
        key = self._key("hunter2")
        cid = clone.new_clone_id()
        meta = {
            "clone_id": cid,
            "kdf": {
                "iterations": self.iterations,
                "salt": base64.b64encode(self.salt).decode("ascii"),
            },
            "verifier": clone.make_verifier(key, cid),
        }

        self.assertTrue(clone.check_password(meta, "hunter2"))
        self.assertFalse(clone.check_password(meta, "wrong"))

    def test_encrypt_decrypt_roundtrip(self):
        """Data encrypted under a key decrypts back to the same bytes."""
        key = self._key("hunter2")
        token = clone.encrypt_bytes(key, b"secret data")

        self.assertEqual(clone.decrypt_bytes(key, token), b"secret data")

    def test_decrypt_wrong_key_raises_clone_error(self):
        """A wrong key raises CloneError, not a raw cryptography error."""
        token = clone.encrypt_bytes(self._key("hunter2"), b"secret data")

        with self.assertRaises(clone.CloneError):
            clone.decrypt_bytes(self._key("wrong"), token)

    def test_encrypt_decrypt_json_roundtrip(self):
        """encrypt_json/decrypt_json round-trip an arbitrary JSON-able
        object, and decrypt_json raises CloneError on a wrong key.
        """
        key = self._key("hunter2")
        obj = {"struggle.threshold": "1", "pool.require_full": "true"}
        token = clone.encrypt_json(key, obj)

        self.assertEqual(clone.decrypt_json(key, token), obj)

        with self.assertRaises(clone.CloneError):
            clone.decrypt_json(self._key("wrong"), token)

    def test_sign_verify_roundtrip(self):
        """A signature verifies under the matching public key."""
        private_pem, public_pem = clone.generate_signing_keypair()
        signature = clone.sign(private_pem, b"hello world")

        self.assertTrue(clone.verify(public_pem, b"hello world", signature))

    def test_verify_rejects_tampered_payload(self):
        """Verification fails if the signed payload is changed at all."""
        private_pem, public_pem = clone.generate_signing_keypair()
        signature = clone.sign(private_pem, b"hello world")

        self.assertFalse(clone.verify(public_pem, b"hello worlD", signature))

    def test_verify_rejects_wrong_public_key(self):
        """Verification fails against a different keypair's public key."""
        private_pem, _ = clone.generate_signing_keypair()
        _, other_public_pem = clone.generate_signing_keypair()
        signature = clone.sign(private_pem, b"hello world")

        self.assertFalse(
            clone.verify(other_public_pem, b"hello world", signature)
        )

    def test_is_locked_clone_detection(self):
        """is_locked_clone is true only once clone.json exists."""
        with tempfile.TemporaryDirectory() as home:
            self.assertFalse(clone.is_locked_clone(home))

            clone.write_clone_meta(home, {"clone_id": "x"})

            self.assertTrue(clone.is_locked_clone(home))

    def test_read_clone_meta_malformed_raises(self):
        """A missing or unparseable clone.json raises CloneError."""
        with tempfile.TemporaryDirectory() as home:
            with self.assertRaises(clone.CloneError):
                clone.read_clone_meta(home)

            with open(os.path.join(home, "clone.json"), "w") as f:
                f.write("not json")

            with self.assertRaises(clone.CloneError):
                clone.read_clone_meta(home)

    def test_clone_key_file_roundtrip(self):
        """A signing private key written encrypted reads back correctly."""
        with tempfile.TemporaryDirectory() as home:
            key = self._key("hunter2")
            private_pem, _ = clone.generate_signing_keypair()

            clone.write_clone_key(home, key, private_pem)

            self.assertEqual(clone.read_clone_key(home, key), private_pem)


def _make_clone_bundle(
    home, password, no_password=None, certificate_enabled=None
):
    """Build a minimal locked-clone directory directly via clone.py's
    primitives (not the real mint tool), for bridge/CLI tests that
    only need to exercise the lock/unlock mechanics -- an empty
    ``modules/`` directory is enough for ``_open_home`` to succeed.

    ``no_password``/``certificate_enabled`` default to ``None``,
    meaning "don't write this field at all" -- a bundle minted before
    either field existed -- so the default call here doubles as
    coverage of ``get_lock_state``/``generate_certificate``'s own
    safe fallback for an older bundle. Passed as an actual ``bool``,
    the field is written explicitly instead.
    """
    os.makedirs(os.path.join(home, "modules"), exist_ok=True)

    salt = os.urandom(16)
    key = clone.derive_key(password, salt, iterations=1000)
    clone_id = clone.new_clone_id()
    private_pem, public_pem = clone.generate_signing_keypair()

    meta = {
        "clone_id": clone_id,
        "plan_id": "demo",
        "minted_at": 0,
        "kdf": {
            "algorithm": "pbkdf2_hmac_sha256",
            "iterations": 1000,
            "salt": base64.b64encode(salt).decode("ascii"),
        },
        "verifier": clone.make_verifier(key, clone_id),
        "signing_public_key": public_pem.decode("ascii"),
    }
    if no_password is not None:
        meta["no_password"] = no_password
    if certificate_enabled is not None:
        meta["certificate_enabled"] = certificate_enabled

    clone.write_clone_meta(home, meta)
    clone.write_clone_key(home, key, private_pem)

    return clone_id


class BridgeLockedCloneTests(unittest.TestCase):
    """Tests for Api's lock-gate mechanics (is_clone/authenticated/
    unlock, and that restricted methods refuse both before and after
    auth).
    """

    def setUp(self):
        """A fresh locked-clone bundle, password 'hunter2'."""
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name
        _make_clone_bundle(self.home, "hunter2")

    def tearDown(self):
        """Remove the temp bundle."""
        self.tmp.cleanup()

    def test_lock_state_before_auth(self):
        """A fresh locked clone reports is_clone True, authenticated
        False, and the pre-this-feature defaults (a password is
        required, certificates are available) since this bundle
        predates both fields.
        """
        api = Api(None, None, home=self.home)

        self.assertEqual(
            api.get_lock_state(),
            {
                "is_clone": True,
                "authenticated": False,
                "no_password": False,
                "certificate_enabled": True,
            },
        )

    def test_lock_state_surfaces_no_password_and_certificate_fields(self):
        """A clone explicitly minted with no_password/certificate_enabled
        reports both, correctly, before any password is verified --
        the whole point of these being plaintext in clone.json.
        """
        with tempfile.TemporaryDirectory() as home:
            _make_clone_bundle(
                home,
                "",
                no_password=True,
                certificate_enabled=False,
            )
            api = Api(None, None, home=home)

            state = api.get_lock_state()
            self.assertTrue(state["no_password"])
            self.assertFalse(state["certificate_enabled"])
            self.assertFalse(state["authenticated"])  # still pre-auth

    def test_generate_certificate_refused_when_disabled(self):
        """A clone minted with certificate_enabled False refuses
        generate_certificate even once authenticated -- is_clone and
        authenticated alone are no longer enough.
        """
        with tempfile.TemporaryDirectory() as home:
            _make_clone_bundle(
                home, "", no_password=True, certificate_enabled=False
            )
            api = Api(None, None, home=home)

            result = api.unlock("")
            self.assertTrue(result["ok"])

            result = api.generate_certificate()
            self.assertFalse(result["ok"])
            self.assertIn("disabled", result["error"])

    def test_store_touching_methods_raise_locked_error_pre_auth(self):
        """Any method touching store/lib raises LockedError before
        unlock() succeeds.
        """
        api = Api(None, None, home=self.home)

        with self.assertRaises(LockedError):
            api.get_current()
        with self.assertRaises(LockedError):
            api.get_plan()

    def test_unlock_wrong_password_fails_cleanly(self):
        """A wrong password is refused without raising."""
        api = Api(None, None, home=self.home)
        result = api.unlock("wrong")

        self.assertFalse(result["ok"])
        self.assertFalse(api.authenticated)

    def test_unlock_right_password_succeeds_then_practice_works(self):
        """The right password authenticates, and normal practice
        calls (get_current/get_plan) then work.
        """
        api = Api(None, None, home=self.home)
        result = api.unlock("hunter2")

        self.assertTrue(result["ok"])
        self.assertTrue(api.authenticated)
        self.assertIsNone(api.get_current())  # no goals set
        self.assertEqual(api.get_plan(), [])

    def test_restricted_methods_refuse_before_and_after_auth(self):
        """The 12 goal/plan/home/module methods refuse whether or not
        the password has been entered yet.
        """
        api = Api(None, None, home=self.home)

        for before in (True, False):
            if not before:
                api.unlock("hunter2")

            self.assertFalse(api.add_goal("x")["ok"])
            self.assertFalse(api.remove_goal("x")["ok"])
            self.assertFalse(api.set_pool_goal("x", 2)["ok"])
            self.assertFalse(api.remove_pool_goal("x")["ok"])
            self.assertFalse(api.clear_pool_goals()["ok"])
            self.assertFalse(api.new_plan("x")["ok"])
            self.assertFalse(api.save_plan("x")["ok"])
            self.assertFalse(api.use_plan("x")["ok"])
            self.assertFalse(api.copy_plan("x", "y")["ok"])
            self.assertFalse(api.delete_plan("x")["ok"])
            self.assertFalse(api.change_home("/tmp")["ok"])
            self.assertFalse(api.save_module_settings([], True)["ok"])

    def test_change_home_to_an_ordinary_dir_still_refused(self):
        """change_home is refused even toward a perfectly normal,
        unlocked target directory.
        """
        api = Api(None, None, home=self.home)
        api.unlock("hunter2")

        with tempfile.TemporaryDirectory() as other:
            result = api.change_home(other)

            self.assertFalse(result["ok"])
            self.assertEqual(result["home"], self.home)

    def test_unlocked_session_change_home_onto_a_locked_target_fails_cleanly(
        self,
    ):
        """An ordinary session's change_home, pointed at a locked
        clone, fails cleanly rather than crashing on a JSON-decode
        error.
        """
        with tempfile.TemporaryDirectory() as ordinary:
            store = Store(ordinary)
            lib = load_library(default_paths(ordinary))
            api = Api(lib, store)

            result = api.change_home(self.home)

            self.assertFalse(result["ok"])
            self.assertIn("password-locked clone", result["error"])

    def test_open_clone_switches_an_ordinary_session_into_pending_clone(
        self,
    ):
        """An ordinary session's open_clone, pointed at a real locked
        clone directory, resets it into the same pending-password
        state a CLI `--home <clone> gui` launch starts in -- and
        unlock() then works normally from there.
        """
        with tempfile.TemporaryDirectory() as ordinary:
            store = Store(ordinary)
            lib = load_library(default_paths(ordinary))
            api = Api(lib, store)

            result = api.open_clone(self.home)

            self.assertTrue(result["ok"])
            self.assertTrue(api.is_clone)
            self.assertFalse(api.authenticated)
            self.assertIsNone(api._lib)
            self.assertIsNone(api._store)
            self.assertEqual(api.home, self.home)

            unlock_result = api.unlock("hunter2")

            self.assertTrue(unlock_result["ok"])
            self.assertTrue(api.authenticated)
            self.assertIsNone(api.get_current())  # no goals set

    def test_open_clone_refused_for_a_non_clone_directory(self):
        """open_clone refuses a perfectly ordinary directory rather
        than treating it as a (nonsensical) password-less unlock.
        """
        with tempfile.TemporaryDirectory() as ordinary_session, tempfile.TemporaryDirectory() as not_a_clone:
            store = Store(ordinary_session)
            lib = load_library(default_paths(ordinary_session))
            api = Api(lib, store)

            result = api.open_clone(not_a_clone)

            self.assertFalse(result["ok"])
            self.assertIn("not a locked clone", result["error"])
            self.assertFalse(api.is_clone)

    def test_open_clone_refused_from_within_a_clone_session(self):
        """A locked clone session can't open_clone into another one --
        the same "home is fixed once entered" rule as everything
        else a clone refuses.
        """
        api = Api(None, None, home=self.home)
        api.unlock("hunter2")

        with tempfile.TemporaryDirectory() as other_clone:
            _make_clone_bundle(other_clone, "otherpass")

            result = api.open_clone(other_clone)

            self.assertFalse(result["ok"])
            self.assertIn("already a locked clone", result["error"])
            self.assertEqual(api.home, self.home)

    def test_save_mastery_settings_refused_for_a_locked_clone(self):
        """save_mastery_settings is refused for a locked clone, both
        before and after the password is entered.
        """
        api = Api(None, None, home=self.home)

        self.assertFalse(api.save_mastery_settings(1, True)["ok"])

        api.unlock("hunter2")

        self.assertFalse(api.save_mastery_settings(1, True)["ok"])

    def test_save_handwritten_similarity_settings_refused_for_a_locked_clone(
        self,
    ):
        """save_handwritten_similarity_settings is refused for a
        locked clone, both before and after the password is entered.
        """
        api = Api(None, None, home=self.home)

        self.assertFalse(api.save_handwritten_similarity_settings(80)["ok"])

        api.unlock("hunter2")

        self.assertFalse(api.save_handwritten_similarity_settings(80)["ok"])

    def test_save_code_handwritten_settings_refused_for_a_locked_clone(self):
        """save_code_handwritten_settings is refused for a locked
        clone, both before and after the password is entered.
        """
        api = Api(None, None, home=self.home)

        self.assertFalse(
            api.save_code_handwritten_settings({"output": 1})["ok"]
        )

        api.unlock("hunter2")

        self.assertFalse(
            api.save_code_handwritten_settings({"output": 1})["ok"]
        )

    def test_save_practice_mode_refused_for_a_locked_clone(self):
        """save_practice_mode is refused for a locked clone, both
        before and after the password is entered.
        """
        api = Api(None, None, home=self.home)

        self.assertFalse(api.save_practice_mode(True)["ok"])

        api.unlock("hunter2")

        self.assertFalse(api.save_practice_mode(True)["ok"])

    def test_save_mc_randomize_refused_for_a_locked_clone(self):
        """save_mc_randomize is refused for a locked clone, both
        before and after the password is entered.
        """
        api = Api(None, None, home=self.home)

        self.assertFalse(api.save_mc_randomize(True)["ok"])

        api.unlock("hunter2")

        self.assertFalse(api.save_mc_randomize(True)["ok"])

    def test_save_learn_more_settings_refused_for_a_locked_clone(self):
        """save_learn_more_settings is refused for a locked clone,
        both before and after the password is entered.
        """
        api = Api(None, None, home=self.home)

        self.assertFalse(api.save_learn_more_settings(True, True)["ok"])

        api.unlock("hunter2")

        self.assertFalse(api.save_learn_more_settings(True, True)["ok"])

    def test_save_type_mix_settings_refused_for_a_locked_clone(self):
        """save_type_mix_settings is refused for a locked clone, both
        before and after the password is entered.
        """
        api = Api(None, None, home=self.home)

        self.assertFalse(
            api.save_type_mix_settings({"output": {"code": 1}})["ok"]
        )

        api.unlock("hunter2")

        self.assertFalse(
            api.save_type_mix_settings({"output": {"code": 1}})["ok"]
        )

    def test_generate_certificate_requires_a_clone(self):
        """An ordinary (non-clone) Api refuses to generate one."""
        with tempfile.TemporaryDirectory() as ordinary:
            store = Store(ordinary)
            lib = load_library(default_paths(ordinary))
            api = Api(lib, store)

            result = api.generate_certificate()

            self.assertFalse(result["ok"])

    def test_generate_certificate_signs_current_mastery(self):
        """A generated certificate verifies under the clone's own
        public key and lists exactly its mastered questions.
        """

        class _FakeSaveWindow:
            """Returns a fixed save path instead of a real dialog."""

            def __init__(self, path):
                self.path = path

            def create_file_dialog(self, **kwargs):
                return [self.path]

        # Seed one real, single-attempt-mastery question (encrypted,
        # like a real mint'd module) so mastered_set() has something
        # to report.
        meta = clone.read_clone_meta(self.home)
        bundle_key = clone.derive_key(
            "hunter2",
            base64.b64decode(meta["kdf"]["salt"]),
            meta["kdf"]["iterations"],
        )

        module_dir = os.path.join(self.home, "modules", "demo")
        os.makedirs(os.path.join(module_dir, "questions"))
        with open(os.path.join(module_dir, "module.json"), "wb") as f:
            f.write(
                clone.encrypt_bytes(
                    bundle_key, json.dumps({"name": "demo"}).encode("utf-8")
                )
            )
        with open(os.path.join(module_dir, "questions", "q1.md"), "wb") as f:
            f.write(
                clone.encrypt_bytes(
                    bundle_key,
                    (
                        "---\nid: demo.q1\ntype: short\nmastery: 1\n"
                        "answer: 4\n---\nWhat is 2+2?\n"
                    ).encode("utf-8"),
                )
            )

        api = Api(None, None, home=self.home)
        api.unlock("hunter2")
        api._store.record("demo.q1", "correct")

        with tempfile.TemporaryDirectory() as out:
            save_path = os.path.join(out, "cert.png")
            api._window = _FakeSaveWindow(save_path)

            result = api.generate_certificate()

            self.assertTrue(result["ok"])
            self.assertEqual(result["path"], save_path)

            public_pem = api.clone_meta["signing_public_key"].encode("ascii")
            envelope = badge.read_envelope_from_png(save_path)
            payload_bytes, signature = badge.decode_envelope(envelope)

            self.assertTrue(clone.verify(public_pem, payload_bytes, signature))

            payload = json.loads(payload_bytes)
            self.assertEqual(payload["mastered"], ["demo.q1"])


class BadgeTests(unittest.TestCase):
    """Tests for pblearn.badge's payload/envelope/PNG round trips."""

    def test_payload_is_anonymous_and_sorted(self):
        """build_payload carries no PII and sorts the mastered list."""
        payload = badge.build_payload(
            "clone-1", "demo-plan", ["b", "a"], timestamp=123.0
        )

        self.assertEqual(
            payload,
            {
                "clone_id": "clone-1",
                "plan_id": "demo-plan",
                "mastered": ["a", "b"],
                "mastered_concepts": [],
                "timestamp": 123.0,
                "settings": {},
                "practice_mode": False,
            },
        )

    def test_payload_carries_given_settings(self):
        """build_payload embeds the given settings dict verbatim."""
        payload = badge.build_payload(
            "clone-1",
            "demo-plan",
            ["a"],
            timestamp=123.0,
            settings={"mastery.override": "1"},
        )

        self.assertEqual(payload["settings"], {"mastery.override": "1"})

    def test_payload_carries_practice_mode_flag(self):
        """build_payload's practice_mode field is explicit and
        boolean-coerced, independent of whatever raw string
        ``settings`` happens to carry.
        """
        payload = badge.build_payload(
            "clone-1", "demo-plan", ["a"], timestamp=123.0, practice_mode=True
        )

        self.assertTrue(payload["practice_mode"])

    def test_canonical_bytes_is_deterministic(self):
        """The same payload always serializes to the same bytes."""
        payload = badge.build_payload("x", "y", ["a", "b"], timestamp=1.0)

        self.assertEqual(
            badge.canonical_bytes(payload), badge.canonical_bytes(payload)
        )

    def test_envelope_roundtrip(self):
        """encode_envelope/decode_envelope round-trip exactly."""
        payload_bytes = b"some payload bytes"
        signature = b"some signature bytes"

        envelope = badge.encode_envelope(payload_bytes, signature)
        decoded_payload, decoded_signature = badge.decode_envelope(envelope)

        self.assertEqual(decoded_payload, payload_bytes)
        self.assertEqual(decoded_signature, signature)

    def test_decode_malformed_envelope_raises(self):
        """A string with no '.' separator is rejected cleanly."""
        with self.assertRaises(ValueError):
            badge.decode_envelope("not-an-envelope")

    def test_sign_envelope_verifies(self):
        """A signed envelope's signature verifies under the matching
        public key.
        """
        private_pem, public_pem = clone.generate_signing_keypair()
        payload = badge.build_payload("x", "y", ["a"], timestamp=1.0)
        payload_bytes = badge.canonical_bytes(payload)

        envelope = badge.sign_envelope(payload_bytes, private_pem)
        decoded_payload, signature = badge.decode_envelope(envelope)

        self.assertTrue(clone.verify(public_pem, decoded_payload, signature))

    def test_render_png_roundtrips_through_tEXt_chunk(self):
        """A rendered certificate's embedded envelope reads back
        exactly, and the file is a real, nonzero-size PNG.
        """
        private_pem, public_pem = clone.generate_signing_keypair()
        payload = badge.build_payload(
            "clone-1", "demo-plan", ["py.print"], timestamp=1700000000.0
        )
        payload_bytes = badge.canonical_bytes(payload)
        envelope = badge.sign_envelope(payload_bytes, private_pem)

        with tempfile.TemporaryDirectory() as out:
            path = os.path.join(out, "cert.png")
            badge.render_png(envelope, payload, path)

            self.assertGreater(os.path.getsize(path), 0)
            self.assertEqual(badge.read_envelope_from_png(path), envelope)

    def test_read_envelope_from_non_certificate_png_raises(self):
        """A plain PNG with no embedded envelope raises cleanly."""
        from PIL import Image

        with tempfile.TemporaryDirectory() as out:
            path = os.path.join(out, "plain.png")
            Image.new("RGB", (4, 4), "white").save(path)

            with self.assertRaises(ValueError):
                badge.read_envelope_from_png(path)


class MintTests(unittest.TestCase):
    """Tests for pblearn.mint's clone-bundle creation."""

    def setUp(self):
        """A teacher home with a real plan built from the bundled
        intro_python module, plus a throwaway output directory.
        """
        self.teacher_home = tempfile.TemporaryDirectory()
        self.out = tempfile.TemporaryDirectory()
        self.store = Store(self.teacher_home.name)
        self.lib = load_library(default_paths(self.teacher_home.name))
        self.store.goals.append("2 of output")
        self.store.save_plan("demo-plan")

    def tearDown(self):
        """Remove the temp directories."""
        self.teacher_home.cleanup()
        self.out.cleanup()

    def _mint(self, count=1, **kwargs):
        """Run mint against the teacher home/plan; return the roster
        rows it produced.
        """
        a = Namespace(
            plan="demo-plan",
            out=self.out.name,
            count=count,
            roster=os.path.join(self.out.name, "roster.json"),
            passwords_file=None,
            zip=False,
            no_password=False,
            no_certificate=False,
        )
        for k, v in kwargs.items():
            setattr(a, k, v)

        out = []
        code = mint.run_mint(a, self.lib, self.store, out.append)

        self.assertEqual(code, 0)

        with open(a.roster, encoding="utf-8") as f:
            return json.load(f)

    def test_mints_unique_clone_ids(self):
        """Each minted clone gets its own, distinct clone_id."""
        rows = self._mint(count=3)

        self.assertEqual(len(rows), 3)
        self.assertEqual(len({r["clone_id"] for r in rows}), 3)

    def test_bundle_opens_with_the_right_plan_and_goals(self):
        """A minted bundle's Store, opened with its derived key, has
        the same plan/goals the teacher built.
        """
        row = self._mint()[0]
        salt = base64.b64decode(
            clone.read_clone_meta(row["bundle_path"])["kdf"]["salt"]
        )
        key = clone.derive_key(row["password"], salt, clone.KDF_ITERATIONS)

        reopened = Store(row["bundle_path"], key=key)

        self.assertEqual(reopened.goals, ["2 of output"])
        self.assertEqual(reopened.active, "demo-plan")

    def test_frozen_modules_contain_the_expected_question_files(self):
        """The bundle's modules/ directory physically contains the
        intro_python question files the plan needs -- encrypted, not
        plain text.
        """
        row = self._mint()[0]

        frozen = glob.glob(
            os.path.join(
                row["bundle_path"], "modules", "intro_python", "questions"
            )
            + "/*.md"
        )

        self.assertTrue(len(frozen) > 0)

        with open(frozen[0], "rb") as f:
            raw = f.read()

        self.assertNotIn(b"id:", raw)
        self.assertNotIn(b"answer", raw)

    def test_frozen_module_files_decrypt_with_the_right_key(self):
        """A minted bundle's modules/ load correctly through Library
        once given the derived key -- the real question content (not
        just the file structure) survives the round trip.
        """
        row = self._mint()[0]
        salt = base64.b64decode(
            clone.read_clone_meta(row["bundle_path"])["kdf"]["salt"]
        )
        key = clone.derive_key(row["password"], salt, clone.KDF_ITERATIONS)

        lib = load_library(
            [os.path.join(row["bundle_path"], "modules")], key=key
        )

        self.assertIn("py.print", lib.questions)
        self.assertEqual(lib.questions["py.print"].type, "code")

    def test_frozen_module_files_reject_the_wrong_key(self):
        """Loading a minted bundle's modules/ with the wrong key fails
        cleanly, not with a raw decode/JSON error.
        """
        row = self._mint()[0]
        wrong_key = clone.derive_key(
            "not-the-password", os.urandom(16), clone.KDF_ITERATIONS
        )

        with self.assertRaises(clone.CloneError):
            load_library(
                [os.path.join(row["bundle_path"], "modules")],
                key=wrong_key,
            )

    def test_unlock_through_api_sees_real_decrypted_questions(self):
        """End to end: a freshly minted, encrypted bundle unlocks and
        practice works against its real (decrypted) content.
        """
        row = self._mint()[0]
        api = Api(None, None, home=row["bundle_path"])

        result = api.unlock(row["password"])
        self.assertTrue(result["ok"])

        current = api.get_current()
        self.assertIsNotNone(current)
        self.assertIn(current["id"], ("py.print", "py.print2"))

    def test_roster_merges_across_separate_mint_runs(self):
        """A second mint run appends to the existing roster instead of
        overwriting it.
        """
        self._mint(count=1)
        rows = self._mint(count=2)

        self.assertEqual(len(rows), 3)

    def test_frozen_settings_apply_after_unlock(self):
        """A clone minted while the teacher's own .pblearnrc has
        mastery/pool/struggle overrides set unlocks with those same
        values in effect -- not compiled defaults -- via Api.unlock.
        """
        with open(os.path.join(self.teacher_home.name, ".pblearnrc"), "w") as f:
            f.write(
                "mastery.override: 1\n"
                "pool.require_full: true\n"
                "struggle.threshold: 1\n"
                "struggle.clear: 1\n"
            )

        row = self._mint()[0]
        api = Api(None, None, home=row["bundle_path"])
        result = api.unlock(row["password"])

        self.assertTrue(result["ok"])
        self.assertEqual(api._lib.mastery_override, 1)
        self.assertTrue(api._lib.require_full_pools)
        self.assertEqual(api._store.struggle_threshold, 1)
        self.assertEqual(api._store.struggle_clear, 1)

    def test_frozen_settings_default_when_teacher_rc_is_unset(self):
        """A clone minted with no teacher-side .pblearnrc at all
        unlocks with the usual compiled defaults, same as before this
        feature existed.
        """
        row = self._mint()[0]
        api = Api(None, None, home=row["bundle_path"])
        result = api.unlock(row["password"])

        self.assertTrue(result["ok"])
        self.assertIsNone(api._lib.mastery_override)
        self.assertFalse(api._lib.require_full_pools)
        self.assertEqual(api._store.struggle_threshold, STRUGGLE_THRESHOLD)
        self.assertEqual(api._store.struggle_clear, STRUGGLE_CLEAR)

    def test_unlock_rejects_corrupted_frozen_settings(self):
        """A schema_version 2 bundle whose frozen_settings has been
        tampered with (edited without the password) fails to unlock
        cleanly, instead of silently falling back to defaults.
        """
        row = self._mint()[0]
        meta = clone.read_clone_meta(row["bundle_path"])
        meta["frozen_settings"] = "not-a-valid-token"
        clone.write_clone_meta(row["bundle_path"], meta)

        api = Api(None, None, home=row["bundle_path"])
        result = api.unlock(row["password"])

        self.assertFalse(result["ok"])
        self.assertIn("corrupt", result["error"])

    def test_unlock_rejects_missing_frozen_settings(self):
        """Deleting frozen_settings outright from a schema_version 2
        bundle is a hard error too, not a silent, student-favorable
        fall back to looser compiled defaults.
        """
        row = self._mint()[0]
        meta = clone.read_clone_meta(row["bundle_path"])
        del meta["frozen_settings"]
        clone.write_clone_meta(row["bundle_path"], meta)

        api = Api(None, None, home=row["bundle_path"])
        result = api.unlock(row["password"])

        self.assertFalse(result["ok"])
        self.assertIn("corrupt", result["error"])

    def test_old_schema_bundle_still_unlocks_with_defaults(self):
        """A bundle with no schema_version at all (as every clone
        minted before this feature looked) is unaffected -- it keeps
        unlocking with compiled defaults, not refused.
        """
        row = self._mint()[0]
        meta = clone.read_clone_meta(row["bundle_path"])
        del meta["schema_version"]
        del meta["frozen_settings"]
        clone.write_clone_meta(row["bundle_path"], meta)

        api = Api(None, None, home=row["bundle_path"])
        result = api.unlock(row["password"])

        self.assertTrue(result["ok"])
        self.assertIsNone(api._lib.mastery_override)
        self.assertEqual(api._store.struggle_threshold, STRUGGLE_THRESHOLD)

    def test_plan_active_mints_from_current_unsaved_goals(self):
        """--plan active mints from store.goals directly, without
        needing a saved plan at all.
        """
        self.store.goals[:] = ["py.print"]
        a = Namespace(
            plan="active",
            out=self.out.name,
            count=1,
            roster=os.path.join(self.out.name, "roster.json"),
            passwords_file=None,
            zip=False,
            no_password=False,
            no_certificate=False,
        )
        out = []
        code = mint.run_mint(a, self.lib, self.store, out.append)
        self.assertEqual(code, 0)

        with open(a.roster, encoding="utf-8") as f:
            row = json.load(f)[0]

        salt = base64.b64decode(
            clone.read_clone_meta(row["bundle_path"])["kdf"]["salt"]
        )
        key = clone.derive_key(row["password"], salt, clone.KDF_ITERATIONS)
        reopened = Store(row["bundle_path"], key=key)
        self.assertEqual(reopened.goals, ["py.print"])

    def test_a_saved_plan_literally_named_active_wins(self):
        """A real saved plan named "active" takes precedence over the
        active-goals sentinel.
        """
        self.store.goals[:] = ["py.print"]
        self.store.plans["active"] = ["py.types"]

        self.assertEqual(
            mint._resolve_goals(self.store, "active"), ["py.types"]
        )

    def test_mint_clones_raises_for_zero_reachable_modules(self):
        """mint_clones raises MintError, not a crash or a silent
        success, when the plan resolves to no modules at all -- here,
        "active" with no current goals set.
        """
        self.store.goals[:] = []

        with self.assertRaises(mint.MintError):
            mint.mint_clones(self.lib, self.store, "active", self.out.name, 1)

    def test_mint_clones_raises_when_passwords_run_out(self):
        """mint_clones raises MintError, not a partial, unreported
        success, when the passwords file runs out early."""
        passwords_file = os.path.join(self.out.name, "passwords.txt")
        with open(passwords_file, "w", encoding="utf-8") as f:
            f.write("onlyone\n")

        with self.assertRaises(mint.MintError):
            mint.mint_clones(
                self.lib,
                self.store,
                "demo-plan",
                self.out.name,
                2,
                passwords_file=passwords_file,
            )

    def test_unknown_plan_name_is_reported_without_minting(self):
        """An unknown --plan is a clean error, nothing gets created."""
        a = Namespace(
            plan="no-such-plan",
            out=self.out.name,
            count=1,
            roster=os.path.join(self.out.name, "roster.json"),
            passwords_file=None,
            zip=False,
            no_password=False,
            no_certificate=False,
        )
        out = []
        code = mint.run_mint(a, self.lib, self.store, out.append)

        self.assertEqual(code, 1)
        self.assertIn("unknown", out[0])
        self.assertEqual(os.listdir(self.out.name), [])

    def test_no_password_mint_has_null_password_and_disabled_certificate(
        self,
    ):
        """--no-password mints with a null roster password (not the
        literal empty string) and forces certificate_enabled off,
        even though certificate_enabled wasn't itself requested.
        """
        row = self._mint(no_password=True)[0]

        self.assertIsNone(row["password"])
        self.assertTrue(row["no_password"])
        self.assertFalse(row["certificate_enabled"])

        meta = clone.read_clone_meta(row["bundle_path"])
        self.assertTrue(meta["no_password"])
        self.assertFalse(meta["certificate_enabled"])

    def test_no_password_bundle_unlocks_with_empty_password(self):
        """A --no-password bundle really was minted with a fixed,
        known (empty-string) password -- not skipped encryption --
        so the GUI's own automatic ``unlock("")`` succeeds.
        """
        row = self._mint(no_password=True)[0]
        api = Api(None, None, home=row["bundle_path"])

        result = api.unlock("")

        self.assertTrue(result["ok"])
        self.assertTrue(api.authenticated)

    def test_no_password_rejects_a_passwords_file(self):
        """Combining --no-password with --passwords-file is a clean
        error (the file would otherwise be silently ignored), not a
        silent no-op.
        """
        passwords_file = os.path.join(self.out.name, "passwords.txt")
        with open(passwords_file, "w", encoding="utf-8") as f:
            f.write("somepassword\n")

        with self.assertRaises(mint.MintError):
            mint.mint_clones(
                self.lib,
                self.store,
                "demo-plan",
                self.out.name,
                1,
                passwords_file=passwords_file,
                no_password=True,
            )

    def test_no_certificate_alone_keeps_a_real_password(self):
        """--no-certificate without --no-password only disables the
        certificate -- the password stays a real, per-clone secret,
        not forced empty.
        """
        row = self._mint(no_certificate=True)[0]

        self.assertIsNotNone(row["password"])
        self.assertFalse(row["no_password"])
        self.assertFalse(row["certificate_enabled"])

    def test_cli_reports_no_password_and_disabled_certificate(self):
        """pblearn mint --no-password's own console output says so
        plainly, rather than printing a password that doesn't mean
        anything.
        """
        a = Namespace(
            plan="demo-plan",
            out=self.out.name,
            count=1,
            roster=os.path.join(self.out.name, "roster.json"),
            passwords_file=None,
            zip=False,
            no_password=True,
            no_certificate=False,
        )
        out = []
        code = mint.run_mint(a, self.lib, self.store, out.append)

        self.assertEqual(code, 0)
        joined = "\n".join(out)
        self.assertIn("no password", joined)
        self.assertIn("Certificates are disabled", joined)


class BridgeMintTests(unittest.TestCase):
    """Tests for Api.mint_clones -- the GUI entry point to the same
    mint_clones() MintTests already exercises directly.
    """

    def setUp(self):
        """A teacher home with a real plan, matching MintTests' own
        fixture -- the active goals already set (not just saved
        under a name), so "active" resolves them directly.
        """
        self.teacher_home = tempfile.TemporaryDirectory()
        self.out = tempfile.TemporaryDirectory()
        self.store = Store(self.teacher_home.name)
        self.lib = load_library(default_paths(self.teacher_home.name))
        self.store.goals.append("2 of output")

    def tearDown(self):
        """Remove the temp directories."""
        self.teacher_home.cleanup()
        self.out.cleanup()

    def test_mint_clones_mints_the_requested_count(self):
        """Api.mint_clones mints the right number of distinct clones
        and writes the roster inside out_dir, regardless of the
        GUI process's own current working directory.
        """
        api = Api(self.lib, self.store)

        result = api.mint_clones(3, self.out.name)

        self.assertTrue(result["ok"])
        self.assertEqual(len(result["rows"]), 3)
        self.assertEqual(len({row["clone_id"] for row in result["rows"]}), 3)
        self.assertEqual(
            result["roster_path"],
            os.path.join(self.out.name, mint.DEFAULT_ROSTER),
        )

        with open(result["roster_path"], encoding="utf-8") as f:
            roster = json.load(f)
        self.assertEqual(len(roster), 3)

    def test_mint_clones_refused_for_a_locked_clone(self):
        """A locked clone refuses to mint, the same category as
        save_module_settings.
        """
        meta = {
            "clone_id": "x",
            "kdf": {"iterations": 1, "salt": "x"},
            "verifier": "x",
        }
        clone.write_clone_meta(self.teacher_home.name, meta)
        api = Api(self.lib, self.store, home=self.teacher_home.name)

        result = api.mint_clones(1, self.out.name)

        self.assertFalse(result["ok"])

    def test_mint_clones_reports_a_clean_error_for_no_goals(self):
        """A plan with no goals set surfaces MintError as {"ok":
        False, "error": ...}, not a raised exception.
        """
        empty_store = Store(tempfile.mkdtemp())
        api = Api(self.lib, empty_store)

        result = api.mint_clones(1, self.out.name)

        self.assertFalse(result["ok"])
        self.assertIn("no modules", result["error"])
        self.assertEqual(result["rows"], [])

    def test_mint_clones_no_password_from_the_gui(self):
        """Api.mint_clones(no_password=True) produces a bundle whose
        roster row has a null password and a disabled certificate,
        the same as the CLI's own --no-password.
        """
        api = Api(self.lib, self.store)

        result = api.mint_clones(1, self.out.name, no_password=True)

        self.assertTrue(result["ok"])
        row = result["rows"][0]
        self.assertIsNone(row["password"])
        self.assertTrue(row["no_password"])
        self.assertFalse(row["certificate_enabled"])

    def test_mint_clones_uses_a_passwords_file_in_order(self):
        """passwords_file, if given, assigns passwords in file order
        instead of generating random ones."""
        passwords_file = os.path.join(self.out.name, "passwords.txt")
        with open(passwords_file, "w", encoding="utf-8") as f:
            f.write("first-pw\nsecond-pw\n")

        api = Api(self.lib, self.store)

        result = api.mint_clones(
            2, self.out.name, passwords_file=passwords_file
        )

        self.assertTrue(result["ok"])
        self.assertEqual(
            [row["password"] for row in result["rows"]],
            ["first-pw", "second-pw"],
        )

    def test_mint_clones_reports_a_clean_error_when_passwords_run_out(self):
        """Running out of passwords before count is reached surfaces
        MintError as {"ok": False, "error": ...}, not a crash, and
        nothing from this run is left in the roster.
        """
        passwords_file = os.path.join(self.out.name, "passwords.txt")
        with open(passwords_file, "w", encoding="utf-8") as f:
            f.write("only-one\n")

        api = Api(self.lib, self.store)

        result = api.mint_clones(
            2, self.out.name, passwords_file=passwords_file
        )

        self.assertFalse(result["ok"])
        self.assertIn("ran out of passwords", result["error"])


class VerifyTests(unittest.TestCase):
    """Tests for pblearn.verify / the 'pblearn verify' subcommand."""

    def setUp(self):
        """A signed certificate and a matching one-row roster, both
        on disk, plus the signing keypair for building a tampered
        variant.
        """
        self.tmp = tempfile.TemporaryDirectory()
        self.private_pem, self.public_pem = clone.generate_signing_keypair()
        self.payload = badge.build_payload(
            "clone-1", "demo-plan", ["demo.q1"], timestamp=1700000000.0
        )
        payload_bytes = badge.canonical_bytes(self.payload)
        self.envelope = badge.sign_envelope(payload_bytes, self.private_pem)

        self.badge_path = os.path.join(self.tmp.name, "cert.png")
        badge.render_png(self.envelope, self.payload, self.badge_path)

        self.roster_path = os.path.join(self.tmp.name, "roster.json")
        with open(self.roster_path, "w", encoding="utf-8") as f:
            json.dump(
                [
                    {
                        "clone_id": "clone-1",
                        "public_key": self.public_pem.decode("ascii"),
                    }
                ],
                f,
            )

    def tearDown(self):
        """Remove the temp directory."""
        self.tmp.cleanup()

    def _cli(self, *args):
        """Run the CLI with no --home involvement; return (code, out)."""
        io = ScriptIO([])
        code = main(["verify"] + list(args), io)

        return code, "\n".join(io.out)

    def test_verify_certificate_function_returns_a_dict_not_a_print(self):
        """verify.verify_certificate() itself never prints or raises
        -- it returns {"ok", "error", "payload"}, the shape both
        run_verify (CLI) and Api.verify_certificate (GUI) build on.
        """
        result = verify.verify_certificate(
            envelope=self.envelope, roster_path=self.roster_path
        )

        self.assertTrue(result["ok"])
        self.assertIsNone(result["error"])
        self.assertEqual(result["payload"]["clone_id"], "clone-1")

    def test_verify_certificate_function_resolves_from_a_badge_path(self):
        """Given badge_path instead of envelope, it reads and decodes
        the PNG itself, same as the CLI's --badge does.
        """
        result = verify.verify_certificate(
            badge_path=self.badge_path, roster_path=self.roster_path
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["payload"]["clone_id"], "clone-1")

    def test_verify_certificate_function_failure_modes(self):
        """Every failure mode returns {"ok": False, "error": "..."},
        never a raised exception.
        """
        cases = [
            # Malformed envelope.
            dict(envelope="not-an-envelope", roster_path=self.roster_path),
            # Roster that doesn't exist.
            dict(
                envelope=self.envelope,
                roster_path=os.path.join(self.tmp.name, "no-such.json"),
            ),
            # Neither envelope nor badge_path given.
            dict(roster_path=self.roster_path),
        ]

        for kwargs in cases:
            result = verify.verify_certificate(**kwargs)
            self.assertFalse(result["ok"])
            self.assertIsNotNone(result["error"])
            self.assertIsNone(result["payload"])

        tampered = self.envelope[:-5] + "XXXXX"
        result = verify.verify_certificate(
            envelope=tampered, roster_path=self.roster_path
        )
        self.assertFalse(result["ok"])
        self.assertIn("SIGNATURE INVALID", result["error"])

        unknown_clone_roster = os.path.join(self.tmp.name, "other.json")
        with open(unknown_clone_roster, "w", encoding="utf-8") as f:
            json.dump([], f)
        result = verify.verify_certificate(
            envelope=self.envelope, roster_path=unknown_clone_roster
        )
        self.assertFalse(result["ok"])
        self.assertIn("not found in roster", result["error"])

    def test_valid_badge_file_reports_the_claim(self):
        """A real, unmodified certificate PNG verifies and prints the
        plan and mastered list.
        """
        code, out = self._cli(
            "--badge", self.badge_path, "--roster", self.roster_path
        )

        self.assertEqual(code, 0)
        self.assertIn("Valid certificate", out)
        self.assertIn("demo-plan", out)
        self.assertIn("demo.q1", out)

    def test_settings_line_shown_only_when_present(self):
        """A certificate with a non-empty settings field prints a
        settings line; one without (this fixture's own default) does
        not.
        """
        code, out = self._cli(
            "--envelope", self.envelope, "--roster", self.roster_path
        )
        self.assertEqual(code, 0)
        self.assertNotIn("settings this was earned under", out)

        payload = badge.build_payload(
            "clone-1",
            "demo-plan",
            ["demo.q1"],
            timestamp=1700000000.0,
            settings={"mastery.override": "1"},
        )
        envelope = badge.sign_envelope(
            badge.canonical_bytes(payload), self.private_pem
        )

        code, out = self._cli(
            "--envelope", envelope, "--roster", self.roster_path
        )
        self.assertEqual(code, 0)
        self.assertIn("settings this was earned under", out)
        self.assertIn("mastery.override: 1", out)

    def test_practice_mode_warning_shown_only_when_set(self):
        """A certificate earned under practice_mode prints a
        prominent warning; one without (this fixture's own default)
        does not.
        """
        code, out = self._cli(
            "--envelope", self.envelope, "--roster", self.roster_path
        )
        self.assertEqual(code, 0)
        self.assertNotIn("PRACTICE MODE", out)

        payload = badge.build_payload(
            "clone-1",
            "demo-plan",
            ["demo.q1"],
            timestamp=1700000000.0,
            practice_mode=True,
        )
        envelope = badge.sign_envelope(
            badge.canonical_bytes(payload), self.private_pem
        )

        code, out = self._cli(
            "--envelope", envelope, "--roster", self.roster_path
        )
        self.assertEqual(code, 0)
        self.assertIn("PRACTICE MODE", out)

    def test_pasted_envelope_works_the_same_as_a_badge_file(self):
        """--envelope is equivalent to --badge for the same cert."""
        code, out = self._cli(
            "--envelope", self.envelope, "--roster", self.roster_path
        )

        self.assertEqual(code, 0)
        self.assertIn("Valid certificate", out)

    def test_tampered_envelope_is_rejected(self):
        """Flipping the envelope's tail invalidates the signature."""
        tampered = self.envelope[:-5] + "XXXXX"

        code, out = self._cli(
            "--envelope", tampered, "--roster", self.roster_path
        )

        self.assertEqual(code, 1)
        self.assertIn("SIGNATURE INVALID", out)

    def test_unknown_clone_id_is_reported(self):
        """A roster with no matching clone_id is a clean error."""
        other_roster = os.path.join(self.tmp.name, "other_roster.json")
        with open(other_roster, "w", encoding="utf-8") as f:
            json.dump([{"clone_id": "not-this-one", "public_key": "x"}], f)

        code, out = self._cli(
            "--envelope", self.envelope, "--roster", other_roster
        )

        self.assertEqual(code, 1)
        self.assertIn("not found in roster", out)

    def test_missing_badge_and_envelope_is_a_clean_error(self):
        """Neither --badge nor --envelope given is reported cleanly."""
        code, out = self._cli("--roster", self.roster_path)

        self.assertEqual(code, 1)
        self.assertIn("--badge", out)
        self.assertIn("--envelope", out)

    def test_valid_certificate_renders_the_mastered_concept_tree(self):
        """A certificate carrying a mastered-concept tree prints it
        as an indented tree, root first (no branch), nested children
        with the usual box-drawing.
        """
        payload = badge.build_payload(
            "clone-2",
            "demo-plan",
            ["demo.q1", "demo.q2"],
            mastered_concepts=[
                {
                    "name": "variables",
                    "children": [{"name": "output", "children": []}],
                }
            ],
            timestamp=1700000000.0,
        )
        envelope = badge.sign_envelope(
            badge.canonical_bytes(payload), self.private_pem
        )
        roster_path = os.path.join(self.tmp.name, "roster2.json")
        with open(roster_path, "w", encoding="utf-8") as f:
            json.dump(
                [
                    {
                        "clone_id": "clone-2",
                        "public_key": self.public_pem.decode("ascii"),
                    }
                ],
                f,
            )

        code, out = self._cli("--envelope", envelope, "--roster", roster_path)

        self.assertEqual(code, 0)
        self.assertIn("fully mastered concepts (end to start):", out)
        self.assertIn("variables", out)
        self.assertIn("└─ output", out)

    def test_certificate_with_no_concept_tree_omits_that_section(self):
        """An older-shaped (or concept-less) certificate doesn't print
        an empty 'fully mastered concepts' section.
        """
        code, out = self._cli(
            "--badge", self.badge_path, "--roster", self.roster_path
        )

        self.assertEqual(code, 0)
        self.assertNotIn("fully mastered concepts", out)


class BridgeVerifyTests(unittest.TestCase):
    """Tests for Api.verify_certificate/pick_file/pick_certificate_file
    -- all stateless, so a plain Api(None, None) works for them.
    """

    class _FakeOpenWindow:
        """Records the file dialog call and returns a fixed list of
        paths (``[]`` for a cancelled dialog).
        """

        def __init__(self, paths):
            self.paths = paths
            self.calls = []

        def create_file_dialog(self, **kwargs):
            self.calls.append(kwargs)
            return self.paths

    def setUp(self):
        """A signed certificate and a matching roster, both on disk,
        same shape as VerifyTests' own fixture.
        """
        self.tmp = tempfile.TemporaryDirectory()
        private_pem, public_pem = clone.generate_signing_keypair()
        payload = badge.build_payload(
            "clone-1", "demo-plan", ["demo.q1"], timestamp=1700000000.0
        )
        self.envelope = badge.sign_envelope(
            badge.canonical_bytes(payload), private_pem
        )

        self.badge_path = os.path.join(self.tmp.name, "cert.png")
        badge.render_png(self.envelope, payload, self.badge_path)

        self.roster_path = os.path.join(self.tmp.name, "roster.json")
        with open(self.roster_path, "w", encoding="utf-8") as f:
            json.dump(
                [
                    {
                        "clone_id": "clone-1",
                        "public_key": public_pem.decode("ascii"),
                    }
                ],
                f,
            )

    def tearDown(self):
        """Remove the temp directory."""
        self.tmp.cleanup()

    def test_verify_certificate_forwards_to_the_bare_function(self):
        """Api.verify_certificate returns verify.verify_certificate's
        own {"ok", "error", "payload"} dict unchanged, and needs no
        store/lib at all.
        """
        api = Api(None, None)

        ok_result = api.verify_certificate(self.envelope, self.roster_path)
        self.assertTrue(ok_result["ok"])
        self.assertEqual(ok_result["payload"]["clone_id"], "clone-1")

        tampered = self.envelope[:-5] + "XXXXX"
        bad_result = api.verify_certificate(tampered, self.roster_path)
        self.assertFalse(bad_result["ok"])
        self.assertIn("SIGNATURE INVALID", bad_result["error"])

    def test_pick_file_returns_the_chosen_path_or_none(self):
        """pick_file passes dialog_type/file_types through and
        returns the first chosen path, or None if cancelled.
        """
        api = Api(None, None)
        api._window = self._FakeOpenWindow(["/tmp/roster.json"])

        self.assertEqual(
            api.pick_file(["JSON files (*.json)"]), "/tmp/roster.json"
        )
        self.assertEqual(
            api._window.calls[0]["file_types"], ("JSON files (*.json)",)
        )

        api._window = self._FakeOpenWindow([])
        self.assertIsNone(api.pick_file())

    def test_pick_certificate_file_decodes_the_chosen_png(self):
        """pick_certificate_file returns the chosen PNG's embedded
        envelope, or None if the dialog was cancelled.
        """
        api = Api(None, None)
        api._window = self._FakeOpenWindow([self.badge_path])

        self.assertEqual(api.pick_certificate_file(), self.envelope)

        api._window = self._FakeOpenWindow([])
        self.assertIsNone(api.pick_certificate_file())

    def test_pick_certificate_file_raises_for_a_non_certificate_png(self):
        """A chosen PNG with no embedded envelope raises ValueError,
        not a silent None or a crash.
        """
        from PIL import Image

        plain_png = os.path.join(self.tmp.name, "plain.png")
        Image.new("RGB", (4, 4)).save(plain_png)

        api = Api(None, None)
        api._window = self._FakeOpenWindow([plain_png])

        with self.assertRaises(ValueError):
            api.pick_certificate_file()

    def test_save_text_file_writes_content_to_the_chosen_path(self):
        """save_text_file writes the given text to the chosen path,
        appending .txt if the typed name has no extension, and
        returns None for path when the dialog was cancelled.
        """
        api = Api(None, None)
        target = os.path.join(self.tmp.name, "result")
        api._window = self._FakeOpenWindow([target])

        result = api.save_text_file("hello\nworld", "default.txt")

        self.assertTrue(result["ok"])
        self.assertEqual(result["path"], target + ".txt")
        with open(result["path"], encoding="utf-8") as f:
            self.assertEqual(f.read(), "hello\nworld")

        api._window = self._FakeOpenWindow([])
        cancelled = api.save_text_file("ignored", "default.txt")
        self.assertIsNone(cancelled["path"])

    def test_pick_certificate_files_handles_a_mixed_batch(self):
        """pick_certificate_files decodes every good certificate and
        reports its own error for a bad one, without raising or
        aborting the rest of the batch.
        """
        from PIL import Image

        plain_png = os.path.join(self.tmp.name, "plain.png")
        Image.new("RGB", (4, 4)).save(plain_png)

        api = Api(None, None)
        api._window = self._FakeOpenWindow([self.badge_path, plain_png])

        rows = api.pick_certificate_files()

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["path"], self.badge_path)
        self.assertEqual(rows[0]["envelope"], self.envelope)
        self.assertIsNone(rows[0]["error"])
        self.assertEqual(rows[1]["path"], plain_png)
        self.assertIsNone(rows[1]["envelope"])
        self.assertIsNotNone(rows[1]["error"])

        api._window = self._FakeOpenWindow([])
        self.assertEqual(api.pick_certificate_files(), [])

    def test_save_verify_results_spreadsheet_writes_every_column(self):
        """A mix of a successful and a failed result each land in
        the right columns of a real .xlsx workbook.
        """
        from openpyxl import load_workbook

        api = Api(None, None)
        ok_result = api.verify_certificate(self.envelope, self.roster_path)
        results = [
            {
                "label": "cert.png",
                "ok": True,
                "error": None,
                "payload": ok_result["payload"],
            },
            {
                "label": "tampered.png",
                "ok": False,
                "error": "SIGNATURE INVALID -- tampered, or not signed "
                "by this roster",
                "payload": None,
            },
        ]

        target = os.path.join(self.tmp.name, "results")
        api._window = self._FakeOpenWindow([target])

        result = api.save_verify_results_spreadsheet(results, "x.xlsx")

        self.assertTrue(result["ok"])
        self.assertEqual(result["path"], target + ".xlsx")

        wb = load_workbook(result["path"])
        ws = wb.active
        header = [c.value for c in ws[1]]
        self.assertEqual(
            header,
            [
                "File",
                "Clone",
                "Plan",
                "Signed",
                "Mastered",
                "Mastered questions",
                "Fully mastered concepts",
                "Settings",
            ],
        )

        ok_row = [c.value for c in ws[2]]
        self.assertEqual(ok_row[0], "cert.png")
        self.assertEqual(ok_row[1], "clone-1")
        self.assertEqual(ok_row[2], "demo-plan")
        self.assertEqual(ok_row[4], 1)
        self.assertEqual(ok_row[5], "demo.q1")

        failed_row = [c.value for c in ws[3]]
        self.assertEqual(failed_row[0], "tampered.png")
        self.assertIn("SIGNATURE INVALID", failed_row[1])
        self.assertIsNone(failed_row[2])


class CliLockedCloneTests(unittest.TestCase):
    """Tests that the CLI refuses outright for a locked clone's home."""

    def _cli(self, home, *args):
        """Run the CLI against `home`; return (exit code, output text)."""
        io = ScriptIO([])
        code = main(["--home", home] + list(args), io)

        return code, "\n".join(io.out)

    def test_refuses_before_touching_store_or_library(self):
        """Any ordinary subcommand is refused with a clear message."""
        with tempfile.TemporaryDirectory() as home:
            clone.write_clone_meta(home, {"clone_id": "x"})

            code, out = self._cli(home, "status")

            self.assertEqual(code, 1)
            self.assertIn("password-locked clone", out)
            self.assertIn("pblearn gui", out)
            # progress.json must never have been created by this refusal.
            self.assertFalse(
                os.path.exists(os.path.join(home, "progress.json"))
            )

    def test_unlocked_home_is_unaffected(self):
        """An ordinary (non-clone) home still works normally."""
        with tempfile.TemporaryDirectory() as home:
            code, out = self._cli(home, "status")

            self.assertEqual(code, 0)


class StoreLockedTests(unittest.TestCase):
    """Tests for Store's optional at-rest encryption (``key=``)."""

    def setUp(self):
        """A fixed key for every test in this class."""
        self.key = clone.derive_key("hunter2", b"0123456789abcdef", 1000)

    def test_roundtrips_through_encryption(self):
        """Goals/attempts saved under a key reopen correctly under it."""
        with tempfile.TemporaryDirectory() as home:
            s = Store(home, key=self.key)
            s.new_plan("demo", ["py.loops"])
            s.record("py.loops", "correct")

            reopened = Store(home, key=self.key)

            self.assertEqual(reopened.goals, ["py.loops"])
            self.assertEqual(len(reopened.attempts("py.loops")), 1)

    def test_wrong_key_raises_clone_error_not_a_crash(self):
        """Reopening with the wrong key fails cleanly, not with a raw
        JSON-decode error.
        """
        with tempfile.TemporaryDirectory() as home:
            Store(home, key=self.key).new_plan("demo", ["py.loops"])

            wrong_key = clone.derive_key("other", b"0123456789abcdef", 1000)
            with self.assertRaises(clone.CloneError):
                Store(home, key=wrong_key)

    def test_unkeyed_store_is_unaffected(self):
        """A Store with no key behaves exactly as before -- plain JSON."""
        with tempfile.TemporaryDirectory() as home:
            Store(home).new_plan("demo", ["py.loops"])

            with open(os.path.join(home, "progress.json")) as f:
                data = json.load(f)

            self.assertEqual(data["goals"], ["py.loops"])


class CondaEnvTests(unittest.TestCase):
    """conda_env_info() -- see pblearn/condaenv.py."""

    def test_reports_name_and_path_when_both_env_vars_set(self):
        """The common case: both CONDA_PREFIX and CONDA_DEFAULT_ENV
        are set (a real `conda activate`/`conda run` always sets
        both) -- reports them directly.
        """
        from unittest import mock

        from pblearn.condaenv import conda_env_info

        with mock.patch.dict(
            os.environ,
            {
                "CONDA_PREFIX": "/fake/envs/pblearn",
                "CONDA_DEFAULT_ENV": "pblearn",
            },
        ):
            name, path = conda_env_info()

        self.assertEqual(name, "pblearn")
        self.assertEqual(path, "/fake/envs/pblearn")

    def test_falls_back_to_prefix_basename_without_default_env(self):
        """CONDA_PREFIX set but CONDA_DEFAULT_ENV not -- falls back to
        the prefix directory's own basename as the name, rather than
        reporting no name at all for an environment that's clearly
        active.
        """
        from unittest import mock

        from pblearn.condaenv import conda_env_info

        with mock.patch.dict(os.environ, clear=True):
            os.environ["CONDA_PREFIX"] = "/fake/envs/my-pblearn-env/"

            name, path = conda_env_info()

        self.assertEqual(name, "my-pblearn-env")
        self.assertEqual(path, "/fake/envs/my-pblearn-env/")

    def test_reports_none_when_not_running_in_conda(self):
        """Neither env var set, and sys.prefix itself isn't a conda
        environment either (no conda-meta/ subdirectory) -- a plain
        venv, system Python, or a from-source run -- reports (None,
        None) rather than guessing. sys.prefix is mocked to a real,
        empty throwaway directory rather than trusted as-is, since
        this very test suite normally runs inside a real conda
        environment.
        """
        import sys
        from unittest import mock

        from pblearn.condaenv import conda_env_info

        with tempfile.TemporaryDirectory() as not_conda, mock.patch.dict(
            os.environ, clear=True
        ), mock.patch.object(sys, "prefix", not_conda):
            name, path = conda_env_info()

        self.assertIsNone(name)
        self.assertIsNone(path)

    def test_falls_back_to_sys_prefix_conda_meta_when_env_vars_unset(self):
        """Running an environment's own interpreter directly by its
        path (bypassing `conda activate`/`conda run` entirely, which
        never sets either env var) still reports that environment --
        detected via its conda-meta/ subdirectory, a standard,
        activation-independent marker every real conda environment
        has.
        """
        import sys
        from unittest import mock

        from pblearn.condaenv import conda_env_info

        with tempfile.TemporaryDirectory() as fake_env, mock.patch.dict(
            os.environ, clear=True
        ), mock.patch.object(sys, "prefix", fake_env):
            os.makedirs(os.path.join(fake_env, "conda-meta"))

            name, path = conda_env_info()

        self.assertEqual(name, os.path.basename(fake_env))
        self.assertEqual(path, fake_env)

    def test_real_activation_wins_over_sys_prefix_fallback(self):
        """CONDA_PREFIX, once set, is trusted over sys.prefix's own
        conda-meta/ check -- the more authoritative, explicit signal
        whenever both could apply (e.g. a tool that re-execs into a
        *different* environment's interpreter after activation).
        """
        import sys
        from unittest import mock

        from pblearn.condaenv import conda_env_info

        with tempfile.TemporaryDirectory() as sys_prefix_env, mock.patch.dict(
            os.environ,
            {
                "CONDA_PREFIX": "/fake/envs/activated-one",
                "CONDA_DEFAULT_ENV": "activated-one",
            },
        ), mock.patch.object(sys, "prefix", sys_prefix_env):
            os.makedirs(os.path.join(sys_prefix_env, "conda-meta"))

            name, path = conda_env_info()

        self.assertEqual(name, "activated-one")
        self.assertEqual(path, "/fake/envs/activated-one")


if __name__ == "__main__":
    unittest.main()
