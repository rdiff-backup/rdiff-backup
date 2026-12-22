"""
Test the quoting of characters in filenames
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

from testutils import commontest as comtst
from testutils import fileset

from rdiffbackup.locations.map import filenames as map_filenames
from rdiffbackup.meta import acl_posix, ea
from rdiffbackup.singletons import consts, generics, specifics

TEST_BASE_DIR, TEST_REMOTE1_DIR, TEST_REMOTE2_DIR = comtst.init_test_dirs(__file__)


class LocationMapFilenamesTest(unittest.TestCase):
    """
    Test that rdiff-backup really restores what has been backed-up with quotes
    """

    def setUp(self):
        self.base_dir = os.path.join(TEST_BASE_DIR, b"location_map_filenames")
        # Windows can't handle too long filenames, FIXME issue #782
        long_multi = 3 if sys.platform.startswith("win") else 25
        self.from1_struct = {
            "from1": {
                "contents": {
                    "fileABC": {"content": "initial"},
                    "fileXYZ": {},
                    "dirAbCXyZ": {"type": "dir"},
                    "itemX": {"type": "dir"},
                    "itemY": {"type": "file"},
                    "longDiRnAm" * long_multi: {"type": "dir"},
                    "longFiLnAm" * long_multi: {"content": "not so long content"},
                    "aaBcDeFGHi" * long_multi: {"content": "some content"},
                    # it should be aux.123 but it can't be created under Windows
                    # and isn't special under Linux
                    "aux123": {"content": "looks like DOS file"},
                    "ends_in_blank ": {"content": "looks like DOS file"},
                }
            }
        }
        self.from1_path = os.path.join(self.base_dir, b"from1")
        self.from2_struct = {
            "from2": {
                "contents": {
                    "fileABC": {"content": "modified"},
                    "fileXYZ": {},
                    "diraBcXyZ": {"type": "dir"},
                    "itemX": {"type": "file"},
                    "itemY": {"type": "dir"},
                    "longDiRnAm" * long_multi: {"type": "dir"},
                    "longFiLnAm" * long_multi: {"content": "differently long"},
                    "aaBcDeFGHi" * long_multi: {"content": "other content"},
                    # it should be aux.123 but it can't be created under Windows
                    # and isn't special under Linux
                    "aux123": {"content": "still looks like DOS file"},
                    "ends_in_blank ": {"content": "still looks like DOS file"},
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

    def test_location_map_filenames(self):
        """
        test the "backup" and "restore" actions with quoted filenames
        """
        # we backup twice to the same backup repository at different times
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                (
                    "--current-time",
                    "10000",
                    "--chars-to-quote",
                    "A-Z:",
                ),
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
                (
                    "--current-time",
                    "20000",
                    "--chars-to-quote",
                    "A-Z:",
                ),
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
                (),
                b"restore",
                ("--at", "1B"),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                None, None, self.bak_path, self.to2_path, (), b"restore", ()
            ),
            0,
        )

        self.assertFalse(fileset.compare_paths(self.from1_path, self.to1_path))
        self.assertFalse(fileset.compare_paths(self.from2_path, self.to2_path))

        # all tests were successful
        self.success = True

    def test_location_map_filenames_change_quotes(self):
        """
        test the "backup" and "restore" actions with quoted filenames
        while changing the quoted characters, which isn't supported
        """
        # we backup twice to the same backup repository at different times
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from1_path,
                self.bak_path,
                ("--current-time", "10000", "--chars-to-quote", "A-P:"),
                b"backup",
                (),
            ),
            0,
        )
        self.assertEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                TEST_REMOTE2_DIR,
                self.from2_path,
                self.bak_path,
                ("--current-time", "11000", "--chars-to-quote", "A-P:"),
                b"backup",
                (),
            ),
            0,
        )
        # we try the 2nd time to change the chars-to-quote, which fails
        self.assertNotEqual(
            comtst.rdiff_backup_action(
                TEST_REMOTE1_DIR,
                None,
                self.from2_path,
                self.bak_path,
                ("--current-time", "15000", "--chars-to-quote", "H-Z:"),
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
                (
                    "--current-time",
                    "20000",
                    "--chars-to-quote",
                    "H-Z:",
                    "--force",
                ),
                b"backup",
                (),
            ),
            0,
        )

        # then we restore the last mirror to a directory without issue
        self.assertEqual(
            comtst.rdiff_backup_action(
                None, None, self.bak_path, self.to2_path, (), b"restore", ()
            ),
            0,
        )
        self.assertFalse(fileset.compare_paths(self.from2_path, self.to2_path))

        # then we run a --force regress
        self.assertEqual(
            comtst.rdiff_backup_action(
                None, None, self.bak_path, None, ("--force",), b"regress", ()
            ),
            0,
        )

        # then we restore the last mirror to a directory without issue
        self.assertEqual(
            comtst.rdiff_backup_action(
                None, None, self.bak_path, self.to1_path, (), b"restore", ()
            ),
            0,
        )
        self.assertFalse(fileset.compare_paths(self.from1_path, self.to1_path))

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


class LocationMapFilenamesUnitTest(unittest.TestCase):
    """
    Test specific aspects of locations.map.filenames to increase coverage
    """

    def test_location_map_filenames_dos_quotes(self):
        """
        Check that DOS filenames are properly quoted
        """
        generics.set("escape_dos_devices", True)
        generics.set("escape_trailing_spaces", True)

        chars_to_quote = b"A-Z"
        regexp, unregexp = map_filenames.get_quoting_regexps(
            chars_to_quote, consts.QUOTING_CHAR
        )
        generics.set("chars_to_quote", chars_to_quote)
        generics.set("chars_to_quote_regexp", regexp)
        generics.set("chars_to_quote_unregexp", unregexp)

        self.assertEqual(map_filenames.quote(b"aux.123"), b";097ux.123")
        self.assertEqual(map_filenames.quote(b"ends in space "), b"ends in space;032")

        comtst.reset_connections()

    def test_location_map_filenames_metadata_path(self):
        """
        Check that EAs and ACLs are read from the quoted file on disk
        """
        regexp, unregexp = map_filenames.get_quoting_regexps(b":", consts.QUOTING_CHAR)
        read_paths = []

        with tempfile.TemporaryDirectory() as tmp_dir:
            base = os.fsencode(tmp_dir)
            quoted_path = os.path.join(base, b"a;058b")
            with open(quoted_path, "w"):
                pass
            with (
                mock.patch.multiple(
                    generics,
                    chars_to_quote_regexp=regexp,
                    chars_to_quote_unregexp=unregexp,
                    escape_dos_devices=False,
                    escape_trailing_spaces=False,
                ),
                mock.patch.multiple(specifics, eas_conn=True, acls_conn=True),
                mock.patch.object(
                    ea, "get_meta", side_effect=lambda rp: read_paths.append(rp.path)
                ),
                mock.patch.object(
                    acl_posix,
                    "get_meta",
                    side_effect=lambda rp: read_paths.append(rp.path),
                ),
            ):
                map_filenames.QuotedRPath(specifics.local_connection, base, (b"a:b",))

        # on Windows the separators of both paths differ
        self.assertEqual(
            [os.path.normpath(path) for path in read_paths],
            [os.path.normpath(quoted_path)] * 2,
        )


if __name__ == "__main__":
    unittest.main()
