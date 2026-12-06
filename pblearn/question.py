"""Question model and the plain-text (Markdown body + front matter) parser."""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

TYPES = ("mc", "short", "code", "handwritten", "code_handwritten", "math_expr")
LANGUAGES = ("python", "java")  # valid `language:` values for code types
# Valid `test_framework:` values for a `tests` block, per language --
# the first entry is that language's default. A pluggable dimension
# separate from `language` itself, so e.g. adding "unittest" for
# python or "junit" for java later is a new registry entry, not a
# redesign (see wiki/decisions/multi-language-code-questions.md).
TEST_FRAMEWORKS = {
    "python": ("script",),  # future: "unittest"
    "java": ("plain-main",),  # future: "junit"
}
DEFAULT_MASTERY = 2  # consecutive correct attempts needed for mastery
HANDWRITTEN_MASTERY = 1  # same, but for a handwritten question
_BLOCK_TAGS = (
    "starter",
    "tests",
    "solution",
    "expected",
    "stdin",
    "learn_more",
    "learn_more_correct",
    "learn_more_incorrect",
)
_FENCE = re.compile(r"```(\w+)[ \t]*\n(.*?)```[ \t]*\n?", re.S)


class QuestionError(ValueError):
    """Raised when a question file is malformed."""

    pass


@dataclass
class Question:
    """One assessment item, as parsed from a question file.

    ``teaches`` lists the concepts this question assesses; ``requires``
    lists question ids or concepts that must be mastered first.  ``mastery``
    is the number of consecutive correct attempts needed.  ``blocks`` holds
    the fenced code blocks (starter, tests, solution, expected, stdin,
    learn_more, learn_more_correct, learn_more_incorrect -- see
    :func:`pblearn.session.learn_more_text` for how the last three
    resolve to the text actually shown).
    ``language`` (``code``/``code_handwritten`` only; default ``"python"``)
    selects which :mod:`pblearn.grading` runner grades a code answer.
    ``test_framework`` (same two types only) selects how a ``tests``
    block is interpreted for that language -- always resolved to a
    concrete value (never ``""``) once parsed, defaulting per
    ``language`` via ``TEST_FRAMEWORKS``.
    ``math_expr`` reuses ``answer`` the same way ``short`` does, but
    as one or more acceptable canonical answers (sympy or LaTeX
    syntax) checked by symbolic equivalence rather than string match
    -- see :func:`pblearn.grading.grade_math_expr`.
    """

    id: str
    type: str
    title: str
    prompt: str
    module: str = ""
    language: str = "python"
    test_framework: str = ""
    teaches: List[str] = field(default_factory=list)
    requires: List[str] = field(default_factory=list)
    mastery: int = 2  # consecutive correct attempts needed
    choices: List[str] = field(default_factory=list)
    answer: List[str] = field(default_factory=list)
    rubric: List[str] = field(default_factory=list)
    self_grade: bool = False
    blocks: Dict[str, str] = field(default_factory=dict)
    path: Optional[str] = None
    meta: Dict[str, object] = field(default_factory=dict)  # raw front matter


def _parse_front_matter(lines, path):
    """Parse ``key: value`` and ``- item`` list lines into a dict of
    strings/lists.
    """
    meta, key = {}, None

    for raw in lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue

        m = re.match(r"\s+-\s+(.*)$", raw)
        if m and key is not None:
            if not isinstance(meta[key], list):
                meta[key] = []
            meta[key].append(m.group(1).strip())
            continue

        m = re.match(r"([A-Za-z0-9_.-]+):\s*(.*)$", raw)
        if not m:
            raise QuestionError("%s: bad front matter line: %r" % (path, raw))
        key, val = m.group(1), m.group(2).strip()
        meta[key] = val

    return meta


def _as_list(v):
    """Coerce a front-matter value (None, string, comma list, or list) to a
    list.
    """
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return v

    return [s.strip() for s in v.split(",") if s.strip()]


def parse_question(
    text,
    path="<string>",
    mastery_default=DEFAULT_MASTERY,
    handwritten_mastery=HANDWRITTEN_MASTERY,
):
    """Parse question-file text (front matter + Markdown body) into a Question.

    ``mastery_default``/``handwritten_mastery`` are the ``mastery`` values
    used when a question's own front matter does not set one (see
    :func:`pblearn.library.load_library` for where these can come from
    ``.pblearnrc``). Raises QuestionError if the file is malformed or
    missing required fields.
    """
    lines = text.splitlines()

    if not lines or lines[0].strip() != "---":
        raise QuestionError("%s: missing front matter" % path)

    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise QuestionError("%s: unterminated front matter" % path)

    meta = _parse_front_matter(lines[1:end], path)
    body = "\n".join(lines[end + 1 :]) + "\n"

    blocks = {}

    def grab(m):
        """Regex callback: pull recognized fenced blocks out of the prompt."""
        if m.group(1) in _BLOCK_TAGS:
            blocks[m.group(1)] = m.group(2)
            return ""

        return m.group(0)

    prompt = _FENCE.sub(grab, body).strip()

    for req in ("id", "type"):
        if req not in meta:
            raise QuestionError("%s: missing '%s'" % (path, req))

    qtype = meta["type"]
    if qtype not in TYPES:
        raise QuestionError("%s: unknown type %r" % (path, qtype))

    language = meta.get("language", "python")
    if language not in LANGUAGES:
        raise QuestionError("%s: unknown language %r" % (path, language))

    known_frameworks = TEST_FRAMEWORKS.get(language, ())
    test_framework = meta.get("test_framework") or (
        known_frameworks[0] if known_frameworks else ""
    )
    if meta.get("test_framework") and test_framework not in known_frameworks:
        raise QuestionError(
            "%s: unknown test_framework %r for language %r"
            % (path, test_framework, language)
        )

    q = Question(
        id=meta["id"],
        type=qtype,
        title=meta.get("title", meta["id"]),
        prompt=prompt,
        language=language,
        test_framework=test_framework,
        teaches=_as_list(meta.get("teaches")),
        requires=_as_list(meta.get("requires")),
        mastery=int(
            meta.get(
                "mastery",
                handwritten_mastery
                if qtype == "handwritten"
                else mastery_default,
            )
        ),
        choices=_as_list(meta.get("choices"))
        if isinstance(meta.get("choices"), list)
        else [],
        answer=_as_list(meta.get("answer")),
        rubric=_as_list(meta.get("rubric"))
        if isinstance(meta.get("rubric"), list)
        else [],
        self_grade=str(meta.get("self_grade", "false")).lower() == "true",
        blocks=blocks,
        path=path,
        meta=meta,
    )

    if qtype == "mc" and (not q.choices or len(q.answer) != 1):
        raise QuestionError("%s: mc needs choices and one answer letter" % path)
    if qtype == "mc" and len(q.choices) > 26:
        raise QuestionError("%s: mc supports at most 26 choices" % path)
    if qtype == "short" and not q.answer:
        raise QuestionError("%s: short needs answer" % path)
    if qtype == "math_expr" and not q.answer:
        raise QuestionError("%s: math_expr needs answer" % path)

    if qtype in ("code", "code_handwritten") and not (
        "tests" in blocks or "expected" in blocks
    ):
        raise QuestionError(
            "%s: %s needs a tests or expected block" % (path, qtype)
        )
    if "tests" in blocks and test_framework not in known_frameworks:
        raise QuestionError(
            "%s: tests block not yet supported for language %r"
            % (path, language)
        )

    return q


def rewrite_id(text, new_id):
    """Return question-file text with its front-matter ``id:`` changed.

    Only that one line is touched; every other field, its formatting and
    the whole body are left exactly as written, rather than reconstructing
    the file from parsed fields (which could reformat lists or comments the
    author wrote by hand).
    """
    lines = text.splitlines(keepends=True)

    if not lines or lines[0].strip() != "---":
        raise QuestionError("missing front matter")

    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise QuestionError("unterminated front matter")

    for i in range(1, end):
        if re.match(r"^id:\s*\S", lines[i]):
            eol = "\n" if lines[i].endswith("\n") else ""
            lines[i] = "id: %s%s" % (new_id, eol)
            return "".join(lines)

    raise QuestionError("no 'id:' line in front matter")
