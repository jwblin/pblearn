# pblearn (prototype)

pblearn is a local (non-web) tool for proficiency-based, or
mastery-based, learning. Students work through auto-graded and
handwritten exercises, from the command line or a desktop GUI, and
move on to later material only once they've shown real mastery of
its prerequisites — not just a single lucky correct answer.

Two things set it apart from a typical quiz tool: teachers can
require **handwritten work**, submitted as a photo; and pblearn
**builds the prerequisite tree automatically** from whatever question
modules are loaded, so learning content from different sources can be
combined without either source knowing about the other.

Full documentation: https://jwblin.github.io/pblearn/

## Install pblearn

**Recommended**: download and run a small installer once; it sets up
a dedicated [conda](https://conda.io) environment with everything
pblearn needs (no separate Python/Java/OCR install of your own), and
leaves a shortcut behind. No command line, before or after.

1. From [Releases](https://github.com/jwblin/pblearn/releases), grab
   the `pblearn-conda-dist-<your OS>` asset from the most recent
   release that has one — this artifact family is newer than some
   older releases, which only have the legacy binary below.
2. Run it once. It downloads conda (unless you already have
   Anaconda/Miniconda/Miniforge installed) and builds pblearn's own
   environment — this can take several minutes and needs network
   access, so let it finish rather than closing the window partway.
3. Use the shortcut it leaves behind from then on. **macOS**:
   `~/Applications/pblearn.app`. **Windows**: the Desktop or Start
   Menu shortcut. **Linux**: "pblearn" in your application menu, or
   `~/.pblearn/bin/pblearn-launch` directly.

**macOS only**: the downloaded installer needs the same one-time
quarantine-clearing step as the legacy binary below
(`xattr -cr /path/to/pblearn-install`) before its first run — see
[the docs](https://jwblin.github.io/pblearn/installation.html#macos-clearing-the-quarantine-flag-before-first-launch)
for the exact command, and a fallback if the installed shortcut
itself refuses to open afterward (not yet confirmed on real
hardware whether it needs this too).

**Windows only, one-time per download**: Windows will likely block
`pblearn-install.exe` with a blue "Windows protected your PC"
screen — this is Microsoft Defender SmartScreen reacting to an
unsigned, unfamiliar binary, not a problem with the app itself.
Click **"More info"**, then click the **"Run anyway"** button that
appears, to let it run. See
[the docs](https://jwblin.github.io/pblearn/installation.html#windows-getting-past-windows-protected-your-pc-on-first-launch)
for more detail.

See https://jwblin.github.io/pblearn/installation.html for more
detail on the installation process and dependencies.

## Alternative: the legacy all-in-one binary

Double-click binaries for v0.1.12 — no Python, Java, or OCR install
needed; a Java Runtime, Tesseract OCR, and a scientific-computing
stack (numpy, matplotlib, pandas, scikit-learn) are bundled in. Kept
available during the transition to the installer above.

| OS | Download | Zipped | Unzipped |
|----|----------|-------:|---------:|
| macOS (Apple Silicon) | [pblearn-macos-latest-v0.1.12.zip](https://github.com/jwblin/pblearn/releases/download/v0.1.12/pblearn-macos-latest-v0.1.12.zip) | 482.3 MB | 1051.5 MB |
| macOS (Intel) | [pblearn-macos-15-intel-v0.1.12.zip](https://github.com/jwblin/pblearn/releases/download/v0.1.12/pblearn-macos-15-intel-v0.1.12.zip) | 511.5 MB | 1099.0 MB |
| Windows | [pblearn-windows-latest-v0.1.12.zip](https://github.com/jwblin/pblearn/releases/download/v0.1.12/pblearn-windows-latest-v0.1.12.zip) | 395.9 MB | 852.1 MB |
| Ubuntu / Linux | [pblearn-ubuntu-22.04-v0.1.12.zip](https://github.com/jwblin/pblearn/releases/download/v0.1.12/pblearn-ubuntu-22.04-v0.1.12.zip) | 488.0 MB | 1132.7 MB |

All versions: https://github.com/jwblin/pblearn/releases

### Installing

1. Unzip the download for your OS.
2. **macOS**: double-click `pblearn.app`.
   **Windows**: double-click `pblearn.exe`.
   **Ubuntu/Linux**: run `sh install-linux.sh` once from inside the
   extracted folder, then launch "pblearn" from your application
   menu like any other app.

**macOS only, one-time per download**: pblearn isn't (yet) notarized
by Apple, so the first time you open `pblearn.app`, macOS will
likely refuse with "pblearn.app can't be opened" — this is Gatekeeper
reacting to the quarantine flag macOS puts on anything downloaded
from a browser, not a problem with the app itself, and it won't show
an "Open Anyway" option the way it does for some other unsigned
apps. Clear it once, from Terminal, before double-clicking --
**on the whole extracted folder, not just `pblearn.app` itself**:
`pblearn.app` and `pblearn-cli` each carry their own independent
copy of the Python runtime, and so their own independent quarantine
flag; clearing only `pblearn.app`'s leaves `pblearn-cli` still
quarantined; the first time it's run directly it shows the same
"damaged, can't be opened" refusal, just for `pblearn-cli`'s own
copy instead.

```
xattr -cr /path/to/the/extracted/folder
```

(Type `xattr -cr ` with a trailing space, then drag the *extracted
folder itself* — not `pblearn.app` — from Finder into the Terminal
window to fill in the exact path automatically, then press Enter;
`-r` is recursive, so one command covers everything inside,
including both `pblearn.app` and `pblearn-cli`.) After that,
double-clicking (or running `pblearn-cli` from a terminal) works
normally — you only need to do this once per download.

**Windows only, one-time per download**: same SmartScreen screen as
the installer above -- click **"More info"**, then **"Run anyway"**
-- the first time you run either `pblearn.exe` or `pblearn-cli.exe`
(each triggers its own warning once, since they're separate
binaries). See
[the docs](https://jwblin.github.io/pblearn/installation.html#windows-getting-past-windows-protected-your-pc-on-first-launch)
for more detail.

That's it — the GUI opens directly, with no terminal or setup step.
(A `pblearn-cli`/`pblearn-cli.exe` ships alongside it in the same
folder, for anyone who specifically wants terminal/scripting access,
but it's never required.)

If you already have your own Python installed and would rather run
pblearn directly from the command line using it, instead of a
packaged binary, you can do that on any OS by downloading the source
code instead: [pblearn-v0.1.12.zip](https://github.com/jwblin/pblearn/archive/refs/tags/v0.1.12.zip)
(the "Source code (zip)" asset under
[Releases](https://github.com/jwblin/pblearn/releases)).

See https://jwblin.github.io/pblearn/installation.html for more
detail on the installation process and dependencies.

## Key features

- **Scaffolding across sources**: questions declare concepts they
  *teach* and concepts or question ids they *require*. Requirements
  resolve against every loaded module, so content from unrelated
  sources builds on each other automatically.
- **Pool selection**: a requirement like "2 of output" means any 2 of
  the questions that teach that concept — already-mastered and
  already-planned ones are preferred first.
- **Mastery**: a question is mastered after a run of consecutive
  correct attempts; later questions unlock only once their
  prerequisites are mastered.
- **Handwritten work**: a student submits a photo of handwritten work;
  either it's self-graded against a posted solution, or it waits for
  an instructor to review it.
- **Handwritten code**: a handwritten code photo is read via OCR
  straight into the normal code editor and graded the usual way — no
  instructor review needed, but editing in a real solution instead of
  what was actually handwritten is detected and rejected.
- **Practice Mode**: a home-wide toggle for low-stakes, exploratory
  review — every question in the plan is unlocked right away, one
  correct attempt masters a question for good, solutions and detailed
  feedback show after every attempt, and pool picks rotate on a
  stable schedule instead of by mastery/struggle. Proficiency Mode
  (the default) is the real, assessed mastery-tracking mode; Practice
  Mode is for rehearsing without that pressure.
- **Locked clones**: a teacher can mint password-locked, GUI-only
  copies of a plan to hand out to students — encrypted at rest, with
  its plan and modules fixed — that can generate a signed "mastery
  certificate" a teacher later verifies.

## Known prototype limits

Code (and math-expression answer checking, which also runs in a
subprocess) runs in a plain subprocess with a timeout, not a real
sandbox. OCR exists only for handwritten code, not diagrams or other
handwritten work. There's no paid/remote module fetching and no
question randomization. The GUI covers everyday practicing and
plan management; authoring/managing modules and questions, and
instructor review of plain handwritten work, aren't in the GUI yet.

The core (everything but the GUI) is stdlib-only Python 3.8+.
BSD-3 licensed.

The pblearn code and documentation were mainly written by the Claude
Code AI using prompts by Johnny Lin. Johnny Lin made some minor
manual edits.
