import argparse
import glob
import json
import os
import re
import shutil
import sys

from . import __version__
from . import clone
from . import mint
from . import verify
from .condaenv import conda_env_info
from .graph import (
    build_plan,
    parse_requirement,
    prerequisite_concepts,
    providers,
    render_concept_progress,
    render_concept_progress_graphics,
    render_concept_summary,
    render_tree,
    summarize_by_concepts,
)
from .library import (
    Library,
    LibraryError,
    bundled_modules_dir,
    default_only,
    default_paths,
    load_library,
)
from .question import LANGUAGES, TYPES, rewrite_id
from .rc import (
    RCError,
    rc_bool,
    rc_code_handwritten,
    rc_int,
    rc_type_mix,
    remove_rc,
    write_rc,
)
from .session import (
    IO,
    attempt,
    last_attempt_map,
    mastered,
    mastered_set,
    next_question,
    show,
    status_mark,
    struggling_set,
)
from .store import Store, default_home


def _load_gui_main():
    """Return ``pblearn.gui.__main__.main``, imported lazily.

    ``pblearn.gui`` needs ``pywebview``, which the rest of the CLI
    does not; importing it only here, inside the ``gui`` subcommand's
    own branch, keeps every other command stdlib-only even when
    pywebview isn't installed at all. Raises ``ImportError`` in that
    case, caught by the caller and reported like any other pblearn
    error rather than as a traceback.
    """
    from .gui.__main__ import main as gui_main

    return gui_main


def main(argv=None, io=None):
    """Parse arguments, load the library and store, and dispatch the command.

    ``gui`` is a special case: it forwards ``--home``/``--debug`` to
    :func:`pblearn.gui.__main__.main` and returns, never building its
    own ``Store``/``Library`` -- the GUI builds its own via
    ``_open_home()``, since its lifetime (and error handling) is
    different from a single CLI command's.

    Returns a process exit code.
    """
    io = io or IO()

    ap = argparse.ArgumentParser(prog="pblearn", description=__doc__)
    ap.add_argument("--home", default=default_home(), help="data directory")
    ap.add_argument(
        "--modules",
        action="append",
        default=[],
        help="extra module dir (repeatable)",
    )
    ap.add_argument(
        "--only-modules",
        action="append",
        default=[],
        metavar="NAME",
        help="load only these modules, wherever found (repeatable)",
    )
    ap.add_argument("--version", action="version", version=__version__)

    sub = ap.add_subparsers(dest="cmd", required=True)
    md = sub.add_parser(
        "modules",
        help="list loaded modules, or manage one: modules new|delete NAME",
    )
    md.add_argument(
        "names", nargs="*", help="default: list modules; or 'new'/'delete' NAME"
    )
    md.add_argument(
        "--paths", action="store_true", help="also show each module's path"
    )
    md.add_argument(
        "--full",
        action="store_true",
        help="also show paths, concepts taught, outside requirements and "
        "any concept shared across modules",
    )
    md.add_argument(
        "--dir",
        help="the directory NAME lives (or goes) in, i.e. DIR/NAME is the "
        "module; default for 'new' is <home>/modules, for 'delete' "
        "wherever NAME is loaded from",
    )
    md.add_argument(
        "--license", default="unspecified", help="module.json license ('new')"
    )
    md.add_argument(
        "--description", default="", help="module.json description ('new')"
    )
    md.add_argument(
        "--force", action="store_true", help="confirm deleting a module"
    )

    qs = sub.add_parser(
        "questions",
        help="list questions, or manage one: "
        "questions new|remove|copy|move ID",
    )
    qs.add_argument(
        "names",
        nargs="*",
        help="default: list questions; or 'new'/'remove'/'copy'/'move' ID...",
    )
    qs.add_argument(
        "--module",
        help="only questions from this module; or, with 'new'/'copy'/"
        "'move', the destination module (defaults to ID's own for 'copy')",
    )
    qs.add_argument("--type", choices=TYPES, help="only this question type")
    qs.add_argument(
        "--language",
        choices=LANGUAGES,
        help="language for a new code/code_handwritten question "
        "('new', default: python)",
    )
    qs.add_argument(
        "--sort",
        choices=sorted(SORT_KEYS),
        help="sort by this entry (default: module load order)",
    )
    qs.add_argument(
        "--full", action="store_true", help="show every front matter entry"
    )
    qs.add_argument("--title", help="title for the new question ('new')")
    qs.add_argument(
        "--force", action="store_true", help="confirm deleting a question"
    )

    g = sub.add_parser(
        "goal", help="manage goals (question ids, concepts or modules)"
    )
    g.add_argument("action", choices=["add", "remove", "list", "clear"])
    g.add_argument("names", nargs="*")

    p = sub.add_parser(
        "plan",
        help="show the dependency tree, or manage plans: "
        "plan save|new|copy|use|list|delete",
    )
    p.add_argument(
        "names",
        nargs="*",
        help="default: your goals; or a saved plan/goal to preview; "
        "or an action + args",
    )
    p.add_argument(
        "--force", action="store_true", help="overwrite or discard goals"
    )
    p.add_argument(
        "--concise",
        action="store_true",
        help="drop titles and pool notes; show just the mark and id",
    )
    p.add_argument(
        "--sum-by-concepts",
        action="store_true",
        help="show concepts and their dependencies instead of questions, "
        "with the plan's questions for each concept listed beneath it",
    )
    p.add_argument(
        "--sum-by-progress",
        action="store_true",
        help="like --sum-by-concepts, but each concept shows "
        "[mastered/total] instead of a mark and question list; "
        "unaffected by --concise",
    )
    p.add_argument(
        "--sum-by-progress-graphics",
        action="store_true",
        help="like --sum-by-progress, but each concept shows a "
        "fill-progression circle instead of [mastered/total]; "
        "unaffected by --concise",
    )

    po = sub.add_parser(
        "pool",
        help="resize a pool as a student-side override: "
        "pool set|remove|list|clear|require-full|allow-partial",
    )
    po.add_argument(
        "names",
        nargs="*",
        help="default: list overrides; or an action + args",
    )
    po.add_argument(
        "--recursive",
        action="store_true",
        help="with 'set', apply to every pooled concept reachable "
        "from NAME, not just NAME itself",
    )

    ms = sub.add_parser(
        "mastery",
        help="override every question's mastery threshold: "
        "mastery set N|clear",
    )
    ms.add_argument(
        "names",
        nargs="*",
        help="default: show the current override; or 'set N'/'clear'",
    )

    sm = sub.add_parser(
        "similarity",
        help="how similar an edited code_handwritten submission must "
        "stay to its handwritten OCR'd original: similarity set N|clear",
    )
    sm.add_argument(
        "names",
        nargs="*",
        help="default: show the current value; or 'set N' (0-100)/'clear'",
    )

    cs = sub.add_parser(
        "code",
        help="how many of a concept's code questions practice as "
        "handwritten: code set|clear|list CONCEPT [N|all]",
    )
    cs.add_argument(
        "names",
        nargs="*",
        help="default: list every configured concept; or an action",
    )
    cs.add_argument(
        "--all-unconfigured",
        action="store_true",
        help="with 'set' (give it last, after N|all, the same "
        "ordering 'type-mix set ... --all-unconfigured' already "
        "uses), apply to every concept that doesn't already have "
        "its own code_handwritten entry, instead of naming one "
        "CONCEPT",
    )

    pm = sub.add_parser(
        "practice-mode",
        help="relax locking/mastery/pool-selection for every question: "
        "practice-mode enable|disable",
    )
    pm.add_argument(
        "names",
        nargs="*",
        help="default: show the current state; or an action",
    )

    mc = sub.add_parser(
        "mc",
        help="reshuffle an mc question's choices on every display: "
        "mc randomize|no-randomize",
    )
    mc.add_argument(
        "names",
        nargs="*",
        help="default: show the current state; or an action",
    )

    learn_more = sub.add_parser(
        "learn-more",
        help="show a question's learn_more text after an attempt: "
        "learn-more wrong|right enable|disable",
    )
    learn_more.add_argument(
        "names",
        nargs="*",
        help="default: show both current states; or 'wrong'/'right' "
        "followed by an action",
    )

    tm = sub.add_parser(
        "type-mix",
        help="bias pool selection by question type per concept: "
        "type-mix set|clear|list CONCEPT [TYPE=PCT ...]",
    )
    tm.add_argument(
        "names",
        nargs="*",
        help="default: list every configured concept; or an action",
    )
    tm.add_argument(
        "--all-unconfigured",
        action="store_true",
        help="with 'set' (give it last, after every TYPE=PCT, the "
        "same ordering 'pool set GOAL N --recursive' already uses), "
        "apply to every concept that doesn't already have its own "
        "type_mix entry, instead of naming one CONCEPT",
    )

    st = sub.add_parser("status", help="progress on the plan")
    st.add_argument(
        "--concise",
        action="store_true",
        help="drop titles and pool notes; show just the mark and id",
    )
    st.add_argument(
        "--sum-by-concepts",
        action="store_true",
        help="show concepts and their dependencies instead of questions, "
        "with the plan's questions for each concept listed beneath it",
    )
    st.add_argument(
        "--sum-by-progress",
        action="store_true",
        help="like --sum-by-concepts, but each concept shows "
        "[mastered/total] instead of a mark and question list; "
        "unaffected by --concise",
    )
    st.add_argument(
        "--sum-by-progress-graphics",
        action="store_true",
        help="like --sum-by-progress, but each concept shows a "
        "fill-progression circle instead of [mastered/total]; "
        "unaffected by --concise",
    )
    sub.add_parser("next", help="show what to work on next")

    pr = sub.add_parser("practice", help="attempt a question (default: next)")
    pr.add_argument("id", nargs="?")

    sh = sub.add_parser("show", help="print a question")
    sh.add_argument("id")

    rs = sub.add_parser(
        "reset", help="erase a question's attempt history (undoes mastery)"
    )
    rs.add_argument("id")

    rv = sub.add_parser(
        "review", help="instructor: grade handwritten submissions"
    )
    rv.add_argument("--pass", dest="passed", metavar="ID")
    rv.add_argument("--fail", dest="failed", metavar="ID")

    gu = sub.add_parser("gui", help="launch the desktop GUI")
    gu.add_argument(
        "--debug",
        action="store_true",
        help="open the window's devtools",
    )

    mt = sub.add_parser(
        "mint",
        help="teacher: build password-locked, GUI-only clone bundles",
    )
    mt.add_argument(
        "--plan",
        required=True,
        help="a saved plan name, a bare goal, or 'active' for your "
        "current goals",
    )
    mt.add_argument(
        "--out", required=True, help="directory to create clone bundles under"
    )
    mt.add_argument(
        "--count", type=int, default=1, help="how many clones to mint"
    )
    mt.add_argument(
        "--roster",
        help="roster file to merge rows into (default: ./%s)"
        % mint.DEFAULT_ROSTER,
    )
    mt.add_argument(
        "--passwords-file",
        help="one password per line, instead of generating random ones",
    )
    mt.add_argument(
        "--zip",
        action="store_true",
        help="also write each bundle as a .zip alongside it",
    )
    mt.add_argument(
        "--no-password",
        action="store_true",
        help="mint with no password at all, so one bundle can be "
        "copied and handed to as many students as wanted; implies "
        "--no-certificate (a shared, unpassworded signing key "
        "can't prove anything about one specific student)",
    )
    mt.add_argument(
        "--no-certificate",
        action="store_true",
        help="disable certificate generation for these clone(s)",
    )

    sub.add_parser(
        "env",
        help="show the conda environment (if any) and Python "
        "interpreter pblearn is running under",
    )

    vf = sub.add_parser(
        "verify",
        help="teacher: check a mastery certificate's signature",
    )
    vf.add_argument("--badge", help="a certificate PNG file")
    vf.add_argument(
        "--envelope", help="a certificate's envelope text, pasted directly"
    )
    vf.add_argument(
        "--roster", required=True, help="the roster file 'mint' produced"
    )

    a = ap.parse_args(argv)

    if a.cmd == "env":
        # Never touches --home/Store/Library -- this is about the
        # Python environment pblearn itself is running in, not a
        # student/teacher data directory.
        name, path = conda_env_info()
        if name is None:
            io.say("Not running inside a conda environment.")
        else:
            io.say("Conda environment: %s" % name)
            io.say("Location: %s" % path)
        # Shown either way, conda or not -- a question's missing
        # package might be missing because grading runs under some
        # *other* interpreter entirely (not this one -- see
        # grading.python.interpreter in .pblearnrc), but this is at
        # least the one piece nothing else in this command can tell
        # the user otherwise: exactly which python is running right
        # now, so "conda/pip install" has somewhere concrete to aim.
        io.say("Python: %s" % sys.executable)
        return 0

    if a.cmd == "verify":
        # Never touches --home/Store/Library -- a certificate and a
        # roster are all this needs.
        return verify.run_verify(a, io.say)

    if a.cmd == "gui":
        try:
            gui_main = _load_gui_main()
        except ImportError as e:
            io.say("error: the GUI needs pywebview installed (%s)" % e)
            return 1

        gui_argv = ["--home", a.home]
        if a.debug:
            gui_argv.append("--debug")

        return gui_main(gui_argv)

    if clone.is_locked_clone(a.home):
        io.say(
            "error: %r is a password-locked clone; the CLI is disabled "
            "for it -- use 'pblearn gui' instead" % a.home
        )
        return 1

    try:
        store = Store(a.home)
        lib = load_library(
            default_paths(a.home) + a.modules,
            only=default_only(a.only_modules),
            home=a.home,
        )
        return run(a, lib, store, io)
    except (LibraryError, RCError) as e:
        io.say("error: %s" % e)
        return 1
    except (KeyboardInterrupt, EOFError):
        # Ctrl+C or Ctrl+D at a prompt; attempts are only recorded once
        # graded, so nothing is lost.
        io.say("\nCancelled; nothing recorded for this attempt.")
        return 130


PLAN_ACTIONS = ("save", "new", "copy", "use", "list", "delete")
POOL_ACTIONS = (
    "set",
    "remove",
    "list",
    "clear",
    "require-full",
    "allow-partial",
)
MASTERY_ACTIONS = ("set", "clear")
SIMILARITY_ACTIONS = ("set", "clear")
CODE_ACTIONS = ("set", "clear", "list")
PRACTICE_MODE_ACTIONS = ("enable", "disable")
MC_ACTIONS = ("randomize", "no-randomize")
TYPE_MIX_ACTIONS = ("set", "clear", "list")
MODULE_ACTIONS = ("new", "delete")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
UNSAVED_MSG = (
    "error: current goals are not saved; run "
    "'pblearn plan save NAME' first, or use --force to discard"
)


def _module_teaches(lib, name):
    """Concepts taught by the questions of a module, in load order."""
    concepts = []
    for qid in lib.modules[name]["questions"]:
        for c in lib.questions[qid].teaches:
            if c not in concepts:
                concepts.append(c)

    return concepts


def _module_needs(lib, name):
    """Requirements of a module that no question in the module satisfies.

    These are what the module relies on other modules for.  A requirement
    that nothing loaded provides is marked ``(unmet)``.
    """
    needs = []
    for qid in lib.modules[name]["questions"]:
        for req in lib.questions[qid].requires:
            _count, target = parse_requirement(req)
            try:
                opts = providers(lib, target)
            except LibraryError:
                opts = []

            if any(lib.questions[o].module == name for o in opts):
                continue

            label = target if opts else "%s (unmet)" % target
            if label not in needs:
                needs.append(label)

    return needs


_SAMPLE_QUESTION = (
    "---\n"
    "id: %s.example\n"
    "type: short\n"
    "title: Example question\n"
    "teaches: example\n"
    "answer: 4\n"
    "---\n"
    "Replace this with your own question. This one just asks: what is\n"
    "2 + 2?\n"
)


def modules_new(a, home, say):
    """Run ``modules new NAME``; scaffold a module directory. Exit code."""
    args = a.names[1:]
    if not args:
        say("error: modules new needs a NAME")
        return 1

    name = args[0]
    if not _NAME.match(name):
        say("error: module names use letters, digits, '_', '.' and '-'")
        return 1

    target = (
        os.path.join(a.dir, name)
        if a.dir
        else os.path.join(home, "modules", name)
    )
    if os.path.exists(target):
        say("error: %r already exists" % target)
        return 1

    qdir = os.path.join(target, "questions")
    os.makedirs(qdir)

    meta = {
        "name": name,
        "version": "0.1",
        "license": a.license,
        "description": a.description or ("Questions for %s." % name),
    }
    meta_path = os.path.join(target, "module.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")

    with open(os.path.join(qdir, "example.md"), "w", encoding="utf-8") as f:
        f.write(_SAMPLE_QUESTION % name)

    say("Created module %r in %s" % (name, target))
    say("Edit %s," % meta_path)
    say("add question files under %s, then:" % qdir)

    if a.dir:
        say("  pblearn --modules %s modules" % a.dir)
    else:
        say("  pblearn modules  (auto-loaded from <home>/modules)")

    return 0


def _is_bundled(path):
    """True if ``path`` is inside pblearn's own bundled modules directory."""
    bundled = os.path.realpath(bundled_modules_dir())
    real = os.path.realpath(path)

    return real == bundled or real.startswith(bundled + os.sep)


def _module_question_ids(lib, name, target):
    """Question ids belonging to a module: from ``lib`` if it loaded there,
    else parsed directly from ``target`` on disk (for a module excluded by
    ``--only-modules`` or otherwise not currently loaded). Empty if that
    parse fails too.
    """
    if name in lib.modules:
        return set(lib.modules[name]["questions"])

    probe = Library()
    try:
        probe.add_module(target)
    except (OSError, ValueError, LibraryError):
        return set()

    return set(probe.questions)


def _requirement_breaks(lib, removed_ids):
    """Questions whose ``requires`` would go unsatisfied without
    ``removed_ids`` still loaded: either it names one of those ids
    directly, or it names a concept whose remaining provider count would
    drop below what it needs. Returns [(other question id, requirement
    text), ...].

    Only sees what ``lib`` currently has loaded, so if ``removed_ids``
    themselves are already excluded (by ``--only-modules``, say), their
    concept contributions are already missing from ``lib`` and a shortfall
    they alone caused cannot be detected here; a direct id reference is
    still caught either way.
    """
    breaks = []
    for other in lib.questions.values():
        if other.id in removed_ids:
            continue

        for req in other.requires:
            count, target = parse_requirement(req)
            if target in removed_ids:
                breaks.append((other.id, req))
                continue

            try:
                opts = providers(lib, target)
            except LibraryError:
                continue

            remaining = len([o for o in opts if o not in removed_ids])
            if remaining < count:
                breaks.append((other.id, req))

    return breaks


def _goals_referencing(store, refs):
    """Map plan name (``None`` for current goals) to the goals in it that
    are in ``refs``, for every plan/goal set that references any of them.
    """
    hits = {}

    def scan(label, goals):
        matches = [g for g in goals if g in refs]
        if matches:
            hits[label] = matches

    scan(None, store.goals)
    for pname, goals in store.plans.items():
        scan(pname, goals)

    return hits


def modules_delete(a, home, lib, store, say):
    """Run ``modules delete NAME``; permanently remove it. Returns an exit
    code.
    """
    args = a.names[1:]
    if not args:
        say("error: modules delete needs a NAME")
        return 1

    name = args[0]
    if a.dir:
        target = os.path.join(a.dir, name)
    elif name in lib.modules:
        target = lib.modules[name]["path"]
    else:
        target = os.path.join(home, "modules", name)

    if not os.path.isdir(target):
        say("error: %r does not exist (see: pblearn modules)" % target)
        return 1

    if _is_bundled(target):
        say(
            "error: %r is bundled with pblearn itself; refusing to delete it"
            % name
        )
        return 1

    n = len(
        glob.glob(
            os.path.join(target, "questions", "**", "*.md"), recursive=True
        )
    )

    qids = _module_question_ids(lib, name, target)
    affected = _goals_referencing(store, qids | {name})
    breaks = _requirement_breaks(lib, qids)

    def warn():
        for label, goals in affected.items():
            where = "current goals" if label is None else "plan %r" % label
            say("  %s references %s" % (where, ", ".join(sorted(goals))))

        for other_id, req in breaks:
            say("  %r requires %r, no longer satisfiable" % (other_id, req))

    if not a.force:
        say("error: this will permanently delete %d question file(s) under" % n)
        say("  %s" % target)
        warn()
        say("rerun with --force to confirm")
        return 1

    shutil.rmtree(target)
    say("Deleted module %r (%d question file(s)) from" % (name, n))
    say("  %s" % target)

    if affected or breaks:
        say("This breaks the following until you update them:")
        warn()

    return 0


def _shared_concepts(lib):
    """Concepts taught by more than one module, each mapped to its modules.

    A concept taught twice *within* one module is an intentional pool (see
    :ref:`pool-selection`) and is left out here; this only flags a concept
    name that crosses a module boundary, which is either deliberate reuse
    (as with ``trace_practice`` requiring ``intro_python``'s ``functions``)
    or an accidental name collision between independently written modules,
    worth a human's eyes either way.
    """
    shared = {}
    for c, qids in lib.concepts.items():
        mods = sorted(set(lib.questions[q].module for q in qids))
        if len(mods) > 1:
            shared[c] = mods

    return shared


def list_modules(a, lib, say):
    """Print the loaded modules; ``--paths`` and ``--full`` add detail."""
    for n, m in lib.modules.items():
        say(
            "%s %s  (%d questions, %s)\n    %s"
            % (
                n,
                m.get("version", ""),
                len(m["questions"]),
                m.get("license", "unspecified license"),
                m.get("description", ""),
            )
        )

        if a.paths or a.full:
            say("    path: %s" % m.get("path", "?"))

        if a.full:
            say("    teaches: %s" % (", ".join(_module_teaches(lib, n)) or "-"))
            say(
                "    requires from other modules: %s"
                % (", ".join(_module_needs(lib, n)) or "-")
            )

    if a.full:
        shared = _shared_concepts(lib)
        if shared:
            say("\nConcepts taught by more than one module:")
            for c in sorted(shared):
                say("    %s: %s" % (c, ", ".join(shared[c])))


def _teaches_key(q):
    """Sort key for ``--sort teaches``: untaught questions last, then by id."""
    return (not q.teaches, ", ".join(q.teaches).lower(), q.id)


def _requires_key(q):
    """Sort key for ``--sort requires``: no requirements first, then by id."""
    return (bool(q.requires), ", ".join(q.requires).lower(), q.id)


SORT_KEYS = {"teaches": _teaches_key, "requires": _requires_key}


def _fmt(value):
    """Format a front matter value (string or list) for display."""
    if isinstance(value, list):
        return ", ".join(value)

    return value


def list_questions(a, lib, say):
    """Print the questions of all loaded modules, optionally filtered.

    The default is a table of the main entries; ``--full`` prints every
    front matter entry exactly as written in each question file.
    """
    if a.module and a.module not in lib.modules:
        raise LibraryError("unknown module: %r" % a.module)

    qs = [
        q
        for q in lib.questions.values()
        if (not a.module or q.module == a.module)
        and (not a.type or q.type == a.type)
    ]

    if not qs:
        say("No questions match.")
        return

    if a.sort:
        qs.sort(key=SORT_KEYS[a.sort])

    if a.full:
        for q in qs:
            say("%s  (module: %s)" % (q.id, q.module))
            for key, value in q.meta.items():
                say("  %s: %s" % (key, _fmt(value)))

            say()

        say("%d question(s)." % len(qs))
        return

    rows = [("ID", "TYPE", "MODULE", "TEACHES", "REQUIRES")] + [
        (
            q.id,
            q.type,
            q.module,
            ", ".join(q.teaches) or "-",
            ", ".join(q.requires) or "-",
        )
        for q in qs
    ]
    widths = [max(len(r[i]) for r in rows) for i in range(5)]

    for r in rows:
        say("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())

    say("\n%d question(s)." % len(qs))


QUESTION_ACTIONS = ("new", "remove", "copy", "move")

_QUESTION_TEMPLATES = {
    "short": (
        "---\n"
        "id: %(id)s\n"
        "type: short\n"
        "title: %(title)s\n"
        "teaches: example\n"
        "answer: 4\n"
        "---\n"
        "Replace this with your own question. This one just asks: what is\n"
        "2 + 2?\n"
    ),
    "mc": (
        "---\n"
        "id: %(id)s\n"
        "type: mc\n"
        "title: %(title)s\n"
        "teaches: example\n"
        "choices:\n"
        "  - 3\n"
        "  - 4\n"
        "  - 5\n"
        "answer: b\n"
        "---\n"
        "Replace this with your own question. What is 2 + 2?\n"
    ),
    "code": (
        "---\n"
        "id: %(id)s\n"
        "type: code\n"
        "title: %(title)s\n"
        "teaches: example\n"
        "---\n"
        "Replace this with your own prompt. This starter prints a number.\n"
        "\n"
        "```starter\n"
        "# your code here\n"
        "```\n"
        "\n"
        "```expected\n"
        "4\n"
        "```\n"
    ),
    "handwritten": (
        "---\n"
        "id: %(id)s\n"
        "type: handwritten\n"
        "title: %(title)s\n"
        "teaches: example\n"
        "self_grade: true\n"
        "---\n"
        "Replace this with your own prompt.\n"
        "\n"
        "```solution\n"
        "Replace this with a model solution or key points.\n"
        "```\n"
    ),
    "code_handwritten": (
        "---\n"
        "id: %(id)s\n"
        "type: code_handwritten\n"
        "title: %(title)s\n"
        "teaches: example\n"
        "---\n"
        "Replace this with your own prompt. This starter prints a\n"
        "number. The student handwrites their solution, uploads a\n"
        "photo of it in the GUI, and edits the OCR'd text before\n"
        "running it -- there is no ``starter`` block, since the\n"
        "handwritten upload is the starting point instead.\n"
        "\n"
        "```expected\n"
        "4\n"
        "```\n"
    ),
}

_QUESTION_TEMPLATES_JAVA = {
    "code": (
        "---\n"
        "id: %(id)s\n"
        "type: code\n"
        "title: %(title)s\n"
        "teaches: example\n"
        "language: java\n"
        "---\n"
        "Replace this with your own prompt. This starter prints a\n"
        "number. The top-level public class must be named ``Main``\n"
        "(Java requires the file name to match it); a ``tests`` block\n"
        "isn't supported for language: java yet, only ``expected``/\n"
        "``stdin``.\n"
        "\n"
        "```starter\n"
        "public class Main {\n"
        "    public static void main(String[] args) {\n"
        "        // your code here\n"
        "    }\n"
        "}\n"
        "```\n"
        "\n"
        "```expected\n"
        "4\n"
        "```\n"
    ),
    "code_handwritten": (
        "---\n"
        "id: %(id)s\n"
        "type: code_handwritten\n"
        "title: %(title)s\n"
        "teaches: example\n"
        "language: java\n"
        "---\n"
        "Replace this with your own prompt. This starter prints a\n"
        "number. The student handwrites their solution, uploads a\n"
        "photo of it in the GUI, and edits the OCR'd text before\n"
        "running it -- there is no ``starter`` block, since the\n"
        "handwritten upload is the starting point instead. The\n"
        "top-level public class must be named ``Main`` (Java requires\n"
        "the file name to match it).\n"
        "\n"
        "```expected\n"
        "4\n"
        "```\n"
    ),
}


def _module_dir_or_error(lib, name, say, verb):
    """The directory of a loaded module, or None after reporting an error
    (unknown, or bundled and thus off-limits to ``verb``).
    """
    if name not in lib.modules:
        say("error: no module named %r is loaded (see: pblearn modules)" % name)
        return None

    mdir = lib.modules[name]["path"]
    if _is_bundled(mdir):
        say(
            "error: %r is bundled with pblearn itself; refusing to %s it"
            % (name, verb)
        )
        return None

    return mdir


def questions_new(a, lib, say):
    """Run ``questions new ID``; scaffold a question file. Exit code."""
    args = a.names[1:]
    if not args:
        say("error: questions new needs an ID")
        return 1

    qid = args[0]
    if not _NAME.match(qid):
        say("error: question ids use letters, digits, '_', '.' and '-'")
        return 1

    if qid in lib.questions:
        say("error: question id %r already exists" % qid)
        return 1

    if not a.module:
        say("error: questions new needs --module NAME")
        return 1

    mdir = _module_dir_or_error(lib, a.module, say, "add to")
    if mdir is None:
        return 1

    qtype = a.type or "short"
    language = a.language or "python"
    if language != "python" and qtype not in ("code", "code_handwritten"):
        say(
            "error: --language only applies to code/code_handwritten "
            "questions"
        )
        return 1

    target = os.path.join(mdir, "questions", qid + ".md")
    if os.path.exists(target):
        say("error: %r already exists" % target)
        return 1

    templates = (
        _QUESTION_TEMPLATES_JAVA if language == "java" else _QUESTION_TEMPLATES
    )
    text = templates[qtype] % {"id": qid, "title": a.title or qid}
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        f.write(text)

    say("Created question %r in %s" % (qid, target))
    say("Edit it, then try: pblearn show %s" % qid)

    return 0


def questions_remove(a, lib, store, say):
    """Run ``questions remove ID``; permanently delete it. Exit code."""
    args = a.names[1:]
    if not args:
        say("error: questions remove needs an ID")
        return 1

    qid = args[0]
    if qid not in lib.questions:
        say("error: unknown question id %r (see: pblearn questions)" % qid)
        return 1

    path = lib.questions[qid].path
    if _is_bundled(path):
        say(
            "error: %r is bundled with pblearn itself; refusing to delete "
            "it" % qid
        )
        return 1

    affected = _goals_referencing(store, {qid})
    breaks = _requirement_breaks(lib, {qid})

    def warn():
        for label, goals in affected.items():
            where = "current goals" if label is None else "plan %r" % label
            say("  %s references %s" % (where, ", ".join(sorted(goals))))

        for other_id, req in breaks:
            say("  %r requires %r, no longer satisfiable" % (other_id, req))

    if not a.force:
        say("error: this will permanently delete %s" % path)
        warn()
        say("rerun with --force to confirm")
        return 1

    os.remove(path)
    say("Deleted question %r from %s" % (qid, path))

    if affected or breaks:
        say("This breaks the following until you update them:")
        warn()

    return 0


def questions_copy(a, lib, say):
    """Run ``questions copy ID NEWID``; duplicate under a new id, in the
    same module by default. Exit code.
    """
    args = a.names[1:]
    if len(args) < 2:
        say("error: questions copy needs ID and NEWID")
        return 1

    qid, new_id = args[0], args[1]
    if qid not in lib.questions:
        say("error: unknown question id %r (see: pblearn questions)" % qid)
        return 1

    if not _NAME.match(new_id):
        say("error: question ids use letters, digits, '_', '.' and '-'")
        return 1

    if new_id in lib.questions:
        say("error: question id %r already exists" % new_id)
        return 1

    dest = a.module or lib.questions[qid].module
    mdir = _module_dir_or_error(lib, dest, say, "add to")
    if mdir is None:
        return 1

    target = os.path.join(mdir, "questions", new_id + ".md")
    if os.path.exists(target):
        say("error: %r already exists" % target)
        return 1

    with open(lib.questions[qid].path, encoding="utf-8") as f:
        text = f.read()

    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        f.write(rewrite_id(text, new_id))

    say("Copied %r to %r in %s" % (qid, new_id, target))

    return 0


def questions_move(a, lib, say):
    """Run ``questions move ID``; relocate it to another module, keeping
    its id (so goals and progress referencing it are unaffected). Exit
    code.
    """
    args = a.names[1:]
    if not args:
        say("error: questions move needs an ID")
        return 1

    qid = args[0]
    if qid not in lib.questions:
        say("error: unknown question id %r (see: pblearn questions)" % qid)
        return 1

    if not a.module:
        say("error: questions move needs --module NAME (the destination)")
        return 1

    src_path = lib.questions[qid].path
    src_module = lib.questions[qid].module
    if a.module == src_module:
        say("error: %r is already in module %r" % (qid, src_module))
        return 1

    if _is_bundled(src_path):
        say(
            "error: %r is bundled with pblearn itself; refusing to move "
            "it" % qid
        )
        return 1

    mdir = _module_dir_or_error(lib, a.module, say, "move into")
    if mdir is None:
        return 1

    target = os.path.join(mdir, "questions", qid + ".md")
    if os.path.exists(target):
        say("error: %r already exists" % target)
        return 1

    with open(src_path, encoding="utf-8") as f:
        text = f.read()

    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        f.write(text)

    os.remove(src_path)  # only after the new copy is safely written
    say("Moved %r from %r to %r" % (qid, src_module, a.module))

    return 0


def _plan_copy(a, store, say, args):
    """Run ``plan copy SRC DST``; returns an exit code.

    DST becomes an independent snapshot of SRC's current goals. Attempts
    are shared by every plan (they belong to the question, not the plan),
    so mastery already earned toward SRC's questions applies to DST too.
    """
    if len(args) != 2:
        say("error: plan copy needs SRC and DST")
        return 1

    src, dst = args

    if src not in store.plans:
        say("error: no plan named %r (see: pblearn plan list)" % src)
        return 1

    if src == dst:
        say("error: SRC and DST must be different plan names")
        return 1

    if not _NAME.match(dst):
        say("error: plan names use letters, digits, '_', '.' and '-'")
        return 1

    if dst in store.plans and dst != store.active and not a.force:
        say("error: plan %r exists; use --force to overwrite" % dst)
        return 1

    store.copy_plan(src, dst)
    say(
        "Copied plan %r to %r: %s%s"
        % (
            src,
            dst,
            ", ".join(store.plans[dst]) or "(no goals)",
            " (now active)" if dst == store.active else "",
        )
    )
    return 0


def plan_action(a, lib, store, say):
    """Run ``plan save|new|copy|use|list|delete``; returns an exit code."""
    action, args = a.names[0], a.names[1:]

    if action == "list":
        for name, goals in sorted(store.plans.items()):
            mark = "*" if name == store.active else " "
            say("%s %s: %s" % (mark, name, ", ".join(goals) or "(no goals)"))

        if not store.plans:
            say("No saved plans. Save one with: pblearn plan save NAME")

        if store.active is None and store.goals:
            say("\nCurrent goals are not saved: " + ", ".join(store.goals))

        return 0

    if action == "copy":
        return _plan_copy(a, store, say, args)

    if not args:
        say("error: plan %s needs a NAME" % action)
        return 1

    name, rest = args[0], args[1:]

    if action in ("save", "new"):
        if not _NAME.match(name):
            say("error: plan names use letters, digits, '_', '.' and '-'")
            return 1

        # Saving over the active plan is just an update; anything else that
        # replaces an existing plan needs --force.
        replaces = name in store.plans and (
            action == "new" or name != store.active
        )
        if replaces and not a.force:
            say("error: plan %r exists; use --force to overwrite" % name)
            return 1

        if action == "new" and store.active is None and store.goals:
            if not a.force:
                say(UNSAVED_MSG)
                return 1

        for g in rest:
            lib.expand(g)  # validate

        if action == "new":
            store.new_plan(name, rest)
        else:
            store.save_plan(name, rest or None)

        say(
            "%s plan %r: %s%s"
            % (
                "Created" if action == "new" else "Saved",
                name,
                ", ".join(store.plans[name]) or "(no goals)",
                " (now active)" if name == store.active else "",
            )
        )

    elif action == "use":
        if name not in store.plans:
            say("error: no plan named %r (see: pblearn plan list)" % name)
            return 1

        if store.active is None and store.goals and not a.force:
            say(UNSAVED_MSG)
            return 1

        store.use_plan(name)
        say("Using plan %r: %s" % (name, ", ".join(store.goals) or "(none)"))

    else:
        if name not in store.plans:
            say("error: no plan named %r" % name)
            return 1

        store.delete_plan(name)
        say("Deleted plan %r." % name)

    return 0


def _pool_action(a, lib, store, say):
    """Run ``pool set|remove|list|clear|require-full|allow-partial``;
    returns an exit code.

    ``set``/``remove``/``list``/``clear`` work on an explicit pool
    goal (``"N of concept"``) -- the same syntax ``goal add`` already
    accepts. ``pool`` is a convenience layer over the goal list for
    these, not a separate store of its own; see ``build_plan``'s own
    docstring for how a ``requires:`` reference, pooled or not, picks
    an override up. ``set --recursive`` discovers every concept
    :func:`~pblearn.graph.prerequisite_concepts` finds in NAME's own
    closure with more than one provider (turning a plain reference
    into a pool too, not just resizing an existing one), plus NAME
    itself when it's a concept (not just a question id or module) --
    the whole subtree including its own root, not just what's
    beneath it. Each one found, root included, is capped at its own
    provider count rather than erroring, since a single N rarely
    fits every concept in a tree of different sizes.

    ``require-full``/``allow-partial`` are a different kind of
    setting entirely -- not a goal-list entry, but the home-wide,
    permanent ``pool.require_full`` ``.pblearnrc`` flag
    :func:`~pblearn.graph.build_plan` always checks: when on, every
    pool (an explicit ``N of concept``, or a bare ``requires:
    concept`` with more than one provider) for the same concept
    resolves to that concept's one established pool size everywhere,
    overriding a question's own, possibly smaller or inconsistent
    ``requires:`` count -- but an explicit ``set`` override (or an
    explicit pool goal) *is* that established size, so it's kept,
    not blown out to every provider; only a concept with no such
    override falls back to every provider. Turned back off by
    ``allow-partial``.
    """
    if not a.names:
        say(
            "error: pool needs an action: "
            "set|remove|list|clear|require-full|allow-partial"
        )
        return 1

    action, args = a.names[0], a.names[1:]
    if action not in POOL_ACTIONS:
        say("error: unknown pool action %r" % action)
        return 1

    if action in ("require-full", "allow-partial"):
        write_rc(
            store.home,
            {"pool.require_full": str(action == "require-full").lower()},
        )
        say(
            "Pools now require each concept's full established size."
            if action == "require-full"
            else "Pools back to normal partial-completion rules."
        )
        return 0

    def pool_name(g):
        """The concept an explicit pool goal names, or None."""
        _, name = parse_requirement(g)
        return name if g.strip() != name else None

    if action == "list":
        entries = sorted(
            (pool_name(g), parse_requirement(g)[0])
            for g in store.goals
            if pool_name(g)
        )
        if not entries:
            say("No pool overrides set.")
        for name, count in entries:
            say("%s: %d" % (name, count))
        return 0

    if action == "clear":
        store.data["goals"] = [g for g in store.goals if not pool_name(g)]
        store.save()
        say("Cleared all pool overrides.")
        return 0

    if action == "remove":
        if not args:
            say("error: pool remove needs at least one concept name")
            return 1

        store.data["goals"] = [
            g for g in store.goals if pool_name(g) not in args
        ]
        store.save()
        say("Removed override(s) for: " + ", ".join(args))
        return 0

    # action == "set"
    if len(args) != 2:
        say("error: pool set needs NAME and N")
        return 1

    name, n_str = args
    try:
        n = int(n_str)
    except ValueError:
        say("error: N must be a whole number")
        return 1

    if a.recursive:
        plan = build_plan(
            lib,
            [name],
            mastered_set(store, lib),
            struggling_set(store, lib),
            last_attempt_map(store, lib),
            require_full_pools=lib.require_full_pools,
        )
        found = prerequisite_concepts(lib, plan)
        if name in lib.concepts:
            found = found | {name}
        counts = {
            c: min(n, len(providers(lib, c)))
            for c in found
            if len(providers(lib, c)) > 1
        }
        if not counts:
            say(
                "No prerequisite concepts with more than one "
                "provider found in %r's prerequisites." % name
            )
            return 0
    else:
        opts = providers(lib, name)
        if n > len(opts):
            say(
                "error: %r requires %d but only %d available"
                % (name, n, len(opts))
            )
            return 1
        counts = {name: n}

    goals = [g for g in store.goals if pool_name(g) not in counts]
    goals += [
        "%d of %s" % (count, concept)
        for concept, count in sorted(counts.items())
    ]
    store.data["goals"] = goals
    store.save()

    say(
        "Set pool override: "
        + ", ".join(
            "%s=%d" % (concept, count)
            for concept, count in sorted(counts.items())
        )
    )
    return 0


def _mastery_action(a, store, say):
    """Run ``mastery set N|clear``, or bare ``mastery`` to show the
    current value; returns an exit code.

    Persists as ``.pblearnrc``'s ``mastery.override`` -- a single,
    home-wide threshold used for *every* loaded question
    unconditionally (see :func:`pblearn.session.effective_mastery`),
    unlike ``mastery.default`` (already supported, unchanged), which
    only fills in for a question that doesn't set its own
    ``mastery:``. This never touches a question file.
    """
    if not a.names:
        try:
            current = rc_int(store.home, "mastery.override", None)
        except RCError as e:
            say("error: %s" % e)
            return 1

        say(
            "Mastery override: %d" % current
            if current is not None
            else "No mastery override set."
        )
        return 0

    action, args = a.names[0], a.names[1:]
    if action not in MASTERY_ACTIONS:
        say("error: unknown mastery action %r" % action)
        return 1

    if action == "clear":
        remove_rc(store.home, ["mastery.override"])
        say("Cleared the mastery override.")
        return 0

    # action == "set"
    if len(args) != 1:
        say("error: mastery set needs N")
        return 1

    try:
        n = int(args[0])
    except ValueError:
        say("error: N must be a whole number")
        return 1

    if n < 1:
        say("error: N must be at least 1")
        return 1

    write_rc(store.home, {"mastery.override": str(n)})
    say("Set mastery override: %d" % n)

    try:
        if rc_bool(store.home, "practice.mode", False):
            say(
                "Note: practice mode is on, so this override has no "
                "effect until 'pblearn practice-mode disable'."
            )
    except RCError:
        pass  # malformed practice.mode would already fail elsewhere

    return 0


def _similarity_action(a, store, say):
    """Run ``similarity set N|clear``, or bare ``similarity`` to show
    the current value; returns an exit code.

    Persists as ``.pblearnrc``'s ``ocr.min_similarity`` -- a single,
    home-wide 0-100 percent threshold (see
    :func:`pblearn.gui.ocr.check_similarity`,
    :data:`pblearn.gui.ocr.DEFAULT_MIN_SIMILARITY`) for how similar an
    edited ``code_handwritten`` submission must stay to its own OCR'd
    handwritten original before it's graded at all. This never
    touches a question file.
    """
    if not a.names:
        try:
            current = rc_int(store.home, "ocr.min_similarity", None)
        except RCError as e:
            say("error: %s" % e)
            return 1

        say(
            "Minimum handwritten similarity: %d%%" % current
            if current is not None
            else "No minimum similarity set (default: 0%)."
        )
        return 0

    action, args = a.names[0], a.names[1:]
    if action not in SIMILARITY_ACTIONS:
        say("error: unknown similarity action %r" % action)
        return 1

    if action == "clear":
        remove_rc(store.home, ["ocr.min_similarity"])
        say("Cleared the minimum similarity (back to the default, 0%).")
        return 0

    # action == "set"
    if len(args) != 1:
        say("error: similarity set needs N")
        return 1

    try:
        n = int(args[0])
    except ValueError:
        say("error: N must be a whole number")
        return 1

    if not 0 <= n <= 100:
        say("error: N must be from 0 to 100")
        return 1

    write_rc(store.home, {"ocr.min_similarity": str(n)})
    say("Set minimum handwritten similarity: %d%%" % n)
    return 0


def _parse_code_handwritten_count(value, say):
    """Parse one ``N|all`` string into a non-negative ``int`` or the
    literal ``"all"``; ``say``-s the specific problem and returns
    ``None`` on failure, so a caller can ``return 1`` immediately.
    """
    if value.strip().lower() == "all":
        return "all"

    try:
        count = int(value)
    except ValueError:
        say("error: count must be a non-negative integer or 'all': %r" % value)
        return None

    if count < 0:
        say("error: count must not be negative: %r" % value)
        return None

    return count


def _say_code_handwritten_shortfall(say, concept, requested, available):
    """Print the shared shortfall warning for ``concept``, used by
    both the single-``CONCEPT`` and ``--all-unconfigured`` forms of
    ``code set`` below.
    """
    say(
        "warning: %r has only %d eligible code question(s) "
        "(questions that teach more than one concept are excluded); "
        "%d will be handwritten, not %d."
        % (concept, available, available, requested)
    )


def _code_action(a, lib, store, say):
    """Run ``code set|clear|list CONCEPT [N|all]``, ``set N|all
    --all-unconfigured`` (the flag last, the same ordering
    ``type-mix set ... --all-unconfigured`` already uses), or bare
    ``code`` (same as ``list``); returns an exit code.

    Persists as ``.pblearnrc``'s ``code_handwritten.<concept>`` -- a
    home-wide, concept-keyed count (or the literal ``all``) of that
    concept's own ``code`` questions practiced as ``code_handwritten``
    instead (see :func:`pblearn.session.effective_type`,
    :meth:`pblearn.library.Library.resolve_code_handwritten_ids`).
    Which specific questions are picked, among a concept's eligible
    (single-concept-teaches) ``code`` questions, is a deterministic
    stable hash-based shuffle, not something this command controls
    directly. This never touches a question file, and never changes
    which plan is active or its goals.

    A question that teaches more than one concept is never eligible,
    for any concept -- see
    :meth:`pblearn.library.Library.code_handwritten_candidates` for
    why. If a concept's configured count exceeds how many eligible
    questions it actually has, ``set`` prints a warning naming the
    shortfall right away (via :func:`_say_code_handwritten_shortfall`)
    rather than silently capping it; ``list`` surfaces the same
    information for every currently-configured concept, read from
    ``lib.code_handwritten_shortfalls`` (already resolved by the
    already-loaded ``lib``).

    ``--all-unconfigured`` writes the same count to every concept
    :attr:`pblearn.library.Library.concepts` currently has that
    *doesn't already* have its own ``code_handwritten`` entry -- a
    one-time bulk convenience, mirroring ``type-mix set
    --all-unconfigured`` exactly, including its "not a living
    default" semantics. ``lib`` is needed both for this form and to
    compute/report shortfalls.
    """
    if not a.names or a.names[0] == "list":
        try:
            mix = rc_code_handwritten(store.home)
        except RCError as e:
            say("error: %s" % e)
            return 1

        if not mix:
            say("No code_handwritten count configured for any concept.")
            return 0

        for concept, count in sorted(mix.items()):
            say("%s: %s" % (concept, count))

        for concept, shortfall in sorted(
            lib.code_handwritten_shortfalls.items()
        ):
            _say_code_handwritten_shortfall(
                say, concept, shortfall["requested"], shortfall["available"]
            )
        return 0

    action, args = a.names[0], a.names[1:]
    if action not in CODE_ACTIONS:
        say("error: unknown code action %r" % action)
        return 1

    if getattr(a, "all_unconfigured", False):
        if action != "set":
            say("error: --all-unconfigured only applies to 'set'")
            return 1

        if len(args) != 1:
            say("error: code set --all-unconfigured needs exactly one N|all")
            return 1

        count = _parse_code_handwritten_count(args[0], say)
        if count is None:
            return 1

        try:
            configured = set(rc_code_handwritten(store.home))
        except RCError as e:
            say("error: %s" % e)
            return 1

        unconfigured = sorted(set(lib.concepts) - configured)
        if not unconfigured:
            say(
                "Every current concept already has a code_handwritten "
                "count configured."
            )
            return 0

        write_rc(
            store.home,
            {"code_handwritten.%s" % c: str(count) for c in unconfigured},
        )
        say(
            "Set code_handwritten to %s for %d unconfigured concept(s)."
            % (count, len(unconfigured))
        )

        if count != "all":
            for concept in unconfigured:
                available = len(lib.code_handwritten_candidates(concept))
                if count > available:
                    _say_code_handwritten_shortfall(
                        say, concept, count, available
                    )
        return 0

    if not args:
        say("error: code %s needs a CONCEPT" % action)
        return 1

    concept, rest = args[0], args[1:]

    if action == "clear":
        remove_rc(store.home, ["code_handwritten.%s" % concept])
        say("Cleared the code_handwritten count for %r." % concept)
        return 0

    # action == "set"
    if len(rest) != 1:
        say("error: code set CONCEPT needs exactly one N|all")
        return 1

    count = _parse_code_handwritten_count(rest[0], say)
    if count is None:
        return 1

    write_rc(store.home, {"code_handwritten.%s" % concept: str(count)})
    say("Set code_handwritten to %s for %r." % (count, concept))

    if count != "all":
        available = len(lib.code_handwritten_candidates(concept))
        if count > available:
            _say_code_handwritten_shortfall(say, concept, count, available)
    return 0


def _practice_mode_action(a, store, say):
    """Run ``practice-mode enable|disable``, or bare ``practice-mode``
    to show the current state; returns an exit code.

    Persists as ``.pblearnrc``'s ``practice.mode`` -- a home-wide flag
    read by :mod:`pblearn.session`/:mod:`pblearn.graph` to relax
    locking, mastery (one correct attempt, ever, masters a question)
    and pool selection (a stable, seeded-random order instead of the
    usual mastery/struggling/load-order preference) all at once. This
    never touches a question file, and never changes which plan is
    active or its goals.
    """
    if not a.names:
        try:
            current = rc_bool(store.home, "practice.mode", False)
        except RCError as e:
            say("error: %s" % e)
            return 1

        say(
            "Practice mode is on."
            if current
            else "Proficiency mode (practice mode is off)."
        )
        return 0

    action = a.names[0]
    if action not in PRACTICE_MODE_ACTIONS:
        say("error: unknown practice-mode action %r" % action)
        return 1

    write_rc(store.home, {"practice.mode": str(action == "enable").lower()})
    say(
        "Practice mode enabled."
        if action == "enable"
        else "Back to proficiency mode."
    )
    return 0


def _mc_action(a, store, say):
    """Run ``mc randomize|no-randomize``, or bare ``mc`` to show the
    current state; returns an exit code.

    Persists as ``.pblearnrc``'s ``mc.randomize_choices`` -- a home-
    wide flag read by :func:`pblearn.session.attempt` and
    :meth:`pblearn.gui.bridge.Api.get_current` to reshuffle every
    ``mc`` question's choices (and recompute the correct letter)
    every time one is shown, instead of always in its authored
    order. Re-rolled on every display, never stable per student or
    question, so this flag has no seeding concern of its own.
    """
    if not a.names:
        try:
            current = rc_bool(store.home, "mc.randomize_choices", False)
        except RCError as e:
            say("error: %s" % e)
            return 1

        say(
            "Multiple-choice order is randomized."
            if current
            else "Multiple-choice order is fixed (not randomized)."
        )
        return 0

    action = a.names[0]
    if action not in MC_ACTIONS:
        say("error: unknown mc action %r" % action)
        return 1

    write_rc(
        store.home,
        {"mc.randomize_choices": str(action == "randomize").lower()},
    )
    say(
        "Multiple-choice order will now be randomized."
        if action == "randomize"
        else "Multiple-choice order is now fixed."
    )
    return 0


LEARN_MORE_WHICH = ("wrong", "right")
LEARN_MORE_KEYS = {
    "wrong": "learn_more.on_wrong",
    "right": "learn_more.on_right",
}


def _learn_more_action(a, store, say):
    """Run ``learn-more wrong|right enable|disable``, or bare
    ``learn-more`` to show both current states; returns an exit code.

    Persists as ``.pblearnrc``'s ``learn_more.on_wrong``/
    ``learn_more.on_right`` -- two independent home-wide flags read
    by :func:`pblearn.session._show_learn_more` (via
    :func:`pblearn.session.attempt`/
    :func:`pblearn.session._code_handwritten`) and
    :meth:`pblearn.gui.bridge.Api.submit` to decide whether to show
    a question's resolved ``learn_more`` text (see
    :func:`pblearn.session.learn_more_text`) after a wrong or a
    right attempt, independently of each other and of
    ``practice.mode``.
    """
    if not a.names:
        try:
            current = {
                which: rc_bool(store.home, key, False)
                for which, key in LEARN_MORE_KEYS.items()
            }
        except RCError as e:
            say("error: %s" % e)
            return 1

        for which in LEARN_MORE_WHICH:
            if current[which]:
                say("Learn-more is shown after a %s answer." % which)
            else:
                say("Learn-more is not shown after a %s answer." % which)
        return 0

    if len(a.names) != 2:
        say("error: usage: learn-more wrong|right enable|disable")
        return 1

    which, action = a.names
    if which not in LEARN_MORE_WHICH:
        say("error: unknown learn-more target %r" % which)
        return 1
    if action not in PRACTICE_MODE_ACTIONS:
        say("error: unknown learn-more action %r" % action)
        return 1

    write_rc(
        store.home, {LEARN_MORE_KEYS[which]: str(action == "enable").lower()}
    )
    say(
        "Learn-more will now be shown after a %s answer." % which
        if action == "enable"
        else "Learn-more will no longer be shown after a %s answer." % which
    )
    return 0


def _parse_type_mix_pairs(pairs, say):
    """Parse ``["TYPE=PCT", ...]`` into ``{type: weight}``, validating
    each ``TYPE`` against :data:`pblearn.question.TYPES` and each
    ``PCT`` as a positive number; returns ``None`` (after ``say``-ing
    the specific problem) on the first bad pair, so a caller can
    ``return 1`` immediately. Shared by ``type-mix set``'s single-
    concept and ``--all-unconfigured`` forms, which otherwise differ
    only in which concept(s) the parsed weights get written to.
    """
    parsed = {}
    for pair in pairs:
        qtype, sep, pct = pair.partition("=")
        if not sep:
            say("error: bad TYPE=PCT: %r" % pair)
            return None

        if qtype not in TYPES:
            say(
                "error: unknown question type %r (choose from %s)"
                % (qtype, ", ".join(TYPES))
            )
            return None

        try:
            weight = float(pct)
        except ValueError:
            say("error: PCT must be a number: %r" % pair)
            return None

        if weight <= 0:
            say("error: PCT must be positive: %r" % pair)
            return None

        parsed[qtype] = weight

    return parsed


def _type_mix_action(a, lib, store, say):
    """Run ``type-mix set|clear|list CONCEPT [TYPE=PCT ...]``, ``set
    TYPE=PCT [TYPE=PCT ...] --all-unconfigured`` (the flag last, the
    same ordering ``pool set GOAL N --recursive`` already uses --
    argparse can't cleanly split a single ``nargs="*"`` positional
    around a flag in the middle), or bare ``type-mix`` (same as
    ``list``); returns an exit code.

    Persists as ``.pblearnrc``'s ``type_mix.<concept>`` -- a
    home-wide, concept-keyed setting read by
    :func:`pblearn.graph.build_plan`'s provider-choice logic to bias
    which questions fill a concept's pool (or its single pick, when
    there's no explicit pool) toward the given type ratio. Weights
    are relative, not required to sum to 100 -- ``code=8,mc=1,short=1``
    picks in exactly the same proportions as ``code=80,mc=10,short=10``.
    ``TYPE`` is validated against :data:`pblearn.question.TYPES` here
    -- the one point a value is actually written -- so a type added
    there in the future needs no change here to become usable. This
    never touches a question file, and never changes which plan is
    active or its goals; see :func:`pblearn.session.effective_type`
    for why this is based on each question's own *authored* type, not
    whatever a per-concept ``code_handwritten`` count might remap it
    to at practice time.

    ``--all-unconfigured`` writes the same weights to every concept
    :attr:`pblearn.library.Library.concepts` currently has that
    *doesn't already* have its own ``type_mix`` entry -- a one-time
    bulk convenience, not a living default: a concept added later (by
    importing another module, say) is not retroactively covered, and
    re-running it later only fills in whatever is unconfigured *at
    that later time*, never touching a concept that already has its
    own entry (bulk-applied or hand-set, no distinction). ``lib`` is
    only needed for this form -- plain ``set``/``clear``/``list``
    never consult it.
    """
    if not a.names or a.names[0] == "list":
        try:
            mix = rc_type_mix(store.home)
        except RCError as e:
            say("error: %s" % e)
            return 1

        if not mix:
            say("No type_mix configured for any concept.")
            return 0

        for concept, weights in sorted(mix.items()):
            parts = ", ".join("%s=%g" % (t, w) for t, w in weights.items())
            say("%s: %s" % (concept, parts))
        return 0

    action, args = a.names[0], a.names[1:]
    if action not in TYPE_MIX_ACTIONS:
        say("error: unknown type-mix action %r" % action)
        return 1

    if getattr(a, "all_unconfigured", False):
        if action != "set":
            say("error: --all-unconfigured only applies to 'set'")
            return 1

        if not args:
            say(
                "error: type-mix set --all-unconfigured needs at "
                "least one TYPE=PCT"
            )
            return 1

        parsed = _parse_type_mix_pairs(args, say)
        if parsed is None:
            return 1

        try:
            configured = set(rc_type_mix(store.home))
        except RCError as e:
            say("error: %s" % e)
            return 1

        unconfigured = sorted(set(lib.concepts) - configured)
        if not unconfigured:
            say("Every current concept already has a type mix configured.")
            return 0

        value = ",".join("%s=%g" % (t, w) for t, w in parsed.items())
        write_rc(store.home, {"type_mix.%s" % c: value for c in unconfigured})
        say(
            "Set type mix for %d unconfigured concept(s): %s"
            % (len(unconfigured), value)
        )
        return 0

    if not args:
        say("error: type-mix %s needs a CONCEPT" % action)
        return 1

    concept, rest = args[0], args[1:]

    if action == "clear":
        remove_rc(store.home, ["type_mix.%s" % concept])
        say("Cleared the type mix for %r." % concept)
        return 0

    # action == "set"
    if not rest:
        say("error: type-mix set needs at least one TYPE=PCT")
        return 1

    parsed = _parse_type_mix_pairs(rest, say)
    if parsed is None:
        return 1

    value = ",".join("%s=%g" % (t, w) for t, w in parsed.items())
    write_rc(store.home, {"type_mix.%s" % concept: value})
    say("Set type mix for %r: %s" % (concept, value))
    return 0


def run(a, lib, store, io):
    """Execute the parsed subcommand ``a`` against library, store and I/O."""
    say = io.say

    if a.cmd == "mint":
        return mint.run_mint(a, lib, store, say)

    elif a.cmd == "modules" and a.names and a.names[0] == "new":
        return modules_new(a, a.home, say)

    elif a.cmd == "modules" and a.names and a.names[0] in MODULE_ACTIONS:
        return modules_delete(a, a.home, lib, store, say)

    elif a.cmd == "modules":
        list_modules(a, lib, say)

    elif a.cmd == "questions" and a.names and a.names[0] == "new":
        return questions_new(a, lib, say)

    elif a.cmd == "questions" and a.names and a.names[0] == "remove":
        return questions_remove(a, lib, store, say)

    elif a.cmd == "questions" and a.names and a.names[0] == "copy":
        return questions_copy(a, lib, say)

    elif a.cmd == "questions" and a.names and a.names[0] in QUESTION_ACTIONS:
        return questions_move(a, lib, say)

    elif a.cmd == "questions":
        list_questions(a, lib, say)

    elif a.cmd == "goal":
        before = list(store.goals)

        if a.action == "add":
            for n in a.names:
                count, name = parse_requirement(n)
                if n.strip() == name:
                    lib.expand(n)  # validate
                else:
                    opts = providers(lib, name)
                    if count > len(opts):
                        raise LibraryError(
                            "goal %r requires %d of %r but only %d "
                            "available" % (n, count, name, len(opts))
                        )
                if n not in store.goals:
                    store.goals.append(n)
            store.save()
        elif a.action == "remove":
            store.data["goals"] = [g for g in store.goals if g not in a.names]
            store.save()
        elif a.action == "clear":
            store.data["goals"] = []
            store.save()

        say("Goals: " + (", ".join(store.goals) or "(none)"))

        if store.active and store.goals != before:
            say(
                "Note: plan %r is active, so this change was saved into it. "
                "To work on a different plan, use 'pblearn plan new NAME'."
                % store.active
            )

    elif a.cmd == "plan" and a.names and a.names[0] in PLAN_ACTIONS:
        return plan_action(a, lib, store, say)

    elif a.cmd == "pool":
        return _pool_action(a, lib, store, say)

    elif a.cmd == "mastery":
        return _mastery_action(a, store, say)

    elif a.cmd == "similarity":
        return _similarity_action(a, store, say)

    elif a.cmd == "code":
        return _code_action(a, lib, store, say)

    elif a.cmd == "practice-mode":
        return _practice_mode_action(a, store, say)

    elif a.cmd == "mc":
        return _mc_action(a, store, say)

    elif a.cmd == "learn-more":
        return _learn_more_action(a, store, say)

    elif a.cmd == "type-mix":
        return _type_mix_action(a, lib, store, say)

    elif a.cmd in ("plan", "status"):
        given = getattr(a, "names", None)
        if given:
            # Each name may be a saved plan (expanded to its goals) or,
            # same as before, a goal itself (question id, concept or
            # module), resolved further by build_plan below.
            names = []
            for n in given:
                names.extend(store.plans[n] if n in store.plans else [n])

            if len(given) == 1 and given[0] in store.plans:
                say("Plan: %s (preview)" % given[0])
        else:
            names = store.goals

        if not names:
            if given:
                say(
                    "%r has no goals." % given[0]
                    if len(given) == 1
                    else "Nothing to show: no goals in " + ", ".join(given)
                )
            else:
                say("No goals yet. Try: pblearn goal add intro_python")
            return 0

        if store.active and not given:
            say("Plan: %s" % store.active)

        plan = build_plan(
            lib,
            names,
            mastered_set(store, lib),
            struggling_set(store, lib),
            last_attempt_map(store, lib),
            require_full_pools=lib.require_full_pools,
        )
        mark = lambda q: status_mark(store, lib, q)
        concise = getattr(a, "concise", False)
        sum_by_concepts = getattr(a, "sum_by_concepts", False)
        sum_by_progress = getattr(a, "sum_by_progress", False)
        sum_by_progress_graphics = getattr(a, "sum_by_progress_graphics", False)
        sum_flags = [
            f
            for f, on in (
                ("--sum-by-concepts", sum_by_concepts),
                ("--sum-by-progress", sum_by_progress),
                ("--sum-by-progress-graphics", sum_by_progress_graphics),
            )
            if on
        ]
        if len(sum_flags) > 1:
            say("error: %s can't be used together" % " and ".join(sum_flags))
            return 1

        if sum_by_progress_graphics:
            summary = summarize_by_concepts(lib, plan)
            say(render_concept_progress_graphics(lib, summary, mark))
        elif sum_by_progress:
            summary = summarize_by_concepts(lib, plan)
            say(render_concept_progress(lib, summary, mark))
        elif sum_by_concepts:
            summary = summarize_by_concepts(lib, plan)
            say(render_concept_summary(lib, summary, mark, concise=concise))
        else:
            say(render_tree(lib, plan, mark, concise=concise))

        questions = [q for q in plan.order if q in lib.questions]
        done = sum(mastered(store, lib, q) for q in questions)
        say(
            "\n%d of %d questions mastered.  "
            "([✓] mastered, [?] awaiting review)" % (done, len(questions))
        )

        if a.cmd == "plan":
            say("Order: " + " → ".join(plan.order))

    elif a.cmd == "next":
        q = next_question(store, lib)
        say(
            "Next: %s (%s)" % (lib.questions[q].title, q)
            if q
            else "Nothing available (all mastered, awaiting review, "
            "or no goals)."
        )

    elif a.cmd == "show":
        show(lib.questions[a.id], io) if a.id in lib.questions else say(
            "unknown id"
        )

    elif a.cmd == "reset":
        if a.id not in lib.questions:
            say("unknown id %r" % a.id)
            return 1

        n = store.reset(a.id)
        say(
            "Cleared %d attempt(s) for %r; it is no longer mastered."
            % (n, a.id)
            if n
            else "No attempts recorded for %r." % a.id
        )

    elif a.cmd == "practice":
        qid = a.id or next_question(store, lib)
        if not qid:
            say("Nothing to practice right now.")
            return 0

        if qid not in lib.questions:
            say("unknown id %r" % qid)
            return 1
        attempt(lib.questions[qid], lib, store, io)

    elif a.cmd == "review":
        target = a.passed or a.failed
        if target:
            store.resolve_pending(target, bool(a.passed))
            say(
                "%s marked %s."
                % (target, "correct" if a.passed else "incorrect")
            )

        else:
            pend = store.pending()
            for qid, rec in pend:
                say("%s: %s" % (qid, rec.get("file")))
            if not pend:
                say("No pending submissions.")
            else:
                say("\nUse: pblearn review --pass ID  |  --fail ID")

    return 0


if __name__ == "__main__":
    sys.exit(main())
