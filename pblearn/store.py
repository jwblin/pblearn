"""Local persistence of goals, attempts and handwritten submissions."""

import json
import os
import shutil
import time

from . import clone
from .rc import rc_int

STRUGGLE_THRESHOLD = 3  # consecutive incorrect attempts that flag struggling
STRUGGLE_CLEAR = 2  # consecutive correct attempts needed to clear it


def default_home():
    """Return the data directory: ``$PBLEARN_HOME`` or ``~/.pblearn``."""
    return os.environ.get("PBLEARN_HOME") or os.path.expanduser("~/.pblearn")


class Store:
    """JSON-backed record of a student's goals, attempts and submitted files."""

    def __init__(
        self,
        home,
        struggle_threshold=None,
        struggle_clear=None,
        key=None,
        rc_source=None,
    ):
        """Open (creating if needed) the data directory; load progress.

        ``struggle_threshold``/``struggle_clear``, if given, override
        the module defaults used by :meth:`struggling` directly. Left
        unset (the usual case), each is instead resolved from
        ``rc_source`` via :func:`pblearn.rc.rc_int` -- ``.pblearnrc``'s
        ``struggle.threshold``/``struggle.clear`` if set, else the
        same module defaults. ``rc_source`` defaults to ``home``
        itself (an ordinary caller just reads its own ``.pblearnrc``,
        as before); a locked clone's caller passes its already-
        decrypted frozen settings dict instead, so these two settings
        get the same "resolved from whatever source, home-path or
        dict" treatment every other setting in :mod:`pblearn.rc`
        already does, with no separate call-site resolution needed.
        ``key`` (from :func:`pblearn.clone.derive_key`) opens a
        password-locked clone's encrypted ``progress.json`` instead of
        a plain one; the default ``None`` preserves today's plain-JSON
        behavior exactly, so every existing caller is unaffected.

        The resolved ``rc_source`` is also kept as ``self.rc_source``,
        so a later caller (:func:`pblearn.grading.grade_code`, for its
        own toolchain-resolution settings) can reuse the exact same
        "home path or locked clone's frozen dict" value this method
        already resolved, instead of re-deriving it.
        """
        self.home = home
        rc_source = home if rc_source is None else rc_source
        self.rc_source = rc_source
        self.struggle_threshold = (
            struggle_threshold
            if struggle_threshold is not None
            else rc_int(rc_source, "struggle.threshold", STRUGGLE_THRESHOLD)
        )
        self.struggle_clear = (
            struggle_clear
            if struggle_clear is not None
            else rc_int(rc_source, "struggle.clear", STRUGGLE_CLEAR)
        )
        self.key = key
        os.makedirs(home, exist_ok=True)
        self.path = os.path.join(home, "progress.json")
        self.data = {
            "goals": [],
            "attempts": {},
            "plans": {},  # plan name -> [goal names]
            "active": None,  # name of the plan the goals belong to, if any
        }

        if os.path.exists(self.path):
            with open(self.path, "rb") as f:
                raw = f.read()

            if self.key is not None:
                raw = clone.decrypt_bytes(self.key, raw)

            self.data.update(json.loads(raw.decode("utf-8")))

    def save(self):
        """Atomically write progress to disk.

        If a named plan is active, its saved goals follow the current goals.
        """
        if self.active in self.plans:
            self.plans[self.active] = list(self.goals)

        payload = json.dumps(self.data, indent=2).encode("utf-8")
        if self.key is not None:
            payload = clone.encrypt_bytes(self.key, payload)

        tmp = self.path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(payload)

        os.replace(tmp, self.path)

    # goals
    @property
    def goals(self):
        """The list of goal names the student has chosen."""
        return self.data["goals"]

    @property
    def plans(self):
        """Saved plans: a dict of plan name -> list of goal names."""
        return self.data["plans"]

    @property
    def active(self):
        """Name of the active plan, or None if the goals are unsaved."""
        return self.data["active"]

    def save_plan(self, name, goals=None):
        """Save a named plan.

        With ``goals`` omitted, the current goals are saved under ``name`` and
        that plan becomes active.  With ``goals`` given, only the named plan
        changes, unless it is the active plan, whose goals then change too.
        """
        if goals is None:
            self.data["active"] = name
            self.plans[name] = list(self.goals)
        else:
            self.plans[name] = list(goals)
            if name == self.active:
                self.data["goals"] = list(goals)

        self.save()

    def new_plan(self, name, goals=()):
        """Create a plan with the given goals, replacing any of that name.

        The new plan becomes active and its goals become the current goals.
        """
        self.data["goals"] = list(goals)
        self.data["active"] = name
        self.plans[name] = list(goals)
        self.save()

    def use_plan(self, name):
        """Make a saved plan active: its goals become the current goals."""
        self.data["goals"] = list(self.plans[name])
        self.data["active"] = name
        self.save()

    def delete_plan(self, name):
        """Delete a saved plan; if active, the goals stay as unsaved goals."""
        del self.plans[name]
        if self.active == name:
            self.data["active"] = None

        self.save()

    def copy_plan(self, src, dst):
        """Save ``dst`` as an independent copy of ``src``'s current goals.

        Attempts are recorded per question id, not per plan, so mastery
        already earned toward ``src``'s questions already applies to ``dst``
        without anything further to copy; only the goal list itself needs
        duplicating, and afterwards the two plans can be edited separately.
        If ``dst`` is the active plan, the current goals are updated to
        match it too, so a later ``save()`` does not overwrite the copy.
        """
        goals = list(self.plans[src])
        self.plans[dst] = goals

        if dst == self.active:
            self.data["goals"] = goals

        self.save()

    # attempts: result is "correct" | "incorrect" | "pending"
    def record(self, qid, result, **extra):
        """Append an attempt (result is correct, incorrect or pending) and save
        it.
        """
        rec = dict(t=time.time(), result=result, **extra)
        self.data["attempts"].setdefault(qid, []).append(rec)
        self.save()

        return rec

    def attempts(self, qid):
        """Return all attempt records for a question, oldest first."""
        return self.data["attempts"].get(qid, [])

    def reset(self, qid):
        """Erase a question's attempt history; return how many were removed.

        This is the one place progress is deleted rather than appended to.
        It undoes mastery outright (and clears any pending review), for a
        student who wants a genuinely fresh start rather than the usual way
        of un-mastering a question, which is to attempt it again and get it
        wrong (see :meth:`record`).
        """
        n = len(self.data["attempts"].pop(qid, []))
        self.save()

        return n

    def has_pending(self, qid):
        """True if the question has a submission awaiting instructor review."""
        return any(a["result"] == "pending" for a in self.attempts(qid))

    def streak(self, qid):
        """Count trailing correct attempts, skipping pending ones, stopping at
        an incorrect one.
        """
        n = 0

        for a in reversed(self.attempts(qid)):
            if a["result"] == "pending":
                continue

            if a["result"] != "correct":
                break

            n += 1

        return n

    def struggling(self, qid):
        """True if a run of consecutive incorrect attempts has crossed
        ``self.struggle_threshold`` and has not yet been cleared.

        Unlike :meth:`streak`, this replays the whole history oldest-first
        rather than counting only the trailing run, because clearing a
        struggling flag takes ``self.struggle_clear`` consecutive correct
        attempts, not just one: a single correct answer interrupts an
        incorrect run without immediately un-flagging it. Pending attempts
        are skipped, same as for mastery.
        """
        flagged = False
        incorrect_run = correct_run = 0

        for a in self.attempts(qid):
            if a["result"] == "pending":
                continue

            if a["result"] == "correct":
                correct_run += 1
                incorrect_run = 0
                if correct_run >= self.struggle_clear:
                    flagged = False
            else:
                incorrect_run += 1
                correct_run = 0
                if incorrect_run >= self.struggle_threshold:
                    flagged = True

        return flagged

    def last_attempt_time(self, qid):
        """Timestamp of the most recent attempt, or ``None`` if never
        attempted.
        """
        attempts = self.attempts(qid)

        return attempts[-1]["t"] if attempts else None

    def pending(self):
        """List (question id, attempt) pairs still awaiting review."""
        return [
            (qid, a)
            for qid, al in self.data["attempts"].items()
            for a in al
            if a["result"] == "pending"
        ]

    def resolve_pending(self, qid, passed):
        """Mark a question's pending attempts correct or incorrect."""
        for a in self.attempts(qid):
            if a["result"] == "pending":
                a["result"] = "correct" if passed else "incorrect"

        self.save()

    def save_submission(self, qid, src):
        """Copy a handwritten-work file into the submissions area; return the
        new path.

        Deliberately unencrypted even for a locked clone's ``self.key``:
        only ``session.py`` (the CLI path) ever calls this, and the
        CLI already refuses outright for a locked clone before
        constructing a ``Store`` at all, so this is never reached
        against one in practice.
        """
        d = os.path.join(self.home, "submissions", qid)
        os.makedirs(d, exist_ok=True)

        dest = os.path.join(d, "%d_%s" % (time.time(), os.path.basename(src)))
        shutil.copyfile(src, dest)

        return dest

    def work_path(self, qid, language="python"):
        """Return the working file path used for a student's code answer.

        Deliberately unencrypted for the same reason as
        :meth:`save_submission` -- only reachable through
        ``session.py``'s CLI path, which already refuses before this
        would ever run against a locked clone.

        ``language`` is ``Question.language``. Python keeps the
        flat ``work/<qid>.py`` layout; Java's compiler requires the
        on-disk file name to match its public class name (always
        ``Main``, see ``grading._run_java``) independent of ``qid``,
        so a Java question instead gets its own subdirectory,
        ``work/<qid>/Main.java``, to avoid every Java question's work
        file colliding on the same name.
        """
        if language == "java":
            d = os.path.join(self.home, "work", qid)
            os.makedirs(d, exist_ok=True)

            return os.path.join(d, "Main.java")

        d = os.path.join(self.home, "work")
        os.makedirs(d, exist_ok=True)

        return os.path.join(d, qid + ".py")
