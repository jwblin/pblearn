"""Auto-graders. Each returns (correct: bool, feedback: str)."""

import os
import re
import subprocess
import sys
import tempfile

TIMEOUT = 5
JAVA_COMPILE_TIMEOUT = 10
JAVA_RUN_TIMEOUT = 5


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
    """
    if not getattr(sys, "frozen", False):
        return name

    exe = name + (".exe" if sys.platform == "win32" else "")
    candidate = os.path.join(os.path.dirname(sys.executable), subdir, exe)
    return candidate if os.path.exists(candidate) else name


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


def grade_mc(q, response, practice_mode=False):
    """Grade a multiple-choice response (a letter) against the answer key.

    ``practice_mode`` is accepted (and ignored) only so every grader
    shares one call signature for :mod:`pblearn.gui.bridge`'s
    type-keyed dispatch -- an mc question's feedback is already just
    "Not quite.", nothing further to withhold or reveal between
    modes the way :func:`grade_code`'s traceback/timeout/diff detail
    is.
    """
    ok = response.strip().lower() == q.answer[0].strip().lower()
    return ok, "" if ok else "Not quite."


def grade_short(q, response, practice_mode=False):
    """Grade a short-answer response by normalized match or ``re:`` regex.

    ``practice_mode`` is accepted (and ignored); see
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


def _run_python(source, stdin=""):
    """Run Python source in a fresh interpreter.

    Returns (outcome, stdout, stderr); outcome is "ok", "timeout" or
    "error" (a nonzero exit).

    Unfrozen, this spawns a real ``python -I path``. In a
    PyInstaller-frozen build ``sys.executable`` is the frozen
    ``pblearn`` binary itself, not a generic interpreter, so
    ``-I path`` would just re-launch pblearn's own CLI with those as
    its argv rather than execute the student's script. Instead the
    frozen binary is re-invoked with the internal
    ``--pblearn-internal-run`` flag (handled in ``pblearn/__main__.py``,
    before any CLI argument parsing), which just runs the given file
    and exits -- since it's the same frozen process, anything bundled
    into it (numpy, matplotlib) is already importable with no separate
    bundling step for this worker. ``-I``'s isolation from user
    site-packages/environment is moot either way in a frozen build,
    since there's no ambient site-packages to isolate from.
    """
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "student.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write(source)

        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--pblearn-internal-run", p]
        else:
            cmd = [sys.executable, "-I", p]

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


def _run_java(source, stdin=""):
    """Compile and run Java source in a fresh directory.

    The source's top-level public class must be named ``Main`` --
    Java requires the file name to match the public class name, so
    the student's own ``starter``/``solution`` is written to
    ``Main.java`` regardless of what they name their class; a
    mismatch surfaces as an ordinary "compile_error" outcome via
    javac's own clear message, needing no extra validation here.

    Returns (outcome, stdout, stderr); outcome is "ok", "timeout",
    "error" (a nonzero exit at runtime) or "compile_error".

    Raises GradingUnavailableError if ``javac``/``java`` aren't on
    PATH -- see that class's docstring for why this is raised rather
    than returned as an ordinary wrong-answer outcome.
    """
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "Main.java")
        with open(p, "w", encoding="utf-8") as f:
            f.write(source)

        try:
            c = subprocess.run(
                [bundled_bin("jre/bin", "javac"), "Main.java"],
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
            r = subprocess.run(
                [bundled_bin("jre/bin", "java"), "-cp", d, "Main"],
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


def _run_java_tests_plain_main(source, tests_body):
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
    """
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "Main.java"), "w", encoding="utf-8") as f:
            f.write(source)
        with open(os.path.join(d, "Tests.java"), "w", encoding="utf-8") as f:
            f.write(_wrap_java_tests(tests_body))

        try:
            c = subprocess.run(
                [
                    bundled_bin("jre/bin", "javac"),
                    "Main.java",
                    "Tests.java",
                ],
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
            r = subprocess.run(
                [bundled_bin("jre/bin", "java"), "-ea", "-cp", d, "Tests"],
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


def _failure_feedback(outcome, err, practice_mode, error_extractor):
    """Map a non-"ok" runner outcome (``"timeout"``/``"compile_error"``/
    ``"error"``) to ``(False, feedback)``, the shared rule
    :func:`grade_code`'s docstring documents -- ``error_extractor`` is
    the language-specific exception-class-name picker
    (:func:`_error_class_name` for Python, :func:`_error_class_name_java`
    for Java) used only for the ``"error"`` case.
    """
    if outcome == "timeout":
        return False, err if practice_mode else ""
    if outcome == "compile_error":
        return False, err if practice_mode else ""

    return False, error_extractor(err) if practice_mode else ""


def grade_code(q, source, practice_mode=False):
    """Run student code in a separate process (no sandbox beyond that).

    Dispatches on ``q.language`` (default ``"python"``) to one of
    ``_RUNNERS`` -- see ``_run_python``/``_run_java``'s own
    docstrings for the per-language mechanics. May raise
    GradingUnavailableError (Java only, for now) if that language's
    toolchain isn't installed; callers must catch this separately,
    see that class's docstring.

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
      student's own data/source.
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

    if q.language == "python" and q.test_framework == "script":
        combined = source
        if "tests" in q.blocks:
            combined = combined + "\n\n" + q.blocks["tests"]

        outcome, out, err = _RUNNERS["python"](
            combined, q.blocks.get("stdin", "")
        )
        if outcome != "ok":
            return _failure_feedback(
                outcome, err, practice_mode, error_extractor
            )
    else:
        out = ""
        if "tests" in q.blocks:
            runner = _TEST_RUNNERS[(q.language, q.test_framework)]
            outcome, _, err = runner(source, q.blocks["tests"])
            if outcome != "ok":
                return _failure_feedback(
                    outcome, err, practice_mode, error_extractor
                )

        if "expected" in q.blocks:
            outcome, out, err = _RUNNERS[q.language](
                source, q.blocks.get("stdin", "")
            )
            if outcome != "ok":
                return _failure_feedback(
                    outcome, err, practice_mode, error_extractor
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
