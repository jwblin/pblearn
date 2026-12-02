"""Teacher-side tooling: verify a mastery certificate's signature
against a roster.

``verify_certificate()`` never touches a student's data directory at
all, only a badge file (or a pasted envelope string) and the
teacher's own roster file -- which is also why ``run_verify`` (the
CLI's own thin wrapper around it) is dispatched directly from
``cli.py``, before any ``--home``/``Store``/``Library`` setup.
``gui/bridge.py``'s ``Api.verify_certificate`` is the other caller.
"""

import json
import time

from . import badge, clone


def _load_roster(path):
    """The roster's rows."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def render_mastered_concepts(nodes, prefix="", root=True):
    """Render a certificate's ``mastered_concepts`` tree (see
    :func:`pblearn.graph.mastered_concept_tree`) as indented text
    lines -- the same box-drawing convention
    :func:`pblearn.graph.render_tree` uses: root entries get no
    branch character, children get the usual ``├─``/``└─``. The
    nesting itself is end (closest to the goal) to start (most
    foundational), top to bottom -- no separate label needed for
    that.

    Not private: also called from ``gui/bridge.py``'s spreadsheet
    export, which needs the same tree rendered into one multi-line
    cell rather than duplicating this logic a second time in Python
    (``app.js`` has its own JS-side copy, since it can't call this
    one at all).
    """
    lines = []

    for i, node in enumerate(nodes):
        last = i == len(nodes) - 1
        branch = "" if root else ("└─ " if last else "├─ ")
        label = node["name"]
        if node.get("repeat"):
            label += "  ↑ shown above"

        lines.append(prefix + branch + label)

        if not node.get("repeat"):
            cont = "" if root else ("   " if last else "│  ")
            lines.extend(
                render_mastered_concepts(
                    node.get("children", []), prefix + cont, root=False
                )
            )

    return lines


def verify_certificate(envelope=None, badge_path=None, roster_path=None):
    """Check a certificate's signature against ``roster_path``;
    return the authenticated claim.

    ``envelope`` wins if both it and ``badge_path`` are given;
    otherwise ``envelope`` is resolved from ``badge_path`` via
    :func:`pblearn.badge.read_envelope_from_png`. Returns ``{"ok":
    True, "error": None, "payload": {...}}`` on a valid signature, or
    ``{"ok": False, "error": "...", "payload": None}`` on any failure
    (malformed envelope, unreadable roster, unknown ``clone_id``, or
    an invalid signature) -- never raises, so a caller (CLI or GUI)
    only ever needs to handle one shape.
    """
    if not envelope:
        if not badge_path:
            return {
                "ok": False,
                "error": "give either a certificate file or an envelope",
                "payload": None,
            }

        try:
            envelope = badge.read_envelope_from_png(badge_path)
        except (OSError, ValueError) as e:
            return {"ok": False, "error": str(e), "payload": None}

    try:
        payload_bytes, signature = badge.decode_envelope(envelope)
    except ValueError as e:
        return {"ok": False, "error": str(e), "payload": None}

    try:
        payload = json.loads(payload_bytes)
    except ValueError:
        return {
            "ok": False,
            "error": "certificate payload is not valid JSON",
            "payload": None,
        }

    try:
        roster = _load_roster(roster_path)
    except (OSError, ValueError) as e:
        return {
            "ok": False,
            "error": "couldn't read roster %r: %s" % (roster_path, e),
            "payload": None,
        }

    row = next(
        (r for r in roster if r.get("clone_id") == payload.get("clone_id")),
        None,
    )
    if row is None:
        return {
            "ok": False,
            "error": "clone_id %r not found in roster %r"
            % (payload.get("clone_id"), roster_path),
            "payload": None,
        }

    public_pem = row["public_key"].encode("ascii")
    if not clone.verify(public_pem, payload_bytes, signature):
        return {
            "ok": False,
            "error": "SIGNATURE INVALID -- tampered, or not signed by "
            "this roster",
            "payload": None,
        }

    return {"ok": True, "error": None, "payload": payload}


def run_verify(a, say):
    """``pblearn verify``: check a certificate's signature against
    ``--roster`` and print the authenticated claim.

    Returns a process exit code.
    """
    if not a.envelope and not a.badge:
        say("error: give either --badge PATH or --envelope TEXT")
        return 1

    result = verify_certificate(
        envelope=a.envelope, badge_path=a.badge, roster_path=a.roster
    )
    if not result["ok"]:
        say("error: %s" % result["error"])
        return 1

    payload = result["payload"]
    say("Valid certificate for clone %s" % payload["clone_id"])
    if payload.get("practice_mode"):
        say(
            "  ⚠ PRACTICE MODE -- earned under relaxed mastery "
            "rules, not a proficiency claim"
        )
    say("  plan: %s" % payload["plan_id"])
    say(
        "  signed: %s"
        % time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(payload["timestamp"])
        )
    )
    say(
        "  mastered (%d): %s"
        % (len(payload["mastered"]), ", ".join(payload["mastered"]))
    )

    concept_tree = payload.get("mastered_concepts") or []
    if concept_tree:
        say("  fully mastered concepts (end to start):")
        for line in render_mastered_concepts(concept_tree):
            say("    " + line)

    settings = payload.get("settings") or {}
    if settings:
        say("  settings this was earned under:")
        for key in sorted(settings):
            say("    %s: %s" % (key, settings[key]))

    return 0
