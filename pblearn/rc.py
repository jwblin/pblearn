"""Reading and writing .pblearnrc, a small matplotlibrc-style settings
file.
"""

import os

RC_FILENAME = ".pblearnrc"


class RCError(ValueError):
    """Raised when a .pblearnrc file is malformed."""


def parse_rc(text):
    """Parse matplotlibrc-style text into a dict of key -> raw string value.

    Each non-blank, non-comment line is ``key: value`` (the colon may have
    spaces around it, as in matplotlibrc). ``#`` starts a comment, to the
    end of the line or the whole line; there is no quoting, so a value
    cannot itself contain ``#``. A later line with the same key overrides
    an earlier one.
    """
    settings = {}

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue

        key, sep, value = line.partition(":")
        if not sep:
            raise RCError("bad settings line (expected 'key: value'): %r" % raw)

        settings[key.strip()] = value.strip()

    return settings


def load_rc(home):
    """Load ``<home>/.pblearnrc``; return {} if the file doesn't exist."""
    path = os.path.join(home, RC_FILENAME)
    if not os.path.isfile(path):
        return {}

    with open(path, encoding="utf-8") as f:
        return parse_rc(f.read())


def _settings_for(home):
    """The settings dict to read from: ``home`` itself, if it is
    already a loaded dict (e.g. a locked clone's frozen settings,
    decrypted from ``clone.json`` -- see ``mint.py``'s
    ``frozen_settings`` and ``gui/bridge.py``'s ``_open_home``), or
    ``load_rc(home)`` if it is a directory path.

    This is what lets every setting below work unchanged against
    either source: a future setting read via ``rc_int``/``rc_bool``
    is automatically honored for a locked clone too, with no extra
    plumbing, as long as whatever constructs it is handed a frozen
    dict in place of a path.
    """
    return home if isinstance(home, dict) else load_rc(home)


def rc_module_paths(home):
    """The ``modules.path`` directories from .pblearnrc, or [] if unset.

    A comma-separated list, the same convention front matter list values
    use (see ``pblearn.question``).
    """
    value = _settings_for(home).get("modules.path", "")

    return [p.strip() for p in value.split(",") if p.strip()]


def rc_type_mix(home):
    """``{concept: {type: weight}}`` from every ``type_mix.<concept>``
    key, or ``{}`` if none are set.

    Each value is a comma list of ``type=weight`` pairs (e.g.
    ``code=80,mc=10,short=10``) -- the same comma-list convention
    ``rc_module_paths`` uses. ``type`` is whatever a
    :class:`pblearn.question.Question`'s own ``type`` happens to be;
    nothing here validates it against :data:`pblearn.question.TYPES`,
    so a new type added there in the future needs no change here to
    be usable in a ``type_mix`` entry (see
    :meth:`pblearn.cli._type_mix_action` for where ``TYPES`` *is*
    checked, at the one point a value is actually written).  Weights
    are relative, not required to sum to 100 -- ``code=8,mc=1,short=1``
    picks in exactly the same proportions as ``code=80,mc=10,short=10``.

    Raises RCError if any entry is malformed (not a ``type=weight``
    pair, or a weight that isn't a positive number), the same way a
    malformed settings line does.
    """
    prefix = "type_mix."
    result = {}

    for key, value in _settings_for(home).items():
        if not key.startswith(prefix):
            continue

        concept = key[len(prefix) :]
        mix = {}

        for part in value.split(","):
            part = part.strip()
            if not part:
                continue

            qtype, sep, weight = part.partition("=")
            if not sep:
                raise RCError(
                    "bad type_mix entry for %r: %r (want type=weight)"
                    % (concept, part)
                )

            try:
                w = float(weight)
            except ValueError:
                raise RCError(
                    "bad type_mix weight for %r: %r" % (concept, part)
                )

            if w <= 0:
                raise RCError(
                    "type_mix weight must be positive for %r: %r"
                    % (concept, part)
                )

            mix[qtype.strip()] = w

        if mix:
            result[concept] = mix

    return result


def rc_code_handwritten(home):
    """``{concept: count}`` from every ``code_handwritten.<concept>``
    key, or ``{}`` if none are set.

    Each value is either a non-negative integer or the literal
    ``all`` (case-insensitive, normalized to the string ``"all"``)
    -- how many of that concept's own single-concept-teaches ``code``
    questions :meth:`pblearn.library.Library.resolve_code_handwritten_ids`
    should flag as ``code_handwritten`` instead; see that method for
    exactly which questions are eligible and how they're chosen. An
    unconfigured concept is implicitly 0 (every code question stays
    typed); there is no way to distinguish "explicitly set to 0" from
    "never set" here, the same as every other ``rc_*`` reader.

    Raises RCError if any value is neither ``all`` nor a parseable
    non-negative integer, the same way a malformed settings line
    does.
    """
    prefix = "code_handwritten."
    result = {}

    for key, value in _settings_for(home).items():
        if not key.startswith(prefix):
            continue

        concept = key[len(prefix) :]
        stripped = value.strip()

        if stripped.lower() == "all":
            result[concept] = "all"
            continue

        try:
            count = int(stripped)
        except ValueError:
            raise RCError(
                "bad code_handwritten count for %r: %r (want a "
                "non-negative integer or 'all')" % (concept, value)
            )

        if count < 0:
            raise RCError(
                "code_handwritten count for %r must not be negative: "
                "%r" % (concept, value)
            )

        result[concept] = count

    return result


def rc_grading_toolchain(home):
    """``{language: {"interpreter": str|None, "extra_path": [dir,
    ...]}}`` from every ``grading.<language>.interpreter``/
    ``grading.<language>.extra_path`` key, or ``{}`` if none are set.

    ``interpreter`` overrides which interpreter/compiler grades a
    ``code``/``code_handwritten`` question in that language -- an
    interpreter executable path for Python, a JDK/JRE home directory
    (its own ``bin/java``/``bin/javac``) for Java, the same way
    ``JAVA_HOME`` conventionally works, so one setting covers both.
    ``extra_path`` is a comma-separated directory list, the same
    convention ``rc_module_paths`` already uses -- extra module/class
    search directories layered on top of whichever interpreter ends
    up running, regardless of which one that is (see
    :mod:`pblearn.grading`'s toolchain-resolution functions and
    wiki/decisions/grading-toolchain-resolution.md for the full
    precedence and why this is safe unconditionally, unlike the
    interpreter override itself).
    """
    prefix = "grading."
    result = {}

    for key, value in _settings_for(home).items():
        if not key.startswith(prefix):
            continue

        rest = key[len(prefix) :]
        language, sep, field = rest.partition(".")
        if not sep or field not in ("interpreter", "extra_path"):
            continue

        entry = result.setdefault(
            language, {"interpreter": None, "extra_path": []}
        )
        if field == "interpreter":
            entry["interpreter"] = value.strip()
        else:
            entry["extra_path"] = [
                p.strip() for p in value.split(",") if p.strip()
            ]

    return result


def rc_int(home, key, default):
    """An integer .pblearnrc setting, or ``default`` if unset.

    Raises RCError if the value is set but is not a valid integer, the
    same way a malformed settings line does.
    """
    value = _settings_for(home).get(key)
    if value is None:
        return default

    try:
        return int(value)
    except ValueError:
        raise RCError("bad integer value for %r: %r" % (key, value))


def rc_bool(home, key, default):
    """A boolean (``true``/``false``, case-insensitive) .pblearnrc
    setting, or ``default`` if unset.

    Raises RCError if the value is set but is neither, the same way a
    malformed settings line does.
    """
    value = _settings_for(home).get(key)
    if value is None:
        return default

    lowered = value.strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False

    raise RCError(
        "bad boolean value for %r: %r (want true/false)" % (key, value)
    )


def _write_settings(home, settings):
    """Write ``settings`` (a complete key -> string value dict) as
    ``<home>/.pblearnrc``, atomically (temporary file, then
    :func:`os.replace`, the same pattern :meth:`Store.save
    <pblearn.store.Store.save>` uses). Comments and the original
    file's exact formatting are not preserved -- this always produces
    a fresh, minimal file, which is fine since this format carries no
    meaning beyond its key/value pairs.
    """
    path = os.path.join(home, RC_FILENAME)
    lines = ["%s: %s\n" % (k, v) for k, v in sorted(settings.items())]

    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(lines)

    os.replace(tmp, path)


def write_rc(home, updates):
    """Merge ``updates`` (a dict of key -> string value) into
    ``<home>/.pblearnrc`` and write it back, creating the file if it
    doesn't exist yet.

    Only the given keys are changed; any other existing setting is
    preserved as-is, not wiped. To actually unset an integer/boolean
    setting, use :func:`remove_rc` instead -- writing an empty string
    here would leave the key present with a value ``rc_int``/
    ``rc_bool`` can't parse, raising ``RCError`` on every later read,
    not the same as the key being absent.
    """
    settings = dict(load_rc(home))
    settings.update(updates)
    _write_settings(home, settings)


def remove_rc(home, keys):
    """Remove the given keys from ``<home>/.pblearnrc`` entirely --
    a no-op for one that isn't currently set. This is the correct way
    to unset an integer/boolean setting such as ``mastery.override``;
    see :func:`write_rc`.
    """
    settings = dict(load_rc(home))
    for key in keys:
        settings.pop(key, None)

    _write_settings(home, settings)
