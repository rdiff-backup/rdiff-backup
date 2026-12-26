"""
Test making the code robust against specific exceptions
"""

import os
import pytest
import sys
import unittest

from testutils import commontest as comtst

from rdiff_backup import robust

TEST_BASE_DIR, _, _ = comtst.init_test_dirs(__file__)


class RobustTest(unittest.TestCase):
    """
    Test robust module
    """

    def test_check_common_error(self):
        """
        Test capturing errors (or not)
        """

        def cause_catchable_error(a):
            os.lstat("aoenuthaoeu/aosutnhcg.4fpr,38p")

        def cause_uncatchable_error():
            ansoethusaotneuhsaotneuhsaontehuaou  # noqa: F821 undefined name

        result = robust.check_common_error(None, cause_catchable_error, [1])
        self.assertIsNone(result)
        with self.assertRaises(NameError):
            robust.check_common_error(None, cause_uncatchable_error)

    @unittest.skipIf(
        sys.platform.startswith("win"), "Test is meaningless under Windows"
    )
    @pytest.mark.oldtestfiles
    def test_check_failed_errorlog(self):
        """
        Validate that one unreadable file doesn't fail the whole backup
        """
        src_dir = os.path.join(comtst.old_test_dir, b"rpath2")
        base_dir = comtst.re_init_subdir(TEST_BASE_DIR, b"robust")
        target_dir = os.path.join(base_dir, b"bak")
        self.assertEqual(
            comtst.rdiff_backup_action(
                None, None, src_dir, target_dir, (), b"backup", ()
            ),
            0,
        )

    @unittest.skipUnless(
        sys.platform.startswith("linux"), "Test relies on the /proc file system"
    )
    def test_source_changed_errorlog(self):
        """
        Validate that a file growing while being read doesn't fail the whole backup
        """
        base_dir = comtst.re_init_subdir(TEST_BASE_DIR, b"source_changed")
        # /proc/version pretends to be empty, so its content is always longer
        # than expected, as if the file had grown since the backup started
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                b"/proc",
                os.path.join(base_dir, b"bak"),
                (),
                b"backup",
                ("--include", "/proc/version", "--exclude", "**"),
            ),
            0,
        )

    def test_mirror_changed_errorlog(self):
        """
        Validate that a mirror file replaced by a directory doesn't fail the
        whole backup
        """
        base_dir = comtst.re_init_subdir(TEST_BASE_DIR, b"mirror_changed")
        src_dir = os.path.join(base_dir, b"src")
        target_dir = os.path.join(base_dir, b"bak")
        os.mkdir(src_dir)

        def backup(current_time, content):
            for name in (b"fileA", b"fileB"):
                with open(os.path.join(src_dir, name), "w") as fd:
                    fd.write(content)
            generic_opts = ("--current-time", current_time)
            return comtst.rdiff_backup_action(
                None, None, src_dir, target_dir, generic_opts, b"backup", ()
            )

        self.assertEqual(backup("10000", "old"), 0)
        os.remove(os.path.join(target_dir, b"fileA"))
        os.mkdir(os.path.join(target_dir, b"fileA"))
        self.assertEqual(backup("20000", "newer"), 0)
        with open(os.path.join(target_dir, b"fileB")) as fd:
            self.assertEqual(fd.read(), "newer")


if __name__ == "__main__":
    unittest.main()
