"""Private local file policy. All data are inert test bytes in disposable folders."""
from contextlib import nullcontext
import ctypes as C
import importlib.util
import os
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch


SCRIPT = Path(__file__).resolve().parents[1] / 'skills/data-model-accelerator/scripts/windows_files.py'
spec = importlib.util.spec_from_file_location('windows_file_policy', SCRIPT)
W = importlib.util.module_from_spec(spec)
spec.loader.exec_module(W)


class WindowsPrivateReadPolicy(unittest.TestCase):
    def test_only_the_current_owner_can_have_one_full_control_ace(self):
        # Supply synthetic descriptor information to the real ACL verifier.
        api = Mock()
        ace = W.AllowedAce(0, 0x10, C.sizeof(W.AllowedAce), W.FULL_ACCESS, 0)
        def descriptor(handle, kind, flags, owner, group, acl, sacl, sd):
            C.cast(owner, C.POINTER(W.PTR))[0] = 1
            C.cast(acl, C.POINTER(W.PTR))[0] = 2
            return 0
        def control(sd, value, revision):
            C.cast(value, C.POINTER(W.U16))[0] = protection
            return True
        def entries(acl, info, length, kind):
            C.cast(info, C.POINTER(W.AclInfo))[0].count = count
            return True
        def entry(acl, index, address):
            C.cast(address, C.POINTER(W.PTR))[0] = C.addressof(ace)
            return True

        api.GetSecurityInfo.side_effect = descriptor
        api.GetSecurityDescriptorControl.side_effect = control
        api.GetAclInformation.side_effect = entries
        api.GetAce.side_effect = entry
        api.EqualSid.return_value = True
        count, protection = 1, 4
        with patch.object(W, '_api', return_value=api), patch.object(W, '_current_sid', return_value=nullcontext(1)):
            W._private(1, False, editor_save=True)
            with self.assertRaises(ValueError):
                W._private(1, False)  # Other private readers still require a protected DACL.
            ace.flags = 3
            with self.assertRaises(ValueError):
                W._private(1, True, editor_save=True)
            protection = 0x1004
            W._private(1, True)
            ace.flags = 0
            W._private(1, False)
            count = 2
            with self.assertRaises(ValueError):
                W._private(1, False, editor_save=True)
            count = 1
            for same in ([False], [True, False]):
                api.EqualSid.side_effect = same
                with self.assertRaises(ValueError):
                    W._private(1, False, editor_save=True)
            api.EqualSid.side_effect = None
            for attr, bad in [('type', 1), ('flags', 8), ('rights', 1)]:
                with self.subTest(attr=attr):
                    old = getattr(ace, attr)
                    setattr(ace, attr, bad)
                    with self.assertRaises(ValueError):
                        W._private(1, False, editor_save=True)
                    setattr(ace, attr, old)

    def test_pins_the_verified_parent_and_rechecks_both_handles_before_return(self):
        path = PureWindowsPath(r'C:\fixture\private\local.env')
        parent = W.Directory(path.parent, 1)
        with patch.object(W, 'canonical_path', return_value=path), \
                patch.object(W, 'pinned_directory', return_value=nullcontext(parent)) as pin, \
                patch.object(W, '_child', return_value=nullcontext(2)) as child, \
                patch.object(W, '_private', side_effect=[None, None, ValueError('parent changed')]) as check, \
                patch.object(W, '_read_handle', return_value=b'fixture') as read:
            with self.assertRaisesRegex(ValueError, 'parent changed'):
                W.read_private(path, 7)
            pin.assert_called_once_with(path.parent, private_root=True)
            child.assert_called_once_with(1, path.name, W.READ_DATA | W.READ_ATTR | W.READ_CONTROL,
                                          directory=False, share=W.SHARE_READ)
            read.assert_called_once_with(2, 7)
            self.assertEqual(check.call_args_list, [call(2, False, editor_save=True),
                                                    call(2, False, editor_save=True), call(1, True)])


# The portable ACL checks above run everywhere. Register the four NTFS
# integration tests only on Windows, where the paired runner requires all six.
if os.name == 'nt':
    class NativePrivateRead(unittest.TestCase):
        def setUp(self):
            folder = TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            self.root = Path(folder.name) / 'private folder'
            W.mkdir_private(self.root)
            self.path = self.root / 'local.env'

        def test_create_once_read_and_editor_replacement(self):
            self.assertEqual(W.check_private_project(self.root), self.root)
            with W.pinned_directory(self.root, private_root=True) as parent:
                W.atomic_write(parent, self.path.name, b'original', replace=False)
                with self.assertRaises(FileExistsError):
                    W.atomic_write(parent, self.path.name, b'other', replace=False)
            self.assertEqual(W.read_private(self.path, 8), b'original')
            with self.assertRaises(ValueError):
                W.read_private(self.path, 7)
            replacement = self.root / 'editor.tmp'
            replacement.write_bytes(b'edited')
            os.replace(replacement, self.path)
            self.assertEqual(W.read_private(self.path, 6), b'edited')

        def test_reject_editor_replacement_with_an_additional_grant(self):
            # Give LocalSystem read access to an inert test fixture. Even an
            # otherwise valid replacement with just this extra ACE must fail.
            W.private_write(self.path, b'original')
            replacement = self.root / 'editor.tmp'
            W.private_write(replacement, b'edited')
            api, user, descriptor = W._api(), W.PTR(), W.PTR()
            with W._current_sid() as sid:
                W._ok(api.ConvertSidToStringSidW(sid, C.byref(user)))
                try:
                    acl = 'D:P(A;;FA;;;' + C.wstring_at(user) + ')(A;;FR;;;SY)'
                finally:
                    api.LocalFree(user)
            W._ok(api.ConvertStringSecurityDescriptorToSecurityDescriptorW(acl, 1, C.byref(descriptor), None))
            try:
                set_acl = C.WinDLL('advapi32.dll', use_last_error=True, winmode=0x800).SetFileSecurityW
                set_acl.argtypes, set_acl.restype = [W.WP, W.U32, W.PTR], W.L32
                W._ok(set_acl(str(replacement), 4, descriptor))
            finally:
                api.LocalFree(descriptor)
            os.replace(replacement, self.path)
            with self.assertRaisesRegex(ValueError, 'current_user_only_windows_acl_required'):
                W.read_private(self.path, 8)

        def test_reject_hardlink_stream_and_unprotected_parent(self):
            W.private_write(self.path, b'sample')
            os.link(self.path, self.root / 'alias')
            with self.assertRaises(ValueError):
                W.read_private(self.path, 8)
            with self.assertRaises(ValueError):
                W.read_private(str(self.path) + ':stream', 8)
            other = self.root.parent / 'outside'
            W.private_write(other, b'sample')
            with self.assertRaises(ValueError):
                W.read_private(other, 8)

        def test_reject_junction_to_otherwise_valid_private_folder(self):
            import _winapi
            if not hasattr(_winapi, 'CreateJunction'):
                self.skipTest('junction fixture unavailable')
            W.private_write(self.path, b'sample')
            alias = self.root.parent / 'junction'
            _winapi.CreateJunction(str(self.root), str(alias))
            self.addCleanup(os.rmdir, alias)
            with self.assertRaises((ValueError, OSError)):
                W.read_private(alias / self.path.name, 8)
