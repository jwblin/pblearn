# pblearn (prototype)

Proficiency-based learning on your own computer, via the CLI below or a
desktop GUI (`python3 -m pblearn gui`, or `python3 -m pblearn.gui`
directly; needs `pywebview`, plus `pytesseract` and Tesseract OCR for
`code_handwritten` questions). The core (everything but the GUI) is
stdlib-only Python 3.8+. BSD-3 licensed.

A teacher can also `mint` password-locked, GUI-only clones to hand out
to students, and `verify` the signed mastery certificates they
generate -- needs `cryptography` (signing, at-rest encryption) and, for
generating a certificate, `qrcode` and `Pillow`. The GUI's "Verify" can
also batch-check several certificates at once and export the results
as a spreadsheet, which needs `openpyxl`. None of this is needed for
ordinary, unlocked use.

    python3 -m pblearn modules [--paths] [--full]  # loaded question modules
    python3 -m pblearn modules new NAME        # scaffold a new module + sample question
    python3 -m pblearn modules delete NAME --force  # permanently delete a module
    python3 -m pblearn questions [--sort teaches|requires] [--full] # list all questions and their front matter
    python3 -m pblearn questions new ID --module NAME    # scaffold a question in a module
    python3 -m pblearn questions copy ID NEWID [--module NAME]  # duplicate under a new id
    python3 -m pblearn questions move ID --module NAME   # relocate to another module, same id
    python3 -m pblearn questions remove ID --force       # permanently delete a question
    python3 -m pblearn goal add trace.exam     # goal: question id, concept, or module name
    python3 -m pblearn plan                    # auto-scaffolded prerequisite tree
    python3 -m pblearn plan new|save|copy|use|list|delete NAME  # named plans (sets of goals)
    python3 -m pblearn pool set NAME N [--recursive]  # student-side pool size override
    python3 -m pblearn practice                # attempt the next available question
    python3 -m pblearn status
    python3 -m pblearn reset ID                # erase a question's attempt history (undoes mastery)
    python3 -m pblearn review [--pass ID|--fail ID]   # instructor grades handwritten work
    python3 -m pblearn gui [--debug]           # desktop GUI (needs pywebview)
    python3 -m pblearn mint --plan NAME --out DIR [--count N]  # teacher: mint locked clones
    python3 -m pblearn verify --badge PATH --roster PATH       # teacher: check a certificate

Data lives in `~/.pblearn` (override with `--home` or `$PBLEARN_HOME`). Set `$EDITOR` for code questions.

## Key ideas
- **Scaffolding across sources:** questions declare `teaches:` concepts and `requires:` concepts or
  ids. Requirements resolve against *all* loaded modules, so `trace_practice` builds on
  `intro_python` without either knowing about the other. Add modules with `--modules DIR`,
  `$PBLEARN_MODULE_PATH`, `modules.path` in `~/.pblearn/.pblearnrc` (a matplotlibrc-style
  settings file, `key: value` with `#` comments), or `~/.pblearn/modules`. Load only some
  with `--only-modules NAME` (repeatable, or `$PBLEARN_ONLY_MODULES`) — this filters bundled
  modules too.
- **Pool selection:** `requires: 2 of output` means any 2 of the questions that teach
  `output` (ids work too). Already-planned and mastered ones are chosen first.
- **Mastery:** a question is mastered after `mastery:` consecutive correct attempts; later
  questions unlock only when their prerequisites are mastered.
- **Handwritten work:** the student submits a scan/photo/PDF (stored under the home dir). Either
  `self_grade: true` (student checks against the posted solution) or it is `pending` until an
  instructor runs `pblearn review`.
- **Handwritten code (`code_handwritten`):** a different idea from plain handwritten work — no
  instructor review at all. A handwritten code photo (JPEG/PNG) is OCR'd into the same editor a
  `code` question uses; the edit is graded the normal `code` way (so it needs a `tests` or
  `expected` block), but only once it stays ≥80% similar to the original OCR'd text, so writing
  the real answer in the editor instead of handwriting it doesn't work. Works the same from the
  CLI (`practice` prompts for the photo's path) or the GUI (a file picker).
- **Locked clones:** `pblearn mint --plan NAME --out DIR` builds password-protected, GUI-only
  copies of a plan for students — the clone's data is encrypted at rest, its plan/modules can't be
  changed, and it can generate a signed "mastery certificate" image a teacher checks with
  `pblearn verify`. See `docs/locked-clones.rst`.

## Question format
Markdown body with a simple front matter (`id, type, title, teaches, requires, mastery, language, choices, answer, rubric, self_grade`).
Types: `mc`, `short` (`re:` prefix = regex), `code` (fenced `starter`, `tests` or `expected`/`stdin`), `handwritten`,
`code_handwritten` (like `code`, but the starting point is OCR'd from a handwritten photo instead of a `starter` block).
`code`/`code_handwritten` default to `language: python`; `language: java` compiles and runs with the JDK instead
(no `tests` block yet for a non-Python language). See `pblearn/modules/`.

## Known prototype limits
Code runs in a plain subprocess with a timeout (not a real sandbox); OCR exists only for
`code_handwritten` (code from a handwritten photo), not diagrams or anything else handwritten;
no paid/remote module fetching; no question randomization; the GUI covers practicing a plan and
named-plan management, but not module/question CRUD or instructor review — those are CLI only.

Docs: `cd docs && make html`, then open `docs/_build/html/index.html`.

Run tests: `python3 -m unittest discover -s tests`
