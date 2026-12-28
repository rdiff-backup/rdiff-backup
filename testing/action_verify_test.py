"""
Test the verify action
"""

import os
import subprocess
import unittest

from testutils import commontest as comtst
from testutils import fileset

from rdiffbackup.singletons import consts

TEST_BASE_DIR, TEST_REMOTE1_DIR, _ = comtst.init_test_dirs(__file__)


class ActionVerifyTest(unittest.TestCase):
    """
    Test that rdiff-backup properly verifies repositories
    """

    def setUp(self):
        self.base_dir = os.path.join(TEST_BASE_DIR, b"action_verify")
        self.from1_struct = {
            "from1": {
                "contents": {
                    "fileChanged": {"content": "initial"},
                    "fileOld": {},
                    "fileUnchanged": {"content": "unchanged"},
                }
            }
        }
        self.from1_path = os.path.join(self.base_dir, b"from1")
        self.from2_struct = {
            "from2": {
                "contents": {
                    "fileChanged": {"content": "modified"},
                    "fileNew": {},
                    "fileUnchanged": {"content": "unchanged"},
                }
            }
        }
        self.from2_path = os.path.join(self.base_dir, b"from2")
        fileset.create_fileset(self.base_dir, self.from1_struct)
        fileset.create_fileset(self.base_dir, self.from2_struct)
        fileset.remove_fileset(self.base_dir, {"bak": {"type": "dir"}})
        self.bak_path = os.path.join(self.base_dir, b"bak")
        self.success = False
        # we backup to the same backup repository at different times
        comtst.rdiff_backup_action(
            None,
            None,
            self.from1_path,
            self.bak_path,
            ("--current-time", "10000"),
            b"backup",
            (),
        )
        comtst.rdiff_backup_action(
            None,
            None,
            self.from2_path,
            self.bak_path,
            ("--current-time", "20000"),
            b"backup",
            (),
        )

    def test_action_verify(self):
        """test different ways of verifying"""
        # removing multiple increments fails without --force
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR, None, self.bak_path, None, (), b"verify", ()
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                None,
                ("--force",),  # now forcing!
                b"verify",
                ("--at", "1B"),
            ),
            0,
        )

        # corrupt the backup repository
        with open(os.path.join(self.bak_path, b"fileNew"), "w") as fd:
            fd.write("corrupt data")
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                None,
                self.bak_path,
                None,
                (),
                b"verify",
                ("--at", "now"),
            ),
            0,
        )

        # all tests were successful
        self.success = True

    def test_missing_empty_file(self):
        """A missing file must differ from a backed-up empty file."""
        path = os.path.join(self.bak_path, b"fileNew")
        self.assertEqual(os.path.getsize(path), 0)
        os.remove(path)
        self.assertEqual(
            comtst.rdiff_backup_action(
                None, None, self.bak_path, None, (), b"verify", ("--at", "now")
            ),
            consts.RET_CODE_FILE_ERR,
        )
        self.success = True

    def test_missing_last_file(self):
        """Verification must finish even if the last directory entry is missing."""
        os.remove(os.path.join(self.bak_path, b"fileUnchanged"))
        # Bound the check in case the restore cache keeps reloading siblings.
        result = subprocess.run(
            [os.fsdecode(comtst.RBBin), "verify", os.fsdecode(self.bak_path)],
            timeout=30,
        )
        self.assertEqual(result.returncode, consts.RET_CODE_FILE_ERR)
        self.success = True

    def tearDown(self):
        # we clean-up only if the test was successful
        if self.success:
            fileset.remove_fileset(self.base_dir, self.from1_struct)
            fileset.remove_fileset(self.base_dir, self.from2_struct)
            fileset.remove_fileset(self.base_dir, {"bak": {"type": "dir"}})


if __name__ == "__main__":
    unittest.main()
