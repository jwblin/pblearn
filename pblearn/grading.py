"""Auto-graders. Each returns (correct: bool, feedback: str)."""

import ast
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile

from .rc import rc_grading_toolchain

TIMEOUT = 5
JAVA_COMPILE_TIMEOUT = 10
JAVA_RUN_TIMEOUT = 5


def _exe_name(name):
    """``name`` with Windows' executable suffix appended.

    Needed anywhere a candidate path is checked with a literal
    ``os.path.exists()`` rather than resolved via ``PATH`` --
    ``shutil.which()`` and Windows' own ``CreateProcess`` both
    consult ``PATHEXT``/append ``.exe`` automatically for a bare
    name, but a plain filesystem existence check never does, so a
    real JDK's ``bin\\java.exe`` would otherwise never be found by
    name alone (confirmed directly: a real Windows JDK install's
    ``java.exe`` exists under that exact name, not the bare ``java``
    a naive check would look for).
    """
    return name + ".exe" if sys.platform == "win32" else name


def bundled_bin(subdir, name):
    """Return the path to a packaged-build binary, or ``name`` bare to
    fall back to ``PATH`` otherwise.

    A PyInstaller build (``sys.frozen``) places a per-OS JRE under
    ``jre/`` and a Tesseract OCR binary under ``tesseract/`` alongside
    the app itself (see ``packaging/pblearn.spec``), so Java grading
    and OCR work with no system install. An unfrozen run (source
    checkout, ``pip install``) has no such directory, so this returns
    ``name`` unchanged and callers get the exact same ``PATH``-based
    behavior as before this existed.

    Tries two locations, in order, for exactly this reason: a plain
    PyInstaller onedir build (``pblearn-cli`` everywhere, and
    ``pblearn`` itself on Linux/Windows) really does put ``subdir``
    right next to ``sys.executable``, but macOS's ``BUNDLE()`` step
    (``pblearn.app`` specifically, confirmed directly from a real
    user's "Tesseract not installed" report on a macOS binary that
    *does* bundle it) relocates every ``datas`` entry into
    ``Contents/Resources/`` instead, one level up and over from
    ``Contents/MacOS/<executable>`` where ``sys.executable`` actually
    lives -- the first candidate, matching every other platform/
    target combination, never exists there, so this project's own
    `code`/OCR grading silently fell back to an unqualified ``name``
    (a bare ``PATH`` lookup) and failed with "not installed" on a
    machine that never needed anything installed, not just for
    Tesseract but for the bundled JRE the exact same way.
    """
    if not getattr(sys, "frozen", False):
        return name

    exe = _exe_name(name)
    exe_dir = os.path.dirname(sys.executable)
    for candidate in (
        os.path.join(exe_dir, subdir, exe),
        os.path.normpath(os.path.join(exe_dir, "..", "Resources", subdir, exe)),
    ):
        if os.path.exists(candidate):
            return candidate

    return name


def _toolchain_for(language, rc_source):
    """``rc_grading_toolchain(rc_source)``'s entry for ``language``,
    or the "nothing configured" default if ``rc_source`` is ``None``
    (no :class:`pblearn.store.Store` in scope, e.g. a direct call
    with no home/clone context at all) or has nothing set for this
    language -- never raises, same as every ``rc_*`` reader does for
    a missing key.
    """
    if rc_source is None:
        return {"interpreter": None, "extra_path": []}

    return rc_grading_toolchain(rc_source).get(
        language, {"interpreter": None, "extra_path": []}
    )


def _extra_path_writable(extra_path):
    """Whether every directory in ``extra_path`` can be written to by
    this process, checked directly (``os.access``) rather than
    assumed -- a teacher-provided directory may be shared or
    read-only (e.g. a network drive). An empty ``extra_path`` is
    trivially writable: there's nothing to write into, so nothing
    needs suppressing.
    """
    return all(os.access(p, os.W_OK) for p in extra_path)


def _resolve_python_command(rc_source):
    """``(argv_prefix, extra_path)`` for running student Python code
    -- see wiki/decisions/grading-toolchain-resolution.md for the
    full precedence this implements and why.

    Unfrozen: always ``[sys.executable, "-I"]``, unconditionally --
    today's only behavior; there's no fallback case for "the
    interpreter already running pblearn." Frozen: (1) an
    rc-overridden interpreter, (2) a real ``python3``/``python``
    discovered on ``PATH``, (3) the frozen binary itself via
    ``--pblearn-internal-run`` (today's only behavior). ``-I`` is
    dropped on tiers 1/2: once a real external interpreter is in
    play (configured or discovered), isolating it from its own
    environment no longer serves the purpose ``-I`` exists for --
    the whole point of these tiers is "use what's actually installed
    there."
    """
    toolchain = _toolchain_for("python", rc_source)
    extra_path = toolchain["extra_path"]

    if not getattr(sys, "frozen", False):
        return [sys.executable, "-I"], extra_path

    if toolchain["interpreter"]:
        return [toolchain["interpreter"]], extra_path

    discovered = shutil.which("python3") or shutil.which("python")
    if discovered:
        return [discovered], extra_path

    return [sys.executable, "--pblearn-internal-run"], extra_path


def _top_level_imports(source):
    """The set of top-level module names ``source`` references
    anywhere in it (``import foo.bar`` -> ``"foo"``, ``from foo.bar
    import baz`` -> ``"foo"``) -- walks the *whole* tree via
    :func:`ast.walk`, not just the module's own top level, since an
    import can sit inside a function or class body too.

    A relative import (``from . import x``, ``node.level > 0``) is
    skipped: it names something relative to wherever this source
    ends up running from, never an installable third-party package,
    so there's nothing meaningful to check it against.

    Returns an empty set, rather than raising, if ``source`` doesn't
    even parse -- this exists to catch a missing *dependency*, not to
    validate authored syntax (a concern this isn't built to report
    on, and one real run's own normal grading will surface anyway).
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()

    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                names.add(node.module.split(".")[0])

    return names


_IMPORT_CHECK_SCRIPT = """\
import importlib.util
import sys

for name in sys.argv[1:]:
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        print(name)
"""


def _find_missing_modules(names, rc_source):
    """Given top-level module names (see :func:`_top_level_imports`),
    return the subset that aren't importable in the interpreter that
    would actually grade a Python question -- resolved the same way
    :func:`_run_python` resolves it (:func:`_resolve_python_command`,
    honoring ``.pblearnrc``'s own ``grading.python.interpreter``
    override if set), since that can differ from the interpreter
    running pblearn itself.

    A quick ``importlib.util.find_spec()`` lookup, run in a small
    subprocess against ``names``, not a real ``import`` of each --
    ``find_spec()`` only resolves whether a module *could* be
    imported, without running its own top-level code, so a heavy or
    side-effecting third-party package (one that opens a window,
    talks to hardware, etc. at import time) is never actually
    triggered just to check this. A failed subprocess (an
    unexpected crash, not a normal result) is treated as "nothing
    missing" rather than raising -- this check must never be the
    reason grading itself breaks.
    """
    if not names:
        return []

    argv_prefix, _ = _resolve_python_command(rc_source)

    with tempfile.TemporaryDirectory() as d:
        script = os.path.join(d, "_import_check.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(_IMPORT_CHECK_SCRIPT)

        try:
            r = subprocess.run(
                argv_prefix + [script] + sorted(names),
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return []

    if r.returncode != 0:
        return []

    return [line for line in r.stdout.splitlines() if line.strip()]


def _missing_solution_module_message(missing):
    """The :class:`GradingUnavailableError` message for a reference
    solution that imports a module this environment doesn't have --
    see :func:`_find_missing_modules`, called by :func:`grade_code`
    before the student's own code ever runs, for any ``language:
    python`` question with a ``solution`` block.

    Points at the GUI's About window / ``pblearn env`` for the
    environment's own name and location, rather than repeating them
    inline here -- this message only ever needs to say *that* a
    module is missing, not duplicate information already shown
    elsewhere in exactly one place.
    """
    plural = len(missing) > 1
    names = ", ".join("'%s'" % n for n in sorted(missing))

    return (
        "This question's reference solution requires the Python "
        "module%s %s, which %s not installed in this pblearn conda "
        "environment. Use `conda install` or `pip install` inside "
        "that environment to add %s. The environment's name and "
        "location are shown in the GUI's About window, or via "
        "`pblearn env` on the command line."
        % (
            "s" if plural else "",
            names,
            "are" if plural else "is",
            "them" if plural else "it",
        )
    )


def _missing_module_note(language, err):
    """A short, generic note to append to a Python "error" outcome's
    feedback when the failure was specifically an unresolvable
    import (``ModuleNotFoundError: No module named 'x'`` on the last
    traceback line) -- never naming the module, the same "class name
    only, never the message" policy :func:`_error_class_name` already
    follows for the rest of this line, since a package genuinely
    missing from this environment and a typo'd, nonexistent one
    produce the exact same error and can't be told apart. The
    attempt is still graded wrong either way (see
    :func:`grade_code`'s own docstring) -- this just names *why*, a
    plausible lead rather than a verdict.

    Unconditional, unlike the rest of this outcome's own feedback
    (gated behind ``practice_mode`` -- see :func:`_failure_feedback`):
    this is environment information, not a hint about the solution,
    and nothing in it exceeds what the student's own ``import``
    statement already told them.
    """
    if language != "python":
        return ""

    lines = [l for l in err.strip().splitlines() if l.strip()]
    if not lines:
        return ""

    if re.match(r"^ModuleNotFoundError: No module named", lines[-1]):
        return "Your answer is trying to use a module that is not installed."

    return ""


def _resolve_java_bin(name, rc_source):
    """The ``javac``/``java`` binary to invoke -- generalizes
    :func:`bundled_bin` with an rc override ahead of it. See
    wiki/decisions/grading-toolchain-resolution.md.

    (1) an rc-overridden JDK/JRE home's own ``bin/<name>``, if it
    exists; (2) ``$JAVA_HOME/bin/<name>``, if set and it exists --
    confirmed directly as the fix for a real bug: a conda-installed
    JDK's own ``bin/java.exe`` is a tiny launcher shim that spawns
    the real JVM as a *child* process, which a plain ``PATH`` lookup
    (tier 3 below) would still find and invoke, but preferring the
    real JVM directly here avoids going through that shim at all
    (see :func:`_run_with_timeout` for the other half of this fix,
    needed regardless for any other shim-wrapping JDK distribution);
    (3) ``<name>`` discovered on ``PATH`` if frozen (today's
    *unfrozen* behavior, now also available when frozen); (4) the
    bundled JRE if frozen and nothing else resolved (today's only
    frozen behavior); unfrozen with no override and no ``JAVA_HOME``,
    a bare ``PATH`` lookup (today's only behavior, unchanged).
    """
    toolchain = _toolchain_for("java", rc_source)
    if toolchain["interpreter"]:
        candidate = os.path.join(
            toolchain["interpreter"], "bin", _exe_name(name)
        )
        if os.path.exists(candidate):
            return candidate

    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidate = os.path.join(java_home, "bin", _exe_name(name))
        if os.path.exists(candidate):
            return candidate

    if not getattr(sys, "frozen", False):
        return name

    discovered = shutil.which(name)
    if discovered:
        return discovered

    return bundled_bin("jre/bin", name)


class GradingUnavailableError(Exception):
    """Raised when a code question's language runtime/toolchain isn't
    installed (e.g. no JDK on PATH for a ``language: java`` question).

    This is an environment problem, not a graded wrong answer -- every
    caller (``session.py``'s ``attempt()``, ``gui/bridge.py``'s
    ``Api.submit()``) must catch this separately and skip recording an
    attempt, the same way a failed OCR read skips recording one for
    ``code_handwritten`` (see
    wiki/decisions/multi-language-code-questions.md).
    """

    pass


def grade_mc(q, response, practice_mode=False, rc_source=None):
    """Grade a multiple-choice response (a letter) against the answer key.

    ``practice_mode``/``rc_source`` are accepted (and ignored) only
    so every grader shares one call signature for
    :mod:`pblearn.gui.bridge`'s type-keyed dispatch -- an mc
    question's feedback is already just "Not quite.", nothing
    further to withhold or reveal between modes the way
    :func:`grade_code`'s traceback/timeout/diff detail is, and it has
    no interpreter/compiler of its own for ``rc_source`` to resolve.
    """
    ok = response.strip().lower() == q.answer[0].strip().lower()
    return ok, "" if ok else "Not quite."


def grade_short(q, response, practice_mode=False, rc_source=None):
    """Grade a short-answer response by normalized match or ``re:`` regex.

    ``practice_mode``/``rc_source`` are accepted (and ignored); see
    :func:`grade_mc`'s own docstring for why.
    """
    norm = " ".join(response.lower().split())

    for a in q.answer:
        if a.startswith("re:"):
            if re.fullmatch(a[3:], response.strip(), re.I):
                return True, ""
        elif norm == " ".join(a.lower().split()):
            return True, ""

    return False, "Not quite."


def _run_python(source, stdin="", rc_source=None):
    """Run Python source in a fresh interpreter.

    Returns (outcome, stdout, stderr); outcome is "ok", "timeout" or
    "error" (a nonzero exit). ``rc_source`` (a :class:`pblearn.store.
    Store`'s own ``rc_source``) resolves which interpreter actually
    runs this and any configured ``extra_path`` -- see
    :func:`_resolve_python_command` and
    wiki/decisions/grading-toolchain-resolution.md.

    Unfrozen with nothing configured, this spawns a real
    ``python -I path``. In a PyInstaller-frozen build with nothing
    configured, ``sys.executable`` is the frozen ``pblearn`` binary
    itself, not a generic interpreter, so ``-I path`` would just
    re-launch pblearn's own CLI with those as its argv rather than
    execute the student's script. Instead the frozen binary is
    re-invoked with the internal ``--pblearn-internal-run`` flag
    (handled in ``pblearn/__main__.py``, before any CLI argument
    parsing), which just runs the given file and exits -- since it's
    the same frozen process, anything bundled into it (numpy,
    matplotlib) is already importable with no separate bundling step
    for this worker. ``-I``'s isolation from user site-packages/
    environment is moot either way in a frozen build, since there's
    no ambient site-packages to isolate from.
    """
    argv_prefix, extra_path = _resolve_python_command(rc_source)

    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "student.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write(source)

        if extra_path:
            # -I (today's default tiers) unconditionally ignores
            # PYTHONPATH, so extra_path can't be delivered via env --
            # a tiny bootstrap script inserts it directly instead,
            # then hands off to the student's own file exactly as
            # runpy.run_path would. sys.dont_write_bytecode is set
            # here, not via a -B argv flag, since the frozen tier's
            # --pblearn-internal-run sentinel requires exactly 3
            # argv entries and a flag would break that.
            bootstrap_lines = ["import sys, runpy"]
            if not _extra_path_writable(extra_path):
                bootstrap_lines.append("sys.dont_write_bytecode = True")
            bootstrap_lines.append("sys.path[0:0] = %r" % extra_path)
            bootstrap_lines.append(
                "runpy.run_path(%r, run_name='__main__')" % p
            )
            bootstrap = os.path.join(d, "_bootstrap.py")
            with open(bootstrap, "w", encoding="utf-8") as f:
                f.write("\n".join(bootstrap_lines) + "\n")
            cmd = argv_prefix + [bootstrap]
        else:
            cmd = argv_prefix + [p]

        try:
            r = subprocess.run(
                cmd,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
                cwd=d,
                env={**os.environ, "MPLBACKEND": "Agg"},
            )
        except subprocess.TimeoutExpired:
            return (
                "timeout",
                "",
                "Timed out after %ds (infinite loop?)" % TIMEOUT,
            )

        if r.returncode != 0:
            return "error", r.stdout, r.stderr

        return "ok", r.stdout, r.stderr


def _kill_process_tree(proc):
    """Kill ``proc`` and any descendants it spawned, not just ``proc``
    itself -- see :func:`_run_with_timeout` for why this matters.
    """
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
        )
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.kill()


def _run_with_timeout(cmd, input=None, capture_output=False, **kwargs):
    """Like ``subprocess.run(cmd, ..., timeout=...)``, except a
    timeout kills the whole process tree, not just ``cmd`` itself.

    Confirmed directly as a real, otherwise-silent hang: a JDK
    launcher (conda's ``java.exe``/``javac.exe`` on Windows,
    confirmed directly; plausibly other JDK distributions' own
    launcher shims elsewhere) can spawn the real JVM as a *child*
    process rather than exec'ing into it. ``subprocess.run``'s own
    timeout handling kills only its direct child -- the real JVM is
    then orphaned, keeps running, and still holds the inherited
    stdout/stderr pipe write ends open, so the ``communicate()``
    ``subprocess.run`` does after killing never sees EOF and never
    returns, hanging grading forever instead of raising
    ``TimeoutExpired`` -- exactly what a student's infinite Java loop
    did. Spawning this process's own session/process group (POSIX)
    lets a single kill reach every descendant; Windows has no
    equivalent at spawn time, so ``taskkill /T`` (kill the whole
    process tree by PID) is used instead once a timeout actually
    fires.
    """
    if capture_output:
        kwargs.setdefault("stdout", subprocess.PIPE)
        kwargs.setdefault("stderr", subprocess.PIPE)
    if input is not None:
        kwargs["stdin"] = subprocess.PIPE
    if sys.platform != "win32":
        kwargs.setdefault("start_new_session", True)
    timeout = kwargs.pop("timeout", None)

    proc = subprocess.Popen(cmd, **kwargs)
    try:
        stdout, stderr = proc.communicate(input=input, timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        proc.communicate()
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def _run_java(source, stdin="", rc_source=None):
    """Compile and run Java source in a fresh directory.

    The source's top-level public class must be named ``Main`` --
    Java requires the file name to match the public class name, so
    the student's own ``starter``/``solution`` is written to
    ``Main.java`` regardless of what they name their class; a
    mismatch surfaces as an ordinary "compile_error" outcome via
    javac's own clear message, needing no extra validation here.

    Returns (outcome, stdout, stderr); outcome is "ok", "timeout",
    "error" (a nonzero exit at runtime) or "compile_error".
    ``rc_source`` resolves ``javac``/``java`` and any configured
    ``extra_path`` -- see :func:`_resolve_java_bin` and
    wiki/decisions/grading-toolchain-resolution.md. A classpath entry
    doubles as an implicit sourcepath (confirmed directly), so an
    ``extra_path`` directory of raw, uncompiled ``.java`` source works
    the same as one of pre-compiled ``.class``/``.jar`` files.

    Raises GradingUnavailableError if ``javac``/``java`` aren't on
    PATH -- see that class's docstring for why this is raised rather
    than returned as an ordinary wrong-answer outcome.
    """
    toolchain = _toolchain_for("java", rc_source)
    extra_path = toolchain["extra_path"]
    redirect_compile_output = extra_path and not _extra_path_writable(
        extra_path
    )

    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "Main.java")
        with open(p, "w", encoding="utf-8") as f:
            f.write(source)

        cp = os.pathsep.join([d] + extra_path)
        compile_cmd = [_resolve_java_bin("javac", rc_source)]
        if redirect_compile_output:
            # extra_path isn't writable -- javac would otherwise write
            # a discovered source file's .class back next to it.
            # Redirecting *all* output (including Main.class) to d
            # (always writable) is simpler than redirecting only the
            # discovered files, and has no other effect.
            compile_cmd += ["-d", d]
        compile_cmd += ["-cp", cp, "Main.java"]

        try:
            c = _run_with_timeout(
                compile_cmd,
                capture_output=True,
                text=True,
                timeout=JAVA_COMPILE_TIMEOUT,
                cwd=d,
            )
        except subprocess.TimeoutExpired:
            return (
                "timeout",
                "",
                "Compile timed out after %ds" % JAVA_COMPILE_TIMEOUT,
            )
        except FileNotFoundError as e:
            raise GradingUnavailableError(
                "Java grading requires a JDK installed (e.g. apt "
                "install default-jdk). %s" % e
            )

        if c.returncode != 0:
            return "compile_error", "", c.stderr

        try:
            r = _run_with_timeout(
                [_resolve_java_bin("java", rc_source), "-cp", cp, "Main"],
                input=stdin,
                capture_output=True,
                text=True,
                timeout=JAVA_RUN_TIMEOUT,
                cwd=d,
            )
        except subprocess.TimeoutExpired:
            return (
                "timeout",
                "",
                "Timed out after %ds (infinite loop?)" % JAVA_RUN_TIMEOUT,
            )
        except FileNotFoundError as e:
            raise GradingUnavailableError(
                "Java grading requires a JDK installed (e.g. apt "
                "install default-jdk). %s" % e
            )

        if r.returncode != 0:
            return "error", r.stdout, r.stderr

        return "ok", r.stdout, r.stderr


_RUNNERS = {"python": _run_python, "java": _run_java}

_JAVA_TESTS_TEMPLATE = """\
public class Tests {
    public static void main(String[] args) throws Exception {
%s
    }
}
"""


def _wrap_java_tests(tests_body):
    """Indent ``tests_body`` into the body of a generated ``Tests``
    class's ``main()`` method (see ``_run_java_tests_plain_main``).
    """
    indented = "\n".join(
        "        " + line if line.strip() else line
        for line in tests_body.splitlines()
    )
    return _JAVA_TESTS_TEMPLATE % indented


def _run_java_tests_plain_main(source, tests_body, rc_source=None):
    """The ``("java", "plain-main")`` test-framework runner.

    Compiles the student's ``source`` as ``Main.java`` alongside a
    generated ``Tests.java`` (``tests_body`` wrapped as the body of a
    ``main()`` method -- see :func:`_wrap_java_tests`), then runs it
    with ``java -ea`` so a plain ``assert`` statement in ``tests_body``
    actually throws on failure (Java disables ``assert`` by default;
    without ``-ea`` every tests block would silently "pass"
    regardless of content).

    The generated class is always named ``Tests`` -- a question's own
    `Main` must not reuse that name. ``tests_body`` calls `Main`'s own
    public static methods directly (e.g. ``assert Main.sum(new int[]
    {1, 2, 3}) == 6;``) -- unlike a Python ``tests`` block, it cannot
    reference a local variable from inside `Main`'s own ``main()``,
    since `Tests` runs as its own separate program. A `Main`/`Tests`
    compile error (e.g. the tests block calls a method `Main` doesn't
    define) is an ordinary "compile_error" outcome, javac's own
    message explaining why, same as any other Java compile error.

    Returns (outcome, stdout, stderr), same vocabulary as
    :func:`_run_java`. Raises GradingUnavailableError the same way.
    ``rc_source`` resolves the toolchain exactly as :func:`_run_java`
    does -- see that function's own docstring.
    """
    toolchain = _toolchain_for("java", rc_source)
    extra_path = toolchain["extra_path"]
    redirect_compile_output = extra_path and not _extra_path_writable(
        extra_path
    )

    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "Main.java"), "w", encoding="utf-8") as f:
            f.write(source)
        with open(os.path.join(d, "Tests.java"), "w", encoding="utf-8") as f:
            f.write(_wrap_java_tests(tests_body))

        cp = os.pathsep.join([d] + extra_path)
        compile_cmd = [_resolve_java_bin("javac", rc_source)]
        if redirect_compile_output:
            compile_cmd += ["-d", d]
        compile_cmd += ["-cp", cp, "Main.java", "Tests.java"]

        try:
            c = _run_with_timeout(
                compile_cmd,
                capture_output=True,
                text=True,
                timeout=JAVA_COMPILE_TIMEOUT,
                cwd=d,
            )
        except subprocess.TimeoutExpired:
            return (
                "timeout",
                "",
                "Compile timed out after %ds" % JAVA_COMPILE_TIMEOUT,
            )
        except FileNotFoundError as e:
            raise GradingUnavailableError(
                "Java grading requires a JDK installed (e.g. apt "
                "install default-jdk). %s" % e
            )

        if c.returncode != 0:
            return "compile_error", "", c.stderr

        try:
            r = _run_with_timeout(
                [
                    _resolve_java_bin("java", rc_source),
                    "-ea",
                    "-cp",
                    cp,
                    "Tests",
                ],
                capture_output=True,
                text=True,
                timeout=JAVA_RUN_TIMEOUT,
                cwd=d,
            )
        except subprocess.TimeoutExpired:
            return (
                "timeout",
                "",
                "Timed out after %ds (infinite loop?)" % JAVA_RUN_TIMEOUT,
            )
        except FileNotFoundError as e:
            raise GradingUnavailableError(
                "Java grading requires a JDK installed (e.g. apt "
                "install default-jdk). %s" % e
            )

        if r.returncode != 0:
            return "error", r.stdout, r.stderr

        return "ok", r.stdout, r.stderr


_TEST_RUNNERS = {("java", "plain-main"): _run_java_tests_plain_main}


def _error_class_name(stderr):
    """The exception class name from the last non-blank line of a
    Python traceback or SyntaxError report (``"NameError"`` from
    ``"NameError: name 'x' is not defined"``), or ``""`` if the line
    doesn't look like one (e.g. empty stderr).

    Deliberately stops at the class name alone -- never the message
    after the colon, which can itself quote back part of the
    student's own source or data (see :func:`grade_code`'s own
    ``practice_mode`` note for why that's the line drawn here).
    """
    lines = [l for l in stderr.strip().splitlines() if l.strip()]
    if not lines:
        return ""

    m = re.match(r"^([A-Za-z_][\w.]*)", lines[-1])
    return m.group(1) if m else ""


def _error_class_name_java(stderr):
    """The exception class name from a Java uncaught-exception trace
    (``"AssertionError"`` from ``'Exception in thread "main"
    java.lang.AssertionError: message\\n\\tat Tests.main(...)'``), or
    ``""`` if the text doesn't look like one.

    Unlike a Python traceback, the type is on the trace's *first*
    line, not its last -- :func:`_error_class_name` looks in the
    wrong place for Java output, which is why this is a separate
    function rather than a shared one. Same "class name only, never
    the message" policy as :func:`_error_class_name`.
    """
    lines = [l for l in stderr.strip().splitlines() if l.strip()]
    if not lines:
        return ""

    m = re.match(r'^Exception in thread "[^"]*" ([\w.$]+)', lines[0])
    if not m:
        return ""

    return m.group(1).rsplit(".", 1)[-1]


def _failure_feedback(outcome, err, practice_mode, error_extractor, language):
    """Map a non-"ok" runner outcome (``"timeout"``/``"compile_error"``/
    ``"error"``) to ``(False, feedback)``, the shared rule
    :func:`grade_code`'s docstring documents -- ``error_extractor`` is
    the language-specific exception-class-name picker
    (:func:`_error_class_name` for Python, :func:`_error_class_name_java`
    for Java) used only for the ``"error"`` case. ``language`` gates
    :func:`_missing_module_note`, appended to an ``"error"`` outcome's
    feedback regardless of ``practice_mode`` -- see that function's
    own docstring for why this one note isn't gated the same way the
    rest of this outcome's detail is.
    """
    if outcome == "timeout":
        return False, err if practice_mode else ""
    if outcome == "compile_error":
        return False, err if practice_mode else ""

    feedback = error_extractor(err) if practice_mode else ""
    note = _missing_module_note(language, err)
    if note:
        feedback = "%s\n\n%s" % (feedback, note) if feedback else note

    return False, feedback


def grade_code(q, source, practice_mode=False, rc_source=None):
    """Run student code in a separate process (no sandbox beyond that).

    Dispatches on ``q.language`` (default ``"python"``) to one of
    ``_RUNNERS`` -- see ``_run_python``/``_run_java``'s own
    docstrings for the per-language mechanics. May raise
    GradingUnavailableError if that language's toolchain isn't
    installed (Java only), or -- ``language: python`` only -- if the
    question's own ``solution`` block imports a module this
    environment doesn't have (checked once, upfront, before the
    student's own code ever runs: see ``_top_level_imports``/
    ``_find_missing_modules``; a broken question is an environment
    problem regardless of what the student submits, the same
    reasoning as a missing JDK). Callers must catch this separately,
    see that class's docstring.

    Separately -- not raised, since it isn't an environment problem
    the same way -- if the *student's own* code (not the solution)
    fails with an unresolvable import, the ordinary wrong-answer
    feedback below gets one extra, unconditional note added (see
    ``_missing_module_note``): a package genuinely missing from this
    environment and a typo'd, nonexistent one produce the exact same
    error and can't be told apart, so this is still graded wrong
    either way, exactly like any other bug in the student's answer.

    ``rc_source`` (a :class:`pblearn.store.Store`'s own
    ``rc_source``, left unset by direct/test callers with no home
    context) resolves which interpreter/compiler actually grades this
    -- see wiki/decisions/grading-toolchain-resolution.md.

    A question needs at least one of a ``tests`` or an ``expected``
    block (enforced at parse time, see ``question.py``); if it has
    both, both must pass. **How** ``tests`` is checked depends on
    ``q.test_framework`` (also resolved in ``question.py``, defaulting
    per language via ``TEST_FRAMEWORKS``):

    - ``("python", "script")`` -- the only framework that predates
      ``language:``/``test_framework:`` existing as fields at all --
      checks both from a *single* run: ``tests`` is appended after the
      student's source, exactly as when it's the only block, and its
      ``assert``s normally print nothing of their own, so the one
      run's stdout is still exactly what the student's own code
      printed, safe to compare against ``expected`` too.
    - Every other ``(language, test_framework)`` -- today, only
      ``("java", "plain-main")`` -- checks them from *two* separate
      runs instead, via ``_TEST_RUNNERS[(q.language, q.test_framework)]``
      then the plain per-language runner: a generated test harness
      calls into the student's own named methods, so it can't also be
      the thing whose output gets compared against ``expected`` the
      way Python's single appended script can. See
      ``_run_java_tests_plain_main``'s docstring for why.

    Either way, ``tests`` failing is reported before ``expected`` is
    even checked -- for the single-run path because there's only one
    outcome to report; for the two-run path because the first run is
    never even attempted once ``tests`` has already failed.

    ``practice_mode`` (``lib.practice_mode``, threaded through by
    every caller) controls how much detail a *failing* attempt's
    feedback carries, independently for each of the four distinct
    ways a code question can fail -- see
    wiki/decisions/traceback-feedback.md for the full reasoning, not
    just this summary (``_failure_feedback`` implements the shared
    part of this rule):

    - **An exception or a failing ``tests`` assert** (``outcome ==
      "error"``, a real nonzero exit code). Proficiency mode: no
      detail at all (``""``) -- the CLI/GUI already show their own
      "Incorrect." verdict alongside this string, and proficiency
      mode is explicitly the mastery-testing mode, where the point is
      assessing the student, not coaching them through the failure.
      Practice mode: just the exception's *class name* (``"NameError"``,
      never the message or the real traceback/file path) via
      :func:`_error_class_name` (Python) or :func:`_error_class_name_java`
      (Java, including a failing ``assert`` in a ``plain-main`` tests
      run) -- enough of a hint to look the right thing up without
      handing over the message text, which can itself echo back the
      student's own data/source. One exception to this gate,
      Python-only: an unresolvable import gets its own plain note
      regardless of ``practice_mode`` (see
      :func:`_missing_module_note`) -- environment information, not a
      hint about the solution.
    - **A timeout** (``outcome == "timeout"``, a runner's own
      ``TimeoutExpired`` branch -- an infinite loop, not an
      exception). Proficiency mode: ``""``. Practice mode: the
      runner's own crafted ``"Timed out after Ns (infinite loop?)"``
      message, shown as-is -- it already never revealed anything
      beyond that one, deliberately unspecific diagnosis, so there
      was nothing to additionally withhold even in proficiency mode's
      terms; it's still gated the same way as the other two for
      consistency, not because it ever needed to be.
    - **A clean run with the wrong output** (``outcome == "ok"``,
      ``tests`` already passed if present, ``expected`` doesn't match).
      Proficiency mode: ``""``. Practice mode: the real
      ``"Expected output:\\n...\\nYour output:\\n..."`` diff.
    - **A Java compile error** (``outcome == "compile_error"``, no
      Python equivalent). Proficiency mode: ``""``. Practice mode:
      the compiler's own stderr text verbatim -- there's no
      "exception class name" to extract the way a runtime failure
      has one, but this can never leak the *solution* either way,
      since a compile error only ever echoes back the student's own
      submitted source (for a ``plain-main`` tests compile error,
      most often naming a method the ``tests`` block called that
      ``Main`` doesn't actually define).

    A passing attempt's feedback (``""``) is unaffected by
    ``practice_mode`` either way -- there is nothing to withhold from
    a correct answer.
    """
    error_extractor = (
        _error_class_name_java if q.language == "java" else _error_class_name
    )

    if q.language == "python":
        solution = q.blocks.get("solution")
        if solution:
            missing = _find_missing_modules(
                _top_level_imports(solution), rc_source
            )
            if missing:
                raise GradingUnavailableError(
                    _missing_solution_module_message(missing)
                )

    if q.language == "python" and q.test_framework == "script":
        combined = source
        if "tests" in q.blocks:
            combined = combined + "\n\n" + q.blocks["tests"]

        outcome, out, err = _RUNNERS["python"](
            combined, q.blocks.get("stdin", ""), rc_source=rc_source
        )
        if outcome != "ok":
            return _failure_feedback(
                outcome, err, practice_mode, error_extractor, q.language
            )
    else:
        out = ""
        if "tests" in q.blocks:
            runner = _TEST_RUNNERS[(q.language, q.test_framework)]
            outcome, _, err = runner(
                source, q.blocks["tests"], rc_source=rc_source
            )
            if outcome != "ok":
                return _failure_feedback(
                    outcome, err, practice_mode, error_extractor, q.language
                )

        if "expected" in q.blocks:
            outcome, out, err = _RUNNERS[q.language](
                source, q.blocks.get("stdin", ""), rc_source=rc_source
            )
            if outcome != "ok":
                return _failure_feedback(
                    outcome, err, practice_mode, error_extractor, q.language
                )

    if "expected" in q.blocks:
        want = q.blocks["expected"].rstrip()
        if out.rstrip() != want:
            if not practice_mode:
                return False, ""
            return False, "Expected output:\n%s\nYour output:\n%s" % (
                want,
                out.rstrip(),
            )

    return True, ""


_MATH_EXPR_SCRIPT_BODY = '''\
def _parse(s):
    """Try sympy's own syntax first (handles "2x", "x^2", "sqrt(x)"
    via the implicit-multiplication/caret transformations -- no
    LaTeX needed for ordinary input), then LaTeX as a fallback --
    real LaTeX (backslashes, \\\\frac{}) essentially never parses as
    valid sympy syntax by accident, so chaining the two is safe.
    Raises the sympy-syntax attempt's own exception if both fail,
    since that's usually the more informative one for plain typos.
    """
    import sympy
    from sympy.parsing.sympy_parser import (
        parse_expr,
        standard_transformations,
        implicit_multiplication_application,
        convert_xor,
    )

    transformations = standard_transformations + (
        implicit_multiplication_application,
        convert_xor,
    )
    try:
        return parse_expr(s, transformations=transformations)
    except Exception as sympy_exc:
        try:
            from sympy.parsing.latex import parse_latex

            return parse_latex(s)
        except Exception:
            raise sympy_exc


def _equivalent(student, canonical):
    """Whether student's parsed answer matches canonical: for an
    equation, by comparing solved solution sets (a bare value from
    the student is checked for membership in that set, so "3" matches
    a canonical "x = 3" without the student needing to restate the
    variable); for a plain expression, by symbolic equivalence
    (``simplify(student - canonical) == 0``). A type mismatch (one
    side an equation, the other not) is never equivalent.
    """
    import sympy

    if isinstance(canonical, sympy.Eq):
        solutions = sympy.solve(canonical)
        if isinstance(student, sympy.Eq):
            return set(sympy.solve(student)) == set(solutions)
        return student in solutions

    if isinstance(student, sympy.Eq):
        return False

    return sympy.simplify(student - canonical) == 0


def main():
    """Print exactly one of GRADING_UNAVAILABLE / OK / MISMATCH /
    PARSE_ERROR:<exception class name> -- read back by
    grade_math_expr(), the only caller. RESPONSE/CANONICAL_ANSWERS
    are baked in above this template as repr()-escaped literals, not
    passed via argv/env, so this script's own source never embeds
    untrusted text anywhere but inside a string literal.
    """
    try:
        import sympy  # noqa: F401
    except ImportError:
        print("GRADING_UNAVAILABLE")
        return

    try:
        student = _parse(RESPONSE)
    except Exception as e:
        print("PARSE_ERROR:" + type(e).__name__)
        return

    for raw in CANONICAL_ANSWERS:
        try:
            canonical = _parse(raw)
        except Exception as e:
            print("PARSE_ERROR:" + type(e).__name__)
            return

        if _equivalent(student, canonical):
            print("OK")
            return

    print("MISMATCH")


main()
'''


def grade_math_expr(q, response, practice_mode=False, rc_source=None):
    """Grade a ``math_expr`` answer by symbolic equivalence, not
    string matching -- "2x+4"/"4+2x"/"2(x+2)" are all the same
    correct answer. Returns ``(correct, feedback)``, the same shape
    as every other grader.

    Student input may be either plain, calculator-ish syntax
    (``2x + 4``, ``x^2``, ``sqrt(x)``) or real LaTeX (``\\\\frac{1}{2}x``)
    -- see ``_MATH_EXPR_SCRIPT_BODY``'s ``_parse()`` for how both are
    tried. ``q.answer`` (reused from ``short``'s own field) is one or
    more acceptable canonical answers in the same syntax; a match
    against *any* one of them counts as correct, since some questions
    have more than one non-equivalent correct answer (e.g. "give a
    root of x^2-5x+6=0": 2 or 3).

    This runs the actual sympy parsing/equivalence check in an
    **isolated subprocess**, via the same :func:`_resolve_python_command`
    used for student ``code`` -- not a stylistic choice. Confirmed
    directly (see wiki/decisions/math-expression-grading.md):
    ``sympy.parsing.sympy_parser.parse_expr`` on untrusted text is not
    safely sandboxable in-process. Clearing ``__builtins__`` from the
    parser's namespace stops a direct ``__import__(...)`` attempt, but
    a dunder-chain object-graph walk
    (``().__class__.__bases__[0].__subclasses__()``) still escapes it
    -- a well-known, fundamental limitation of restricted ``eval()``
    in pure Python, not a denylist gap to patch. Running this
    in-process (the same process serving the GUI and holding the
    student's progress file) would be a real regression from today,
    where nothing evaluates student-authored text in-process at all.
    Subprocess isolation, with the same ``TIMEOUT`` every other runner
    already uses, is the same posture :func:`_run_python` already
    takes for ``code`` questions, applied here for the same reason.

    Raises GradingUnavailableError if sympy isn't installed in the
    resolved interpreter -- an environment problem, not a wrong
    answer, same as a missing JDK for Java.
    """
    argv_prefix, _ = _resolve_python_command(rc_source)

    with tempfile.TemporaryDirectory() as d:
        script = os.path.join(d, "_math_expr_check.py")
        header = "RESPONSE = %r\nCANONICAL_ANSWERS = %r\n\n\n" % (
            response,
            list(q.answer),
        )
        with open(script, "w", encoding="utf-8") as f:
            f.write(header + _MATH_EXPR_SCRIPT_BODY)

        try:
            r = subprocess.run(
                argv_prefix + [script],
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
                cwd=d,
            )
        except subprocess.TimeoutExpired:
            return False, (
                "Timed out after %ds" % TIMEOUT if practice_mode else ""
            )

        out = r.stdout.strip()

        if out == "GRADING_UNAVAILABLE":
            raise GradingUnavailableError(
                "math_expr grading requires sympy installed (pip "
                "install sympy; add antlr4-python3-runtime==4.10 too "
                "for LaTeX input)."
            )

        if out == "OK":
            return True, ""

        if out.startswith("PARSE_ERROR:"):
            cls = out.split(":", 1)[1]
            return False, (
                "Could not parse your answer as a math expression "
                "(%s). Check your syntax." % cls
                if practice_mode
                else ""
            )

        return (
            False,
            "Not equivalent to the expected answer." if practice_mode else "",
        )
