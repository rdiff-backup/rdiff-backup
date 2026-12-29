"""
Test the basic backup and restore actions
"""

import glob
import os
import sys
import unittest

from rdiffbackup.singletons import consts

from testutils import commontest as comtst
from testutils import fileset

TEST_BASE_DIR, TEST_REMOTE1_DIR, TEST_REMOTE2_DIR = comtst.init_test_dirs(__file__)


class ActionBackupRestoreTest(unittest.TestCase):
    """
    Test that rdiff-backup really restores what has been backed-up
    """

    def setUp(self):
        self.base_dir = os.path.join(TEST_BASE_DIR, b"action_backup_restore")
        # Windows can't handle too long filenames, FIXME issue #782
        long_multi = 5 if sys.platform.startswith("win") else 25
        self.from1_struct = {
            "from1": {
                "contents": {
                    "fileA": {"content": "initial", "inode": "fileA"},
                    "fileB": {},
                    "dirOld": {"type": "dir"},
                    "itemX": {"type": "dir"},
                    "itemY": {"type": "file"},
                    "longdirnam" * long_multi: {"type": "dir"},
                    "longfilnam" * long_multi: {"content": "not so long content"},
                    # "somehardlink": {"inode": "fileA"},
                }
            }
        }
        self.from1_path = os.path.join(self.base_dir, b"from1")
        self.from2_struct = {
            "from2": {
                "contents": {
                    "fileA": {"content": "modified", "inode": "fileA"},
                    "fileC": {},
                    "dirNew": {"type": "dir"},
                    "itemX": {"type": "file"},
                    "itemY": {"type": "dir"},
                    "longdirnam" * long_multi: {"type": "dir"},
                    "longfilnam" * long_multi: {"content": "differently long"},
                    # "somehardlink": {"inode": "fileA"},
                }
            }
        }
        self.from2_path = os.path.join(self.base_dir, b"from2")
        if not sys.platform.startswith("win"):
            # rdiff-backup can't handle (yet) hardlinks under Windows
            self.from1_struct["from1"]["contents"]["somehardlink"] = {"inode": "fileA"}
            self.from2_struct["from2"]["contents"]["somehardlink"] = {"inode": "fileA"}
        fileset.create_fileset(self.base_dir, self.from1_struct)
        fileset.create_fileset(self.base_dir, self.from2_struct)
        fileset.remove_fileset(self.base_dir, {"bak": {"type": "dir"}})
        fileset.remove_fileset(self.base_dir, {"to1": {"type": "dir"}})
        fileset.remove_fileset(self.base_dir, {"to2": {"type": "dir"}})
        fileset.remove_fileset(self.base_dir, {"to3": {"type": "dir"}})
        fileset.create_fileset(self.base_dir, {"to4": {"type": "file"}})
        self.bak_path = os.path.join(self.base_dir, b"bak")
        self.to1_path = os.path.join(self.base_dir, b"to1")
        self.to2_path = os.path.join(self.base_dir, b"to2")
        self.to3_path = os.path.join(self.base_dir, b"to3")
        self.to4_path = os.path.join(self.base_dir, b"to4")
        self.success = False

    def test_action_backuprestore(self):
        """test the "backup" and "restore" actions"""
        # we backup twice to the same backup repository at different times
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                ("--current-time", "10000"),
                b"backup",
                (),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                None,
                self.from2_path,
                self.bak_path,
                ("--current-time", "20000"),
                b"backup",
                (),
            ),
            0,
        )

        # then we restore the increment and the last mirror to two directories
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                TEST_REMOTE2_DIR,
                self.bak_path,
                self.to1_path,
                ("--no-ssh-compression",),
                b"restore",
                ("--at", "1B"),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                self.to2_path,
                ("--remote-tempdir", self.base_dir),
                b"restore",
                (),
            ),
            0,
        )
        dir_old_inc = glob.glob(
            os.path.join(
                self.bak_path, b"rdiff-backup-data", b"increments", b"dirOld.*"
            )
        )[0]
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                dir_old_inc,
                self.to3_path,
                (),
                b"restore",
                (),
            ),
            0,
        )

        self.assertFalse(fileset.compare_paths(self.from1_path, self.to1_path))
        self.assertFalse(fileset.compare_paths(self.from2_path, self.to2_path))

        # all tests were successful
        self.success = True

    def test_action_restore_unchanged_target_uses_delta(self):
        """restoring again onto an unchanged target sends a delta"""
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                ("--current-time", "10000"),
                b"backup",
                (),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                self.to1_path,
                (),
                b"restore",
                (),
            ),
            0,
        )
        self.assertFalse(fileset.compare_paths(self.from1_path, self.to1_path))

        # restoring again onto the same, still unchanged target must send a
        # delta instead of resending every file from scratch
        output = comtst.rdiff_backup_action(
            None,
            None,
            self.bak_path,
            self.to1_path,
            ("--force", "--verbosity", "8"),
            b"restore",
            (),
            return_stdout=True,
        )
        self.assertIn(b"rsync delta", output)
        self.assertFalse(fileset.compare_paths(self.from1_path, self.to1_path))

        # all tests were successful
        self.success = True

    def test_action_restore_unchanged_target_at_time_uses_delta(self):
        """restoring an older, non-mirror increment onto a target already
        populated with a different, later version still sends a delta"""
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                ("--current-time", "10000"),
                b"backup",
                (),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                None,
                self.from2_path,
                self.bak_path,
                ("--current-time", "20000"),
                b"backup",
                (),
            ),
            0,
        )
        # populate the target with the latest (from2) mirror
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                self.to1_path,
                (),
                b"restore",
                (),
            ),
            0,
        )
        self.assertFalse(fileset.compare_paths(self.from2_path, self.to1_path))

        # restore the older (from1) increment onto that same target: the
        # restored files are still present there, just with different
        # content, so a delta must be used even though what is restored
        # is not the latest mirror
        output = comtst.rdiff_backup_action(
            None,
            None,
            self.bak_path,
            self.to1_path,
            ("--force", "--verbosity", "8"),
            b"restore",
            ("--at", "10000"),
            return_stdout=True,
        )
        self.assertIn(b"rsync delta", output)
        self.assertFalse(fileset.compare_paths(self.from1_path, self.to1_path))

        # all tests were successful
        self.success = True

    def test_action_restore_partial_selection_uses_delta(self):
        """restoring only a selected file onto an existing, differing
        target file still sends a delta for that file"""
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                ("--current-time", "10000"),
                b"backup",
                (),
            ),
            0,
        )
        # a selection pattern is split on "/" (selection.py's
        # _get_relative_index), so it must use "/" even on Windows,
        # unlike os.path.join's "\\", to be recognized as starting
        # with the base directory
        included_path = os.fsdecode(os.path.join(self.to1_path, b"fileB"))
        if os.path.altsep == "/":  # typically under Windows
            included_path = included_path.replace(os.path.sep, os.path.altsep)
        select_args = (
            "--include",
            included_path,
            "--exclude",
            "**",
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                self.to1_path,
                (),
                b"restore",
                select_args,
            ),
            0,
        )
        self.assertEqual(os.listdir(self.to1_path), [b"fileB"])

        # modify the target's file directly, independently of the backup;
        # it still exists at the same path with the same type, so
        # restoring it again must send a delta against that different
        # content, instead of a full copy
        with open(os.path.join(self.to1_path, b"fileB"), "wb") as fd:
            fd.write(b"locally modified content")
        output = comtst.rdiff_backup_action(
            None,
            None,
            self.bak_path,
            self.to1_path,
            ("--force", "--verbosity", "8"),
            b"restore",
            select_args,
            return_stdout=True,
        )
        self.assertIn(b"rsync delta", output)
        self.assertFalse(
            fileset.compare_paths(
                os.path.join(self.from1_path, b"fileB"),
                os.path.join(self.to1_path, b"fileB"),
            )
        )

        # all tests were successful
        self.success = True

    def test_action_backup_errorcases(self):
        """test the "backup" actions in error cases"""
        # we backup twice to the same backup repository at different times
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                ("--current-time", "10000"),
                b"backup",
                (),
            ),
            0,
        )
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                None,
                self.from2_path,
                self.bak_path,
                ("--current-time", "10000"),
                b"backup",
                (),
            ),
            0,
        )  # can't backup at same time
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                None,
                self.from2_path,
                self.bak_path,
                ("--current-time", "20000"),
                b"backup",
                ("--exclude", "not-in-from"),
            ),
            0,
        )  # can't match
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                None,
                self.from2_path,
                self.bak_path,
                ("--current-time", "20001"),
                b"backup",
                ("--include", "**"),
            ),
            0,
        )  # redundant inclusion

    def test_action_restore_errorcases(self):
        """test the "restore" actions in error cases"""
        # we backup twice to the same backup repository at different times
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                ("--current-time", "10000"),
                b"backup",
                (),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                None,
                self.from2_path,
                self.bak_path,
                ("--current-time", "20000"),
                b"backup",
                (),
            ),
            0,
        )

        # then we generate some error cases while restoring
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                None,
                TEST_REMOTE2_DIR,
                self.bak_path,
                self.to1_path,
                (),
                b"restore",
                ("--at", "xyz"),
            ),
            0,
        )  # bad time string
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                self.to4_path,  # can't write to file
                (),
                b"restore",
                (),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                self.to4_path,  # force write to file
                ("--force",),
                b"restore",
                (),
            ),
            0,
        )
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                None,
                TEST_REMOTE2_DIR,
                self.bak_path,
                self.to1_path,
                (),
                b"restore",
                ("--at", "1B", "--increment"),
            ),
            0,
        )  # both not allowed
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                self.to2_path,
                (),
                b"restore",
                ("--increment",),
            ),
            0,
        )  # not an increment!
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                None,
                TEST_REMOTE2_DIR,
                b"/does-not-exist",
                self.to1_path,
                (),
                b"restore",
                (),
            ),
            0,
        )  # restoring from non-existing repository
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                None,
                TEST_REMOTE2_DIR,
                self.to4_path,
                self.to1_path,
                (),
                b"restore",
                (),
            ),
            0,
        )  # restoring from non-repository directory
        # can't combine increment restore and file selection
        dir_old_inc = glob.glob(
            os.path.join(
                self.bak_path, b"rdiff-backup-data", b"increments", b"dirOld.*"
            )
        )[0]
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                dir_old_inc,
                self.to3_path,
                (),
                b"restore",
                ("--exclude-regexp", "*.forbidden"),
            ),
            0,
        )

        for source_remote, source, opts in (
            (None, os.path.join(self.bak_path, b"fileB"), ()),
            (TEST_REMOTE1_DIR, os.path.join(self.bak_path, b"fileC"), ("--at", "1B")),
            (
                TEST_REMOTE1_DIR,
                dir_old_inc.replace(b"dirOld.", b"missing."),
                ("--increment",),
            ),
        ):
            with self.subTest(source=source, opts=opts):
                self.assertEqual(
                    comtst.rdiff_backup_action(
                        source_remote, None, source, self.to3_path, (), b"restore", opts
                    ),
                    consts.RET_CODE_ERR,
                )
                self.assertFalse(os.path.lexists(self.to3_path))

        with open(self.to3_path, "wb") as target:
            target.write(b"keep")
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                os.path.join(self.bak_path, b"fileB"),
                self.to3_path,
                ("--force",),
                b"restore",
                (),
            ),
            consts.RET_CODE_ERR,
        )
        with open(self.to3_path, "rb") as target:
            self.assertEqual(target.read(), b"keep")
        os.unlink(self.to3_path)

        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                None,
                os.path.join(self.bak_path, b"fileB"),
                self.to3_path,
                (),
                b"restore",
                ("--at", "1B"),
            ),
            0,
        )
        self.assertTrue(os.path.isfile(self.to3_path))
        os.unlink(self.to3_path)

        # all tests were successful
        self.success = True

    def test_action_backuprestore_quoted(self):
        """
        test the backup and restore actions with quoted repository
        """
        # we backup using a specific chars-to-quote
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                # colon quoted for Windows compatibility
                ("--current-time", "10000", "--chars-to-quote", "A:"),
                b"backup",
                (),
            ),
            0,
        )

        # then we restore once the full repo, once a sub-path
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                TEST_REMOTE2_DIR,
                os.path.join(self.bak_path, b"itemX"),
                self.to1_path,
                (),
                b"restore",
                (),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                self.to2_path,
                (),
                b"restore",
                (),
            ),
            0,
        )

        # all tests were successful
        self.success = True

    def tearDown(self):
        # we clean-up only if the test was successful
        if self.success:
            fileset.remove_fileset(self.base_dir, self.from1_struct)
            fileset.remove_fileset(self.base_dir, self.from2_struct)
            fileset.remove_fileset(self.base_dir, {"bak": {"type": "dir"}})
            fileset.remove_fileset(self.base_dir, {"to1": {"type": "dir"}})
            fileset.remove_fileset(self.base_dir, {"to2": {"type": "dir"}})
            fileset.remove_fileset(self.base_dir, {"to3": {"type": "dir"}})
            fileset.remove_fileset(self.base_dir, {"to4": {"type": "dir"}})


class PreQuotingTest(unittest.TestCase):
    """
    Test rdiff-backup's quoting mechanisms cf. #275
    """

    def setUp(self):
        self.base_dir = os.path.join(TEST_BASE_DIR, b"pre_quoting")
        self.from1_struct = {
            "from1": {
                "contents": {  # CODE.txt pre-quoted
                    ";067;079;068;069.txt": {"content": "initial"},
                }
            }
        }
        self.from1_path = os.path.join(self.base_dir, b"from1")
        self.from2_struct = {
            "from2": {
                "contents": {  # CODE.txt pre-quoted and non-quoted
                    ";067;079;068;069.txt": {"content": "modified"},
                    "CODE.txt": {"content": "whatever"},
                }
            }
        }
        self.from2_path = os.path.join(self.base_dir, b"from2")
        fileset.create_fileset(self.base_dir, self.from1_struct)
        fileset.create_fileset(self.base_dir, self.from2_struct)
        fileset.remove_fileset(self.base_dir, {"bak": {"type": "dir"}})
        fileset.remove_fileset(self.base_dir, {"to1": {"type": "dir"}})
        fileset.remove_fileset(self.base_dir, {"to2": {"type": "dir"}})
        self.bak_path = os.path.join(self.base_dir, b"bak")
        self.to1_path = os.path.join(self.base_dir, b"to1")
        self.to2_path = os.path.join(self.base_dir, b"to2")
        self.success = False

    def test_pre_quoted_files(self):
        # we backup using a specific chars-to-quote
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                # colon quoted for Windows compatibility
                ("--current-time", "10000", "--chars-to-quote", "A-Z:"),
                b"backup",
                (),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.from2_path,
                self.bak_path,
                # colon quoted for Windows compatibility
                ("--current-time", "20000", "--chars-to-quote", "A-Z:"),
                b"backup",
                (),
            ),
            0,
        )

        # then we restore once the full repo, once a sub-path
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                TEST_REMOTE2_DIR,
                self.bak_path,
                self.to1_path,
                (),
                b"restore",
                ("--at", "10000"),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.bak_path,
                self.to2_path,
                (),
                b"restore",
                ("--at", "20000"),
            ),
            0,
        )
        # use sets to avoid issues with directory ordering
        self.assertEqual(set(os.listdir(self.to1_path)), {b";067;079;068;069.txt"})
        self.assertEqual(
            set(os.listdir(self.to2_path)), {b";067;079;068;069.txt", b"CODE.txt"}
        )
        self.success = True

    def tearDown(self):
        # we clean-up only if the test was successful
        if self.success:
            fileset.remove_fileset(self.base_dir, self.from1_struct)
            fileset.remove_fileset(self.base_dir, self.from2_struct)
            fileset.remove_fileset(self.base_dir, {"bak": {"type": "dir"}})
            fileset.remove_fileset(self.base_dir, {"to1": {"type": "dir"}})
            fileset.remove_fileset(self.base_dir, {"to2": {"type": "dir"}})


class CornerCasesTest(unittest.TestCase):
    """
    Test handling some corner cases
    """

    def test_wrong_connection(self):
        """we backup using a non existing destination location"""
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                ".",
                "doesnotexist::/some_dir",
                (),
                b"backup",
                (),
            ),
            0,
        )

    def test_backup_to_subdir(self):
        """make sure rdiff-backup spits out warning when backing up to subdir"""
        self.base_dir = os.path.join(TEST_BASE_DIR, b"action_backup_to_subdir")
        self.bak_path = comtst.re_init_subdir(self.base_dir, b"bak")
        excluded_path = os.fsdecode(self.bak_path)
        if os.path.altsep == "/":  # typically under Windows
            excluded_path = excluded_path.replace(os.path.sep, os.path.altsep)
        self.assertEqual(
            comtst.rdiff_backup_action(
                None,
                None,
                self.base_dir,
                self.bak_path,
                (),
                b"backup",
                ("--exclude", excluded_path),
            ),
            consts.RET_CODE_WARN,
        )


if __name__ == "__main__":
    unittest.main()
