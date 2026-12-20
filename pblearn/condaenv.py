"""Where to find the conda environment pblearn itself is running in,
if any.

A leaf module -- imports nothing else in ``pblearn``, mirroring
``rc.py``/``grading.py``/``clone.py`` -- so both ``cli.py``'s ``env``
command and the GUI's About window (``gui/bridge.py``) can read this
without either needing to import the other, which the project's own
layering rule forbids (``cli.py``/``gui/`` are siblings, not one atop
the other).
"""

import os
import sys


def conda_env_info():
    """Return ``(name, path)`` for the conda environment running this
    process, or ``(None, None)`` if it isn't running inside one at
    all (a plain venv, system Python, or a from-source run with no
    conda active).

    ``CONDA_PREFIX`` (the environment's full path) is what conda
    itself guarantees is set once activated -- a real ``conda
    activate``, or the conda-distributed launcher's own ``conda run
    -n <env> --no-capture-output`` (see
    ``packaging/conda_dist/launcher/launcher.py``) -- regardless of
    how the environment was created or named. ``CONDA_DEFAULT_ENV``
    is conda's own short name for it, but isn't guaranteed to be set
    in every situation ``CONDA_PREFIX`` is; falling back to
    ``CONDA_PREFIX``'s own basename keeps this reliable either way --
    a conda environment's directory name *is* its name, whether it
    lives under a named ``envs/`` registry or was given as a raw
    path.

    Falls back to ``sys.prefix`` when ``CONDA_PREFIX`` isn't set at
    all: invoking an environment's own interpreter directly by its
    path (``~/anaconda3/envs/foo/bin/python3 -m pblearn env``, rather
    than ``conda activate``/``conda run``) never sets either env var
    -- those are only ever set by conda's own activation machinery,
    not inferred from the executable's location -- but the
    interpreter still really is running inside that environment.
    Every conda environment directory has its own ``conda-meta/``
    subdirectory (confirmed directly against this machine's own
    installs); checking for it is a standard, activation-independent
    way to tell. An explicit, real activation is still trusted first
    whenever it's actually present, since it's the more authoritative
    signal when both could apply (e.g. a per-process override).
    """
    prefix = os.environ.get("CONDA_PREFIX")

    if not prefix:
        if os.path.isdir(os.path.join(sys.prefix, "conda-meta")):
            prefix = sys.prefix
        else:
            return None, None

    name = os.environ.get("CONDA_DEFAULT_ENV") or os.path.basename(
        prefix.rstrip(os.sep)
    )

    return name, prefix
