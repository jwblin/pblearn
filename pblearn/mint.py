"""Teacher-side tooling: mint password-locked, GUI-only clone
bundles from a plan.

Dispatched from ``cli.py``'s ``mint`` subcommand, against the
teacher's own already-loaded, ordinary (unlocked) ``Library``/
``Store`` -- a clone bundle is a *data directory*, not a compiled
binary (see decision 1 in
``wiki/decisions/locked-clone-distribution.md``), so minting N of
them is just local file copying plus the primitives already built in
:mod:`pblearn.clone` and :mod:`pblearn.store`.
"""

import base64
import json
import os
import secrets
import shutil
import time

from . import clone
from .graph import parse_requirement
from .library import LibraryError
from .rc import load_rc
from .store import Store

DEFAULT_ROSTER = "pblearn-roster.json"
CLONE_SCHEMA_VERSION = 2


class MintError(ValueError):
    """Raised for a minting precondition that isn't the teacher's own
    goal/module/concept typo (that's ``LibraryError``) -- a plan that
    resolves to no modules, or a passwords file that runs out before
    ``count`` is reached.
    """


def _resolve_goals(store, name):
    """The goals a ``--plan`` argument names: a saved plan's goals if
    ``name`` is one (checked first, so a plan actually named "active"
    still wins over the sentinel below); ``"active"`` for the
    teacher's current goals exactly as they stand, saved or not, so a
    plan doesn't need to be named and saved first just to mint from
    it; else ``name`` itself treated as a single bare goal -- the
    same fallback ``pblearn plan NAME``'s own preview uses.
    """
    if name in store.plans:
        return list(store.plans[name])

    if name == "active":
        return list(store.goals)

    return [name]


def _reachable_modules(lib, goal_names):
    """Every module backing any question reachable from ``goal_names``.

    Walks *every* provider of every reachable concept, not just
    whichever ones the teacher's own current plan happens to have
    picked -- a locked clone needs every pool sibling physically
    present so pool rotation keeps working for the student, even
    though only some providers are chosen at any one time. Recurses
    into each provider's own ``requires:`` too, since a pool sibling
    can have different prerequisites than the one currently chosen.

    Raises LibraryError if a goal name is unknown.
    """
    seen_qids = set()
    seen_concepts = set()
    modules = set()

    def visit_qid(qid):
        if qid in seen_qids:
            return

        seen_qids.add(qid)
        modules.add(lib.questions[qid].module)
        for req in lib.questions[qid].requires:
            visit_requirement(req)

    def visit_requirement(req):
        _, name = parse_requirement(req)
        if name in lib.questions:
            visit_qid(name)
        elif name in lib.concepts:
            visit_concept(name)
        # Else: a requirement no loaded module provides -- nothing to
        # add here; an actually-missing provider is caught clearly
        # when the student's own plan is built against the frozen
        # copy later, the same as it would be for any other module.

    def visit_concept(name):
        if name in seen_concepts:
            return

        seen_concepts.add(name)
        for qid in lib.concepts[name]:
            visit_qid(qid)

    for goal in goal_names:
        _, name = parse_requirement(goal)

        if name in lib.questions:
            visit_qid(name)
        elif name in lib.modules:
            modules.add(name)
            for qid in lib.modules[name]["questions"]:
                visit_qid(qid)
        elif name in lib.concepts:
            visit_concept(name)
        else:
            raise LibraryError("unknown question, module or concept: %r" % name)

    return modules


def _load_roster(path):
    """The roster's current rows, or [] if it doesn't exist yet."""
    if not os.path.isfile(path):
        return []

    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _save_roster(path, rows):
    """Atomically write the roster's rows back, same tempfile+replace
    pattern :meth:`pblearn.store.Store.save` uses.
    """
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)

    os.replace(tmp, path)


def _copy_module_encrypted(src, dst, key):
    """Copy a module directory into ``dst``, encrypting every file's
    bytes with ``key`` on the way.

    A module's files are the answer key for every one of its
    questions (``answer:``, ``tests``/``expected``) -- reading one in
    a plain text editor would otherwise hand over the solution
    directly, the same gap encrypting ``progress.json`` alone doesn't
    close. ``module.json`` is encrypted too, for a single rule with
    no file-type exception ("everything under a locked clone's
    ``modules/`` is encrypted") rather than one that needs
    remembering case by case.
    """
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        out_dir = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(out_dir, exist_ok=True)

        for fn in files:
            with open(os.path.join(root, fn), "rb") as f:
                data = f.read()

            with open(os.path.join(out_dir, fn), "wb") as f:
                f.write(clone.encrypt_bytes(key, data))


def _mint_one(
    lib,
    module_names,
    goals,
    plan_id,
    out_dir,
    password,
    frozen_settings,
    no_password=False,
    certificate_enabled=True,
):
    """Build one locked-clone bundle under ``out_dir``; return its
    roster row.

    ``no_password``/``certificate_enabled`` are written into
    ``clone.json`` as plain, unencrypted fields -- both readable by
    ``Api.get_lock_state()`` *before* any password is known, which is
    exactly the point: the GUI needs to decide whether to show the
    lock screen at all, and whether to show the Certificate button,
    before it can derive a key to decrypt anything else. Deliberately
    not gated by ``CLONE_SCHEMA_VERSION`` the way ``frozen_settings``
    is -- both default safely (``False``/``True``, today's only
    behavior) via plain ``dict.get`` wherever they're read, so an
    older bundle minted before this feature existed is unaffected,
    with no version bump needed for a purely additive, safely-
    defaulted field.
    """
    clone_id = clone.new_clone_id()
    bundle_home = os.path.join(out_dir, clone_id)
    modules_dir = os.path.join(bundle_home, "modules")
    os.makedirs(modules_dir)

    salt = os.urandom(16)
    key = clone.derive_key(password, salt)

    for name in module_names:
        _copy_module_encrypted(
            lib.modules[name]["path"], os.path.join(modules_dir, name), key
        )

    Store(bundle_home, key=key).new_plan(plan_id, goals)

    private_pem, public_pem = clone.generate_signing_keypair()
    minted_at = time.time()

    clone.write_clone_meta(
        bundle_home,
        {
            "clone_id": clone_id,
            "plan_id": plan_id,
            "minted_at": minted_at,
            "schema_version": CLONE_SCHEMA_VERSION,
            "no_password": no_password,
            "certificate_enabled": certificate_enabled,
            "kdf": {
                "algorithm": "pbkdf2_hmac_sha256",
                "iterations": clone.KDF_ITERATIONS,
                "salt": base64.b64encode(salt).decode("ascii"),
            },
            "verifier": clone.make_verifier(key, clone_id),
            "signing_public_key": public_pem.decode("ascii"),
            "frozen_settings": clone.encrypt_json(key, frozen_settings),
        },
    )
    clone.write_clone_key(bundle_home, key, private_pem)

    return {
        "clone_id": clone_id,
        "password": None if no_password else password,
        "public_key": public_pem.decode("ascii"),
        "plan_id": plan_id,
        "minted_at": minted_at,
        "bundle_path": bundle_home,
        "no_password": no_password,
        "certificate_enabled": certificate_enabled,
    }


def mint_clones(
    lib,
    store,
    plan_name,
    out_dir,
    count,
    passwords_file=None,
    roster_path=None,
    zip_bundles=False,
    no_password=False,
    certificate_enabled=True,
):
    """Build ``count`` locked-clone bundles for ``plan_name`` under
    ``out_dir``, merging their rows into a roster; return the list of
    newly-minted rows.

    A thin CLI wrapper (:func:`run_mint`) is the only current caller,
    but this itself never prints or returns an exit code -- it just
    raises (``LibraryError`` for an unknown goal/module/concept,
    ``MintError`` for the preconditions below) or returns -- so a
    future GUI mint entry point can call it directly and translate
    exceptions into ``{"ok", "error"}`` the usual way, with no logic
    duplicated.

    ``no_password``, if true, mints every clone in this batch with a
    fixed, empty-string password instead of a random or
    ``passwords_file``-supplied one -- the password is still what
    derives the encryption key underneath (see
    :func:`pblearn.clone.derive_key`), so "no password" means a
    *known* one, never skipped encryption; the GUI supplies that same
    empty string automatically instead of ever prompting for it (see
    :meth:`pblearn.gui.bridge.Api.unlock`, unchanged). ``passwords_file``
    is rejected alongside ``no_password`` (it would otherwise be
    silently ignored). This also forces ``certificate_enabled`` to
    ``False`` regardless of what was passed for it: a passwordless
    clone's signing key is shared across every copy distributed from
    this one mint (there's no per-student password to make each copy
    unique), so a certificate from it couldn't prove anything about
    one particular student -- see "Third follow-on" in
    wiki/decisions/locked-clone-distribution.md.

    Every clone in this batch is minted with the exact same frozen
    settings snapshot (the teacher's current ``.pblearnrc``, verbatim
    -- see :func:`pblearn.rc.load_rc`), taken once up front, not
    re-read per clone.
    """
    if no_password and passwords_file:
        raise MintError("--passwords-file is ignored when --no-password is set")

    if no_password:
        certificate_enabled = False

    goals = _resolve_goals(store, plan_name)
    module_names = _reachable_modules(lib, goals)

    if not module_names:
        raise MintError("%r resolves to no modules" % plan_name)

    frozen_settings = load_rc(store.home)

    passwords = None
    if passwords_file:
        with open(passwords_file, encoding="utf-8") as f:
            passwords = iter([line.strip() for line in f if line.strip()])

    os.makedirs(out_dir, exist_ok=True)
    roster_path = roster_path or DEFAULT_ROSTER
    roster = _load_roster(roster_path)

    minted = []
    for _ in range(count):
        if no_password:
            password = ""
        elif passwords is not None:
            password = next(passwords, None)
            if password is None:
                raise MintError(
                    "%r ran out of passwords before minting %d clone(s)"
                    % (passwords_file, count)
                )
        else:
            password = secrets.token_urlsafe(10)

        row = _mint_one(
            lib,
            module_names,
            goals,
            plan_name,
            out_dir,
            password,
            frozen_settings,
            no_password=no_password,
            certificate_enabled=certificate_enabled,
        )
        minted.append(row)
        roster.append(row)

        if zip_bundles:
            shutil.make_archive(row["bundle_path"], "zip", row["bundle_path"])

    _save_roster(roster_path, roster)

    return minted


def run_mint(a, lib, store, say):
    """``pblearn mint``: CLI wrapper around :func:`mint_clones`.

    Returns a process exit code.
    """
    try:
        minted = mint_clones(
            lib,
            store,
            a.plan,
            a.out,
            a.count,
            passwords_file=a.passwords_file,
            roster_path=a.roster,
            zip_bundles=a.zip,
            no_password=a.no_password,
            certificate_enabled=not a.no_certificate,
        )
    except (LibraryError, MintError) as e:
        say("error: %s" % e)
        return 1

    say("Minted %d clone(s) under %s:" % (len(minted), a.out))
    for row in minted:
        if row["no_password"]:
            say(
                "  %s  (no password -- anyone with this bundle can "
                "open it)" % row["clone_id"]
            )
        else:
            say("  %s  password: %s" % (row["clone_id"], row["password"]))

    if minted and not minted[0]["certificate_enabled"]:
        say("Certificates are disabled for these clone(s).")

    say("Roster: %s" % (a.roster or DEFAULT_ROSTER))

    return 0
