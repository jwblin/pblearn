Locked clones
=============

A teacher can build password-locked, GUI-only copies of a plan and
hand one to each student — a **clone**. A clone's data is encrypted
at rest, its plan and modules can't be changed, and it can generate a
signed certificate proving what it's mastered, which the teacher can
independently check. A clone can also be minted with no password at
all instead, for practicing a fixed plan where individual identity
doesn't matter — see `No-password practice clones`_ below; it trades
away the certificate for the convenience of one bundle serving any
number of students.

This needs extra dependencies beyond pblearn's stdlib-only core:
``cryptography`` for signing and at-rest encryption (needed to mint a
clone, to unlock one in the GUI, and to verify a certificate), plus
``qrcode`` and ``Pillow`` for rendering a certificate image, and
``openpyxl`` if you export a batch of GUI-verified certificates as a
spreadsheet (see :ref:`gui-verifying-a-certificate`). None of this is
needed for ordinary, unlocked use of pblearn.

.. note::

   This is a deterrent, not a guarantee. pblearn is open-source
   Python with no secure hardware element, so a technically capable
   student could, in principle, defeat any of this by rebuilding
   pblearn from source. What it reliably stops is casual tampering —
   editing a progress file in a text editor, or using the ordinary
   CLI against a clone's data. The certificate's signature, by
   contrast, genuinely cannot be forged without the clone's own
   private key. See
   `wiki/decisions/locked-clone-distribution.md` (in the project's
   own working notes, not shipped with this documentation) for the
   full reasoning behind this design.

Minting clones
---------------

Build a plan the normal way first (:doc:`goals`, :doc:`plans`), then:

.. code-block:: console

   $ python3 -m pblearn goal add intro_python
   $ python3 -m pblearn plan save fall-course
   $ python3 -m pblearn mint --plan fall-course --out ./clones --count 30

This creates 30 independent clone bundles under ``./clones``, each
with the plan's goals already set, a frozen copy of every module
needed (including every pool sibling, not just whichever provider the
teacher's own plan currently picked, so pool rotation keeps working
for the student), a random password, and its own unique signing
keypair. A ``pblearn-roster.json`` file (override with ``--roster``)
records each clone's id, password and public key — keep this; it's
what :ref:`pblearn verify <verifying-a-certificate>` needs later, and
it's the only place a forgotten password can be recovered from.

The roster is a JSON array with one object (row) added per clone
minted — running ``mint`` again with the same roster path appends
further rows rather than starting over. Each row has:

``clone_id``
   The clone's unique id — also the name of its own subdirectory
   under ``--out``.

``password``
   The password this clone was minted with, or ``null`` if it was
   minted with ``--no-password``.

``public_key``
   This clone's certificate-signing public key, in PEM format —
   what ``pblearn verify`` checks a certificate's signature against.

``plan_id``
   The plan name (or bare goal) this clone was minted from, as given
   to ``--plan``.

``minted_at``
   When this clone was minted, as a Unix timestamp.

``bundle_path``
   The path to this clone's own bundle directory.

``no_password``
   Whether this clone was minted with ``--no-password``.

``certificate_enabled``
   Whether this clone can generate a certificate — always ``false``
   when ``no_password`` is true (see `No-password practice clones`_
   below).

Options:

``--plan NAME``
   Required. A saved plan name, a bare goal (question id, concept, or
   module name) if there's no saved plan for it, or ``active`` for
   your current goals exactly as they stand, saved or not -- no need
   to save a plan first just to mint from it (a saved plan literally
   named ``active`` still takes precedence over this).

``--out DIR``
   Required. Directory the clone bundles are created under, one
   subdirectory per clone, named by its id.

``--count N``
   How many clones to mint. Default 1.

``--roster PATH``
   Roster file to merge rows into. Defaults to ``./pblearn-roster.json``
   in the current directory. Running ``mint`` again with the same
   roster path appends to it rather than overwriting.

``--passwords-file PATH``
   One password per line, used in order instead of generating random
   ones. Useful for assigning memorable or pre-communicated passwords.

``--zip``
   Also write each bundle as a ``.zip`` file alongside its directory,
   for easier distribution.

``--no-password``
   Mint with no password at all: one bundle can be copied and handed
   to as many students as wanted, rather than one bundle per
   student. This always implies ``--no-certificate`` too (see below)
   and is rejected together with ``--passwords-file``, which would
   otherwise be silently ignored. A password still derives the
   bundle's actual encryption key underneath — "no password" means a
   fixed, known one (an empty string), not skipped encryption — so
   the GUI simply supplies that same empty string automatically
   instead of ever showing a password prompt.

``--no-certificate``
   Disable certificate generation for these clone(s). Useful on its
   own (regular per-student passwords, but certificates just aren't
   part of this plan), or implied automatically by ``--no-password``.

This is also available from the GUI, with no CLI needed at all —
see :ref:`gui-minting-clones`. The GUI version always mints the
current session's own active plan (the same as ``--plan active``
above), writes the roster inside the chosen output directory, and
supports ``--passwords-file`` and ``--no-password`` the same way (a
standalone ``--no-certificate``, independent of ``--no-password``,
remains CLI-only); a saved-plan picker and merging into an existing
roster elsewhere both remain CLI-only for now.

.. _no-password-clones:

No-password practice clones
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A clone minted with ``--no-password`` opens straight into practice —
no lock screen, no password to distribute or lose. This is meant for
students practicing a fixed plan where individual identity doesn't
matter: mint once (``--count 1`` is the usual case), zip it, and copy
that *same* ``.zip`` to as many students as wanted. Each copy keeps
its own independent progress the moment a student opens it; nothing
is shared between copies at runtime.

What's given up for this convenience: **every copy from the same
mint shares one signing keypair**, since there's no per-student
password to make each copy's key unique the way an ordinary clone's
is (see the note below). That's why the Certificate rail button
doesn't appear at all for this kind of clone, and why
``generate_certificate``/``pblearn verify`` both refuse it outright —
a certificate signed by a key dozens of students hold couldn't prove
anything about any one of them, so it's refused rather than silently
produced looking like a real one.

.. code-block:: console

   $ python3 -m pblearn mint --plan fall-practice --out ./practice --no-password
   Minted 1 clone(s) under ./practice:
     3f9c2e1a-...  (no password -- anyone with this bundle can open it)
   Certificates are disabled for these clone(s).
   Roster: ./pblearn-roster.json

A clone bundle is a plain directory — the same pblearn install
every student already has runs it directly, there's nothing to
compile or build per student. See `Using a clone (student side)`_
below for how a student actually opens it (the **Open Clone** rail
button, with no terminal needed at all, is the easiest way).

Freezing settings at mint time
--------------------------------

Minting also captures a snapshot of your own current
``.pblearnrc`` (:ref:`.pblearnrc <pblearnrc>`) as a whole -- whatever
settings you currently have set, for example ``mastery.override`` or
``pool.require_full`` -- encrypts it under the clone's own password,
and freezes it into ``clone.json``. This isn't a fixed list: it's
your entire settings file, so a setting added to pblearn after this
was written is captured the same way, with nothing to update here or
in the code that mints it. (Module search settings ride along
harmlessly but have no effect -- a clone's module search is pinned
to its own frozen ``modules/`` regardless, as described above.)
Every clone minted together in the same run gets the exact same
snapshot, taken once at the start, not re-read per clone.
This is additive, not a loosening of anything: a clone still never
reads a live ``.pblearnrc`` file, hand-edited or otherwise, out of
its own bundle -- only this one, encrypted, tamper-evident snapshot
taken *from you* at mint time. Unlocking a clone whose frozen
settings have been deleted or corrupted fails with a clear error
rather than silently falling back to looser defaults.

If you want a clone to practice under stricter (or just different)
rules than whatever your own session happens to be set to -- say,
one mastery attempt instead of two, or requiring every pool question
instead of just enough to unlock -- set it in your own
``.pblearnrc`` (:ref:`question-mastery`,
:ref:`concept-mastery-vs-unlocking`) before running ``mint``:

.. code-block:: console

   $ python3 -m pblearn mastery set 1
   $ python3 -m pblearn pool require-full
   $ python3 -m pblearn mint --plan fall-course --out ./clones --count 30

A clone minted before this feature existed (no ``mastery.override``/
``pool.require_full`` settings to freeze at the time) is unaffected
-- it keeps practicing under pblearn's compiled-in defaults, exactly
as it always has.

Distributing clones to students
----------------------------------

pblearn has no networking of its own (see :doc:`index`) — minting
only creates the files; getting a clone from the teacher's machine to
a student's is an ordinary file transfer over whatever channel is
already available (email attachment, a shared drive, a USB stick, an
LMS upload, ...). pblearn doesn't care which.

The clone bundle isn't the whole story — the student also needs
pblearn itself already installed, the same as any other pblearn
user, *before* the bundle is any use to them:

* **A packaged binary** (see :doc:`installation`'s "Download
  packaged binaries") is the easiest path and needs nothing further —
  ``pywebview``/``cryptography``/``qrcode``/``Pillow`` are all
  already bundled in, the same as every other dependency a packaged
  build carries. **Running from source instead** needs the same
  Python 3.8+ source checkout/install every pblearn user already
  needs, plus explicitly installing these yourself:

  * **pywebview** — a locked clone is GUI-only, so this one is not
    optional the way it is for an ordinary, unlocked install.
  * **cryptography** — needed to unlock a clone at all (deriving the
    key from the password, decrypting ``progress.json``).
  * **qrcode** and **Pillow** — needed only for the rail's
    "Certificate" button. Everything else works without them;
    clicking that button without them installed fails.

Once that's in place, the bundle itself is what's actually
distributed. Each ``./clones/<clone-id>/`` directory contains exactly
four things, and all four need to go to the student:

``clone.json``
   Metadata: the clone's id, its plan name, the KDF parameters and a
   password verifier, the signing public key, and the frozen
   settings snapshot described above. Plain text apart from that
   snapshot (itself an encrypted blob within it) and the verifier —
   nothing sensitive in the rest; the password and private key
   aren't stored here in a usable form.

``clone.key``
   The clone's own Ed25519 private signing key, encrypted with the
   clone's password. Needed so the clone can sign a certificate
   without ever contacting the teacher's machine.

``progress.json``
   The plan's goals, pre-set, and (as the student practices) their
   attempt history — encrypted with the clone's password.

``modules/``
   An encrypted copy of every question module the plan needs,
   including every pool sibling (not just whichever provider the
   teacher's plan currently happened to pick), so pool rotation keeps
   working for the student. Encrypted with the clone's own password
   the same way ``progress.json`` is -- a question's ``tests``/
   ``expected``/``answer:`` is the answer key for it, so it needs the
   same protection the mastery record does, not just the plan files
   plainly copied in.

With ``--zip``, these four are already packaged as one
``<clone-id>.zip`` right alongside the directory — hand over that one
file instead of the whole folder, and the student unzips it anywhere
before pointing ``--home`` at it.

**The password goes to the student separately from the bundle
itself** — it isn't inside any of the four files above (only a
verifier derived from it is, in ``clone.json``), and sending it
through the same channel as the bundle (the same email, the same
shared folder) undermines the point of encrypting the bundle at all.
A separate message, a printed slip, or reading it aloud all work;
what matters is that it doesn't travel bundled with the data it
protects.

**The roster file is never distributed.** It's the teacher's own
record — every clone's id, password and public key in one place — and
is what :ref:`pblearn verify <verifying-a-certificate>` needs later.
A student's own copy of their clone has no use for anyone else's row
in it, and the teacher needs it kept intact to verify certificates and
to look up a forgotten password.

Using a clone (student side)
------------------------------

.. note::

   A clone is used from the same desktop GUI described in
   :doc:`gui` — additional considerations for using the GUI in
   general (the window's options, the Plan pane, Settings, and
   everything else not specific to a locked clone) are on that page.

Opening a clone shows a password prompt before anything else —
except a ``--no-password`` clone (`No-password practice clones`_
below), which skips the prompt entirely and opens straight to
practice.

.. _opening-a-clone-in-the-gui:

**The easiest way, and the one to point students at**: double-click
``pblearn``/``pblearn.app``/``pblearn.exe`` exactly like normal (an
*ordinary*, not-yet-locked pblearn session), then click **Open
Clone** on the rail and pick the clone's folder in the dialog that
opens. The password prompt (or straight to practice, for a
``--no-password`` clone) appears right after — no terminal, no
command-line arguments, nothing to type but the password itself.
This rail button only appears in an ordinary session; once inside a
clone, there's no way to open another one or go back (the same
"home is fixed once entered" rule a clone already applies to
everything else) — exiting and reopening pblearn starts a fresh
ordinary session again.

Running from source, or scripting it (e.g. launching straight into a
specific clone without the extra click), both still work the same
way they always have:

.. code-block:: console

   $ python3 -m pblearn --home ./clones/<clone-id> gui

With a packaged binary this needs the console program
(``pblearn-cli``/``pblearn-cli.exe``) and its own ``gui``
subcommand instead — the separate, double-click-only
``pblearn``/``pblearn.app``/``pblearn.exe`` is a zero-argument
launcher by design (so double-clicking it from Finder/Explorer,
which can't pass command-line arguments at all, still works): it
always opens pblearn's default data directory when launched that
way, with no argument of its own to point it anywhere else. From a
terminal (Terminal.app on macOS, Command Prompt/PowerShell on
Windows), in the folder the binaries were unzipped into:

macOS/Linux:

.. code-block:: console

   $ ./pblearn-cli --home ./clones/<clone-id> gui

Windows:

.. code-block:: doscon

   > pblearn-cli.exe --home .\clones\<clone-id> gui

Either way this opens the real windowed GUI (the same one
``pblearn``/``pblearn.app`` shows, and the same one the **Open
Clone** button already opens it into), just launched from the
console binary so ``--home`` can actually be given -- it is not a
console/text-mode session.

Once unlocked, practicing a question works exactly as normal — but
"Change plan…" and the Settings panel's module search/data
directory/mastery & pools controls are all gone, and a new
"Certificate" button appears on the rail (see `Generating a
certificate`_ below). The CLI, by contrast, refuses outright:

.. code-block:: console

   $ python3 -m pblearn --home ./clones/<clone-id> status
   error: '...' is a password-locked clone; the CLI is disabled for it -- use 'pblearn gui' instead

A clone never reads a live ``.pblearnrc`` out of its own data
directory, even one hand-edited in — module search stays pinned to
the clone's own frozen modules regardless. Mastery/struggle
thresholds instead come from the settings the teacher's own session
had when they ran ``mint`` (see `Freezing settings at mint time`_
above), encrypted into the bundle at that point — not whatever's
sitting unencrypted in the directory now.

Generating a certificate
--------------------------

Once unlocked, a clone's rail shows a "Certificate" button alongside
the usual About/Settings/Exit — only a locked clone has it at all,
since generating one only makes sense there, and not even then for
a clone minted with ``--no-password`` (see `No-password practice
clones`_ above) — its button is hidden the same way, and the
underlying call is refused outright if somehow invoked anyway.
Clicking it signs the
clone's current mastery state with the clone's own private key, and
opens a native save dialog for the resulting PNG — a QR code plus a
short human-readable caption. The image itself carries no student
name or other identifying information; only the clone's id, its
plan, a timestamp, the mastered-question list, the fully mastered
*concepts* among them, as a tree (see
:ref:`concept-mastery-vs-unlocking` for why that's a stricter,
different thing than a question merely unlocking, and why some
concepts can be absent from this tree even though a question
depending on them is already mastered), and the clone's own frozen
settings (see `Freezing settings at mint time`_ above) -- so a
certificate is self-describing about what rules it was earned under,
not just what was mastered.

.. _verifying-a-certificate:

Verifying a certificate
-------------------------

.. code-block:: console

   $ python3 -m pblearn verify --badge certificate.png --roster pblearn-roster.json
   Valid certificate for clone 3f9c2e1a-...
     plan: fall-course
     signed: 2026-11-07 10:58:20
     mastered (12): py.loops, py.print, ...
     fully mastered concepts (end to start):
       functions
       └─ loops
           └─ conditionals
               └─ variables
                   └─ output
     settings this was earned under:
       mastery.override: 1
       pool.require_full: true

The concept tree reads goal-end to foundational-end, top to bottom —
no separate ordering or label needed beyond the nesting itself. A
concept appears only once it's *fully* mastered (every question that
teaches it, not just however many a pool requirement needed), so it
can legitimately be shallower, or entirely absent, compared to what
the flat question list alone would suggest. The settings line only
appears when the clone had any frozen in at mint time (see `Freezing
settings at mint time`_ above) -- a certificate from a clone minted
before this feature existed, or one minted with no ``.pblearnrc``
overrides at all, simply omits it.

``verify`` never touches a student's data directory — only the
certificate and the roster ``mint`` produced. A tampered certificate,
or one signed by a keypair not in the roster, is reported clearly
instead of silently accepted:

.. code-block:: console

   $ python3 -m pblearn verify --badge tampered.png --roster pblearn-roster.json
   SIGNATURE INVALID -- tampered, or not signed by this roster

``--envelope TEXT`` can be used instead of ``--badge PATH``: the
certificate's signed text, pasted directly — for example, after
scanning its QR code with a phone instead of handling the image file
itself.

This is also available from the GUI, with no CLI needed at all — see
:ref:`gui-verifying-a-certificate`.
