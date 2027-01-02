"""
Test the verify action
"""

import os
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

    def test_readonly_actions_warn_on_interrupted_backup(self):
        """Read-only actions must report a failed backup without changing it."""
        commands = (
            (b"list", ("increments",)),
            (b"list", ("increments", "--size")),
            (b"list", ("files",)),
            (b"verify", ()),
        )
        for action, options in commands:
            with self.subTest(action=action, options=options, interrupted=False):
                self.assertEqual(
                    comtst.rdiff_backup_action(
                        None, None, self.bak_path, None, (), action, options
                    ),
                    consts.RET_CODE_OK,
                )

        data_dir = os.path.join(self.bak_path, b"rdiff-backup-data")
        # Recreate the previous session's mirror marker, as would be left
        # alongside the new one if a backup were interrupted.
        previous = next(
            name
            for name in os.listdir(data_dir)
            if name.startswith(b"increments.") and name.endswith(b".dir")
        )
        marker = previous.replace(b"increments.", b"current_mirror.", 1)
        marker = marker[:-4] + b".data"
        with open(os.path.join(data_dir, marker), "xb"):
            pass

        def snapshot():
            contents = {}
            for root, _, files in os.walk(self.bak_path):
                for filename in files:
                    path = os.path.join(root, filename)
                    with open(path, "rb") as fd:
                        contents[path] = fd.read()
            return contents

        before = snapshot()
        for remote in (None, TEST_REMOTE1_DIR):
            for action, options in commands:
                with self.subTest(action=action, options=options, remote=remote):
                    self.assertEqual(
                        comtst.rdiff_backup_action(
                            remote, None, self.bak_path, None, (), action, options
                        ),
                        consts.RET_CODE_WARN,
                    )
        # Compare operates on a read-only repository as well. Test both
        # local and remote repositories, preserving existing comparison bits.
        for remote in (None, TEST_REMOTE1_DIR):
            with self.subTest(action="compare", remote=remote):
                self.assertTrue(
                    comtst.rdiff_backup_action(
                        None,
                        remote,
                        self.from2_path,
                        self.bak_path,
                        (),
                        b"compare",
                        ("--method", "hash"),
                    )
                    & consts.RET_CODE_WARN
                )
        self.assertEqual(snapshot(), before)
        self.success = True

    def tearDown(self):
        # we clean-up only if the test was successful
        if self.success:
            fileset.remove_fileset(self.base_dir, self.from1_struct)
            fileset.remove_fileset(self.base_dir, self.from2_struct)
            fileset.remove_fileset(self.base_dir, {"bak": {"type": "dir"}})


if __name__ == "__main__":
    unittest.main()
