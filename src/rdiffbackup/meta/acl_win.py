# Copyright 2008 Fred Gansevles <fred@betterbe.com>
#
# This file is part of rdiff-backup.
#
# rdiff-backup is free software; you can redistribute it and/or modify
# under the terms of the GNU General Public License as published by the
# Free Software Foundation; either version 2 of the License, or (at your
# option) any later version.
#
# rdiff-backup is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with rdiff-backup; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA
# 02110-1301, USA

import os

from rdiff_backup import C, rorpiter
from rdiffbackup import meta
from rdiffbackup.singletons import generics, log, specifics
from rdiffbackup.utils import convert

try:
    from win32security import (
        AdjustTokenPrivileges,
        ConvertSecurityDescriptorToStringSecurityDescriptor,
        ConvertStringSecurityDescriptorToSecurityDescriptor,
        DACL_SECURITY_INFORMATION,
        GetNamedSecurityInfo,
        GetTokenInformation,
        GROUP_SECURITY_INFORMATION,
        INHERIT_ONLY_ACE,
        LookupPrivilegeValue,
        OpenProcessToken,
        OWNER_SECURITY_INFORMATION,
        SACL_SECURITY_INFORMATION,
        SDDL_REVISION_1,
        SE_BACKUP_NAME,
        SE_DACL_PROTECTED,
        SE_FILE_OBJECT,
        SE_PRIVILEGE_ENABLED,
        SE_RESTORE_NAME,
        SE_SECURITY_NAME,
        SetNamedSecurityInfo,
        TOKEN_ADJUST_PRIVILEGES,
        TokenPrivileges,
        TOKEN_QUERY,
    )
    import pywintypes
except ImportError:
    GROUP_SECURITY_INFORMATION = 0
    OWNER_SECURITY_INFORMATION = 0
    DACL_SECURITY_INFORMATION = 0

    pywintypes = None


class ACL:
    flags = (
        GROUP_SECURITY_INFORMATION
        | OWNER_SECURITY_INFORMATION
        | DACL_SECURITY_INFORMATION
    )

    def __init__(self, index=()):
        self.__acl = b""
        self.index = index

    def __eq__(self, other):
        """Equal if Windows ACLs are equal"""
        assert isinstance(
            other, ACL
        ), "You can only compare with Windows ACLs not with {otype}.".format(
            otype=type(other)
        )
        return other.__acl == self.__acl

    def __ne__(self, other):
        return not self.__eq__(other)

    def __bytes__(self):
        return b"# file: %b\n%b\n" % (C.acl_quote(self.get_indexpath()), self.__acl)

    def __str__(self):
        return os.fsdecode(self.__bytes__())

    def get_indexpath(self):
        return self.index and b"/".join(self.index) or b"."

    def read_from_rp(self, rp, skip_inherit_only=True):
        self.index = rp.index

        # Sometimes, we are asked to load from an rpath when ACL's
        # are not supported. Ignore the request in this case.
        if not pywintypes:
            return

        try:
            sd = GetNamedSecurityInfo(os.fsdecode(rp), SE_FILE_OBJECT, ACL.flags)
        except (OSError, pywintypes.error) as exc:
            log.Log(
                "Unable to read WinACL from path {pa} due to "
                "exception '{ex}'".format(pa=rp, ex=exc),
                log.INFO,
            )
            return

        if skip_inherit_only:
            # skip the inherit_only aces
            acl = sd.GetSecurityDescriptorDacl()
            if acl:
                n = acl.GetAceCount()
                # traverse the ACL in reverse, so the indices stay correct
                while n:
                    n -= 1
                    try:
                        ace_flags = acl.GetAce(n)[0][1]
                    except NotImplementedError:
                        log.Log(
                            "Unable to read ACE {idx} of DACL from path {pa}, "
                            "ACE type not supported, "
                            "skipping it".format(idx=n, pa=rp),
                            log.INFO,
                        )
                        continue
                    if ace_flags & INHERIT_ONLY_ACE:
                        acl.DeleteAce(n)
            sd.SetSecurityDescriptorDacl(1, acl, 0)

            if ACL.flags & SACL_SECURITY_INFORMATION:
                acl = sd.GetSecurityDescriptorSacl()
                if acl:
                    n = acl.GetAceCount()
                    # traverse the ACL in reverse, so the indices stay correct
                    while n:
                        n -= 1
                        try:
                            ace_flags = acl.GetAce(n)[0][1]
                        except NotImplementedError:
                            log.Log(
                                "Unable to read ACE {idx} of SACL from path "
                                "{pa}, ACE type not supported, "
                                "skipping it".format(idx=n, pa=rp),
                                log.INFO,
                            )
                            continue
                        if ace_flags & INHERIT_ONLY_ACE:
                            acl.DeleteAce(n)
                    sd.SetSecurityDescriptorSacl(1, acl, 0)

        if not sd.GetSecurityDescriptorDacl():
            sd.SetSecurityDescriptorDacl(0, None, 0)
        if (
            ACL.flags & SACL_SECURITY_INFORMATION
        ) and not sd.GetSecurityDescriptorSacl():
            sd.SetSecurityDescriptorSacl(0, None, 0)

        try:
            self.__acl = ConvertSecurityDescriptorToStringSecurityDescriptor(
                sd, SDDL_REVISION_1, ACL.flags
            )
        except (OSError, pywintypes.error) as exc:
            log.Log(
                "Unable to convert WinACL of path {pa} to string "
                "due to exception '{ex}'".format(pa=rp, ex=exc),
                log.INFO,
            )
            self.__acl = ""
        self.__acl = os.fsencode(self.__acl)

    def write_to_rp(self, rp):
        if not self.__acl:
            return

        try:
            sd = ConvertStringSecurityDescriptorToSecurityDescriptor(
                os.fsdecode(self.__acl), SDDL_REVISION_1
            )
        except (OSError, pywintypes.error) as exc:
            log.Log(
                "Unable to convert WinACL string '{st!r}' to security "
                "descriptor due to exception '{ex}'".format(st=self.__acl, ex=exc),
                log.INFO,
            )

        # Enable next block of code for dirs after we have a mechanism in
        # backup.py (and similar) to do a first pass to see if a directory
        # has SE_DACL_PROTECTED. In that case, we will need to
        #       1) dest_rorp.write_win_acl(source_rorp.get_win_acl())
        #               --> And clear existing dest_rorp one while doing so
        #       2) Check if backup user has Admin privs to write dest_rorp
        #               --> May need to use Win32 AccessCheck() API
        #       3) If not, add Admin write privs to dest_rorp and add dir
        #               to dir_perms_list-equivalent
        #       4) THEN, allow the pre_process() function to finish and the
        #               files be copied over. Those files which wish to
        #               will now inherit the correct ACE objects.
        #       5) If dir was on dir_perms_list-equivalent, drop the write
        #               write permission we added.
        #       6) When copy_attribs is called in end_process, make sure
        #               that the write_win_acl() call isn't made this time
        # The reason we will need to do this is because otherwise, the files
        # which are created during step 4 will reference the ACE entries
        # which we clear during step 6. We need to clear them *before* the
        # children files/subdirs are created and generate the appropriate
        # DACL so the inheritance magic can happen during step 4.

        flags, revision = sd.GetSecurityDescriptorControl()
        if not rp.isdir() and flags & SE_DACL_PROTECTED:
            self._clear_rp(rp)

        try:
            SetNamedSecurityInfo(
                os.fsdecode(rp),
                SE_FILE_OBJECT,
                ACL.flags,
                sd.GetSecurityDescriptorOwner(),
                sd.GetSecurityDescriptorGroup(),
                sd.GetSecurityDescriptorDacl(),
                (ACL.flags & SACL_SECURITY_INFORMATION)
                and sd.GetSecurityDescriptorSacl()
                or None,
            )
        except (OSError, pywintypes.error) as exc:
            log.Log(
                "Unable to set WinACL on path '{pa}' "
                "due to exception '{ex}'".format(pa=rp, ex=exc),
                log.INFO,
            )

    def from_string(self, acl_str):
        lines = acl_str.splitlines()
        if len(lines) != 2 or not lines[0][:8] == b"# file: ":
            raise meta.ParsingError(
                "Bad record beginning: '{br}'".format(
                    br=convert.to_safe_str(lines[0][:8])
                )
            )
        filename = lines[0][8:]
        if filename == b".":
            self.index = ()
        else:
            self.index = tuple(C.acl_unquote(filename).split(b"/"))
        self.__acl = lines[1]

    def _clear_rp(self, rp):
        # not sure how to interpret this
        # I'll just clear all acl-s from rp
        try:
            sd = GetNamedSecurityInfo(os.fsdecode(rp), SE_FILE_OBJECT, ACL.flags)
        except (OSError, pywintypes.error) as exc:
            log.Log(
                "Unable to read WinACL from path {pa} for clearing them "
                "due to exception '{ex}'".format(pa=rp, ex=exc),
                log.INFO,
            )
            return

        acl = sd.GetSecurityDescriptorDacl()
        if acl:
            n = acl.GetAceCount()
            # traverse the ACL in reverse, so the indices stay correct
            while n:
                n -= 1
                acl.DeleteAce(n)
            sd.SetSecurityDescriptorDacl(0, acl, 0)

        if ACL.flags & SACL_SECURITY_INFORMATION:
            acl = sd.GetSecurityDescriptorSacl()
            if acl:
                n = acl.GetAceCount()
                # traverse the ACL in reverse, so the indices stay correct
                while n:
                    n -= 1
                    acl.DeleteAce(n)
                sd.SetSecurityDescriptorSacl(0, acl, 0)

        try:
            SetNamedSecurityInfo(
                os.fsdecode(rp),
                SE_FILE_OBJECT,
                ACL.flags,
                sd.GetSecurityDescriptorOwner(),
                sd.GetSecurityDescriptorGroup(),
                sd.GetSecurityDescriptorDacl(),
                (ACL.flags & SACL_SECURITY_INFORMATION)
                and sd.GetSecurityDescriptorSacl()
                or None,
            )
        except (OSError, pywintypes.error) as exc:
            log.Log(
                "Unable to set WinACL on path {pa} after clearing them "
                "due to exception '{ex}".format(pa=rp, ex=exc),
                log.INFO,
            )


class WACLExtractor(meta.FlatExtractor):
    """Iterate Windows ACL objects from the WACL information file"""

    @staticmethod
    def _record_to_object(record):
        acl = get_meta_object()
        acl.from_string(record)
        return acl


class WinAccessControlListFile(meta.FlatFile):
    """Store/retrieve ACLs from Windows ACLs file"""

    _name = "win_acl"
    _description = "Windows ACLs"
    _prefix = b"win_access_control_lists"
    _extractor = WACLExtractor
    _is_main = False

    @classmethod
    def is_active(cls):
        return generics.win_acls_active

    @staticmethod
    def join_iter(rorp_iter, wacl_iter):
        """Update a rorp iter by adding the information from acl_iter"""
        for rorp, wacl in rorpiter.CollateIterators(rorp_iter, wacl_iter):
            assert rorp, "Missing rorp for index {idx}.".format(idx=wacl.index)
            if not wacl:
                wacl = get_meta_object(rorp.index)
            rorp.set_win_acl(wacl)
            yield rorp

    def write_object(self, rorp):
        return super().write_object(rorp.get_win_acl())

    @staticmethod
    def _object_to_record(wacl):
        return bytes(wacl)


def init_acls():
    # A process that tries to read or write a SACL needs
    # to have and enable the SE_SECURITY_NAME privilege.
    # And inorder to backup/restore, the SE_BACKUP_NAME and
    # SE_RESTORE_NAME privileges are needed.
    import win32api

    try:
        hnd = OpenProcessToken(
            win32api.GetCurrentProcess(), TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY
        )
    except win32api.error as exc:
        log.Log(
            "Unable to open Windows process token due to "
            "exception '{ex}'".format(ex=exc),
            log.INFO,
        )
        return
    try:
        try:

            def lpv(priv):
                return LookupPrivilegeValue(None, priv)

            # enable the SE_*_NAME privileges
            SecurityName = lpv(SE_SECURITY_NAME)
            AdjustTokenPrivileges(
                hnd,
                False,
                [
                    (SecurityName, SE_PRIVILEGE_ENABLED),
                    (lpv(SE_BACKUP_NAME), SE_PRIVILEGE_ENABLED),
                    (lpv(SE_RESTORE_NAME), SE_PRIVILEGE_ENABLED),
                ],
            )
        except win32api.error as exc:
            log.Log(
                "unable to enable SE_*_NAME privileges due to "
                "exception '{ex}'".format(ex=exc),
                log.INFO,
            )
            return
        for name, enabled in GetTokenInformation(hnd, TokenPrivileges):
            if name == SecurityName and enabled:
                # now we *may* access the SACL (sigh)
                ACL.flags |= SACL_SECURITY_INFORMATION
                break
    finally:
        win32api.CloseHandle(hnd)


def get_meta(rp):
    assert (
        rp.conn is specifics.local_connection
    ), "Function works locally not over '{co}'.".format(co=rp.conn)
    acl = get_meta_object(rp.index)
    acl.read_from_rp(rp)
    return acl


def get_blank_meta(index):
    acl = get_meta_object(index)
    return acl


def get_meta_object(*params):
    """
    Returns a Metadata object as corresponds to the current type
    """
    return ACL(*params)


def get_plugin_class():
    return WinAccessControlListFile
