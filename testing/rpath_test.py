"""
Tests of Remote paths
"""

import errno
import os
import pytest
import sys
import time
import unittest
import unittest.mock

from testutils import commontest as comtst
from testutils import fileset

from rdiff_backup import rpath
from rdiffbackup.singletons import consts, generics, specifics
from rdiffbackup.utils import pickle

TEST_BASE_DIR, _, _ = comtst.init_test_dirs(__file__)


class RPathTest(unittest.TestCase):
    out_dir = os.path.join(TEST_BASE_DIR, b"output")
    lc = specifics.local_connection
    mainprefix = comtst.old_test_dir
    prefix = os.path.join(mainprefix, b"various_file_types")
    write_dir = comtst.re_init_subdir(TEST_BASE_DIR, b"rpathtests")
    rp_prefix = rpath.RPath(lc, prefix, ())


class RORPStateTest(RPathTest):
    """Test Pickling of RORPaths"""

    @pytest.mark.oldtestfiles
    def testPickle(self):
        rorp = rpath.RPath(self.lc, self.prefix, ("regular_file",)).getRORPath()
        rorp.file = sys.stdin  # try to confuse pickler
        self.assertTrue(rorp.isreg())
        rorp2 = pickle.loads(pickle.dumps(rorp, consts.PICKLE_PROTOCOL))
        self.assertTrue(rorp2.isreg())
        self.assertEqual(rorp2.data, rorp.data)
        self.assertEqual(rorp2.index, rorp.index)


class RORPEquality(RPathTest):
    """Test comparison of rorpaths with owner names unknown on one side"""

    def setUp(self):
        out_rp = rpath.RPath(self.lc, self.out_dir)
        comtst.re_init_rpath_dir(out_rp)
        # a mirror file read from the file system, e.g. when metadata is missing
        self.mirror_rp = out_rp.append("rorp_equality")
        self.mirror_rp.write_string("some content")
        # the mirror side can't resolve the names, like a host without LDAP
        self.mirror_rp.data["uname"] = None
        self.mirror_rp.data["gname"] = None

    def _get_source_rorp(self, **changes):
        """Return a rorpath as sent by the source, with resolved names"""
        data = self.mirror_rp.data.copy()
        data["uname"] = "someone@ldap.example.com"
        data["gname"] = "somegroup@ldap.example.com"
        data.update(changes)
        return rpath.RORPath(self.mirror_rp.index, data)

    def test_unresolved_name(self):
        """Test names unknown on one side are ignored, whichever side"""
        src_rorp = self._get_source_rorp()
        testpairs = [
            (src_rorp, self.mirror_rp),
            (src_rorp, self.mirror_rp.getRORPath()),
        ]
        for a, b in testpairs:
            self.assertTrue(a == b)
            self.assertTrue(b == a)
            self.assertFalse(a != b)
            self.assertFalse(b != a)
        # the legacy string "None" (stored by 0.12.x) counts as unresolved too
        self.mirror_rp.data["uname"] = "None"
        self.mirror_rp.data["gname"] = "None"
        self.assertTrue(src_rorp == self.mirror_rp)
        self.assertTrue(self.mirror_rp == src_rorp)

    def test_resolved_names(self):
        """Test names known on both sides are compared"""
        self.mirror_rp.data["uname"] = "root"
        self.mirror_rp.data["gname"] = "root"
        src_rorp = self._get_source_rorp()
        self.assertFalse(src_rorp == self.mirror_rp)
        self.assertFalse(self.mirror_rp == src_rorp)
        src_rorp = self._get_source_rorp(uname="root", gname="root")
        self.assertTrue(src_rorp == self.mirror_rp)
        self.assertTrue(self.mirror_rp == src_rorp)

    def test_other_attribs(self):
        """Test ignoring names doesn't hide other differences"""
        other_uid = self.mirror_rp.getuidgid()[0] + 1
        other_perms = 0o640 if self.mirror_rp.getperms() == 0o600 else 0o600
        testpairs = [
            (self._get_source_rorp(mtime=12345), self.mirror_rp),
            (self._get_source_rorp(size=1), self.mirror_rp),
            (self._get_source_rorp(uid=other_uid), self.mirror_rp),
            (self._get_source_rorp(perms=other_perms), self.mirror_rp),
        ]
        for a, b in testpairs:
            self.assertFalse(a == b)
            self.assertFalse(b == a)

    def test_compare_device(self):
        """Test a hard-linked file's device number can be ignored, not its inode"""
        self.mirror_rp.data["nlink"] = 2
        other_device = self._get_source_rorp(devloc=self.mirror_rp.getdevloc() + 1)
        other_inode = self._get_source_rorp(
            devloc=self.mirror_rp.getdevloc() + 1, inode=self.mirror_rp.getinode() + 1
        )
        self.assertFalse(other_device == self.mirror_rp)
        with unittest.mock.patch.object(generics, "compare_device", False):
            self.assertTrue(other_device == self.mirror_rp)
            self.assertTrue(self.mirror_rp == other_device)
            self.assertFalse(other_inode == self.mirror_rp)
            self.assertFalse(self.mirror_rp == other_inode)


@pytest.mark.oldtestfiles
class CheckTypes(RPathTest):
    """Check to see if file types are identified correctly"""

    def testExist(self):
        """Can tell if files exist"""
        self.assertTrue(rpath.RPath(self.lc, self.prefix, ()).lstat())
        self.assertFalse(rpath.RPath(self.lc, "asuthasetuouo", ()).lstat())

    def testDir(self):
        """Directories identified correctly"""
        self.assertTrue(rpath.RPath(self.lc, self.prefix, ()).isdir())
        self.assertFalse(rpath.RPath(self.lc, self.prefix, ("regular_file",)).isdir())

    def testSym(self):
        """Symbolic links identified"""
        self.assertTrue(rpath.RPath(self.lc, self.prefix, ("symbolic_link",)).issym())
        self.assertFalse(rpath.RPath(self.lc, self.prefix, ()).issym())

    def testReg(self):
        """Regular files identified"""
        self.assertTrue(rpath.RPath(self.lc, self.prefix, ("regular_file",)).isreg())
        self.assertFalse(rpath.RPath(self.lc, self.prefix, ("symbolic_link",)).isreg())

    @unittest.skipIf(sys.platform.startswith("win"), "Fifo don't exist under Windows")
    def testFifo(self):
        """Fifo's identified"""
        self.assertTrue(rpath.RPath(self.lc, self.prefix, ("fifo",)).isfifo())
        self.assertFalse(rpath.RPath(self.lc, self.prefix, ()).isfifo())

    @unittest.skipUnless(
        os.path.exists("/dev/null") or os.path.exists("/dev/zero"),
        "Test requires /dev/null or /dev/zero",
    )
    def testCharDev(self):
        """Char special files identified"""
        if os.path.exists("/dev/null"):
            self.assertTrue(rpath.RPath(self.lc, "/dev/null", ()).ischardev())
        else:  # then /dev/zero must exist
            self.assertTrue(rpath.RPath(self.lc, "/dev/zero", ()).ischardev())
        self.assertFalse(
            rpath.RPath(self.lc, self.prefix, ("regular_file",)).ischardev()
        )

    @unittest.skipUnless(
        os.path.exists("/dev/sda") or os.path.exists("/dev/nvme0n1"),
        "Test requires either /dev/sda or /dev/nvme0n1",
    )
    def testBlockDev(self):
        """Block special files identified"""
        # Introducing a new dependency just for a few tests doesn't sound
        # reasonable, especially as it doesn't solve minor/major questions
        # somediskdev = os.path.realpath(psutil.disk_partitions()[0].device)
        # We assume that anybody must have a hard drive, SSD or NVMe
        if os.path.exists("/dev/sda"):
            self.assertTrue(rpath.RPath(self.lc, "/dev/sda", ()).isblkdev())
        else:
            self.assertTrue(rpath.RPath(self.lc, "/dev/nvme0n1", ()).isblkdev())
        self.assertFalse(
            rpath.RPath(self.lc, self.prefix, ("regular_file",)).isblkdev()
        )


@unittest.skipIf(sys.platform.startswith("win"), "Windows doesn't handle well rights")
@pytest.mark.oldtestfiles
class CheckPerms(RPathTest):
    """Check to see if permissions are reported and set accurately"""

    def testExecReport(self):
        """Check permissions for executable files"""
        self.assertEqual(self.rp_prefix.append("executable").getperms(), 0o755)
        self.assertEqual(self.rp_prefix.append("executable2").getperms(), 0o700)

    def testhighbits(self):
        """Test reporting of highbit permissions"""
        p = rpath.RPath(
            self.lc, os.path.join(self.mainprefix, b"rpath2", b"foobar")
        ).getperms()
        self.assertEqual(p, 0o4100)

    def testOrdinaryReport(self):
        """Ordinary file permissions..."""
        self.assertEqual(self.rp_prefix.append("regular_file").getperms(), 0o644)
        self.assertEqual(
            self.rp_prefix.append("two_hardlinked_files1").getperms(), 0o640
        )

    def testChmod(self):
        """Test changing file permission"""
        rp = self.rp_prefix.append("changeable_permission")
        rp.chmod(0o700)
        self.assertEqual(rp.getperms(), 0o700)
        rp.chmod(0o644)
        self.assertEqual(rp.getperms(), 0o644)

    def testExceptions(self):
        """What happens when file absent"""
        self.assertRaises(
            Exception, rpath.RPath(self.lc, self.prefix, ("aoeunto",)).getperms()
        )


@pytest.mark.oldtestfiles
class CheckTimes(RPathTest):
    """Check to see if times are reported and set accurately"""

    def testSet(self):
        """Check to see if times set properly"""
        rp = rpath.RPath(self.lc, self.prefix, ("timetest.foo",))
        rp.touch()
        rp.settime(10000, 20000)
        rp.setdata()
        self.assertEqual(rp.getatime(), 10000)
        self.assertEqual(rp.getmtime(), 20000)
        rp.delete()

    @unittest.skipIf(
        sys.platform.startswith("win"), "Windows doesn't handle ctime correctly"
    )
    def testCtime(self):
        """Check to see if ctime read, compared"""
        rp = rpath.RPath(self.lc, self.prefix, ("ctimetest.1",))
        rp2 = rpath.RPath(self.lc, self.prefix, ("ctimetest.2",))
        rp.touch()
        rp.chmod(0o700)
        rpath.copy_with_attribs(rp, rp2)
        self.assertTrue(rpath._cmp_file_attribs(rp, rp2))

        time.sleep(1)
        rp2.chmod(0o755)
        rp2.chmod(0o700)
        rp2.setdata()
        self.assertGreater(rp2.getctime(), rp.getctime())
        self.assertFalse(rpath._cmp_file_attribs(rp, rp2))
        rp.delete()
        rp2.delete()


class CheckDir(RPathTest):
    """Check directory related functions"""

    def testCreation(self):
        """Test directory creation and deletion"""
        d = rpath.RPath(self.lc, self.write_dir, ("tempdir",))
        self.assertFalse(d.lstat())
        d.mkdir()
        self.assertTrue(d.isdir())
        d.rmdir()
        self.assertFalse(d.lstat())

    def testExceptions(self):
        """Should raise os.errors when no files"""
        d = rpath.RPath(self.lc, self.write_dir, ("suthosutho",))
        self.assertRaises(os.error, d.rmdir)
        d.mkdir()
        self.assertRaises(os.error, d.mkdir)
        d.rmdir()

    @pytest.mark.oldtestfiles
    def testListdir(self):
        """Checking dir listings"""
        dirlist = rpath.RPath(self.lc, self.mainprefix, ("sampledir",)).listdir()
        dirlist.sort()
        self.assertEqual(dirlist, [b"1", b"2", b"3", b"4"])


@unittest.skipIf(sys.platform.startswith("win"), "Symlinks not supported under Windows")
class CheckSyms(RPathTest):
    """Check symlinking and reading"""

    @pytest.mark.oldtestfiles
    def testRead(self):
        """symlink read"""
        self.assertEqual(
            rpath.RPath(self.lc, self.prefix, ("symbolic_link",)).readlink(),
            b"regular_file",
        )

    def testMake(self):
        """Creating symlink"""
        link = rpath.RPath(self.lc, self.write_dir, ("symlink",))
        self.assertFalse(link.lstat())
        link.symlink("abcdefg")
        self.assertTrue(link.issym())
        self.assertEqual(link.readlink(), b"abcdefg")
        link.delete()


@unittest.skipIf(sys.platform.startswith("win"), "Sockets don't exist under Windows")
class CheckSockets(RPathTest):
    """Check reading and making sockets"""

    def testMake(self):
        """Create socket, then read it"""
        sock = rpath.RPath(self.lc, self.write_dir, ("socket",))
        self.assertFalse(sock.lstat())
        sock.mksock()
        self.assertTrue(sock.issock())
        sock.delete()

    def testLongSock(self):
        """Test making a socket with a long name.
        It shouldn't be an issue anymore on modern systems"""
        sock = rpath.RPath(
            self.lc,
            self.write_dir,
            (
                "socketaoeusthaoeaoeutnhaonseuhtansoeuthasoneuthasoeutnhasonuthaoensuhtasoneuhtsanouhonetuhasoneuthsaoenaonsetuaosenuhtaoensuhaoeu",
            ),
        )
        self.assertFalse(sock.lstat())
        sock.mksock()
        sock.setdata()
        self.assertTrue(sock.lstat())
        sock.delete()


class TouchDelete(RPathTest):
    """Check touching and deletion of files"""

    def testTouch(self):
        """Creation of 0 length files"""
        t = rpath.RPath(self.lc, self.write_dir, ("testtouch",))
        self.assertFalse(t.lstat())
        t.touch()
        self.assertTrue(t.lstat())
        t.delete()

    def testDelete(self):
        """Deletion of files"""
        d = rpath.RPath(self.lc, self.write_dir, ("testdelete",))
        d.touch()
        self.assertTrue(d.lstat())
        d.delete()
        self.assertFalse(d.lstat())


class MiscFileInfo(RPathTest):
    """Check Miscellaneous file information"""

    @pytest.mark.oldtestfiles
    def testFileLength(self):
        """File length = getsize()"""
        self.assertEqual(
            rpath.RPath(self.lc, self.prefix, ("regular_file",)).getsize(), 75650
        )


class FilenameOps(RPathTest):
    """Check filename operations"""

    normdict = {
        b"/": b"/",
        b".": b".",
        b"/a/b": b"/a/b",
        b"a/b": b"a/b",
        b"a//b": b"a/b",
        b"a////b//c": b"a/b/c",
        b"..": b"..",
        b"a/": b"a",
        b"/a//b///": b"/a/b",
        b"//host/share": b"//host/share",
        b"//host//share/": b"//host/share",
    }
    if not sys.platform.startswith("win"):  # Windows doesn't like double slashes
        normdict[b"//"] = b"/"
    dirsplitdict = {
        b"/": (b"", b""),
        b"/a": (b"", b"a"),
        b"/a/b": (b"/a", b"b"),
        b".": (b".", b"."),
        b"b/c": (b"b", b"c"),
        b"a": (b".", b"a"),
        b"//host/share": (b"//host", b"share"),
    }

    def testNormalize(self):
        """rpath.normalize() dictionary test"""
        for before, after in list(self.normdict.items()):
            self.assertEqual(rpath.RPath(self.lc, before, ()).normalize().path, after)

    def testDirsplit(self):
        """Test splitting of various directories"""
        for full, split in list(self.dirsplitdict.items()):
            result = rpath.RPath(self.lc, full, ()).dirsplit()
            self.assertEqual(result, split)

    @unittest.skipUnless(
        (os.path.exists("/dev/sda") or os.path.exists("/dev/nvme0n1"))
        and (os.path.exists("/dev/null") or os.path.exists("/dev/zero")),
        "Test requires either /dev/sda or /dev/nvme0n1, and /dev/null or /dev/zero",
    )
    def testGetnums(self):
        """Test getting file numbers"""

        def check_devnums(devname, devtype):
            """Helper function to compare device type and minor/major numbers"""
            if os.path.exists(devname):
                devnums = rpath.RPath(self.lc, devname, ()).getdevnums()
                rdev = os.stat(devname).st_rdev
                self.assertEqual(devnums, (devtype, os.major(rdev), os.minor(rdev)))
                return True
            else:
                return False

        if not check_devnums(b"/dev/sda", "b"):
            check_devnums(b"/dev/nvme0n1", "b")
        if not check_devnums(b"/dev/null", "c"):
            check_devnums(b"/dev/zero", "c")


class FileIO(RPathTest):
    """Test file input and output"""

    @pytest.mark.oldtestfiles
    def testRead(self):
        """File reading"""
        with rpath.RPath(self.lc, self.prefix, ("executable",)).open("r") as fp:
            self.assertEqual(fp.read(6), "#!/bin")

    @pytest.mark.oldtestfiles
    def testWrite(self):
        """File writing"""
        rp = rpath.RPath(self.lc, self.mainprefix, ("testfile",))
        with rp.open("w") as fp:
            fp.write("hello")
        with rp.open("r") as fp_input:
            self.assertEqual(fp_input.read(), "hello")
        rp.delete()

    def testGzipWrite(self):
        """Test writing of gzipped files"""
        try:
            os.mkdir(self.out_dir)
        except OSError:
            pass
        file_nogz = os.path.join(self.out_dir, b"file")
        file_gz = file_nogz + b".gz"
        rp_gz = rpath.RPath(self.lc, file_gz)
        rp_nogz = rpath.RPath(self.lc, file_nogz)
        if rp_nogz.lstat():
            rp_nogz.delete()
        s = b"Hello, world!"

        with rp_gz.open("wb", compress=1) as fp_out:
            fp_out.write(s)
        if sys.platform.startswith("win"):
            self.assertEqual(
                comtst.os_system((b"7z", b"x", b"-o%s" % self.out_dir, file_gz)), 0
            )
            comtst.os_system((b"cmd", b"/c", b"del", file_gz))
        else:
            self.assertEqual(comtst.os_system((b"gunzip", file_gz)), 0)
        with rp_nogz.open("rb") as fp_in:
            self.assertEqual(fp_in.read(), s)

    def testGzipRead(self):
        """Test reading of gzipped files"""
        try:
            os.mkdir(self.out_dir)
        except OSError:
            pass
        file_nogz = os.path.join(self.out_dir, b"file")
        file_gz = file_nogz + b".gz"
        rp_gz = rpath.RPath(self.lc, file_gz)
        if rp_gz.lstat():
            rp_gz.delete()
        rp_nogz = rpath.RPath(self.lc, file_nogz)
        s = "Hello, world!"

        with rp_nogz.open("w") as fp_out:
            fp_out.write(s)
        rp_nogz.setdata()
        self.assertTrue(rp_nogz.lstat())

        if sys.platform.startswith("win"):
            self.assertEqual(
                comtst.os_system(
                    (b"7z", b"a", b"-tgzip", b"-sdel", file_gz, file_nogz)
                ),
                0,
            )
        else:
            self.assertEqual(comtst.os_system((b"gzip", file_nogz)), 0)
        rp_nogz.setdata()
        rp_gz.setdata()
        self.assertFalse(rp_nogz.lstat())
        self.assertTrue(rp_gz.lstat())
        with rp_gz.open("r", compress=1) as fp_in:
            read_s = fp_in.read().decode()  # zip is always binary hence bytes
            self.assertEqual(read_s, s)


class FileBasis(RPathTest):

    def setUp(self):
        self.hl1 = rpath.RPath(self.lc, self.prefix, ("two_hardlinked_files1",))
        self.hl2 = rpath.RPath(self.lc, self.prefix, ("two_hardlinked_files2",))
        self.sl = rpath.RPath(self.lc, self.prefix, ("symbolic_link",))
        self.dir = rpath.RPath(self.lc, self.prefix, ())
        self.fifo = rpath.RPath(self.lc, self.prefix, ("fifo",))
        self.rf = rpath.RPath(self.lc, self.prefix, ("regular_file",))
        self.dest = rpath.RPath(self.lc, self.mainprefix, ("dest",))
        if self.dest.lstat():
            self.dest.delete()
        self.assertFalse(self.dest.lstat())


@pytest.mark.oldtestfiles
class FileCopying(FileBasis):
    """Test file copying and comparison"""

    def testComp(self):
        """Test comparisons involving regular files"""
        self.assertTrue(rpath.cmp(self.hl1, self.hl2))
        self.assertFalse(rpath.cmp(self.rf, self.hl1))
        self.assertFalse(rpath.cmp(self.dir, self.rf))

    @unittest.skipIf(
        sys.platform.startswith("win"), "Symlinks not supported under Windows"
    )
    def testCompMisc(self):
        """Test miscellaneous comparisons"""
        self.assertTrue(rpath.cmp(self.dir, rpath.RPath(self.lc, self.mainprefix, ())))
        self.dest.symlink("regular_file")
        self.assertTrue(rpath.cmp(self.sl, self.dest))
        self.dest.delete()
        self.assertFalse(rpath.cmp(self.sl, self.fifo))
        self.assertFalse(rpath.cmp(self.dir, self.sl))

    def testDirSizeComp(self):
        """Make sure directories can be equal,
        even if they are of different sizes"""
        base_path = os.path.join(TEST_BASE_DIR, b"dircomptest")
        struct = {
            "1": {"type": "directory"},
            "2": {"contents": {"{}": {"range": 500}}},
        }
        fileset.create_fileset(
            base_path, struct, recurse={"atime": 12345, "mtime": 12345}
        )
        short_dir = rpath.RPath(
            specifics.local_connection, os.path.join(base_path, b"1")
        )
        long_dir = rpath.RPath(
            specifics.local_connection, os.path.join(base_path, b"2")
        )
        # Can guarantee below by adding files to long_dir
        self.assertGreater(long_dir.getsize(), short_dir.getsize())
        self.assertEqual(short_dir, long_dir)
        fileset.remove_fileset(base_path, struct)

    def testCopy(self):
        """Test copy of various files"""
        if sys.platform.startswith("win"):
            comp_list = [self.rf, self.dir]
        else:
            comp_list = [self.sl, self.rf, self.fifo, self.dir]
        for rp in comp_list:
            rpath.copy(rp, self.dest)
            self.assertTrue(self.dest.lstat())
            self.assertTrue(rpath.cmp(rp, self.dest))
            self.assertTrue(rpath.cmp(self.dest, rp))
            self.dest.delete()

    @unittest.mock.patch("os.rename", side_effect=OSError(errno.EXDEV, "strerror"))
    @unittest.skipIf(
        sys.platform.startswith("win"), "Symlinks And Fifo not supported under Windows"
    )
    def testRenameCrossDeviceLink(self, mock_rename):
        # Create fifo
        fifo = rpath.RPath(self.lc, self.mainprefix, ("fifo",))
        if fifo.lstat():
            fifo.delete()
        os.mkfifo(fifo)
        fifo.setdata()
        # Create symlink
        sl = rpath.RPath(self.lc, self.mainprefix, ("symbolic_link",))
        if sl.lstat():
            sl.delete()
        os.symlink(self.rf, sl)
        sl.setdata()
        # Test rename with EXDEV error.
        for rp in [fifo, sl]:
            prev_data = rp.lstat()
            rpath.rename(rp, self.dest)
            self.assertEqual(prev_data, self.dest.lstat())
            self.dest.delete()

    def testRenameHardlinks(self):
        """Test renaming hardlinks on top of each other"""
        out_rp = rpath.RPath(self.lc, self.out_dir)
        comtst.re_init_rpath_dir(out_rp)
        rp1 = out_rp.append("file1")
        rp2 = out_rp.append("file2")
        rp1.touch()
        rpath.rename(rp1, rp2)
        self.assertFalse(rp1.lstat())
        self.assertTrue(rp2.lstat())
        rp1.hardlink(rp2)
        self.assertTrue(rp1.lstat())
        rpath.rename(rp1, rp2)
        self.assertFalse(rp1.lstat())
        self.assertTrue(rp2.lstat())

    def testRenameInexistent(self):
        """Test renaming inexistent file"""
        out_rp = rpath.RPath(self.lc, self.out_dir)
        comtst.re_init_rpath_dir(out_rp)
        rp1 = out_rp.append("file1")
        rp2 = out_rp.append("file2")
        rp2.touch()
        self.assertTrue(rp2.lstat())
        rpath.rename(rp1, rp2)
        self.assertFalse(rp2.lstat())


@pytest.mark.oldtestfiles
class FileAttributes(FileBasis):
    """Test file attribute operations"""

    def setUp(self):
        super().setUp()
        self.noperms = rpath.RPath(self.lc, self.mainprefix, ("noperms",))
        self.nowrite = rpath.RPath(self.lc, self.mainprefix, ("nowrite",))
        self.exec1 = rpath.RPath(self.lc, self.prefix, ("executable",))
        self.exec2 = rpath.RPath(self.lc, self.prefix, ("executable2",))
        self.test = rpath.RPath(self.lc, self.prefix, ("test",))
        self.nothing = rpath.RPath(self.lc, self.prefix, ("aoeunthoenuouo",))
        self.sym = rpath.RPath(self.lc, self.prefix, ("symbolic_link",))

    def testComp(self):
        """Test attribute comparison success"""
        testpairs = [(self.hl1, self.hl2)]
        for a, b in testpairs:
            self.assertTrue(a.equal_loose(b))
            self.assertTrue(b.equal_loose(a))

    def testCompFail(self):
        """Test attribute comparison failures"""
        testpairs = [
            (self.nowrite, self.noperms),
            (self.exec1, self.exec2),
            (self.rf, self.hl1),
        ]
        for a, b in testpairs:
            self.assertFalse(a.equal_loose(b))
            self.assertFalse(b.equal_loose(a))

    def testCheckRaise(self):
        """Should raise exception when file missing"""
        self.assertRaises(
            rpath.RPathException, rpath._check_for_files, self.nothing, self.hl1
        )
        self.assertRaises(
            rpath.RPathException, rpath._check_for_files, self.hl1, self.nothing
        )

    def testCopyAttribs(self):
        """Test copying attributes"""
        t = rpath.RPath(self.lc, self.write_dir, ("testattribs",))
        if t.lstat():
            t.delete()
        for rp in [
            self.noperms,
            self.nowrite,
            self.rf,
            self.exec1,
            self.exec2,
            self.hl1,
            self.dir,
        ]:
            rpath.copy(rp, t)
            rpath.copy_attribs(rp, t)
            self.assertTrue(t.equal_loose(rp))
            t.delete()

    def testCopyWithAttribs(self):
        """Test copying with attribs (bug found earlier)"""
        out = rpath.RPath(self.lc, self.write_dir, ("out",))
        if out.lstat():
            out.delete()
        copy_list = [
            self.noperms,
            self.nowrite,
            self.rf,
            self.exec1,
            self.exec2,
            self.hl1,
            self.dir,
        ]
        if not sys.platform.startswith("win"):  # symlinks not supported under Windows
            copy_list.append(self.sym)
        for rp in copy_list:
            rpath.copy_with_attribs(rp, out)
            self.assertTrue(rpath.cmp(rp, out))
            self.assertTrue(rp.equal_loose(out))
            out.delete()

    def testCopyRaise(self):
        """Should raise exception for non-existent files"""
        self.assertRaises(AssertionError, rpath.copy_attribs, self.hl1, self.nothing)
        self.assertRaises(
            AssertionError, rpath.copy_attribs, self.nothing, self.nowrite
        )


class CheckPath(unittest.TestCase):
    """Check to make sure paths generated properly"""

    out_dir = os.path.join(TEST_BASE_DIR, b"output")

    def testpath(self):
        """Test root paths"""
        root = rpath.RPath(specifics.local_connection, "/")
        self.assertEqual(root.path, b"/")
        bin = root.append("bin")
        self.assertEqual(bin.path, b"/bin")
        bin2 = rpath.RPath(specifics.local_connection, "/bin")
        self.assertEqual(bin2.path, b"/bin")


class Gzip(RPathTest):
    """Test the gzip related functions/classes"""

    def test_maybe_gzip(self):
        """Test MaybeGzip"""
        dirrp = rpath.RPath(self.lc, self.out_dir)
        comtst.re_init_rpath_dir(dirrp)

        base_rp = dirrp.append("foo")
        fileobj = rpath.MaybeGzip(base_rp)
        fileobj.close()
        base_rp.setdata()
        self.assertTrue(base_rp.isreg())
        self.assertEqual(base_rp.getsize(), 0)
        base_rp.delete()

        base_gz = dirrp.append("foo.gz")
        self.assertFalse(base_gz.lstat())
        fileobj = rpath.MaybeGzip(base_rp)
        fileobj.write(b"lala")
        fileobj.close()
        base_rp.setdata()
        base_gz.setdata()
        self.assertFalse(base_rp.lstat())
        self.assertTrue(base_gz.isreg())
        data = base_gz.get_bytes(compressed=1)
        self.assertEqual(data, b"lala")


if __name__ == "__main__":
    unittest.main()
