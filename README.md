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

Download and run a small installer once; it sets up a dedicated
[conda](https://conda.io) environment with everything pblearn needs
(no separate Python/Java/OCR install of your own), and leaves a
shortcut behind. No command line, before or after.

1. Download the installer for your platform (latest release, `v0.1.27`):

   | Platform | Download |
   | --- | --- |
   | Windows | [pblearn-conda-dist-windows-latest-v0.1.27.zip](https://github.com/jwblin/pblearn/releases/download/v0.1.27/pblearn-conda-dist-windows-latest-v0.1.27.zip) |
   | macOS (Apple Silicon) | [pblearn-conda-dist-macos-latest-v0.1.27.zip](https://github.com/jwblin/pblearn/releases/download/v0.1.27/pblearn-conda-dist-macos-latest-v0.1.27.zip) |
   | macOS (Intel) | [pblearn-conda-dist-macos-15-intel-v0.1.27.zip](https://github.com/jwblin/pblearn/releases/download/v0.1.27/pblearn-conda-dist-macos-15-intel-v0.1.27.zip) |
   | Linux (Ubuntu 22.04+) | [pblearn-conda-dist-ubuntu-22.04-v0.1.27.zip](https://github.com/jwblin/pblearn/releases/download/v0.1.27/pblearn-conda-dist-ubuntu-22.04-v0.1.27.zip) |

   All four are on the [Releases](https://github.com/jwblin/pblearn/releases)
   page too, along with every previous version if you ever need one
   of those instead.
2. Run it once. It downloads conda (unless you already have
   Anaconda/Miniconda/Miniforge installed) and builds pblearn's own
   environment — this can take several minutes and needs network
   access, so let it finish rather than closing the window partway.
3. Use the shortcut it leaves behind from then on. **macOS**:
   `~/Applications/pblearn.app`. **Windows**: the Desktop or Start
   Menu shortcut. **Linux**: "pblearn" in your application menu, or
   `~/.pblearn/bin/pblearn-launch` directly.

**macOS only, every launch**: when you open it, the Dock icon that
first appears will disappear after a moment, replaced by a second
icon that stays for the rest of the session — this is expected (two
separate steps of the same startup, not a crash), and the app opens
normally either way.

**macOS only, one-time per download**: pblearn isn't (yet) notarized
by Apple, so the first time you run the downloaded installer, macOS
will likely refuse to open it — this is Gatekeeper reacting to the
quarantine flag macOS puts on anything downloaded from a browser, not
a problem with the app itself. Clear it once, from Terminal, before
running it:

```
xattr -cr /path/to/pblearn-install.app
```

(Type `xattr -cr ` with a trailing space, then drag the downloaded
`pblearn-install.app` itself from Finder into the Terminal window to
fill in the exact path automatically, then press Enter.) See
[the docs](https://jwblin.github.io/pblearn/installation.html#macos-clearing-the-quarantine-flag-before-first-launch)
for a fallback if the installed shortcut itself refuses to open
afterward too (not yet confirmed on real hardware whether it needs
this separately).

**Windows only, one-time per download**: Windows will likely block
`pblearn-install.exe` with a blue "Windows protected your PC"
screen — this is Microsoft Defender SmartScreen reacting to an
unsigned, unfamiliar binary, not a problem with the app itself.
Click **"More info"**, then click the **"Run anyway"** button that
appears, to let it run. See
[the docs](https://jwblin.github.io/pblearn/installation.html#windows-getting-past-windows-protected-your-pc-on-first-launch)
for more detail.

If you already have your own Python installed and would rather run
pblearn directly from the command line using it, instead of the
packaged installer, you can do that on any OS by downloading the
source code instead — the "Source code (zip)" asset under
[Releases](https://github.com/jwblin/pblearn/releases), for whichever
version you want.

See https://jwblin.github.io/pblearn/installation.html for more
detail on the installation process and dependencies (including the
now-retired all-in-one packaged binary, last built as v0.1.12, for
anyone still using that download).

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
