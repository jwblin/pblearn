"""Tests for packaging/conda_dist/installer/install.py's disk-space
check -- the one piece of install.py this project tests directly
(the rest is a real conda solve/pip install, not something a unit
test should actually run -- see that module's own "No tkinter/UI
import" docstring).

Imported via a direct sys.path insert of packaging/ itself, not the
dotted ``packaging.conda_dist...`` path -- the top-level ``packaging``
name collides with the real, separately-installed PyPI package of
that same name (used by setuptools/pip for version parsing),
confirmed directly: the dotted import silently resolves to that
unrelated package instead and fails with "No module named
'packaging.conda_dist'".
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(
    0,
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "packaging"),
)

from conda_dist.installer import install  # noqa: E402


class DiskSpaceTests(unittest.TestCase):
    """check_disk_space()/_existing_ancestor() -- see install.py's own
    docstrings for where the real, measured thresholds come from.
    """

    def test_passes_with_plenty_of_free_space(self):
        """A drive reporting far more free space than needed doesn't
        raise.
        """
        with mock.patch.object(
            install.shutil,
            "disk_usage",
            return_value=mock.Mock(free=100 * 1024**3),
        ):
            install.check_disk_space("/some/path")

    def test_raises_with_too_little_free_space(self):
        """A drive reporting less than the install size plus the
        required leftover cushion raises, naming the real numbers.
        """
        with mock.patch.object(
            install.shutil,
            "disk_usage",
            return_value=mock.Mock(free=1 * 1024**3),
        ):
            with self.assertRaises(install.InsufficientDiskSpaceError) as ctx:
                install.check_disk_space("/some/path")

        message = str(ctx.exception)
        self.assertIn("6.0GB", message)
        self.assertIn("3.0GB", message)
        self.assertIn("1.0GB", message)

    def test_passes_right_at_the_exact_threshold(self):
        """Exactly enough space (install size plus cushion, no more)
        passes -- the check is "at least", not "strictly more than".
        """
        exact = (
            install._ESTIMATED_INSTALL_BYTES
            + install._MIN_FREE_AFTER_INSTALL_BYTES
        )

        with mock.patch.object(
            install.shutil, "disk_usage", return_value=mock.Mock(free=exact)
        ):
            install.check_disk_space("/some/path")

    def test_fails_one_byte_under_the_threshold(self):
        """One byte short of the threshold still raises -- confirms
        the boundary is exact, not accidentally off by one.
        """
        exact = (
            install._ESTIMATED_INSTALL_BYTES
            + install._MIN_FREE_AFTER_INSTALL_BYTES
        )

        with mock.patch.object(
            install.shutil,
            "disk_usage",
            return_value=mock.Mock(free=exact - 1),
        ):
            with self.assertRaises(install.InsufficientDiskSpaceError):
                install.check_disk_space("/some/path")

    def test_existing_ancestor_returns_path_itself_when_it_exists(self):
        """An already-existing directory is returned unchanged."""
        here = os.path.dirname(os.path.abspath(__file__))

        self.assertEqual(install._existing_ancestor(here), here)

    def test_existing_ancestor_walks_up_to_a_real_directory(self):
        """A path several levels deep that doesn't exist yet walks up
        to the nearest real ancestor -- the usual case for a
        not-yet-created conda root.
        """
        here = os.path.dirname(os.path.abspath(__file__))
        nested = os.path.join(here, "does", "not", "exist", "yet")

        self.assertEqual(install._existing_ancestor(nested), here)

    def test_run_install_checks_disk_space_before_anything_else(self):
        """A failing disk-space check stops run_install() before any
        conda/pip step ever runs, and before an install record is
        ever written -- a failed check must never look like a
        half-finished install.
        """
        with mock.patch.object(
            install, "read_install_record", return_value=None
        ), mock.patch.object(
            install, "find_existing_conda", return_value=None
        ), mock.patch.object(
            install, "isolated_conda_prefix", return_value="/fake/conda"
        ), mock.patch.object(
            install.shutil,
            "disk_usage",
            return_value=mock.Mock(free=1 * 1024**3),
        ), mock.patch.object(
            install, "_create_environment_reusing_or_isolated"
        ) as create_env, mock.patch.object(
            install, "write_install_record"
        ) as write_record:
            with self.assertRaises(install.InsufficientDiskSpaceError):
                install.run_install(
                    "env.yml",
                    "src",
                    "launcher",
                    lambda frac: None,
                    lambda line: None,
                )

        self.assertFalse(create_env.called)
        self.assertFalse(write_record.called)

    def test_run_install_checks_the_existing_record_root_when_present(
        self,
    ):
        """A machine that already has a completed install checks disk
        space against *that* recorded root, not a freshly re-decided
        one -- re-running the installer later must not silently pick
        a different target just to perform this check.
        """
        with mock.patch.object(
            install,
            "read_install_record",
            return_value=("/already/installed/root", "pblearn"),
        ), mock.patch.object(
            install, "_existing_ancestor", side_effect=lambda p: p
        ), mock.patch.object(
            install.shutil, "disk_usage"
        ) as disk_usage, mock.patch.object(
            install, "_ensure_conda_available"
        ), mock.patch.object(
            install, "create_environment"
        ), mock.patch.object(
            install, "write_install_record"
        ), mock.patch.object(
            install, "pip_install_pblearn"
        ), mock.patch.object(
            install, "pip_install_webview_stack"
        ), mock.patch.object(
            install, "pip_install_ocr_stack"
        ), mock.patch.object(
            install, "verify_pblearn_importable"
        ), mock.patch.object(
            install, "install_desktop_shortcut"
        ):
            disk_usage.return_value = mock.Mock(free=100 * 1024**3)
            install.run_install(
                "env.yml",
                "src",
                "launcher",
                lambda frac: None,
                lambda line: None,
            )

        disk_usage.assert_called_once_with("/already/installed/root")


if __name__ == "__main__":
    unittest.main()
